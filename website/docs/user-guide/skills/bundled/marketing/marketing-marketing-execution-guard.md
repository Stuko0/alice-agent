---
title: "Marketing Execution Guard — Gate staged ad, CRM and send plans before execution"
sidebar_label: "Marketing Execution Guard"
description: "Gate staged ad, CRM and send plans before execution"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Marketing Execution Guard

Gate staged ad, CRM and send plans before execution.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/marketing-execution-guard` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Marketing`, `Guardrails`, `Approvals`, `Paid`, `CRM`, `Governance` |
| Related skills | [`ad-hygiene`](/docs/user-guide/skills/bundled/marketing/marketing-ad-hygiene), [`brand-critique`](/docs/user-guide/skills/bundled/marketing/marketing-brand-critique), [`launch-plan`](/docs/user-guide/skills/bundled/marketing/marketing-launch-plan) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Marketing Execution Guard Skill

Separate strategy skills from write access. Every mutation of budgets,
audiences, CRM records or live sends is written as a **staged plan** with an
explicit human approver, reviewed deterministically, and applied only through
an approved MCP/approval gate — never from a raw prompt.

## When to Use

- Before applying any `ad-hygiene` budget or audience recommendation.
- Before CRM writes or lifecycle sends through a HubSpot-style MCP.
- When configuring the `adzviser`, `supermetrics` or `hubspot` catalog entries.

## Prerequisites

- `templates/staged-plan.json` as the action schema.
- Repo policy: `.env` holds secrets only; MCP credentials and approval gates
  live outside prompts and are never echoed into chat.

## How to Run

```bash
python3 skills/marketing/marketing-execution-guard/scripts/plan_guard.py plan.json
```

Use `patch` to set `status: staged` and `approval: approved-by:<name>` for each
mutating action, re-run until `verdict: pass`, then ask the human operator to
apply the plan through the approved tool.

## Quick Reference

| Field | Requirement for mutating actions |
|---|---|
| `status` | must be `staged` |
| `approval` | must match `approved-by:<human>` |
| `reason` | tied to a skill finding or evidence |
| `target` | exact campaign/audience/list identifier |

## Procedure

1. Generate candidate actions from `ad-hygiene` / `launch-plan`, never from
   unverified assumptions.
2. Write each mutating action into `staged-plan.json` with reason and target.
3. Run `plan_guard.py`; block on `critical` findings and never weaken the rule.
4. Obtain explicit human confirmation naming the approver, then let the
   external MCP/approval gate apply the change.
5. Log the applied diff and the post-change report for audit.

## Pitfalls

- `plan_guard.py` is a heuristic review aid, not an enforcement boundary; the
  real control is the external approval gate and least-privilege MCP scopes.
- Reporting MCPs (`adzviser`, `supermetrics`) must never be treated as write
  authority.
- Do not paste API keys, audience PII or token values into plans or chat.

## Verification

- Report has `verdict: pass` and `mutating_actions` matching the plan.
- Every applied action has a named human approver and an audit record.
