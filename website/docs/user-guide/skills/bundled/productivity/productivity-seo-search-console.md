---
title: "Seo Search Console — Query Search Console data and submit sitemaps via API"
sidebar_label: "Seo Search Console"
description: "Query Search Console data and submit sitemaps via API"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Seo Search Console

Query Search Console data and submit sitemaps via API.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/productivity/seo-search-console` |
| Version | `2.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `SEO`, `Google`, `Search Console`, `sitemap`, `indexing` |
| Related skills | [`google-workspace`](/docs/user-guide/skills/bundled/productivity/productivity-google-workspace), [`seo-audit`](/docs/user-guide/skills/bundled/marketing/marketing-seo-audit), [`seo-drift`](/docs/user-guide/skills/bundled/marketing/marketing-seo-drift) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# SEO Search Console Skill

Work with Google Search Console through its official `webmasters` API via
`terminal`, not browser automation. It covers verified properties, sitemap
submission, URL indexation inspection and Search Analytics; it does not
perform UI-only actions such as the legacy "Request indexing" button.

## When to Use

- Checking indexation, canonicals or crawl dates for specific URLs.
- Listing or submitting sitemaps and reviewing Search Analytics (queries,
  pages, clicks, impressions, CTR).
- Generating a periodic SEO baseline/report alongside `seo-drift`.

## Prerequisites

- `google-workspace` skill configured with OAuth tokens including
  `webmasters` scopes (re-run `setup.py` if upgrading an older token).
- `google-api-python-client` installed (part of `google-workspace`).
- Set `seo.site` (e.g. `sc-domain:example.com`), `seo.sitemaps` and
  `seo.inspect_urls` in `config.yaml`. `GSC_SITE` overrides the property for
  a single run. Secrets stay in `.env`/OAuth token files, never `config.yaml`.

## How to Run

Run via `terminal`, relative to the repo root:

```bash
python skills/productivity/google-workspace/scripts/google_api.py searchconsole sites
python skills/productivity/google-workspace/scripts/google_api.py searchconsole sitemaps list --site "$SITE"
python skills/productivity/google-workspace/scripts/google_api.py searchconsole inspect https://example.com/page --site "$SITE"
python skills/productivity/google-workspace/scripts/google_api.py searchconsole query --site "$SITE" --days 28 --dimensions query,page
```

Batch helpers use `skills/productivity/seo-search-console/scripts/seo_config.py`:

```bash
scripts/seo_submit_sitemaps.sh    # submit every configured sitemap
scripts/seo_report.sh             # sitemaps + inspect + 28-day analytics
```

## Quick Reference

| Goal | Command / tool |
|---|---|
| Verified properties | `terminal` → `searchconsole sites` |
| List/submit sitemaps | `terminal` → `searchconsole sitemaps list\|submit` |
| Inspect URL | `terminal` → `searchconsole inspect` |
| Search Analytics | `terminal` → `searchconsole query` |
| Read config | `read_file` on `config.yaml` (`seo` section) |

## Procedure

1. Read `seo.site` with `read_file` (or `seo_config.py`) before running calls.
2. `sitemaps list` before submitting; never submit a feed returning HTML.
3. `inspect` key URLs and report indexation state, canonicals and crawl date.
4. `query` for performance trends (GSC data lags ~2 days).
5. For UI-only actions, explain the API limitation instead of automating login.

## Pitfalls

- The Indexing API only accepts JobPosting/BroadcastEvent, not normal pages.
- Search Console data is delayed; do not claim instant indexing after submit.
- Never log or persist OAuth tokens or cookie values.
- Avoid `computer_use` for Google login — use the API path.

## Verification

- `sites`, `sitemaps list` and `inspect` return JSON without errors.
- `inspect` reports `indexationState` and `userCanRequestIndexing` when present.
