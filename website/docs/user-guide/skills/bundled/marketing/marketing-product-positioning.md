---
title: "Product Positioning — Build value props, ICP and messaging hierarchy"
sidebar_label: "Product Positioning"
description: "Build value props, ICP and messaging hierarchy"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Product Positioning

Build value props, ICP and messaging hierarchy.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/product-positioning` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Product-Marketing`, `Positioning`, `ICP`, `Value-Props`, `Messaging` |
| Related skills | [`brand-canon`](/docs/user-guide/skills/bundled/marketing/marketing-brand-canon), [`launch-plan`](/docs/user-guide/skills/bundled/marketing/marketing-launch-plan), [`competitive-battlecard`](/docs/user-guide/skills/bundled/marketing/marketing-competitive-battlecard), [`brand-critique`](/docs/user-guide/skills/bundled/marketing/marketing-brand-critique) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Product Positioning Skill

Produce a positioning brief — ICP, value propositions, messaging hierarchy,
naming and proof points — from verifiable product facts. Strategy only: it
never changes ads, budgets or live pages.

## When to Use

- Launching a product or repositioning an existing one.
- Clarifying who the product is for and what it replaces.
- Drafting value props for landing pages, docs or sales decks.

## Prerequisites

- `brand-canon` loaded (`references/brand-canon.yaml`).
- `search_files` / `read_file` access to the product's docs and README.

## How to Run

1. Read `templates/positioning.md` and the brand canon with `read_file`.
2. Gather verifiable facts (features, limits, pricing, integrations) from the
   repo/docs; never invent benchmarks.
3. Fill one ICP, 3 value props (primary + 2 supporting), proof points with
   sources, and objection answers.
4. Run `brand-critique` on the resulting brief before sharing.

## Quick Reference

| Deliverable | Template section |
|---|---|
| ICP + anti-ICP | `## Audience` |
| Value props | `## Value propositions` |
| Messaging hierarchy | `## Messaging hierarchy` |
| Proof points | `## Evidence` |

## Procedure

1. State the category frame and the concrete alternative.
2. Tie every value prop to a capability you can point to in code/docs.
3. Keep claims falsifiable; mark unknowns as "needs verification".
4. Critique against the canon and ask for human sign-off before publishing.

## Pitfalls

- Avoid filler adjectives listed in `voice.banned_words`.
- Do not position against competitors using unverified claims.
- Never substitute other assistant names for «For Alice».

## Verification

- Brief contains ICP, ≥3 value props, evidence links and objection answers.
- `brand-critique` returns `verdict: pass`.
