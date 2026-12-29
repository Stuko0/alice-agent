"""Standards and offline tests for project security skills (detection, cloud, threat model)."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "skills" / "security"
PACK = ("threat-model-project", "detection-engineering", "cloud-hardening")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_skill_standards():
    for name in PACK:
        text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
        m = re.search(r"^description: (.*)$", text, re.MULTILINE)
        assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
        assert "author: Stuko" in text
        for section in ("## When to Use", "## Prerequisites", "## How to Run",
                        "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification"):
            assert section in text, (name, section)


def test_threat_model_detects_surfaces(tmp_path):
    mod = _load(SKILLS / "threat-model-project" / "scripts" / "threat_model.py", "threat_model_test")
    (tmp_path / "auth.py").write_text("# auth\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
    report = mod.analyze(tmp_path)
    assert set(report["stride_categories"]) == {
        "Spoofing", "Tampering", "Repudiation", "Information disclosure",
        "Denial of service", "Elevation of privilege",
    }
    assert any("Authentication" in t["surface"] for t in report["threats"])


def test_detection_rules_scan(tmp_path):
    mod = _load(SKILLS / "detection-engineering" / "scripts" / "detection_rules.py", "detection_rules_test")
    assert len(mod.to_sigma(mod.RULES)) == 4
    log = tmp_path / "events.jsonl"
    log.write_text(
        '{"actor": "u1", "event": "auth_fail"}\n' * 6
        + '{"actor": "u2", "event": "login_ok"}\n'
        + '{"actor": "u3", "url": "http://169.254.169.254/latest/meta-data/"}\n',
        encoding="utf-8",
    )
    report = mod.scan_log(log)
    rules = {m["rule"] for m in report["matches"]}
    assert {"auth-bruteforce", "metadata-egress"}.issubset(rules)
    assert report["events_scanned"] == 8


def test_cloud_hardening_flags_risks(tmp_path):
    mod = _load(SKILLS / "cloud-hardening" / "scripts" / "iac_check.py", "iac_check_test")
    (tmp_path / "main.tf").write_text(
        'resource "aws_s3_bucket" "b" { acl = "public-read" }\n'
        'resource "aws_instance" "i" { metadata_options { http_tokens = "optional" } }\n',
        encoding="utf-8",
    )
    (tmp_path / "Dockerfile").write_text("FROM python:latest\nRUN something --privileged\n", encoding="utf-8")
    report = mod.check_dir(tmp_path)
    assert report["verdict"] == "fail"
    rules = {f["rule"] for f in report["findings"]}
    assert {"public-s3", "imdsv1", "floating-image", "privileged-container"}.issubset(rules)
