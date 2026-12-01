"""Custom-provider model discovery: refresh, merge and diagnostics.

The desktop/TUI pickers rely on `list_authenticated_providers` for every row.
Two behaviours matter here:

* an explicit "refresh" must reach custom providers too — they memoise
  ``/models`` in-process for an hour via ``fetch_api_models``;
* ids declared in config survive a live probe, so a provider whose endpoint
  advertises nothing (or only part of its catalog) stays selectable.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from alice_cli import model_switch  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    # No built-in provider discovery: no credentials in this environment.
    monkeypatch.setattr(
        model_switch, "list_authenticated_providers", model_switch.list_authenticated_providers
    )
    return tmp_path


def _providers(**models_cfg):
    return {
        "mine": {
            "name": "Mine",
            "base_url": "https://mine.example/v1",
            "key_env": "MINE_API_KEY",
            "models": models_cfg,
        }
    }


def _row(rows, slug="mine"):
    return next(r for r in rows if r["slug"] == slug)


def test_refresh_reaches_custom_probes_and_merges_declared_models(monkeypatch):
    monkeypatch.setenv("MINE_API_KEY", "k")
    seen = {}

    def fake_fetch(api_key, base_url, refresh=False, **kwargs):
        seen["refresh"] = refresh
        seen["url"] = base_url
        return ["live-a", "declared-b"]

    monkeypatch.setattr("alice_cli.models.fetch_api_models", fake_fetch)
    monkeypatch.setattr("alice_cli.models.cached_provider_model_ids", lambda *a, **k: [])

    rows = model_switch.list_authenticated_providers(
        user_providers=_providers(**{"declared-b": {}, "declared-a": {}}),
        custom_providers=[],
        refresh=True,
    )

    row = _row(rows)
    assert seen["refresh"] is True
    assert seen["url"] == "https://mine.example/v1"
    # Declared ids first (stable order), live ones appended, no duplicates.
    assert row["models"] == ["declared-b", "declared-a", "live-a"]
    assert row["total_models"] == 3
    assert row["discovery"] == {
        "attempted": True,
        "empty": False,
        "error": "",
        "live_count": 2,
    }


def test_an_empty_catalog_keeps_declared_models_and_says_so(monkeypatch):
    monkeypatch.setenv("MINE_API_KEY", "k")
    monkeypatch.setattr("alice_cli.models.fetch_api_models", lambda *a, **k: [])
    monkeypatch.setattr("alice_cli.models.cached_provider_model_ids", lambda *a, **k: [])

    rows = model_switch.list_authenticated_providers(
        user_providers=_providers(**{"glm-5.4": {}}),
        custom_providers=[],
    )

    row = _row(rows)
    assert row["models"] == ["glm-5.4"]
    assert row["discovery"]["attempted"] is True
    assert row["discovery"]["empty"] is True
    assert row["discovery"]["live_count"] == 0


def test_a_probe_failure_is_reported_without_losing_models(monkeypatch):
    monkeypatch.setenv("MINE_API_KEY", "k")

    def boom(*args, **kwargs):
        raise RuntimeError("tls handshake failed")

    monkeypatch.setattr("alice_cli.models.fetch_api_models", boom)
    monkeypatch.setattr("alice_cli.models.cached_provider_model_ids", lambda *a, **k: [])

    rows = model_switch.list_authenticated_providers(
        user_providers=_providers(**{"glm-5.4": {}}),
        custom_providers=[],
    )

    row = _row(rows)
    assert row["models"] == ["glm-5.4"]
    assert row["discovery"]["attempted"] is True
    assert "tls handshake failed" in row["discovery"]["error"]
