"""Declaring a model id on a user-defined provider (`model.add`)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from alice_cli.inventory import add_provider_model  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    return tmp_path


def _write(tmp_path: Path, providers: dict) -> None:
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"providers": providers}))


def _read(tmp_path: Path) -> dict:
    return yaml.safe_load((tmp_path / "config.yaml").read_text())


def test_adds_to_the_keyed_providers_dict(tmp_path):
    _write(
        tmp_path,
        {
            "ccode": {
                "name": "CCode",
                "base_url": "https://api.ccode.si/v1",
                "key_env": "CCODE_API_KEY",
                "models": {"glm-5.4": {}},
            }
        },
    )

    result = add_provider_model("ccode", "glm-5.3")

    assert result == {"provider": "ccode", "model": "glm-5.3", "added": True}
    assert set(_read(tmp_path)["providers"]["ccode"]["models"]) == {"glm-5.4", "glm-5.3"}


def test_is_idempotent(tmp_path):
    _write(tmp_path, {"ccode": {"base_url": "https://x/v1", "models": {}}})

    first = add_provider_model("ccode", "glm-5.4")
    second = add_provider_model("ccode", "glm-5.4")

    assert first["added"] is True
    assert second["added"] is False
    assert list(_read(tmp_path)["providers"]["ccode"]["models"]) == ["glm-5.4"]


def test_accepts_a_legacy_list_of_models(tmp_path):
    _write(tmp_path, {"mine": {"base_url": "https://x/v1", "models": ["a"]}})

    add_provider_model("mine", "b")

    assert set(_read(tmp_path)["providers"]["mine"]["models"]) == {"a", "b"}


def test_matches_a_legacy_custom_providers_entry(tmp_path):
    (tmp_path / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "custom_providers": [
                    {"name": "Lydia", "base_url": "http://10.0.0.2:11434/v1", "models": {}},
                ]
            }
        )
    )

    result = add_provider_model("custom:lydia", "qwen3")

    assert result["added"] is True
    entry = _read(tmp_path)["custom_providers"][0]
    assert list(entry["models"]) == ["qwen3"]


def test_unknown_provider_is_rejected(tmp_path):
    _write(tmp_path, {})

    with pytest.raises(ValueError, match="unknown provider"):
        add_provider_model("nope", "m")


@pytest.mark.parametrize("provider,model", [("", "m"), ("p", ""), ("p", "   ")])
def test_blank_arguments_are_rejected(provider, model):
    with pytest.raises(ValueError):
        add_provider_model(provider, model)
