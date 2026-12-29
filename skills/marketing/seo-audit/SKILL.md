---
name: seo-audit
description: "Run technical SEO, GEO/AEO and Core Web Vitals audits."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [SEO, GEO, AEO, Core-Web-Vitals, robots, sitemap, Lighthouse]
    related_skills: [seo-search-console, seo-schema, seo-drift, seo-content]
---

# SEO Audit Skill

Run a reproducible technical SEO and GEO/AEO audit on a URL using Alice's
stdlib helper script. It checks `robots.txt` (including AI-bot access),
sitemap XML validity, on-page metadata and optional PageSpeed Insights field
metrics; it does not crawl entire sites or replace a paid SERP suite.

## When to Use

- Before or after a deploy to catch broken sitemaps, `noindex`, canonical or
  title/meta regressions.
- Checking whether AI crawlers (`GPTBot`, `ClaudeBot`, `PerplexityBot`,
  `Google-Extended`) are allowed for GEO/AEO.
- Checking Core Web Vitals (LCP/INP/CLS) via PageSpeed Insights.

## Prerequisites

- Network access for the target origin.
- Optional: `PSI_API_KEY` (or `GOOGLE_API_KEY`) in `~/.alice/.env` for
  `--psi`; secrets stay in `.env`.

## How to Run

Via `terminal` from the repo root:

```bash
python3 skills/marketing/seo-audit/scripts/seo_audit.py https://example.com/page
python3 skills/marketing/seo-audit/scripts/seo_audit.py https://example.com/page --psi
```

Use `read_file` to inspect the target's `robots.txt`/HTML source when the
report flags an issue, and `browser_navigate` + `browser_snapshot` for
JavaScript-rendered pages where the raw HTML lacks content.

## Quick Reference

| Check | Source |
|---|---|
| robots / AI bots / sitemaps | `seo_audit.py` (`robots.txt`) |
| Sitemap XML validity | `seo_audit.py` (`audit_sitemap`) |
| Title, description, canonical, hreflang, OG, JSON-LD | `seo_audit.py` (`audit_page`) |
| CWV field metrics | `seo_audit.py --psi` |
| Structured data | `seo-schema` skill |

## Procedure

1. Run the audit script and record its JSON report.
2. Fix issues in priority order: HTTP errors / `noindex` → canonical →
   title/description → sitemap/robots → structured data.
3. For GEO/AEO, confirm the site's AI-bot policy matches the user's intent
   (allowing crawlers is a deliberate choice, not a bug by default).
4. For JS-heavy pages, verify with the browser toolset and `browser_cdp`.
5. Re-run the audit and confirm the issue list shrank.

## Pitfalls

- PageSpeed Insights `field_metrics` are 28-day Chrome UX Report data, not
  a single synthetic run; label them correctly.
- Raw HTML audits miss client-rendered `<title>`/content; use the browser.
- Do not treat AI-bot blocking as automatically wrong — ask the user's policy.
- Never put API keys in command arguments echoed to chat or logs; use `.env`.

## Verification

- The JSON report has `robots`, `sitemaps` and `page` sections.
- Flagged issues are either fixed or explicitly accepted with a reason.
