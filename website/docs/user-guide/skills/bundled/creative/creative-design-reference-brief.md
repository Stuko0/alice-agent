---
title: "Design Reference Brief — Pin visual references into a versioned design brief"
sidebar_label: "Design Reference Brief"
description: "Pin visual references into a versioned design brief"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Design Reference Brief

Pin visual references into a versioned design brief.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/creative/design-reference-brief` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Design`, `Art-Direction`, `References`, `Design-System`, `Brand` |
| Related skills | [`brand-canon`](/docs/user-guide/skills/bundled/marketing/marketing-brand-canon), [`creative-brief`](/docs/user-guide/skills/bundled/marketing/marketing-creative-brief), [`popular-web-designs`](/docs/user-guide/skills/bundled/creative/creative-popular-web-designs), [`design-md`](/docs/user-guide/skills/bundled/creative/creative-design-md) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Design Reference Brief Skill

Anchor art direction in a **versioned file** instead of chat memory. Turn a
reference aesthetic or company site into explicit visual constraints that
`claude-design`, `sketch` and `creative-brief` can follow without drifting.

## When to Use

- Designing a new interface or asset "in the style of" a reference.
- Recording art-direction decisions for a project's `DESIGN.md` / `brand/`.
- Preventing off-brand output across sessions or subagents.

## Prerequisites

- `brand-canon` (for Alice docs) or a project `brand/` folder / `DESIGN.md`.
- `browser_*` or `web_extract` to inspect public reference pages when needed.

## How to Run

1. Read `templates/design-reference.md` and the project's canon with `read_file`.
2. Extract palette, typography, spacing, surface and motion vocabulary from
   the reference; record source URLs and access date.
3. Write constraints to `brand/design-reference.md` (or `DESIGN.md` via
   `design-md`) with `write_file`/`patch`.
4. Run `ui-preflight` on produced artifacts and `brand-critique` on copy.

## Quick Reference

| Section | Pinned decision |
|---|---|
| Sources | URLs + access date, public material only |
| Tokens | Palette, type scale, radius, spacing |
| Composition | Surface choice, grid, density |
| Do not copy | Logos, proprietary imagery, verbatim copy |

## Procedure

1. Describe *why* each reference trait fits the ICP, not just "looks nice".
2. Translate traits into token/component rules, never raw screenshots as prompts.
3. Keep authorization/copyright boundaries explicit; reference aesthetics, do
   not reproduce protected assets verbatim.
4. Commit the brief alongside code so it stays reviewable and cache-stable.

## Pitfalls

- Remote reference pages drift; capture concrete values locally.
- Do not load large reference dumps into every conversation turn.
- Never mix CJK locales or substitute another name for «For Alice» in Alice docs.

## Verification

- Brief exists in a versioned path with sources, tokens and prohibited copies.
- Generated UI passes `ui-preflight` and matches the pinned constraints.
