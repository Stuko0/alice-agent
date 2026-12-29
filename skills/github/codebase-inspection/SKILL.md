---
name: codebase-inspection
description: "Inspect codebases with pygount for LOC and languages."
version: 2.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [LOC, Code Analysis, pygount, Codebase, Metrics, Repository]
    related_skills: [github-repo-management]
prerequisites:
  commands: [pygount]
---

# Codebase Inspection Skill

Analyze a repository's lines of code, language breakdown and code-to-comment
ratios with `pygount`. It does not assess code quality or architecture.

## When to Use

- The user asks for LOC, language percentages or repo size.
- Comparing the composition of two repositories or directories.
- Estimating generated vs hand-written code.

## Prerequisites

- `pygount` installed (`pip install pygount` via `terminal`).

## How to Run

1. Run `pygount --format=summary --folders-to-skip=".git,node_modules,venv,.venv,__pycache__,.cache,dist,build,.next,.tox,*.egg-info" .`
   via `terminal` from the target directory.
2. Use `read_file` and `search_files` to inspect a specific file or language
   breakdown when the user wants detail.
3. Report totals and the dominant languages concisely.

## Quick Reference

| Goal | Native tool |
|---|---|
| Language summary | `terminal` → `pygount --format=summary` |
| Inspect specific files | `search_files target='files'`, `read_file` |
| Exclude generated code | `--folders-to-skip` flag |

## Procedure

1. Always pass `--folders-to-skip` so dependencies and build trees are not
   crawled (otherwise pygount can hang on large `node_modules`).
2. Adjust exclusions for the project type (e.g. `website/build`, `apps/desktop/release`).
3. Report code vs comment vs blank lines separately.

## Pitfalls

- LOC counts depend on exclusions; state which folders were skipped.
- Generated files and lockfiles inflate totals; exclude them explicitly.
- `pygount` is a read-only analysis tool — no files are modified.

## Verification

- The summary lists language, file count, code, comment and blank lines.
- Excluded directories are absent from the reported file counts.
