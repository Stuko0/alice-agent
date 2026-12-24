#!/usr/bin/env python3
"""CI-facing release preparation step (no git writes, no network).

Computes the next SemVer version, validates version-file lockstep, and with
``--apply`` aligns all version sources + writes ``.github/release-notes/<tag>.md``.
The orchestrating workflow commits, tags, and creates the single GitHub release.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from scripts.release_core import (  # noqa: E402
    bump_version,
    generate_release_notes,
    is_active_line_tag,
    semver_key,
    update_version_files,
    validate_version_lockstep,
)


def _git(*args: str) -> str:
    res = subprocess.run(
        ["git", *args], cwd=str(REPO_ROOT), capture_output=True, text=True, check=False
    )
    return res.stdout.strip() if res.returncode == 0 else ""


def _commits_since(tag: str) -> list[dict]:
    spec = f"{tag}..HEAD" if tag else "HEAD"
    raw = _git("log", spec, "--pretty=format:%H%x1f%s%x1f%an")
    out = []
    for line in raw.splitlines():
        parts = line.split("\x1f")
        if len(parts) >= 2:
            out.append({"sha": parts[0], "message": parts[1], "author": parts[2] if len(parts) > 2 else ""})
    return out


def prepare(
    bump: str = "auto",
    prerelease: str = "",
    apply: bool = False,
    *,
    update_uv_lock: bool = True,
) -> dict:
    ok, sources = validate_version_lockstep(REPO_ROOT)
    if not ok:
        raise RuntimeError(f"Version sources out of lockstep before release: {sources}")

    all_tags = [t for t in _git("tag", "-l").splitlines() if t.strip()]
    current = sources["alice_cli/__init__.py"]
    release_tags = sorted(
        [t for t in all_tags if is_active_line_tag(t, current)], key=semver_key
    )
    prev_tag = release_tags[-1] if release_tags else None

    commits = _commits_since(prev_tag or "")
    if bump == "auto":
        from scripts.release_core import infer_bump

        chosen = infer_bump(c["message"] for c in commits) if commits else "patch"
    else:
        chosen = bump
    new_version = bump_version(current, chosen, prerelease=prerelease or None)
    tag = f"v{new_version}"

    if prev_tag and semver_key(tag) <= semver_key(prev_tag):
        raise RuntimeError(f"Target {tag} does not advance {prev_tag}")
    if tag in all_tags:
        raise RuntimeError(f"Tag {tag} already exists")

    notes = generate_release_notes(commits, new_version, prev_tag=prev_tag)
    notes_path = REPO_ROOT / ".github" / "release-notes" / f"{tag}.md"
    changed = []
    if apply:
        changed = update_version_files(REPO_ROOT, new_version, update_uv_lock=update_uv_lock)
        notes_path.parent.mkdir(parents=True, exist_ok=True)
        notes_path.write_text(notes, encoding="utf-8")
        changed.append(str(notes_path.relative_to(REPO_ROOT)))

    return {
        "current_version": current,
        "new_version": new_version,
        "tag": tag,
        "bump": chosen,
        "prev_tag": prev_tag,
        "prerelease": bool(prerelease),
        "commit_count": len(commits),
        "changed_files": changed,
        "notes_path": str(notes_path.relative_to(REPO_ROOT)),
        "notes": notes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare a SemVer release")
    parser.add_argument("--bump", choices=["auto", "major", "minor", "patch"], default="auto")
    parser.add_argument("--prerelease", default="")
    parser.add_argument("--apply", action="store_true", help="Write version files + notes")
    args = parser.parse_args()
    try:
        result = prepare(args.bump, args.prerelease, args.apply)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
