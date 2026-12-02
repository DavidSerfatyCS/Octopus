"""Apply one unified diff to in-memory text, all or nothing.

The module is pure: it never reads or writes files and never calls the model.
Callers keep the original until ``apply_unified_diff`` returns successfully.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_LINE_BREAK_RE = re.compile(r"\r\n|\n|\r")
_HUNK_HEADER_RE = re.compile(
    r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?:[ \t].*)?$"
)
_PREFIXES = ("a/", "b/")


class PatchError(ValueError):
    """A diff is malformed, targets another file, or does not fit the text."""


@dataclass(frozen=True, slots=True)
class _Hunk:
    """One parsed hunk in original-file coordinates."""

    number: int
    old_start: int
    old_count: int
    new_count: int
    old_lines: tuple[str, ...]
    new_lines: tuple[str, ...]
    new_no_newline: bool


def _detect_eol(text: str) -> str:
    """Return the most common line ending in ``text``; LF when there is none."""
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if crlf and crlf >= lf and crlf >= cr:
        return "\r\n"
    if lf and lf >= cr:
        return "\n"
    if cr:
        return "\r"
    return "\n"


def _split_original(original: str) -> tuple[list[str], bool, str]:
    """Split text into lines without endings, plus trailing-newline state and EOL."""
    if not original:
        return [], False, "\n"

    eol = _detect_eol(original)
    trailing_newline = original.endswith(("\n", "\r"))
    body = original
    if trailing_newline:
        body = body[:-1]
        if body.endswith("\r"):
            body = body[:-1]
    return _LINE_BREAK_RE.split(body), trailing_newline, eol


def _join(lines: list[str], trailing_newline: bool, eol: str) -> str:
    """Rebuild text with the original line ending and trailing-newline state."""
    if not lines:
        return ""
    text = eol.join(lines)
    return text + eol if trailing_newline else text


def _split_diff_lines(diff_text: str) -> list[str]:
    """Split the diff on line breaks, dropping the empty tail after the last break.

    The element after a final line break is not a line. Keeping the rest lets a
    hunk consume a trailing blank line that its header counts still need.
    """
    lines = _LINE_BREAK_RE.split(diff_text)
    if diff_text.endswith(("\n", "\r")):
        lines.pop()
    return lines


def _trim_leading_blank_lines(lines: list[str]) -> list[str]:
    """Drop whitespace-only noise before the ``---`` header or the first hunk.

    Trailing empty lines are left for ``_parse_hunk``, where a blank line is a
    context line for an empty file line. ``_trim_trailing_blank_context`` then
    removes blank context lines that are only noise after the last real line.
    """
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    return lines[start:]


def _header_name(line: str, marker: str) -> str:
    """Return the filename of a ``---``/``+++`` line, dropping any timestamp."""
    name = line[4:].split("\t", 1)[0].strip()
    if not name:
        raise PatchError(f"{marker} header has no filename.")
    return name


def _unprefixed(name: str) -> str:
    """Drop one leading ``a/`` or ``b/`` prefix, if present."""
    for prefix in _PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name


def _check_header_name(raw: str, expected: str, marker: str) -> None:
    """Reject /dev/null and any name that is not the expected file."""
    if raw == "/dev/null" or _unprefixed(raw) == "/dev/null":
        raise PatchError(
            "diff creates or deletes a file (/dev/null); that is not supported."
        )
    if raw == expected or _unprefixed(raw) == expected:
        return
    raise PatchError(f"{marker} filename {raw!r} does not match {expected!r}.")


def _starts_new_section(lines: list[str], index: int) -> bool:
    """Return True when ``lines[index]`` ends a hunk body instead of continuing it.

    A ``--- `` line is a file header only when a ``+++ `` line follows it;
    otherwise it is a removed line whose text starts with ``-- ``.
    """
    line = lines[index]
    if line.startswith("@@"):
        return True
    return (
        line.startswith("--- ")
        and index + 1 < len(lines)
        and lines[index + 1].startswith("+++ ")
    )


def _trim_trailing_blank_context(
    old_lines: list[str],
    new_lines: list[str],
    context_flags: list[bool],
    old_hint: int,
    new_hint: int,
) -> None:
    """Drop blank context lines at the end of a hunk body when they are noise.

    The old parser stopped once the header counts were satisfied, so blank lines
    after the last real line were ignored. Now that counts come from the body,
    drop them while the body is still longer than the header says it should be.
    A blank context line that the header counts still need is kept.
    """
    while (
        context_flags
        and context_flags[-1]
        and old_lines[-1] == ""
        and (len(old_lines) > old_hint or len(new_lines) > new_hint)
    ):
        context_flags.pop()
        old_lines.pop()
        new_lines.pop()


def _parse_hunk(lines: list[str], start: int, number: int) -> tuple[_Hunk, int]:
    """Parse one ``@@`` header and its body, returning the hunk and next index.

    The header counts are only a hint: the body ends at the next hunk, a new
    file header or the end of the reply, and the real counts come from the body
    lines themselves. That accepts the wrong counts LLMs routinely write without
    weakening the later match against the file.
    """
    header = lines[start]
    match = _HUNK_HEADER_RE.match(header)
    if match is None:
        raise PatchError(f"hunk {number} header is malformed: {header!r}.")

    old_start = int(match.group(1))
    new_start = int(match.group(3))
    old_hint = int(match.group(2)) if match.group(2) is not None else 1
    new_hint = int(match.group(4)) if match.group(4) is not None else 1

    old_lines: list[str] = []
    new_lines: list[str] = []
    context_flags: list[bool] = []
    old_closed = False
    new_closed = False
    new_no_newline = False
    last_sides = (False, False)

    index = start + 1
    while index < len(lines) and not _starts_new_section(lines, index):
        line = lines[index]

        if line.startswith("\\"):
            if not any(last_sides):
                raise PatchError(
                    f"hunk {number} has a no-newline marker without a preceding line."
                )
            if last_sides[0]:
                if old_closed:
                    raise PatchError(
                        f"hunk {number} has a misplaced no-newline marker."
                    )
                old_closed = True
            if last_sides[1]:
                if new_closed:
                    raise PatchError(
                        f"hunk {number} has a misplaced no-newline marker."
                    )
                new_closed = True
                new_no_newline = True
            last_sides = (False, False)
            index += 1
            continue

        prefix = line[:1]
        text = line[1:]
        if not line:
            # Models and editors often strip the space of a blank context line.
            prefix, text = " ", ""
        if prefix == " ":
            if old_closed or new_closed:
                raise PatchError(
                    f"hunk {number} has lines after a no-newline marker."
                )
            old_lines.append(text)
            new_lines.append(text)
            context_flags.append(True)
            last_sides = (True, True)
        elif prefix == "-":
            if old_closed:
                raise PatchError(
                    f"hunk {number} has old lines after a no-newline marker."
                )
            old_lines.append(text)
            context_flags.append(False)
            last_sides = (True, False)
        elif prefix == "+":
            if new_closed:
                raise PatchError(
                    f"hunk {number} has new lines after a no-newline marker."
                )
            new_lines.append(text)
            context_flags.append(False)
            last_sides = (False, True)
        else:
            raise PatchError(
                f"hunk {number} has a line without a ' ', '-' or '+' prefix."
            )
        index += 1

    _trim_trailing_blank_context(
        old_lines, new_lines, context_flags, old_hint, new_hint
    )

    old_count = len(old_lines)
    new_count = len(new_lines)
    if old_count == 0 and new_count == 0:
        raise PatchError(f"hunk {number} is empty.")
    if old_count > 0 and old_start == 0:
        raise PatchError(f"hunk {number} has an invalid old start line 0.")
    if new_count > 0 and new_start == 0:
        raise PatchError(f"hunk {number} has an invalid new start line 0.")

    return (
        _Hunk(
            number=number,
            old_start=old_start,
            old_count=old_count,
            new_count=new_count,
            old_lines=tuple(old_lines),
            new_lines=tuple(new_lines),
            new_no_newline=new_no_newline,
        ),
        index,
    )


def _parse_diff(diff_text: str, expected_filename: str) -> list[_Hunk]:
    """Validate one single-file unified diff and return its hunks in order.

    The ``---``/``+++`` headers are optional when the reply starts at a hunk:
    the caller already knows the file. Headers that are present must name it.
    """
    if not isinstance(diff_text, str):
        raise PatchError("diff must be text.")

    lines = _trim_leading_blank_lines(_split_diff_lines(diff_text))
    if not lines:
        raise PatchError("diff is empty.")

    expected = expected_filename.strip()
    if not expected:
        raise PatchError("expected filename must not be empty.")

    if lines[0].startswith("@@"):
        index = 0
    else:
        if not lines[0].startswith("--- "):
            raise PatchError("missing --- header; a unified diff must start with one.")
        if len(lines) < 2 or not lines[1].startswith("+++ "):
            raise PatchError("missing +++ header after ---.")

        old_name = _header_name(lines[0], "---")
        new_name = _header_name(lines[1], "+++")
        _check_header_name(old_name, expected, "---")
        _check_header_name(new_name, expected, "+++")
        index = 2

    hunks: list[_Hunk] = []
    while index < len(lines):
        line = lines[index]
        if line.startswith(("--- ", "+++ ")):
            raise PatchError("multiple files in one diff; only one file is allowed.")
        if not line.startswith("@@"):
            raise PatchError(f"unexpected line after the file headers: {line!r}.")
        hunk, index = _parse_hunk(lines, index, len(hunks) + 1)
        hunks.append(hunk)

    if not hunks:
        raise PatchError("diff has no hunks.")
    return hunks


def _match_hunk(hunk: _Hunk, original_lines: list[str]) -> int:
    """Return the zero-based start of the hunk's old block in the original."""
    block = hunk.old_lines
    count = hunk.old_count

    if count == 0:
        if hunk.old_start > len(original_lines):
            raise PatchError(f"hunk {hunk.number} does not match the file.")
        return hunk.old_start

    expected = hunk.old_start - 1
    if expected >= 0 and tuple(original_lines[expected : expected + count]) == block:
        return expected

    matches = [
        start
        for start in range(len(original_lines) - count + 1)
        if tuple(original_lines[start : start + count]) == block
    ]
    if not matches:
        raise PatchError(f"hunk {hunk.number} does not match the file.")
    if len(matches) > 1:
        raise PatchError(
            f"hunk {hunk.number} is ambiguous: its old lines match "
            f"{len(matches)} places in the file."
        )
    return matches[0]


def _place_hunks(
    hunks: list[_Hunk], original_lines: list[str]
) -> list[tuple[_Hunk, int]]:
    """Locate every hunk in the original text and reject overlaps."""
    placements: list[tuple[_Hunk, int]] = []
    for hunk in hunks:
        start = _match_hunk(hunk, original_lines)
        if placements:
            previous, previous_start = placements[-1]
            if previous.old_count == 0:
                overlaps = start < previous_start
            else:
                overlaps = start < previous_start + previous.old_count
            if overlaps:
                raise PatchError(
                    f"hunk {hunk.number} overlaps hunk {previous.number}."
                )
        placements.append((hunk, start))
    return placements


def apply_unified_diff(original: str, diff_text: str, expected_filename: str) -> str:
    """Return ``original`` with one single-file unified diff applied.

    Raises ``PatchError`` with a one-line reason on any problem. The function
    never touches the disk and produces no partial result: on failure the
    caller still has ``original`` untouched.
    """
    original_lines, trailing_newline, eol = _split_original(original)
    hunks = _parse_diff(diff_text, expected_filename)
    placements = _place_hunks(hunks, original_lines)

    patched = list(original_lines)
    for hunk, start in reversed(placements):
        patched[start : start + hunk.old_count] = hunk.new_lines

    if not patched:
        return ""

    last_hunk, last_start = placements[-1]
    if last_start + last_hunk.old_count == len(original_lines):
        if last_hunk.new_count > 0:
            trailing_newline = not last_hunk.new_no_newline
        else:
            trailing_newline = True
    return _join(patched, trailing_newline, eol)
