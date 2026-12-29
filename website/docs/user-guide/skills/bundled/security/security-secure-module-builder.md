---
title: "Secure Module Builder — Implement reusable security modules in target projects"
sidebar_label: "Secure Module Builder"
description: "Implement reusable security modules in target projects"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Secure Module Builder

Implement reusable security modules in target projects.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/security/secure-module-builder` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Security`, `Implementation`, `RBAC`, `SSRF`, `Audit-Log`, `Secrets` |
| Related skills | [`threat-model-project`](/docs/user-guide/skills/bundled/security/security-threat-model-project), [`detection-engineering`](/docs/user-guide/skills/bundled/security/security-detection-engineering), [`secure-diff-review`](/docs/user-guide/skills/bundled/security/security-secure-diff-review) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Secure Module Builder Skill

Adapt battle-tested, stdlib-only security templates into a user's project:
RBAC authorization, SSRF-safe URL validation, hash-chained audit logging,
secret resolution and rate limiting. Templates are starting points, not a
complete application security program.

## When to Use

- Implementing authz, egress protection, audit trails, secret handling or
  abuse controls in a project the user is building.
- Closing mitigations from `threat-model-project`.
- Adding defense-in-depth primitives before exposing an HTTP or agent surface.

## Prerequisites

- Target project's language and existing auth/config conventions.
- Native tools `read_file`, `search_files` and `patch`.

## How to Run

1. Validate the bundled templates:
   `python3 skills/security/secure-module-builder/scripts/validate_templates.py`
2. Read the relevant `templates/<module>.py` with `read_file`.
3. Adapt it to the project's framework with `patch`, preserving the
   default-deny and least-privilege invariants.
4. Add unit tests covering allowed, denied and adversarial cases.
5. Run `secure-diff-review` on the resulting diff.

## Quick Reference

| Template | Capability |
|---|---|
| `templates/auth_rbac.py` | Default-deny RBAC + `@require_permission` |
| `templates/ssrf_guard.py` | https host allowlist + private/metadata IP block |
| `templates/audit_log.py` | Append-only hash-chained JSONL log (0600) |
| `templates/secrets.py` | Env-only secret resolution, never prints values |
| `templates/rate_limit.py` | Thread-safe token bucket |

## Procedure

1. Start from `threat-model-project` to choose which modules are needed.
2. Copy/adapt one module at a time with atomic changes and tests.
3. Never weaken default-deny checks to make a test pass.
4. Verify no secret values enter logs, tracebacks or model-visible output.
5. Escalate auth or secret-store design changes to the maintainer.

## Pitfalls

- DNS rebinding can defeat single-shot IP checks; re-validate at connect time
  in high-risk deployments.
- A hash-chained log needs secure key management to detect truncation.
- Template RBAC is in-process; distributed systems need a shared policy store.

## Verification

- `validate_templates.py` reports `valid: true`.
- Project tests cover deny-by-default, SSRF blocks and audit chain integrity.
- `secure-diff-review` reports no unresolved `fix` findings.
