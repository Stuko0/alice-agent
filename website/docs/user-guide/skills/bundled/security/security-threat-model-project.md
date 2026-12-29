---
title: "Threat Model Project — Generate STRIDE threat models for a target project"
sidebar_label: "Threat Model Project"
description: "Generate STRIDE threat models for a target project"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Threat Model Project

Generate STRIDE threat models for a target project.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/security/threat-model-project` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Security`, `Threat-Modeling`, `STRIDE`, `AppSec`, `Architecture` |
| Related skills | [`secure-module-builder`](/docs/user-guide/skills/bundled/security/security-secure-module-builder), [`detection-engineering`](/docs/user-guide/skills/bundled/security/security-detection-engineering), [`cloud-hardening`](/docs/user-guide/skills/bundled/security/security-cloud-hardening) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Threat Model Project Skill

Produce a structured STRIDE threat model for a user's project using a
deterministic file/manifest scan plus manual review. It generates the
skeleton and mitigations; it does not claim to find every vulnerability.

## When to Use

- Starting security work on a new application or API.
- Before implementing auth, upload, webhook or admin features.
- Documenting trust boundaries for a threat-model-driven review.

## Prerequisites

- Read access to the target project directory.
- Native tools `search_files` and `read_file` for deeper inspection.

## How to Run

```bash
python3 skills/security/threat-model-project/scripts/threat_model.py /path/to/project --out THREAT_MODEL.md
```

Then read `SKILL.md`, entrypoints and config files with `read_file` to refine
the generated table.

## Quick Reference

| STRIDE | Typical project surface |
|---|---|
| Spoofing | auth/login/oauth/JWT/session files |
| Tampering | uploads, file/path handling |
| Repudiation | audit/log/event modules |
| Information disclosure | `.env`, secrets, config |
| Denial of service | API routes, webhooks, HTTP handlers |
| Elevation of privilege | admin/role/RBAC/sudo code |

## Procedure

1. Run the generator and review each surfaced evidence file.
2. Draw the trust boundaries (client → API → data store → third parties).
3. Confirm mitigations with the project owner and prioritize by impact.
4. Implement mitigations with `secure-module-builder`, then validate with
   `secure-diff-review` and `detection-engineering`.

## Pitfalls

- Filename heuristics miss logic flaws; read the actual code paths.
- Never copy secret values from `.env` into the threat model document.
- A generated model is a starting point, not a signed-off assessment.

## Verification

- JSON/Markdown report covers all six STRIDE categories with evidence.
- Each threat has a concrete mitigation and an owner decision.
