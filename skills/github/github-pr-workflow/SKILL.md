---
name: github-pr-workflow
description: "Manage GitHub PR lifecycle from branch to merge."
version: 2.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [GitHub, Pull-Requests, CI/CD, Git, Automation]
    related_skills: [github-auth, github-code-review]
---

# GitHub PR Workflow Skill

Take a change from branch through commit, PR, CI checks and merge. It never
force-pushes to `main` or merges without required checks passing.

## When to Use

- The user asks to open, update or merge a PR.
- Preparing commits with `references/conventional-commits.md`.
- Diagnosing failed CI with `references/ci-troubleshooting.md`.

## Prerequisites

- `github-auth` skill completed and clean working tree (`git status`).
- Templates under `templates/` for PR bodies.

## How to Run

1. Create a branch with `terminal` → `git switch -c <name>`.
2. Make atomic commits; read `references/conventional-commits.md` with
   `read_file` for message conventions.
3. Push with `git push -u origin HEAD`.
4. Open the PR with `gh pr create --fill` or
   `github_cli.py api POST /repos/<owner/repo>/pulls`.
5. Check status with `gh pr checks` / `gh run list`; read logs for failures.
6. Merge only after checks are green and the user confirms.

## Quick Reference

| Stage | Native tool / command |
|---|---|
| Status | `terminal` → `git status`, `git diff --stat` |
| Push | `terminal` → `git push -u origin HEAD` |
| Open PR | `terminal` → `gh pr create` |
| CI checks | `terminal` → `gh pr checks`, `gh run view` |
| Merge | `terminal` → `gh pr merge` (after confirmation) |

## Procedure

1. Verify the branch is up to date with `main` before opening the PR.
2. Keep one logical change per commit and a descriptive PR body.
3. Wait for `All required checks pass` before merging.
4. Re-verify `git diff HEAD~1..HEAD` after squash merges for unexpected
   deletions (stale-branch reverts).

## Pitfalls

- Never rewrite shared history or force-push without explicit approval.
- Merging from a stale branch can silently revert recent fixes on `main`.
- CI logs can contain secrets; redact before quoting them in chat.

## Verification

- `gh pr view` shows the expected title, body, base branch and checks.
- Required checks are green; merge commit contains only intended changes.
