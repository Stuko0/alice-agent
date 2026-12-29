---
name: seo-drift
description: "Detect SEO regressions between deploys with URL baselines."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [SEO, Baseline, Drift, Monitoring, CI, noindex, canonical]
    related_skills: [seo-audit, seo-search-console]
---

# SEO Drift Skill

Snapshot SEO-critical fields per URL under `$ALICE_HOME/seo/baselines/` and
diff them between deploys. Catches accidental `noindex`, canonical swaps,
title/description edits and JSON-LD removals; it does not crawl a whole site.

## When to Use

- After a website/deploy change to verify no SEO metadata regressed.
- As a scheduled check via the `cronjob` tool (`terminal` command).
- Before publishing a release that touches page templates.

## Prerequisites

- `seo.inspect_urls` in `config.yaml` (or explicit URL list).
- Network access to the target URLs.

## How to Run

```bash
python3 skills/marketing/seo-drift/scripts/seo_baseline.py snapshot mysite https://example.com/ https://example.com/docs/
python3 skills/marketing/seo-drift/scripts/seo_baseline.py diff mysite https://example.com/ https://example.com/docs/
```

`snapshot` writes the baseline and reports changes vs the previous snapshot;
`diff` compares a baseline against live pages without overwriting it.

## Quick Reference

| Action | Command / tool |
|---|---|
| Create/update baseline | `terminal` → `seo_baseline.py snapshot` |
| Check drift | `terminal` → `seo_baseline.py diff` |
| Read baseline | `read_file` on `$ALICE_HOME/seo/baselines/<site>.json` |
| Schedule | `cronjob` tool |

## Procedure

1. Take a baseline on a known-good deploy and keep it in the profile's
   `ALICE_HOME` (never commit private or environment-specific baselines).
2. After each deploy, run `diff` on the same URL set.
3. Treat `noindex`, canonical host swaps and vanished JSON-LD as blockers;
   investigate title/description changes with the page author.
4. Update the baseline only after confirming intentional changes.

## Pitfalls

- Baselines are profile-scoped via `ALICE_HOME`; a fresh profile has none.
- Client-rendered metadata is not visible to the stdlib HTML parser; pair
  with `seo-audit` + browser checks for SPAs.
- A `diff` run with fewer URLs only checks the URLs passed.

## Verification

- `diff` returns no unexpected changes on a healthy deploy.
- Intentional updates show an explicit before/after diff.
