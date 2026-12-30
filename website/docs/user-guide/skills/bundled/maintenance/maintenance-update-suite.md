---
title: "Update Suite — Stage and approve skill updates with backup"
sidebar_label: "Update Suite"
description: "Stage and approve skill updates with backup"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Update Suite

Stage and approve skill updates with backup.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/maintenance/update-suite` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Maintenance`, `Updates`, `Skills`, `Backup`, `Governance` |
| Related skills | [`evidence-gate`](/docs/user-guide/skills/bundled/self-improvement/self-improvement-evidence-gate), [`ast10-skill-review`](/docs/user-guide/skills/bundled/security/security-ast10-skill-review), [`secure-diff-review`](/docs/user-guide/skills/bundled/security/security-secure-diff-review) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Update Suite Skill

Apply skill or toolset updates through a staged gate: run the unified read-only
drift audit, review the diff, snapshot the existing install, run AST10 +
`skills_guard` + HARDLINE checks, require explicit human approval, then apply
and post-verify. Never auto-overwrite installed skills.

## When to Use

- Before `alice skills update` or installing a hub/PR skill update.
- Applying a proposed improvement from `alice curator` or `/learn`.
- Reviewing drift reported by `alice update --audit`.

## Prerequisites

- `alice update --audit` (offline drift report; `--hub-updates` for network).
- Staged candidate skill directory; Python 3.11+.

## How to Run

```bash
alice update --audit
python3 skills/maintenance/update-suite/scripts/update_gate.py \
  /path/to/staged/skill --name my-skill
python3 skills/maintenance/update-suite/scripts/update_gate.py \
  /path/to/staged/skill --name my-skill --apply --approved-by "<operator>"
```

`plan` mode is read-only; `--apply` requires `--approved-by` and zero blockers.

## Quick Reference

| Step | Control |
|---|---|
| Drift discovery | `alice update --audit [--hub-updates]` |
| Pre-checks | HARDLINE, AST10, `skills_guard` |
| Diff | added/removed/changed-size file list |
| Backup | `$ALICE_HOME/skills/.backups/<name>-<UTC>/` |
| Promotion | `--apply --approved-by <human>` |

## Procedure

1. Run `alice update --audit`; decide which surfaces actually need updating.
2. Stage the candidate outside the active skills directory.
3. Run `update_gate.py` in plan mode and inspect the file diff.
4. Fix any blocked finding; never weaken AST10/guard rules to pass.
5. Obtain explicit approval, apply, and confirm `post_apply_ast10` is clean.
6. For agent-created skill promotion, also pass `evidence-gate`.

## Pitfalls

- AST10 and `skills_guard` are heuristics, not a sandbox (`SECURITY.md` §2.4).
- Remote-fetched skill rules can drift; pin versions and snapshot before apply.
- Do not swap toolsets mid-conversation (invalidates prompt caching).

## Verification

- Plan reports `verdict: pass` with the exact file diff.
- Apply reports `backup`, `applied: true` and a clean post-apply AST10 verdict.
