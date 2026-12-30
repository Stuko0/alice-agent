---
title: "Motion Review — Review UI motion timing, easing and reduced-motion"
sidebar_label: "Motion Review"
description: "Review UI motion timing, easing and reduced-motion"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Motion Review

Review UI motion timing, easing and reduced-motion.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/creative/motion-review` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Design`, `Motion`, `Animation`, `Interaction`, `Accessibility`, `CSS` |
| Related skills | [`ui-preflight`](/docs/user-guide/skills/bundled/creative/creative-ui-preflight), [`ui-critique`](/docs/user-guide/skills/bundled/creative/creative-ui-critique), [`claude-design`](/docs/user-guide/skills/bundled/creative/creative-claude-design) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Motion Review Skill

Review micro-interactions and animation in an existing UI for timing, easing,
purpose and user comfort. Keeps motion guidance isolated from the core prompt
and out of creative generation passes.

## When to Use

- Adding or reviewing transitions, hover states, drawers, toasts or loaders.
- Auditing CSS/GSAP motion for accessibility and perceived performance.
- Checking a design against `claude-design` §517 motion discipline.

## Prerequisites

- `ui-preflight` already run (it checks `transition: all` and reduced-motion).
- Read access to CSS/JS/JSX files.

## How to Run

1. Read `references/motion-checklist.md` with `read_file`.
2. Inspect animation declarations with `search_files` and `read_file`.
3. Score each interaction on purpose, duration, easing and escape hatch.
4. Apply minimal CSS/JS fixes with `patch`; re-run `ui-preflight`.

## Quick Reference

| Aspect | Default guidance |
|---|---|
| Micro-feedback | 100–150 ms, ease-out |
| Surface transitions | 150–250 ms, ease-in-out |
| Duration ceiling | ≤300 ms for UI controls |
| Property scope | Enumerate properties; never `transition: all` |
| Escape hatch | `@media (prefers-reduced-motion: reduce)` |

## Procedure

1. Remove loops and decorative motion that delays user action.
2. Replace `transition: all` with explicit, compositor-friendly properties.
3. Add a reduced-motion guard that removes non-essential animation.
4. Verify key interactions with `browser_*` at normal and reduced-motion settings.

## Pitfalls

- Do not animate layout properties (`width`, `top`) when transform works.
- A reduced-motion guard must not hide content or break state changes.
- `motion-review` does not replace user testing for motion sensitivity.

## Verification

- `ui-preflight` reports no `transition-all` or `reduced-motion` findings.
- Every remaining animation has a stated purpose and duration in the review.
