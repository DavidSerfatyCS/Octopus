"""Tests for the pure unified-diff engine. No network and no disk are used."""

from __future__ import annotations

import pytest

from octopus.patching import PatchError, apply_unified_diff

FILE = "story.txt"


def apply(original: str, diff: str, filename: str = FILE) -> str:
    return apply_unified_diff(original, diff, filename)


def test_applies_one_hunk() -> None:
    original = "alpha\nbeta\ngamma\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,3 +1,3 @@\n"
        " alpha\n"
        "-beta\n"
        "+BETA\n"
        " gamma\n"
    )

    assert apply(original, diff) == "alpha\nBETA\ngamma\n"


def test_applies_multiple_hunks_in_order() -> None:
    original = "one\ntwo\nthree\nfour\nfive\nsix\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -2,2 +2,2 @@\n"
        " two\n"
        "-three\n"
        "+THREE\n"
        "@@ -5,2 +5,2 @@\n"
        " five\n"
        "-six\n"
        "+SIX\n"
    )

    assert apply(original, diff) == "one\ntwo\nTHREE\nfour\nfive\nSIX\n"


def test_uses_unique_match_when_line_numbers_are_wrong() -> None:
    original = "a\nb\nc\nd\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -40,2 +40,2 @@\n"
        " b\n"
        "-c\n"
        "+C\n"
    )

    assert apply(original, diff) == "a\nb\nC\nd\n"


def test_rejects_ambiguous_match() -> None:
    original = "x\ny\nx\ny\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -40,2 +40,2 @@\n"
        " x\n"
        "-y\n"
        "+Y\n"
    )

    with pytest.raises(PatchError) as excinfo:
        apply(original, diff)

    assert "hunk 1" in str(excinfo.value)
    assert "ambiguous" in str(excinfo.value)


def test_rejects_non_matching_context() -> None:
    original = "a\nb\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,2 +1,2 @@\n"
        " a\n"
        "-c\n"
        "+C\n"
    )

    with pytest.raises(PatchError, match="hunk 1 does not match the file"):
        apply(original, diff)


def test_rejects_wrong_filename() -> None:
    original = "alpha\n"
    diff = (
        "--- a/other.txt\n"
        "+++ b/other.txt\n"
        "@@ -1 +1 @@\n"
        "-alpha\n"
        "+ALPHA\n"
    )

    with pytest.raises(PatchError, match="does not match 'story.txt'"):
        apply(original, diff)


def test_rejects_two_files() -> None:
    original = "alpha\nx\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1 +1 @@\n"
        "-alpha\n"
        "+ALPHA\n"
        "--- a/other.txt\n"
        "+++ b/other.txt\n"
        "@@ -1 +1 @@\n"
        "-x\n"
        "+y\n"
    )

    with pytest.raises(PatchError, match="multiple files"):
        apply(original, diff)


def test_rejects_dev_null() -> None:
    diff = (
        "--- /dev/null\n"
        "+++ b/story.txt\n"
        "@@ -0,0 +1 @@\n"
        "+new\n"
    )

    with pytest.raises(PatchError, match="/dev/null"):
        apply("", diff)


def test_rejects_missing_header() -> None:
    with pytest.raises(PatchError, match="missing --- header"):
        apply("alpha\n", "+ALPHA\n")


def test_rejects_malformed_hunk_header() -> None:
    diff = f"--- a/{FILE}\n+++ b/{FILE}\n@@ -1 + @@\n"

    with pytest.raises(PatchError, match="hunk 1 header is malformed"):
        apply("alpha\n", diff)


@pytest.mark.parametrize(
    ("diff", "expected"),
    [
        (
            f"--- a/{FILE}\n"
            f"+++ b/{FILE}\n"
            "@@ -1,3 +1,3 @@\n"
            " alpha\n"
            "-beta\n"
            "+BETA\n",
            "alpha\nBETA\n",
        ),
        (
            f"--- a/{FILE}\n"
            f"+++ b/{FILE}\n"
            "@@ -1,1 +1,1 @@\n"
            "-alpha\n"
            "+ALPHA\n"
            " beta\n",
            "ALPHA\nbeta\n",
        ),
    ],
    ids=["counts-too-high", "counts-too-low"],
)
def test_derives_hunk_counts_from_the_body(diff: str, expected: str) -> None:
    # The old parser rejected both of these; LLMs write wrong counts often.
    assert apply("alpha\nbeta\n", diff) == expected


def test_accepts_a_reply_that_starts_at_a_hunk() -> None:
    diff = "@@ -1,2 +1,2 @@\n alpha\n-beta\n+BETA\n"

    assert apply("alpha\nbeta\n", diff) == "alpha\nBETA\n"


def test_headerless_reply_still_must_match_the_file() -> None:
    diff = "@@ -1,2 +1,2 @@\n alpha\n-nope\n+X\n"

    with pytest.raises(PatchError, match="hunk 1 does not match the file"):
        apply("alpha\nbeta\n", diff)


def test_removed_line_starting_with_dashes_is_not_a_header() -> None:
    diff = "@@ -1,2 +1,2 @@\n--- note\n+-- NOTE\n b\n"

    assert apply("-- note\nb\n", diff) == "-- NOTE\nb\n"


def test_blank_line_between_hunks_is_not_a_context_line() -> None:
    # Models often separate hunks with a blank line; it is noise, not context.
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,1 +1,1 @@\n"
        "-alpha\n"
        "+ALPHA\n"
        "\n"
        "@@ -3,1 +3,1 @@\n"
        "-gamma\n"
        "+GAMMA\n"
    )

    assert apply("alpha\nbeta\ngamma\n", diff) == "ALPHA\nbeta\nGAMMA\n"


@pytest.mark.parametrize("diff", ["", "\n", "  \n\n"])
def test_rejects_empty_diff(diff: str) -> None:
    with pytest.raises(PatchError, match="diff is empty"):
        apply("alpha\n", diff)


def test_preserves_crlf_line_endings() -> None:
    original = "alpha\r\nbeta\r\ngamma\r\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,3 +1,3 @@\n"
        " alpha\n"
        "-beta\n"
        "+BETA\n"
        " gamma\n"
    )

    assert apply(original, diff) == "alpha\r\nBETA\r\ngamma\r\n"


def test_preserves_missing_trailing_newline() -> None:
    original = "a\nb"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,2 +1,2 @@\n"
        " a\n"
        "-b\n"
        "\\ No newline at end of file\n"
        "+B\n"
        "\\ No newline at end of file\n"
    )

    assert apply(original, diff) == "a\nB"


def test_rejects_overlapping_hunks() -> None:
    original = "one\ntwo\nthree\nfour\nfive\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,3 +1,3 @@\n"
        " one\n"
        "-two\n"
        "+TWO\n"
        " three\n"
        "@@ -3,3 +3,3 @@\n"
        " three\n"
        "-four\n"
        "+FOUR\n"
        " five\n"
    )

    with pytest.raises(PatchError, match="hunk 2 overlaps hunk 1"):
        apply(original, diff)


def test_original_is_unchanged_after_a_failure() -> None:
    original = "a\nb\nc\n"
    before = original
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1 +1 @@\n"
        "-a\n"
        "+A\n"
        "@@ -2 +2 @@\n"
        "-nope\n"
        "+X\n"
    )

    with pytest.raises(PatchError, match="hunk 2 does not match the file"):
        apply(original, diff)

    assert original == before


def test_accepts_names_without_prefixes() -> None:
    original = "alpha\n"
    diff = f"--- {FILE}\n+++ {FILE}\n@@ -1 +1 @@\n-alpha\n+ALPHA\n"

    assert apply(original, diff) == "ALPHA\n"


def test_tolerates_surrounding_blank_lines() -> None:
    original = "alpha\n"
    diff = (
        "\n\n"
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1 +1 @@\n"
        "-alpha\n"
        "+ALPHA\n"
        "\n\n"
    )

    assert apply(original, diff) == "ALPHA\n"


def test_patch_error_is_a_value_error() -> None:
    with pytest.raises(ValueError):
        apply("alpha\n", "")


def test_applies_zero_count_insertion() -> None:
    original = "a\nb\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,0 +2,1 @@\n"
        "+inserted\n"
    )

    assert apply(original, diff) == "a\ninserted\nb\n"


def test_deletes_a_line() -> None:
    original = "a\nb\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -2 +1,0 @@\n"
        "-b\n"
    )

    assert apply(original, diff) == "a\n"


def test_keeps_a_trailing_blank_context_line() -> None:
    original = "a\n\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,2 +1,2 @@\n"
        "-a\n"
        "+A\n"
        " \n"
    )

    assert apply(original, diff) == "A\n\n"


def test_accepts_a_blank_context_line_without_a_space() -> None:
    original = "alpha\n\nbeta\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,3 +1,3 @@\n"
        " alpha\n"
        "\n"
        "-beta\n"
        "+BETA\n"
    )

    assert apply(original, diff) == "alpha\n\nBETA\n"


def test_accepts_a_hunk_ending_with_a_blank_context_line() -> None:
    original = "a\n\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,2 +1,2 @@\n"
        "-a\n"
        "+A\n"
        "\n"
    )

    assert apply(original, diff) == "A\n\n"


def test_rejects_an_unknown_line_prefix() -> None:
    original = "a\nb\n"
    diff = (
        f"--- a/{FILE}\n"
        f"+++ b/{FILE}\n"
        "@@ -1,2 +1,2 @@\n"
        " a\n"
        "*b\n"
    )

    with pytest.raises(PatchError, match="without a ' ', '-' or '\\+' prefix"):
        apply(original, diff)
