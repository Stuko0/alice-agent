---
title: "Detection Engineering — Author Sigma rules and scan logs for security signals"
sidebar_label: "Detection Engineering"
description: "Author Sigma rules and scan logs for security signals"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Detection Engineering

Author Sigma rules and scan logs for security signals.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/security/detection-engineering` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Security`, `Detection`, `Sigma`, `SIEM`, `Incident-Response` |
| Related skills | [`threat-model-project`](/docs/user-guide/skills/bundled/security/security-threat-model-project), [`secure-module-builder`](/docs/user-guide/skills/bundled/security/security-secure-module-builder), [`cloud-hardening`](/docs/user-guide/skills/bundled/security/security-cloud-hardening) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Detection Engineering Skill

Author Sigma-style detection rules and scan JSONL event logs offline for
authentication abuse, privilege changes, sensitive tool invocations and cloud
metadata egress. It does not deploy detectors into a SIEM.

## When to Use

- Implementing detection coverage for a project's threat model.
- Validating that an audit log (`secure-module-builder/templates/audit_log.py`)
  produces the signals you need.
- Drafting an incident-response runbook (`references/incident-response.md`).

## Prerequisites

- Structured JSONL events with `ts`, `actor`, `event`/`tool`/`url` fields, or
  `AuditLog` output from `secure-module-builder`.

## How to Run

```bash
python3 skills/security/detection-engineering/scripts/detection_rules.py sigma --out rules.json
python3 skills/security/detection-engineering/scripts/detection_rules.py scan events.jsonl
```

Use `read_file` and `search_files` to inspect matching events; never paste
real tokens or PII into tickets or chat.

## Quick Reference

| Rule | Signal |
|---|---|
| `auth-bruteforce` | ≥5 `auth_fail` per actor |
| `privilege-escalation` | `role_change`, `grant_admin`, `sudo` |
| `anomalous-tool-invocation` | `terminal`, `execute_code`, `browser_cdp` |
| `metadata-egress` | `169.254.169.254`, `metadata.google.internal` |

## Procedure

1. Generate the base rule set and adapt field names to the project's schema.
2. Test against known-good and adversarial JSONL fixtures (no live systems).
3. Tune thresholds to reduce false positives without disabling critical rules.
4. Document triage steps and escalation contacts in the IR runbook.
5. Validate detector changes with `secure-diff-review`.

## Pitfalls

- Sigma rule syntax here is a structured baseline; translate to your SIEM's
  dialect (Splunk, Elastic, Sentinel) before deployment.
- Log gaps defeat detection — pair with tamper-evident `AuditLog`.
- Never run active exploitation to "test" detections without authorization.

## Verification

- `sigma` outputs valid JSON with all 4 rules.
- `scan` reports expected matches on fixtures and no false positives on clean logs.
