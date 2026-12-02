"""Tests for the offline tool-using agent loop."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from octopus.agent import run_agent
from octopus.client import ChatResult, ModelError
from octopus.config import Settings
from octopus.fake_client import FakeChatClient
from octopus.prompts import AGENT_SYSTEM_PROMPT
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


def make_settings() -> Settings:
    return Settings(
        openrouter_api_key="not-used-by-fake-client",
        openrouter_base_url="https://openrouter.invalid/api/v1",
        respan_api_key=None,
        default_model=MODEL,
        max_model_calls=5,
        test_timeout_seconds=5,
    )


def make_session(workspace: Path, max_model_calls: int = 5) -> Session:
    return Session(
        model=MODEL,
        workspace=workspace,
        max_model_calls=max_model_calls,
        settings=make_settings(),
    )


def make_reply(
    content: str | None = None,
    *tool_calls: dict,
    prompt_tokens: int | None = 2,
    completion_tokens: int | None = 3,
    cost_usd: float | None = 0.001,
    elapsed_seconds: float = 0.25,
) -> ChatResult:
    return ChatResult(
        content=content,
        tool_calls=list(tool_calls),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=cost_usd,
        elapsed_seconds=elapsed_seconds,
    )


def read_call(path: str = FILENAME, call_id: str = "read_1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "read_file", "arguments": json.dumps({"path": path})},
    }


def apply_call(call_id: str = "apply_1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "apply_diff",
            "arguments": json.dumps({"path": FILENAME, "diff": DIFF}),
        },
    }


def write_story(workspace: Path) -> Path:
    target = workspace / FILENAME
    target.write_bytes(ORIGINAL.encode())
    return target


def test_agent_reads_then_edits_and_sends_matching_tool_messages(tmp_path, capsys):
    target = write_story(tmp_path)
    session = make_session(tmp_path)
    read = read_call()
    apply = apply_call()
    client = FakeChatClient(
        [make_reply(None, read), make_reply(None, apply), make_reply("Done.")]
    )

    outcome = run_agent(session, "uppercase beta", client, confirm=lambda _: True)

    assert outcome.stop_reason == "finished"
    assert outcome.calls == 3
    assert outcome.final_text == "Done."
    assert outcome.edited_files == [FILENAME]
    assert target.read_bytes() == PATCHED.encode()
    messages = client.calls[1]["messages"]
    assert messages[0] == {"role": "system", "content": AGENT_SYSTEM_PROMPT}
    assert messages[1] == {"role": "user", "content": "uppercase beta"}
    assert messages[2] == {"role": "assistant", "content": None, "tool_calls": [read]}
    assert messages[3] == {
        "role": "tool",
        "tool_call_id": "read_1",
        "content": ORIGINAL,
    }
    second_messages = client.calls[2]["messages"]
    assert second_messages[4] == {
        "role": "assistant",
        "content": None,
        "tool_calls": [apply],
    }
    assert second_messages[5]["tool_call_id"] == apply["id"]
    assert client.calls[0]["tools"]
    output = capsys.readouterr().out
    assert "[call 1/5] model → read_file(path=story.txt)" in output
    assert "Stopped: finished" in output


def test_agent_executes_all_tool_calls_in_one_reply(tmp_path):
    write_story(tmp_path)
    (tmp_path / "other.txt").write_text("second file", encoding="utf-8")
    first = read_call(call_id="first")
    second = read_call("other.txt", call_id="second")
    client = FakeChatClient([make_reply(None, first, second), make_reply("Done")])

    outcome = run_agent(make_session(tmp_path), "inspect both", client, confirm=lambda _: True)

    assert outcome.stop_reason == "finished"
    assert len(outcome.tool_results) == 2
    next_messages = client.calls[1]["messages"]
    assert next_messages[2] == {
        "role": "assistant",
        "content": None,
        "tool_calls": [first, second],
    }
    assert [message["tool_call_id"] for message in next_messages[3:5]] == [
        "first",
        "second",
    ]


def test_tool_error_is_returned_and_model_can_recover(tmp_path):
    bad_read = read_call("../outside.txt", call_id="bad")
    client = FakeChatClient([make_reply(None, bad_read), make_reply("Recovered")])

    outcome = run_agent(make_session(tmp_path), "try a file", client, confirm=lambda _: True)

    assert outcome.stop_reason == "finished"
    assert outcome.tool_results[0].content.startswith("ERROR:")
    assert client.calls[1]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "bad",
        "content": outcome.tool_results[0].content,
    }


def test_declined_patch_leaves_file_unchanged_and_run_continues(tmp_path):
    target = write_story(tmp_path)
    before = target.read_bytes()
    client = FakeChatClient(
        [make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")]
    )

    outcome = run_agent(make_session(tmp_path), "uppercase beta", client, confirm=lambda _: False)

    assert outcome.stop_reason == "finished"
    assert len(outcome.tool_results) == 2
    assert outcome.tool_results[1].content.startswith("DECLINED:")
    assert target.read_bytes() == before
    assert len(client.calls) == 3


def test_model_error_is_returned_and_summary_is_printed(tmp_path, capsys):
    class BrokenClient:
        def chat(self, *_args, **_kwargs):
            raise ModelError("offline\ntry later")

    outcome = run_agent(make_session(tmp_path), "hello", BrokenClient(), confirm=lambda _: True)

    assert outcome.stop_reason == "model_error"
    assert outcome.calls == 1
    assert outcome.detail == "offline try later"
    output = capsys.readouterr().out
    assert "Stopped: model error: offline try later" in output
    assert "Calls: 1" in output


def test_unavailable_model_metrics_print_as_unavailable(tmp_path, capsys):
    client = FakeChatClient(
        [
            make_reply(
                "Done",
                prompt_tokens=None,
                completion_tokens=None,
                cost_usd=None,
                elapsed_seconds=1.5,
            )
        ]
    )

    run_agent(make_session(tmp_path), "hello", client, confirm=lambda _: True)

    output = capsys.readouterr().out
    assert "Tokens in/out: unavailable/unavailable" in output
    assert "Elapsed: 1.50 s | Cost: unavailable" in output


def test_run_counter_resets_while_session_total_accumulates(tmp_path):
    session = make_session(tmp_path, max_model_calls=3)

    first = run_agent(
        session, "first", FakeChatClient([make_reply("one")]), confirm=lambda _: True
    )
    second = run_agent(
        session, "second", FakeChatClient([make_reply("two")]), confirm=lambda _: True
    )

    assert first.calls == second.calls == 1
    assert session.model_calls == 2


def test_observer_receives_model_and_tool_events(tmp_path):
    write_story(tmp_path)

    class RecordingObserver:
        def __init__(self):
            self.model_events = []
            self.tool_events = []
            self.outcomes = []

        def on_model_call(self, index, messages, result):
            self.model_events.append((index, messages, result))

        def on_tool_call(self, index, tool_call, result, model_call_index, duration_seconds):
            self.tool_events.append((index, tool_call, result, model_call_index, duration_seconds))

        def on_run_end(self, outcome):
            self.outcomes.append(outcome)

    observer = RecordingObserver()
    client = FakeChatClient([make_reply(None, read_call()), make_reply("Done")])

    outcome = run_agent(
        make_session(tmp_path),
        "read it",
        client,
        confirm=lambda _: True,
        observer=observer,
    )

    assert outcome.stop_reason == "finished"
    assert [event[0] for event in observer.model_events] == [1, 2]
    assert [event[0] for event in observer.tool_events] == [1]
    assert observer.tool_events[0][3] == 1
    assert observer.tool_events[0][4] >= 0
    assert observer.outcomes == [outcome]
    assert observer.model_events[0][1][1] == {"role": "user", "content": "read it"}


def test_observer_errors_do_not_interrupt_agent(tmp_path):
    class BrokenObserver:
        def on_model_call(self, *_args):
            raise RuntimeError("observer unavailable")

        def on_tool_call(self, *_args):
            raise RuntimeError("observer unavailable")

        def on_run_end(self, *_args):
            raise RuntimeError("observer unavailable")

    client = FakeChatClient([make_reply(None, read_call()), make_reply("Done")])

    outcome = run_agent(
        make_session(tmp_path),
        "read a missing file",
        client,
        confirm=lambda _: True,
        observer=BrokenObserver(),
    )

    assert outcome.stop_reason == "finished"
    assert outcome.tool_results[0].content.startswith("ERROR:")


def test_tool_request_at_limit_is_not_executed(tmp_path, capsys):
    target = write_story(tmp_path)
    client = FakeChatClient([make_reply(None, read_call())])

    outcome = run_agent(
        make_session(tmp_path),
        "read story",
        client,
        confirm=lambda _: True,
        limit=1,
    )

    assert outcome.stop_reason == "call_limit"
    assert outcome.calls == 1
    assert outcome.tool_results == []
    assert target.read_bytes() == ORIGINAL.encode()
    assert len(client.calls) == 1
    assert "Limit: 1 | Calls: 1 | Stopped: call limit reached" in capsys.readouterr().out


def test_repeated_tool_requests_stop_at_limit_without_extra_model_call(tmp_path):
    write_story(tmp_path)
    client = FakeChatClient([make_reply(None, read_call()), make_reply(None, read_call())])

    outcome = run_agent(
        make_session(tmp_path),
        "keep reading",
        client,
        confirm=lambda _: True,
        limit=2,
    )

    assert outcome.stop_reason == "call_limit"
    assert outcome.calls == 2
    assert len(client.calls) == 2
    assert len(outcome.tool_results) == 1


def test_malformed_tool_call_shapes_return_errors_without_crashing(tmp_path):
    missing_function = {"id": "missing_function", "type": "function"}
    bad_arguments = {
        "id": "bad_arguments",
        "type": "function",
        "function": {"name": "read_file", "arguments": {"path": FILENAME}},
    }
    client = FakeChatClient(
        [make_reply(None, missing_function, bad_arguments), make_reply("Recovered")]
    )

    outcome = run_agent(make_session(tmp_path), "try tools", client, confirm=lambda _: True)

    assert outcome.stop_reason == "finished"
    assert [result.call_id for result in outcome.tool_results] == [
        "missing_function",
        "bad_arguments",
    ]
    assert all(result.content.startswith("ERROR:") for result in outcome.tool_results)


def test_non_list_tool_calls_stop_cleanly_as_model_error(tmp_path):
    malformed_reply = ChatResult(content=None, tool_calls="not-a-list")
    client = FakeChatClient([malformed_reply])

    outcome = run_agent(make_session(tmp_path), "hello", client, confirm=lambda _: True)

    assert outcome.stop_reason == "model_error"
    assert "expected a list" in outcome.detail


def test_missing_settings_raise_before_model_call_and_print_summary(tmp_path, capsys):
    session = make_session(tmp_path)
    session.settings = None
    client = FakeChatClient([])

    with pytest.raises(ValueError, match="Session settings are missing"):
        run_agent(session, "hello", client, confirm=lambda _: True)

    assert client.calls == []
    output = capsys.readouterr().out
    assert "Limit: 5 | Calls: 0 | Stopped: model error:" in output
