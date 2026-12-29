---
title: "Github Repo Management — Clone, create, fork repos and manage releases"
sidebar_label: "Github Repo Management"
description: "Clone, create, fork repos and manage releases"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Github Repo Management

Clone, create, fork repos and manage releases.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/github/github-repo-management` |
| Version | `2.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `GitHub`, `Repositories`, `Git`, `Releases`, `Secrets`, `Configuration` |
| Related skills | [`github-auth`](/docs/user-guide/skills/bundled/github/github-github-auth), [`github-pr-workflow`](/docs/user-guide/skills/bundled/github/github-github-pr-workflow) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# GitHub Repo Management Skill

Clone, create, fork and inspect GitHub repositories and releases using native
Alice tools and the `github` MCP catalog entry. It does not delete repos or
rotate organization secrets.

## When to Use

- Cloning or creating a repository for the user.
- Inspecting release tags, assets or CI workflows.
- Managing remotes or comparing branches.

## Prerequisites

- `github-auth` skill completed.
- `references/github-api-cheatsheet.md` for REST endpoint examples.

## How to Run

1. Clone with `terminal` → `git clone <url>` into the user's workspace.
2. Create a repo via `gh repo create` or
   `github_cli.py api POST /user/repos`.
3. Inspect releases with
   `github_cli.py api GET /repos/<owner/repo>/releases/latest`.
4. Use `read_file` and `search_files` to inspect local configuration files
   (`.github/workflows/`, `pyproject.toml`, docs).
5. For structured multi-step repo work, install `alice mcp install github`.

## Quick Reference

| Action | Native tool / command |
|---|---|
| Clone | `terminal` → `git clone` |
| Create repo | `gh repo create` or `api POST /user/repos` |
| Inspect release | `github_cli.py api GET .../releases/latest` |
| Read files | `read_file`, `search_files` |
| Remotes | `terminal` → `git remote -v` |

## Procedure

1. Confirm the target owner and visibility before creating anything.
2. Prefer HTTPS with a token or SSH key over embedding credentials in URLs.
3. Verify tags and release assets against `.github/workflows/release.yml`.
4. Never commit `.env` or secrets into a repo.

## Pitfalls

- `gh repo create` defaults to private unless `--public` is passed.
- Release tags are immutable in intent; do not retag published versions.
- GitHub API responses are paginated; use `per_page=100` and follow `Link`.

## Verification

- `git remote -v` points to the expected repository.
- Read-only API calls return the expected repo or release metadata.
