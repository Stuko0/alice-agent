# Website

This website is built using [Docusaurus](https://docusaurus.io/), a modern static website generator.

## Installation

```bash
yarn
```

## Local Development

```bash
yarn start
```

This command starts a local development server and opens up a browser window. Most changes are reflected live without having to restart the server.

## Build

```bash
yarn build
```

This command generates static content into the `build` directory and can be served using any static contents hosting service.

## Deployment

Using SSH:

```bash
USE_SSH=true yarn deploy
```

Not using SSH:

```bash
GIT_USER=<Your GitHub username> yarn deploy
```

If you are using GitHub pages for hosting, this command is a convenient way to build the website and push to the `gh-pages` branch.

## Regenerating dashboard screenshots

The dashboard/model/Kanban screenshots are generated from the real Alice UI
against a throw-away `ALICE_HOME` (never your own profile):

```bash
.venv/bin/python website/scripts/capture_screenshots.py \
  --landing-img-dir <path-to-alice-web>/public/img
```

It seeds a small board and a few sessions, starts `alice dashboard`, captures
the 25 images under `static/img/`, and removes the temp home. Requires
Playwright + Chromium (`python -m playwright install chromium`).

## Diagram Linting

CI runs `ascii-guard` to lint docs for ASCII box diagrams. Use Mermaid (````mermaid`) or plain lists/tables instead of ASCII boxes to avoid CI failures.
