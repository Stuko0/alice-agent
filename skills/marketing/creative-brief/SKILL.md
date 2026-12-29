---
name: creative-brief
description: "Turn brand canon into versioned creative asset briefs."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [Creative, Brand, Assets, Ad-Variants, Style-Guide]
    related_skills: [brand-canon, brand-critique, ad-hygiene]
---

# Creative Brief Skill

Convert a versioned style guide/brand canon into concrete creative briefs and
generation prompts for `image_generate` / `video_generate`. Assets follow
brand constraints instead of inventing off-brand layouts.

## When to Use

- Producing ad creative, social visuals or launch asset variants.
- Keeping generated assets consistent with a project's `brand/` folder.
- Versioning prompts and outputs for review.

## Prerequisites

- Versioned `brand/` style guide (or `brand-canon` for Alice docs).
- `image_generate` / `video_generate` enabled as needed.

## How to Run

1. Read `templates/creative-brief.md` and the project brand guide with `read_file`.
2. Fill objective, ICP, single CTA and asset variants.
3. Generate prompts from the canon's visual constraints via `image_generate`
   or `video_generate`; save outputs under `brand/assets/<campaign>/v<N>/`.
4. Critique all copy with `brand-critique` before approval.

## Quick Reference

| Step | Tool |
|---|---|
| Read canon | `read_file` |
| Generate visual | `image_generate`, `video_generate` |
| Version assets | `write_file` / `patch` under `brand/assets/` |
| Copy check | `brand-critique`, `cro-copywriting` |

## Procedure

1. Pin the style guide version in the brief; do not improvise layout rules.
2. Generate one controlled variant per hypothesis (headline, angle, format).
3. Keep prompts and output paths in the brief for reproducibility.
4. Require human sign-off before any live send.

## Pitfalls

- Generated images may garble text; add copy separately with `patch`.
- Never use CJK locales or substitute another name for «For Alice».
- Do not publish assets that fail brand or CRO checks.

## Verification

- Brief lists canon source, variants, output paths and approval status.
- Every copy line passes `brand-critique`.
