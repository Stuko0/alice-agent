"""E2E tests for the SemVer release pipeline (no network, temp git checkout)."""

import json
import subprocess
from pathlib import Path

import pytest

from scripts import release_core


def _git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True
    )


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "alice"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "release@example.com")
    _git(root, "config", "user.name", "Release Bot")
    (root / "alice_cli").mkdir()
    (root / "alice_cli" / "__init__.py").write_text('__version__ = "0.26.5"\n')
    (root / "pyproject.toml").write_text('[project]\nversion = "0.26.5"\n')
    (root / "apps" / "desktop").mkdir(parents=True)
    (root / "apps" / "desktop" / "package.json").write_text('{"name": "desktop", "version": "0.26.5"}\n')
    (root / "acp_registry").mkdir()
    (root / "acp_registry" / "agent.json").write_text(
        json.dumps({"version": "0.26.5", "distribution": {"uvx": {"package": "alice-agent[acp]==0.26.5"}}}) + "\n"
    )
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "chore: initial")
    _git(root, "tag", "-a", "v0.26.5", "-m", "Alice Agent v0.26.5")
    return root


def test_semver_parsing_and_ordering():
    assert release_core.parse_semver("v0.26.5") == (0, 26, 5, "")
    assert release_core.parse_semver("1.2.3-rc.1") == (1, 2, 3, "rc.1")
    assert release_core.parse_semver("v2026.5.15") == (2026, 5, 15, "")  # legacy CalVer
    assert not release_core.is_active_line_tag("v2026.5.15", "0.26.5")
    assert release_core.is_active_line_tag("v0.26.5", "0.26.5")
    assert release_core.semver_key("v0.27.0-rc.1") < release_core.semver_key("v0.27.0")
    assert release_core.semver_key("v0.26.5") < release_core.semver_key("v0.27.0")


@pytest.mark.parametrize("messages,expected", [
    (["fix: typo"], "patch"),
    (["fix: typo", "feat: add oauth"], "minor"),
    (["feat!: drop legacy"], "major"),
    (["feat: x", "BREAKING CHANGE: y"], "major"),
])
def test_infer_bump(messages, expected):
    assert release_core.infer_bump(messages) == expected


def test_bump_version():
    assert release_core.bump_version("0.26.5", "patch") == "0.26.6"
    assert release_core.bump_version("0.26.5", "minor") == "0.27.0"
    assert release_core.bump_version("0.26.5", "major") == "1.0.0"
    assert release_core.bump_version("0.26.5", "minor", prerelease="rc.1") == "0.27.0-rc.1"


def test_version_lockstep_and_atomic_update(repo):
    ok, sources = release_core.validate_version_lockstep(repo)
    assert ok and len(sources) == 4
    changed = release_core.update_version_files(repo, "0.27.0", update_uv_lock=False)
    assert len(changed) == 4
    ok, sources = release_core.validate_version_lockstep(repo)
    assert ok and all(v == "0.27.0" for v in sources.values())
    acp = json.loads((repo / "acp_registry" / "agent.json").read_text())
    assert acp["distribution"]["uvx"]["package"] == "alice-agent[acp]==0.27.0"


def test_drift_detected(repo):
    (repo / "pyproject.toml").write_text('[project]\nversion = "9.9.9"\n')
    ok, sources = release_core.validate_version_lockstep(repo)
    assert not ok and sources["pyproject.toml"] == "9.9.9"


def test_release_prepare_ignores_legacy_calver_tag(repo, monkeypatch):
    _git(repo, "tag", "-a", "v2026.5.15", "-m", "legacy CalVer tag")
    monkeypatch.setattr(release_prepare_mod(), "REPO_ROOT", repo)
    (repo / "alice_cli" / "new.py").write_text("fix: patch\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "fix: patch")

    result = release_prepare_mod().prepare("auto", "", apply=False)
    assert result["prev_tag"] == "v0.26.5"
    assert result["new_version"] == "0.26.6"


def test_release_prepare_apply(repo, monkeypatch):
    monkeypatch.setattr(release_prepare_mod(), "REPO_ROOT", repo)
    (repo / "alice_cli" / "new.py").write_text("feat: add release pipeline\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "feat: add release pipeline")

    result = release_prepare_mod().prepare("auto", "", apply=True)
    assert result["bump"] == "minor"
    assert result["new_version"] == "0.27.0"
    assert result["tag"] == "v0.27.0"
    assert (repo / ".github" / "release-notes" / "v0.27.0.md").exists()
    ok, sources = release_core.validate_version_lockstep(repo)
    assert ok and sources["alice_cli/__init__.py"] == "0.27.0"


def release_prepare_mod():
    import importlib
    import scripts.release_prepare as mod

    return mod


def test_generate_release_notes(repo):
    notes = release_core.generate_release_notes(
        [
            {"message": "feat: add oauth", "author": "Alice"},
            {"message": "fix: crash on empty", "author": "Bob"},
        ],
        "0.27.0",
        prev_tag="v0.26.5",
    )
    assert "# Alice Agent v0.27.0" in notes
    assert "## Features" in notes and "- feat: add oauth (@Alice)" in notes
    assert "## Fixes" in notes and "- fix: crash on empty (@Bob)" in notes
    assert "v0.26.5...v0.27.0" in notes


def test_release_workflow_wiring():
    wf = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    content = (wf / "release.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in content
    assert "scripts/release_prepare.py" in content
    assert "gh release create" in content
    assert "./.github/workflows/build-cli-linux.yml" in content
    assert "gh workflow run upload_to_pypi.yml" in content
    pypi = (wf / "upload_to_pypi.yml").read_text(encoding="utf-8")
    assert "calver" not in pypi.lower() and "v20*" not in pypi
    assert "workflow_call" in pypi
    assert "SHA256SUMS" in content and "sbom.cdx.json" in content
    for name in ("build-cli-linux.yml", "build-desktop-windows.yml"):
        text = (wf / name).read_text(encoding="utf-8")
        assert "workflow_call" in text
        assert "make_latest: true" not in text
    assert "make_latest: false" in (wf / "release-notes.yml").read_text(encoding="utf-8")


def test_release_preflight_and_atomic_uv_lock():
    import yaml

    wf = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    doc = yaml.safe_load((wf / "release.yml").read_text(encoding="utf-8"))
    jobs = doc["jobs"]
    assert "preflight" in jobs
    assert jobs["prepare"]["needs"] == "preflight"
    preflight_steps = "\n".join(str(s.get("run", "")) for s in jobs["preflight"]["steps"])
    assert "refs/heads/main" in preflight_steps
    assert "git status --porcelain" in preflight_steps
    assert "All required checks pass" in preflight_steps
    assert "GITHUB_SHA" in preflight_steps
    assert "chore(release):" in preflight_steps and "HEAD~1" in preflight_steps
    pub = "\n".join(str(s.get("run", "")) for s in jobs["prepare"]["steps"])
    assert "git add" in pub and "uv.lock" in pub
    assert "setup-uv" in str(jobs["prepare"]["steps"])


def test_release_prepare_updates_uv_lock_by_default(repo, monkeypatch):
    # Create a minimal uv.lock with the package version to verify the bump path
    (repo / "uv.lock").write_text('version = 1\n\n[[package]]\nname = "alice-agent"\nversion = "0.26.5"\n')
    monkeypatch.setattr(release_prepare_mod(), "REPO_ROOT", repo)
    calls = []
    real_run = release_core.subprocess.run

    def fake_uv_lock(*args, **kwargs):
        if args[0][:2] == ["uv", "lock"]:
            calls.append(args[0])
            lock = repo / "uv.lock"
            lock.write_text(lock.read_text().replace('version = "0.26.5"', 'version = "0.26.6"'))
            return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()
        return real_run(*args, **kwargs)

    monkeypatch.setattr(release_core.subprocess, "run", fake_uv_lock)
    (repo / "alice_cli" / "new.py").write_text("fix: patch\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "fix: patch")

    result = release_prepare_mod().prepare("auto", "", apply=True)
    assert calls == [["uv", "lock"]]
    assert "uv.lock" in result["changed_files"]
    assert 'version = "0.26.6"' in (repo / "uv.lock").read_text()


def test_no_duplicate_tag_publish_triggers():
    import yaml

    wf = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    for name in (
        "build-cli-linux.yml",
        "build-desktop-windows.yml",
        "upload_to_pypi.yml",
        "docker.yml",
    ):
        doc = yaml.safe_load((wf / name).read_text(encoding="utf-8"))
        triggers = doc.get("on", doc.get(True, {}))
        assert "push" not in triggers, f"{name} still has a push trigger"
        assert "release" not in triggers, f"{name} still has a release trigger"
        assert "workflow_call" in triggers, f"{name} missing workflow_call"
    release_doc = yaml.safe_load((wf / "release.yml").read_text(encoding="utf-8"))
    called = {
        j["uses"].split("/")[-1]
        for j in release_doc["jobs"].values()
        if "uses" in j
    }
    assert {
        "build-cli-linux.yml",
        "build-desktop-windows.yml",
        "docker.yml",
    } <= called
    # PyPI is dispatched directly (not workflow_call) for OIDC trusted publishing.
    assert "gh workflow run upload_to_pypi.yml" in (wf / "release.yml").read_text(encoding="utf-8")


def test_called_workflow_permissions_are_granted():
    import yaml

    wf = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    caller = yaml.safe_load((wf / "release.yml").read_text(encoding="utf-8"))
    for job_id, job in caller["jobs"].items():
        uses = job.get("uses", "")
        if not uses.startswith("./.github/workflows/"):
            continue
        callee = yaml.safe_load((wf / uses.split("/")[-1]).read_text(encoding="utf-8"))
        granted = dict(caller.get("permissions") or {})
        granted.update(job.get("permissions") or {})
        required = dict(callee.get("permissions") or {})
        for callee_job in (callee.get("jobs") or {}).values():
            required.update(callee_job.get("permissions") or {})
        for scope, level in required.items():
            assert granted.get(scope) == level, (
                f"{job_id} calling {uses}: permission {scope}={level} not granted ({granted})"
            )


def test_sbom_generator():
    from scripts.generate_sbom import build_sbom

    sbom = build_sbom()
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["metadata"]["component"]["name"] == "alice-agent"
    assert len(sbom["components"]) > 0
