"""Show that rejected diff patches leave a file unchanged, without a model call."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from octopus.client import ChatResult
from octopus.config import Settings
from octopus.diff_edit import handle_diff_request
from octopus.fake_client import FakeChatClient
from octopus.session import Session

MODEL = "demo/no-network"
FILENAME = "portfolio.py"


def _make_settings() -> Settings:
    """Build explicit demo settings without loading environment or .env values."""
    return Settings(
        openrouter_api_key="not-used-by-fake-client",
        openrouter_base_url="https://openrouter.invalid/api/v1",
        respan_api_key=None,
        default_model=MODEL,
        max_model_calls=3,
        test_timeout_seconds=5,
    )


def _make_bad_patches(content: str) -> tuple[str, str]:
    """Return valid diffs that fail at hunk 2 and hunk 1, respectively."""
    lines = content.splitlines()
    first_line = lines[0] if lines else ""
    first_patch = (
        f"--- a/{FILENAME}\n"
        f"+++ b/{FILENAME}\n"
        "@@ -1 +1 @@\n"
        f"-{first_line}\n"
        "+BROKEN DEMO LINE\n"
        "@@ -2 +2 @@\n"
        "-OCTOPUS_DEMO_LINE_THAT_DOES_NOT_EXIST\n"
        "+BROKEN SECOND LINE\n"
    )
    second_patch = (
        f"--- a/{FILENAME}\n"
        f"+++ b/{FILENAME}\n"
        "@@ -1 +1 @@\n"
        "-OCTOPUS_RETRY_LINE_THAT_DOES_NOT_EXIST\n"
        "+BROKEN RETRY LINE\n"
    )
    return first_patch, second_patch


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    source = repo_root / "demo" / FILENAME
    original_bytes = source.read_bytes()
    original_text = original_bytes.decode("utf-8")
    before_hash = _sha256(original_bytes)
    print(f"Trying two deliberately bad patches; SHA-256 before: {before_hash}")

    with tempfile.TemporaryDirectory(prefix="octopus-bad-patch-") as temp_dir:
        workspace = Path(temp_dir)
        target = workspace / FILENAME
        target.write_bytes(original_bytes)
        first_patch, second_patch = _make_bad_patches(original_text)
        client = FakeChatClient(
            [
                ChatResult(content=first_patch, tool_calls=[]),
                ChatResult(content=second_patch, tool_calls=[]),
            ]
        )
        session = Session(
            model=MODEL,
            workspace=workspace,
            max_model_calls=3,
            settings=_make_settings(),
            current_file=FILENAME,
        )

        outcome = handle_diff_request(
            session,
            "add a deliberately invalid demo line",
            client,
            confirm=lambda _prompt: True,
        )
        after_bytes = target.read_bytes()
        unchanged = after_bytes == original_bytes
        print(f"Outcome status: {outcome.status}")
        print(f"SHA-256 after: {_sha256(after_bytes)}")
        print(f"File unchanged: {'yes' if unchanged else 'no'}")
        return 0 if unchanged and outcome.status == "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
