---
title: "Secure Diff Review — Deterministic security pre-review before human escalation"
sidebar_label: "Secure Diff Review"
description: "Deterministic security pre-review before human escalation"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Secure Diff Review

Deterministic security pre-review before human escalation.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/security/secure-diff-review` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Security`, `Code-Review`, `Diff`, `AppSec`, `Hooks` |
| Related skills | [`ast10-skill-review`](/docs/user-guide/skills/bundled/security/security-ast10-skill-review), [`identity-audit`](/docs/user-guide/skills/bundled/security/security-identity-audit), [`agent-redteam`](/docs/user-guide/skills/bundled/security/security-agent-redteam) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Secure Diff Review Skill

Run deterministic security checks on a diff first, fix scoped findings, and
escalate risky diffs (auth, approvals, toolsets, gateway, SSRF) to a human.
This is a review workflow, not a replacement for maintainer review or
`SECURITY.md` boundaries.

## When to Use

- Before merging or pushing changes that touch security-sensitive code.
- When the user asks for a security review of a branch or patch.
- As a pre-commit/pre-PR checklist for agent-authored code.

## Prerequisites

- Git repository with a diff (`--base origin/main`) or a saved unified diff.
- Python 3.11+ (stdlib only for `security_checks.py`).

## How to Run

```bash
python3 skills/security/secure-diff-review/scripts/security_checks.py --base origin/main --head HEAD
python3 skills/security/secure-diff-review/scripts/security_checks.py --diff changes.diff
```

Inspect flagged files with `read_file` and `search_files`; apply scoped fixes
with `patch`.

## Quick Reference

| Finding | Verdict | Action |
|---|---|---|
| Secret literal | `fix` (critical) | Remove and rotate the credential |
| Unpinned action/dependency | `fix` (medium) | Pin SHA / exact version |
| `eval`/`exec`/`shell=True`/unsafe YAML | `escalate` (high) | Human review before merge |
| SSRF/private-URL weakening | `escalate` (high) | Human review + threat model |
| Boundary file touched | `escalate` | Explicit maintainer approval |

## Procedure

1. Run the deterministic checker; do not skip it on "small" diffs.
2. Fix `fix`-tier findings directly (secrets, pins) and re-run.
3. For `escalate`, read the full file and surrounding call chain, describe the
   security impact with `file:line`, and ask the human maintainer to decide.
4. Never auto-approve or weaken allowlists/approval gates to make checks pass.
5. Record the outcome in the PR description.

## Pitfalls

- Added-lines-only regex scanning misses context and semantic auth flaws.
- A `pass` verdict is not an approval; it only means no deterministic rule fired.
- Never paste real secret values into chat, PR comments or findings output.

## Verification

- Checker JSON has `verdict`, `boundary_files`, `findings` and `files_scanned`.
- Every `fix` finding is gone on re-run; every `escalate` has a human decision.
