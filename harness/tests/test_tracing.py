"""Offline tests for Respan OTLP JSON tracing."""

from __future__ import annotations

import json
import re

import httpx

from octopus.agent import AgentOutcome, run_agent
from octopus.client import ChatResult
from octopus.config import Settings
from octopus.fake_client import FakeChatClient
from octopus.session import Session
from octopus.tools import ToolResult
from octopus.testrunner import TestFailure, TestReport
from octopus.tracing import RespanObserver

API_KEY = "respan-test-key-123456789"
MODEL = "test/model"


def attr_map(span):
    return {item["key"]: next(iter(item["value"].values())) for item in span["attributes"]}


def sample_outcome(text="finished"):
    return AgentOutcome("finished", "done", 1, 5, final_text=text)


def spans_from(payload):
    return payload["resourceSpans"][0]["scopeSpans"][0]["spans"]


def test_trace_payload_shape_parents_and_usage_values():
    received = []

    def handle(request):
        received.append(request)
        return httpx.Response(200)

    observer = RespanObserver(
        API_KEY, MODEL, "inspect", transport=httpx.MockTransport(handle)
    )
    observer.on_model_call(
        1,
        [{"role": "system", "content": "hidden system"}, {"role": "user", "content": "inspect"}],
        ChatResult(None, [{"function": {"name": "read_file", "arguments": '{"path":"x"}'}}],
                   prompt_tokens=12, completion_tokens=4, cost_usd=0.02,
                   finish_reason="tool_calls", elapsed_seconds=0.2),
    )
    observer.on_tool_call(
        1,
        {"function": {"name": "read_file", "arguments": '{"path":"x"}'}},
        ToolResult("c1", "read_file", "contents", True, False),
        1,
        0.05,
    )
    observer.on_model_call(
        2, [{"role": "tool", "content": "contents"}],
        ChatResult("Done", [], elapsed_seconds=0.1),
    )
    observer.on_run_end(sample_outcome("Done"))

    assert observer.last_status == 200
    request = received[0]
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    payload = json.loads(request.content)
    assert "Authorization" not in request.content.decode()
    resource = payload["resourceSpans"][0]["resource"]
    assert resource["attributes"] == [{"key": "service.name", "value": {"stringValue": "octopus"}}]
    spans = spans_from(payload)
    root, first_model, tool, second_model = spans
    assert re.fullmatch(r"[0-9a-f]{32}", root["traceId"])
    assert re.fullmatch(r"[0-9a-f]{16}", root["spanId"])
    assert all(span["traceId"] == root["traceId"] for span in spans)
    assert all(re.fullmatch(r"[0-9a-f]{16}", span["spanId"]) for span in spans)
    assert "parentSpanId" not in root
    assert first_model["parentSpanId"] == root["spanId"]
    assert second_model["parentSpanId"] == root["spanId"]
    assert tool["parentSpanId"] == first_model["spanId"]
    assert all(isinstance(span["startTimeUnixNano"], str) for span in spans)
    assert all(isinstance(span["endTimeUnixNano"], str) for span in spans)
    model_attrs = attr_map(first_model)
    assert model_attrs["gen_ai.usage.prompt_tokens"] == 12
    assert model_attrs["gen_ai.usage.completion_tokens"] == 4
    assert json.loads(model_attrs["respan.metadata"]) == {
        "call": 1,
        "cost_usd": 0.02,
        "finish_reason": "tool_calls",
    }
    assert model_attrs["traceloop.entity.input"].count("hidden system") == 1
    assert attr_map(tool)["traceloop.entity.output"] == "contents"


def test_automatic_test_span_is_nested_redacted_bounded_and_updates_root_output():
    received = []
    observer = RespanObserver(
        API_KEY, MODEL, "fix the test", transport=httpx.MockTransport(
            lambda request: (received.append(request), httpx.Response(200))[1]
        )
    )
    observer.on_model_call(
        2, [{"role": "user", "content": "fix"}], ChatResult(None, [])
    )
    report = TestReport(
        "failed", f"pytest --key {API_KEY}", 12, passed=3, failed=1,
        failures=[TestFailure("test_math::test_total", f"expected 4; key={API_KEY}")],
        exit_code=1,
        output="\n".join(f"trace {index} {API_KEY}" for index in range(1000)),
    )
    observer.on_test_run(report, 2, 1.25)
    outcome = sample_outcome("done")
    outcome.verification = "failing"
    outcome.last_test_report = report
    observer.on_run_end(outcome)

    spans = spans_from(json.loads(received[0].content))
    root, chat, test_run = spans
    assert test_run["name"] == "harness test run"
    assert test_run["parentSpanId"] == chat["spanId"]
    attributes = attr_map(test_run)
    trace_input = json.loads(attributes["traceloop.entity.input"])
    assert trace_input == {"command": f"pytest --key <redacted>", "timeout_seconds": 12}
    trace_output = attributes["traceloop.entity.output"]
    assert len(trace_output) <= 2000
    assert "Status: failed" in trace_output
    assert "Exit status: 1" in trace_output
    assert "test_math::test_total" in trace_output
    assert f"key={API_KEY}" not in trace_output
    assert API_KEY not in trace_output
    assert "trace 999 <redacted>" in trace_output
    assert "trace 0" not in trace_output
    root_output = attr_map(root)["traceloop.entity.output"]
    assert "Verification: failing" in root_output


def test_missing_metrics_omit_unknown_and_zero_values():
    received = []
    observer = RespanObserver(
        API_KEY,
        MODEL,
        "request",
        transport=httpx.MockTransport(lambda request: (received.append(request), httpx.Response(200))[1]),
    )
    observer.on_model_call(
        1,
        [{"role": "user", "content": "request"}],
        ChatResult("answer", [], prompt_tokens=None, completion_tokens=0),
    )
    observer.on_run_end(sample_outcome())
    attributes = attr_map(spans_from(json.loads(received[0].content))[1])
    assert "gen_ai.usage.prompt_tokens" not in attributes
    assert "gen_ai.usage.completion_tokens" not in attributes


def test_truncation_and_secret_redaction_apply_to_request_model_and_tool_output():
    received = []
    observer = RespanObserver(
        API_KEY,
        MODEL,
        f"request {API_KEY} sk-abcdefghijklmnop {('r' * 2100)}",
        transport=httpx.MockTransport(lambda request: (received.append(request), httpx.Response(200))[1]),
    )
    observer.on_model_call(
        1,
        [{"role": "user", "content": "m" * 5000}],
        ChatResult("o" * 5000, [], elapsed_seconds=1),
    )
    observer.on_tool_call(
        1,
        {
            "function": {
                "name": "apply_diff",
                "arguments": json.dumps({"path": "x", "diff": "d" * 3000}),
            }
        },
        ToolResult("c", "read_file", f"{API_KEY} sk-abcdefghijklmnop {'x' * 2100}", True, False),
        1,
        0.01,
    )
    observer.on_run_end(sample_outcome("done"))
    spans = spans_from(json.loads(received[0].content))
    root_attrs = attr_map(spans[0])
    model_attrs = attr_map(spans[1])
    tool_attrs = attr_map(spans[2])
    assert len(root_attrs["traceloop.entity.input"]) <= 2000
    assert "<redacted>" in root_attrs["traceloop.entity.input"]
    assert API_KEY not in root_attrs["traceloop.entity.input"]
    assert API_KEY not in model_attrs["traceloop.entity.input"]
    assert len(model_attrs["traceloop.entity.input"]) <= 4000
    assert len(model_attrs["traceloop.entity.output"]) <= 4000
    assert API_KEY not in tool_attrs["traceloop.entity.output"]
    assert "sk-abcdefghijklmnop" not in tool_attrs["traceloop.entity.output"]
    assert len(tool_attrs["traceloop.entity.output"]) <= 2000
    assert len(tool_attrs["traceloop.entity.input"]) <= 2000


def test_multiple_tools_parent_to_the_requesting_model_span():
    received = []
    observer = RespanObserver(
        API_KEY, MODEL, "request",
        transport=httpx.MockTransport(lambda request: (received.append(request), httpx.Response(200))[1]),
    )
    observer.on_model_call(1, [], ChatResult(None, [], elapsed_seconds=0.1))
    for idx in (1, 2):
        observer.on_tool_call(
            idx,
            {"function": {"name": "read_file", "arguments": "{}"}},
            ToolResult(str(idx), "read_file", "ok", True, False),
            1,
            0.02,
        )
    observer.on_run_end(sample_outcome())
    spans = spans_from(json.loads(received[0].content))
    assert spans[2]["parentSpanId"] == spans[1]["spanId"]
    assert spans[3]["parentSpanId"] == spans[1]["spanId"]


def test_send_errors_return_normally_and_record_status():
    cases = [
        (lambda _request: httpx.Response(500), 500),
        (lambda _request: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), "timeout"),
        (lambda _request: (_ for _ in ()).throw(httpx.ConnectError("offline")), "connection error: ConnectError"),
    ]
    for handler, expected in cases:
        observer = RespanObserver(
            API_KEY, MODEL, "request", transport=httpx.MockTransport(handler)
        )
        observer.on_run_end(sample_outcome())
        assert observer.last_status == expected


def test_on_run_end_posts_once():
    requests = []
    observer = RespanObserver(
        API_KEY,
        MODEL,
        "request",
        transport=httpx.MockTransport(lambda request: (requests.append(request), httpx.Response(200))[1]),
    )
    observer.on_run_end(sample_outcome())
    observer.on_run_end(sample_outcome())
    assert len(requests) == 1


def test_run_agent_integration_collects_root_model_and_tool_spans(tmp_path):
    (tmp_path / "note.txt").write_text("note", encoding="utf-8")
    settings = Settings(
        openrouter_api_key="not-used",
        openrouter_base_url="https://openrouter.invalid/api/v1",
        respan_api_key=API_KEY,
        default_model=MODEL,
        max_model_calls=5,
        test_timeout_seconds=5,
    )
    session = Session(MODEL, tmp_path, 5, settings=settings)
    read_call = {
        "id": "read-1",
        "type": "function",
        "function": {"name": "read_file", "arguments": '{"path":"note.txt"}'},
    }
    received = []
    observer = RespanObserver(
        API_KEY,
        MODEL,
        "read note",
        transport=httpx.MockTransport(lambda request: (received.append(request), httpx.Response(200))[1]),
    )
    outcome = run_agent(
        session,
        "read note",
        FakeChatClient([ChatResult(None, [read_call]), ChatResult("Here it is", [])]),
        confirm=lambda _prompt: True,
        observer=observer,
    )
    assert outcome.final_text == "Here it is"
    spans = spans_from(json.loads(received[0].content))
    assert [span["name"] for span in spans] == [
        "octopus agent run", "chat", "tool read_file", "chat"
    ]
