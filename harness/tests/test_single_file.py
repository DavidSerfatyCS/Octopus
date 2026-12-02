"""Tests for the single-file proposal handler. No test touches the network."""

from __future__ import annotations

import json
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
FOLLOW_UP = '{"filename": "portfolio.py", "content": "print(2)\\n"}'
RENAMED = '{"filename": "other.py", "content": "print(3)\\n"}'


def make_settings(max_model_calls: int = 3) -> Settings:
    return Settings(
        openrouter_api_key="sk-or-test-1234567890abcd",
        openrouter_base_url="https://openrouter.test/api/v1",
        respan_api_key=None,
        default_model=MODEL,
        max_model_calls=max_model_calls,
        test_timeout_seconds=5,
    )


def make_session(
    workspace: Path,
    max_model_calls: int = 3,
    model_calls: int = 0,
) -> Session:
    return Session(
        model=MODEL,
        workspace=workspace,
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


def test_valid_reply_shows_proposal_and_measurements(capsys, tmp_path):
    session = make_session(tmp_path)
    fake = make_fake(VALID)

    handle_single_file_request(session, "build a portfolio tracker", fake)

    output = capsys.readouterr().out
    written = tmp_path / "portfolio.py"
    assert written.read_text(encoding="utf-8") == "print(1)\n"
    assert "Proposed file: portfolio.py" in output
    assert "print(1)" in output
    assert "Created portfolio.py (9 bytes)" in output
    assert "Tokens in/out:" in output
    assert "Elapsed:" in output
    assert "Cost:" in output
    assert session.model_calls == 1
    assert len(fake.calls) == 1
    assert session.current_file == "portfolio.py"
    assert session.history == [
        {"role": "user", "content": "build a portfolio tracker"},
        {"role": "assistant", "content": "Wrote portfolio.py (9 bytes)."},
    ]


def test_existing_file_is_updated_without_appending(capsys, tmp_path):
    target = tmp_path / "portfolio.py"
    target.write_text("old = 1\n", encoding="utf-8")
    session = make_session(tmp_path)
    fake = make_fake(VALID)

    handle_single_file_request(session, "rewrite it", fake)

    output = capsys.readouterr().out
    assert target.read_text(encoding="utf-8") == "print(1)\n"
    assert "Updated portfolio.py (9 bytes)" in output


def test_messages_start_with_system_prompt_and_end_with_request(tmp_path):
    session = make_session(tmp_path)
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
    assert session.history == [
        *history,
        {"role": "user", "content": "new request"},
        {"role": "assistant", "content": "Wrote portfolio.py (9 bytes)."},
    ]


def test_bad_reply_gets_one_correction_and_then_succeeds(capsys, tmp_path):
    session = make_session(tmp_path)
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


def test_two_bad_replies_stop_with_the_reason(capsys, tmp_path):
    session = make_session(tmp_path)
    fake = make_fake("not JSON", "still not JSON")

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert session.model_calls == 2
    assert len(fake.calls) == 2
    assert "Model reply rejected again: reply is not valid JSON." in output
    assert "Proposed file" not in output


def test_limit_reached_makes_no_client_call(capsys, tmp_path):
    session = make_session(tmp_path, max_model_calls=1, model_calls=1)
    fake = make_fake(VALID)

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert fake.calls == []
    assert session.model_calls == 1
    assert "limit 1" in output
    assert "1 used" in output
    assert "not sent" in output


def test_correction_retry_cannot_bypass_the_limit(capsys, tmp_path):
    session = make_session(tmp_path, max_model_calls=1)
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


def test_measurements_show_unavailable_for_missing_values(capsys, tmp_path):
    session = make_session(tmp_path)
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


def test_measurements_include_tokens_and_cost_when_present(capsys, tmp_path):
    session = make_session(tmp_path)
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


def test_workspace_error_prints_one_red_line_and_writes_nothing(capsys, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("keep me\n", encoding="utf-8")
    try:
        (workspace / "portfolio.py").symlink_to(outside)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"this OS cannot create symlinks: {exc}")

    session = make_session(workspace)
    fake = make_fake(VALID)

    handle_single_file_request(session, "build it", fake)

    output = capsys.readouterr().out
    assert "Write rejected:" in output
    assert "escapes the workspace" in output
    assert "Created portfolio.py" not in output
    assert outside.read_text(encoding="utf-8") == "keep me\n"
    assert session.history == []
    assert session.current_file is None


def test_short_preview_shows_only_thirty_lines(capsys, tmp_path):
    content = "".join(f"value_{i:02d} = {i}\n" for i in range(40))
    reply = json.dumps({"filename": "big.py", "content": content})
    session = make_session(tmp_path)

    handle_single_file_request(session, "build it", make_fake(reply))

    output = capsys.readouterr().out
    assert "value_29 = 29" in output
    assert "value_30 = 30" not in output
    assert "... 10 more lines (full file written to big.py)" in output
    # The preview is shortened, the written file is not.
    assert (tmp_path / "big.py").read_text(encoding="utf-8") == content


def test_full_preview_shows_every_line(capsys, tmp_path):
    content = "".join(f"value_{i:02d} = {i}\n" for i in range(40))
    reply = json.dumps({"filename": "big.py", "content": content})
    session = make_session(tmp_path)
    session.preview_mode = "full"

    handle_single_file_request(session, "build it", make_fake(reply))

    output = capsys.readouterr().out
    assert "value_00 = 0" in output
    assert "value_39 = 39" in output
    assert "more lines" not in output


def test_preview_message_is_omitted_at_exactly_thirty_lines(capsys, tmp_path):
    content = "".join(f"value_{i:02d} = {i}\n" for i in range(30))
    reply = json.dumps({"filename": "exact.py", "content": content})
    session = make_session(tmp_path)

    handle_single_file_request(session, "build it", make_fake(reply))

    output = capsys.readouterr().out
    assert "value_29 = 29" in output
    assert "more lines" not in output


def test_follow_up_sends_current_file_content(tmp_path):
    session = make_session(tmp_path, max_model_calls=5)
    fake = make_fake(VALID, FOLLOW_UP)

    handle_single_file_request(session, "build it", fake)
    handle_single_file_request(session, "make it print 2", fake)

    messages = fake.calls[1]["messages"]
    assert messages[0]["role"] == "system"
    assert messages[1:3] == [
        {"role": "user", "content": "build it"},
        {"role": "assistant", "content": "Wrote portfolio.py (9 bytes)."},
    ]
    request = messages[-1]
    assert request["role"] == "user"
    assert request["content"].startswith("Current content of portfolio.py:")
    assert "<<<FILE portfolio.py>>>" in request["content"]
    assert "print(1)\n" in request["content"]
    assert request["content"].endswith("Request: make it print 2")
    assert session.current_file == "portfolio.py"
    assert len(session.history) == 4


def test_follow_up_sends_the_file_as_it_is_on_disk(tmp_path):
    session = make_session(tmp_path, max_model_calls=5)
    fake = make_fake(VALID, FOLLOW_UP)

    handle_single_file_request(session, "build it", fake)
    (tmp_path / "portfolio.py").write_text("print(99)\n", encoding="utf-8")
    handle_single_file_request(session, "make it print 2", fake)

    request = fake.calls[1]["messages"][-1]["content"]
    assert "print(99)\n" in request
    assert "print(1)\n" not in request


def test_deleted_file_is_treated_as_a_fresh_request(capsys, tmp_path):
    session = make_session(tmp_path, max_model_calls=5)
    fake = make_fake(VALID, FOLLOW_UP)

    handle_single_file_request(session, "build it", fake)
    (tmp_path / "portfolio.py").unlink()
    handle_single_file_request(session, "start over", fake)

    output = capsys.readouterr().out
    assert "portfolio.py is no longer readable" in output
    assert fake.calls[1]["messages"][-1] == {
        "role": "user",
        "content": "start over",
    }
    # The successful fresh reply recreates the file and becomes current again.
    assert session.current_file == "portfolio.py"
    assert len(session.history) == 4


def test_follow_up_with_a_different_filename_gets_one_correction(capsys, tmp_path):
    session = make_session(tmp_path, max_model_calls=5)
    fake = make_fake(VALID, RENAMED, FOLLOW_UP)

    handle_single_file_request(session, "build it", fake)
    handle_single_file_request(session, "make it print 2", fake)

    output = capsys.readouterr().out
    assert session.model_calls == 3
    assert "Model reply rejected:" in output
    assert "must keep the filename" in output
    retry_messages = fake.calls[2]["messages"]
    assert any(
        message["role"] == "user"
        and "must keep the filename" in message["content"]
        for message in retry_messages
    )
    assert (tmp_path / "portfolio.py").read_text(encoding="utf-8") == "print(2)\n"
    assert not (tmp_path / "other.py").exists()
    assert session.current_file == "portfolio.py"


def test_failed_follow_up_leaves_history_unchanged(capsys, tmp_path):
    session = make_session(tmp_path, max_model_calls=5)
    fake = make_fake(VALID, "not JSON", "still not JSON")

    handle_single_file_request(session, "build it", fake)
    history_before = [dict(message) for message in session.history]
    handle_single_file_request(session, "change it", fake)

    output = capsys.readouterr().out
    assert "Model reply rejected again" in output
    assert session.history == history_before
    assert session.current_file == "portfolio.py"
    assert (tmp_path / "portfolio.py").read_text(encoding="utf-8") == "print(1)\n"


def test_outcome_is_applied_after_a_successful_write(tmp_path):
    session = make_session(tmp_path)
    fake = make_fake(VALID)

    outcome = handle_single_file_request(session, "build it", fake)

    assert outcome.status == "applied"
    assert outcome.reason is None
    assert len(outcome.results) == len(fake.calls) == 1


def test_outcome_is_applied_after_one_correction(tmp_path):
    session = make_session(tmp_path)
    fake = make_fake("not JSON", VALID)

    outcome = handle_single_file_request(session, "build it", fake)

    assert outcome.status == "applied"
    assert outcome.reason is None
    assert len(outcome.results) == len(fake.calls) == 2


def test_outcome_failed_after_two_bad_replies(tmp_path):
    session = make_session(tmp_path)
    fake = make_fake("not JSON", "still not JSON")

    outcome = handle_single_file_request(session, "build it", fake)

    assert outcome.status == "failed"
    assert outcome.reason is not None
    assert "not valid JSON" in outcome.reason
    assert len(outcome.results) == len(fake.calls) == 2
    assert not (tmp_path / "portfolio.py").exists()


def test_outcome_failed_when_the_write_is_rejected(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("keep me\n", encoding="utf-8")
    try:
        (workspace / "portfolio.py").symlink_to(outside)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"this OS cannot create symlinks: {exc}")

    session = make_session(workspace)
    fake = make_fake(VALID)

    outcome = handle_single_file_request(session, "build it", fake)

    assert outcome.status == "failed"
    assert outcome.reason is not None
    assert "escapes the workspace" in outcome.reason
    assert len(outcome.results) == len(fake.calls) == 1
    assert outside.read_text(encoding="utf-8") == "keep me\n"


def test_outcome_is_limit_when_the_request_is_not_sent(tmp_path):
    session = make_session(tmp_path, max_model_calls=1, model_calls=1)
    fake = make_fake(VALID)

    outcome = handle_single_file_request(session, "build it", fake)

    assert outcome.status == "limit"
    assert outcome.reason is not None
    assert outcome.results == []
    assert len(outcome.results) == len(fake.calls) == 0


def test_outcome_is_limit_when_the_correction_is_blocked(tmp_path):
    session = make_session(tmp_path, max_model_calls=1)
    fake = make_fake("not JSON", VALID)

    outcome = handle_single_file_request(session, "build it", fake)

    assert outcome.status == "limit"
    assert outcome.reason is not None
    assert len(outcome.results) == len(fake.calls) == 1
    assert not (tmp_path / "portfolio.py").exists()
