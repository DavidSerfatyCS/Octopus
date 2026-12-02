"""Tests for workspace tools. No test touches the network."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from octopus.session import Session
from octopus.tools import (
    MAX_DIFF_CHARACTERS,
    MAX_READ_CHARACTERS,
    RUN_TESTS_TOOL,
    TOOL_DEFINITIONS,
    ToolState,
    execute_tool_call,
    snapshot_test_files,
)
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


def make_session(workspace: Path) -> Session:
    return Session(model=MODEL, workspace=workspace, max_model_calls=3)


def make_call(name: str, arguments: object, call_id: str = "call_1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def read_call(path: str = FILENAME, call_id: str = "call_1") -> dict:
    return make_call("read_file", {"path": path}, call_id)


def apply_call(diff: str = DIFF, path: str = FILENAME, call_id: str = "call_1") -> dict:
    return make_call("apply_diff", {"path": path, "diff": diff}, call_id)


def write_story(workspace: Path, content: bytes = ORIGINAL.encode()) -> Path:
    target = workspace / FILENAME
    target.write_bytes(content)
    return target


def test_tool_definitions_have_strict_schemas_and_model_guidance():
    assert [item["function"]["name"] for item in TOOL_DEFINITIONS] == [
        "read_file",
        "apply_diff",
    ]
    for item in TOOL_DEFINITIONS:
        function = item["function"]
        parameters = function["parameters"]
        assert parameters["type"] == "object"
        assert parameters["additionalProperties"] is False
        assert parameters["required"]
        assert "relative to the workspace" in function["description"]
    assert "Read a file before diffing" in TOOL_DEFINITIONS[0]["function"]["description"]
    assert "exactly as read" in TOOL_DEFINITIONS[1]["function"]["description"]


def test_run_tests_schema_has_no_arguments_and_tool_is_only_enabled_by_runner(tmp_path):
    schema = RUN_TESTS_TOOL["function"]["parameters"]
    assert schema == {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }
    call = make_call("run_tests", {}, "test_call")
    unavailable = execute_tool_call(
        make_session(tmp_path), call, ToolState(), lambda _: True
    )
    assert unavailable.content.startswith("ERROR:")

    report = TestReport(
        "failed",
        "python -m pytest -q",
        12,
        failed=1,
        failures=[TestFailure("test_demo::test_bad", "expected 2")],
        exit_code=1,
        output="pytest detail",
    )
    calls = []
    result = execute_tool_call(
        make_session(tmp_path),
        call,
        ToolState(),
        lambda _: True,
        test_runner=lambda: (calls.append(True), report)[1],
    )
    malformed = execute_tool_call(
        make_session(tmp_path),
        make_call("run_tests", {"timeout": 999}, "bad"),
        ToolState(),
        lambda _: True,
        test_runner=lambda: report,
    )

    assert result.call_id == "test_call"
    assert result.test_report is report
    assert "Command: python -m pytest -q" in result.content
    assert "Exit status: 1" in result.content
    assert "test_demo::test_bad" in result.content
    assert "expected 2" in result.content
    assert "pytest detail" in result.content
    assert calls == [True]
    assert malformed.content.startswith("ERROR:")


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_case.py",
        "TEST/Helper.py",
        "nested/test_runner.py",
        "nested/helper_test.py",
        "conftest.py",
        "nested/pytest.ini",
        "tox.ini",
        "setup.cfg",
        "pyproject.toml",
    ],
)
def test_test_and_configuration_files_are_read_only_when_testing_is_enabled(
    tmp_path, path
):
    target = tmp_path / Path(path.replace("\\", "/"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("before\n", encoding="utf-8")
    before = target.read_bytes()
    state = ToolState()
    session = make_session(tmp_path)
    read = execute_tool_call(session, read_call(path), state, lambda _: True)
    result = execute_tool_call(
        session,
        apply_call(path=path),
        state,
        lambda _: True,
        protect_tests=True,
    )

    assert read.ok is True
    assert result.ok is False
    assert "read-only" in result.content
    assert target.read_bytes() == before


def test_snapshot_tracks_test_files_and_config_without_following_links(tmp_path):
    test_file = tmp_path / "tests" / "test_sample.py"
    test_file.parent.mkdir()
    test_file.write_text("def test_one(): pass", encoding="utf-8")
    initial = snapshot_test_files(tmp_path)
    (tmp_path / "tests" / "new_test.py").write_text("x=1", encoding="utf-8")
    changed = snapshot_test_files(tmp_path)

    assert "tests/test_sample.py" in initial
    assert "tests/new_test.py" in changed
    assert initial != changed


def test_read_file_returns_text_and_records_exact_byte_hash(tmp_path):
    target = write_story(tmp_path)
    state = ToolState()

    result = execute_tool_call(make_session(tmp_path), read_call(), state, lambda _: True)

    assert result.ok is True
    assert result.edited is False
    assert result.content == ORIGINAL
    assert len(state.read_hashes[FILENAME]) == 64
    assert state.read_hashes[FILENAME] == hashlib.sha256(target.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "path",
    ["../outside.txt", "nested/../../outside.txt", "C:\\outside.txt"],
)
def test_read_file_rejects_paths_outside_workspace(tmp_path, path):
    result = execute_tool_call(make_session(tmp_path), read_call(path), ToolState(), lambda _: True)

    assert result.ok is False
    assert result.content.startswith("ERROR:")
    assert "relative to the workspace" in result.content


@pytest.mark.parametrize("path", [".env", ".env.local", ".git/config", ".git\\config"])
def test_read_file_rejects_secret_and_git_paths(tmp_path, path):
    result = execute_tool_call(make_session(tmp_path), read_call(path), ToolState(), lambda _: True)

    assert result.ok is False
    assert result.content.startswith("ERROR:")
    assert "restricted" in result.content


@pytest.mark.parametrize("directory", ["__pycache__", ".venv", "node_modules"])
def test_read_file_rejects_generated_directories(tmp_path, directory):
    result = execute_tool_call(
        make_session(tmp_path), read_call(f"{directory}/module.py"), ToolState(), lambda _: True
    )

    assert result.ok is False
    assert "restricted" in result.content


@pytest.mark.parametrize("path", ["", "   "])
def test_read_file_rejects_empty_path(tmp_path, path):
    result = execute_tool_call(make_session(tmp_path), read_call(path), ToolState(), lambda _: True)

    assert result.ok is False
    assert result.content == "ERROR: argument 'path' must not be empty."


def test_read_file_rejects_missing_files_directories_and_binary(tmp_path):
    (tmp_path / "folder").mkdir()
    (tmp_path / "binary.bin").write_bytes(b"\xff\xfe")
    session = make_session(tmp_path)

    missing = execute_tool_call(session, read_call("missing.txt"), ToolState(), lambda _: True)
    directory = execute_tool_call(session, read_call("folder"), ToolState(), lambda _: True)
    binary = execute_tool_call(session, read_call("binary.bin"), ToolState(), lambda _: True)

    assert "not an existing regular file" in missing.content
    assert "not an existing regular file" in directory.content
    assert "not a UTF-8 text file" in binary.content


def test_read_file_truncates_by_characters_and_records_full_hash(tmp_path):
    full_text = "x" * (MAX_READ_CHARACTERS + 17)
    target = write_story(tmp_path, full_text.encode())
    state = ToolState()

    result = execute_tool_call(make_session(tmp_path), read_call(), state, lambda _: True)

    assert result.ok is True
    assert result.content.startswith("x" * MAX_READ_CHARACTERS)
    assert result.content.endswith(
        f"[truncated: file has {len(full_text)} characters, "
        f"showing the first {MAX_READ_CHARACTERS}]"
    )
    assert state.read_hashes[FILENAME] == hashlib.sha256(target.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("tool_call", "message"),
    [
        (
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "read_file", "arguments": "{bad json"},
            },
            "not valid JSON",
        ),
        (make_call("read_file", ["story.txt"]), "JSON object"),
        (make_call("missing_tool", {}), "unknown tool name"),
        (make_call("read_file", {}), "missing keys: path"),
        (make_call("read_file", {"path": FILENAME, "extra": True}), "unknown keys: extra"),
        (make_call("read_file", {"path": 3}), "must be a string"),
        ({"type": "function", "function": {"name": "read_file", "arguments": "{}"}}, "missing a valid id"),
    ],
)
def test_validation_failures_are_tool_results(tmp_path, tool_call, message):
    result = execute_tool_call(make_session(tmp_path), tool_call, ToolState(), lambda _: True)

    assert result.ok is False
    assert result.content.startswith("ERROR:")
    assert "\n" not in result.content
    assert message in result.content
    if "missing a valid id" in message:
        assert result.call_id == "unknown"


def test_validation_rejects_oversized_diff_before_preview(tmp_path):
    target = write_story(tmp_path)
    state = ToolState()
    execute_tool_call(make_session(tmp_path), read_call(), state, lambda _: True)
    oversized = "x" * (MAX_DIFF_CHARACTERS + 1)

    result = execute_tool_call(
        make_session(tmp_path), apply_call(oversized), state, lambda _: True
    )

    assert result.ok is False
    assert "diff is too large" in result.content
    assert target.read_bytes() == ORIGINAL.encode()


def test_apply_diff_applies_after_read_and_updates_hash(tmp_path, capsys):
    target = write_story(tmp_path)
    session = make_session(tmp_path)
    state = ToolState()
    prompts: list[str] = []

    read_result = execute_tool_call(session, read_call(), state, lambda _: True)
    result = execute_tool_call(
        session, apply_call(), state, lambda prompt: prompts.append(prompt) or True
    )

    assert read_result.ok is True
    assert result.ok is True
    assert result.edited is True
    assert result.content == "Applied diff to story.txt (1 hunks, +1 -1 lines)."
    assert target.read_bytes() == PATCHED.encode()
    assert state.read_hashes[FILENAME] == hashlib.sha256(PATCHED.encode()).hexdigest()
    assert prompts == ["Apply this patch to story.txt? [y/N]"]
    assert "Proposed patch" in capsys.readouterr().out


def test_declined_patch_leaves_bytes_unchanged(tmp_path):
    target = write_story(tmp_path)
    before = target.read_bytes()
    session = make_session(tmp_path)
    state = ToolState()
    execute_tool_call(session, read_call(), state, lambda _: True)

    result = execute_tool_call(session, apply_call(), state, lambda _: False)

    assert result.ok is False
    assert result.edited is False
    assert result.content == "DECLINED: the user rejected this patch; the file was not changed."
    assert target.read_bytes() == before


def test_apply_diff_requires_read_first(tmp_path):
    write_story(tmp_path)

    result = execute_tool_call(
        make_session(tmp_path), apply_call(), ToolState(), lambda _: True
    )

    assert result.ok is False
    assert "read the file with read_file first" in result.content


def test_apply_diff_rejects_stale_file_without_modifying_it(tmp_path):
    target = write_story(tmp_path)
    session = make_session(tmp_path)
    state = ToolState()
    execute_tool_call(session, read_call(), state, lambda _: True)
    target.write_bytes(b"someone changed this\n")
    before = target.read_bytes()

    result = execute_tool_call(session, apply_call(), state, lambda _: True)

    assert result.ok is False
    assert "file changed since you read it" in result.content
    assert target.read_bytes() == before


def test_apply_diff_rejects_bad_patch_without_modifying_file(tmp_path):
    target = write_story(tmp_path)
    session = make_session(tmp_path)
    state = ToolState()
    execute_tool_call(session, read_call(), state, lambda _: True)
    before = target.read_bytes()
    bad_patch = DIFF.replace("-beta", "-missing")

    result = execute_tool_call(session, apply_call(bad_patch), state, lambda _: True)

    assert result.ok is False
    assert "does not match the file" in result.content
    assert target.read_bytes() == before


def test_apply_diff_rechecks_staleness_after_user_confirmation(tmp_path):
    target = write_story(tmp_path)
    session = make_session(tmp_path)
    state = ToolState()
    execute_tool_call(session, read_call(), state, lambda _: True)

    def change_file_during_confirmation(_prompt: str) -> bool:
        target.write_bytes(b"external update\n")
        return True

    result = execute_tool_call(
        session, apply_call(), state, change_file_during_confirmation
    )

    assert result.ok is False
    assert "file changed since you read it" in result.content
    assert target.read_bytes() == b"external update\n"


def test_to_message_preserves_tool_call_id():
    from octopus.tools import ToolResult

    result = ToolResult("call_42", "read_file", "text", True, False)

    assert result.to_message() == {
        "role": "tool",
        "tool_call_id": "call_42",
        "content": "text",
    }


def test_second_patch_succeeds_without_rereading(tmp_path):
    target = write_story(tmp_path)
    session = make_session(tmp_path)
    state = ToolState()
    execute_tool_call(session, read_call(), state, lambda _: True)
    first = execute_tool_call(session, apply_call(), state, lambda _: True)
    second_diff = DIFF.replace("-beta", "-BETA").replace("+BETA", "+Beta")

    second = execute_tool_call(
        session, apply_call(second_diff, call_id="call_2"), state, lambda _: True
    )

    assert first.ok is True
    assert second.ok is True
    assert target.read_bytes() == b"alpha\nBeta\ngamma\n"


def test_windows_backslash_path_resolves_to_relative_state_key(tmp_path):
    nested = tmp_path / "folder"
    nested.mkdir()
    target = nested / FILENAME
    target.write_bytes(ORIGINAL.encode())
    path = "folder\\story.txt"
    session = make_session(tmp_path)
    state = ToolState()

    result = execute_tool_call(session, read_call(path), state, lambda _: True)

    assert result.ok is True
    assert set(state.read_hashes) == {"folder/story.txt"}
    assert len(state.read_hashes["folder/story.txt"]) == 64


def test_apply_diff_preserves_crlf_and_handles_empty_file(tmp_path):
    crlf_target = write_story(tmp_path, b"alpha\r\nbeta\r\ngamma\r\n")
    session = make_session(tmp_path)
    state = ToolState()
    execute_tool_call(session, read_call(), state, lambda _: True)
    crlf_diff = DIFF.replace("\n", "\r\n")
    crlf_result = execute_tool_call(session, apply_call(crlf_diff), state, lambda _: True)

    empty_target = tmp_path / "empty.txt"
    empty_target.write_bytes(b"")
    empty_state = ToolState()
    execute_tool_call(session, read_call("empty.txt"), empty_state, lambda _: True)
    empty_diff = (
        "--- a/empty.txt\n+++ b/empty.txt\n@@ -0,0 +1 @@\n+created\n"
    )
    empty_result = execute_tool_call(
        session, apply_call(empty_diff, "empty.txt"), empty_state, lambda _: True
    )

    assert crlf_result.ok is True
    assert crlf_target.read_bytes() == b"alpha\r\nBETA\r\ngamma\r\n"
    assert empty_result.ok is True
    assert empty_target.read_bytes() == b"created\n"
