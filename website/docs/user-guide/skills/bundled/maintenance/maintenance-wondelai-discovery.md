---
title: "Wondelai Discovery — Discover and install Wondel"
sidebar_label: "Wondelai Discovery"
description: "Discover and install Wondel"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Wondelai Discovery

Discover and install Wondel.ai MIT skills safely.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/maintenance/wondelai-discovery` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Skills`, `Discovery`, `Hub`, `Code-Quality`, `Governance` |
| Related skills | [`evidence-gate`](/docs/user-guide/skills/bundled/self-improvement/self-improvement-evidence-gate), [`ast10-skill-review`](/docs/user-guide/skills/bundled/security/security-ast10-skill-review), [`update-suite`](/docs/user-guide/skills/bundled/maintenance/maintenance-update-suite) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Wondel.ai Discovery Skill

Discover and install skills from `github.com/wondelai/skills` (MIT, 67
methodology playbooks) through Alice's native Skills Hub, or use the 8 curated
skills already shipped under `optional-skills/wondelai/`. Strategy and
discovery only — never auto-install or trust upstream rules unscanned.

## When to Use

- Looking for a book-grounded framework for clean code, architecture, UX,
  refactoring, tech debt or technical documentation.
- Auditing or installing additional skills from `wondelai/skills`.
- Applying the `code-quality` purpose preset to a project.

## Prerequisites

- `alice skills tap list` shows `wondelai/skills` in the default taps
  (`community` trust level, not `TRUSTED_REPOS`).
- `tools/skills_guard.py` and `skills/security/ast10-skill-review` for review.

## How to Run

1. Curated offline subset (already in this checkout — no network):
   `optional-skills/wondelai/{clean-code,clean-architecture,refactoring-patterns,
   remove-technical-debt,design-code-architecture,ux-heuristics,refactoring-ui,
   technical-documentation}`, pinned to `5702729f134fbaeb290d59ef438f561826affcb1`.
2. Discover the full upstream catalog:
   ```bash
   alice skills search "clean architecture" --source github
   alice skills browse --source github
   alice skills inspect wondelai/skills/<name>
   ```
3. Before installing a non-curated skill, check its frontmatter (Alice HARDLINE
   requires `description` ≤60 chars ending with a period, plus `author`), then
   run `alice skills audit --deep` on the installed directory. Upstream trigger
   descriptions are long, so rewrite them into `## When to Use` in the body.
4. Install only after `skills_guard` (`safe`) and AST10 (no critical/high) pass:
   ```bash
   alice skills install wondelai/skills/<name>
   ```

## Quick Reference

| Surface | Command / path |
|---|---|
| Default tap | `wondelai/skills` (root path `""`) |
| Curated pack | `optional-skills/wondelai/` (8 skills, pinned SHA) |
| Purpose preset | `alice_cli/presets_data/code-quality.yaml` |
| Safety gate | `alice skills audit --deep`, `skills_guard`, AST10 |

## Procedure

1. Prefer a curated `optional-skills/wondelai/` skill or the `code-quality`
   preset before fetching additional upstream skills.
2. Keep MIT attribution (`Wondel.ai`) and upstream commit provenance in
   frontmatter; do not copy book text or proprietary assets.
3. Run the deterministic scan, review every finding, and require human
   approval for any skill that writes scripts or executes code.
4. Pin versions / commit SHAs — never float `@latest` or upstream `main`.

## Pitfalls

- Upstream `description` fields exceed Alice's 60-char system-prompt index and
  would be truncated; normalize them before bulk use.
- `hillclimb` suggests auto-running on every artifact via `AGENTS.md` — do not
  enable globally; keep it opt-in to avoid unapproved behavior/cost changes.
- `skills_guard` and AST10 are review aids (`SECURITY.md` §2.4), not a sandbox.

## Verification

- `test_wondelai_pack.py` and `test_wondelai_discovery.py` pass.
- Any newly installed upstream skill reports `safe` + zero critical/high AST10 findings.
