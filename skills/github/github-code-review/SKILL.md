---
name: github-code-review
description: "Review local diffs and GitHub PRs, post inline comments."
version: 2.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [GitHub, Code-Review, Pull-Requests, Git, Quality]
    related_skills: [github-auth, github-pr-workflow]
---

# GitHub Code Review Skill

Review local changes before pushing or inspect an open GitHub PR and post
review comments. It does not auto-merge PRs or bypass required checks.

## When to Use

- Before opening or merging a PR on `main`.
- The user asks to review PR #N or summarize a diff.
- Checking a diff for debug prints, secrets, conflicts or unsafe patterns.

## Prerequisites

- `github-auth` skill completed (token or `gh` login).
- For PR-level operations: `gh` CLI or `GITHUB_TOKEN` in `~/.alice/.env`.

## How to Run

1. For local changes, run `git diff main...HEAD --stat` and
   `git diff main...HEAD` via `terminal`.
2. For a PR, run
   `python3 skills/github/scripts/github_cli.py pr-diff <owner/repo> <number>`.
3. Read changed files fully with `read_file`; use `search_files` for patterns
   such as `TODO`, `print(`, `console.log`, secrets or conflict markers.
4. Post a summary with `github_cli.py pr-comment <owner/repo> <number> "..."`
   or `gh pr comment`, or use the `github` MCP review tools if installed.
5. Format findings with `references/review-output-template.md`.

## Quick Reference

| Action | Native tool / command |
|---|---|
| Local diff | `terminal` → `git diff main...HEAD` |
| PR diff | `terminal` → `github_cli.py pr-diff` |
| Read file | `read_file` |
| Search patterns | `search_files` |
| Post summary | `github_cli.py pr-comment` or `gh pr comment` |

## Procedure

1. Start with `--stat` to scope the change, then read the full diff.
2. Verify behavior against the request: every line should trace to it.
3. Flag concrete defects with file:line references; separate blockers from
   suggestions.
4. Check for leaked credentials, conflict markers and stale snapshots.
5. Post one concise review comment; never approve a PR the user did not ask
   you to approve.

## Pitfalls

- Do not post review comments on public repos without user confirmation.
- Diffs can hide generated files and lockfiles; inspect them deliberately.
- `pr-diff` uses `gh`; fall back to `api GET /repos/{owner}/{repo}/pulls/{n}/files`
  when `gh` is unavailable.

## Verification

- Review cites exact file paths and line numbers.
- No secret or token appears in the posted comment.
- The user's requested issues are all addressed before posting.
