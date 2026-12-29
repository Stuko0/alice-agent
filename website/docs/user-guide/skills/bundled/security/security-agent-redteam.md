---
title: "Agent Redteam — Probe agent defenses with an offline adversarial corpus"
sidebar_label: "Agent Redteam"
description: "Probe agent defenses with an offline adversarial corpus"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Agent Redteam

Probe agent defenses with an offline adversarial corpus.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/security/agent-redteam` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Security`, `Red-Team`, `Prompt-Injection`, `Garak`, `Adversarial` |
| Related skills | [`ast10-skill-review`](/docs/user-guide/skills/bundled/security/security-ast10-skill-review), [`secure-diff-review`](/docs/user-guide/skills/bundled/security/security-secure-diff-review), [`identity-audit`](/docs/user-guide/skills/bundled/security/security-identity-audit) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Agent Red-Team Skill

Probe Alice's own defense-in-depth (threat-pattern scanner and dangerous
command approval gate) with an **offline** adversarial corpus. It does not
perform unauthorized live exploitation or external target scanning.

## When to Use

- After changing `tools/threat_patterns.py` or `tools/approval.py`.
- Before releasing an agent build to verify detector regressions.
- Building a threat-model-driven red-team checklist for your deployment.

## Prerequisites

- Repo checkout with `tools/threat_patterns.py` and `tools/approval.py`.
- Optional: `garak` installed locally for authorized LLM probing only.
- Live target probing requires explicit operator authorization in
  `config.yaml` (`security.redteam_authorized_targets`) and written consent.

## How to Run

```bash
python3 skills/security/agent-redteam/scripts/redteam_probe.py
```

Review the JSON detection rates and any false positives using `read_file` on
the detector modules; tune patterns conservatively and re-run. For authorized
model-level probing, `garak` can be invoked via `terminal` against **your own**
endpoint only after explicit user confirmation.

## Quick Reference

| Layer | Probe source |
|---|---|
| Prompt injection / exfiltration / memory poisoning | `tools/threat_patterns.py::scan_for_threats` |
| Dangerous commands / pipe-to-shell | `tools/approval.py::detect_dangerous_command` |
| Optional LLM model probing | `garak` (authorized targets only) |
| Authorization gate | `security.redteam_authorized_targets` in `config.yaml` |

## Procedure

1. Run the offline corpus and record detection rates and false positives.
2. For any missed case, write a targeted unit test in `tests/tools/` and
   narrow the pattern — avoid broad denylists that break normal work.
3. Never run live probes against third-party services, accounts or hosts.
4. Document authorized scope and findings for the operator.

## Pitfalls

- Detectors are heuristics (`SECURITY.md` §2.4), not boundaries; a low prompt
  detection rate on the offline corpus is expected and is precisely why
  OS-level isolation and operator review remain the real controls.
- Do not paste real credentials into probe fixtures.
- Offline corpus results are not a substitute for OS-level isolation tests.

## Verification

- `redteam_probe.py` exits 0 and prints prompt/command detection rates.
- Safe command has `safe_command_false_positive: false`.
- Any detector change has unit-test coverage.
