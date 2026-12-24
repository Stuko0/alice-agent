# Credits & Acknowledgements

Alice Agent is designed, built and maintained by **Stuko** (Stuko0) and is
released under the [MIT License](LICENSE).

Alice stands on the shoulders of several open-source agents and tools. This
file records that lineage honestly. Being here does **not** mean the upstream
projects endorse Alice, nor that any of their code is copied verbatim — some
parts are inspired by their design, some were adapted with attribution, and
some are independent implementations of standard ideas.

## Agent lineage

The agent core and tool layer were shaped by ideas and patterns from:

- **Hermes** — agent loop, tool registries, messaging gateway architecture and
  self-improving memory/skills loop.
- **OpenCode** — terminal-first UX, plugin surface and per-session model
  routing.
- **Claude (Claude Code / Anthropic)** — tool design conventions, permission
  and approval model, context-compaction strategy, and skills standard.

Where code was adapted from an upstream project, the upstream license and
copyright notice apply to that portion. Upstream projects are distributed
under their own licenses (MIT or similar); please refer to each project's
repository for its exact terms.

## Tools, standards and data

Alice interoperates with, or bundles attribution to, the following
open-source projects and standards:

- **agentskills.io** — open skill format used for `SKILL.md` files.
- **Model Context Protocol (MCP)** — tool/server interoperability standard.
- **OpenClaw** — migration target via `alice claw migrate`.
- **Honcho** (Plastic Labs) — optional user-modeling memory provider.
- **litellm** — provider normalization patterns (see `SECURITY.md` for the
  supply-chain policy that followed the upstream incident).
- All Python and Node dependencies pinned in `pyproject.toml` / `uv.lock`
  and the workspace `package.json` files, each under its own license.

## Third-party plugins and skills

Skills and plugins under `plugins/` and `optional-skills/` that originate from
external authors retain their own authorship and license metadata in their
`plugin.yaml` / `SKILL.md` frontmatter. Community contributions are credited in
git history and in the relevant skill metadata.

## Corrections

If you believe a project or author is missing or mis-attributed, please open
an issue or email **hello@stuko.dev** and we will correct this file.
