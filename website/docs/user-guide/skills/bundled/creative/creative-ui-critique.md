---
title: "Ui Critique — Critique and polish existing UI with slop diagnostics"
sidebar_label: "Ui Critique"
description: "Critique and polish existing UI with slop diagnostics"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Ui Critique

Critique and polish existing UI with slop diagnostics.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/creative/ui-critique` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Design`, `UI`, `Critique`, `Refactoring`, `Anti-Slop`, `Polish` |
| Related skills | [`ui-preflight`](/docs/user-guide/skills/bundled/creative/creative-ui-preflight), [`claude-design`](/docs/user-guide/skills/bundled/creative/creative-claude-design), [`motion-review`](/docs/user-guide/skills/bundled/creative/creative-motion-review), [`design-reference-brief`](/docs/user-guide/skills/bundled/creative/creative-design-reference-brief) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# UI Critique Skill

Critique and refine an **existing** interface: diagnose first, treat second.
Uses the 10 AI-design slop tells and a composition-before-decoration order so
repairs fix root causes instead of recoloring symptoms.

## When to Use

- Polishing a page/component produced by `claude-design`, `sketch` or a user.
- Reviewing a PR that changes UI markup or styles.
- Auditing a design against `brand-canon` / versioned `DESIGN.md` tokens.

## Prerequisites

- Read access to the UI source (`read_file`, `search_files`).
- `ui-preflight` run first for deterministic accessibility/motion defects.

## How to Run

1. Run `ui-preflight` on the files and fix its findings.
2. Read `references/slop-tells.md`, score the UI out of 10 and list fired tells
   in a short written report **before** editing.
3. Map tells to repairs: composition (3, 8, 10) → re-layout; palette/type
   (1, 2, 9) → recolor/re-typeset; decoration (4, 5, 6, 7) → remove.
4. Apply targeted edits with `patch`, re-score, and re-run `ui-preflight`.

## Quick Reference

| Tell group | Root treatment |
|---|---|
| Feature-tile grid, center stack, wrong surface | Re-compose, choose the surface first |
| Tech gradient, generic indigo hue, default type | Recolor / re-typeset from the canon |
| Accent rail, unearned blur, monument stat, icon topper | Remove decoration, build real hierarchy |

## Procedure

1. State what the UI must accomplish and for which ICP (`brand-canon`).
2. Score the 10 tells with file/line evidence; do not edit during diagnosis.
3. Repair only what the report complained about, in the matching register.
4. Check visual hierarchy at primary and narrow viewports with `browser_*`.
5. Report what was and was not verified.

## Pitfalls

- Never diagnose and fix in one pass — the model reverts to generic polish.
- Minimal is not automatically good; dense is not automatically cluttered.
- Do not copy a reference site's proprietary assets verbatim.

## Verification

- Written slop score before and after the fix.
- `ui-preflight` returns `verdict: pass`.
- Compositional tells (3, 8, 10) no longer fire.
