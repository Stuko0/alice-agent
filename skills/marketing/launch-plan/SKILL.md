---
name: launch-plan
description: "Plan a phased product launch with approval gates."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [GTM, Launch, Product-Marketing, Rollout, Approvals]
    related_skills: [product-positioning, cro-copywriting, social-listening]
---

# Launch Plan Skill

Turn a positioning brief into a phased go-to-market plan with channels,
assets, measurable targets and human approval gates. Planning only: it never
publishes posts, sends email or changes ad budgets.

## When to Use

- Preparing a release or feature launch.
- Coordinating docs, social, community and release notes.
- Defining rollout gates and rollback criteria.

## Prerequisites

- `product-positioning` brief and `brand-canon` loaded.
- `cronjob` tool if the user wants scheduled reminders (approval before create).

## How to Run

1. Read `templates/launch-plan.md` with `read_file`.
2. Fill phases from the positioning brief: pre-launch, launch day, follow-up.
3. List concrete assets (release notes, docs, demo, post variants) and owners.
4. Define success metrics and stop/rollback criteria.
5. Run `brand-critique` on outward copy; require human sign-off before sends.

## Quick Reference

| Phase | Output |
|---|---|
| Pre-launch | Assets, approvals, dry run |
| Launch day | Release notes, docs, owned channels |
| Follow-up | Metrics review, issues, iteration |

## Procedure

1. Identify the single primary channel and two supporting channels.
2. Map each asset to its source of truth in the repo.
3. Set measurable targets (docs visits, signups, issues resolved) — no guesses.
4. Mark every live action as `requires approval`.

## Pitfalls

- Do not fabricate early metrics or testimonials.
- Avoid launching across many channels with no owner.
- Never automate live sends or budget changes without explicit confirmation.

## Verification

- Plan has phases, owners, assets, metrics and rollback criteria.
- All outward-facing copy passes `brand-critique`.
