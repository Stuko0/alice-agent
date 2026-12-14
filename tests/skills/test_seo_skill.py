"""Tests for the Search Console extension of the google-workspace skill."""

import importlib.util
import json
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills/productivity/google-workspace/scripts/google_api.py"


def _load():
    spec = importlib.util.spec_from_file_location("google_api_seo_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_site_url_from_url():
    mod = _load()
    assert mod._site_url_from_url("https://alice-agent.stuko.dev/en/") == (
        "sc-domain:alice-agent.stuko.dev"
    )
    assert mod._site_url_from_url("stuko.dev/path") == "sc-domain:stuko.dev"


def test_sitemaps_submit_uses_api(capsys):
    mod = _load()
    service = MagicMock()
    service.sitemaps.return_value.submit.return_value.execute.return_value = {"ok": True}
    mod.build_service = lambda api, version: service
    args = MagicMock(action="submit", site="sc-domain:stuko.dev",
                     feed="https://stuko.dev/sitemap.xml")
    mod.searchconsole_sitemaps(args)
    out = json.loads(capsys.readouterr().out)
    assert out == {"ok": True}
    service.sitemaps.return_value.submit.assert_called_once_with(
        siteUrl="sc-domain:stuko.dev", feedpath="https://stuko.dev/sitemap.xml"
    )


def test_inspect_derives_site(capsys):
    mod = _load()
    service = MagicMock()
    service.urlInspection.return_value.index.return_value.inspect.return_value.execute.return_value = {
        "inspectionResult": {"indexationState": "LIVE_INDEXED"}
    }
    mod.build_service = lambda api, version: service
    args = MagicMock(url="https://stuko.dev/", site="", language="en-US")
    mod.searchconsole_inspect(args)
    out = json.loads(capsys.readouterr().out)
    assert out["inspectionResult"]["indexationState"] == "LIVE_INDEXED"
    call = service.urlInspection().index().inspect.call_args.kwargs
    assert call["body"]["siteUrl"] == "sc-domain:stuko.dev"
