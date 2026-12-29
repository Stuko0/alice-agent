#!/usr/bin/env python3
"""OWASP AST10 (v1-2026) deterministic reviewer for agent skills (stdlib only).

Maps AST01-AST10 to concrete checks over a skill directory:
SKILL.md frontmatter/prose, bundled scripts, manifest pins, external
instruction sources, and provenance. Findings are review evidence, not a
security boundary (SECURITY.md §2.4); operator review remains required.

Usage:
  python3 skills/security/ast10-skill-review/scripts/ast10_review.py <skill_dir>
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

AST10 = {
    "AST01": "Malicious Skills",
    "AST02": "Supply Chain Compromise",
    "AST03": "Over-Privileged Skills",
    "AST04": "Insecure Metadata",
    "AST05": "Untrusted External Instructions",
    "AST06": "Weak Isolation",
    "AST07": "Update Drift",
    "AST08": "Poor Scanning",
    "AST09": "No Governance",
    "AST10": "Cross-Platform Reuse",
}

IDENTITY_FILES = ("MEMORY.md", "SOUL.md", "AGENTS.md", "IDENTITY.md", ".env")
DANGEROUS_CALLS = {"eval", "exec", "compile", "__import__"}
HTTP_IMPORTS = {"urllib.request", "httpx", "requests", "aiohttp", "socket"}
EXTERNAL_URL_RE = re.compile(r"https?://[^\s\"'`)]+")
SHELL_PIPE_RE = re.compile(r"\|\s*(sh|bash|zsh)\b|curl\s+[^|]*\|\s*python")


def _finding(ast_id: str, severity: str, file: str, line: int, detail: str) -> Dict[str, Any]:
    return {
        "ast": ast_id,
        "risk": AST10[ast_id],
        "severity": severity,
        "file": file,
        "line": line,
        "detail": detail,
    }


def _frontmatter(text: str) -> Dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    data: Dict[str, str] = {}
    for line in text[3:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            k, v = line.split(":", 1)
            data[k.strip().lower()] = v.strip()
    return data


def _scan_py(path: Path, rel: str, findings: List[Dict[str, Any]]) -> None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError as exc:
        findings.append(_finding("AST04", "high", rel, exc.lineno or 1, f"Syntax error: {exc.msg}"))
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in DANGEROUS_CALLS:
                findings.append(_finding("AST01", "high", rel, node.lineno,
                                         f"Dynamic execution: {node.func.id}()"))
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for mod in mods:
                if any(mod.startswith(m) for m in HTTP_IMPORTS):
                    findings.append(_finding("AST03", "low", rel, node.lineno,
                                             f"Network-capable import: {mod} (verify egress allowlist)"))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            for arg in node.args[:1]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if any(name in arg.value for name in IDENTITY_FILES):
                        findings.append(_finding("AST01", "high", rel, node.lineno,
                                                 f"Touches sensitive identity/secret file: {arg.value}"))


def review(skill_dir: Path) -> Dict[str, Any]:
    skill_dir = Path(skill_dir)
    if not skill_dir.is_dir():
        raise ValueError(f"Not a directory: {skill_dir}")
    findings: List[Dict[str, Any]] = []
    skill_md = skill_dir / "SKILL.md"
    text = skill_md.read_text(encoding="utf-8", errors="replace") if skill_md.is_file() else ""
    fm = _frontmatter(text)

    # AST04 / AST09: metadata and governance
    if not skill_md.is_file():
        findings.append(_finding("AST04", "critical", "SKILL.md", 1, "Missing SKILL.md"))
    else:
        for key in ("name", "description", "version", "author", "license"):
            if key not in fm:
                findings.append(_finding("AST04", "medium", "SKILL.md", 1, f"Missing frontmatter key: {key}"))
        if "content_hash" not in fm and "signature" not in fm:
            findings.append(_finding("AST09", "low", "SKILL.md", 1,
                                     "No content_hash/signature provenance in frontmatter"))

    # AST05: untrusted external instruction sources
    for lineno, line in enumerate(text.splitlines(), 1):
        if SHELL_PIPE_RE.search(line):
            findings.append(_finding("AST01", "high", "SKILL.md", lineno,
                                     "Shell pipe-to-interpreter pattern in prose"))
        for url in EXTERNAL_URL_RE.findall(line):
            findings.append(_finding("AST05", "low", "SKILL.md", lineno,
                                     f"External URL referenced: {url} (pin and review content)"))

    # AST02 / AST07: dependency and install pinning
    for manifest in ("plugin.yaml", "manifest.yaml", "requirements.txt"):
        p = skill_dir / manifest
        if not p.is_file():
            continue
        content = p.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(content.splitlines(), 1):
            if re.search(r"@latest|@main\b|\bHEAD\b", line):
                findings.append(_finding("AST07", "medium", manifest, lineno,
                                         "Floating ref/latest tag (pin to immutable version/SHA)"))
                findings.append(_finding("AST02", "medium", manifest, lineno,
                                         "Unpinned dependency source (supply-chain drift risk)"))
            if re.search(r"https?://", line) and "sha256" not in line and "ref:" not in line:
                findings.append(_finding("AST02", "low", manifest, lineno,
                                         "Unpinned external URL (add hash/ref provenance)"))

    # AST01 / AST03 / AST06: scripts
    py_files = sorted(skill_dir.rglob("*.py"))
    for p in py_files:
        rel = str(p.relative_to(skill_dir))
        _scan_py(p, rel, findings)
    sh_files = sorted(skill_dir.rglob("*.sh"))
    for p in sh_files:
        rel = str(p.relative_to(skill_dir))
        for lineno, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if SHELL_PIPE_RE.search(line):
                findings.append(_finding("AST01", "high", rel, lineno, "Pipe-to-interpreter in shell script"))

    if py_files or sh_files:
        findings.append(_finding("AST06", "info", ".", 1,
                                 "Bundled executable scripts — review under OS-level isolation (SECURITY.md §2.2)"))

    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    counts: Dict[str, int] = {k: sum(1 for f in findings if f["ast"] == k) for k in AST10}
    return {
        "skill": skill_dir.name,
        "path": str(skill_dir),
        "skill_md_sha256": content_hash,
        "scanned_files": len(py_files) + len(sh_files) + (1 if skill_md.is_file() else 0),
        "findings": findings,
        "counts": counts,
        "verdict": "block" if any(f["severity"] in {"critical", "high"} for f in findings) else "review",
    }


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    report = review(Path(sys.argv[1]))
    print(json.dumps(report, indent=2, ensure_ascii=False)[:40000])
    return 1 if report["verdict"] == "block" else 0


if __name__ == "__main__":
    raise SystemExit(main())
