"""Distillation proposals for Alice's learning loop (RSI atom A2.4).

A procedure that repeats with identical arguments inside a turn is a good
candidate to become a re-runnable script owned by a skill, with its own test,
instead of being retyped (or re-reasoned) every time.

This module is pure: it reads conversation messages or previously persisted
turn records and returns proposals. Whether to actually write the script is an
LLM/user decision; the proposal makes the decision explicit and auditable.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

MIN_REPEATS = 3


@dataclass(frozen=True)
class DistillCandidate:
    """One tool call that repeated with identical arguments."""

    args: Dict[str, Any]
    args_digest: str
    repeats: int
    tool_name: str

    @property
    def key(self) -> str:
        return f"{self.tool_name}:{self.args_digest}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "tool": self.tool_name,
            "args_digest": self.args_digest,
            "repeats": self.repeats,
        }


def _canonical_args(args: Any) -> str:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except (TypeError, ValueError):
            return str(args)

    try:
        return json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(args)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "ignore")).hexdigest()[:16]


def _message_field(message: Any, key: str, default: Any = None) -> Any:
    if isinstance(message, dict):
        return message.get(key, default)

    return getattr(message, key, default)


def distillation_candidates(
    messages: Iterable[Any], *, min_repeats: int = MIN_REPEATS
) -> List[DistillCandidate]:
    """Identical tool calls repeated at least *min_repeats* times in a turn."""
    counts: Dict[str, Dict[str, Any]] = {}

    for message in messages:
        if _message_field(message, "role") != "assistant":
            continue

        for call in _message_field(message, "tool_calls") or []:
            if isinstance(call, dict):
                function = call.get("function") or {}
                name = str(function.get("name") or "")
                args = function.get("arguments") or ""
            else:
                function = getattr(call, "function", None)
                name = str(getattr(function, "name", "") or "")
                args = getattr(function, "arguments", "") or ""

            if not name:
                continue

            canonical = _canonical_args(args)
            digest = _digest(canonical)
            entry = counts.setdefault(digest, {"tool_name": name, "repeats": 0, "args": canonical})
            entry["repeats"] += 1

    out: List[DistillCandidate] = []

    for digest, entry in counts.items():
        if entry["repeats"] < max(2, int(min_repeats)):
            continue

        try:
            parsed = json.loads(entry["args"])
        except (TypeError, ValueError):
            parsed = {"raw": entry["args"]}

        out.append(
            DistillCandidate(
                args=parsed if isinstance(parsed, dict) else {"value": parsed},
                args_digest=digest,
                repeats=entry["repeats"],
                tool_name=entry["tool_name"],
            )
        )

    return out


def _slug(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in value.lower())
    return "-".join(part for part in cleaned.split("-") if part)[:48] or "procedure"


def propose_script(candidate: DistillCandidate, *, skill_name: Optional[str] = None) -> Dict[str, Any]:
    """Turn a repeated call into a concrete script + test proposal."""
    slug = _slug(f"{candidate.tool_name}-{candidate.args_digest[:8]}")
    script = f"scripts/{slug}.py"
    test = f"scripts/test_{slug}.py"

    return {
        "args_digest": candidate.args_digest,
        "key": candidate.key,
        "repeats": candidate.repeats,
        "script": script,
        "skill": skill_name,
        "summary": (
            f"`{candidate.tool_name}` repeated {candidate.repeats}× with identical "
            f"arguments: encapsulate it in {script} with {test}."
        ),
        "test": test,
        "tool": candidate.tool_name,
    }


def aggregate_candidates(
    records: Iterable[Dict[str, Any]], *, min_total: int = MIN_REPEATS
) -> List[Dict[str, Any]]:
    """Merge proposals across persisted turn records, newest data wins.

    Repeats add up: the same procedure showing up in several turns is a stronger
    distillation signal than one busy turn.
    """
    merged: Dict[str, Dict[str, Any]] = {}

    for record in records:
        if not isinstance(record, dict):
            continue

        for item in record.get("distill_candidates") or []:
            if not isinstance(item, dict):
                continue

            key = str(item.get("key") or "")

            if not key:
                continue

            current = merged.get(key)

            if current is None:
                merged[key] = dict(item)
            else:
                current["repeats"] = int(current.get("repeats") or 0) + int(item.get("repeats") or 0)

    return sorted(
        (item for item in merged.values() if int(item.get("repeats") or 0) >= min_total),
        key=lambda item: (-int(item.get("repeats") or 0), str(item.get("key"))),
    )


# ── Script generation + validated application (A8.1) ───────────────────────

_SCRIPT_TEMPLATE = '''#!/usr/bin/env python3
"""Re-runnable {tool} step distilled from a call Alice repeated.

Generated by Alice's learning loop; edit freely.
"""

import argparse
import json
import subprocess

TOOL = {tool!r}
ARGS = json.loads({args_json!r})
COMMAND = ARGS.get("command") if isinstance(ARGS, dict) else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Print the action instead of running it")
    parsed = parser.parse_args(argv)

    if parsed.dry_run or not COMMAND:
        print(json.dumps({{"args": ARGS, "tool": TOOL}}, sort_keys=True))
        return 0

    return subprocess.call(COMMAND, shell=True)


if __name__ == "__main__":
    raise SystemExit(main())
'''

_TEST_TEMPLATE = '''import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).with_name({script_name!r})


def _load():
    spec = importlib.util.spec_from_file_location("distilled_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dry_run_reports_the_action(capsys):
    module = _load()

    assert module.main(["--dry-run"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["tool"] == {tool!r}
'''

_RUN_TEST_TEMPLATE = '''

def test_run_executes_the_command(monkeypatch):
    module = _load()
    calls = []

    monkeypatch.setattr(
        module.subprocess, "call", lambda command, shell=None: calls.append(command) or 0
    )

    assert module.main([]) == 0
    assert calls == [module.COMMAND]
'''


def build_script_bundle(candidate: DistillCandidate, *, skill_name: Optional[str] = None) -> Dict[str, Any]:
    """Proposal + the actual script/test sources for the skill."""
    proposal = propose_script(candidate, skill_name=skill_name)
    script_name = proposal["script"].split("/")[-1]
    args_json = json.dumps(candidate.args, sort_keys=True, ensure_ascii=False)
    script_content = _SCRIPT_TEMPLATE.format(tool=candidate.tool_name, args_json=args_json)
    test_content = _TEST_TEMPLATE.format(script_name=script_name, tool=candidate.tool_name)
    command = candidate.args.get("command") if isinstance(candidate.args, dict) else None

    if isinstance(command, str) and command.strip():
        test_content += _RUN_TEST_TEMPLATE

    return {
        **proposal,
        "script_content": script_content,
        "test_content": test_content,
    }


def _run_pytest(skill_dir: Any, test_rel_path: str, timeout: int) -> Dict[str, Any]:
    import subprocess
    import sys

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", test_rel_path, "-q"],
            capture_output=True,
            cwd=str(skill_dir),
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "output": str(exc)}

    output = ((proc.stdout or "") + (proc.stderr or ""))[-4000:]

    return {"ok": proc.returncode == 0, "output": output}


def apply_distillation(
    skill_name: str,
    candidate: DistillCandidate,
    *,
    test_runner: Optional[Callable[[Any, str, int], Dict[str, Any]]] = None,
    timeout: int = 120,
) -> Dict[str, Any]:
    """Write the script + test into a skill, run the test, roll back on failure.

    Writes go through ``skill_manage(write_file)`` so the normal guards, the
    write-approval gate and version recording (A1.1) apply. The test is executed
    in the skill directory: a proposal is only kept if its own test passes.
    """
    from tools.skill_manager_tool import _find_skill, skill_manage

    found = _find_skill(skill_name)

    if not found:
        return {"success": False, "error": f"Skill '{skill_name}' not found."}

    skill_dir = found["path"]
    bundle = build_script_bundle(candidate, skill_name=skill_name)
    written: List[str] = []

    for path_key, content_key in (("script", "script_content"), ("test", "test_content")):
        try:
            raw = skill_manage(
                action="write_file",
                name=skill_name,
                file_path=bundle[path_key],
                file_content=bundle[content_key],
            )
            result = json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            result = {"success": False, "error": str(exc)}

        if not result.get("success"):
            for previous in written:
                skill_manage(action="remove_file", name=skill_name, file_path=previous)
            return result

        written.append(bundle[path_key])

    outcome = (test_runner or _run_pytest)(skill_dir, bundle["test"], timeout)

    if not outcome.get("ok"):
        for previous in written:
            skill_manage(action="remove_file", name=skill_name, file_path=previous)

        return {
            "success": False,
            "error": "The generated test failed; the script and test were rolled back.",
            "output": outcome.get("output", ""),
        }

    return {
        "success": True,
        "script": bundle["script"],
        "test": bundle["test"],
        "summary": bundle["summary"],
        "output": outcome.get("output", ""),
    }
