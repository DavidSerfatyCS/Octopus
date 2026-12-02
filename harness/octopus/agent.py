"""Tool-using agent loop with a run-local model-call limit."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from octopus.client import ChatResult, ModelError
from octopus.prompts import AGENT_SYSTEM_PROMPT
from octopus.requests import (
    ModelClient,
    format_cost,
    format_count,
    format_elapsed,
    optional_cost,
    optional_sum,
)
from octopus.session import Session
from octopus.tools import TOOL_DEFINITIONS, ToolResult, ToolState, execute_tool_call
from octopus.ui import console

StopReason = Literal["finished", "call_limit", "model_error"]


@dataclass(slots=True)
class AgentOutcome:
    """How one agent run stopped and the work it completed."""

    stop_reason: StopReason
    detail: str
    calls: int
    limit: int
    results: list[ChatResult] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    final_text: str | None = None
    edited_files: list[str] = field(default_factory=list)


class AgentObserver(Protocol):
    """Optional event sink for model and tool calls."""

    def on_model_call(
        self,
        index: int,
        messages: Sequence[Mapping[str, Any]],
        result: ChatResult,
    ) -> None: ...

    def on_tool_call(
        self,
        index: int,
        tool_call: Mapping[str, Any],
        result: ToolResult,
        model_call_index: int,
        duration_seconds: float,
    ) -> None: ...

    def on_run_end(self, outcome: AgentOutcome) -> None: ...


def _one_line(text: str) -> str:
    """Collapse untrusted or multiline text before writing one console line."""
    return " ".join(text.split())


def _function_parts(tool_call: Mapping[str, Any]) -> tuple[str, object]:
    """Return a printable name and arguments value without assuming valid shape."""
    function = tool_call.get("function")
    if not isinstance(function, Mapping):
        return "unknown", None
    name = function.get("name")
    if not isinstance(name, str) or not name:
        name = "unknown"
    return name, function.get("arguments")


def _describe_tool_call(tool_call: Mapping[str, Any]) -> str:
    """Format a call without exposing diff contents or file contents."""
    name, raw_arguments = _function_parts(tool_call)
    path: str | None = None
    if isinstance(raw_arguments, str):
        try:
            arguments = json.loads(raw_arguments)
        except (json.JSONDecodeError, RecursionError):
            arguments = None
        if isinstance(arguments, dict) and isinstance(arguments.get("path"), str):
            path = arguments["path"]
    label = f"{name}(path={path})" if path is not None else f"{name}(invalid arguments)"
    return _one_line(label)[:80]


def _normalise_tool_calls(raw_calls: object) -> list[dict[str, Any]] | None:
    """Preserve tool-call dictionaries and make malformed list items reportable."""
    if not isinstance(raw_calls, list):
        return None
    tool_calls: list[dict[str, Any]] = []
    for raw_call in raw_calls:
        if isinstance(raw_call, Mapping):
            tool_calls.append(dict(raw_call))
        else:
            tool_calls.append(
                {
                    "id": "unknown",
                    "type": "function",
                    "function": {"name": "unknown", "arguments": None},
                }
            )
    return tool_calls


def _notify_model(
    observer: AgentObserver | None,
    index: int,
    messages: Sequence[Mapping[str, Any]],
    result: ChatResult,
) -> None:
    """Notify an observer without allowing it to interrupt the run."""
    if observer is None:
        return
    try:
        observer.on_model_call(index, tuple(dict(message) for message in messages), result)
    except Exception:
        pass


def _notify_tool(
    observer: AgentObserver | None,
    index: int,
    tool_call: Mapping[str, Any],
    result: ToolResult,
    model_call_index: int,
    duration_seconds: float,
) -> None:
    """Notify an observer without allowing it to interrupt the run."""
    if observer is None:
        return
    try:
        observer.on_tool_call(
            index, tool_call, result, model_call_index, duration_seconds
        )
    except Exception:
        pass


def _notify_run_end(observer: AgentObserver | None, outcome: AgentOutcome) -> None:
    """Notify the observer after the run without changing its result."""
    if observer is None:
        return
    try:
        observer.on_run_end(outcome)
    except Exception:
        pass


def _print_tool_event(call_index: int, limit: int, tool_call: Mapping[str, Any]) -> None:
    """Print a compact call event, omitting patch contents."""
    label = _describe_tool_call(tool_call)
    console.print(
        f"[call {call_index}/{limit}] model → {label}",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )


def _print_tool_result(result: ToolResult) -> None:
    """Print a compact tool result line without Rich markup interpretation."""
    if result.content.startswith("DECLINED:"):
        line = "  ↳ DECLINED"
    elif not result.ok:
        line = f"  ↳ {_one_line(result.content)[:100]}"
    else:
        line = "  ↳ ok"
    console.print(line, markup=False, highlight=False, soft_wrap=True)


def _summary_reason(outcome: AgentOutcome) -> str:
    """Return the user-facing stop reason for the required summary line."""
    if outcome.stop_reason == "finished":
        return "finished"
    if outcome.stop_reason == "call_limit":
        return "call limit reached"
    return f"model error: {_one_line(outcome.detail)}"


def _print_summary(outcome: AgentOutcome) -> None:
    """Print final text, stop details, and accumulated measurements."""
    if outcome.final_text:
        console.print(
            outcome.final_text,
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
    console.print(
        f"Limit: {outcome.limit} | Calls: {outcome.calls} | "
        f"Stopped: {_summary_reason(outcome)}",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )
    tokens_in = optional_sum(outcome.results, "prompt_tokens")
    tokens_out = optional_sum(outcome.results, "completion_tokens")
    elapsed = (
        format_elapsed(sum(result.elapsed_seconds for result in outcome.results))
        if outcome.results
        else "unavailable"
    )
    console.print(
        f"Tokens in/out: {format_count(tokens_in)}/{format_count(tokens_out)}"
        f" | Elapsed: {elapsed} | Cost: {format_cost(optional_cost(outcome.results))}",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )


def _new_outcome(
    reason: StopReason,
    detail: str,
    calls: int,
    limit: int,
    results: list[ChatResult],
    tool_results: list[ToolResult],
    final_text: str | None = None,
    edited_files: list[str] | None = None,
) -> AgentOutcome:
    """Build an outcome and list only distinct edited paths in first-edit order."""
    return AgentOutcome(
        stop_reason=reason,
        detail=detail,
        calls=calls,
        limit=limit,
        results=results,
        tool_results=tool_results,
        final_text=final_text,
        edited_files=list(dict.fromkeys(edited_files or [])),
    )


def run_agent(
    session: Session,
    request: str,
    client: ModelClient,
    *,
    confirm: Callable[[str], bool],
    limit: int | None = None,
    observer: AgentObserver | None = None,
) -> AgentOutcome:
    """Run a tool-using conversation, bounded by a per-run model-call limit."""
    run_limit = session.max_model_calls if limit is None else limit
    calls = 0
    tool_index = 0
    results: list[ChatResult] = []
    tool_results: list[ToolResult] = []
    edited_files: list[str] = []
    outcome: AgentOutcome | None = None

    try:
        if session.settings is None:
            outcome = _new_outcome(
                "model_error",
                "Session settings are missing; cannot run agent.",
                calls,
                run_limit,
                results,
                tool_results,
            )
            raise ValueError("Session settings are missing; cannot run agent.")

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": AGENT_SYSTEM_PROMPT},
            {"role": "user", "content": request},
        ]
        state = ToolState()
        while True:
            if calls >= run_limit:
                outcome = _new_outcome(
                    "call_limit",
                    "call limit reached",
                    calls,
                    run_limit,
                    results,
                    tool_results,
                    edited_files=edited_files,
                )
                break

            calls += 1
            session.model_calls += 1
            request_messages = tuple(dict(message) for message in messages)
            try:
                response = client.chat(
                    session.settings,
                    session.model,
                    messages,
                    tools=TOOL_DEFINITIONS,
                )
            except ModelError as exc:
                detail = _one_line(str(exc)) or "model request failed."
                outcome = _new_outcome(
                    "model_error",
                    detail,
                    calls,
                    run_limit,
                    results,
                    tool_results,
                    edited_files=edited_files,
                )
                break

            results.append(response)
            _notify_model(observer, calls, request_messages, response)
            raw_tool_calls = response.tool_calls
            if not raw_tool_calls:
                outcome = _new_outcome(
                    "finished",
                    "model returned a final answer",
                    calls,
                    run_limit,
                    results,
                    tool_results,
                    final_text=response.content,
                    edited_files=edited_files,
                )
                break

            if calls >= run_limit:
                outcome = _new_outcome(
                    "call_limit",
                    "call limit reached",
                    calls,
                    run_limit,
                    results,
                    tool_results,
                    edited_files=edited_files,
                )
                break

            normalized_calls = _normalise_tool_calls(raw_tool_calls)
            if normalized_calls is None:
                outcome = _new_outcome(
                    "model_error",
                    "model returned malformed tool_calls; expected a list.",
                    calls,
                    run_limit,
                    results,
                    tool_results,
                    edited_files=edited_files,
                )
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": response.content,
                    "tool_calls": normalized_calls,
                }
            )
            for tool_call in normalized_calls:
                tool_index += 1
                _print_tool_event(calls, run_limit, tool_call)
                tool_started = time.perf_counter()
                try:
                    tool_result = execute_tool_call(session, tool_call, state, confirm)
                finally:
                    tool_duration = time.perf_counter() - tool_started
                tool_results.append(tool_result)
                if tool_result.edited and tool_result.path:
                    edited_files.append(tool_result.path)
                _notify_tool(
                    observer, tool_index, tool_call, tool_result, calls, tool_duration
                )
                _print_tool_result(tool_result)
                messages.append(tool_result.to_message())
    finally:
        if outcome is None:
            outcome = _new_outcome(
                "model_error",
                "agent run stopped unexpectedly.",
                calls,
                run_limit,
                results,
                tool_results,
                edited_files=edited_files,
            )
        _notify_run_end(observer, outcome)
        _print_summary(outcome)

    return outcome
