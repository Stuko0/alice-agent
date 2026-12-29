---
title: "Seo Drift — Detect SEO regressions between deploys with URL baselines"
sidebar_label: "Seo Drift"
description: "Detect SEO regressions between deploys with URL baselines"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Seo Drift

Detect SEO regressions between deploys with URL baselines.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/seo-drift` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `SEO`, `Baseline`, `Drift`, `Monitoring`, `CI`, `noindex`, `canonical` |
| Related skills | [`seo-audit`](/docs/user-guide/skills/bundled/marketing/marketing-seo-audit), [`seo-search-console`](/docs/user-guide/skills/bundled/productivity/productivity-seo-search-console) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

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
