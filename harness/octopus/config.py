"""Typed, immutable settings loaded from the environment and the repo `.env`."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4-flash"
DEFAULT_MAX_MODEL_CALLS = 15
DEFAULT_TEST_TIMEOUT_SECONDS = 30


class ConfigError(RuntimeError):
    """Raised when Octopus settings are missing or invalid."""


def _mask(value: str | None) -> str:
    """Return a safe placeholder for a secret."""
    if not value:
        return "<unset>"
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:3]}...{value[-4:]}"


@dataclass(frozen=True, slots=True)
class Settings:
    """All Octopus configuration in one immutable object."""

    openrouter_api_key: str = field(repr=False)
    openrouter_base_url: str
    respan_api_key: str | None = field(repr=False)
    default_model: str
    max_model_calls: int
    test_timeout_seconds: int

    def __repr__(self) -> str:
        return (
            "Settings("
            f"openrouter_api_key={_mask(self.openrouter_api_key)!r}, "
            f"openrouter_base_url={self.openrouter_base_url!r}, "
            f"respan_api_key={_mask(self.respan_api_key)!r}, "
            f"default_model={self.default_model!r}, "
            f"max_model_calls={self.max_model_calls!r}, "
            f"test_timeout_seconds={self.test_timeout_seconds!r})"
        )

    __str__ = __repr__


def _search_directories() -> Iterator[Path]:
    """Yield the package directory, its ancestors, then the working directory chain.

    Walking up from the installed package keeps finding the repo root `.env` no
    matter which directory the user started Octopus from.
    """
    seen: set[Path] = set()
    for start in (Path(__file__).resolve().parent, Path.cwd().resolve()):
        for directory in (start, *start.parents):
            if directory not in seen:
                seen.add(directory)
                yield directory


def _find_dotenv() -> Path | None:
    """Return the first `.env` found near the package or the working directory."""
    for directory in _search_directories():
        candidate = directory / ".env"
        if candidate.is_file():
            return candidate
    return None


def _read_dotenv_values() -> dict[str, str]:
    """Read `.env` into a dict without mutating `os.environ`."""
    dotenv_path = _find_dotenv()
    if dotenv_path is None:
        return {}
    return {
        key: value
        for key, value in dotenv_values(dotenv_path).items()
        if value is not None
    }


def _get(name: str, values: dict[str, str]) -> str | None:
    """Return a setting, letting the real environment override `.env`."""
    if name in os.environ:
        return os.environ[name]
    return values.get(name)


def _read_string(name: str, values: dict[str, str]) -> str | None:
    raw = _get(name, values)
    if raw is None or not raw.strip():
        return None
    return raw.strip()


def _read_required_string(name: str, values: dict[str, str]) -> str:
    value = _read_string(name, values)
    if value is None:
        raise ConfigError(
            f"{name} is not set. Copy .env.example to .env in the repository root "
            "and fill in your values."
        )
    return value


def _read_positive_int(name: str, values: dict[str, str], default: int) -> int:
    raw = _get(name, values)
    if raw is None or not raw.strip():
        return default

    text = raw.strip()
    try:
        number = int(text)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {text!r}.") from None

    if number <= 0:
        raise ConfigError(f"{name} must be a positive integer, got {number}.")
    return number


def load_settings() -> Settings:
    """Load and validate Octopus settings.

    Real environment variables take precedence over values in `.env`.
    """
    values = _read_dotenv_values()

    return Settings(
        openrouter_api_key=_read_required_string("OPENROUTER_API_KEY", values),
        openrouter_base_url=_read_string("OPENROUTER_BASE_URL", values)
        or DEFAULT_BASE_URL,
        respan_api_key=_read_string("RESPAN_API_KEY", values),
        default_model=_read_string("OCTOPUS_MODEL", values) or DEFAULT_MODEL,
        max_model_calls=_read_positive_int(
            "OCTOPUS_MAX_MODEL_CALLS", values, DEFAULT_MAX_MODEL_CALLS
        ),
        test_timeout_seconds=_read_positive_int(
            "OCTOPUS_TEST_TIMEOUT_SECONDS", values, DEFAULT_TEST_TIMEOUT_SECONDS
        ),
    )


def load_test_timeout() -> int:
    """Read only the test timeout setting without requiring model credentials."""
    values = _read_dotenv_values()
    return _read_positive_int(
        "OCTOPUS_TEST_TIMEOUT_SECONDS", values, DEFAULT_TEST_TIMEOUT_SECONDS
    )
