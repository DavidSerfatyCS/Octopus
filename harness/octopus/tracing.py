"""Minimal OTLP/HTTP JSON tracing for Respan."""

from __future__ import annotations

import json
import re
import secrets
import time
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import httpx

from octopus.client import ChatResult
from octopus.tools import ToolResult
from octopus.testrunner import TestReport

if TYPE_CHECKING:
    from octopus.agent import AgentOutcome

DEFAULT_ENDPOINT = "https://api.respan.ai/api/v2/traces"
TRACE_TIMEOUT_SECONDS = 10.0
TEST_TRACE_OUTPUT_LIMIT = 2000
_SECRET_TOKEN = re.compile(r"sk-[A-Za-z0-9_-]{16,}")


def _redact(value: str, api_key: str) -> str:
    """Remove known and key-shaped secrets from one trace string."""
    if api_key:
        value = value.replace(api_key, "<redacted>")
    return _SECRET_TOKEN.sub("<redacted>", value)


def _safe_json(value: object, api_key: str) -> str:
    """Serialize untrusted trace content and redact every contained string."""
    def clean(item: Any) -> Any:
        if isinstance(item, str):
            return _redact(item, api_key)
        if isinstance(item, Mapping):
            return {clean(key): clean(child) for key, child in item.items()}
        if isinstance(item, (list, tuple)):
            return [clean(child) for child in item]
        if item is None or isinstance(item, (bool, int, float)):
            return item
        return _redact(str(item), api_key)

    return json.dumps(clean(value), ensure_ascii=False, separators=(",", ":"))


def _test_report_output(report: TestReport, api_key: str) -> str:
    """Format a bounded test span, retaining failure details before output tail."""
    lines = [
        f"Command: {report.command}",
        f"Test timeout: {report.timeout_seconds} s",
        f"Status: {report.status}",
        f"Passed: {report.passed} | Failed: {report.failed} | "
        f"Errors: {report.errors} | Skipped: {report.skipped}",
    ]
    lines.append(
        f"Exit status: {report.exit_code if report.exit_code is not None else 'none'}"
    )
    for failure in report.failures:
        message = " ".join(failure.message.split()) or "Test failed."
        lines.append(f"FAIL: {failure.name}: {message}")
    if report.status not in {"passed", "failed"}:
        lines.append(f"UNVERIFIED: {report.reason or report.status}")
    summary = _redact("\n".join(lines), api_key)
    output = _redact(report.output, api_key)
    if not output:
        return summary[:TEST_TRACE_OUTPUT_LIMIT]

    section = "\nTest output:\n"
    available = TEST_TRACE_OUTPUT_LIMIT - len(summary) - len(section)
    if available <= 0:
        return summary[:TEST_TRACE_OUTPUT_LIMIT]
    if len(output) > available:
        marker = "[... earlier test output omitted ...]\n"
        tail_length = max(0, available - len(marker))
        output = marker[:available] + (output[-tail_length:] if tail_length else "")
    return summary + section + output


def _verification_line(outcome: AgentOutcome) -> str:
    """Mirror the final console verification line for the root trace span."""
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
    return f"Verification: NOT verified ({report.reason or report.status})"


def _attribute(key: str, value: str | int) -> dict[str, Any]:
    value_type = "intValue" if isinstance(value, int) else "stringValue"
    return {"key": key, "value": {value_type: value}}


def _span(
    trace_id: str,
    name: str,
    start_ns: int,
    end_ns: int,
    *,
    parent_span_id: str | None = None,
    attributes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    span = {
        "traceId": trace_id,
        "spanId": secrets.token_hex(8),
        "name": name,
        "startTimeUnixNano": str(max(0, start_ns)),
        "endTimeUnixNano": str(max(start_ns, end_ns)),
        "status": {"code": 1},
        "attributes": attributes or [],
    }
    if parent_span_id is not None:
        span["parentSpanId"] = parent_span_id
    return span


class RespanObserver:
    """Collect one run's spans and send them as a single bounded POST."""

    def __init__(
        self,
        api_key: str,
        model: str,
        request: str,
        *,
        transport: httpx.BaseTransport | None = None,
        endpoint: str = DEFAULT_ENDPOINT,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.request = request
        self.transport = transport
        self.endpoint = endpoint
        self.trace_id = secrets.token_hex(16)
        self.last_status: int | str | None = None
        self._started_ns = time.time_ns()
        self._spans: list[dict[str, Any]] = []
        self._model_spans: dict[int, str] = {}
        self._ended = False

    def on_model_call(
        self,
        index: int,
        messages: Sequence[Mapping[str, Any]],
        result: ChatResult,
    ) -> None:
        end_ns = time.time_ns()
        start_ns = end_ns - int(max(0.0, result.elapsed_seconds) * 1_000_000_000)
        recent = list(messages[-2:])
        output = {"content": result.content, "tool_calls": result.tool_calls}
        attributes = [
            _attribute("traceloop.span.kind", "task"),
            _attribute("respan.entity.log_type", "chat"),
            _attribute("gen_ai.request.model", _redact(self.model, self.api_key)),
            _attribute(
                "traceloop.entity.input", _safe_json(recent, self.api_key)[:4000]
            ),
            _attribute(
                "traceloop.entity.output", _safe_json(output, self.api_key)[:4000]
            ),
            _attribute("traceloop.entity.name", "chat"),
        ]
        if result.prompt_tokens is not None and result.prompt_tokens != 0:
            attributes.append(_attribute("gen_ai.usage.prompt_tokens", result.prompt_tokens))
        if result.completion_tokens is not None and result.completion_tokens != 0:
            attributes.append(
                _attribute("gen_ai.usage.completion_tokens", result.completion_tokens)
            )
        metadata: dict[str, Any] = {"call": index}
        if result.cost_usd is not None:
            metadata["cost_usd"] = result.cost_usd
        if result.finish_reason is not None:
            metadata["finish_reason"] = _redact(result.finish_reason, self.api_key)
        attributes.append(
            _attribute(
                "respan.metadata", _safe_json(metadata, self.api_key)
            )
        )
        span = _span(self.trace_id, "chat", start_ns, end_ns, attributes=attributes)
        self._model_spans[index] = span["spanId"]
        self._spans.append(span)

    def on_tool_call(
        self,
        index: int,
        tool_call: Mapping[str, Any],
        result: ToolResult,
        model_call_index: int,
        duration_seconds: float,
    ) -> None:
        del index
        function = tool_call.get("function")
        if isinstance(function, Mapping):
            raw_name = function.get("name")
            name = raw_name if isinstance(raw_name, str) and raw_name else "unknown"
            arguments = function.get("arguments")
        else:
            name, arguments = "unknown", None
        safe_name = _redact(name, self.api_key)
        if isinstance(arguments, str):
            try:
                parsed_arguments: object = json.loads(arguments)
            except (json.JSONDecodeError, RecursionError):
                parsed_arguments = arguments
        else:
            parsed_arguments = arguments
        end_ns = time.time_ns()
        start_ns = end_ns - int(max(0.0, duration_seconds) * 1_000_000_000)
        attributes = [
            _attribute("traceloop.span.kind", "tool"),
            _attribute("respan.entity.log_type", "tool"),
            _attribute("traceloop.entity.name", safe_name),
            _attribute(
                "traceloop.entity.input",
                _safe_json(parsed_arguments, self.api_key)[:2000],
            ),
            _attribute(
                "traceloop.entity.output",
                _redact(result.content, self.api_key)[:2000],
            ),
        ]
        self._spans.append(
            _span(
                self.trace_id,
                f"tool {safe_name}",
                start_ns,
                end_ns,
                parent_span_id=self._model_spans.get(model_call_index),
                attributes=attributes,
            )
        )

    def on_test_run(
        self, report: TestReport, model_call_index: int, duration_seconds: float
    ) -> None:
        """Record the harness's automatic test run under the triggering chat."""
        end_ns = time.time_ns()
        start_ns = end_ns - int(max(0.0, duration_seconds) * 1_000_000_000)
        command = _redact(report.command, self.api_key)
        timeout = report.timeout_seconds
        attributes = [
            _attribute("traceloop.span.kind", "tool"),
            _attribute("respan.entity.log_type", "tool"),
            _attribute("traceloop.entity.name", "harness test run"),
            _attribute(
                "traceloop.entity.input",
                _safe_json({"command": command, "timeout_seconds": timeout}, self.api_key),
            ),
            _attribute(
                "traceloop.entity.output",
                _test_report_output(report, self.api_key),
            ),
        ]
        self._spans.append(
            _span(
                self.trace_id,
                "harness test run",
                start_ns,
                end_ns,
                parent_span_id=self._model_spans.get(model_call_index),
                attributes=attributes,
            )
        )

    def on_run_end(self, outcome: AgentOutcome) -> None:
        if self._ended:
            return
        self._ended = True
        end_ns = time.time_ns()
        if outcome.final_text is not None:
            output = outcome.final_text
        else:
            output = (
                f"{outcome.detail}\nLimit: {outcome.limit} | Calls: {outcome.calls}"
                f" | Stopped: {outcome.stop_reason}"
            )
        verification = _redact(_verification_line(outcome), self.api_key)
        output = _redact(output, self.api_key)
        max_root_prefix = 2000 - len(verification) - 1
        if len(output) > max_root_prefix:
            output = output[: max(0, max_root_prefix - 20)] + "\n[... truncated ...]"
        output = f"{output}\n{verification}"
        root = _span(
            self.trace_id,
            "octopus agent run",
            self._started_ns,
            end_ns,
            attributes=[
                _attribute("traceloop.span.kind", "workflow"),
                _attribute("respan.entity.log_type", "workflow"),
                _attribute("traceloop.entity.name", "octopus agent run"),
                _attribute(
                    "traceloop.entity.input", _redact(self.request, self.api_key)[:2000]
                ),
                _attribute(
                    "traceloop.entity.output", output[:2000]
                ),
            ],
        )
        for span in self._spans:
            span["parentSpanId"] = root["spanId"] if "parentSpanId" not in span else span["parentSpanId"]
        self._spans.insert(0, root)
        payload = {
            "resourceSpans": [
                {
                    "resource": {"attributes": [_attribute("service.name", "octopus")]},
                    "scopeSpans": [
                        {"scope": {"name": "octopus"}, "spans": self._spans}
                    ],
                }
            ]
        }
        try:
            with httpx.Client(
                timeout=TRACE_TIMEOUT_SECONDS, transport=self.transport
            ) as client:
                response = client.post(
                    self.endpoint,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                )
            self.last_status = response.status_code
        except httpx.TimeoutException:
            self.last_status = "timeout"
        except httpx.RequestError as exc:
            self.last_status = f"connection error: {exc.__class__.__name__}"
        except Exception as exc:
            self.last_status = f"error: {exc.__class__.__name__}"


def send_test_trace(
    api_key: str,
    *,
    transport: httpx.BaseTransport | None = None,
    endpoint: str = DEFAULT_ENDPOINT,
) -> tuple[str, int | str]:
    """Send a tiny standalone trace for the trace-check command."""
    trace_id = secrets.token_hex(16)
    started_ns = time.time_ns()
    root_id = secrets.token_hex(8)
    child_id = secrets.token_hex(8)
    now_ns = time.time_ns()
    spans = [
        {
            "traceId": trace_id,
            "spanId": root_id,
            "name": "octopus trace-check",
            "startTimeUnixNano": str(started_ns),
            "endTimeUnixNano": str(now_ns),
            "status": {"code": 1},
            "attributes": [_attribute("traceloop.span.kind", "workflow")],
        },
        {
            "traceId": trace_id,
            "spanId": child_id,
            "parentSpanId": root_id,
            "name": "trace-check child",
            "startTimeUnixNano": str(now_ns),
            "endTimeUnixNano": str(now_ns),
            "status": {"code": 1},
            "attributes": [_attribute("traceloop.span.kind", "task")],
        },
    ]
    payload = {
        "resourceSpans": [
            {
                "resource": {"attributes": [_attribute("service.name", "octopus")]},
                "scopeSpans": [{"scope": {"name": "octopus"}, "spans": spans}],
            }
        ]
    }
    try:
        with httpx.Client(timeout=TRACE_TIMEOUT_SECONDS, transport=transport) as client:
            response = client.post(
                endpoint,
                json=payload,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
            )
        return trace_id, response.status_code
    except httpx.TimeoutException:
        return trace_id, "timeout"
    except httpx.RequestError as exc:
        return trace_id, f"connection error: {exc.__class__.__name__}"
