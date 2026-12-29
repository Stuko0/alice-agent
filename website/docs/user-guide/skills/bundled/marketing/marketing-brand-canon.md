---
title: "Brand Canon — Load the versioned Alice brand canon for marketing work"
sidebar_label: "Brand Canon"
description: "Load the versioned Alice brand canon for marketing work"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Brand Canon

Load the versioned Alice brand canon for marketing work.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/marketing/brand-canon` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Brand`, `Marketing`, `Voice`, `ICP`, `Guidelines` |
| Related skills | [`brand-critique`](/docs/user-guide/skills/bundled/marketing/marketing-brand-critique), [`product-positioning`](/docs/user-guide/skills/bundled/marketing/marketing-product-positioning), [`creative-brief`](/docs/user-guide/skills/bundled/marketing/marketing-creative-brief) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Brand Canon Skill

Load the repo-tracked brand canon (`references/brand-canon.yaml`) before any
marketing, positioning or copywriting work. The canon lives in **files**, not
chat memory, so it stays byte-stable and reviewable across sessions.

## When to Use

- Writing product copy, launch messaging, ad variants or social posts.
- Reviewing external or agent-generated marketing assets.
- Establishing ICP, claims policy and visual constraints for a project.

## Prerequisites

- `read_file` access to `references/brand-canon.yaml`.
- For project-specific canons: a versioned `brand/` folder in the target repo.

## How to Run

1. Read `references/brand-canon.yaml` with `read_file` before drafting.
2. Apply voice, banned words, claim-evidence and language rules to the output.
3. Run `brand-critique` (`scripts/brand_check.py`) on the finished draft.
4. For a user project, copy the YAML into its `brand/` folder and adapt it
   with `patch` — keep the "For Alice" rule for Alice-related docs.

## Quick Reference

| Canon section | Governs |
|---|---|
| `product` | Name, byline «For Alice», one-liner |
| `voice` | Tone, banned words, person |
| `claims` | Evidence requirements and forbidden claims |
| `language` | English, no CJK locales, naming rule |
| `visuals` | Palette, style, versioned assets |
| `icp` | Primary/secondary/anti-ICP |
| `compliance` | Actions requiring human approval |

## Procedure

1. Load canon -> draft -> run deterministic critique -> fix findings.
2. Never invent benchmarks, pricing or integration claims; cite sources.
3. Treat the canon as versioned source: propose PRs for brand changes rather
   than ad-hoc edits mid-conversation (keeps prompt caching stable).

## Pitfalls

- Do not substitute other assistant names for «For Alice».
- Avoid marketing filler listed in `voice.banned_words` (also enforced by
  `AGENTS.md` skill description standards).
- Do not store the canon only in chat memory or `.env`.

## Verification

- Draft passes `brand-critique` with zero critical/high findings.
- Every quantitative claim has a source or is removed.
