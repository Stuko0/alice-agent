"""Tests for the Gemini free-tier block in the setup wizard."""
from __future__ import annotations

from unittest.mock import patch

import pytest


@pytest.fixture
def config_home(tmp_path, monkeypatch):
    """Isolated ALICE_HOME with an empty config."""
    home = tmp_path / "alice"
    home.mkdir()
    (home / "config.yaml").write_text("model: some-old-model\n")
    (home / ".env").write_text("")
    monkeypatch.setenv("ALICE_HOME", str(home))
    # Clear any ambient env that could alter provider resolution
    for var in (
        "ALICE_MODEL",
        "LLM_MODEL",
        "ALICE_INFERENCE_PROVIDER",
        "OPENAI_BASE_URL",
        "OPENAI_API_KEY",
        "GEMINI_BASE_URL",
    ):
        monkeypatch.delenv(var, raising=False)
    return home


