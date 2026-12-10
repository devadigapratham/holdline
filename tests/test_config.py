"""Config: the .env loader, the model registry, caps and the key check. All offline, no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from holdline import config


def test_load_dotenv_parsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    env = tmp_path / ".env"
    env.write_text(
        "# a comment\n"
        "\n"
        "OPENROUTER_API_KEY=sk-abc123\n"
        'QUOTED="with spaces"\n'
        "export EXPORTED=val\n"
        "SINGLE='x'\n"
        "NOEQ line without equals\n",
        encoding="utf-8",
    )
    for k in ("OPENROUTER_API_KEY", "QUOTED", "EXPORTED", "SINGLE"):
        monkeypatch.delenv(k, raising=False)
    parsed = config.load_dotenv(env)
    assert parsed == {"OPENROUTER_API_KEY": "sk-abc123", "QUOTED": "with spaces",
                      "EXPORTED": "val", "SINGLE": "x"}
    import os
    assert os.environ["OPENROUTER_API_KEY"] == "sk-abc123"
    assert os.environ["QUOTED"] == "with spaces"


def test_load_dotenv_does_not_override_existing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    env = tmp_path / ".env"
    env.write_text("OPENROUTER_API_KEY=from_file\n", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_API_KEY", "from_env")
    config.load_dotenv(env)
    import os
    assert os.environ["OPENROUTER_API_KEY"] == "from_env"
    config.load_dotenv(env, override=True)
    assert os.environ["OPENROUTER_API_KEY"] == "from_file"


def test_load_dotenv_missing_file_is_empty(tmp_path: Path):
    assert config.load_dotenv(tmp_path / "nope.env") == {}


def test_resolve_model():
    assert config.resolve_model("oracle") is None
    assert config.resolve_model("fake") is None
    spec = config.resolve_model("small")
    assert spec is not None and spec.model.endswith(":free")
    assert spec.base_url == config.OPENROUTER.base_url
    assert spec.api_key_env == "OPENROUTER_API_KEY"
    with pytest.raises(KeyError):
        config.resolve_model("gpt-does-not-exist")


def test_free_models_are_zero_cost():
    for name, spec in config.FREE_MODELS.items():
        assert spec.price.is_free, f"{name} should be free"


def test_require_key(monkeypatch: pytest.MonkeyPatch):
    spec = config.resolve_model("mid")
    assert spec is not None
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        config.require_key(spec)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    config.require_key(spec)  # no raise


def test_caps_from_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("TOOLTRAP_EXPERIMENT_CAP_USD", raising=False)
    monkeypatch.delenv("TOOLTRAP_TOTAL_CAP_USD", raising=False)
    assert config.experiment_cap_usd() == 3.0
    assert config.total_cap_usd() == 5.0
    monkeypatch.setenv("TOOLTRAP_EXPERIMENT_CAP_USD", "1.5")
    monkeypatch.setenv("TOOLTRAP_TOTAL_CAP_USD", "garbage")
    assert config.experiment_cap_usd() == 1.5
    assert config.total_cap_usd() == 5.0  # bad value falls back to default
