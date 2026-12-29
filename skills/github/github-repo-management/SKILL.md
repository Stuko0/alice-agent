---
name: github-repo-management
description: "Clone, create, fork repos and manage releases."
version: 2.0.0
author: Stuko (Stuko0)
license: MIT
platforms: [linux, macos, windows]
metadata:
  alice:
    tags: [GitHub, Repositories, Git, Releases, Secrets, Configuration]
    related_skills: [github-auth, github-pr-workflow]
---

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
