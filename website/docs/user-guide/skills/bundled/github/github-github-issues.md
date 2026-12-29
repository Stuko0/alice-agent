---
title: "Github Issues — Create, triage, label and assign GitHub issues"
sidebar_label: "Github Issues"
description: "Create, triage, label and assign GitHub issues"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Github Issues

Create, triage, label and assign GitHub issues.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/github/github-issues` |
| Version | `2.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `GitHub`, `Issues`, `Project-Management`, `Bug-Tracking`, `Triage` |
| Related skills | [`github-auth`](/docs/user-guide/skills/bundled/github/github-github-auth), [`github-pr-workflow`](/docs/user-guide/skills/bundled/github/github-github-pr-workflow) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# GitHub Issues Skill

Create, inspect, label and assign GitHub issues using Alice's native tools or
the curated `github` MCP server. It does not close issues automatically.

## When to Use

- Filing a bug report or feature request from a conversation.
- Triaging or labeling existing issues.
- Linking a fix to an issue before opening a PR.

## Prerequisites

- `github-auth` skill completed.
- Use `templates/bug-report.md` or `templates/feature-request.md` for structure.

## How to Run

1. List or inspect issues via `terminal` →
   `github_cli.py api GET /repos/<owner/repo>/issues?state=open`.
2. Create an issue with
   `github_cli.py issue-create <owner/repo> "Title" "Body" --labels bug`,
   or use `gh issue create`, or the `github` MCP tools if installed.
3. Update labels/assignees with `api PATCH /repos/<owner/repo>/issues/<n>`
   or `gh issue edit`.
4. Confirm the resulting issue number and URL.

## Quick Reference

| Action | Native tool / command |
|---|---|
| Read issue | `terminal` → `github_cli.py api GET` |
| Create issue | `terminal` → `github_cli.py issue-create` |
| Edit labels | `api PATCH` or `gh issue edit` |
| Templates | `read_file` on `templates/` |

## Procedure

1. Search for duplicates before creating an issue.
2. Use a clear title, reproduction steps and expected vs actual behavior.
3. Attach only non-secret logs or redacted excerpts.
4. Apply the minimal labels and ask before assigning to someone else.

## Pitfalls

- Never include API keys, tokens or private user data in a public issue.
- GitHub issue bodies are Markdown; verify formatting after creation.
- Rate limits apply to unauthenticated REST calls — always authenticate.

## Verification

- The helper returns the created issue number and `html_url`.
- A follow-up `api GET` shows the expected title, body and labels.
