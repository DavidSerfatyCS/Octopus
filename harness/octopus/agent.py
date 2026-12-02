"""Tool-using agent loop with a run-local model-call limit."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from octopus.client import ChatResult, ModelError
from octopus.prompts import AGENT_SYSTEM_PROMPT, AGENT_TEST_SYSTEM_PROMPT
from octopus.requests import (
    ModelClient,
    format_cost,
    format_count,
    format_elapsed,
    optional_cost,
    optional_sum,
)
from octopus.session import Session
from octopus.tools import (
    RUN_TESTS_TOOL,
    TOOL_DEFINITIONS,
    ToolResult,
    ToolState,
    execute_tool_call,
    snapshot_test_files,
)
from octopus.testrunner import TEST_COMMAND, TestReport, format_report, print_report
from octopus.ui import console

StopReason = Literal["finished", "call_limit", "model_error"]
Verification = Literal["not_needed", "verified", "failing", "unverified"]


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
    verification: Verification = "not_needed"
    last_test_report: TestReport | None = None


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

    def on_test_run(
        self, report: TestReport, model_call_index: int, duration_seconds: float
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
    if name == "run_tests":
        try:
            arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else None
        except (json.JSONDecodeError, RecursionError):
            arguments = None
        label = "run_tests()" if arguments == {} else "run_tests(invalid arguments)"
    else:
        label = (
            f"{name}(path={path})"
            if path is not None
            else f"{name}(invalid arguments)"
        )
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


def _notify_test_run(
    observer: AgentObserver | None,
    report: TestReport,
    model_call_index: int,
    duration_seconds: float,
) -> None:
    """Notify newer observers without requiring the method from older ones."""
    callback = getattr(observer, "on_test_run", None)
    if not callable(callback):
        return
    try:
        callback(report, model_call_index, duration_seconds)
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
    console.print(_verification_summary(outcome), markup=False, highlight=False)


def _verification_summary(outcome: AgentOutcome) -> str:
    """Describe whether the latest test run verifies the completed edits."""
    report = outcome.last_test_report
    if outcome.verification == "not_needed":
        return "Verification: not needed (no edits)"
    if report is None:
        return "Verification: NOT verified (no test run after the latest edit)"
    counts = (
        f"Passed: {report.passed} | Failed: {report.failed} | "
        f"Errors: {report.errors} | Skipped: {report.skipped}"
    )
    if outcome.verification == "verified":
        return f"Verification: verified | {counts}"
    if outcome.verification == "failing":
        return f"Verification: failing | {counts}"
    reason = report.reason or report.status
    return f"Verification: NOT verified ({reason})"


def _test_failure_report(session: Session, message: str) -> TestReport:
    """Build a non-verified result when the harness cannot safely run tests."""
    timeout = (
        session.settings.test_timeout_seconds if session.settings is not None else 0
    )
    return TestReport(
        status="could_not_run",
        command=" ".join(TEST_COMMAND),
        timeout_seconds=timeout,
        reason=message,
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
    test_runner: Callable[[], TestReport] | None = None,
) -> AgentOutcome:
    """Run a tool-using conversation, bounded by a per-run model-call limit."""
    run_limit = session.max_model_calls if limit is None else limit
    calls = 0
    tool_index = 0
    results: list[ChatResult] = []
    tool_results: list[ToolResult] = []
    edited_files: list[str] = []
    outcome: AgentOutcome | None = None
    edit_generation = 0
    last_test_generation: int | None = None
    last_test_report: TestReport | None = None
    test_snapshot: dict[str, str] | None = None
    test_snapshot_error: str | None = None
    last_edit_message_index: int | None = None
    last_edit_result_index: int | None = None

    def guarded_test_run() -> TestReport:
        """Run tests only while the initial test sources and config remain intact."""
        if test_snapshot_error is not None:
            return _test_failure_report(
                session, f"Could not snapshot tests before the run: {test_snapshot_error}"
            )
        try:
            before = snapshot_test_files(session.workspace)
        except OSError as exc:
            return _test_failure_report(
                session, f"Could not inspect test files before running: {exc.__class__.__name__}."
            )
        if before != test_snapshot:
            return _test_failure_report(
                session,
                "Test files or test configuration changed during this agent run; tests were not run.",
            )
        try:
            report = test_runner() if test_runner is not None else _test_failure_report(
                session, "No test runner is available."
            )
        except Exception as exc:
            report = _test_failure_report(
                session, f"Test runner failed: {exc.__class__.__name__}."
            )
        try:
            after = snapshot_test_files(session.workspace)
        except OSError as exc:
            return _test_failure_report(
                session, f"Could not verify test files after running: {exc.__class__.__name__}."
            )
        if after != test_snapshot:
            return _test_failure_report(
                session,
                "Test files or test configuration changed during this agent run; test results are unverified.",
            )
        return report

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

        if test_runner is not None:
            try:
                test_snapshot = snapshot_test_files(session.workspace)
            except OSError as exc:
                test_snapshot_error = f"{exc.__class__.__name__}: {exc}"
        system_prompt = AGENT_SYSTEM_PROMPT
        if test_runner is not None:
            system_prompt += "\n\n" + AGENT_TEST_SYSTEM_PROMPT
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": request},
        ]
        state = ToolState()
        available_tools = (
            [*TOOL_DEFINITIONS, RUN_TESTS_TOOL]
            if test_runner is not None
            else TOOL_DEFINITIONS
        )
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
                    tools=available_tools,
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
            reply_edited = False
            for tool_call in normalized_calls:
                tool_index += 1
                _print_tool_event(calls, run_limit, tool_call)
                tool_started = time.perf_counter()
                try:
                    tool_result = execute_tool_call(
                        session,
                        tool_call,
                        state,
                        confirm,
                        test_runner=(guarded_test_run if test_runner is not None else None),
                        protect_tests=test_runner is not None,
                    )
                finally:
                    tool_duration = time.perf_counter() - tool_started
                tool_results.append(tool_result)
                tool_result_index = len(tool_results) - 1
                if tool_result.test_report is not None:
                    last_test_report = tool_result.test_report
                    last_test_generation = edit_generation
                    print_report(tool_result.test_report)
                if tool_result.edited and tool_result.path:
                    edited_files.append(tool_result.path)
                _notify_tool(
                    observer, tool_index, tool_call, tool_result, calls, tool_duration
                )
                _print_tool_result(tool_result)
                messages.append(tool_result.to_message())
                if tool_result.edited:
                    edit_generation += 1
                    reply_edited = True
                    last_edit_message_index = len(messages) - 1
                    last_edit_result_index = tool_result_index

            if test_runner is not None and reply_edited:
                console.print(
                    "harness → running the full test suite after the edit",
                    markup=False,
                    highlight=False,
                )
                test_started = time.perf_counter()
                verification_report = guarded_test_run()
                test_duration = time.perf_counter() - test_started
                last_test_report = verification_report
                last_test_generation = edit_generation
                print_report(verification_report)
                _notify_test_run(observer, verification_report, calls, test_duration)
                if (
                    last_edit_message_index is not None
                    and last_edit_result_index is not None
                ):
                    label = "\n\nHarness test run after edit:\n"
                    appended_report = format_report(verification_report)
                    tool_message = messages[last_edit_message_index]
                    tool_message["content"] += label + appended_report
                    tool_results[last_edit_result_index] = replace(
                        tool_results[last_edit_result_index],
                        content=tool_message["content"],
                    )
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
        outcome.last_test_report = last_test_report
        if edit_generation == 0:
            outcome.verification = "not_needed"
        elif last_test_report is None or last_test_generation != edit_generation:
            outcome.verification = "unverified"
        elif last_test_report.status == "passed":
            outcome.verification = "verified"
        elif last_test_report.status == "failed":
            outcome.verification = "failing"
        else:
            outcome.verification = "unverified"
        _notify_run_end(observer, outcome)
        _print_summary(outcome)

    return outcome
