---
name: seo-content
description: "Improve content for E-E-A-T, citations and programmatic SEO."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [SEO, Content, E-E-A-T, GEO, AEO, Programmatic-SEO]
    related_skills: [seo-audit, seo-schema, seo-drift]
---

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
