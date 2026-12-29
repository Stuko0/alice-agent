---
title: "Cro Copywriting — Audit landing pages and draft conversion copy"
sidebar_label: "Cro Copywriting"
description: "Audit landing pages and draft conversion copy"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Cro Copywriting

Audit landing pages and draft conversion copy.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/cro-copywriting` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `CRO`, `Copywriting`, `Landing-Pages`, `Conversion`, `Experiments` |
| Related skills | [`brand-canon`](/docs/user-guide/skills/bundled/marketing/marketing-brand-canon), [`brand-critique`](/docs/user-guide/skills/bundled/marketing/marketing-brand-critique), [`seo-content`](/docs/user-guide/skills/bundled/marketing/marketing-seo-content) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# CRO & Copywriting Skill

Audit a landing page or draft and propose conversion-focused improvements
(headline, subhead, proof, CTA, friction reduction) backed by deterministic
checks and `brand-canon`. It writes proposals, never publishes pages.

## When to Use

- Reviewing a landing page, pricing page or onboarding email.
- Drafting headline/CTA variants for an A/B test.
- Checking copy for clarity, claims evidence and friction.

## Prerequisites

- `brand-canon` loaded; target URL or local markdown/HTML file.
- `web_extract` / `browser_snapshot` for live pages, `read_file` for local.

## How to Run

```bash
python3 skills/marketing/cro-copywriting/scripts/cro_checklist.py page.html
```

Then use `patch` on local files to apply accepted fixes and run `brand-critique`.

## Quick Reference

| Check | Script rule |
|---|---|
| Single primary CTA | `cta-count` |
| ≤60-char headline | `headline-length` |
| ≤160-char meta description | `meta-length` |
| Evidence/specificity | `specific-proof` |

## Procedure

1. Extract the visible copy and run `cro_checklist.py`.
2. Identify the one primary conversion action and remove competing CTAs.
3. Draft 2–3 headline/CTA variants with no banned claims.
4. Validate with `brand-critique` and require human sign-off before testing.

## Pitfalls

- A deterministic checklist cannot replace user research or real experiments.
- Never fabricate social proof, logos or numbers.
- Do not mutate live pages automatically.

## Verification

- Checklist reports no `high` findings on the proposed copy.
- `brand-critique` passes; variants have a defined success metric.
