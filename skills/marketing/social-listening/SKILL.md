---
name: social-listening
description: "Research recent social and web sentiment with sources."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [Social-Listening, Research, Sentiment, Competitors, Briefs]
    related_skills: [competitive-battlecard, product-positioning, launch-plan]
---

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
