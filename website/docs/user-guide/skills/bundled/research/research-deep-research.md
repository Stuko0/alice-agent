---
title: "Deep Research — Cited research with evidence ledgers and source conflicts"
sidebar_label: "Deep Research"
description: "Cited research with evidence ledgers and source conflicts"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Deep Research

Cited research with evidence ledgers and source conflicts.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/research/deep-research` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Research`, `Evidence`, `Citations`, `Synthesis`, `Delegation`, `Deep-Research` |
| Related skills | [`research-paper-writing`](/docs/user-guide/skills/bundled/research/research-research-paper-writing), [`social-listening`](/docs/user-guide/skills/bundled/marketing/marketing-social-listening), [`competitive-battlecard`](/docs/user-guide/skills/bundled/marketing/marketing-competitive-battlecard), [`domain-intel`](/docs/user-guide/skills/optional/research/research-domain-intel) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Deep Research Skill

Turn a research question into a cited brief with a verifiable evidence ledger:
decompose, gather from primary sources (optionally via bounded parallel
subagents), bind every claim to a real URL, surface disagreements instead of
averaging them, then synthesize. Strategy and synthesis only — no unauthorized
scraping or live target probing.

## When to Use

- Multi-source questions needing claim-level citations and confidence.
- Competitive, technical or academic research where source conflicts matter.
- Building a reusable research brief for a launch, strategy or architecture decision.

## Prerequisites

- `web_search`, `web_extract`, optional `x_search` and `browser_*` toolsets.
- Optional `delegation` toolset for parallel workers (bounded by
  `delegation.max_concurrent_children` in `config.yaml`).

## How to Run

1. Write the research question and scope (time window, languages, exclusions)
   into `templates/research-brief.md`.
2. Decompose into 3–6 subquestions; gather primary sources with `web_search` /
   `web_extract` / `x_search`, optionally delegating independent subquestions.
3. Record each claim in the offline ledger:
   ```bash
   python3 skills/research/deep-research/scripts/research_ledger.py init --topic "<topic>"
   python3 skills/research/deep-research/scripts/research_ledger.py add --topic "<topic>" \
     --claim "<claim>" --source https://example.org/source --confidence high
   ```
4. Mark conflicting claims with `--contradicts C-01` rather than hiding them.
5. Run `validate` and `brief`; fix any `fix`-tier issues before delivering.

## Quick Reference

| Step | Tool |
|---|---|
| Discover / read sources | `web_search`, `web_extract`, `x_search`, `browser_*` |
| Parallel subquestions | `delegate_task` (bounded, leaf role) |
| Evidence binding | `scripts/research_ledger.py add` |
| Conflict check | `scripts/research_ledger.py validate` |
| Final brief | `scripts/research_ledger.py brief` |

## Procedure

1. Prefer primary sources (docs, papers, changelogs); record access date.
2. Never cite a URL you did not open; flagged DOIs or invented links are failures.
3. Assign confidence `high|medium|low`; low confidence requires a `--note`.
4. Surface contradictions explicitly in `## Conflicting evidence`.
5. Deliver the brief with sources and an explicit coverage/limits statement.

## Pitfalls

- Do not paste secrets or private conversation data into a shared brief.
- Search indexes are incomplete — state coverage and time window.
- For Alice-related docs keep English only, no CJK locales, and «For Alice».
- Ledger files live under `$ALICE_HOME/research/` (profile-aware), not `~/.alice`.

## Verification

- `validate` returns `verdict: pass` with every claim bound to an http(s) URL.
- Brief contains `## Claims & evidence`, `## Conflicting evidence` and `## Sources`.
