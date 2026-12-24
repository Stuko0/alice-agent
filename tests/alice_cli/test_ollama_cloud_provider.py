"""Tests for Ollama Cloud provider integration."""

import pytest
from unittest.mock import patch, MagicMock

from alice_cli.auth import PROVIDER_REGISTRY, resolve_provider, resolve_api_key_provider_credentials
from alice_cli.models import _PROVIDER_MODELS, _PROVIDER_LABELS, _PROVIDER_ALIASES, normalize_provider
from alice_cli.model_normalize import normalize_model_for_provider
from agent.model_metadata import _URL_TO_PROVIDER, _PROVIDER_PREFIXES
from agent.models_dev import PROVIDER_TO_MODELS_DEV, list_agentic_models


# ── Provider Registry ──

class TestOllamaCloudProviderRegistry:
    def test_ollama_cloud_in_registry(self):
        assert "ollama-cloud" in PROVIDER_REGISTRY

    def test_ollama_cloud_config(self):
        pconfig = PROVIDER_REGISTRY["ollama-cloud"]
        assert pconfig.id == "ollama-cloud"
        assert pconfig.name == "Ollama Cloud"
        assert pconfig.auth_type == "api_key"
        assert pconfig.inference_base_url == "https://ollama.com/v1"

    def test_ollama_cloud_env_vars(self):
        pconfig = PROVIDER_REGISTRY["ollama-cloud"]
        assert pconfig.api_key_env_vars == ("OLLAMA_API_KEY",)
        assert pconfig.base_url_env_var == "OLLAMA_BASE_URL"

    def test_ollama_cloud_base_url(self):
        assert "ollama.com" in PROVIDER_REGISTRY["ollama-cloud"].inference_base_url


# ── Provider Aliases ──

PROVIDER_ENV_VARS = (
    "OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY", "GEMINI_API_KEY", "OLLAMA_API_KEY",
    "GLM_API_KEY", "ZAI_API_KEY", "KIMI_API_KEY",
    "MINIMAX_API_KEY", "DEEPSEEK_API_KEY",
)

@pytest.fixture(autouse=True)
def _clean_provider_env(monkeypatch):
    for var in PROVIDER_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


class TestOllamaCloudAliases:
    def test_explicit_ollama_cloud(self):
        assert resolve_provider("ollama-cloud") == "ollama-cloud"

    def test_alias_ollama_underscore(self):
        """ollama_cloud (underscore) is the unambiguous cloud alias."""
        assert resolve_provider("ollama_cloud") == "ollama-cloud"

    def test_bare_ollama_stays_local(self):
        """Bare 'ollama' alias routes to 'custom' (local) — not cloud."""
        assert resolve_provider("ollama") == "custom"

    def test_models_py_aliases(self):
        assert _PROVIDER_ALIASES.get("ollama_cloud") == "ollama-cloud"
        # bare "ollama" stays local
        assert _PROVIDER_ALIASES.get("ollama") == "custom"

    def test_normalize_provider(self):
        assert normalize_provider("ollama-cloud") == "ollama-cloud"


# ── Auto-detection ──

class TestOllamaCloudAutoDetection:
    def test_auto_detects_ollama_api_key(self, monkeypatch):
        monkeypatch.setenv("OLLAMA_API_KEY", "test-ollama-key")
        assert resolve_provider("auto") == "ollama-cloud"


# ── Credential Resolution ──

class TestOllamaCloudCredentials:
    def test_resolve_with_ollama_api_key(self, monkeypatch):
        monkeypatch.setenv("OLLAMA_API_KEY", "ollama-secret")
        creds = resolve_api_key_provider_credentials("ollama-cloud")
        assert creds["provider"] == "ollama-cloud"
        assert creds["api_key"] == "ollama-secret"
        assert creds["base_url"] == "https://ollama.com/v1"

    def test_resolve_with_custom_base_url(self, monkeypatch):
        monkeypatch.setenv("OLLAMA_API_KEY", "key")
        monkeypatch.setenv("OLLAMA_BASE_URL", "https://custom.ollama/v1")
        creds = resolve_api_key_provider_credentials("ollama-cloud")
        assert creds["base_url"] == "https://custom.ollama/v1"

    def test_runtime_ollama_cloud(self, monkeypatch):
        monkeypatch.setenv("OLLAMA_API_KEY", "ollama-key")
        from alice_cli.runtime_provider import resolve_runtime_provider
        result = resolve_runtime_provider(requested="ollama-cloud")
        assert result["provider"] == "ollama-cloud"
        assert result["api_mode"] == "chat_completions"
        assert result["api_key"] == "ollama-key"
        assert result["base_url"] == "https://ollama.com/v1"


# ── Model Catalog (dynamic — no static list) ──



# ── Model Picker (list_authenticated_providers) ──



# ── Merged Model Discovery ──



# ── Model Normalization ──



# ── URL-to-Provider Mapping ──

class TestOllamaCloudUrlMapping:
    def test_url_to_provider(self):
        assert _URL_TO_PROVIDER.get("ollama.com") == "ollama-cloud"

    def test_provider_prefix_canonical(self):
        assert "ollama-cloud" in _PROVIDER_PREFIXES

    def test_provider_prefix_alias(self):
        assert "ollama" in _PROVIDER_PREFIXES


# ── models.dev Integration ──



# ── Agent Init (no SyntaxError) ──



# ── providers.py New System ──

class TestOllamaCloudProvidersNew:
    def test_overlay_exists(self):
        from alice_cli.providers import ALICE_OVERLAYS
        assert "ollama-cloud" in ALICE_OVERLAYS
        overlay = ALICE_OVERLAYS["ollama-cloud"]
        assert overlay.transport == "openai_chat"
        assert overlay.base_url_env_var == "OLLAMA_BASE_URL"

    def test_alias_resolves(self):
        from alice_cli.providers import normalize_provider as np
        assert np("ollama") == "custom"  # bare "ollama" = local
        assert np("ollama-cloud") == "ollama-cloud"

    def test_label_override(self):
        from alice_cli.providers import _LABEL_OVERRIDES
        assert _LABEL_OVERRIDES.get("ollama-cloud") == "Ollama Cloud"

    def test_get_label(self):
        from alice_cli.providers import get_label
        assert get_label("ollama-cloud") == "Ollama Cloud"

    def test_get_provider(self):
        from alice_cli.providers import get_provider
        pdef = get_provider("ollama-cloud")
        assert pdef is not None
        assert pdef.id == "ollama-cloud"
        assert pdef.transport == "openai_chat"


# ── Cloud Suffix Stripping ──

