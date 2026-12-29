---
name: brand-critique
description: "Check marketing copy against the versioned brand canon."
version: 1.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [Brand, Marketing, Copywriting, QA, Guidelines]
    related_skills: [brand-canon, cro-copywriting, creative-brief]
---

# Brand Critique Skill

Run deterministic checks on marketing copy against `brand-canon.yaml`, then
apply editorial judgment. It checks banned words, forbidden claims, locale
and naming rules; it does not judge strategic fit.

## When to Use

- After drafting landing copy, release notes, ad variants or social posts.
- Before approving a contributor's marketing copy.
- As a pre-publish check for "For Alice" naming compliance.

## Prerequisites

- `skills/marketing/brand-canon/references/brand-canon.yaml` (or a project
  canon with the same keys).

## How to Run

```bash
python3 skills/marketing/brand-critique/scripts/brand_check.py draft.md
```

Use `patch` to fix flagged lines, then re-run until `verdict: pass`.

## Quick Reference

| Rule | Severity |
|---|---|
| Forbidden claim | critical |
| Banned marketing word / CJK locale | high |
| Missing «For Alice» / «Alice Agent» | medium |
| Overlong draft | low |

## Procedure

1. Load the canon via `brand-canon` before reading the draft.
2. Run `brand_check.py` and fix every critical/high finding.
3. Verify quantitative claims against cited sources manually.
4. Re-run and confirm `verdict: pass` before publishing or asking approval.

## Pitfalls

- Regex checks miss tone and implication; human review still required.
- Do not weaken `banned_words` or `never_claim` to pass a draft.
- Approval gates still apply before live sends or public posts.

## Verification

- JSON report has `verdict`, `findings` and `chars`.
- No critical/high finding remains.
