---
name: secure-module-builder
description: "Implement reusable security modules in target projects."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [Security, Implementation, RBAC, SSRF, Audit-Log, Secrets]
    related_skills: [threat-model-project, detection-engineering, secure-diff-review]
---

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
