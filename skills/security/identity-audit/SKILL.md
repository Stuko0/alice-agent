---
name: identity-audit
description: "Audit non-human identities, scopes and allowlists."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [Security, Identity, Credentials, Least-Privilege, Governance]
    related_skills: [ast10-skill-review, secure-diff-review, agent-redteam]
---

# Identity Audit Skill

Inventory Alice's non-human identities and posture: credential **names** and
scopes (never values), OAuth token file permissions, gateway allowlist sizes
and installed MCP servers. Flags broad allow-all flags and non-secret
`ALICE_*` env drift; supports least-privilege review (AST09).

## When to Use

- Periodic credential/access review or after installing new MCP servers.
- Checking that no `*_ALLOW_ALL_USERS` or `allow_private_urls` flag is set.
- Preparing an authorization/governance report for your deployment.

## Prerequisites

- `ALICE_HOME` pointing at the profile to audit (default `~/.alice`).

## How to Run

```bash
python3 skills/security/identity-audit/scripts/identity_audit.py --out ~/.alice/security/identity-audit.json
```

Use `read_file` on `config.yaml` to review flagged allowlists; never read or
echo secret values from `.env` into chat.

## Quick Reference

| Surface | Audited field |
|---|---|
| `.env` | Key names only, secret-looking classification |
| OAuth files | Filename + Unix mode bits |
| Gateway | Allowlist entry counts |
| MCP | Installed server names, transport, OAuth flag |

## Procedure

1. Run the audit script and read the JSON findings.
2. Remove or justify any `allow-all-flag` finding with the operator.
3. Migrate non-secret `ALICE_*` keys to `config.yaml`.
4. Verify OAuth token files are mode `0600` and revoke unused credentials.
5. Re-run and archive the report under `$ALICE_HOME/security/`.

## Pitfalls

- The report never includes secret values; do not paste `.env` contents into
  the conversation to "complete" it.
- Allowlist sizes do not show scope differences — review `config.yaml` too.
- Profile isolation means each `ALICE_HOME` needs its own audit.

## Verification

- JSON has `env_keys`, `oauth_files`, `gateway_allowlist_sizes`, `mcp_servers`.
- `secret_values_included` is always `false`.
