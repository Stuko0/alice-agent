---
title: "Seo Search Console — SEO checks and sitemap submission via Google Search Console API"
sidebar_label: "Seo Search Console"
description: "SEO checks and sitemap submission via Google Search Console API"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Seo Search Console

SEO checks and sitemap submission via Google Search Console API.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/productivity/seo-search-console` |
| Version | `1.0.0` |
| Author | Stuko |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `SEO`, `Google`, `Search Console`, `sitemap`, `indexing` |
| Related skills | [`google-workspace`](/docs/user-guide/skills/bundled/productivity/productivity-google-workspace) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# SEO Search Console Skill

Work with Google Search Console through its official API, not through browser
automation. Browser UIs are slow, expose no accessibility tree in Google apps,
and Google rejects logins from untrusted browser fingerprints.

## When to Use

Use this skill for: verified properties, sitemap list/submit, URL indexation
inspection, and Search Analytics (clicks/impressions/CTR). Do **not** use it for
manual actions that Google only offers in the UI (e.g. the legacy "Request
indexing" button); explain that limitation and use URL inspection data instead.

## Prerequisites

- `google-workspace` skill configured with OAuth credentials in
  `~/.alice/google_token.json` and `google_client_secret.json`.
- Re-run `python skills/productivity/google-workspace/scripts/setup.py` once to
  grant the `webmasters` scopes. The token must include them; the old token does not.
- `google-api-python-client` installed (already a dependency of `google-workspace`).

## How to Run

All commands are relative to the repo root:

```bash
python skills/productivity/google-workspace/scripts/google_api.py searchconsole sites
python skills/productivity/google-workspace/scripts/google_api.py searchconsole sitemaps list --site sc-domain:stuko.dev
python skills/productivity/google-workspace/scripts/google_api.py searchconsole sitemaps submit --site sc-domain:stuko.dev --feed https://example.com/sitemap.xml
python skills/productivity/google-workspace/scripts/google_api.py searchconsole inspect https://example.com/page --site sc-domain:stuko.dev
python skills/productivity/google-workspace/scripts/google_api.py searchconsole query --site sc-domain:stuko.dev --days 28 --dimensions query,page
```

## Batch submission

After re-authenticating once, submit every public sitemap in one go:

```bash
scripts/seo_submit_sitemaps.sh
```

It uses `sc-domain:stuko.dev` (domain property covers subdomains) and submits:
`stuko.dev/sitemap.xml`, `store.stuko.dev/sitemap-index.xml`,
`alice-agent.stuko.dev/sitemap-index.xml`, and
`alice-agent.stuko.dev/docs/sitemap.xml`.

## Procedure

1. `sites` to confirm the property exists (sc-domain: or https://host/).
2. `sitemaps list` before submitting; never submit a sitemap that returns HTML.
3. `inspect` the live URL; report indexation, canonical and crawl date.
4. `query` for performance data (GSC data lags ~2 days).
5. Only if the user explicitly demands a UI-only action, fall back to the browser
   with a persistent profile and tell them login may be rejected.

## Pitfalls

- Indexing API only accepts JobPosting/BroadcastEvent; it cannot index normal pages.
- Search Console data is delayed; don't claim a submission took effect instantly.
- Never log or persist OAuth tokens or cookie values.
- Avoid `computer_use`/Zen for Google login — use the API path.

## Verification

- `sites`, `sitemaps list`, and `inspect` return JSON with no error.
- `inspect` shows `indexationState` and `userCanRequestIndexing` when available.
