---
title: "Competitive Battlecard — Draft sourced competitive battlecards for sales"
sidebar_label: "Competitive Battlecard"
description: "Draft sourced competitive battlecards for sales"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Competitive Battlecard

Draft sourced competitive battlecards for sales.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/competitive-battlecard` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Product-Marketing`, `Battlecard`, `Competitive`, `Sales`, `Research` |
| Related skills | [`product-positioning`](/docs/user-guide/skills/bundled/marketing/marketing-product-positioning), [`social-listening`](/docs/user-guide/skills/bundled/marketing/marketing-social-listening), [`brand-critique`](/docs/user-guide/skills/bundled/marketing/marketing-brand-critique) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Competitive Battlecard Skill

Build evidence-backed competitive battlecards using public docs, changelogs
and `web_extract`. It never invents competitor defects or claims unverified
pricing.

## When to Use

- Sales enablement for a specific competitor or category.
- Comparing integration, license, deployment or security posture.
- Preparing objection handling grounded in verifiable facts.

## Prerequisites

- `product-positioning` brief and `brand-canon`.
- `web_search` / `web_extract` for primary sources.

## How to Run

1. Read `templates/battlecard.md` with `read_file`.
2. Collect primary sources for both products (docs, pricing pages, repos).
3. Fill comparisons with `source` per row; mark unknown cells `Unknown`.
4. Derive talk tracks only from documented differences.
5. Run `brand-critique` on the resulting card.

## Quick Reference

| Section | Content |
|---|---|
| Where we win | Verified differentiators + source |
| Where they win | Honest parity gaps |
| Objections | Question → response → source |
| Traps | Claims to avoid making |

## Procedure

1. Quote or link sources; never paraphrase into stronger claims.
2. Record the access/verification date for every source.
3. Flag facts likely to change (pricing, model catalogs, limits).
4. Escalate to human review before distribution.

## Pitfalls

- Do not use CJK sources or locales in Alice docs/cards.
- Never claim «#1» or «guaranteed» superiority.
- Stale battlecards mislead sales more than no battlecard.

## Verification

- Every comparison row has a source and date.
- Unknowns are marked, not guessed; `brand-critique` passes.
