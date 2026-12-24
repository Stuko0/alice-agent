#!/usr/bin/env python3
"""Reproducible micro-benchmarks for the Alice performance plan.

Usage:
    scripts/perf-baseline.py --tag before
    scripts/perf-baseline.py --tag after

Each scenario is self-contained and writes to a temp directory, so it never
touches the user's ALICE_HOME. Results are printed as JSON to stdout and can
be diffed between tags.  Run from the repo root.

Scenarios (all wall-clock, milliseconds unless noted):
  cli_import          subprocess `import cli` / `import model_tools`
  tool_defs_first     cold get_tool_definitions(quiet_mode=True) in a subprocess
  msg_preprocess      per-API-call sanitize/normalize/estimate over N tool pairs
  db_insert           INSERT cost with the current FTS schema, per message
  config_parse        yaml.safe_load vs CSafeLoader on the real config (if any)
  skill_scan          scan_skill_commands / get_skill_commands
  context_length      repeated get_model_context_length lookups
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import string
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PY = sys.executable


def _subprocess_import(module: str) -> dict:
    code = (
        "import time,resource,sys,json\n"
        "sys.path.insert(0, %r)\n"
        "t=time.perf_counter()\n"
        "import %s\n"
        "dt=time.perf_counter()-t\n"
        "print(json.dumps({'s':dt*1000,'rss_kb':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))\n"
        % (str(ROOT), module)
    )
    env = dict(os.environ)
    env.pop("PYTHONPROFILEIMPORTTIME", None)
    out = subprocess.run(
        [PY, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env, timeout=120
    )
    if out.returncode:
        return {"error": out.stderr[-500:]}
    return json.loads(out.stdout.strip().splitlines()[-1])


def _tool_defs_first() -> dict:
    code = (
        "import time,sys;sys.path.insert(0,%r);"
        "import model_tools;"
        "t=time.perf_counter();d=model_tools.get_tool_definitions(quiet_mode=True);"
        "t1=time.perf_counter();model_tools.get_tool_definitions(quiet_mode=True);t2=time.perf_counter();"
        "print(__import__('json').dumps({'cold_ms':(t1-t)*1000,'warm_ms':(t2-t1)*1000,'n':len(d)}))"
        % str(ROOT)
    )
    out = subprocess.run([PY, "-c", code], capture_output=True, text=True, cwd=ROOT, timeout=180)
    if out.returncode:
        return {"error": out.stderr[-800:]}
    return json.loads(out.stdout.strip().splitlines()[-1])


def _build_history(pairs: int, payload: int = 8000) -> list:
    msgs: list = [{"role": "system", "content": "sys " * 1000}]
    for i in range(pairs):
        args = json.dumps({"path": f"/tmp/f{i}.py", "content": "x" * payload})
        msgs.append(
            {
                "role": "assistant",
                "content": "ok",
                "reasoning": "r" * 500,
                "tool_calls": [
                    {"id": f"c{i}", "type": "function",
                     "function": {"name": "write_file", "arguments": args}}
                ],
            }
        )
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "y" * payload})
    return msgs


def _msg_preprocess() -> dict:
    from agent.agent_runtime_helpers import sanitize_tool_call_arguments
    from agent.message_sanitization import _sanitize_messages_surrogates
    from agent.model_metadata import estimate_request_tokens_rough
    from agent.prompt_caching import apply_anthropic_cache_control

    out = {}
    for pairs in (50, 200, 500):
        msgs = _build_history(pairs)
        size_mb = len(json.dumps(msgs)) / 1e6
        t0 = time.perf_counter()
        sanitize_tool_call_arguments(msgs)
        api = [m.copy() for m in msgs]
        t1 = time.perf_counter()
        for am in api:
            tcs = am.get("tool_calls")
            if not tcs:
                continue
            new = []
            for tc in tcs:
                if isinstance(tc, dict) and "function" in tc:
                    try:
                        obj = json.loads(tc["function"]["arguments"])
                        tc = {**tc, "function": {**tc["function"],
                              "arguments": json.dumps(obj, separators=(",", ":"), sort_keys=True)}}
                    except Exception:
                        pass
                new.append(tc)
            am["tool_calls"] = new
        t2 = time.perf_counter()
        _sanitize_messages_surrogates(api)
        apply_anthropic_cache_control(api)
        t3 = time.perf_counter()
        estimate_request_tokens_rough(api, system_prompt="s" * 1000, tools=[])
        t4 = time.perf_counter()
        out[str(pairs)] = {
            "size_mb": round(size_mb, 2),
            "sanitize_ms": round((t1 - t0) * 1000, 2),
            "normalize_ms": round((t2 - t1) * 1000, 2),
            "surrogate_cache_ms": round((t3 - t2) * 1000, 2),
            "tokens_ms": round((t4 - t3) * 1000, 2),
            "total_ms": round((t4 - t0) * 1000, 2),
        }
    return out


def _db_insert() -> dict:
    random.seed(0)
    scripts = [
        "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, "
        "role TEXT, content TEXT, tool_calls TEXT, timestamp REAL);",
        "CREATE VIRTUAL TABLE messages_fts USING fts5(content);",
        "CREATE TRIGGER a AFTER INSERT ON messages BEGIN "
        "INSERT INTO messages_fts(rowid,content) VALUES(new.id,new.content); END;",
        "CREATE VIRTUAL TABLE messages_fts_trigram USING fts5(content, tokenize='trigram');",
        "CREATE TRIGGER t AFTER INSERT ON messages BEGIN "
        "INSERT INTO messages_fts_trigram(rowid,content) VALUES(new.id,new.content); END;",
    ]
    result = {}
    with tempfile.TemporaryDirectory(prefix="alice-perf-") as d:
        for label, skip_trigram in (("current", False), ("no_trigram", True)):
            p = os.path.join(d, label + ".db")
            c = sqlite3.connect(p)
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(scripts[0] + scripts[1] + scripts[2] +
                            ("" if skip_trigram else scripts[3] + scripts[4]))
            rows = [
                (" ".join("".join(random.choices(string.ascii_lowercase, k=8))
                          for _ in range(1300)),)
                for _ in range(200)
            ]
            t0 = time.perf_counter()
            c.execute("BEGIN")
            for (txt,) in rows:
                c.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES('s','tool',?,0)", (txt,))
            c.commit()
            dt = (time.perf_counter() - t0) * 1000
            result[label] = {
                "ms_per_insert": round(dt / len(rows), 3),
                "db_mb": round(os.path.getsize(p) / 1e6, 1),
            }
            c.close()
    return result


def _config_parse() -> dict:
    p = Path.home() / ".alice" / "config.yaml"
    if not p.exists():
        return {"skipped": "no config.yaml"}
    import yaml
    text = p.read_text(encoding="utf-8")
    out = {"bytes": len(text)}
    for name, loader in (("safe", None),):
        t0 = time.perf_counter()
        for _ in range(5):
            yaml.safe_load(text)
        out[name + "_ms"] = round((time.perf_counter() - t0) * 1000 / 5, 2)
    if hasattr(yaml, "CSafeLoader"):
        t0 = time.perf_counter()
        for _ in range(5):
            yaml.load(text, Loader=yaml.CSafeLoader)
        out["csafe_ms"] = round((time.perf_counter() - t0) * 1000 / 5, 2)
    try:
        from gateway.config import load_gateway_config

        t0 = time.perf_counter()
        load_gateway_config()
        out["gateway_config_cold_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        t0 = time.perf_counter()
        for _ in range(10):
            load_gateway_config()
        out["gateway_config_warm_ms"] = round((time.perf_counter() - t0) * 100, 3)
    except Exception as exc:
        out["gateway_config_error"] = str(exc)[:200]
    return out


def _skill_scan() -> dict:
    from agent import skill_commands
    t0 = time.perf_counter()
    n1 = len(skill_commands.scan_skill_commands())
    t1 = time.perf_counter()
    n2 = len(skill_commands.scan_skill_commands())
    t2 = time.perf_counter()
    n3 = len(skill_commands.get_skill_commands())
    t3 = time.perf_counter()
    return {"scan_ms": round((t1 - t0) * 1000, 1),
            "rescan_ms": round((t2 - t1) * 1000, 1),
            "cached_ms": round((t3 - t2) * 1000, 1),
            "n": n1, "n_cached": n3}


def _context_length() -> dict:
    from agent.model_metadata import get_model_context_length
    t0 = time.perf_counter()
    for _ in range(10):
        get_model_context_length("gpt-4o")
    return {"ten_calls_ms": round((time.perf_counter() - t0) * 1000, 1)}


def _agent_loop_preprocess() -> dict:
    """Three consecutive API iterations over the same history — the shape
    the real agent loop hits, where the new per-agent caches apply."""
    from agent.agent_runtime_helpers import sanitize_tool_call_arguments
    from agent.model_metadata import estimate_request_tokens_rough

    out = {}
    for pairs in (200, 500):
        msgs = _build_history(pairs)
        validated: set = set()
        norm_cache: dict = {}
        times = []
        for _iteration in range(3):
            t0 = time.perf_counter()
            sanitize_tool_call_arguments(msgs, validated_ids=validated)
            api = [m.copy() for m in msgs]
            for am in api:
                tcs = am.get("tool_calls")
                if not tcs:
                    continue
                new_tcs = []
                for tc in tcs:
                    if isinstance(tc, dict) and "function" in tc:
                        key = id(tc)
                        cached = norm_cache.get(key)
                        if cached is not None and cached[0] is tc:
                            normalized = cached[1]
                        else:
                            obj = json.loads(tc["function"]["arguments"])
                            normalized = json.dumps(obj, separators=(",", ":"), sort_keys=True)
                            norm_cache[key] = (tc, normalized)
                        tc = {**tc, "function": {**tc["function"], "arguments": normalized}}
                    new_tcs.append(tc)
                am["tool_calls"] = new_tcs
            estimate_request_tokens_rough(api, system_prompt="s" * 1000, tools=[])
            times.append((time.perf_counter() - t0) * 1000)
        out[str(pairs)] = {
            "iteration_ms": [round(t, 2) for t in times],
            "history_mb": round(len(json.dumps(msgs)) / 1e6, 2),
        }
    return out


def _session_db_batch() -> dict:
    """Real SessionDB writes: batched vs per-message, current FTS policy."""
    import tempfile
    from alice_state import SessionDB

    with tempfile.TemporaryDirectory(prefix="alice-perf-db-") as d:
        db = SessionDB(db_path=Path(d) / "s.db")
        db.create_session("s1", "test")
        rows = [{"role": "tool", "content": "x" * 12000} for _ in range(100)]
        t0 = time.perf_counter()
        for row in rows:
            db.append_message("s1", **row)
        per_msg = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        with db.batch():
            for row in rows:
                db.append_message("s1", **row)
        batched = (time.perf_counter() - t0) * 1000
        return {
            "per_msg_ms": round(per_msg, 1),
            "batched_ms": round(batched, 1),
            "ms_per_insert_batched": round(batched / len(rows), 3),
            "trigram_rows": db._conn.execute(
                "SELECT COUNT(*) FROM messages_fts_trigram"
            ).fetchone()[0],
        }


def _fts_external_db() -> dict:
    """DB size after storing tool-heavy messages (external vs inline FTS)."""
    import tempfile
    from alice_state import SessionDB

    with tempfile.TemporaryDirectory(prefix="alice-perf-fts-") as d:
        p = Path(d) / "s.db"
        db = SessionDB(db_path=p)
        db.create_session("s", "test")
        db.append_messages("s", [
            {"role": "user", "content": f"pregunta número {i}"}
            for i in range(20)
        ] + [
            {"role": "tool", "content": "x" * 12000} for _ in range(200)
        ])
        db._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        size_mb = round(p.stat().st_size / 1e6, 2)
        shadow = [
            r[0] for r in db._conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE name LIKE 'messages_fts%_content'"
            ).fetchall()
        ]
        return {"db_mb": size_mb, "inline_content_tables": shadow}


SCENARIOS = {
    "fts_external_db": _fts_external_db,
    "agent_loop_preprocess": _agent_loop_preprocess,
    "session_db_batch": _session_db_batch,
    "imports": lambda: {"import_cli": _subprocess_import("cli"),
                        "import_model_tools": _subprocess_import("model_tools")},
    "tool_defs": _tool_defs_first,
    "msg_preprocess": _msg_preprocess,
    "db_insert": _db_insert,
    "config_parse": _config_parse,
    "skill_scan": _skill_scan,
    "context_length": _context_length,
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="run")
    ap.add_argument("--only", nargs="*", choices=list(SCENARIOS))
    ap.add_argument("--out", help="write JSON here as well")
    args = ap.parse_args()
    chosen = args.only or list(SCENARIOS)
    result = {"tag": args.tag, "python": sys.version.split()[0], "scenarios": {}}
    for name in chosen:
        t0 = time.perf_counter()
        try:
            value = SCENARIOS[name]()
        except Exception as exc:  # keep the benchmark usable when a path changes
            value = {"error": f"{type(exc).__name__}: {exc}"}
        result["scenarios"][name] = value
        print(f"[{args.tag}] {name}: {(time.perf_counter()-t0):.2f}s", file=sys.stderr)
    text = json.dumps(result, indent=2, sort_keys=True)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
