"""Tests for the OpenRouter chat client. No test touches the network."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable

import httpx
import pytest

from octopus.client import ChatResult, ModelError, chat
from octopus.config import Settings
from octopus.fake_client import FakeChatClient

SECRET = "sk-or-test-1234567890abcd"
BASE_URL = "https://openrouter.test/api/v1"
MODEL = "test/model"


def make_settings() -> Settings:
    return Settings(
        openrouter_api_key=SECRET,
        openrouter_base_url=BASE_URL,
        respan_api_key=None,
        default_model=MODEL,
        max_model_calls=3,
        test_timeout_seconds=5,
    )


def success_body(
    content: str | None = "hello",
    usage: dict | None = None,
    finish_reason: str | None = "stop",
) -> dict:
    body = {
        "id": "gen-1",
        "model": MODEL,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage is not None:
        body["usage"] = usage
    return body


def make_transport(
    responses: Iterable[httpx.Response | BaseException],
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    """Script responses (or exceptions) and record every request."""
    queue = list(responses)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if not queue:
            raise AssertionError("client made more requests than scripted")
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    return httpx.MockTransport(handler), requests


def make_sleep() -> tuple[Callable[[float], None], list[float]]:
    delays: list[float] = []

    def sleep(seconds: float) -> None:
        delays.append(seconds)

    return sleep, delays


def call(transport, sleep, **kwargs):
    return chat(
        make_settings(),
        MODEL,
        [{"role": "user", "content": "hi"}],
        transport=transport,
        sleep=sleep,
        **kwargs,
    )


def test_success_returns_content_usage_and_cost():
    transport, requests = make_transport(
        [
            httpx.Response(
                200,
                json=success_body(
                    usage={
                        "prompt_tokens": 11,
                        "completion_tokens": 7,
                        "cost": 0.00123,
                    }
                ),
            )
        ]
    )
    sleep, delays = make_sleep()

    result = call(transport, sleep)

    assert result.content == "hello"
    assert result.tool_calls == []
    assert result.finish_reason == "stop"
    assert result.prompt_tokens == 11
    assert result.completion_tokens == 7
    assert result.cost_usd == pytest.approx(0.00123)
    assert result.attempts == 1
    assert result.elapsed_seconds >= 0
    assert result.raw["id"] == "gen-1"
    assert delays == []

    request = requests[0]
    assert str(request.url) == f"{BASE_URL}/chat/completions"
    assert request.method == "POST"
    assert request.headers["Authorization"] == f"Bearer {SECRET}"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["HTTP-Referer"]
    assert request.headers["X-Title"] == "Octopus"

    body = json.loads(request.content)
    assert body["model"] == MODEL
    assert body["messages"] == [{"role": "user", "content": "hi"}]
    assert body["usage"] == {"include": True}
    assert "tools" not in body
    assert "max_tokens" not in body


def test_success_without_usage_reports_none():
    transport, _ = make_transport([httpx.Response(200, json=success_body())])
    sleep, _ = make_sleep()

    result = call(transport, sleep)

    assert result.prompt_tokens is None
    assert result.completion_tokens is None
    assert result.cost_usd is None


def test_empty_usage_object_reports_none():
    transport, _ = make_transport([httpx.Response(200, json=success_body(usage={}))])
    sleep, _ = make_sleep()

    result = call(transport, sleep)

    assert result.prompt_tokens is None
    assert result.cost_usd is None


def test_tools_and_max_tokens_are_passed_through():
    tools = [{"type": "function", "function": {"name": "read_file"}}]
    transport, requests = make_transport([httpx.Response(200, json=success_body())])
    sleep, _ = make_sleep()

    call(transport, sleep, tools=tools, max_tokens=64)

    body = json.loads(requests[0].content)
    assert body["tools"] == tools
    assert body["max_tokens"] == 64


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_retryable_status_then_success_uses_two_attempts(status):
    transport, requests = make_transport(
        [
            httpx.Response(status, json={"error": {"message": "try again"}}),
            httpx.Response(200, json=success_body()),
        ]
    )
    sleep, delays = make_sleep()

    result = call(transport, sleep)

    assert result.attempts == 2
    assert len(requests) == 2
    assert delays == [0.5]


def test_retries_exhausted_raise_after_three_attempts():
    transport, requests = make_transport(
        [httpx.Response(503, json={"error": {"message": "down"}})] * 3
    )
    sleep, delays = make_sleep()

    with pytest.raises(ModelError, match="HTTP 503"):
        call(transport, sleep)

    assert len(requests) == 3
    assert delays == [0.5, 1.0]


def test_no_retry_on_401():
    transport, requests = make_transport(
        [httpx.Response(401, json={"error": {"message": "no auth"}})]
    )
    sleep, delays = make_sleep()

    with pytest.raises(ModelError, match="API key"):
        call(transport, sleep)

    assert len(requests) == 1
    assert delays == []


def test_402_reports_insufficient_credits():
    transport, requests = make_transport(
        [httpx.Response(402, json={"error": {"message": "payment required"}})]
    )
    sleep, _ = make_sleep()

    with pytest.raises(ModelError, match="insufficient credits"):
        call(transport, sleep)

    assert len(requests) == 1


def test_404_reports_unknown_model():
    transport, _ = make_transport([httpx.Response(404, json={"error": {}})])
    sleep, _ = make_sleep()

    with pytest.raises(ModelError, match=f"Unknown model {MODEL!r}"):
        call(transport, sleep)


def test_400_includes_openrouter_message_on_one_line():
    transport, _ = make_transport(
        [
            httpx.Response(
                400,
                json={"error": {"message": "messages: first line\nsecond line"}},
            )
        ]
    )
    sleep, _ = make_sleep()

    with pytest.raises(ModelError) as excinfo:
        call(transport, sleep)

    text = str(excinfo.value)
    assert "Bad request (400)" in text
    assert "messages: first line second line" in text
    assert "\n" not in text


def test_malformed_json_raises_model_error():
    transport, _ = make_transport(
        [httpx.Response(200, content=b"this is not json", headers={"Content-Type": "text/plain"})]
    )
    sleep, _ = make_sleep()

    with pytest.raises(ModelError, match="not valid JSON"):
        call(transport, sleep)


@pytest.mark.parametrize(
    "body",
    [
        {"id": "gen-1"},
        {"choices": []},
        {"choices": "nope"},
    ],
)
def test_response_without_choices_raises_model_error(body):
    transport, _ = make_transport([httpx.Response(200, json=body)])
    sleep, _ = make_sleep()

    with pytest.raises(ModelError, match="did not include any choices"):
        call(transport, sleep)


def test_network_error_is_retried_then_raises():
    transport, requests = make_transport(
        [httpx.ConnectError("connection refused")] * 3
    )
    sleep, delays = make_sleep()

    with pytest.raises(ModelError, match="Network error"):
        call(transport, sleep)

    assert len(requests) == 3
    assert delays == [0.5, 1.0]


def test_timeout_is_retried_then_raises():
    transport, requests = make_transport([httpx.ReadTimeout("slow")] * 3)
    sleep, delays = make_sleep()

    with pytest.raises(ModelError, match="timed out"):
        call(transport, sleep)

    assert len(requests) == 3
    assert delays == [0.5, 1.0]


def test_network_error_then_success_recovers():
    transport, requests = make_transport(
        [httpx.ConnectError("blip"), httpx.Response(200, json=success_body())]
    )
    sleep, _ = make_sleep()

    result = call(transport, sleep)

    assert result.attempts == 2
    assert len(requests) == 2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"error": {"message": "bad request"}}),
        httpx.Response(401, json={"error": {"message": "bad key"}}),
        httpx.Response(402, json={"error": {"message": "no credits"}}),
        httpx.Response(404, json={"error": {"message": "no model"}}),
    ],
)
def test_api_key_never_appears_in_error_text(response):
    transport, _ = make_transport([response])
    sleep, _ = make_sleep()

    with pytest.raises(ModelError) as excinfo:
        call(transport, sleep)

    assert SECRET not in str(excinfo.value)


def test_api_key_echoed_by_server_is_redacted():
    transport, _ = make_transport(
        [
            httpx.Response(
                400,
                json={"error": {"message": f"invalid key {SECRET} supplied"}},
            )
        ]
    )
    sleep, _ = make_sleep()

    with pytest.raises(ModelError) as excinfo:
        call(transport, sleep)

    text = str(excinfo.value)
    assert SECRET not in text
    assert "<redacted>" in text


def test_elapsed_seconds_includes_backoff_sleep():
    transport, _ = make_transport(
        [
            httpx.Response(429, json={"error": {"message": "slow down"}}),
            httpx.Response(200, json=success_body()),
        ]
    )

    def sleep(_seconds: float) -> None:
        time.sleep(0.01)

    result = call(transport, sleep)

    assert result.attempts == 2
    assert result.elapsed_seconds >= 0.01


def test_fake_client_returns_scripted_results_in_order():
    first = ChatResult(content="one", tool_calls=[])
    second = ChatResult(content="two", tool_calls=[])
    fake = FakeChatClient([first, second])

    assert fake.chat(make_settings(), MODEL, []) is first
    assert fake.chat(make_settings(), MODEL, [{"role": "user", "content": "x"}]) is second
    assert len(fake.calls) == 2
    assert fake.calls[1]["model"] == MODEL


def test_fake_client_raises_when_script_runs_out():
    fake = FakeChatClient([])

    with pytest.raises(AssertionError, match="ran out"):
        fake.chat(make_settings(), MODEL, [])
