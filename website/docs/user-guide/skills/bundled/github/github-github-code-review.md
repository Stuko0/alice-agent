---
title: "Github Code Review — Review local diffs and GitHub PRs, post inline comments"
sidebar_label: "Github Code Review"
description: "Review local diffs and GitHub PRs, post inline comments"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Github Code Review

Review local diffs and GitHub PRs, post inline comments.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/github/github-code-review` |
| Version | `2.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `GitHub`, `Code-Review`, `Pull-Requests`, `Git`, `Quality` |
| Related skills | [`github-auth`](/docs/user-guide/skills/bundled/github/github-github-auth), [`github-pr-workflow`](/docs/user-guide/skills/bundled/github/github-github-pr-workflow) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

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
