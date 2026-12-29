---
title: "Cloud Hardening — Check IaC and container configs for cloud risks"
sidebar_label: "Cloud Hardening"
description: "Check IaC and container configs for cloud risks"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Cloud Hardening

Check IaC and container configs for cloud risks.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/security/cloud-hardening` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Security`, `Cloud`, `IaC`, `Terraform`, `Docker`, `Hardening` |
| Related skills | [`threat-model-project`](/docs/user-guide/skills/bundled/security/security-threat-model-project), [`detection-engineering`](/docs/user-guide/skills/bundled/security/security-detection-engineering), [`secure-diff-review`](/docs/user-guide/skills/bundled/security/security-secure-diff-review) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Cloud Hardening Skill

Run static, evidence-based hardening checks on Terraform, container and
configuration files in a user's project. It complements — not replaces —
cloud posture tools and manual IAM review.

## When to Use

- Before deploying a new cloud resource, container or CI workflow.
- Reviewing IaC changes for public buckets, wildcard IAM or IMDSv1.
- Closing cloud mitigations from `threat-model-project`.

## Prerequisites

- Read access to the target project's IaC/container files.

## How to Run

```bash
python3 skills/security/cloud-hardening/scripts/iac_check.py /path/to/project
```

Read flagged files with `read_file` and apply fixes with `patch`.

## Quick Reference

| Check | Risk |
|---|---|
| `public-s3` | Public bucket ACL/policy |
| `wildcard-iam` | `Action`/`Resource: "*"` |
| `imdsv1` | `http_tokens = optional` |
| `privileged-container` | `--privileged` / `privileged: true` |
| `floating-image` | `:latest` image tag |
| `debug-exposure` | Debug port bound to `0.0.0.0` |
| `weak-tls` | TLS 1.0/1.1 |

## Procedure

1. Run the checker and review every `file:line` finding.
2. Fix high-severity findings first (public access, wildcard IAM, IMDSv1).
3. Pin image tags/digests and restrict debug bindings to loopback.
4. Re-run until no high-severity findings remain; document accepted risks.
5. Validate the diff with `secure-diff-review`.

## Pitfalls

- Static checks miss runtime misconfigurations and IAM condition nuances.
- Fixing a wildcard blindly can break workloads; scope explicitly and test.
- Never commit cloud credentials into the repository to "fix" access.

## Verification

- JSON report lists `files_scanned`, `findings` and `verdict`.
- No high-severity finding remains without documented owner acceptance.
