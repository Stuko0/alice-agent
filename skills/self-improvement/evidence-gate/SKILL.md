---
name: evidence-gate
description: "Gate skill promotion behind evidence and approval."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [Self-Improvement, Curator, Evaluation, Governance, AST10]
    related_skills: [ast10-skill-review, secure-diff-review, update-suite]
---

# Evidence Gate Skill

Close the self-improvement loop: the LLM may **propose** a new or revised
skill, but promotion requires a deterministic evidence gate and explicit human
approval. No speculative hooks or unattended self-mutation.

## When to Use

- Promoting a skill created by `/learn` or proposed by `alice curator`.
- Before merging an agent-authored change to an existing `SKILL.md`.
- Deciding whether `curator.consolidate` evidence is strong enough to act on.

## Prerequisites

- Candidate skill directory containing `SKILL.md`.
- Frozen eval set at `$ALICE_HOME/skills/.eval/<skill>.json` with a non-empty
  `cases` list (optionally `assignments` + `results` for A/B decisions).

## How to Run

```bash
python3 skills/self-improvement/evidence-gate/scripts/evidence_gate.py \
  ~/.alice/skills/creative/my-skill --approved-by "<operator>"
```

Add `--require-usage` to demand observed usage (`tools/skill_usage.py`), and
`--eval-dir` to point at a frozen eval-set folder. Review the JSON findings
before promoting; fix every `critical`/`high` item and re-run.

## Quick Reference

| Check | Requirement |
|---|---|
| `hardline` | ≤60-char description + period, name, author |
| `ast10` | no critical/high AST01–AST10 findings |
| `skills_guard` | `should_allow_install` passes |
| `usage` | optional observed activity count |
| `eval_set` | frozen non-empty `cases` list; A/B decision when present |
| `approval` | explicit `--approved-by <human>` |

## Procedure

1. Freeze eval cases before editing the skill; never write cases after seeing
   the result.
2. Run the gate on the candidate directory (not on `main`).
3. Fix deterministic findings; do not weaken AST10 or guard rules to pass.
4. Present the evidence + diff to the human approver; promote only on `pass`.
5. Keep a backup before overwriting (`agent/curator_backup.py`) so rollback
   is one command.

## Pitfalls

- The gate is a review aid, not a sandbox; `SECURITY.md` §2.4 heuristics are
  not boundaries.
- `curator.consolidate` stays OFF by default; enable only with this gate.
- Do not store secrets or personal data in eval cases.

## Verification

- Gate returns `verdict: pass` with a named `approved_by`.
- Eval cases and approval are recorded in the curator run report.
