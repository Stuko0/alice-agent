"""Tests for credential_pool .env fallback and auth credential_pool lookup.

Covers the fix from #15914 / PR #15920 and the rotation fix from #20591:
- _seed_from_env reads API keys from ~/.alice/.env when not in os.environ
- _resolve_api_key_provider_secret falls back to credential_pool when env vars are empty
- ~/.alice/.env takes priority over os.environ for Alice-managed credentials
  (so a deliberate rotation in .env wins over a stale shell export)
- env / dotenv values take priority over credential pool (pool fires only when both are empty)
"""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


def _make_pconfig(provider_id="deepseek", env_vars=None):
    """Create a minimal ProviderConfig for testing.

    Default provider_id is 'deepseek' because it's a real api_key provider
    in PROVIDER_REGISTRY (needed for _seed_from_env's generic path).
    """
    from alice_cli.auth import ProviderConfig
    return ProviderConfig(
        id=provider_id,
        name=provider_id.title(),
        auth_type="api_key",
        api_key_env_vars=tuple(env_vars or [f"{provider_id.upper()}_API_KEY"]),
    )


@pytest.fixture
def isolated_alice_home(tmp_path, monkeypatch):
    """Point ALICE_HOME at a temp dir and clear known API key env vars.

    Also invalidates any cached get_env_value state by patching Path.home().
    """
    home = tmp_path / ".alice"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("ALICE_HOME", str(home))

    # Clear all known API key env vars so get_env_value falls through to .env
    for key in [
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY",
        "ZAI_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_BASE_URL",
    ]:
        monkeypatch.delenv(key, raising=False)

    return home


def _write_env_file(home: Path, **kwargs) -> None:
    """Write key=value pairs to ~/.alice/.env."""
    lines = [f"{k}={v}" for k, v in kwargs.items()]
    (home / ".env").write_text("\n".join(lines) + "\n")








class TestAnthropicEnvAuthTypeClassification:
    """_seed_from_env must classify Anthropic env tokens by the sk-ant-oat prefix.

    Regression for PR #16733: the previous heuristic tagged any token NOT
    starting with `sk-ant-api` as OAuth. That misclassified admin keys
    (`sk-ant-admin-*`), workspace keys, and any future API-key prefix as OAuth.
    OAuth-typed entries with no refresh token are immediately marked exhausted
    in _refresh_entry, so a legitimate admin key gets stuck EXHAUSTED on first
    use and the pool rotates away from a working credential.

    Only real Claude Code OAuth tokens (`sk-ant-oat-…`) should flow into the
    OAuth refresh path.
    """

    def _seed(self, env_var, token):
        from agent.credential_pool import _seed_from_env
        entries = []
        _seed_from_env("anthropic", entries)
        # The seeded entry whose label is the env var we wrote.
        matching = [e for e in entries if getattr(e, "label", None) == env_var]
        assert matching, f"expected a seeded entry for {env_var}, got {entries}"
        return matching[0]

    def test_oauth_token_classified_as_oauth(self, isolated_alice_home):
        """sk-ant-oat- token from CLAUDE_CODE_OAUTH_TOKEN → AUTH_TYPE_OAUTH."""
        from agent.credential_pool import AUTH_TYPE_OAUTH
        _write_env_file(isolated_alice_home, CLAUDE_CODE_OAUTH_TOKEN="sk-ant-oat-fake-12345")
        entry = self._seed("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat-fake-12345")
        assert entry.auth_type == AUTH_TYPE_OAUTH

    def test_admin_key_classified_as_api_key(self, isolated_alice_home):
        """sk-ant-admin- key from ANTHROPIC_API_KEY → AUTH_TYPE_API_KEY, not OAuth.

        This is the bug the fix targets: previously this was tagged OAuth.
        """
        from agent.credential_pool import AUTH_TYPE_API_KEY
        _write_env_file(isolated_alice_home, ANTHROPIC_API_KEY="sk-ant-admin-fake-12345")
        entry = self._seed("ANTHROPIC_API_KEY", "sk-ant-admin-fake-12345")
        assert entry.auth_type == AUTH_TYPE_API_KEY

    def test_standard_api_key_classified_as_api_key(self, isolated_alice_home):
        """sk-ant-api- key → AUTH_TYPE_API_KEY (unchanged behaviour)."""
        from agent.credential_pool import AUTH_TYPE_API_KEY
        _write_env_file(isolated_alice_home, ANTHROPIC_API_KEY="sk-ant-api-fake-12345")
        entry = self._seed("ANTHROPIC_API_KEY", "sk-ant-api-fake-12345")
        assert entry.auth_type == AUTH_TYPE_API_KEY
