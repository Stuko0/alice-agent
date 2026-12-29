"""Standards and offline unit tests for the marketing SEO skill pack."""

import importlib.util
import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
MARKETING = ROOT / "skills" / "marketing"
SKILL_NAMES = ("seo-audit", "seo-schema", "seo-drift", "seo-content")
REQUIRED_SECTIONS = (
    "## When to Use", "## Prerequisites", "## How to Run",
    "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification",
)


def _load(script: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("name", SKILL_NAMES)
def test_skill_standards(name):
    text = (MARKETING / name / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m, name
    desc = m.group(1).strip().strip('"')
    assert len(desc) <= 60, (name, len(desc))
    assert desc.endswith("."), name
    assert not any(w in desc.lower() for w in ("powerful", "comprehensive", "seamless", "advanced"))
    assert "author: Stuko" in text
    positions = [text.index(s) for s in REQUIRED_SECTIONS]
    assert positions == sorted(positions), name


def test_seo_audit_robots_and_page(monkeypatch):
    mod = _load(MARKETING / "seo-audit" / "scripts" / "seo_audit.py", "seo_audit_test")
    robots = mod.parse_robots(
        "User-agent: *\nDisallow: /admin\n"
        "User-agent: GPTBot\nDisallow: /\n"
        "Sitemap: https://example.com/sitemap.xml\n"
    )
    assert robots["sitemaps"] == ["https://example.com/sitemap.xml"]
    assert robots["ai_bot_access"]["GPTBot"] == "blocked"
    assert robots["ai_bot_access"]["ClaudeBot"] == "allowed"

    html = (
        "<html><head><title>Example</title>"
        '<meta name="description" content="Short description">'
        '<link rel="canonical" href="https://example.com/">'
        '<script type="application/ld+json">{"@type":"WebSite"}</script>'
        "</head><body>Hi</body></html>"
    )
    monkeypatch.setattr(mod, "fetch", lambda url, timeout=15.0: (200, html, "text/html"))
    page = mod.audit_page("https://example.com/")
    assert page["canonical"] == ["https://example.com/"]
    assert page["json_ld_blocks"] == 1
    assert "noindex" not in " ".join(page["issues"])


def test_seo_audit_sitemap_xml(monkeypatch):
    mod = _load(MARKETING / "seo-audit" / "scripts" / "seo_audit.py", "seo_audit_sitemap_test")
    xml = '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/</loc></url></urlset>'
    monkeypatch.setattr(mod, "fetch", lambda url, timeout=15.0: (200, xml, "application/xml"))
    res = mod.audit_sitemap("https://example.com/sitemap.xml")
    assert res["valid"] is True and res["urls"] == 1


def test_schema_template_and_validate():
    mod = _load(MARKETING / "seo-schema" / "scripts" / "schema_check.py", "schema_check_test")
    tpl = mod.template("SoftwareApplication", "Alice Agent", "https://example.com")
    assert mod.validate(tpl)["valid"] is True
    bad = {"@context": "https://example.org", "@type": "Article"}
    result = mod.validate(bad)
    assert result["valid"] is False
    assert any("@context" in i for i in result["issues"])
    assert any("headline" in i for i in result["issues"])


def test_drift_snapshot_and_diff(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    mod = _load(MARKETING / "seo-drift" / "scripts" / "seo_baseline.py", "seo_baseline_test")
    calls = {"state": "ok"}

    def fake_page(url):
        title = "Good" if calls["state"] == "ok" else "Changed"
        return {"status": 200, "title": title, "description": "d", "robots": "",
                "canonical": [url], "json_ld_blocks": 1}

    monkeypatch.setattr(mod, "audit_page", fake_page)
    first = mod.snapshot("mysite", ["https://example.com/"])
    assert first["changes"]["https://example.com/"]["new"] is True
    calls["state"] = "changed"
    second = mod.diff("mysite", ["https://example.com/"])
    assert second["changes"]["https://example.com/"]["title"] == {"before": "Good", "after": "Changed"}
