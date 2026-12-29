---
title: "Seo Content — Improve content for E-E-A-T, citations and programmatic SEO"
sidebar_label: "Seo Content"
description: "Improve content for E-E-A-T, citations and programmatic SEO"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Seo Content

Improve content for E-E-A-T, citations and programmatic SEO.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/seo-content` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `SEO`, `Content`, `E-E-A-T`, `GEO`, `AEO`, `Programmatic-SEO` |
| Related skills | [`seo-audit`](/docs/user-guide/skills/bundled/marketing/marketing-seo-audit), [`seo-schema`](/docs/user-guide/skills/bundled/marketing/marketing-seo-schema), [`seo-drift`](/docs/user-guide/skills/bundled/marketing/marketing-seo-drift) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# SEO Content Skill

Improve page content for Experience, Expertise, Authoritativeness and
Trustworthiness (E-E-A-T), citation-friendly structure (GEO/AEO) and
programmatic SEO. It is an editorial workflow, not a paid keyword suite.

## When to Use

- Writing or revising docs, guides or landing pages for organic search.
- Making pages easier for AI answer engines to quote accurately.
- Designing templated pages (integrations, comparisons, glossaries) without
  producing thin duplicate content.

## Prerequisites

- Target audience and one primary search intent per page.
- `read_file` / `search_files` access to the site's content tree.
- Optional: `seo-search-console` query data for real queries (no guessing).

## How to Run

1. Use `search_files` and `read_file` to check for existing pages covering
   the same intent (avoid cannibalization).
2. Draft a page with a direct answer in the first paragraph, clear headings,
   verifiable facts with dates/sources, and author attribution.
3. Add a short FAQ or definition block only when backed by real content; pair
   it with `seo-schema` for FAQPage markup.
4. For programmatic pages, require unique data per page (not just swapped
   entity names) and validate with `seo-audit`.
5. Link related pages with descriptive internal anchors.

## Quick Reference

| Goal | Native tool / skill |
|---|---|
| Find duplicate intent | `search_files` |
| Inspect source | `read_file` |
| Real queries | `seo-search-console` |
| Markup | `seo-schema` |
| Technical check | `seo-audit`, `seo-drift` |

## Procedure

1. Pick one primary intent and one canonical URL per page.
2. Put the concise answer first, then evidence, steps and limitations.
3. Cite primary sources with dates; never fabricate metrics or quotes.
4. Add `hreflang` only for genuinely translated content, never machine
   duplicates.
5. Run `seo-audit` and `seo-drift` before publishing.

## Pitfalls

- Programmatic pages with near-identical text risk being treated as spam.
- Do not optimise for keywords the user has not verified in Search Console.
- Avoid claiming features or integrations that are not in the codebase.
- Respect `AGENTS.md` docs rules: English, no CJK locales, "For Alice".

## Verification

- One canonical URL per intent, no duplicate titles/descriptions.
- Claims are verifiable against code or cited sources.
- `seo-audit` reports no missing core metadata.
