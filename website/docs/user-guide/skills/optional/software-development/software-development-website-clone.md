---
title: "Website Clone — Rebuild a web page locally from its DOM, CSS and assets"
sidebar_label: "Website Clone"
description: "Rebuild a web page locally from its DOM, CSS and assets"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Website Clone

Rebuild a web page locally from its DOM, CSS and assets.

## Skill metadata

| | |
|---|---|
| Source | Optional — install with `alice skills install official/software-development/website-clone` |
| Path | `optional-skills/software-development/website-clone` |
| Version | `1.0.0` |
| Author | Alice Agent |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `browser`, `html`, `css`, `cloning`, `design`, `dom` |
| Related skills | [`browser`](/docs/user-guide/skills/bundled/software-development/software-development-browser) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Website Clone

Turn a live URL into a local, working copy: real HTML, real CSS, the assets it
references, and a visual check that the rebuild matches. This skill does not
bypass logins, paywalls or anti-bot pages, and it does not ship copyrighted
content to third parties.

## When to Use

- "Duplica esta web", "recreate this landing page", "give me the HTML/CSS of
  this page", "make it look like this site".
- Rebuilding a page as a starting point (mockup, migration, email template).
- Extracting the design system from a page: palette, type scale, spacing.

## Prerequisites

- The browser toolset: `browser_navigate`, `browser_snapshot`,
  `browser_console`, `browser_screenshot`, `browser_act`, `browser_batch`.
  Preloading this skill enables the toolset for the session (`toolsets:
  [browser]` in the frontmatter).
- Writable workspace (`write_file`).
- Respect the site's terms and copyright. Rebuild structure and layout; do not
  republish someone's copy, images or fonts as your own.

## How to Run

1. `browser_navigate` the URL.
2. Scroll through the page once (`browser_act action=wait timeout_ms=300`,
   then `browser_scroll` down/up) so lazy images and fonts load.
3. Run the extractor below with `browser_console` (`expression=<the IIFE>`).
4. Write the files, download the assets, verify with `browser_screenshot`.

## Quick Reference

| Need | Call |
|---|---|
| Page structure (refs, headings) | `browser_snapshot` |
| HTML + CSS + assets + palette | `browser_console` with the extractor |
| One value (`document.title`) | `browser_console` |
| Element computed style | `browser_console` → `getComputedStyle(el)` |
| Visual proof | `browser_screenshot` (full_page=true) |

## Procedure

### 1. Extract everything in one call

`browser_console` with this expression returns the whole page bundle. It
survives cross-origin stylesheets by catching the CSSOM error per sheet.

```js
(() => {
  const css = [];
  for (const sheet of Array.from(document.styleSheets)) {
    try {
      for (const rule of Array.from(sheet.cssRules || [])) css.push(rule.cssText);
    } catch (e) { css.push("/* blocked: " + (sheet.href || "inline") + " */"); }
  }
  const assets = Array.from(document.querySelectorAll("img[src], script[src], link[href]"))
    .map(el => ({ tag: el.tagName.toLowerCase(), url: el.src || el.href, rel: el.rel || null }));
  const el = s => document.querySelector(s);
  return {
    url: location.href,
    title: document.title,
    html: document.documentElement.outerHTML,
    css: css.join("\n"),
    assets,
    fonts: Array.from(document.fonts).map(f => [f.family, f.weight, f.style]),
    palette: {
      background: getComputedStyle(document.body).backgroundColor,
      text: getComputedStyle(document.body).color
    },
    type: {
      body: getComputedStyle(document.body).fontFamily,
      headings: Array.from(document.querySelectorAll("h1,h2,h3"))
        .map(h => [h.tagName, getComputedStyle(h).fontSize, getComputedStyle(h).fontWeight])
    },
    layout: {
      container: el("main") && getComputedStyle(el("main")).maxWidth,
      pagePadding: getComputedStyle(document.body).padding
    }
  };
})()
```

Save the JSON to `capture.json` with `write_file` (it is the source of truth;
re-read it instead of re-scraping).

### 2. Rebuild the files

- `index.html`: the captured `html`, with:
  - absolute asset URLs rewritten to `./assets/<file>`,
  - `<script src>` removed unless the user asked for behaviour (cloned scripts
    usually break: analytics, framework hydration, remote APIs),
  - the captured `css` inlined in a `<style>` block or written to
    `styles.css` and linked.
- `assets/`: download each URL from `assets` with `terminal`
  (`curl -L -o assets/<name> <url>`). Keep the original file names when they
  are unique. Skip data: URLs (already inline).
- Fonts: prefer the system stack from `type.body`. Only bundle a webfont when
  its license allows it.

### 3. Verify against the original

1. Serve the rebuild: `terminal` →
   `python3 -m http.server 8000 --bind 127.0.0.1`.
2. `browser_tabs action=new url=http://127.0.0.1:8000/`.
3. `browser_screenshot full_page=true` and compare with the original capture
   (`browser_screenshot` before switching tabs if you need both).
4. `browser_console` on the rebuild: check `document.title`, the heading list
   and the palette against `capture.json`.
5. `browser_console` (no expression) to catch JS errors in the rebuild.

## Pitfalls

- **Refs go stale** after any navigation: re-run `browser_snapshot` before
  clicking `@eN`.
- **Cross-origin CSS** cannot be read (`cssRules` throws). Fall back to
  `getComputedStyle` per element, or download the sheet with `curl` and inline
  it.
- **Lazy content**: images below the fold only load after scrolling. Extract
  after a scroll pass, or they will be missing.
- **JS-rendered pages**: the served HTML is empty until the framework runs.
  Extract the live DOM (this flow), not `curl` output.
- **Relative URLs** in CSS (`url(...)`) break once the CSS is moved. Rewrite
  them relative to `assets/`.
- **Don't paste whole files into the chat**: write them with `write_file` and
  report paths. Use `browser_batch` for the repetitive checks.

## Verification

- `index.html` loads served over HTTP with no console errors.
- Heading list, palette and type scale match `capture.json`.
- Full-page screenshot of the rebuild is visually close to the original.
- No absolute remote references remain except intentional ones (CDN fonts you
  cannot bundle).
