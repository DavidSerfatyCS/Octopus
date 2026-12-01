"""Tests for settings loading and validation."""

import pytest

from octopus.config import ConfigError, load_settings

SECRET = "sk-or-test-1234567890abcd"


@pytest.fixture(autouse=True)
def base_env(monkeypatch):
    """Provide a valid key; real env vars take precedence over the repo .env."""
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)


def test_env_var_overrides_dotenv(monkeypatch):
    monkeypatch.setenv("OCTOPUS_MODEL", "qwen/test-model")
    monkeypatch.setenv("OCTOPUS_MAX_MODEL_CALLS", "7")
    settings = load_settings()
    assert settings.default_model == "qwen/test-model"
    assert settings.max_model_calls == 7


def test_missing_api_key_raises(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    with pytest.raises(ConfigError, match="OPENROUTER_API_KEY"):
        load_settings()


@pytest.mark.parametrize("value", ["abc", "0", "-3"])
def test_invalid_call_limit_raises(monkeypatch, value):
    monkeypatch.setenv("OCTOPUS_MAX_MODEL_CALLS", value)
    with pytest.raises(ConfigError, match="OCTOPUS_MAX_MODEL_CALLS"):
        load_settings()


def test_repr_masks_secrets():
    text = repr(load_settings())
    assert SECRET not in text
    assert "abcd" in text  # only the last characters are shown


def test_settings_are_immutable():
    settings = load_settings()
    with pytest.raises(AttributeError):
        settings.max_model_calls = 99
