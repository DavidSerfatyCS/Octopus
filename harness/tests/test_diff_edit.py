"""Tests for diff-mode editing. No test touches the network."""

from __future__ import annotations

from pathlib import Path

import pytest

from octopus.client import ChatResult
from octopus.config import Settings
from octopus.diff_edit import handle_diff_request, parse_diff_reply
from octopus.fake_client import FakeChatClient
from octopus.prompts import DIFF_SYSTEM_PROMPT
from octopus.session import Session

MODEL = "test/model"
FILENAME = "story.txt"
ORIGINAL = "alpha\nbeta\ngamma\n"
PATCHED = "alpha\nBETA\ngamma\n"
DIFF = (
    f"--- a/{FILENAME}\n"
    f"+++ b/{FILENAME}\n"
    "@@ -1,3 +1,3 @@\n"
    " alpha\n"
    "-beta\n"
    "+BETA\n"
    " gamma\n"
)
BAD_DIFF = (
    f"--- a/{FILENAME}\n"
    f"+++ b/{FILENAME}\n"
    "@@ -1,2 +1,2 @@\n"
    " nope\n"
    "-beta\n"
    "+BETA\n"
)
WRONG_COUNTS_DIFF = (
    f"--- a/{FILENAME}\n"
    f"+++ b/{FILENAME}\n"
    "@@ -1,9 +1,9 @@\n"
    " alpha\n"
    "-beta\n"
    "+BETA\n"
    " gamma\n"
)
HEADERLESS_DIFF = (
    "@@ -1,3 +1,3 @@\n"
    " alpha\n"
    "-beta\n"
    "+BETA\n"
    " gamma\n"
)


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
    current_file: str | None = FILENAME,
) -> Session:
    return Session(
        model=MODEL,
        workspace=workspace,
        max_model_calls=max_model_calls,
        settings=make_settings(max_model_calls),
        model_calls=model_calls,
        current_file=current_file,
    )


def make_result(content: str, **overrides) -> ChatResult:
    return ChatResult(content=content, tool_calls=[], **overrides)


def make_fake(*contents: str) -> FakeChatClient:
    return FakeChatClient([make_result(content) for content in contents])


def write_original(workspace: Path, content: bytes = ORIGINAL.encode()) -> Path:
    target = workspace / FILENAME
    target.write_bytes(content)
    return target


def yes(_prompt: str) -> bool:
    return True


def no(_prompt: str) -> bool:
    return False


def test_happy_path_applies_diff_and_remembers_turn(tmp_path):
    target = write_original(tmp_path)
    session = make_session(tmp_path)
    fake = make_fake(DIFF)
    prompts: list[str] = []

    outcome = handle_diff_request(
        session, "make beta uppercase", fake, lambda prompt: prompts.append(prompt) or True
    )

    assert outcome.status == "applied"
    assert outcome.reason is None
    assert len(outcome.results) == 1
    assert target.read_bytes() == PATCHED.encode()
    assert session.model_calls == 1
    assert len(fake.calls) == 1
    assert prompts == [f"Apply this patch to {FILENAME}? [y/N]"]
    assert session.history == [
        {"role": "user", "content": "make beta uppercase"},
        {"role": "assistant", "content": "Patched story.txt (+1 -1 lines)."},
    ]
    assert session.current_file == FILENAME


def test_messages_carry_system_prompt_delimited_file_and_request(tmp_path):
    write_original(tmp_path)
    session = make_session(tmp_path)
    history = [
        {"role": "user", "content": "earlier"},
        {"role": "assistant", "content": "Patched story.txt (+1 -1 lines)."},
    ]
    session.history = [dict(message) for message in history]
    fake = make_fake(DIFF)

    handle_diff_request(session, "tweak it", fake, yes)

    messages = fake.calls[0]["messages"]
    assert messages[0]["role"] == "system"
    assert "unified diff" in messages[0]["content"]
    assert messages[1:3] == history
    request = messages[-1]
    assert request["role"] == "user"
    assert request["content"].startswith(f"Current content of {FILENAME}:")
    assert f"<<<FILE {FILENAME}>>>" in request["content"]
    assert f"<<<END FILE {FILENAME}>>>" in request["content"]
    assert ORIGINAL in request["content"]
    assert request["content"].endswith("Request: tweak it")


def test_fenced_diff_is_accepted(tmp_path):
    target = write_original(tmp_path)
    session = make_session(tmp_path)

    outcome = handle_diff_request(
        session, "uppercase beta", make_fake(f"```diff\n{DIFF}```"), yes
    )

    assert outcome.status == "applied"
    assert target.read_bytes() == PATCHED.encode()


def test_declined_patch_leaves_file_untouched(tmp_path):
    target = write_original(tmp_path)
    before = target.read_bytes()
    session = make_session(tmp_path)

    outcome = handle_diff_request(
        session, "uppercase beta", make_fake(DIFF), no
    )

    assert outcome.status == "declined"
    assert target.read_bytes() == before
    assert session.history == []


def test_file_changed_inside_confirm_is_stale(tmp_path, capsys):
    target = write_original(tmp_path)
    session = make_session(tmp_path)

    def confirm_after_change(_prompt: str) -> bool:
        target.write_bytes(b"changed elsewhere\n")
        return True

    outcome = handle_diff_request(
        session, "uppercase beta", make_fake(DIFF), confirm_after_change
    )

    output = capsys.readouterr().out
    assert outcome.status == "stale"
    assert target.read_bytes() == b"changed elsewhere\n"
    assert f"{FILENAME} changed since the model read it; patch not applied." in output
    assert session.history == []


def test_patch_failure_gets_one_correction_that_succeeds(tmp_path, capsys):
    target = write_original(tmp_path)
    session = make_session(tmp_path)
    fake = make_fake(BAD_DIFF, DIFF)

    outcome = handle_diff_request(session, "uppercase beta", fake, yes)

    output = capsys.readouterr().out
    assert outcome.status == "applied"
    assert session.model_calls == 2
    assert target.read_bytes() == PATCHED.encode()
    retry_messages = fake.calls[1]["messages"]
    assert any(
        message["role"] == "user" and "does not match the file" in message["content"]
        for message in retry_messages
    )
    assert "Model reply rejected:" in output


def test_format_error_gets_one_correction_that_succeeds(tmp_path):
    target = write_original(tmp_path)
    session = make_session(tmp_path)
    fake = make_fake("Here is the diff you asked for.", DIFF)

    outcome = handle_diff_request(session, "uppercase beta", fake, yes)

    assert outcome.status == "applied"
    assert session.model_calls == 2
    assert target.read_bytes() == PATCHED.encode()


def test_wrong_hunk_counts_are_still_applied(tmp_path):
    target = write_original(tmp_path)
    session = make_session(tmp_path)

    outcome = handle_diff_request(
        session, "uppercase beta", make_fake(WRONG_COUNTS_DIFF), yes
    )

    assert outcome.status == "applied"
    assert session.model_calls == 1
    assert target.read_bytes() == PATCHED.encode()


def test_headerless_diff_is_applied(tmp_path):
    target = write_original(tmp_path)
    session = make_session(tmp_path)

    outcome = handle_diff_request(
        session, "uppercase beta", make_fake(HEADERLESS_DIFF), yes
    )

    assert outcome.status == "applied"
    assert session.model_calls == 1
    assert target.read_bytes() == PATCHED.encode()


def test_rejected_reply_snippet_is_printed(tmp_path, capsys):
    write_original(tmp_path)
    session = make_session(tmp_path)
    fake = make_fake("first bad line\nsecond bad line", DIFF)

    outcome = handle_diff_request(session, "uppercase beta", fake, yes)

    output = capsys.readouterr().out
    assert outcome.status == "applied"
    assert "first bad line" in output
    assert "second bad line" in output


def test_rejected_reply_snippet_is_printed_after_the_retry(tmp_path, capsys):
    write_original(tmp_path)
    session = make_session(tmp_path)
    fake = make_fake("first bad line", "second bad line")

    outcome = handle_diff_request(session, "uppercase beta", fake, yes)

    output = capsys.readouterr().out
    assert outcome.status == "failed"
    assert "first bad line" in output
    assert "second bad line" in output


def test_rejected_reply_snippet_is_truncated(tmp_path, capsys):
    write_original(tmp_path)
    session = make_session(tmp_path)
    long_line = "x" * 150
    short_lines = [f"bad line {number:02d}" for number in range(1, 12)]
    reply = "\n".join([*short_lines, long_line, "hidden line 13"])
    fake = make_fake(reply, DIFF)

    outcome = handle_diff_request(session, "uppercase beta", fake, yes)

    output = capsys.readouterr().out
    assert outcome.status == "applied"
    assert "bad line 11" in output
    assert "x" * 100 + "..." in output
    assert "x" * 101 not in output
    assert "hidden line 13" not in output
    assert "\n...\n" in output


def test_two_bad_replies_leave_bytes_identical(tmp_path, capsys):
    target = write_original(tmp_path)
    before = target.read_bytes()
    session = make_session(tmp_path)
    fake = make_fake("not a diff", BAD_DIFF)

    outcome = handle_diff_request(session, "uppercase beta", fake, yes)

    output = capsys.readouterr().out
    assert outcome.status == "failed"
    assert outcome.reason is not None
    assert target.read_bytes() == before
    assert session.model_calls == 2
    assert len(fake.calls) == 2
    assert "Model reply rejected again:" in output
    assert session.history == []


def test_call_limit_reached_makes_no_client_call(tmp_path, capsys):
    target = write_original(tmp_path)
    before = target.read_bytes()
    session = make_session(tmp_path, max_model_calls=1, model_calls=1)
    fake = make_fake(DIFF)

    outcome = handle_diff_request(session, "uppercase beta", fake, yes)

    output = capsys.readouterr().out
    assert outcome.status == "limit"
    assert fake.calls == []
    assert session.model_calls == 1
    assert target.read_bytes() == before
    assert "limit 1" in output


def test_correction_retry_cannot_bypass_the_limit(tmp_path, capsys):
    target = write_original(tmp_path)
    before = target.read_bytes()
    session = make_session(tmp_path, max_model_calls=1)
    fake = make_fake(BAD_DIFF, DIFF)

    outcome = handle_diff_request(session, "uppercase beta", fake, yes)

    output = capsys.readouterr().out
    assert outcome.status == "limit"
    assert session.model_calls == 1
    assert len(fake.calls) == 1
    assert target.read_bytes() == before
    assert "correction retry would exceed" in output


def test_crlf_file_keeps_crlf(tmp_path):
    target = write_original(tmp_path, b"alpha\r\nbeta\r\ngamma\r\n")
    session = make_session(tmp_path)

    outcome = handle_diff_request(
        session, "uppercase beta", make_fake(DIFF), yes
    )

    assert outcome.status == "applied"
    assert target.read_bytes() == b"alpha\r\nBETA\r\ngamma\r\n"


@pytest.mark.parametrize("current_file", [None, "missing.txt"])
def test_no_existing_file_makes_no_model_call(tmp_path, capsys, current_file):
    session = make_session(tmp_path, current_file=current_file)
    fake = make_fake(DIFF)

    outcome = handle_diff_request(session, "edit it", fake, yes)

    output = capsys.readouterr().out
    assert outcome.status == "failed"
    assert fake.calls == []
    assert session.model_calls == 0
    assert "diff mode needs an existing file; create it in whole mode first" in output


def test_parse_rejects_reply_without_headers():
    with pytest.raises(ValueError) as excinfo:
        parse_diff_reply("just some prose")

    assert "unified diff" in str(excinfo.value)


def test_parse_accepts_a_headerless_hunk():
    body = "@@ -1 +1 @@\n-alpha\n+ALPHA\n"

    assert parse_diff_reply(body) == body.strip()


def test_diff_prompt_shows_one_space_context_and_flexible_context():
    assert "\n <context line>\n" in DIFF_SYSTEM_PROMPT
    assert "starts with exactly ONE space" in DIFF_SYSTEM_PROMPT
    assert "up to 3 lines of unchanged context" in DIFF_SYSTEM_PROMPT
    assert "fewer at the start or end of the file" in DIFF_SYSTEM_PROMPT
    assert "with 3 lines of unchanged context" not in DIFF_SYSTEM_PROMPT
