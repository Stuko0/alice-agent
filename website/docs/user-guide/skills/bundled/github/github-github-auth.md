---
title: "Github Auth — Set up GitHub auth: tokens, SSH keys and gh CLI login"
sidebar_label: "Github Auth"
description: "Set up GitHub auth: tokens, SSH keys and gh CLI login"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Github Auth

Set up GitHub auth: tokens, SSH keys and gh CLI login.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/github/github-auth` |
| Version | `2.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `GitHub`, `Authentication`, `Git`, `gh-cli`, `SSH`, `Setup` |
| Related skills | [`github-pr-workflow`](/docs/user-guide/skills/bundled/github/github-github-pr-workflow), [`github-code-review`](/docs/user-guide/skills/bundled/github/github-github-code-review), [`github-issues`](/docs/user-guide/skills/bundled/github/github-github-issues), [`github-repo-management`](/docs/user-guide/skills/bundled/github/github-github-repo-management) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# GitHub Auth Skill

Configure GitHub credentials for Alice's GitHub skills and MCP catalog entry.
It covers token, SSH and `gh` CLI setup; it does not manage GitHub
organizations or rotate secrets automatically.

## When to Use

- A GitHub operation fails with 401/403 or "No GITHUB_TOKEN found".
- The user wants to connect a personal access token or SSH key.
- Preparing the `github` MCP catalog entry for the first time.

## Prerequisites

- Secrets belong in `~/.alice/.env` (`GITHUB_TOKEN`), never in `config.yaml`.
- Optional: `gh` CLI for interactive browser login.

## How to Run

1. Check existing auth with `terminal` running
   `python3 skills/github/scripts/github_cli.py whoami`.
2. If authenticated, continue with the requested GitHub skill.
3. Otherwise create a fine-grained PAT (minimal repo scope) and store it in
   `~/.alice/.env` using `alice setup` or `patch` on the `.env` file.
4. Optionally run `gh auth login` via `terminal` for browser-based auth.
   Use `read_file` on `~/.alice/.env` only to confirm the key name exists —
   never expose its value.
5. For SSH remotes, generate an Ed25519 key and add the public key in GitHub
   Settings → SSH and GPG keys.

## Quick Reference

| Goal | Native tool / command |
|---|---|
| Verify auth | `terminal` → `github_cli.py whoami` |
| Store token | `patch` on `~/.alice/.env` (`GITHUB_TOKEN=...`) |
| Browser login | `terminal` → `gh auth login` |
| SSH key | `terminal` → `ssh-keygen -t ed25519` |
| MCP setup | `alice mcp install github` |

## Procedure

1. Run the `whoami` helper first; avoid creating duplicate tokens.
2. Prefer the `github` MCP server (`alice mcp install github`) when the task
   needs structured issue/PR tools, routed through `gateway/mcp_proxy.py`.
3. Prefer `gh` for interactive flows (`gh pr create`, `gh auth login`) and
   `github_cli.py api` for scripted REST calls.
4. Confirm access with a read-only call before any mutation.

## Pitfalls

- Never paste tokens into chat, logs, commits or tool arguments.
- Fine-grained PATs need explicit repository permissions; classic tokens are
  broader and should be avoided.
- `gh` auth and `GITHUB_TOKEN` are separate stores; `whoami` reports which one
  is active.

## Verification

- `github_cli.py whoami` returns the expected login and auth method.
- A read-only API call such as `api GET /user` succeeds.
- `git fetch` works over HTTPS or SSH for the target repository.
