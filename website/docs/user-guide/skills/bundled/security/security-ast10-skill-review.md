---
title: "Ast10 Skill Review — Audit skills against OWASP Agentic Skills Top 10 risks"
sidebar_label: "Ast10 Skill Review"
description: "Audit skills against OWASP Agentic Skills Top 10 risks"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Ast10 Skill Review

Audit skills against OWASP Agentic Skills Top 10 risks.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/security/ast10-skill-review` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Security`, `OWASP`, `AST10`, `Skill-Governance`, `Supply-Chain` |
| Related skills | [`secure-diff-review`](/docs/user-guide/skills/bundled/security/security-secure-diff-review), [`identity-audit`](/docs/user-guide/skills/bundled/security/security-identity-audit), [`agent-redteam`](/docs/user-guide/skills/bundled/security/security-agent-redteam) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# AST10 Skill Review Skill

Review a skill (bundled, user-installed or third-party) against the
**OWASP Agentic Skills Top 10 (v1-2026)** using a deterministic script plus
human code review. It produces review evidence — not a security boundary
(`SECURITY.md` §2.4: in-process heuristics do not replace operator review).

## When to Use

- Before installing a community skill or updating a third-party skill.
- Auditing existing skills for over-privilege, supply-chain drift or
  untrusted external instructions.
- Preparing a skill inventory/governance report (AST09).

## Prerequisites

- `alice skills guard` and `alice skills audit --deep` for existing scanners.
- Python 3.11+ (stdlib only for `ast10_review.py`).

## How to Run

```bash
python3 skills/security/ast10-skill-review/scripts/ast10_review.py skills/<category>/<name>
alice skills guard <path-or-name>
alice skills audit --deep
```

Read flagged files with `read_file`; inspect shell/Python scripts fully before
allowing installation. Exit code 1 means a high/critical finding (`block`).

## Quick Reference

| AST10 risk | Deterministic check |
|---|---|
| AST01 Malicious Skills | `eval`/`exec`, pipe-to-interpreter, identity/secret file access |
| AST02 Supply Chain | Unpinned URLs / missing hashes |
| AST03 Over-Privileged | Network-capable imports, broad tool usage |
| AST04 Insecure Metadata | Frontmatter keys, YAML/Markdown parse errors |
| AST05 Untrusted External Instructions | External URLs in `SKILL.md` |
| AST06 Weak Isolation | Bundled executable scripts (review under OS isolation) |
| AST07 Update Drift | `@latest`, `@main`, `HEAD` refs |
| AST08 Poor Scanning | Combine with `skills_guard` + AST deep audit |
| AST09 No Governance | Missing `content_hash`/`signature` provenance |
| AST10 Cross-Platform Reuse | Review when porting manifests between platforms |

## Procedure

1. Run `ast10_review.py` on the skill directory and capture its JSON report.
2. Read `SKILL.md` and every script in `scripts/` completely — natural-language
   instruction injection is not caught by code patterns (AST08).
3. Verify requested permissions and external URLs against the skill's purpose.
4. Escalate any `block` verdict or AST01/AST02/AST05 finding to the user with
   exact `file:line` evidence; never silently `--force` install.
5. Record accepted risks and content hash in the skill inventory (AST09).

## Pitfalls

- Scanners are bypassable (Trail of Bits, 2026); human review is mandatory.
- A clean script does not make `SKILL.md` prose safe — read it fully.
- Do not auto-approve repository-controlled config/hooks (AST02, CVE-2025-59536).

## Verification

- JSON report covers all 10 AST10 categories with counts.
- Every high/critical finding has `file:line` evidence and an explicit decision.
