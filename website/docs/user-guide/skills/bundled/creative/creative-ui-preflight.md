---
title: "Ui Preflight — Pre-ship HTML/CSS accessibility and motion audit"
sidebar_label: "Ui Preflight"
description: "Pre-ship HTML/CSS accessibility and motion audit"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Ui Preflight

Pre-ship HTML/CSS accessibility and motion audit.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/creative/ui-preflight` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Design`, `UI`, `Accessibility`, `WCAG`, `Motion`, `QA`, `Pre-Ship` |
| Related skills | [`claude-design`](/docs/user-guide/skills/bundled/creative/creative-claude-design), [`sketch`](/docs/user-guide/skills/bundled/creative/creative-sketch), [`ui-critique`](/docs/user-guide/skills/bundled/creative/creative-ui-critique), [`motion-review`](/docs/user-guide/skills/bundled/creative/creative-motion-review), [`website-clone`](/docs/user-guide/skills/bundled/software-development/software-development-website-clone) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# UI Preflight Skill

Run a deterministic accessibility/motion audit on HTML, CSS, JSX or TSX before
shipping any UI built with `claude-design`, `sketch` or `website-clone`. It
catches structural defects; it is a review aid, not a certification.

## When to Use

- After generating a landing page, prototype, deck or component in HTML/CSS.
- Before merging changes to frontend markup or styles.
- As a pre-ship gate alongside `secure-diff-review` and `brand-critique`.

## Prerequisites

- Local HTML/CSS/JSX/TSX files (Python 3.11+ stdlib for `ui_audit.py`).
- `browser` toolset for visual verification when available.

## How to Run

```bash
python3 skills/creative/ui-preflight/scripts/ui_audit.py page.html styles.css
```

Use `patch` to fix every `high`/`medium` finding, then re-run until
`verdict: pass`. Inspect the rendered page with `browser_snapshot` /
`browser_screenshot` for issues regexes cannot see.

## Quick Reference

| Rule | Severity | Check |
|---|---|---|
| `img-alt`, `input-label`, `control-name` | high | Accessible names for images, inputs, icon controls |
| `viewport`, `heading-order` | medium | Responsive meta, sequential headings |
| `transition-all`, `reduced-motion` | medium | Explicit motion properties + reduced-motion guard |
| `contrast` | medium | Inline hex color/background ratio &lt; 4.5:1 |
| `lang`, `focus-visible` | low | Document language and focus styles |

## Procedure

1. Run the audit on all changed UI files in one invocation (global rules
   consider the whole set).
2. Fix `high` findings first, then `medium`; never silence a rule to pass.
3. Verify visually at the primary viewport and one narrow viewport.
4. For design taste and slop patterns, run `ui-critique` afterwards.
5. For motion timing specifically, consult `motion-review`.

## Pitfalls

- Static checks cannot verify computed contrast from external stylesheets or
  canvas; review rendered output with `browser_*` + `vision_analyze`.
- A `pass` verdict does not prove WCAG conformance or good design.
- Do not paste secrets or user PII into HTML fixtures used for audits.

## Verification

- JSON report has `verdict`, `files_scanned` and `findings`.
- No `high` or `medium` finding remains before shipping.
