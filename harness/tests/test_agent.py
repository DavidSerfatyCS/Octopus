"""Tests for the offline tool-using agent loop."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from octopus.agent import _describe_tool_call, run_agent
from octopus.client import ChatResult, ModelError
from octopus.config import Settings
from octopus.fake_client import FakeChatClient
from octopus.prompts import AGENT_SYSTEM_PROMPT, AGENT_TEST_SYSTEM_PROMPT
from octopus.session import Session
from octopus.testrunner import TestFailure, TestReport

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


def run_tests_call(call_id: str = "tests_1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "run_tests", "arguments": "{}"},
    }


def make_test_report(status: str, *, exit_code: int | None = 0) -> TestReport:
    failures = (
        [TestFailure("test_story::test_expected", "expected BETA")]
        if status == "failed"
        else []
    )
    return TestReport(
        status, "python -m pytest", 5, passed=1 if status == "passed" else 0,
        failed=1 if status == "failed" else 0, failures=failures,
        exit_code=exit_code, output=f"pytest {status}",
        reason="runner unavailable" if status == "could_not_run" else None,
    )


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


def test_tests_run_tool_and_post_edit_rerun_are_reported_with_matching_ids(
    tmp_path, capsys
):
    write_story(tmp_path)
    read, explicit_test, apply = read_call(), run_tests_call(), apply_call()
    client = FakeChatClient(
        [make_reply(None, read), make_reply(None, explicit_test),
         make_reply(None, apply), make_reply("Fixed and verified.")]
    )
    reports = iter([make_test_report("failed", exit_code=1), make_test_report("passed")])
    ran = []

    def runner():
        ran.append(True)
        return next(reports)

    outcome = run_agent(
        make_session(tmp_path), "uppercase beta", client, confirm=lambda _: True,
        test_runner=runner,
    )

    assert outcome.verification == "verified"
    assert outcome.last_test_report.status == "passed"
    assert len(ran) == 2
    model_messages = client.calls[-1]["messages"]
    explicit_message = next(m for m in model_messages if m.get("tool_call_id") == "tests_1")
    edit_message = next(m for m in model_messages if m.get("tool_call_id") == "apply_1")
    assert "Exit status: 1" in explicit_message["content"]
    assert "test_story::test_expected" in explicit_message["content"]
    assert "expected BETA" in explicit_message["content"]
    assert "Harness test run after edit" in edit_message["content"]
    assert "Status: passed" in edit_message["content"]
    assert outcome.tool_results[-1].call_id == "apply_1"
    assert "Verification: verified" in capsys.readouterr().out
    assert AGENT_TEST_SYSTEM_PROMPT in client.calls[0]["messages"][0]["content"]
    assert [t["function"]["name"] for t in client.calls[0]["tools"]] == [
        "read_file", "apply_diff", "run_tests"
    ]


def test_auto_test_run_notifies_observer_once_and_prints_clear_event(tmp_path, capsys):
    write_story(tmp_path)
    explicit_test = run_tests_call()
    client = FakeChatClient([
        make_reply(None, read_call()),
        make_reply(None, explicit_test),
        make_reply(None, apply_call()),
        make_reply("Done"),
    ])

    class Observer:
        def __init__(self):
            self.tool_events = []
            self.test_events = []

        def on_model_call(self, *_args):
            pass

        def on_tool_call(self, index, call, result, model_call_index, duration):
            self.tool_events.append(call["function"]["name"])

        def on_test_run(self, report, model_call_index, duration):
            self.test_events.append((report, model_call_index, duration))

        def on_run_end(self, _outcome):
            pass

    observer = Observer()
    reports = []

    def runner():
        report = make_test_report("passed")
        reports.append(report)
        return report

    outcome = run_agent(
        make_session(tmp_path), "edit", client, confirm=lambda _: True,
        observer=observer, test_runner=runner,
    )

    assert outcome.verification == "verified"
    assert len(reports) == 2  # Explicit tool and automatic rerun.
    assert observer.tool_events.count("run_tests") == 1
    assert len(observer.test_events) == 1
    assert observer.test_events[0][0] is reports[-1]
    assert observer.test_events[0][1] == 3
    assert observer.test_events[0][2] >= 0
    output = capsys.readouterr().out
    assert "run_tests()" in output
    assert "running the full test suite after the edit" in output


def test_tool_event_format_keeps_other_tools_and_marks_invalid_run_tests():
    assert _describe_tool_call(run_tests_call()) == "run_tests()"
    invalid = run_tests_call()
    invalid["function"]["arguments"] = '{"unexpected": true}'
    assert _describe_tool_call(invalid) == "run_tests(invalid arguments)"
    assert _describe_tool_call(read_call("story.txt")) == "read_file(path=story.txt)"
    assert _describe_tool_call(apply_call()) == "apply_diff(path=story.txt)"


def test_two_successful_edits_in_one_model_reply_trigger_one_suite_run(tmp_path):
    write_story(tmp_path)
    (tmp_path / "other.txt").write_text("before\n", encoding="utf-8")
    other_diff = DIFF.replace(FILENAME, "other.txt").replace("beta", "before").replace("BETA", "after")
    second_edit = {
        "id": "apply_2", "type": "function", "function": {
            "name": "apply_diff", "arguments": json.dumps({"path": "other.txt", "diff": other_diff})
        }
    }
    client = FakeChatClient([
        make_reply(None, read_call()),
        make_reply(None, apply_call(), second_edit),
        make_reply("Done"),
    ])
    calls = []
    outcome = run_agent(
        make_session(tmp_path), "edit both", client, confirm=lambda _: True,
        test_runner=lambda: (calls.append(1), make_test_report("passed"))[1],
    )
    assert outcome.verification == "verified"
    assert calls == [1]


def test_repair_loop_can_apply_two_edits_and_verify_latest_edit(tmp_path):
    target = write_story(tmp_path)
    second_diff = DIFF.replace("-beta", "-BETA").replace("+BETA", "+Beta")
    second_apply = {
        "id": "apply_2", "type": "function", "function": {
            "name": "apply_diff",
            "arguments": json.dumps({"path": FILENAME, "diff": second_diff}),
        }
    }
    client = FakeChatClient([
        make_reply(None, read_call()),
        make_reply(None, run_tests_call()),
        make_reply(None, apply_call()),
        make_reply(None, second_apply),
        make_reply("Fixed both issues."),
    ])
    reports = iter([
        make_test_report("failed", exit_code=1),
        make_test_report("failed", exit_code=1),
        make_test_report("passed"),
    ])
    outcome = run_agent(
        make_session(tmp_path), "fix both issues", client, confirm=lambda _: True,
        test_runner=lambda: next(reports),
    )
    assert outcome.verification == "verified"
    assert target.read_bytes() == b"alpha\nBeta\ngamma\n"
    assert outcome.last_test_report.status == "passed"


def test_failing_post_edit_suite_at_call_limit_stays_failing(tmp_path):
    write_story(tmp_path)
    read, apply = read_call(), apply_call()
    client = FakeChatClient([
        make_reply(None, read), make_reply(None, apply),
        make_reply(None, run_tests_call("last_call_tool")),
    ])
    outcome = run_agent(
        make_session(tmp_path, max_model_calls=3), "edit", client,
        confirm=lambda _: True, test_runner=lambda: make_test_report("failed", exit_code=1),
    )
    assert outcome.stop_reason == "call_limit"
    assert outcome.calls == 3
    assert outcome.verification == "failing"
    assert len(outcome.tool_results) == 2
    assert "last_call_tool" not in [r.call_id for r in outcome.tool_results]


@pytest.mark.parametrize("status", ["no_tests", "could_not_run", "timeout"])
def test_non_successful_test_status_does_not_verify_edit(tmp_path, status):
    write_story(tmp_path)
    client = FakeChatClient([make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")])
    outcome = run_agent(
        make_session(tmp_path), "edit", client, confirm=lambda _: True,
        test_runner=lambda: make_test_report(status, exit_code=None),
    )
    assert outcome.verification == "unverified"
    assert outcome.last_test_report.status == status


def test_test_runner_exception_becomes_unverified_report(tmp_path):
    write_story(tmp_path)
    client = FakeChatClient([make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")])

    def broken_runner():
        raise RuntimeError("boom")

    outcome = run_agent(
        make_session(tmp_path), "edit", client, confirm=lambda _: True,
        test_runner=broken_runner,
    )
    assert outcome.verification == "unverified"
    assert outcome.last_test_report.status == "could_not_run"
    assert "RuntimeError" in outcome.last_test_report.reason


def test_test_source_change_during_run_invalidates_pass_report(tmp_path):
    write_story(tmp_path)
    client = FakeChatClient([make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")])

    def mutating_runner():
        tests = tmp_path / "tests"
        tests.mkdir()
        (tests / "test_added.py").write_text("def test_bad(): pass", encoding="utf-8")
        return make_test_report("passed")

    outcome = run_agent(
        make_session(tmp_path), "edit", client, confirm=lambda _: True,
        test_runner=mutating_runner,
    )
    assert outcome.verification == "unverified"
    assert outcome.last_test_report.status == "could_not_run"
    assert "changed during this agent run" in outcome.last_test_report.reason


def test_test_source_change_before_verification_prevents_runner(tmp_path):
    write_story(tmp_path)
    runs = []
    client = FakeChatClient([
        make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")
    ])

    def confirm(_prompt):
        tests = tmp_path / "tests"
        tests.mkdir()
        (tests / "test_changed.py").write_text("def test_new(): pass", encoding="utf-8")
        return True

    outcome = run_agent(
        make_session(tmp_path), "edit", client, confirm=confirm,
        test_runner=lambda: (runs.append(True), make_test_report("passed"))[1],
    )
    assert outcome.verification == "unverified"
    assert outcome.last_test_report.status == "could_not_run"
    assert "tests were not run" in outcome.last_test_report.reason
    assert runs == []


def test_declined_edit_and_no_edit_have_expected_verification(tmp_path):
    write_story(tmp_path)
    client = FakeChatClient([make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")])
    calls = []
    outcome = run_agent(
        make_session(tmp_path), "edit", client, confirm=lambda _: False,
        test_runner=lambda: (calls.append(1), make_test_report("passed"))[1],
    )
    assert outcome.verification == "not_needed"
    assert calls == []

    no_edit = run_agent(
        make_session(tmp_path), "hello", FakeChatClient([make_reply("Hi")]),
        confirm=lambda _: True, test_runner=lambda: pytest.fail("must not run"),
    )
    assert no_edit.verification == "not_needed"


def test_successful_edit_without_test_runner_is_unverified(tmp_path):
    write_story(tmp_path)
    client = FakeChatClient([make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")])
    outcome = run_agent(make_session(tmp_path), "edit", client, confirm=lambda _: True)
    assert outcome.verification == "unverified"
    assert outcome.last_test_report is None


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

        def on_test_run(self, *_args):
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


def test_raising_automatic_test_observer_does_not_interrupt_edit_or_run(tmp_path):
    target = write_story(tmp_path)

    class BrokenTestObserver:
        def on_model_call(self, *_args):
            pass

        def on_tool_call(self, *_args):
            pass

        def on_test_run(self, *_args):
            raise RuntimeError("trace sink unavailable")

        def on_run_end(self, *_args):
            pass

    client = FakeChatClient(
        [make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")]
    )
    outcome = run_agent(
        make_session(tmp_path), "edit", client, confirm=lambda _: True,
        observer=BrokenTestObserver(),
        test_runner=lambda: make_test_report("passed"),
    )
    assert target.read_bytes() == PATCHED.encode()
    assert outcome.verification == "verified"


def test_old_observer_without_test_callback_remains_compatible(tmp_path):
    write_story(tmp_path)

    class OlderObserver:
        def on_model_call(self, *_args):
            pass

        def on_tool_call(self, *_args):
            pass

        def on_run_end(self, *_args):
            pass

    client = FakeChatClient(
        [make_reply(None, read_call()), make_reply(None, apply_call()), make_reply("Done")]
    )
    outcome = run_agent(
        make_session(tmp_path), "edit", client, confirm=lambda _: True,
        observer=OlderObserver(), test_runner=lambda: make_test_report("passed"),
    )
    assert outcome.verification == "verified"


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
