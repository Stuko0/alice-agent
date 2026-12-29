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


def test_seo_config_reads_yaml_and_env_override(tmp_path, monkeypatch):
    import importlib.util

    script = ROOT / "skills" / "productivity" / "seo-search-console" / "scripts" / "seo_config.py"
    spec = importlib.util.spec_from_file_location("seo_config_test", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    (tmp_path / "config.yaml").write_text(
        'seo:\n'
        '  site: sc-domain:example.com\n'
        '  sitemaps:\n'
        '    - https://example.com/sitemap.xml\n'
        '  inspect_urls:\n'
        '    - https://example.com/\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("GSC_SITE", raising=False)
    cfg = mod.load_seo_config(tmp_path)
    assert cfg["site"] == "sc-domain:example.com"
    assert cfg["sitemaps"] == ["https://example.com/sitemap.xml"]
    assert cfg["inspect_urls"] == ["https://example.com/"]

    monkeypatch.setenv("GSC_SITE", "sc-domain:override.com")
    assert mod.load_seo_config(tmp_path)["site"] == "sc-domain:override.com"


def test_seo_search_console_skill_standards():
    import re

    text = (ROOT / "skills" / "productivity" / "seo-search-console" / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
    for section in ("## When to Use", "## Prerequisites", "## How to Run",
                    "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification"):
        assert section in text
    assert "stuko.dev" not in text
