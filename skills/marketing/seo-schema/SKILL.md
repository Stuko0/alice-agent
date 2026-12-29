---
name: seo-schema
description: "Draft and validate JSON-LD structured data for SEO."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [SEO, JSON-LD, Schema.org, GEO, Rich-Results]
    related_skills: [seo-audit, seo-drift]
---

# SEO Schema Skill

Generate and structurally validate JSON-LD markup (`SoftwareApplication`,
`Article`, `FAQPage`, `BreadcrumbList`, `Organization`, `WebSite`) with a
stdlib helper script. It does not submit markup to search engines.

## When to Use

- Adding or fixing schema.org JSON-LD on a page.
- Checking whether generated markup has `@context`, `@type` and required
  fields before shipping.
- Making content citation-friendly for AI answer engines (GEO/AEO).

## Prerequisites

- The site's HTML template or file path where JSON-LD will be inserted.
- For final verification: access to Google Rich Results Test and the Schema
  Markup Validator (via `browser_navigate` or `web_extract`).

## How to Run

```bash
python3 skills/marketing/seo-schema/scripts/schema_check.py template software --name "Alice Agent" --url https://example.com
python3 skills/marketing/seo-schema/scripts/schema_check.py validate path/to/schema.json
```

Use `read_file` and `patch` on the site's template to insert the validated
`<script type="application/ld+json">` block.

## Quick Reference

| Action | Command / tool |
|---|---|
| Draft template | `terminal` → `schema_check.py template` |
| Offline validation | `terminal` → `schema_check.py validate` |
| Insert markup | `patch` on the HTML/template |
| Live validation | `browser_navigate` → Rich Results Test |

## Procedure

1. Pick the schema type that matches the page's primary entity.
2. Generate a template and fill every required field with real, verifiable
   values (never invent ratings, dates or authors).
3. Validate structurally with the helper, then insert via `patch`.
4. Validate the live URL in Google's Rich Results Test and Schema Markup
   Validator before shipping.

## Pitfalls

- Markup must describe visible page content; mismatches can cause manual
  actions.
- Multiple JSON-LD blocks on one page should use a consistent `@graph` or
  distinct `@id` values.
- Offline validation does not replace search-engine validators.

## Verification

- `schema_check.py validate` returns `{"valid": true}`.
- Rich Results Test reports no errors for the deployed URL.
