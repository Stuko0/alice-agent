---
name: update-suite
description: "Stage and approve skill updates with backup."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [Maintenance, Updates, Skills, Backup, Governance]
    related_skills: [evidence-gate, ast10-skill-review, secure-diff-review]
---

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
