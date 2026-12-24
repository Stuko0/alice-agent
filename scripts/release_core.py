#!/usr/bin/env python3
"""Shared SemVer release logic used by scripts/release.py and CI.

Single source of truth for:
  * SemVer tag parsing / ordering
  * Conventional-Commit bump inference
  * version-file lockstep across all shipped version sources
  * release notes generation

No network calls, no git side effects — pure functions so the pipeline is
unit-testable with a temporary checkout.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")

# All shipped version sources must agree before tagging a release.
VERSION_FILES = (
    "alice_cli/__init__.py",
    "pyproject.toml",
    "apps/desktop/package.json",
    "acp_registry/agent.json",
)


def parse_semver(value: str) -> Optional[Tuple[int, int, int, str]]:
    """Parse ``1.2.3`` or ``v1.2.3-rc.1`` into (major, minor, patch, pre)."""
    m = SEMVER_RE.match((value or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4) or ""


def semver_key(value: str) -> Tuple[int, int, int, int, str]:
    parsed = parse_semver(value)
    if parsed is None:
        return (-1, -1, -1, -1, "")
    major, minor, patch, pre = parsed
    # A prerelease sorts before its corresponding stable release.
    return (major, minor, patch, 0 if pre else 1, pre)


def is_release_tag(tag: str) -> bool:
    return parse_semver(tag) is not None


def is_active_line_tag(tag: str, current_version: str) -> bool:
    """Only tags on the same major line as the shipped version count.

    Legacy CalVer tags (e.g. ``v2026.5.15``) are valid SemVer syntactically
    but would otherwise sort above the ``0.x`` series and be picked as the
    previous release.
    """
    parsed_tag = parse_semver(tag)
    parsed_current = parse_semver(current_version)
    return bool(parsed_tag and parsed_current and parsed_tag[0] == parsed_current[0])


def bump_version(current: str, part: str, *, prerelease: Optional[str] = None) -> str:
    """Bump a SemVer version by ``major``/``minor``/``patch`` (+ optional rc)."""
    parsed = parse_semver(current)
    if parsed is None:
        raise ValueError(f"Invalid SemVer version: {current!r}")
    major, minor, patch, _pre = parsed
    if part == "major":
        major, minor, patch = major + 1, 0, 0
    elif part == "minor":
        minor, patch = minor + 1, 0
    elif part == "patch":
        patch += 1
    elif part == "auto":
        raise ValueError("'auto' must be resolved with infer_bump() first")
    else:
        raise ValueError(f"Unknown bump part: {part!r}")
    result = f"{major}.{minor}.{patch}"
    if prerelease:
        result += f"-{prerelease.lstrip('-')}"
    return result


_BREAKING_RE = re.compile(r"(?i)BREAKING[ -]CHANGE|^[a-z]+(\([^)]+\))?!:")
_FEATURE_RE = re.compile(r"(?i)^feat(\([^)]+\))?:")


def infer_bump(messages: Iterable[str]) -> str:
    """Infer SemVer bump from Conventional Commits (highest wins)."""
    texts = list(messages)
    if any(_BREAKING_RE.search(t) for t in texts):
        return "major"
    if any(_FEATURE_RE.match(t.strip()) for t in texts):
        return "minor"
    return "patch"


def read_version_sources(root: Path) -> Dict[str, str]:
    """Read the version recorded in every shipped source file."""
    out: Dict[str, str] = {}
    init = root / VERSION_FILES[0]
    if init.exists():
        m = re.search(r'__version__\s*=\s*"([^"]+)"', init.read_text(encoding="utf-8"))
        if m:
            out[VERSION_FILES[0]] = m.group(1)
    pyproject = root / VERSION_FILES[1]
    if pyproject.exists():
        m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.M)
        if m:
            out[VERSION_FILES[1]] = m.group(1)
    pkg = root / VERSION_FILES[2]
    if pkg.exists():
        try:
            out[VERSION_FILES[2]] = json.loads(pkg.read_text(encoding="utf-8")).get("version", "")
        except ValueError:
            pass
    acp = root / VERSION_FILES[3]
    if acp.exists():
        try:
            out[VERSION_FILES[3]] = json.loads(acp.read_text(encoding="utf-8")).get("version", "")
        except ValueError:
            pass
    return out


def validate_version_lockstep(root: Path) -> Tuple[bool, Dict[str, str]]:
    sources = read_version_sources(root)
    expected = sources.get(VERSION_FILES[0], "")
    ok = bool(expected) and all(v == expected for v in sources.values()) and len(sources) == len(VERSION_FILES)
    return ok, sources


def update_version_files(root: Path, version: str, *, update_uv_lock: bool = True) -> List[str]:
    """Align every version source to *version*; return changed paths."""
    if parse_semver(version) is None:
        raise ValueError(f"Invalid SemVer version: {version!r}")
    changed: List[str] = []

    init = root / VERSION_FILES[0]
    if init.exists():
        text = init.read_text(encoding="utf-8")
        new = re.sub(r'__version__\s*=\s*"[^"]+"', f'__version__ = "{version}"', text)
        if new != text:
            init.write_text(new, encoding="utf-8")
            changed.append(VERSION_FILES[0])

    pyproject = root / VERSION_FILES[1]
    if pyproject.exists():
        text = pyproject.read_text(encoding="utf-8")
        new = re.sub(r'^version\s*=\s*"[^"]+"', f'version = "{version}"', text, flags=re.M)
        if new != text:
            pyproject.write_text(new, encoding="utf-8")
            changed.append(VERSION_FILES[1])

    pkg = root / VERSION_FILES[2]
    if pkg.exists():
        data = json.loads(pkg.read_text(encoding="utf-8"))
        if data.get("version") != version:
            data["version"] = version
            pkg.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            changed.append(VERSION_FILES[2])

    acp = root / VERSION_FILES[3]
    if acp.exists():
        text = acp.read_text(encoding="utf-8")
        data = json.loads(text)
        data["version"] = version
        if isinstance(data.get("distribution"), dict) and isinstance(data["distribution"].get("uvx"), dict):
            data["distribution"]["uvx"]["package"] = f"alice-agent[acp]=={version}"
        new = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        if new != text:
            acp.write_text(new, encoding="utf-8")
            changed.append(VERSION_FILES[3])

    if update_uv_lock and (root / "uv.lock").exists():
        lock_path = root / "uv.lock"
        before = lock_path.read_bytes()
        proc = subprocess.run(["uv", "lock"], cwd=str(root), capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"uv lock failed: {proc.stderr.strip()}")
        if lock_path.read_bytes() != before:
            changed.append("uv.lock")

    ok, sources = validate_version_lockstep(root)
    if not ok:
        raise RuntimeError(f"Version lockstep failed after update: {sources}")
    return changed


def generate_release_notes(
    commits: List[Dict[str, Any]],
    version: str,
    *,
    prev_tag: Optional[str] = None,
    repo_url: str = "https://github.com/Stuko0/alice-agent",
) -> str:
    """Group commits into conventional release notes."""
    sections: Dict[str, List[str]] = {
        "Features": [], "Fixes": [], "Performance": [], "Documentation": [], "Other": []
    }
    for c in commits:
        msg = str(c.get("message") or c.get("subject") or "").splitlines()[0]
        author = c.get("github_author") or c.get("author") or ""
        line = f"- {msg}" + (f" (@{author})" if author else "")
        low = msg.lower()
        if low.startswith("feat"):
            sections["Features"].append(line)
        elif low.startswith("fix"):
            sections["Fixes"].append(line)
        elif low.startswith("perf"):
            sections["Performance"].append(line)
        elif low.startswith("docs"):
            sections["Documentation"].append(line)
        else:
            sections["Other"].append(line)

    lines = [f"# Alice Agent v{version}", ""]
    for title, items in sections.items():
        if items:
            lines.append(f"## {title}")
            lines.extend(items)
            lines.append("")
    compare = (
        f"**Full Changelog**: [{prev_tag}...v{version}]({repo_url}/compare/{prev_tag}...v{version})"
        if prev_tag else f"**Commits**: [{repo_url}/commits/v{version}]({repo_url}/commits/v{version})"
    )
    lines.append(compare)
    return "\n".join(lines) + "\n"
