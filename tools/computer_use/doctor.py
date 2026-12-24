"""
`alice computer-use doctor` — thin client for cua-driver's `health_report` MCP tool.

cua-driver owns the health model (#1908 / be761fac on `main`). This module
just drives the stdio JSON-RPC handshake, calls `health_report`, and
renders the structured response. When the driver gets new checks, they
flow through here without code changes on the Alice side — the only
contract is the stable `schema_version="1"` payload shape.

Exit code conventions:
- 0: overall == "ok"
- 1: overall in ("degraded", "failed")
- 2: driver binary missing / unreachable / protocol error
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence


# Match the ALLOWED_STATUS_VALUES + ALLOWED_OVERALL_VALUES the cua-driver
# integration test pins. If health_report widens its vocabulary, add here.
_STATUS_GLYPH = {
    "pass": "✅",
    "fail": "❌",
    "skip": "⏭️",
}
_OVERALL_GLYPH = {
    "ok":       "✅",
    "degraded": "⚠️",
    "failed":   "❌",
}


def _cua_child_env() -> Dict[str, str]:
    """cua-driver child env with the Alice telemetry policy applied.

    Delegates to ``cua_backend.cua_driver_child_env`` (telemetry disabled by
    default unless the user opts in). Falls back to the current environment
    if that import fails, so doctor never breaks on a telemetry-helper error.
    """
    try:
        from tools.computer_use.cua_backend import cua_driver_child_env

        return cua_driver_child_env()
    except Exception:
        return dict(os.environ)


def _drive_health_report(
    binary: str,
    *,
    include: Sequence[str] = (),
    skip: Sequence[str] = (),
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """Spawn `<binary> mcp`, perform the JSON-RPC handshake, call
    `health_report`, and return the parsed `structuredContent` dict.

    Raises `RuntimeError` on a protocol-level failure (binary crash,
    malformed response, JSON-RPC error). Never raises on a `health_report`
    that has failing checks — the tool's contract is to always return a
    well-formed report with `overall` set, never to set `isError`.
    """
    args: Dict[str, Any] = {}
    if include:
        args["include"] = list(include)
    if skip:
        args["skip"] = list(skip)

    # cua-driver emits UTF-8 (containing emoji in check messages on macOS
    # and arbitrary file paths on Windows). The Python default
    # text-mode encoding follows the system locale — `cp1252` on a
    # default Windows install — which raises UnicodeDecodeError on the
    # first non-ASCII byte. Pin the codec.
    proc = subprocess.Popen(
        [binary, "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=_cua_child_env(),
    )
    try:
        # 1. initialize
        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": 1,
            "method": "initialize", "params": {},
        }) + "\n")
        proc.stdin.flush()
        init_line = proc.stdout.readline()
        if not init_line:
            stderr_tail = (proc.stderr.read() or "").strip().splitlines()[-3:]
            raise RuntimeError(
                f"cua-driver mcp produced no initialize response. "
                f"stderr tail: {stderr_tail or '(empty)'}"
            )

        # 2. tools/call health_report
        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": 2,
            "method": "tools/call",
            "params": {"name": "health_report", "arguments": args},
        }) + "\n")
        proc.stdin.flush()
        call_line = proc.stdout.readline()
        if not call_line:
            raise RuntimeError("cua-driver mcp closed stdout without responding to health_report.")
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    try:
        resp = json.loads(call_line)
    except (ValueError, TypeError) as e:
        raise RuntimeError(f"health_report response was not valid JSON: {e}\nraw: {call_line[:200]}")

    if "error" in resp:
        raise RuntimeError(f"health_report JSON-RPC error: {resp['error']}")

    result = resp.get("result") or {}

    # Preferred: structuredContent (cua-driver-rs always emits it on the
    # health_report response). Fall back to parsing the first text item
    # as JSON for older cua-driver builds that didn't carry structuredContent.
    sc = result.get("structuredContent")
    if isinstance(sc, dict):
        return sc

    for item in result.get("content", []):
        if item.get("type") == "text":
            text = item.get("text", "")
            try:
                # Many health_report payloads ship JSON in the text item too.
                parsed = json.loads(text)
                if isinstance(parsed, dict) and "schema_version" in parsed:
                    return parsed
            except (ValueError, TypeError):
                pass

    raise RuntimeError(
        "health_report response carried neither structuredContent nor a parseable "
        f"JSON text block. Result keys: {list(result.keys())}"
    )


def _print_text_report(report: Dict[str, Any], color: bool) -> None:
    """Render the report in the same style as `cua-driver call health_report`
    would (one line per check + a summary footer)."""
    schema = report.get("schema_version", "?")
    platform = report.get("platform", "?")
    driver_v = report.get("driver_version", "?")
    overall = report.get("overall", "?")

    header_glyph = _OVERALL_GLYPH.get(overall, "•")

    if color and overall in _OVERALL_GLYPH:
        # No external color library — keep ANSI inline so the doctor
        # command stays a single self-contained module.
        col_red = "\033[31m"
        col_yellow = "\033[33m"
        col_green = "\033[32m"
        col_reset = "\033[0m"
        col_dim = "\033[2m"
        col_for = {"failed": col_red, "degraded": col_yellow, "ok": col_green}.get(overall, "")
    else:
        col_red = col_yellow = col_green = col_reset = col_dim = ""
        col_for = ""

    print(
        f"{header_glyph} cua-driver {driver_v} on {platform} — "
        f"{col_for}{overall}{col_reset}"
    )

    for check in report.get("checks", []):
        name = check.get("name", "?")
        status = check.get("status", "?")
        glyph = _STATUS_GLYPH.get(status, "•")
        message = check.get("message") or ""
        if color:
            status_col = {
                "pass": col_green, "fail": col_red, "skip": col_dim,
            }.get(status, "")
            print(f"  {glyph} {status_col}{name}{col_reset}: {message}")
        else:
            print(f"  {glyph} {name}: {message}")
        hint = check.get("hint")
        if hint:
            print(f"      → {col_dim}{hint}{col_reset}")
        # `data` is the structured payload some checks attach (bundle id,
        # AX permission state, version triple, etc.). Surface when present
        # because users / support staff frequently need it.
        data = check.get("data")
        if isinstance(data, dict) and data:
            for key, value in data.items():
                rendered = value if not isinstance(value, (dict, list)) else json.dumps(value)
                print(f"      {col_dim}{key}={rendered}{col_reset}")
    _ = schema  # acknowledge field for forward-compat readers


def _wayland_window_probe(binary: str) -> Optional[Dict[str, Any]]:
    """Post-report probe: can the driver actually enumerate a real window?

    health_report's checks cover binaries, display-server connections, and
    a11y buses — all of which pass on a pure-Wayland host because XWayland
    itself is a valid X11 client. But computer_use needs real app windows
    to be X11 clients, which on Wayland they are not: list_windows returns
    only the compositor's anchor pseudo-window (null pid, ~10x10). Detect
    that signature and return a synthetic failed check; return None when
    enumeration looks healthy (or the probe itself can't run — never let a
    probe failure fail an otherwise diagnostic command).
    """
    # Only meaningful on Linux; macOS/Windows don't have the Wayland split.
    if sys.platform != "linux":
        return None
    # The native Wayland backend closes this gap: it enumerates compositor
    # windows through hyprctl and captures with grim, so the X11-only
    # enumeration being blind is no longer an operational failure.
    try:
        from tools.computer_use.wayland_backend import wayland_backend_available

        if wayland_backend_available():
            return {
                "name": "linux-wayland-window-enum",
                "status": "ok",
                "message": (
                    "cua-driver's X11 enumeration is blind on this session, "
                    "but the native Wayland backend (hyprctl + grim) is "
                    "active and enumerates compositor windows directly."
                ),
                "hint": (
                    "Capture, window listing, focus and pointer movement work. "
                    "Clicks and typing need an injector: `sudo dnf install "
                    "ydotool` (buttons+keys) or `wtype` (keys)."
                ),
                "data": {"backend": "wayland-native"},
            }
    except Exception:  # pragma: no cover - probe must never break the report
        pass
    try:
        from tools.computer_use.cua_backend import _is_wayland_placeholder_enum

        proc = subprocess.Popen(
            [binary, "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=_cua_child_env(),
        )
        try:
            proc.stdin.write(json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {},
            }) + "\n")
            proc.stdin.flush()
            if not proc.stdout.readline():
                return None
            proc.stdin.write(json.dumps({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "list_windows", "arguments": {}},
            }) + "\n")
            proc.stdin.flush()
            call_line = proc.stdout.readline()
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

        if not call_line:
            return None
        resp = json.loads(call_line)
        if "error" in resp:
            return None
        windows = ((resp.get("result") or {}).get("structuredContent") or {}).get("windows") or []
        if not _is_wayland_placeholder_enum(windows):
            return None

        title = windows[0].get("title", "")
        return {
            "name": "linux-wayland-window-enum",
            "status": "fail",
            "message": (
                f"Pure-Wayland session: window enumeration sees only the "
                f"compositor's XWayland anchor ({title!r}, 10x10, no pid). "
                f"No native Wayland app window is an X11 client, so "
                f"computer_use cannot capture or drive any real window."
            ),
            "hint": (
                "Relaunch the target app under XWayland "
                "(GDK_BACKEND=x11 for GTK apps, --ozone-platform=x11 "
                "for Electron/Chromium), or log into an X11 session. "
                "Wayland-native support is tracked upstream in cua-driver."
            ),
            "data": {
                "XDG_SESSION_TYPE": os.environ.get("XDG_SESSION_TYPE", "(unset)"),
                "WAYLAND_DISPLAY": os.environ.get("WAYLAND_DISPLAY", "(unset)"),
                "DISPLAY": os.environ.get("DISPLAY", "(unset)"),
            },
        }
    except Exception:
        # Diagnostic command: never fail because the probe hiccupped.
        return None


def run_native_doctor(json_output: bool = False) -> int:
    """Smoke-test the *native* backend actually used on this host.

    cua-driver's health_report does not exercise the Linux AT-SPI/Wayland
    path: in the recorded failure, doctor said OK while every screen capture
    died with ``capture failed:``. This command drives the same backend the
    ``computer_use`` tool uses and reports real timings.
    """
    import time

    from tools.computer_use.tool import _get_backend

    checks = []

    def add(name: str, ok: bool, detail: str, ms: Optional[float] = None) -> None:
        item = {"name": name, "status": "ok" if ok else "failed", "detail": detail}
        if ms is not None:
            item["ms"] = round(ms, 1)
        checks.append(item)

    try:
        backend = _get_backend()
    except Exception as exc:
        add("backend", False, f"{type(exc).__name__}: {exc}")
        checks.append({"name": "overall", "status": "failed", "detail": "no backend"})
        if json_output:
            print(json.dumps({"checks": checks}, indent=2))
        else:
            for c in checks:
                print(f"  [{'OK' if c['status'] == 'ok' else 'FAIL'}] {c['name']}: {c['detail']}")
        return 2

    add("backend", True, type(backend).__name__)

    for mode, limit in (("vision", 5000.0), ("ax", 8000.0)):
        started = time.perf_counter()
        try:
            cap = backend.capture(mode=mode, app="screen")
            elapsed = (time.perf_counter() - started) * 1000
            has_payload = bool(cap.png_b64) if mode == "vision" else bool(cap.elements)
            warning = (cap.capabilities or {}).get("snapshot_warning") or ""
            detail = (
                f"{cap.width}x{cap.height}, {len(cap.elements)} elements"
                + (f", warning={warning}" if warning else "")
            )
            add(f"capture[{mode}]", has_payload and elapsed < limit, detail, elapsed)
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000
            add(f"capture[{mode}]", False, f"{type(exc).__name__}: {exc}", elapsed)

    started = time.perf_counter()
    try:
        apps = backend.list_apps()
        elapsed = (time.perf_counter() - started) * 1000
        real_pids = sum(1 for a in apps if int(a.get("pid") or 0) > 0)
        add("list_apps", bool(apps), f"{len(apps)} apps, {real_pids} with real PID", elapsed)
    except Exception as exc:
        add("list_apps", False, f"{type(exc).__name__}: {exc}")

    caps = backend.capabilities() if hasattr(backend, "capabilities") else {}
    add(
        "injectors",
        bool(caps.get("pointer_injector") or caps.get("input")) and bool(caps.get("keyboard_injector") or caps.get("input")),
        f"pointer={caps.get('pointer_injector') or caps.get('input')}, "
        f"keyboard={caps.get('keyboard_injector') or caps.get('input')}",
    )

    failed = [c for c in checks if c["status"] != "ok" and c["name"] != "overall"]
    checks.append({
        "name": "overall",
        "status": "failed" if failed else "ok",
        "detail": f"{len(failed)} failed check(s)",
    })
    if json_output:
        print(json.dumps({"checks": checks}, indent=2))
    else:
        for c in checks:
            print(f"  [{'OK' if c['status'] == 'ok' else 'FAIL'}] {c['name']}: {c['detail']}"
                  + (f" ({c['ms']}ms)" if c.get("ms") is not None else ""))
    return 1 if failed else 0


def run_doctor(
    driver_cmd: Optional[str] = None,
    *,
    include: Sequence[str] = (),
    skip: Sequence[str] = (),
    json_output: bool = False,
    color: Optional[bool] = None,
) -> int:
    """Resolve the cua-driver binary, call `health_report`, render the result.

    Honors `ALICE_CUA_DRIVER_CMD` via the same `_cua_driver_cmd()` resolver
    that `install_cua_driver` + the runtime backend use, so the doctor
    diagnoses what your `computer_use` toolset will actually invoke.
    """
    # Windows ships stdout/stderr wrapped with the system ANSI codec
    # (`cp1252` on a US locale, `cp936` on zh-CN, etc.). The check-matrix
    # output below contains ✅ ❌ ⚠️ ⏭️ glyphs — none of them encodable
    # in those codepages. Switch stdout to UTF-8 once, idempotently: every
    # supported TextIOWrapper (Py3.7+) has `.reconfigure`, and a no-op
    # re-encode is cheap if we were already UTF-8.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, OSError):
            pass
    if driver_cmd is None:
        try:
            from alice_cli.tools_config import _cua_driver_cmd
            driver_cmd = _cua_driver_cmd()
        except Exception:
            driver_cmd = os.environ.get("ALICE_CUA_DRIVER_CMD") or "cua-driver"

    binary = shutil.which(driver_cmd)
    if not binary:
        print(f"cua-driver: not installed (looked for {driver_cmd!r}).")
        print("  Run: alice computer-use install")
        return 2

    try:
        report = _drive_health_report(binary, include=include, skip=skip)
    except RuntimeError as e:
        print(f"cua-driver health_report failed: {e}", file=sys.stderr)
        return 2

    # Driver checks pass on a pure-Wayland host (X11 connection up, AT-SPI
    # reachable) while window enumeration sees nothing real — the XWayland
    # anchor only. `health_report` doesn't probe that, so doctor does: spawn
    # a session, call list_windows, and downgrade the verdict when the
    # signature is the compositor placeholder. This is the "doctor said OK
    # but every capture was blank" gap.
    wayland_block = _wayland_window_probe(binary)
    if wayland_block is not None:
        report.setdefault("checks", []).append(wayland_block)
        # Only a FAILING probe downgrades the report. The native-Wayland
        # backend emits an ok-status check here to document the switch.
        if wayland_block.get("status") not in ("ok", "pass", "passed"):
            report["overall"] = "failed"
        if json_output:
            # JSON consumers (tests, scripts) see the synthesized check like
            # any driver-emitted one; the text path renders it below.
            pass

    if json_output:
        json.dump(report, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        if color is None:
            color = sys.stdout.isatty()
        _print_text_report(report, color=bool(color))

    overall = report.get("overall")
    if overall in ("degraded", "failed"):
        return 1
    return 0
