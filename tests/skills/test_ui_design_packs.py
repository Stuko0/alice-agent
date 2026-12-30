"""Standards and offline tests for UI preflight, critique, motion and reference skills."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CREATIVE = ROOT / "skills" / "creative"
PACK = ("ui-preflight", "ui-critique", "motion-review", "design-reference-brief")
SECTIONS = ("## When to Use", "## Prerequisites", "## How to Run",
            "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification")


def _load():
    script = CREATIVE / "ui-preflight" / "scripts" / "ui_audit.py"
    spec = importlib.util.spec_from_file_location("ui_audit_test", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("name", PACK)
def test_design_pack_skill_standards(name):
    text = (CREATIVE / name / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m, name
    desc = m.group(1).strip().strip('"')
    assert 0 < len(desc) <= 60 and desc.endswith("."), (name, desc)
    assert "author: Stuko" in text, name
    positions = [text.index(s) for s in SECTIONS]
    assert positions == sorted(positions), name


def test_ui_audit_clean_artifact_passes(tmp_path):
    mod = _load()
    html = ('<!doctype html><html lang="en"><head><meta name="viewport" '
            'content="width=device-width"></head><body><h1>Alice Agent</h1>'
            '<h2>Features</h2><img src="a.png" alt="Diagram"><label for="e">Email</label>'
            '<input id="e" type="email"><button aria-label="Send">Go</button></body></html>')
    css = ('.card { color: #111111; background: #ffffff; transition: opacity 150ms ease; }\n'
           ':focus-visible { outline: 2px solid #111; }\n'
           '@media (prefers-reduced-motion: reduce) { * { transition: none; } }\n')
    (tmp_path / "page.html").write_text(html, encoding="utf-8")
    (tmp_path / "styles.css").write_text(css, encoding="utf-8")
    report = mod.audit_paths([tmp_path / "page.html", tmp_path / "styles.css"])
    assert report["verdict"] == "pass"
    assert report["findings"] == []


def test_ui_audit_flags_a11y_motion_and_contrast(tmp_path):
    mod = _load()
    (tmp_path / "bad.html").write_text(
        '<!doctype html><html><head></head><body><h1>Title</h1><h3>Skip</h3>'
        '<img src="x.png"><input type="text" placeholder="Email">'
        '<button><svg></svg></button></body></html>',
        encoding="utf-8",
    )
    (tmp_path / "bad.css").write_text(
        ".x { color: #777777; background: #ffffff; transition: all 200ms; }",
        encoding="utf-8",
    )
    report = mod.audit_paths([tmp_path / "bad.html", tmp_path / "bad.css"])
    assert report["verdict"] == "fix"
    rules = {f["rule"] for f in report["findings"]}
    assert {"img-alt", "input-label", "control-name", "heading-order",
            "viewport", "lang", "transition-all", "reduced-motion",
            "focus-visible", "contrast"}.issubset(rules)
