"""Tests for safe path resolution and atomic writes. No network is used."""

from __future__ import annotations

from pathlib import Path

import pytest

from octopus.workspace import WorkspaceError, write_file


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """An empty workspace that is not the pytest temp root itself."""
    root = tmp_path / "workspace"
    root.mkdir()
    return root


def _symlink(target: Path, link: Path) -> None:
    """Create a symlink or skip on OSes without the privilege to do so."""
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError) as exc:  # Windows without developer mode.
        pytest.skip(f"this OS cannot create symlinks: {exc}")


def test_creates_a_normal_file(workspace: Path) -> None:
    result = write_file(workspace, "hello.py", "print('hi')\n")

    assert result.created is True
    assert result.path == (workspace / "hello.py").resolve()
    assert result.bytes_written == len("print('hi')\n".encode("utf-8"))
    assert (workspace / "hello.py").read_text(encoding="utf-8") == "print('hi')\n"


def test_updates_an_existing_file(workspace: Path) -> None:
    target = workspace / "hello.py"
    target.write_text("old content\n", encoding="utf-8")

    result = write_file(workspace, "hello.py", "new content\n")

    assert result.created is False
    assert result.bytes_written == len("new content\n".encode("utf-8"))
    assert target.read_text(encoding="utf-8") == "new content\n"


@pytest.mark.parametrize(
    "relative_path",
    [
        "../x.py",
        "nested/../../x.py",
        "a/b/../../../x.py",
    ],
)
def test_relative_escapes_are_rejected(
    workspace: Path, tmp_path: Path, relative_path: str
) -> None:
    with pytest.raises(WorkspaceError) as excinfo:
        write_file(workspace, relative_path, "print(1)\n")

    assert "escapes the workspace" in str(excinfo.value)
    assert not (tmp_path / "x.py").exists()


def test_absolute_path_is_rejected(workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"

    with pytest.raises(WorkspaceError) as excinfo:
        write_file(workspace, str(outside), "print(1)\n")

    assert "must be relative" in str(excinfo.value)
    assert not outside.exists()


@pytest.mark.parametrize(
    "relative_path",
    ["C:\\temp\\x.py", "C:/temp/x.py", "\\\\server\\share\\x.py"],
)
def test_windows_style_absolute_paths_are_rejected(
    workspace: Path, relative_path: str
) -> None:
    with pytest.raises(WorkspaceError) as excinfo:
        write_file(workspace, relative_path, "print(1)\n")

    assert "must be relative" in str(excinfo.value)
    assert list(workspace.iterdir()) == []


def test_workspace_root_itself_is_rejected(workspace: Path) -> None:
    for relative_path in (".", ""):
        with pytest.raises(WorkspaceError):
            write_file(workspace, relative_path, "print(1)\n")

    assert list(workspace.iterdir()) == []


def test_directory_symlink_to_outside_is_rejected(
    workspace: Path, tmp_path: Path
) -> None:
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    _symlink(outside_dir, workspace / "link")

    with pytest.raises(WorkspaceError) as excinfo:
        write_file(workspace, "link/evil.py", "print(1)\n")

    assert "escapes the workspace" in str(excinfo.value)
    assert not (outside_dir / "evil.py").exists()


def test_file_symlink_to_outside_is_rejected(
    workspace: Path, tmp_path: Path
) -> None:
    outside_file = tmp_path / "outside.py"
    outside_file.write_text("keep me\n", encoding="utf-8")
    _symlink(outside_file, workspace / "linked.py")

    with pytest.raises(WorkspaceError) as excinfo:
        write_file(workspace, "linked.py", "overwritten\n")

    assert "escapes the workspace" in str(excinfo.value)
    assert outside_file.read_text(encoding="utf-8") == "keep me\n"


def test_utf8_content_round_trips(workspace: Path) -> None:
    content = "héllo — 日本語 🐙\r\n\ttab\n"
    result = write_file(workspace, "unicode.py", content)

    assert result.bytes_written == len(content.encode("utf-8"))
    assert (workspace / "unicode.py").read_bytes() == content.encode("utf-8")
    with (workspace / "unicode.py").open("r", encoding="utf-8", newline="") as stream:
        assert stream.read() == content


def test_atomic_write_leaves_no_temp_files(workspace: Path) -> None:
    write_file(workspace, "first.py", "a = 1\n")
    write_file(workspace, "nested/second.py", "b = 2\n")

    files = {
        path.relative_to(workspace).as_posix()
        for path in workspace.rglob("*")
        if path.is_file()
    }
    assert files == {"first.py", "nested/second.py"}


def test_failed_replace_keeps_the_old_file_and_removes_the_temp(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = workspace / "keep.py"
    target.write_text("old\n", encoding="utf-8")

    def locked(*_args: object, **_kwargs: object) -> None:
        raise PermissionError("locked")

    monkeypatch.setattr("octopus.workspace.os.replace", locked)
    monkeypatch.setattr("octopus.workspace.REPLACE_DELAY_SECONDS", 0)

    with pytest.raises(WorkspaceError) as excinfo:
        write_file(workspace, "keep.py", "new\n")

    assert "could not replace" in str(excinfo.value)
    assert target.read_text(encoding="utf-8") == "old\n"
    assert [path.name for path in workspace.iterdir()] == ["keep.py"]
