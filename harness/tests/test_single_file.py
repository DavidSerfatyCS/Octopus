"""Tests for the single-file proposal handler. No test touches the network."""

from __future__ import annotations

from pathlib import Path

import pytest

from octopus.client import ChatResult
from octopus.config import Settings
from octopus.fake_client import FakeChatClient
from octopus.session import Session
from octopus.single_file import (
    FileProposal,
    ReplyFormatError,
    handle_single_file_request,
    parse_file_reply,
)

MODEL = "test/model"
VALID = '{"filename": "portfolio.py", "content": "print(1)\\n"}'
VALID_PROPOSAL = FileProposal(filename="portfolio.py", content="print(1)\n")


def make_settings(max_model_calls: int = 3) -> Settings:
    return Settings(
        openrouter_api_key="sk-or-test-1234567890abcd",
        openrouter_base_url="https://openrouter.test/api/v1",
        respan_api_key=None,
        default_model=MODEL,
        max_model_calls=max_model_calls,
        test_timeout_seconds=5,
    )


def make_session(max_model_calls: int = 3, model_calls: int = 0) -> Session:
    return Session(
        model=MODEL,
        workspace=Path("."),
        max_model_calls=max_model_calls,
        settings=make_settings(max_model_calls),
        model_calls=model_calls,
    )


def make_result(content: str, **overrides) -> ChatResult:
    return ChatResult(content=content, tool_calls=[], **overrides)


def make_fake(*contents: str) -> FakeChatClient:
    return FakeChatClient([make_result(content) for content in contents])


def test_parse_plain_json():
    assert parse_file_reply(VALID) == VALID_PROPOSAL


def test_parse_accepts_literal_newline_in_content():
    # Some models put a real newline inside the JSON string instead of "\n".
    text = '{"filename": "portfolio.py", "content": "print(1)\nprint(2)\n"}'
    assert parse_file_reply(text) == FileProposal(
        filename="portfolio.py", content="print(1)\nprint(2)\n"
    )


@pytest.mark.parametrize(
    "text",
    [
        f"```\n{VALID}\n```",
        f"```json\n{VALID}\n```",
        f"  ```JSON\n{VALID}\n```  ",
    ],
)
def test_parse_fenced_json(text):
    assert parse_file_reply(text) == VALID_PROPOSAL


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("not json at all", "not valid JSON"),
        (f"Here is the file:\n{VALID}", "not valid JSON"),
        ('{"filename": "portfolio.py"}', "missing required key"),
        ('{"filename": "portfolio.py", "content": "x", "extra": 1}', "unexpected key"),
        ('{"filename": 1, "content": "x"}', '"filename" must be a string'),
        ('{"filename": "portfolio.py", "content": 2}', '"content" must be a string'),
        ('{"filename": "portfolio.py", "content": "   \\n"}', "must not be empty"),
        ('{"filename": "", "content": "print(1)"}', "must not be empty"),
        ('{"filename": "/tmp/portfolio.py", "content": "print(1)"}', "absolute"),
        ('{"filename": "sub/portfolio.py", "content": "print(1)"}', "path separator"),
        ('{"filename": "../portfolio.py", "content": "print(1)"}', '".."'),
        ('{"filename": "portfolio.txt", "content": "print(1)"}', '".py"'),
        ("[]", "JSON object"),
        (f"```javascript\n{VALID}\n```", "unsupported code fence"),
        (f"```json\n{VALID}", "not closed"),
    ],
)
def test_parse_rejects_bad_replies(text, reason):
    with pytest.raises(ReplyFormatError) as excinfo:
        parse_file_reply(text)
    assert reason in str(excinfo.value)


def test_valid_reply_shows_proposal_and_measurements(capsys):
    session = make_session()
    fake = make_fake(VALID)

    handle_single_file_request(session, "build a portfolio tracker", fake)

    output = capsys.readouterr().out
    assert "Proposed file: portfolio.py" in output
    assert "print(1)" in output
    assert "Tokens in/out:" in output
    assert "Elapsed:" in output
    assert "Cost:" in output
    assert session.model_calls == 1
    assert len(fake.calls) == 1
    assert session.history == []


def test_messages_start_with_system_prompt_and_end_with_request():
    session = make_session()
    history = [
        {"role": "user", "content": "earlier request"},
        {"role": "assistant", "content": "earlier reply"},
    ]
    session.history = [dict(message) for message in history]
    fake = make_fake(VALID)

    handle_single_file_request(session, "new request", fake)

    messages = fake.calls[0]["messages"]
    assert messages[0]["role"] == "system"
    assert "JSON" in messages[0]["content"]
    assert messages[1:3] == history
    assert messages[-1] == {"role": "user", "content": "new request"}
    assert session.history == history


def test_bad_reply_gets_one_correction_and_then_succeeds(capsys):
    session = make_session()
    fake = make_fake("this is not JSON", VALID)

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert session.model_calls == 2
    assert len(fake.calls) == 2
    retry_messages = fake.calls[1]["messages"]
    assert any(
        message["role"] == "user" and "not valid JSON" in message["content"]
        for message in retry_messages
    )
    assert "Model reply rejected: reply is not valid JSON." in output
    assert "Proposed file: portfolio.py" in output


def test_two_bad_replies_stop_with_the_reason(capsys):
    session = make_session()
    fake = make_fake("not JSON", "still not JSON")

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert session.model_calls == 2
    assert len(fake.calls) == 2
    assert "Model reply rejected again: reply is not valid JSON." in output
    assert "Proposed file" not in output


def test_limit_reached_makes_no_client_call(capsys):
    session = make_session(max_model_calls=1, model_calls=1)
    fake = make_fake(VALID)

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert fake.calls == []
    assert session.model_calls == 1
    assert "limit 1" in output
    assert "1 used" in output
    assert "not sent" in output


def test_correction_retry_cannot_bypass_the_limit(capsys):
    session = make_session(max_model_calls=1)
    fake = make_fake("not JSON", VALID)

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert session.model_calls == 1
    assert len(fake.calls) == 1
    assert "Model reply rejected: reply is not valid JSON." in output
    assert "limit 1" in output
    assert "1 used" in output
    assert "correction retry would exceed" in output
    assert "Proposed file" not in output


def test_measurements_show_unavailable_for_missing_values(capsys):
    session = make_session()
    result = make_result(
        VALID,
        prompt_tokens=10,
        completion_tokens=None,
        cost_usd=None,
        elapsed_seconds=0.5,
    )
    fake = FakeChatClient([result])

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert "Tokens in/out: 10/unavailable" in output
    assert "Elapsed: 0.50 s" in output
    assert "Cost: unavailable" in output


def test_measurements_include_tokens_and_cost_when_present(capsys):
    session = make_session()
    result = make_result(
        VALID,
        prompt_tokens=10,
        completion_tokens=20,
        cost_usd=0.0,
        elapsed_seconds=1.5,
    )
    fake = FakeChatClient([result])

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert "Tokens in/out: 10/20" in output
    assert "Elapsed: 1.50 s" in output
    assert "Cost: $0.000000" in output
