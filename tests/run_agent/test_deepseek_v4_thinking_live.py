"""Live DeepSeek V4 thinking-mode tool-call replay smoke test.

Opt-in only:
    ALICE_LIVE_TESTS=1 pytest tests/run_agent/test_deepseek_v4_thinking_live.py -q

Requires DEEPSEEK_API_KEY in the process environment. The key is captured at
module import time because tests/conftest.py intentionally removes credential
environment variables before each test body runs.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

import pytest


LIVE = os.environ.get("ALICE_LIVE_TESTS") == "1"
DEEPSEEK_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
LIVE_MODELS = ("deepseek-v4-flash", "deepseek-v4-pro")
LIVE_BASE_URL = "https://api.deepseek.com"

pytestmark = [
    pytest.mark.skipif(not LIVE, reason="live-only: set ALICE_LIVE_TESTS=1"),
    pytest.mark.skipif(not DEEPSEEK_KEY, reason="DEEPSEEK_API_KEY not configured"),
]

TOOL_NAME = "lookup_ticket_status"
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": TOOL_NAME,
            "description": "Return the status for a test ticket id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "string",
                        "description": "The ticket id to look up.",
                    },
                },
                "required": ["ticket_id"],
                "additionalProperties": False,
            },
        },
    }
]


def _thinking_kwargs() -> dict:
    return {
        "reasoning_effort": "high",
        "extra_body": {"thinking": {"type": "enabled"}},
    }


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _print_trace(label: str, value: Any) -> None:
    sys.__stdout__.write(f"\n--- {label} ---\n")
    sys.__stdout__.write(
        json.dumps(_jsonable(value), ensure_ascii=False, indent=2, sort_keys=True)
    )
    sys.__stdout__.write("\n")
    sys.__stdout__.flush()


def _message_snapshot(message) -> dict:
    return {
        "content": getattr(message, "content", None),
        "reasoning": getattr(message, "reasoning", None),
        "reasoning_content": _raw_reasoning_content(message),
        "model_extra": getattr(message, "model_extra", None),
        "tool_calls": _jsonable(getattr(message, "tool_calls", None)),
    }


def _make_live_client():
    from openai import OpenAI

    return OpenAI(api_key=DEEPSEEK_KEY, base_url=LIVE_BASE_URL)


def _make_agent_for_message_building(model: str):
    from run_agent import AIAgent

    agent = object.__new__(AIAgent)
    agent.provider = "deepseek"
    agent.model = model
    agent.base_url = LIVE_BASE_URL
    agent.verbose_logging = False
    agent.reasoning_callback = None
    agent.stream_delta_callback = None
    agent._stream_callback = None
    return agent


def _raw_reasoning_content(message):
    direct = getattr(message, "reasoning_content", None)
    if direct is not None:
        return direct
    model_extra = getattr(message, "model_extra", None) or {}
    if isinstance(model_extra, dict) and "reasoning_content" in model_extra:
        return model_extra["reasoning_content"]
    return None


