---
title: "Browser — Drive the browser for JS-rendered or interactive pages"
sidebar_label: "Browser"
description: "Drive the browser for JS-rendered or interactive pages"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Browser

Drive the browser for JS-rendered or interactive pages.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/software-development/browser` |
| Version | `1.0.0` |
| Author | Alice Agent |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `browser`, `web`, `dom`, `automation`, `screenshots` |
| Related skills | [`website-clone`](/docs/user-guide/skills/optional/software-development/software-development-website-clone) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Browser Skill

The browser tools drive a real Chromium: navigate, read the DOM, run
JavaScript, click and type, capture screenshots, inspect the network and record
a HAR. On the desktop the Workbench Browser tab shows that same browser, but the
panel may be closed, on another tab, or too narrow for the user to see it: do not
claim the user is watching. If the user should see a page, present it with the
`workbench` tool. This skill is about *when* to reach for it and the shortest
path.

## When to Use

Use the browser when the page needs a browser:

- The content is rendered by JavaScript (SPA, dashboard, docs with hydration).
- You must interact: log in, fill a form, click through a flow.
- You need the DOM/CSS (`getComputedStyle`, `document.title`, attributes).
- You need a screenshot, the network log or a HAR.
- The user gave a URL and asked to "look at it", "duplicate it" or "check it".

Prefer `web_extract` / `web_search` when the page is static text or a plain
document (`.md`, `.json`, `.txt`, API endpoint, raw file): the browser is
slower and heavier for those.

## Prerequisites

- Browser toolset (`browser`). Preloading this skill enables it.
- No API key needed for the local Chromium; cloud providers are optional.

## How to Run

The core loop is three calls:

1. `browser_navigate url=...` — starts the session and returns a snapshot.
2. `browser_snapshot` — the accessibility tree with `@eN` refs to click/type.
3. Act on a ref, then re-snapshot if the page changed.

`browser_batch` runs several commands in one call when the steps are known up
front (fill a form, then click, then snapshot).

## Quick Reference

| Task | Tool |
|---|---|
| Open a URL | `browser_navigate` |
| Page structure / refs | `browser_snapshot` (`full=true` for all text) |
| Read a value / DOM / CSS | `browser_console` with `expression` |
| Console messages, JS errors | `browser_console` (no expression) |
| Click / type / press / scroll | `browser_click`, `browser_type`, `browser_press`, `browser_scroll` |
| Hover, select, check, drag, wait, find, upload, download, PDF | `browser_act` |
| Screenshot | `browser_screenshot` (works without a vision model) |
| Visual analysis | `browser_vision` (needs a vision backend) |
| Network requests / HAR / route | `browser_network` |
| Tabs | `browser_tabs` |
| Raw CDP | `browser_cdp` (attach mode or desktop surface) |
| Several steps at once | `browser_batch` |

## Procedure

### Inspect

```
browser_navigate  url=<url>
browser_snapshot  full=true          # text content, not just interactive nodes
browser_console   expression="document.title"
browser_console                       # console messages + JS errors
```

`browser_navigate` already returns a compact snapshot; only call
`browser_snapshot` again when you need the current tree after a change.

### Interact

```
browser_type  ref=@e5 text=alice@example.com
browser_click ref=@e6
browser_console expression="location.href"     # verify the navigation
```

If the click may navigate, re-snapshot before the next ref-based action.
`browser_act action=find locator=text value="Sign in" text=click` finds by
visible text instead of a ref, which survives small layout changes.

### Verify

- `browser_screenshot` for visual proof (share it as `MEDIA:<path>`).
- `browser_console` with no expression for JS errors after the action.
- `browser_network action=requests` for failed calls / wrong payloads.

### Capture evidence for a report

`browser_network action=har_start path=/tmp/session.har`, reproduce the flow,
`browser_network action=har_stop path=/tmp/session.har`. The HAR is a normal
file you can inspect or attach.

## Pitfalls

- **Refs are per-snapshot.** After navigation or a DOM change, `@e3` may point
  at something else. Re-snapshot.
- **`browser_vision` may be unavailable** when no vision provider is
  configured; use `browser_screenshot` and share the file.
- **The desktop panel is the same browser** (page state persists between
  turns), but visibility is not guaranteed. Do not navigate away from a page
  the user may be reading without saying so, and use the `workbench` tool when
  the user should actually see something.
- **Interactive sign-in (MFA, passkeys, OAuth consent)**: open the URL ONCE,
  ask the user to complete it, and wait. Never re-navigate the same login page
  in a loop, and never take screenshots of it repeatedly.
- **Private URLs**: loopback/LAN targets are blocked unless
  `browser.allow_private_urls` is enabled; do not try to work around it.
- **Long pages**: snapshot text is truncated; use `full=true`, or read specific
  elements with `browser_console`.
- **Parallel browser calls share one session.** Run browser steps sequentially;
  `browser_batch` is the supported way to do several at once.

## Verification

- `browser_console expression="location.href"` matches the URL you intended.
- Relevant text is present: `browser_console expression="document.body.innerText.includes('…')"`.
- No unintended JS errors after your actions.
- If you changed the page, `browser_screenshot` shows the expected result.
