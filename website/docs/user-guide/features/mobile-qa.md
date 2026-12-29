---
sidebar_position: 40
title: "Mobile QA (Android)"
description: "Android app testing with ADB, Vercel Sandbox and mobile MCP servers"
---

# Mobile QA (Android)

Alice can build, install and visually verify Android apps through three
complementary layers, all configured in `config.yaml` (secrets in `.env` only):

1. **Local ADB** — a connected phone or emulator via Android platform-tools.
2. **Vercel Android Sandbox** — an ARM64 Android 16 runtime in the cloud for
   build→install→screenshot loops (`iad1`, AOSP without Google Play services).
3. **Mobile MCP servers** — persistent cloud devices (Mobilerun) or cloud
   emulators/simulators (Limrun) via `alice mcp catalog`.

## Local ADB (default)

Install Android platform-tools (`adb`) and connect a device or emulator, then
enable the `mobile` toolset. Tools are service-gated: they appear only when
`adb` sees a device.

```yaml
mobile:
  transport: local
  adb_path: ""           # optional explicit adb path
  default_device: ""     # optional serial when several devices are connected
```

Available tools: `mobile_devices`, `mobile_screenshot` (returns a PNG path —
pass it to `vision_analyze`), `mobile_tap`, `mobile_swipe`,
`mobile_input_text`, `mobile_install_apk`, `mobile_ui_dump`, `mobile_logcat`.
The bundled `android-qa` skill documents the verification loop.

## Vercel Android Sandbox (build-test loop)

Install the [Sandbox CLI](https://vercel.com/docs/sandbox/sdk/cli) 4.12+ and
sign in (`npm install -g sandbox && sandbox login`), then:

```yaml
mobile:
  transport: vercel_android
  vercel_android:
    name: android
    region: iad1
    vcpus: 8
    timeout_minutes: 30
    image: vercel-labs/sandbox/android:latest
```

- `mobile_sandbox(start|status|stop|reset)` manages the sandbox lifecycle.
  Viewer links and their `#token=` are **redacted** from every response; never
  paste a `LIVE_URL` into chat, logs or a repository.
- All `mobile_*` ADB tools automatically route through
  `sandbox exec <name> -- adb …`; `mobile_install_apk` copies the local APK
  into the sandbox first (`sandbox cp`).
- APKs must support `arm64-v8a`. Apps requiring Google Play services or Play
  Integrity do not run on this AOSP image. Stopping preserves the sandbox
  snapshot; `reset` erases it.

## Persistent cloud devices & emulators (MCP)

Install from the curated catalog — no core toolset footprint:

```bash
alice mcp catalog          # list official entries
alice mcp install mobilerun   # persistent Android/iOS devices, OAuth
alice mcp install limrun      # cloud Android emulators / iOS simulators, OAuth
```

Both are routed through `gateway/mcp_proxy.py` (SSRF policy, tool pinning,
OAuth credential engine). Mobilerun MCP tools can create **billed** resources;
only approve purchases after explicit user confirmation.
