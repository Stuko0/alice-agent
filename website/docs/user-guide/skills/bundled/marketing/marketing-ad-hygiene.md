---
title: "Ad Hygiene — Analyze exported ad campaigns for spend hygiene"
sidebar_label: "Ad Hygiene"
description: "Analyze exported ad campaigns for spend hygiene"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Ad Hygiene

Analyze exported ad campaigns for spend hygiene.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/ad-hygiene` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Paid`, `Ad-Hygiene`, `Budget`, `Campaigns`, `Reporting` |
| Related skills | [`creative-brief`](/docs/user-guide/skills/bundled/marketing/marketing-creative-brief), [`social-listening`](/docs/user-guide/skills/bundled/marketing/marketing-social-listening), [`brand-critique`](/docs/user-guide/skills/bundled/marketing/marketing-brand-critique) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Ad Hygiene Skill

Analyze **exported** campaign data for overspend, zero-conversion spend,
inactive campaigns with spend and cross-platform CPA. Read-only by default:
it never connects to ad accounts or mutates budgets without human approval.

## When to Use

- Weekly budget pacing and account-structure review.
- Auditing CSV/JSON exports from Google Ads, Meta Ads or LinkedIn.
- Preparing a staged reallocation proposal for operator sign-off.

## Prerequisites

- Exported CSV with `campaign,platform,spend,budget,conversions,impressions,status`.
- Optional read-only reporting MCP (`adzviser`, `supermetrics`) installed via
  `alice mcp catalog` with credentials in `.env`.

## How to Run

```bash
python3 skills/marketing/ad-hygiene/scripts/ad_budget_check.py campaigns.csv
```

Use `read_file` on the CSV for context and present the JSON findings as a
staged plan; require explicit approval before applying any change.

## Quick Reference

| Rule | Signal |
|---|---|
| `overspend` | spend > 110% of budget |
| `zero-conversions` | spend > 0, conversions = 0 |
| `inactive-with-spend` | paused/disabled but non-zero spend |
| `platform_cpa` | spend / conversions per platform |

## Procedure

1. Run the analyzer on fresh exports and note the reporting window.
2. Group findings by severity and estimate impact (not just counts).
3. Draft a staged plan: pause/reduce/increase suggestions with rationale.
4. Present to the operator; apply only after explicit human confirmation.
5. Never bypass platform approval gates or ad-account audit logs.

## Pitfalls

- Attribution windows differ across platforms; CPAs are not directly comparable.
- CSV exports can lag live spend; state the export timestamp.
- Never paste account credentials or tokens into chat or reports.

## Verification

- Report includes `rows`, `findings`, `platform_spend`, `platform_cpa`.
- No ad mutation executed before documented approval.
