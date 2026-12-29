---
title: "Android Qa — Test Android apps over ADB with screenshots and UI dumps"
sidebar_label: "Android Qa"
description: "Test Android apps over ADB with screenshots and UI dumps"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Android Qa

Test Android apps over ADB with screenshots and UI dumps.

## Skill metadata

| | |
|---|---|
| Source | Bundled (installed by default) |
| Path | `skills/mobile/android-qa` |
| Version | `1.0.0` |
| Author | Stuko (Stuko0) |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `Android`, `ADB`, `Mobile`, `QA`, `Screenshots`, `UI-Dump`, `APK` |
| Related skills | [`test-driven-development`](/docs/user-guide/skills/bundled/software-development/software-development-test-driven-development) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Alice loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Android QA Skill

Inspect, install and verify Android apps on a connected device or emulator
using Alice's native `mobile` toolset over ADB. It does not manage cloud
devices or run UI test frameworks — for those, install a mobile MCP server
from `alice mcp catalog`.

## When to Use

- Build/test loops for an APK on a local emulator or USB-connected phone.
- Visual verification of an Android screen via screenshot + `vision_analyze`.
- Inspecting UI hierarchy (`mobile_ui_dump`) or logcat failures after an action.
- Installing a freshly built APK and driving basic tap/swipe/text flows.

## Prerequisites

- Android platform-tools (`adb`) on `PATH`, or `mobile.adb_path` in `config.yaml`.
- A connected device or running emulator authorized for ADB (`adb devices`).
- Enable the `mobile` toolset (service-gated: hidden until ADB sees a device,
  or when `mobile.transport: vercel_android` and the Vercel `sandbox` CLI is present).
- Optional: `mobile.default_device` in `config.yaml` when several devices are connected.
- For persistent cloud devices or cloud emulators, install `mobilerun` or
  `limrun` from `alice mcp catalog` instead of ADB.
- Never paste a Vercel Sandbox `LIVE_URL` / `#token=` into chat or logs; Alice
  redacts them from `mobile_sandbox` output.

## How to Run

1. `mobile_devices` — confirm the target serial and `state=device`.
2. `mobile_install_apk` with the local APK path for a new build.
3. `mobile_screenshot` — returns a PNG path; pass that path to `vision_analyze`.
4. `mobile_tap` / `mobile_swipe` / `mobile_input_text` for interactions.
5. `mobile_ui_dump` for widget labels/bounds; `mobile_logcat` on failures.

## Quick Reference

| Action | Tool |
|---|---|
| List devices | `mobile_devices` |
| Screenshot | `mobile_screenshot` → `vision_analyze` |
| Tap / swipe / type | `mobile_tap`, `mobile_swipe`, `mobile_input_text` |
| Install APK | `mobile_install_apk` |
| UI tree / logs | `mobile_ui_dump`, `mobile_logcat` |

## Procedure

1. Capture a baseline screenshot before interacting so you can compare states.
2. After each meaningful UI change, re-capture a screenshot and verify with `vision_analyze`.
3. Prefer `mobile_ui_dump` for exact widget bounds over estimating coordinates from a screenshot.
4. On failure, collect `mobile_logcat` (optionally with `tag`) and correlate with the last action.

## Pitfalls

- `mobile_screenshot` only writes a PNG; you must call `vision_analyze` on its `path` to see the screen.
- Coordinates are in device pixels, not dp; use `mobile_ui_dump` bounds to avoid scaling errors.
- `input text` does not handle non-ASCII characters; use ADB IME or clipboard injection for unicode.
- Multiple connected devices require `device` (serial) on every call or `mobile.default_device`.
- Never store secrets or tokens in screenshots committed to a repository.

## Verification

- `mobile_devices` lists the target as `device`.
- `mobile_install_apk` succeeds and the app launches.
- `mobile_screenshot` returns a valid PNG path and `vision_analyze` describes the expected screen.
- `mobile_logcat` shows no new fatal exceptions for the tested flow.
