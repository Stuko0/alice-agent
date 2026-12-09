"""Cheap tool-output pruning between the soft and hard compression thresholds."""

from __future__ import annotations

import json
from unittest.mock import patch

from agent.context_compressor import ContextCompressor


def _make_compressor(summary_target_ratio=0.2, **overrides):
    with patch(
        "agent.context_compressor.get_model_context_length", return_value=100_000
    ):
        return ContextCompressor(
            model="test-model",
            quiet_mode=True,
            config_context_length=100_000,
            threshold_percent=0.5,
            protect_last_n=2,
            summary_target_ratio=summary_target_ratio,
            **overrides,
        )


def test_prune_is_disabled_by_default():
    cc = _make_compressor()
    assert cc.tool_prune_tokens == 0
    assert cc.should_prune_tool_outputs(40_000) is False


def test_prune_fires_between_soft_and_hard_thresholds():
    cc = _make_compressor(tool_prune_threshold=0.6)
    assert cc.tool_prune_tokens == int(cc.threshold_tokens * 0.6)
    assert cc.should_prune_tool_outputs(cc.tool_prune_tokens - 1) is False
    assert cc.should_prune_tool_outputs(cc.tool_prune_tokens) is True
    assert cc.should_prune_tool_outputs(cc.threshold_tokens - 1) is True
    # At/above the compression threshold the full summarizer takes over.
    assert cc.should_prune_tool_outputs(cc.threshold_tokens) is False


def _messages(turns: int = 8):
    msgs = [{"role": "system", "content": "sys"}]
    for i in range(turns):
        msgs.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"call_{i}",
                        "type": "function",
                        "function": {
                            "name": "terminal",
                            "arguments": json.dumps({"command": "ls"}),
                        },
                    }
                ],
            }
        )
        msgs.append(
            {
                "role": "tool",
                "tool_call_id": f"call_{i}",
                "name": "terminal",
                "content": f"output {i} " + ("line " * 200),
            }
        )
    return msgs


def test_prune_replaces_old_tool_results_with_summaries():
    cc = _make_compressor(tool_prune_threshold=0.6, summary_target_ratio=0.02)
    msgs = _messages(30)
    original = [m["content"] for m in msgs if m["role"] == "tool"]

    pruned, count = cc.prune_tool_outputs(msgs)

    assert count > 0
    tool_msgs = [m for m in pruned if m["role"] == "tool"]
    # The protected tail is untouched.
    assert tool_msgs[-1]["content"] == original[-1]
    assert tool_msgs[-2]["content"] == original[-2]
    # At least one older result is shorter and carries the tool summary.
    assert any(len(m["content"]) < 500 for m in tool_msgs[:-2])
    assert any("terminal" in m["content"] for m in tool_msgs[:-2])
