---
title: "Social Listening — Research recent social and web sentiment with sources"
sidebar_label: "Social Listening"
description: "Research recent social and web sentiment with sources"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Social Listening

Research recent social and web sentiment with sources.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/social-listening` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Social-Listening`, `Research`, `Sentiment`, `Competitors`, `Briefs` |
| Related skills | [`competitive-battlecard`](/docs/user-guide/skills/bundled/marketing/marketing-competitive-battlecard), [`product-positioning`](/docs/user-guide/skills/bundled/marketing/marketing-product-positioning), [`launch-plan`](/docs/user-guide/skills/bundled/marketing/marketing-launch-plan) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Social Listening Skill

Feed recent (last 30 days) social and web discussion into messaging and
competitor briefs using Alice's native research tools. It synthesizes
**cited** observations; it does not scrape private data or automate posting.

## When to Use

- Preparing a launch or positioning brief with current market context.
- Tracking recurring complaints, feature requests or competitor sentiment.
- Summarizing recent community feedback into actionable themes.

## Prerequisites

- `web_search`, `web_extract` and optional `x_search` (service-gated).
- `brand-canon` loaded to keep language and claims compliant.

## How to Run

1. Run 3–5 narrow queries scoped to the last 30 days via `web_search` /
   `x_search` (e.g. product name + "review", "issue", "alternative").
2. Open primary sources with `web_extract`; record URL and publication date.
3. Group findings into themes with counts and verbatim short quotes.
4. Write a brief with `## Themes`, `## Competitor signals`, `## Sources`.
5. Run `brand-critique` before sharing externally.

## Quick Reference

| Step | Native tool |
|---|---|
| Discover | `web_search`, `x_search` |
| Read source | `web_extract` |
| Local brief | `write_file` / `patch` |
| Compliance | `brand-critique` |

## Procedure

1. Separate observation from interpretation; label each clearly.
2. Do not generalize from single anecdotes; note sample size and source type.
3. Exclude CJK sources/locales for Alice docs (per repo policy).
4. Never copy personal data or private messages into briefs.

## Pitfalls

- Search indexes and social APIs are incomplete; state coverage limits.
- Sentiment heuristics can misread sarcasm — cite the original text.
- No unauthorized scraping or automated posting.

## Verification

- Brief lists ≥3 themes with cited sources and dates.
- Every claim links to a primary source; `brand-critique` passes.
