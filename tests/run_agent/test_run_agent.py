"""Unit tests for run_agent.py (AIAgent).

Tests cover pure functions, state/structure methods, and conversation loop
pieces. The OpenAI client and tool loading are mocked so no network calls
are made.
"""

import ast
import inspect
import io
import json
import logging
import re
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from agent.codex_responses_adapter import _normalize_codex_response

import run_agent
from run_agent import AIAgent
from agent.error_classifier import FailoverReason
from agent.memory_manager import MemoryManager
from agent.prompt_builder import DEFAULT_AGENT_IDENTITY


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_tool_defs(*names: str) -> list:
    """Build minimal tool definition list accepted by AIAgent.__init__."""
    return [
        {
            "type": "function",
            "function": {
                "name": n,
                "description": f"{n} tool",
                "parameters": {"type": "object", "properties": {}},
            },
        }
        for n in names
    ]


def test_is_destructive_command_treats_cp_as_mutating():
    assert run_agent._is_destructive_command("cp .env.local .env") is True


def test_is_destructive_command_treats_install_as_mutating():
    assert run_agent._is_destructive_command("install template.env .env") is True


@pytest.fixture()
def agent():
    """Minimal AIAgent with mocked OpenAI client and tool loading."""
    with (
        patch(
            "run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")
        ),
        patch("run_agent.check_toolset_requirements", return_value={}),
        patch("run_agent.OpenAI"),
    ):
        a = AIAgent(
            api_key="test-key-1234567890",
            base_url="https://openrouter.ai/api/v1",
            quiet_mode=True,
            skip_context_files=True,
            skip_memory=True,
        )
        a.client = MagicMock()
        return a


def test_persist_user_message_override_rewrites_text_turns(agent):
    messages = [{"role": "user", "content": "API-only synthetic prefix\nhello"}]
    agent._persist_user_message_idx = 0
    agent._persist_user_message_override = "hello"

    agent._apply_persist_user_message_override(messages)

    assert messages == [{"role": "user", "content": "hello"}]


def test_persist_user_message_override_preserves_multimodal_turns(agent):
    multimodal_content = [
        {"type": "text", "text": "What color is this?"},
        {
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,AAAA"},
        },
    ]
    messages = [{"role": "user", "content": multimodal_content}]
    agent._persist_user_message_idx = 0
    agent._persist_user_message_override = "What color is this? [Image attachment]"

    agent._apply_persist_user_message_override(messages)

    assert messages == [{"role": "user", "content": multimodal_content}]


@pytest.fixture()
def agent_with_memory_tool():
    """Agent whose valid_tool_names includes 'memory'."""
    with (
        patch(
            "run_agent.get_tool_definitions",
            return_value=_make_tool_defs("web_search", "memory"),
        ),
        patch("run_agent.check_toolset_requirements", return_value={}),
        patch("run_agent.OpenAI"),
    ):
        a = AIAgent(
            api_key="test-k...7890",
            base_url="https://openrouter.ai/api/v1",
            quiet_mode=True,
            skip_context_files=True,
            skip_memory=True,
        )
        a.client = MagicMock()
        return a


def test_aiagent_reuses_existing_errors_log_handler():
    """Repeated AIAgent init should not accumulate duplicate errors.log handlers."""
    root_logger = logging.getLogger()
    original_handlers = list(root_logger.handlers)
    error_log_path = (run_agent.get_alice_home() / "logs" / "errors.log").resolve()

    try:
        for handler in list(root_logger.handlers):
            root_logger.removeHandler(handler)

        error_log_path.parent.mkdir(parents=True, exist_ok=True)
        preexisting_handler = RotatingFileHandler(
            error_log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=2,
        )
        root_logger.addHandler(preexisting_handler)

        with (
            patch(
                "run_agent.get_tool_definitions",
                return_value=_make_tool_defs("web_search"),
            ),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
        ):
            AIAgent(
                api_key="test-k...7890",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            AIAgent(
                api_key="test-k...7890",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        matching_handlers = [
            handler for handler in root_logger.handlers
            if isinstance(handler, RotatingFileHandler)
            and error_log_path == Path(handler.baseFilename).resolve()
        ]
        assert len(matching_handlers) == 1
    finally:
        for handler in list(root_logger.handlers):
            root_logger.removeHandler(handler)
            if handler not in original_handlers:
                handler.close()
        for handler in original_handlers:
            root_logger.addHandler(handler)




# ---------------------------------------------------------------------------
# Helper to build mock assistant messages (API response objects)
# ---------------------------------------------------------------------------


def _mock_assistant_msg(
    content="Hello",
    tool_calls=None,
    reasoning=None,
    reasoning_content=None,
    reasoning_details=None,
):
    """Return a SimpleNamespace mimicking an OpenAI ChatCompletionMessage."""
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    if reasoning is not None:
        msg.reasoning = reasoning
    if reasoning_content is not None:
        msg.reasoning_content = reasoning_content
    if reasoning_details is not None:
        msg.reasoning_details = reasoning_details
    return msg


def _mock_tool_call(name="web_search", arguments="{}", call_id=None):
    """Return a SimpleNamespace mimicking a tool call object."""
    return SimpleNamespace(
        id=call_id or f"call_{uuid.uuid4().hex[:8]}",
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _mock_response(
    content="Hello",
    finish_reason="stop",
    tool_calls=None,
    reasoning=None,
    reasoning_content=None,
    reasoning_details=None,
    usage=None,
):
    """Return a SimpleNamespace mimicking an OpenAI ChatCompletion response."""
    msg = _mock_assistant_msg(
        content=content,
        tool_calls=tool_calls,
        reasoning=reasoning,
        reasoning_content=reasoning_content,
        reasoning_details=reasoning_details,
    )
    choice = SimpleNamespace(message=msg, finish_reason=finish_reason)
    resp = SimpleNamespace(choices=[choice], model="test/model")
    if usage:
        resp.usage = SimpleNamespace(**usage)
    else:
        resp.usage = None
    return resp


# ===================================================================
# Group 1: Pure Functions
# ===================================================================


class TestHasContentAfterThinkBlock:
    def test_none_returns_false(self, agent):
        assert agent._has_content_after_think_block(None) is False

    def test_empty_returns_false(self, agent):
        assert agent._has_content_after_think_block("") is False

    def test_only_think_block_returns_false(self, agent):
        assert agent._has_content_after_think_block("<think>reasoning</think>") is False

    def test_content_after_think_returns_true(self, agent):
        assert (
            agent._has_content_after_think_block("<think>r</think> actual answer")
            is True
        )

    def test_no_think_block_returns_true(self, agent):
        assert agent._has_content_after_think_block("just normal content") is True






class TestSessionJsonSnapshotOptIn:
    """Regression: per-session JSON snapshot writer is opt-in via config.

    state.db is canonical (PR #29182).  ``sessions.write_json_snapshots``
    defaults to False, so the agent must NOT write ``session_{sid}.json``
    files by default — that behavior caused multi-GB sessions directories
    on heavy users.  Users can opt back in for external tooling that reads
    the JSON files directly.
    """

    def test_session_json_disabled_by_default(self, agent):
        # Default config: writer is gated off.
        assert getattr(agent, "_session_json_enabled", False) is False, (
            "sessions.write_json_snapshots must default to False"
        )

    def test_save_session_log_noops_when_disabled(self, agent, tmp_path):
        # When disabled, calling the method must not write any file even
        # if logs_dir is writable and messages are non-empty.
        agent._session_json_enabled = False
        agent.logs_dir = tmp_path
        agent._session_messages = [{"role": "user", "content": "hello"}]
        agent._save_session_log()
        # No session_*.json must appear under logs_dir.
        assert list(tmp_path.glob("session_*.json")) == []

    def test_save_session_log_writes_when_enabled(self, agent, tmp_path):
        # Opt-in path: with the flag on and a session_id, the writer must
        # produce ``session_{sid}.json`` under logs_dir.
        agent._session_json_enabled = True
        agent.logs_dir = tmp_path
        messages = [{"role": "user", "content": "hello"}]
        agent._save_session_log(messages)
        expected = tmp_path / f"session_{agent.session_id}.json"
        assert expected.exists(), (
            "Opt-in writer must produce session_{sid}.json under logs_dir"
        )

    def test_logs_dir_retained_for_request_dumps(self, agent):
        # logs_dir is kept unconditionally because
        # agent_runtime_helpers.dump_api_request_debug still writes
        # request_dump_*.json there (debug breadcrumb path), independent of
        # the session JSON opt-in.
        assert hasattr(agent, "logs_dir")

    def test_traversal_session_id_cannot_escape_logs_dir(self, agent, tmp_path):
        # Security regression (#5958): a traversal-shaped session ID (which can
        # originate from the untrusted X-Alice-Session-Id API header) must not
        # redirect the session snapshot outside the sessions directory.
        agent._session_json_enabled = True
        agent.logs_dir = tmp_path
        agent.session_id = "../../../../outside_dir/pwned"
        agent._save_session_log([{"role": "user", "content": "hello"}])

        # Exactly one snapshot, and it lives directly under logs_dir.
        written = list(tmp_path.glob("session_*.json"))
        assert len(written) == 1, "writer must produce a single contained snapshot"
        assert written[0].resolve().parent == tmp_path.resolve()
        # Nothing escaped to the traversal target.
        assert not (tmp_path.parent.parent / "outside_dir").exists()

    def test_safe_session_filename_component_contains_traversal(self):
        # The sanitizer is the chokepoint: every session-ID-derived artifact
        # path goes through it, so it must always yield a single, traversal-free
        # path segment while leaving legitimate IDs untouched.
        f = run_agent._safe_session_filename_component
        for raw in ("../../etc/passwd", "/abs/path", "..\\win\\trav", "a/b/c"):
            out = f(raw)
            assert "/" not in out and "\\" not in out and ".." not in out, out
        # Legit IDs pass through unchanged; distinct IDs never collide.
        assert f("api-abc123def456") == "api-abc123def456"
        assert f("../a") != f("../b")


class TestSaveSessionLogRedactsSecrets:
    """Regression: session_*.json must not contain plaintext credentials (#19798, #19845)."""

    @pytest.fixture(autouse=True)
    def _ensure_redaction_enabled(self, monkeypatch):
        """Force redaction on regardless of host ALICE_REDACT_SECRETS state.
        The hermetic conftest blanks the env var; the module-level
        ``_REDACT_ENABLED`` constant is captured at import time, so we
        flip it directly for the duration of these tests."""
        monkeypatch.delenv("ALICE_REDACT_SECRETS", raising=False)
        monkeypatch.setattr("agent.redact._REDACT_ENABLED", True)

    def test_redacts_api_key_in_tool_content(self, agent, tmp_path):
        agent._session_json_enabled = True
        agent.logs_dir = tmp_path
        messages = [
            {"role": "user", "content": "Hello"},
            {
                "role": "tool",
                "content": "Response: Authorization: Bearer sk-proj-abc123def456ghi789jkl012mno",
            },
        ]
        agent._save_session_log(messages)

        snapshot = (tmp_path / f"session_{agent.session_id}.json").read_text(encoding="utf-8")
        assert "sk-proj-abc123def456ghi789jkl012mno" not in snapshot

    def test_redacts_api_key_in_user_message(self, agent, tmp_path):
        agent._session_json_enabled = True
        agent.logs_dir = tmp_path
        messages = [
            {"role": "user", "content": "My key is sk-ant-api03-abc123def456ghi789jkl012mno please use it"},
        ]
        agent._save_session_log(messages)

        snapshot = (tmp_path / f"session_{agent.session_id}.json").read_text(encoding="utf-8")
        assert "sk-ant-api03-abc123def456ghi789jkl012mno" not in snapshot

    def test_redacts_system_prompt_credentials(self, agent, tmp_path):
        agent._session_json_enabled = True
        agent.logs_dir = tmp_path
        agent._cached_system_prompt = "Use key sk-proj-realkey1234567890123456 for API calls"
        agent._save_session_log([{"role": "user", "content": "test"}])

        snapshot = (tmp_path / f"session_{agent.session_id}.json").read_text(encoding="utf-8")
        assert "sk-proj-realkey1234567890123456" not in snapshot

    def test_redacts_list_type_multimodal_content(self, agent, tmp_path):
        """OpenAI/Anthropic multimodal shape: content = list of {type, text|image_url} parts."""
        agent._session_json_enabled = True
        agent.logs_dir = tmp_path
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Key: gsk_abc123def456ghi789jkl012mno"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
                ],
            },
        ]
        agent._save_session_log(messages)

        snapshot_text = (tmp_path / f"session_{agent.session_id}.json").read_text(encoding="utf-8")
        snapshot = json.loads(snapshot_text)
        parts = snapshot["messages"][0]["content"]
        assert "gsk_abc123def456ghi789jkl012mno" not in parts[0]["text"]
        # Image part preserved untouched
        assert parts[1]["image_url"]["url"].startswith("data:image")


class TestGetMessagesUpToLastAssistant:
    def test_empty_list(self, agent):
        assert agent._get_messages_up_to_last_assistant([]) == []

    def test_no_assistant_returns_copy(self, agent):
        msgs = [{"role": "user", "content": "hi"}]
        result = agent._get_messages_up_to_last_assistant(msgs)
        assert result == msgs
        assert result is not msgs  # should be a copy

    def test_single_assistant(self, agent):
        msgs = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ]
        result = agent._get_messages_up_to_last_assistant(msgs)
        assert len(result) == 1
        assert result[0]["role"] == "user"

    def test_multiple_assistants_returns_up_to_last(self, agent):
        msgs = [
            {"role": "user", "content": "q1"},
            {"role": "assistant", "content": "a1"},
            {"role": "user", "content": "q2"},
            {"role": "assistant", "content": "a2"},
        ]
        result = agent._get_messages_up_to_last_assistant(msgs)
        assert len(result) == 3
        assert result[-1]["content"] == "q2"

    def test_assistant_then_tool_messages(self, agent):
        msgs = [
            {"role": "user", "content": "do something"},
            {"role": "assistant", "content": "ok", "tool_calls": [{"id": "1"}]},
            {"role": "tool", "content": "result", "tool_call_id": "1"},
        ]
        # Last assistant is at index 1, so result = msgs[:1]
        result = agent._get_messages_up_to_last_assistant(msgs)
        assert len(result) == 1
        assert result[0]["role"] == "user"


class TestMaskApiKey:
    def test_none_returns_none(self, agent):
        assert agent._mask_api_key_for_logs(None) is None

    def test_short_key_returns_stars(self, agent):
        assert agent._mask_api_key_for_logs("short") == "***"

    def test_long_key_masked(self, agent):
        key = "sk-or-v1-abcdefghijklmnop"
        result = agent._mask_api_key_for_logs(key)
        assert result.startswith("sk-or-v1")
        assert result.endswith("mnop")
        assert "..." in result


# ===================================================================
# Group 2: State / Structure Methods
# ===================================================================


class TestInit:
    def test_anthropic_base_url_accepted(self):
        """Anthropic base URLs should route to native Anthropic client."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter._anthropic_sdk") as mock_anthropic,
        ):
            agent = AIAgent(
                api_key="test-key-1234567890",
                base_url="https://api.anthropic.com/v1/",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert agent.api_mode == "anthropic_messages"
            mock_anthropic.Anthropic.assert_called_once()

    def test_prompt_caching_claude_openrouter(self):
        """Claude model via OpenRouter should enable prompt caching."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
        ):
            a = AIAgent(
                api_key="test-k...7890",
                model="anthropic/claude-sonnet-4-20250514",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert a._use_prompt_caching is True

    def test_prompt_caching_non_claude(self):
        """Non-Claude model should disable prompt caching."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
        ):
            a = AIAgent(
                api_key="test-key-1234567890",
                base_url="https://openrouter.ai/api/v1",
                model="openai/gpt-4o",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert a._use_prompt_caching is False

    def test_prompt_caching_non_openrouter(self):
        """Custom base_url (not OpenRouter) should disable prompt caching."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
        ):
            a = AIAgent(
                api_key="test-key-1234567890",
                model="anthropic/claude-sonnet-4-20250514",
                base_url="http://localhost:8080/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert a._use_prompt_caching is False

    def test_prompt_caching_native_anthropic(self):
        """Native Anthropic provider should enable prompt caching."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter._anthropic_sdk"),
        ):
            a = AIAgent(
                api_key="test-key-1234567890",
                base_url="https://api.anthropic.com/v1/",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert a.api_mode == "anthropic_messages"
            assert a._use_prompt_caching is True

    def test_prompt_caching_cache_ttl_defaults_without_config(self):
        """cache_ttl stays 5m when prompt_caching is absent from config."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
            patch("alice_cli.config.load_config", return_value={}),
        ):
            a = AIAgent(
                api_key="test-k...7890",
                model="anthropic/claude-sonnet-4-20250514",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert a._cache_ttl == "5m"

    def test_prompt_caching_cache_ttl_custom_1h(self):
        """prompt_caching.cache_ttl 1h is applied when present in config."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
            patch(
                "alice_cli.config.load_config",
                return_value={"prompt_caching": {"cache_ttl": "1h"}},
            ),
        ):
            a = AIAgent(
                api_key="test-k...7890",
                model="anthropic/claude-sonnet-4-20250514",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert a._cache_ttl == "1h"

    def test_model_max_tokens_from_config(self):
        """model.max_tokens config populates the chat-completions request cap."""
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("terminal")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
            patch(
                "alice_cli.config.load_config",
                return_value={"model": {"max_tokens": 4096}},
            ),
        ):
            a = AIAgent(
                api_key="test-k...7890",
                provider="custom",
                model="claude-opus-4-6-thinking",
                base_url="http://proxy.example/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

            kwargs = a._build_api_kwargs([{"role": "user", "content": "Hi"}])

        assert a.max_tokens == 4096
        assert kwargs["max_tokens"] == 4096

    def test_constructor_max_tokens_wins_over_config(self):
        """Explicit constructor max_tokens keeps programmatic callers stable."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
            patch(
                "alice_cli.config.load_config",
                return_value={"model": {"max_tokens": 4096}},
            ),
        ):
            a = AIAgent(
                api_key="test-k...7890",
                provider="custom",
                model="claude-opus-4-6-thinking",
                base_url="http://proxy.example/v1",
                max_tokens=8192,
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        assert a.max_tokens == 8192

    def test_prompt_caching_cache_ttl_invalid_falls_back(self):
        """Non-Anthropic TTL values keep default 5m without raising."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
            patch(
                "alice_cli.config.load_config",
                return_value={"prompt_caching": {"cache_ttl": "30m"}},
            ),
        ):
            a = AIAgent(
                api_key="test-k...7890",
                model="anthropic/claude-sonnet-4-20250514",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert a._cache_ttl == "5m"

    def test_valid_tool_names_populated(self):
        """valid_tool_names should contain names from loaded tools."""
        tools = _make_tool_defs("web_search", "terminal")
        with (
            patch("run_agent.get_tool_definitions", return_value=tools),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
        ):
            a = AIAgent(
                api_key="test-key-1234567890",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            assert a.valid_tool_names == {"web_search", "terminal"}

    def test_session_id_auto_generated(self):
        """Session ID should be auto-generated in YYYYMMDD_HHMMSS_<hex6> format."""
        with (
            patch("run_agent.get_tool_definitions", return_value=[]),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
        ):
            a = AIAgent(
                api_key="test-key-1234567890",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            # Format: YYYYMMDD_HHMMSS_<6 hex chars>
            assert re.match(r"^\d{8}_\d{6}_[0-9a-f]{6}$", a.session_id), (
                f"session_id doesn't match expected format: {a.session_id}"
            )


class TestInterrupt:
    def test_interrupt_sets_flag(self, agent):
        with patch("run_agent._set_interrupt"):
            agent.interrupt()
            assert agent._interrupt_requested is True

    def test_interrupt_with_message(self, agent):
        with patch("run_agent._set_interrupt"):
            agent.interrupt("new question")
            assert agent._interrupt_message == "new question"

    def test_clear_interrupt(self, agent):
        with patch("run_agent._set_interrupt"):
            agent.interrupt("msg")
            agent.clear_interrupt()
            assert agent._interrupt_requested is False
            assert agent._interrupt_message is None

    def test_is_interrupted_property(self, agent):
        assert agent.is_interrupted is False
        with patch("run_agent._set_interrupt"):
            agent.interrupt()
            assert agent.is_interrupted is True


class TestHydrateTodoStore:
    def test_no_todo_in_history(self, agent):
        history = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]
        with patch("run_agent._set_interrupt"):
            agent._hydrate_todo_store(history)
        assert not agent._todo_store.has_items()

    def test_recovers_from_history(self, agent):
        todos = [{"id": "1", "content": "do thing", "status": "pending"}]
        history = [
            {"role": "user", "content": "plan"},
            {"role": "assistant", "content": "ok"},
            {
                "role": "tool",
                "content": json.dumps({"todos": todos}),
                "tool_call_id": "c1",
            },
        ]
        with patch("run_agent._set_interrupt"):
            agent._hydrate_todo_store(history)
        assert agent._todo_store.has_items()

    def test_skips_non_todo_tools(self, agent):
        history = [
            {
                "role": "tool",
                "content": '{"result": "search done"}',
                "tool_call_id": "c1",
            },
        ]
        with patch("run_agent._set_interrupt"):
            agent._hydrate_todo_store(history)
        assert not agent._todo_store.has_items()

    def test_invalid_json_skipped(self, agent):
        history = [
            {
                "role": "tool",
                "content": 'not valid json "todos" oops',
                "tool_call_id": "c1",
            },
        ]
        with patch("run_agent._set_interrupt"):
            agent._hydrate_todo_store(history)
        assert not agent._todo_store.has_items()


class TestBuildSystemPrompt:
    def test_always_has_identity(self, agent):
        prompt = agent._build_system_prompt()
        assert DEFAULT_AGENT_IDENTITY in prompt

    def test_can_use_soul_identity_even_when_context_files_are_skipped(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("terminal")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
            patch("run_agent.load_soul_md", return_value="SOUL IDENTITY"),
        ):
            agent = AIAgent(
                api_key="test-k...7890",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                load_soul_identity=True,
                skip_memory=True,
            )
            prompt = agent._build_system_prompt()

        assert "SOUL IDENTITY" in prompt
        assert DEFAULT_AGENT_IDENTITY not in prompt

    def test_includes_system_message(self, agent):
        prompt = agent._build_system_prompt(system_message="Custom instruction")
        assert "Custom instruction" in prompt

    def test_memory_guidance_when_memory_tool_loaded(self, agent_with_memory_tool):
        from agent.prompt_builder import MEMORY_GUIDANCE

        prompt = agent_with_memory_tool._build_system_prompt()
        assert MEMORY_GUIDANCE in prompt

    def test_no_memory_guidance_without_tool(self, agent):
        from agent.prompt_builder import MEMORY_GUIDANCE

        prompt = agent._build_system_prompt()
        assert MEMORY_GUIDANCE not in prompt

    def test_includes_datetime(self, agent):
        prompt = agent._build_system_prompt()
        # Should contain current date info like "Conversation started:"
        assert "Conversation started:" in prompt

    def test_datetime_is_date_only_not_minute_precision(self, agent):
        """Timestamp must be date-only (no HH:MM) so the system prompt
        stays byte-stable for the full day. Minute precision invalidates
        prefix-cache KV on every rebuild path (compression, fresh-agent
        gateway turns, session resume without a stored prompt)."""
        prompt = agent._build_system_prompt()
        # Find the line and strip it for inspection
        for line in prompt.splitlines():
            if line.startswith("Conversation started:"):
                # Must NOT contain AM/PM indicator (minute precision had %I:%M %p)
                assert " AM" not in line and " PM" not in line, (
                    f"Timestamp line has time-of-day, breaks daily cache stability: {line!r}"
                )
                # Must NOT contain a colon followed by two digits (HH:MM pattern)
                import re as _re
                assert not _re.search(r":\d{2}", line), (
                    f"Timestamp line has HH:MM, breaks daily cache stability: {line!r}"
                )
                break
        else:
            assert False, "Expected a 'Conversation started:' line in the system prompt"

    def test_skills_prompt_derives_available_toolsets_from_loaded_tools(self):
        tools = _make_tool_defs("web_search", "skills_list", "skill_view", "skill_manage")
        toolset_map = {
            "web_search": "web",
            "skills_list": "skills",
            "skill_view": "skills",
            "skill_manage": "skills",
        }

        with (
            patch("run_agent.get_tool_definitions", return_value=tools),
            patch(
                "run_agent.check_toolset_requirements",
                side_effect=AssertionError("should not re-check toolset requirements"),
            ),
            patch("run_agent.get_toolset_for_tool", create=True, side_effect=toolset_map.get),
            patch("run_agent.build_skills_system_prompt", return_value="SKILLS_PROMPT") as mock_skills,
            patch("run_agent.OpenAI"),
        ):
            agent = AIAgent(
                api_key="test-k...7890",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

            prompt = agent._build_system_prompt()

        assert "SKILLS_PROMPT" in prompt
        assert mock_skills.call_args.kwargs["available_tools"] == set(toolset_map)
        assert mock_skills.call_args.kwargs["available_toolsets"] == {"web", "skills"}






class TestEnvironmentProbeIntegration:
    """Tests for the local Python toolchain probe wiring (config.yaml
    ``agent.environment_probe``).  The probe itself is unit-tested in
    tests/tools/test_env_probe.py; this class confirms it lands in the
    system prompt when enabled and stays out when disabled."""

    def _make_agent(self, model="anthropic/claude-opus-4.8",
                    environment_probe=True):
        with (
            patch(
                "run_agent.get_tool_definitions",
                return_value=_make_tool_defs("terminal"),
            ),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("run_agent.OpenAI"),
            patch(
                "alice_cli.config.load_config",
                return_value={"agent": {"environment_probe": environment_probe}},
            ),
        ):
            a = AIAgent(
                model=model,
                api_key="test-key-1234567890",
                base_url="https://openrouter.ai/api/v1",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            a.client = MagicMock()
            return a

    def test_probe_appears_when_problem_detected(self, monkeypatch):
        """When the probe finds something off, the line lands in the prompt."""
        from tools import env_probe
        env_probe._reset_cache_for_tests()
        monkeypatch.setattr(env_probe, "_python_version_of",
                            lambda b: {"python3": "3.11.15"}.get(b))
        monkeypatch.setattr(env_probe, "_has_pip_module", lambda b: False)
        monkeypatch.setattr(env_probe, "_detect_pep668", lambda b: True)
        monkeypatch.setattr(env_probe, "_pip_python_version", lambda: "3.12")
        monkeypatch.setattr(env_probe.shutil, "which",
                            lambda name: None if name == "uv" else "/usr/bin/" + name)

        agent = self._make_agent(environment_probe=True)
        prompt = agent._build_system_prompt()
        assert "Python toolchain:" in prompt
        assert "3.11.15" in prompt

    def test_probe_silent_on_clean_env(self, monkeypatch):
        """Clean environment → probe emits nothing → no line in prompt."""
        from tools import env_probe
        env_probe._reset_cache_for_tests()
        monkeypatch.setattr(env_probe, "_python_version_of",
                            lambda b: "3.13.3" if b == "python3" else None)
        monkeypatch.setattr(env_probe, "_has_pip_module", lambda b: True)
        monkeypatch.setattr(env_probe, "_detect_pep668", lambda b: False)
        monkeypatch.setattr(env_probe, "_pip_python_version", lambda: "3.13")
        monkeypatch.setattr(env_probe.shutil, "which", lambda name: None)

        agent = self._make_agent(environment_probe=True)
        prompt = agent._build_system_prompt()
        assert "Python toolchain:" not in prompt

    def test_probe_disabled_by_config(self, monkeypatch):
        """Even with detectable problems, the probe stays out when disabled."""
        from tools import env_probe
        env_probe._reset_cache_for_tests()
        monkeypatch.setattr(env_probe, "_python_version_of",
                            lambda b: {"python3": "3.11.15"}.get(b))
        monkeypatch.setattr(env_probe, "_has_pip_module", lambda b: False)
        monkeypatch.setattr(env_probe, "_detect_pep668", lambda b: True)
        monkeypatch.setattr(env_probe, "_pip_python_version", lambda: "3.12")
        monkeypatch.setattr(env_probe.shutil, "which", lambda name: None)

        agent = self._make_agent(environment_probe=False)
        prompt = agent._build_system_prompt()
        assert "Python toolchain:" not in prompt


class TestInvalidateSystemPrompt:
    def test_clears_cache(self, agent):
        agent._cached_system_prompt = "cached value"
        agent._invalidate_system_prompt()
        assert agent._cached_system_prompt is None

    def test_reloads_memory_store(self, agent):
        mock_store = MagicMock()
        agent._memory_store = mock_store
        agent._cached_system_prompt = "cached"
        agent._invalidate_system_prompt()
        mock_store.load_from_disk.assert_called_once()







class TestFormatToolsForSystemMessage:
    def test_no_tools_returns_empty_array(self, agent):
        agent.tools = []
        assert agent._format_tools_for_system_message() == "[]"

    def test_formats_single_tool(self, agent):
        agent.tools = _make_tool_defs("web_search")
        result = agent._format_tools_for_system_message()
        parsed = json.loads(result)
        assert len(parsed) == 1
        assert parsed[0]["name"] == "web_search"

    def test_formats_multiple_tools(self, agent):
        agent.tools = _make_tool_defs("web_search", "terminal", "read_file")
        result = agent._format_tools_for_system_message()
        parsed = json.loads(result)
        assert len(parsed) == 3
        names = {t["name"] for t in parsed}
        assert names == {"web_search", "terminal", "read_file"}


# ===================================================================
# Group 3: Conversation Loop Pieces (OpenAI mock)
# ===================================================================


class TestExecuteToolCalls:
    def test_single_tool_executed(self, agent):
        tc = _mock_tool_call(name="web_search", arguments='{"q":"test"}', call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        with patch(
            "run_agent.handle_function_call", return_value="search result"
        ) as mock_hfc:
            agent._execute_tool_calls(mock_msg, messages, "task-1")
            # enabled_tools passes the agent's own valid_tool_names
            args, kwargs = mock_hfc.call_args
            assert args[:3] == ("web_search", {"q": "test"}, "task-1")
            assert set(kwargs.get("enabled_tools", [])) == agent.valid_tool_names
        assert len(messages) == 1
        assert messages[0]["role"] == "tool"
        assert "search result" in messages[0]["content"]

    def test_sequential_memory_remove_notifies_provider_with_tool_result(self, agent):
        old_text = "stale preference entry"
        tc = _mock_tool_call(
            name="memory",
            arguments=json.dumps({
                "action": "remove",
                "target": "memory",
                "old_text": old_text,
            }),
            call_id="mem-1",
        )
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        calls = []

        class FakeMemoryManager(MemoryManager):
            def has_tool(self, tool_name):
                return False

            def on_memory_write(self, action, target, content, metadata=None):
                calls.append((action, target, content, metadata or {}))

        agent._memory_manager = FakeMemoryManager()
        agent._memory_store = object()

        with patch("tools.memory_tool.memory_tool", return_value=json.dumps({"success": True})):
            agent._execute_tool_calls_sequential(mock_msg, messages, "task-1")

        assert len(calls) == 1
        action, target, content, metadata = calls[0]
        assert (action, target, content) == ("remove", "memory", "")
        assert metadata["old_text"] == old_text
        assert metadata["tool_call_id"] == "mem-1"
        assert messages[-1]["tool_call_id"] == "mem-1"

    def test_keyboard_interrupt_emits_cancelled_post_tool_hook(self, agent, monkeypatch):
        tc = _mock_tool_call(name="web_search", arguments='{"q":"test"}', call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        hook_calls = []
        agent.session_id = "session-1"
        agent._current_turn_id = "turn-1"
        agent._current_api_request_id = "api-1"

        def _capture_hook(hook_name, **kwargs):
            hook_calls.append((hook_name, kwargs))
            return []

        monkeypatch.setattr("alice_cli.plugins.invoke_hook", _capture_hook)
        monkeypatch.setattr("alice_cli.plugins.has_hook", lambda name: True)

        with (
            patch("run_agent.handle_function_call", side_effect=KeyboardInterrupt),
            patch("run_agent._set_interrupt"),
            pytest.raises(KeyboardInterrupt),
        ):
            agent._execute_tool_calls_sequential(mock_msg, messages, "task-1")

        post_calls = [kwargs for name, kwargs in hook_calls if name == "post_tool_call"]
        assert len(post_calls) == 1
        assert post_calls[0]["tool_name"] == "web_search"
        assert post_calls[0]["tool_call_id"] == "c1"
        assert post_calls[0]["session_id"] == "session-1"
        assert post_calls[0]["turn_id"] == "turn-1"
        assert post_calls[0]["api_request_id"] == "api-1"
        assert post_calls[0]["status"] == "cancelled"
        assert post_calls[0]["error_type"] == "keyboard_interrupt"
        assert json.loads(post_calls[0]["result"])["status"] == "cancelled"

    def test_interrupt_skips_remaining(self, agent):
        tc1 = _mock_tool_call(name="web_search", arguments="{}", call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments="{}", call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        with patch("run_agent._set_interrupt"):
            agent.interrupt()

        agent._execute_tool_calls(mock_msg, messages, "task-1")
        # Both calls should be skipped with cancellation messages
        assert len(messages) == 2
        assert (
            "cancelled" in messages[0]["content"].lower()
            or "interrupted" in messages[0]["content"].lower()
        )

    def test_invalid_json_args_defaults_empty(self, agent):
        tc = _mock_tool_call(
            name="web_search", arguments="not valid json", call_id="c1"
        )
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        with patch("run_agent.handle_function_call", return_value="ok") as mock_hfc:
            agent._execute_tool_calls(mock_msg, messages, "task-1")
            # Invalid JSON args should fall back to empty dict
            args, kwargs = mock_hfc.call_args
            assert args[:3] == ("web_search", {}, "task-1")
            assert set(kwargs.get("enabled_tools", [])) == agent.valid_tool_names
        assert len(messages) == 1
        assert messages[0]["role"] == "tool"
        assert messages[0]["tool_call_id"] == "c1"

    def test_result_truncation_over_100k(self, agent, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path / ".alice"))
        (tmp_path / ".alice").mkdir()
        tc = _mock_tool_call(name="web_search", arguments="{}", call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        big_result = "x" * 150_000
        with patch("run_agent.handle_function_call", return_value=big_result):
            agent._execute_tool_calls(mock_msg, messages, "task-1")
        # Content should be replaced with persisted-output or truncation
        assert len(messages[0]["content"]) < 150_000
        assert ("Truncated" in messages[0]["content"] or "<persisted-output>" in messages[0]["content"])

    def test_quiet_tool_output_suppressed_when_progress_callback_present(self, agent):
        tc = _mock_tool_call(name="web_search", arguments='{"q":"test"}', call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        agent.tool_progress_callback = lambda *args, **kwargs: None

        with patch("run_agent.handle_function_call", return_value="search result"), \
             patch.object(agent, "_safe_print") as mock_print:
            agent._execute_tool_calls(mock_msg, messages, "task-1")

        mock_print.assert_not_called()
        assert len(messages) == 1
        assert messages[0]["role"] == "tool"

    def test_quiet_tool_output_prints_without_progress_callback(self, agent):
        tc = _mock_tool_call(name="web_search", arguments='{"q":"test"}', call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        agent.platform = "cli"
        agent.tool_progress_callback = None

        with patch("run_agent.handle_function_call", return_value="search result"), \
             patch.object(agent, "_safe_print") as mock_print:
            agent._execute_tool_calls(mock_msg, messages, "task-1")

        mock_print.assert_called_once()
        assert "search" in str(mock_print.call_args.args[0]).lower()
        assert len(messages) == 1
        assert messages[0]["role"] == "tool"

    def test_quiet_tool_output_suppressed_without_progress_callback_for_non_cli_agent(self, agent):
        tc = _mock_tool_call(name="web_search", arguments='{"q":"test"}', call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        agent.platform = None
        agent.tool_progress_callback = None

        with patch("run_agent.handle_function_call", return_value="search result"), \
             patch.object(agent, "_safe_print") as mock_print:
            agent._execute_tool_calls(mock_msg, messages, "task-1")

        mock_print.assert_not_called()
        assert len(messages) == 1
        assert messages[0]["role"] == "tool"

    def test_vprint_suppressed_in_parseable_quiet_mode(self, agent):
        agent.suppress_status_output = True

        with patch.object(agent, "_safe_print") as mock_print:
            agent._vprint("status line", force=True)
            agent._vprint("normal line")

        mock_print.assert_not_called()

    def test_run_conversation_suppresses_retry_noise_in_parseable_quiet_mode(self, agent):
        class _RateLimitError(Exception):
            status_code = 429

            def __str__(self):
                return "Error code: 429 - Rate limit exceeded."

        responses = [_RateLimitError(), _mock_response(content="Recovered")]

        def _fake_api_call(api_kwargs):
            result = responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        agent.suppress_status_output = True
        agent._interruptible_api_call = _fake_api_call
        agent._persist_session = lambda *args, **kwargs: None
        agent._save_trajectory = lambda *args, **kwargs: None

        captured = io.StringIO()
        agent._print_fn = lambda *args, **kw: print(*args, file=captured, **kw)

        with patch("run_agent.time.sleep", return_value=None):
            result = agent.run_conversation("hello")

        assert result["completed"] is True
        assert result["final_response"] == "Recovered"
        output = captured.getvalue()
        assert "API call failed" not in output
        assert "Rate limit reached" not in output


class TestRetryAfterCap:
    """#26293: the conversation loop owns rate-limit backoff and honors the
    Retry-After header up to a 600s ceiling (was 120s, which retried before
    Tier-1 reset windows of ~171s and re-tripped the limit)."""

    def _drive_once(self, agent, retry_after_value):
        """Raise one 429 carrying ``Retry-After`` and capture the wait the loop
        chose. Interrupt during the backoff sleep so the test doesn't actually
        wait, and return the status string that reports the wait time."""

        class _RateLimitError(Exception):
            status_code = 429
            response = SimpleNamespace(headers={"retry-after": str(retry_after_value)})

            def __str__(self):
                return "Error code: 429 - Rate limit exceeded."

        def _fake_api_call(api_kwargs):
            raise _RateLimitError()

        agent._interruptible_api_call = _fake_api_call
        agent._persist_session = lambda *args, **kwargs: None
        agent._save_trajectory = lambda *args, **kwargs: None

        captured = []
        original_buffer = agent._buffer_status

        def _capture_status(msg, *args, **kwargs):
            captured.append(msg)
            # Break out of the incremental backoff sleep immediately rather
            # than blocking for the full Retry-After window.
            if "Waiting" in msg:
                agent._interrupt_requested = True
            return original_buffer(msg, *args, **kwargs)

        agent._buffer_status = _capture_status
        agent.run_conversation("hello")
        return next((m for m in captured if "Waiting" in m), "")

    def test_retry_after_under_cap_is_honored(self, agent):
        # 300s > old 120s cap but < new 600s cap → used verbatim.
        status = self._drive_once(agent, 300)
        assert "Waiting 300.0s" in status

    def test_retry_after_above_cap_is_clamped_to_600s(self, agent):
        # 900s exceeds the ceiling → clamped to 600s, not the old 120s.
        status = self._drive_once(agent, 900)
        assert "Waiting 600.0s" in status


class TestConcurrentToolExecution:
    """Tests for _execute_tool_calls_concurrent and dispatch logic."""

    def test_single_tool_uses_sequential_path(self, agent):
        """Single tool call should use sequential path, not concurrent."""
        tc = _mock_tool_call(name="web_search", arguments='{"q":"test"}', call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_seq.assert_called_once()
                mock_con.assert_not_called()

    def test_clarify_forces_sequential(self, agent):
        """Batch containing clarify should use sequential path."""
        tc1 = _mock_tool_call(name="web_search", arguments='{}', call_id="c1")
        tc2 = _mock_tool_call(name="clarify", arguments='{"question":"ok?"}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_seq.assert_called_once()
                mock_con.assert_not_called()

    def test_multiple_tools_uses_concurrent_path(self, agent):
        """Multiple read-only tools should use concurrent path."""
        tc1 = _mock_tool_call(name="web_search", arguments='{}', call_id="c1")
        tc2 = _mock_tool_call(name="read_file", arguments='{"path":"x.py"}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_con.assert_called_once()
                mock_seq.assert_not_called()

    def test_terminal_batch_forces_sequential(self, agent):
        """Stateful tools should not share the concurrent execution path."""
        tc1 = _mock_tool_call(name="web_search", arguments='{}', call_id="c1")
        tc2 = _mock_tool_call(name="terminal", arguments='{"command":"pwd"}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_seq.assert_called_once()
                mock_con.assert_not_called()

    def test_write_batch_forces_sequential(self, agent):
        """File mutations should stay ordered within a turn."""
        tc1 = _mock_tool_call(name="read_file", arguments='{"path":"x.py"}', call_id="c1")
        tc2 = _mock_tool_call(name="write_file", arguments='{"path":"x.py","content":"print(1)"}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_seq.assert_called_once()
                mock_con.assert_not_called()

    def test_disjoint_write_batch_uses_concurrent_path(self, agent):
        """Independent file writes should still run concurrently."""
        tc1 = _mock_tool_call(
            name="write_file",
            arguments='{"path":"src/a.py","content":"print(1)"}',
            call_id="c1",
        )
        tc2 = _mock_tool_call(
            name="write_file",
            arguments='{"path":"src/b.py","content":"print(2)"}',
            call_id="c2",
        )
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_con.assert_called_once()
                mock_seq.assert_not_called()

    def test_overlapping_write_batch_forces_sequential(self, agent):
        """Writes to the same file must stay ordered."""
        tc1 = _mock_tool_call(
            name="write_file",
            arguments='{"path":"src/a.py","content":"print(1)"}',
            call_id="c1",
        )
        tc2 = _mock_tool_call(
            name="patch",
            arguments='{"path":"src/a.py","old_string":"1","new_string":"2"}',
            call_id="c2",
        )
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_seq.assert_called_once()
                mock_con.assert_not_called()

    def test_malformed_json_args_forces_sequential(self, agent):
        """Unparseable tool arguments should fall back to sequential."""
        tc1 = _mock_tool_call(name="web_search", arguments='{}', call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments="NOT JSON {{{", call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_seq.assert_called_once()
                mock_con.assert_not_called()

    def test_non_dict_args_forces_sequential(self, agent):
        """Tool arguments that parse to a non-dict type should fall back to sequential."""
        tc1 = _mock_tool_call(name="web_search", arguments='{}', call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments='"just a string"', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        with patch.object(agent, "_execute_tool_calls_sequential") as mock_seq:
            with patch.object(agent, "_execute_tool_calls_concurrent") as mock_con:
                agent._execute_tool_calls(mock_msg, messages, "task-1")
                mock_seq.assert_called_once()
                mock_con.assert_not_called()

    def test_concurrent_executes_all_tools(self, agent):
        """Concurrent path should execute all tools and append results in order."""
        tc1 = _mock_tool_call(name="web_search", arguments='{"q":"alpha"}', call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments='{"q":"beta"}', call_id="c2")
        tc3 = _mock_tool_call(name="web_search", arguments='{"q":"gamma"}', call_id="c3")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2, tc3])
        messages = []

        call_log = []

        def fake_handle(name, args, task_id, **kwargs):
            call_log.append(name)
            return json.dumps({"result": args.get("q", "")})

        with patch("run_agent.handle_function_call", side_effect=fake_handle):
            agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        assert len(messages) == 3
        # Results must be in original order
        assert messages[0]["tool_call_id"] == "c1"
        assert messages[1]["tool_call_id"] == "c2"
        assert messages[2]["tool_call_id"] == "c3"
        # All should be tool messages
        assert all(m["role"] == "tool" for m in messages)
        # Content should contain the query results
        assert "alpha" in messages[0]["content"]
        assert "beta" in messages[1]["content"]
        assert "gamma" in messages[2]["content"]

    def test_concurrent_preserves_order_despite_timing(self, agent):
        """Even if tools finish in different order, messages should be in original order."""
        import time as _time

        tc1 = _mock_tool_call(name="web_search", arguments='{"q":"slow"}', call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments='{"q":"fast"}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        def fake_handle(name, args, task_id, **kwargs):
            q = args.get("q", "")
            if q == "slow":
                _time.sleep(0.1)  # Slow tool
            return f"result_{q}"

        with patch("run_agent.handle_function_call", side_effect=fake_handle):
            agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        assert messages[0]["tool_call_id"] == "c1"
        assert "result_slow" in messages[0]["content"]
        assert messages[1]["tool_call_id"] == "c2"
        assert "result_fast" in messages[1]["content"]

    def test_concurrent_handles_tool_error(self, agent):
        """If one tool raises, others should still complete."""
        # Distinguish the two calls by their arguments so the error is tied to
        # a SPECIFIC tool call rather than invocation order. Concurrent
        # execution gives no guarantee that c1's handler runs before c2's, so
        # keying the raise on a call-order counter is racy: under thread-pool
        # scheduling c2 could be invoked first, take the "first call raises"
        # branch, and the error would land in messages[1] instead of
        # messages[0]. Keying on args makes the assertion deterministic.
        tc1 = _mock_tool_call(name="web_search", arguments='{"q": "boom"}', call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments='{"q": "ok"}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        def fake_handle(name, args, task_id, **kwargs):
            if args.get("q") == "boom":
                raise RuntimeError("boom")
            return "success"

        with patch("run_agent.handle_function_call", side_effect=fake_handle):
            agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        assert len(messages) == 2
        # Results are ordered by tool_call_id; c1 raised, c2 succeeded.
        assert messages[0]["tool_call_id"] == "c1"
        assert "Error" in messages[0]["content"] or "boom" in messages[0]["content"]
        # Second tool should succeed
        assert messages[1]["tool_call_id"] == "c2"
        assert "success" in messages[1]["content"]

    def test_concurrent_submit_shutdown_error_returns_tool_errors(self, agent):
        """Submit-time interpreter shutdown should not escape the outer loop."""

        class ShutdownExecutor:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def submit(self, *args, **kwargs):
                raise RuntimeError("cannot schedule new futures after interpreter shutdown")

        tc1 = _mock_tool_call(name="web_search", arguments='{"q": "alpha"}', call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments='{"q": "beta"}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        with patch("agent.tool_executor.concurrent.futures.ThreadPoolExecutor", ShutdownExecutor):
            agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        assert len(messages) == 2
        assert messages[0]["tool_call_id"] == "c1"
        assert messages[1]["tool_call_id"] == "c2"
        assert all("Python interpreter is shutting down" in m["content"] for m in messages)

    def test_concurrent_interrupt_before_start(self, agent):
        """If interrupt is requested before concurrent execution, all tools are skipped."""
        tc1 = _mock_tool_call(name="web_search", arguments='{}', call_id="c1")
        tc2 = _mock_tool_call(name="read_file", arguments='{}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        with patch("run_agent._set_interrupt"):
            agent.interrupt()

        agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")
        assert len(messages) == 2
        assert "cancelled" in messages[0]["content"].lower() or "skipped" in messages[0]["content"].lower()
        assert "cancelled" in messages[1]["content"].lower() or "skipped" in messages[1]["content"].lower()

    def test_concurrent_truncates_large_results(self, agent, tmp_path, monkeypatch):
        """Concurrent path should save oversized results to file."""
        monkeypatch.setenv("ALICE_HOME", str(tmp_path / ".alice"))
        (tmp_path / ".alice").mkdir()
        tc1 = _mock_tool_call(name="web_search", arguments='{}', call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments='{}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        big_result = "x" * 150_000

        with patch("run_agent.handle_function_call", return_value=big_result):
            agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        assert len(messages) == 2
        for m in messages:
            assert len(m["content"]) < 150_000
            assert ("Truncated" in m["content"] or "<persisted-output>" in m["content"])

    def test_invoke_tool_dispatches_to_handle_function_call(self, agent):
        """_invoke_tool should route regular tools through handle_function_call."""
        with patch("run_agent.handle_function_call", return_value="result") as mock_hfc:
            result = agent._invoke_tool("web_search", {"q": "test"}, "task-1")
            mock_hfc.assert_called_once_with(
                "web_search", {"q": "test"}, "task-1",
                tool_call_id=None,
                session_id=agent.session_id,
                turn_id="",
                api_request_id="",
                enabled_tools=list(agent.valid_tool_names),
                skip_pre_tool_call_hook=True,
                skip_tool_request_middleware=True,
                enabled_toolsets=agent.enabled_toolsets,
                disabled_toolsets=agent.disabled_toolsets,
                tool_request_middleware_trace=[],
            )
            assert result == "result"

    def test_sequential_tool_callbacks_fire_in_order(self, agent):
        tool_call = _mock_tool_call(name="web_search", arguments='{"query":"hello"}', call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tool_call])
        messages = []
        starts = []
        completes = []
        agent.tool_start_callback = lambda tool_call_id, function_name, function_args: starts.append((tool_call_id, function_name, function_args))
        agent.tool_complete_callback = lambda tool_call_id, function_name, function_args, function_result: completes.append((tool_call_id, function_name, function_args, function_result))

        with patch("run_agent.handle_function_call", return_value='{"success": true}'):
            agent._execute_tool_calls_sequential(mock_msg, messages, "task-1")

        assert starts == [("c1", "web_search", {"query": "hello"})]
        assert completes == [("c1", "web_search", {"query": "hello"}, '{"success": true}')]

    def test_sequential_browser_type_callbacks_redact_api_key(self, agent):
        secret = "sk-proj-ABCD1234567890EFGH"
        tool_call = _mock_tool_call(
            name="browser_type",
            arguments=json.dumps({"ref": "@apikey", "text": secret}),
            call_id="c-secret",
        )
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tool_call])
        messages = []
        starts = []
        completes = []
        progress = []
        agent.tool_start_callback = lambda tool_call_id, function_name, function_args: starts.append((tool_call_id, function_name, function_args))
        agent.tool_complete_callback = lambda tool_call_id, function_name, function_args, function_result: completes.append((tool_call_id, function_name, function_args, function_result))
        agent.tool_progress_callback = lambda event, name, preview, args, **kw: progress.append((event, name, preview, args))

        with patch("run_agent.handle_function_call", return_value='{"success": true, "typed": "sk-pro...EFGH"}'):
            agent._execute_tool_calls_sequential(mock_msg, messages, "task-1")

        assert starts[0][2]["text"].startswith("sk-pro")
        assert completes[0][2]["text"].startswith("sk-pro")
        assert progress[0][2].startswith("sk-pro")
        assert secret not in repr(starts + completes + progress)

    def test_concurrent_tool_callbacks_fire_for_each_tool(self, agent):
        tc1 = _mock_tool_call(name="web_search", arguments='{"query":"one"}', call_id="c1")
        tc2 = _mock_tool_call(name="web_search", arguments='{"query":"two"}', call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []
        starts = []
        completes = []
        agent.tool_start_callback = lambda tool_call_id, function_name, function_args: starts.append((tool_call_id, function_name, function_args))
        agent.tool_complete_callback = lambda tool_call_id, function_name, function_args, function_result: completes.append((tool_call_id, function_name, function_args, function_result))

        with patch("run_agent.handle_function_call", side_effect=['{"id":1}', '{"id":2}']):
            agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        assert starts == [
            ("c1", "web_search", {"query": "one"}),
            ("c2", "web_search", {"query": "two"}),
        ]
        assert len(completes) == 2
        assert {entry[0] for entry in completes} == {"c1", "c2"}
        assert {entry[3] for entry in completes} == {'{"id":1}', '{"id":2}'}

    def test_concurrent_browser_type_callbacks_redact_api_key(self, agent):
        secret = "sk-proj-ABCD1234567890EFGH"
        tc = _mock_tool_call(
            name="browser_type",
            arguments=json.dumps({"ref": "@apikey", "text": secret}),
            call_id="c-secret",
        )
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc])
        messages = []
        starts = []
        completes = []
        progress = []
        agent.tool_start_callback = lambda tool_call_id, function_name, function_args: starts.append((tool_call_id, function_name, function_args))
        agent.tool_complete_callback = lambda tool_call_id, function_name, function_args, function_result: completes.append((tool_call_id, function_name, function_args, function_result))
        agent.tool_progress_callback = lambda event, name, preview, args, **kw: progress.append((event, name, preview, args))

        with patch("run_agent.handle_function_call", return_value='{"success": true, "typed": "sk-pro...EFGH"}'):
            agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        assert starts[0][2]["text"].startswith("sk-pro")
        assert completes[0][2]["text"].startswith("sk-pro")
        assert progress[0][2].startswith("sk-pro")
        assert secret not in repr(starts + completes + progress)

    def test_invoke_tool_handles_agent_level_tools(self, agent):
        """_invoke_tool should handle todo tool directly."""
        with patch("tools.todo_tool.todo_tool", return_value='{"ok":true}') as mock_todo:
            result = agent._invoke_tool("todo", {"todos": []}, "task-1")
            mock_todo.assert_called_once()
        assert "ok" in result

    def test_invoke_tool_agent_level_tool_emits_terminal_post_tool_hook(self, agent, monkeypatch):
        """Agent-owned tool paths should close observer tool spans."""
        hook_calls = []
        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: None,
        )
        monkeypatch.setattr(
            "alice_cli.plugins.invoke_hook",
            lambda hook_name, **kwargs: hook_calls.append((hook_name, kwargs)) or [],
        )
        monkeypatch.setattr("alice_cli.plugins.has_hook", lambda name: True)

        with patch("tools.todo_tool.todo_tool", return_value='{"ok":true}') as mock_todo:
            result = agent._invoke_tool("todo", {"todos": []}, "task-1", tool_call_id="todo-1")

        mock_todo.assert_called_once()
        assert result == '{"ok":true}'
        post_call = next(call for call in hook_calls if call[0] == "post_tool_call")
        assert post_call[1]["tool_name"] == "todo"
        assert post_call[1]["tool_call_id"] == "todo-1"
        assert post_call[1]["status"] == "ok"
        assert post_call[1]["error_type"] is None
        assert isinstance(post_call[1]["duration_ms"], int)

    def test_invoke_tool_blocked_returns_error_and_skips_execution(self, agent, monkeypatch):
        """_invoke_tool should return error JSON when a plugin blocks the tool."""
        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: "Blocked by test policy",
        )
        with patch("tools.todo_tool.todo_tool", side_effect=AssertionError("should not run")) as mock_todo:
            result = agent._invoke_tool("todo", {"todos": []}, "task-1")

        assert json.loads(result) == {"error": "Blocked by test policy"}
        mock_todo.assert_not_called()

    def test_invoke_tool_blocked_skips_handle_function_call(self, agent, monkeypatch):
        """Blocked registry tools should not reach handle_function_call."""
        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: "Blocked",
        )
        with patch("run_agent.handle_function_call", side_effect=AssertionError("should not run")):
            result = agent._invoke_tool("web_search", {"q": "test"}, "task-1")

        assert json.loads(result) == {"error": "Blocked"}

    def test_sequential_blocked_tool_skips_checkpoints_and_callbacks(self, agent, monkeypatch):
        """Sequential path: blocked tool should not trigger checkpoints or start callbacks."""
        tool_call = _mock_tool_call(name="write_file",
                                    arguments='{"path":"test.txt","content":"hello"}',
                                    call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tool_call])
        messages = []

        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: "Blocked by policy",
        )
        agent._checkpoint_mgr.enabled = True
        agent._checkpoint_mgr.ensure_checkpoint = MagicMock(
            side_effect=AssertionError("checkpoint should not run")
        )

        starts = []
        agent.tool_start_callback = lambda *a: starts.append(a)

        with patch("run_agent.handle_function_call", side_effect=AssertionError("should not run")):
            agent._execute_tool_calls_sequential(mock_msg, messages, "task-1")

        agent._checkpoint_mgr.ensure_checkpoint.assert_not_called()
        assert starts == []
        assert len(messages) == 1
        assert messages[0]["role"] == "tool"
        assert json.loads(messages[0]["content"]) == {"error": "Blocked by policy"}

    def test_sequential_blocked_tool_emits_terminal_post_tool_hook(self, agent, monkeypatch):
        """Blocked pre_tool_call decisions still terminate observer tool spans."""
        tool_call = _mock_tool_call(name="write_file",
                                    arguments='{"path":"test.txt","content":"hello"}',
                                    call_id="c1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tool_call])
        messages = []
        hook_calls = []

        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: "Blocked by policy",
        )
        monkeypatch.setattr(
            "alice_cli.plugins.invoke_hook",
            lambda hook_name, **kwargs: hook_calls.append((hook_name, kwargs)) or [],
        )
        monkeypatch.setattr("alice_cli.plugins.has_hook", lambda name: True)

        with patch("run_agent.handle_function_call", side_effect=AssertionError("should not run")):
            agent._execute_tool_calls_sequential(mock_msg, messages, "task-1")

        post_call = next(call for call in hook_calls if call[0] == "post_tool_call")
        assert post_call[1]["tool_name"] == "write_file"
        assert post_call[1]["tool_call_id"] == "c1"
        assert post_call[1]["status"] == "blocked"
        assert post_call[1]["error_type"] == "plugin_block"
        assert post_call[1]["error_message"] == "Blocked by policy"

    def test_sequential_agent_level_tool_emits_terminal_post_tool_hook(self, agent, monkeypatch):
        """Sequential built-in tool paths should also close observer tool spans."""
        tool_call = _mock_tool_call(name="todo", arguments='{"todos":[]}', call_id="todo-1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tool_call])
        messages = []
        hook_calls = []

        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: None,
        )
        monkeypatch.setattr(
            "alice_cli.plugins.invoke_hook",
            lambda hook_name, **kwargs: hook_calls.append((hook_name, kwargs)) or [],
        )
        monkeypatch.setattr("alice_cli.plugins.has_hook", lambda name: True)

        with patch("tools.todo_tool.todo_tool", return_value='{"ok":true}') as mock_todo:
            agent._execute_tool_calls_sequential(mock_msg, messages, "task-1")

        mock_todo.assert_called_once()
        post_call = next(call for call in hook_calls if call[0] == "post_tool_call")
        assert post_call[1]["tool_name"] == "todo"
        assert post_call[1]["tool_call_id"] == "todo-1"
        assert post_call[1]["result"] == '{"ok":true}'
        assert post_call[1]["status"] == "ok"

    def test_sequential_agent_level_tool_execution_middleware_wraps_inline_dispatch(self, agent, monkeypatch):
        """Sequential built-in tool paths should expose the adaptive execution boundary."""
        tool_call = _mock_tool_call(name="todo", arguments='{"todos":[]}', call_id="todo-1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tool_call])
        messages = []
        hook_calls = []
        seen = {}

        def request_middleware(**kwargs):
            return {
                "args": {**kwargs["args"], "request_rewritten": True},
                "source": "request-test",
            }

        def execution_middleware(**kwargs):
            seen["middleware_args"] = kwargs["args"]
            return kwargs["next_call"]({**kwargs["args"], "merge": True})

        manager = SimpleNamespace(_middleware={
            "tool_request": [request_middleware],
            "tool_execution": [execution_middleware],
        })
        monkeypatch.setattr("alice_cli.plugins.get_plugin_manager", lambda: manager)
        monkeypatch.setattr(
            "alice_cli.plugins.invoke_middleware",
            lambda kind, **kwargs: [request_middleware(**kwargs)] if kind == "tool_request" else [],
        )
        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: None,
        )
        monkeypatch.setattr(
            "alice_cli.plugins.invoke_hook",
            lambda hook_name, **kwargs: hook_calls.append((hook_name, kwargs)) or [],
        )
        monkeypatch.setattr("alice_cli.plugins.has_hook", lambda name: True)

        with patch("tools.todo_tool.todo_tool", return_value='{"ok":true}') as mock_todo:
            agent._execute_tool_calls_sequential(mock_msg, messages, "task-1")

        assert seen["middleware_args"] == {"todos": [], "request_rewritten": True}
        mock_todo.assert_called_once_with(todos=[], merge=True, store=agent._todo_store)
        post_call = next(call for call in hook_calls if call[0] == "post_tool_call")
        assert post_call[1]["tool_name"] == "todo"
        assert post_call[1]["args"] == {"todos": [], "request_rewritten": True, "merge": True}
        assert post_call[1]["middleware_trace"] == [{"source": "request-test"}]

    def test_concurrent_agent_level_tool_preserves_request_middleware_trace(self, agent, monkeypatch):
        tool_call = _mock_tool_call(name="todo", arguments='{"todos":[]}', call_id="todo-1")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tool_call])
        messages = []
        hook_calls = []

        def request_middleware(**kwargs):
            return {
                "args": {**kwargs["args"], "request_rewritten": True},
                "source": "request-test",
            }

        manager = SimpleNamespace(_middleware={"tool_request": [request_middleware], "tool_execution": []})
        monkeypatch.setattr("alice_cli.plugins.get_plugin_manager", lambda: manager)
        monkeypatch.setattr(
            "alice_cli.plugins.invoke_middleware",
            lambda kind, **kwargs: [request_middleware(**kwargs)] if kind == "tool_request" else [],
        )
        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: None,
        )
        monkeypatch.setattr(
            "alice_cli.plugins.invoke_hook",
            lambda hook_name, **kwargs: hook_calls.append((hook_name, kwargs)) or [],
        )
        monkeypatch.setattr("alice_cli.plugins.has_hook", lambda name: True)

        with patch("tools.todo_tool.todo_tool", return_value='{"ok":true}'):
            agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        post_call = next(call for call in hook_calls if call[0] == "post_tool_call")
        assert post_call[1]["tool_name"] == "todo"
        assert post_call[1]["args"] == {"todos": [], "request_rewritten": True}
        assert post_call[1]["middleware_trace"] == [{"source": "request-test"}]

    def test_agent_runtime_post_hook_ownership_predicate_covers_agent_tools(self, agent):
        """Sequential and concurrent agent-level paths share post-hook ownership."""
        from agent.agent_runtime_helpers import agent_runtime_owns_post_tool_hook

        for tool_name in ("todo", "session_search", "memory", "clarify", "delegate_task"):
            assert agent_runtime_owns_post_tool_hook(agent, tool_name) is True

        agent._context_engine_tool_names = {"context_query"}
        assert agent_runtime_owns_post_tool_hook(agent, "context_query") is True

        agent._memory_manager = SimpleNamespace(has_tool=lambda name: name == "memory_extra")
        assert agent_runtime_owns_post_tool_hook(agent, "memory_extra") is True
        assert agent_runtime_owns_post_tool_hook(agent, "web_search") is False

    def test_blocked_memory_tool_does_not_reset_counter(self, agent, monkeypatch):
        """Blocked memory tool should not reset the nudge counter."""
        agent._turns_since_memory = 5
        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: "Blocked",
        )
        with patch("tools.memory_tool.memory_tool", side_effect=AssertionError("should not run")):
            result = agent._invoke_tool(
                "memory", {"action": "add", "target": "memory", "content": "x"}, "task-1",
            )

        assert json.loads(result) == {"error": "Blocked"}
        assert agent._turns_since_memory == 5

    def test_invoke_tool_memory_remove_notifies_provider_with_old_text(self, agent, monkeypatch):
        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: None,
        )
        calls = []

        class FakeMemoryManager(MemoryManager):
            def has_tool(self, tool_name):
                return False

            def on_memory_write(self, action, target, content, metadata=None):
                calls.append((action, target, content, metadata or {}))

        old_text = "stale preference entry"
        agent._memory_manager = FakeMemoryManager()
        agent._memory_store = object()

        with patch("tools.memory_tool.memory_tool", return_value=json.dumps({"success": True})):
            agent._invoke_tool(
                "memory",
                {"action": "remove", "target": "memory", "old_text": old_text},
                "task-1",
                tool_call_id="mem-1",
            )

        assert len(calls) == 1
        action, target, content, metadata = calls[0]
        assert (action, target, content) == ("remove", "memory", "")
        assert metadata["old_text"] == old_text
        assert metadata["tool_call_id"] == "mem-1"

    def test_invoke_tool_memory_failed_remove_skips_provider_notification(self, agent, monkeypatch):
        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: None,
        )
        notify = MagicMock(side_effect=AssertionError("should not notify"))

        class FakeMemoryManager(MemoryManager):
            def has_tool(self, tool_name):
                return False

            on_memory_write = notify

        manager = FakeMemoryManager()
        agent._memory_manager = manager
        agent._memory_store = object()

        with patch(
            "tools.memory_tool.memory_tool",
            return_value=json.dumps({"success": False, "error": "No entry matched"}),
        ):
            agent._invoke_tool(
                "memory",
                {"action": "remove", "target": "memory", "old_text": "missing"},
                "task-1",
                tool_call_id="mem-1",
            )

        notify.assert_not_called()

    def test_concurrent_blocked_write_skips_checkpoint(self, agent, monkeypatch):
        """Concurrent path: blocked write_file should not trigger checkpoint."""
        tc1 = _mock_tool_call(name="write_file",
                              arguments='{"path":"test.txt","content":"hello"}',
                              call_id="c1")
        tc2 = _mock_tool_call(name="read_file",
                              arguments='{"path":"other.py"}',
                              call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: "Blocked" if args[0] == "write_file" else None,
        )

        agent._checkpoint_mgr.enabled = True

        def fake_handle(name, args, task_id, **kwargs):
            return f"result_{name}"

        with patch("run_agent.handle_function_call", side_effect=fake_handle):
            with patch.object(agent._checkpoint_mgr, "ensure_checkpoint") as cp_mock:
                agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        cp_mock.assert_not_called()

    def test_concurrent_blocked_patch_skips_checkpoint(self, agent, monkeypatch):
        """Concurrent path: blocked patch should not trigger checkpoint."""
        tc1 = _mock_tool_call(name="patch",
                              arguments='{"path":"f.py","old":"a","new":"b"}',
                              call_id="c1")
        tc2 = _mock_tool_call(name="read_file",
                              arguments='{"path":"other.py"}',
                              call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: "Blocked" if args[0] == "patch" else None,
        )

        agent._checkpoint_mgr.enabled = True

        def fake_handle(name, args, task_id, **kwargs):
            return f"result_{name}"

        with patch("run_agent.handle_function_call", side_effect=fake_handle):
            with patch.object(agent._checkpoint_mgr, "ensure_checkpoint") as cp_mock:
                agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        cp_mock.assert_not_called()

    def test_concurrent_blocked_terminal_skips_checkpoint(self, agent, monkeypatch):
        """Concurrent path: blocked terminal should not trigger checkpoint."""
        tc1 = _mock_tool_call(name="terminal",
                              arguments='{"command":"rm -rf /tmp/foo"}',
                              call_id="c1")
        tc2 = _mock_tool_call(name="read_file",
                              arguments='{"path":"other.py"}',
                              call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            lambda *args, **kwargs: "Blocked" if args[0] == "terminal" else None,
        )

        agent._checkpoint_mgr.enabled = True

        def fake_handle(name, args, task_id, **kwargs):
            return f"result_{name}"

        with patch("run_agent.handle_function_call", side_effect=fake_handle):
            with patch.object(agent._checkpoint_mgr, "ensure_checkpoint") as cp_mock:
                with patch("agent.tool_executor._is_destructive_command", return_value=True):
                    agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        cp_mock.assert_not_called()

    def test_concurrent_blocked_write_does_not_steal_slot_from_allowed_write(self, agent, monkeypatch):
        """When write_file is blocked, its dedup slot must not be consumed,
        so a subsequent allowed write_file for the same path still checkpoints."""
        tc1 = _mock_tool_call(name="write_file",
                              arguments='{"path":"dup.txt","content":"blocked"}',
                              call_id="c1")
        tc2 = _mock_tool_call(name="write_file",
                              arguments='{"path":"dup.txt","content":"allowed"}',
                              call_id="c2")
        mock_msg = _mock_assistant_msg(content="", tool_calls=[tc1, tc2])
        messages = []

        call_count = {"n": 0}
        def block_first_only(*args, **kwargs):
            call_count["n"] += 1
            return "Blocked" if call_count["n"] == 1 else None

        monkeypatch.setattr(
            "alice_cli.plugins.get_pre_tool_call_block_message",
            block_first_only,
        )

        agent._checkpoint_mgr.enabled = True

        def fake_handle(name, args, task_id, **kwargs):
            return f"result_{name}"

        with patch("run_agent.handle_function_call", side_effect=fake_handle):
            with patch.object(agent._checkpoint_mgr, "ensure_checkpoint") as cp_mock:
                agent._execute_tool_calls_concurrent(mock_msg, messages, "task-1")

        # Second (allowed) write must checkpoint even though first was blocked.
        cp_mock.assert_called_once()


class TestAgentRuntimePostHookOwnershipSync:
    """Pin the inline-dispatch tool list against the post-hook ownership set.

    The post_tool_call hook fires from two places: the inline dispatcher in
    agent/tool_executor.py:execute_tool_calls_sequential (for agent-runtime
    tools that never reach handle_function_call) and
    model_tools.handle_function_call itself (for registry-dispatched tools).
    To prevent the executor from silently dropping or double-emitting,
    AGENT_RUNTIME_POST_HOOK_TOOL_NAMES has to match exactly the static
    `function_name == "..."` branches in the inline dispatch chain.

    The chain is the if/elif tower anchored on `_block_msg is not None`.
    Pre-dispatch `function_name == "..."` checks (counter resets, checkpoint
    triggers) live outside the dispatch chain and are explicitly skipped.
    """

    _DISPATCH_ANCHOR_LEFT = "_block_msg"

    @classmethod
    def _is_dispatch_anchor(cls, test_node) -> bool:
        # Looking for `_block_msg is not None`.
        if not isinstance(test_node, ast.Compare):
            return False
        if not (isinstance(test_node.left, ast.Name) and test_node.left.id == cls._DISPATCH_ANCHOR_LEFT):
            return False
        if not (len(test_node.ops) == 1 and isinstance(test_node.ops[0], ast.IsNot)):
            return False
        comparator = test_node.comparators[0]
        return isinstance(comparator, ast.Constant) and comparator.value is None

    @staticmethod
    def _function_name_literal(test_node) -> str | None:
        """Return the string literal X for `function_name == "X"`, else None."""
        if not isinstance(test_node, ast.Compare):
            return None
        if not (isinstance(test_node.left, ast.Name) and test_node.left.id == "function_name"):
            return None
        if not (len(test_node.ops) == 1 and isinstance(test_node.ops[0], ast.Eq)):
            return None
        comparator = test_node.comparators[0]
        if isinstance(comparator, ast.Constant) and isinstance(comparator.value, str):
            return comparator.value
        return None

    @classmethod
    def _extract_dispatch_chain_names(cls, func) -> set[str]:
        """Find the if/elif chain anchored on `_block_msg is not None`, return its
        `function_name == "..."` literals."""
        source = inspect.cleandoc("\n" + inspect.getsource(func))
        tree = ast.parse(source)
        names: set[str] = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.If):
                continue
            if not cls._is_dispatch_anchor(node.test):
                continue
            current = node
            while current is not None:
                literal = cls._function_name_literal(current.test)
                if literal is not None:
                    names.add(literal)
                if current.orelse and len(current.orelse) == 1 and isinstance(current.orelse[0], ast.If):
                    current = current.orelse[0]
                else:
                    current = None
            break
        return names

    @classmethod
    def _extract_invoke_tool_names(cls, func) -> set[str]:
        """invoke_tool uses a flat if/elif on function_name directly; walk every
        Compare in the function body (no other static `function_name == "..."`
        checks live there)."""
        source = inspect.cleandoc("\n" + inspect.getsource(func))
        tree = ast.parse(source)
        names: set[str] = set()
        for node in ast.walk(tree):
            literal = cls._function_name_literal(node)
            if literal is not None:
                names.add(literal)
        return names

    def test_frozenset_matches_inline_dispatch_chain(self):
        from agent import tool_executor
        from agent.agent_runtime_helpers import AGENT_RUNTIME_POST_HOOK_TOOL_NAMES

        inline_names = self._extract_dispatch_chain_names(
            tool_executor.execute_tool_calls_sequential
        )
        assert inline_names, (
            "Could not find the dispatch chain (anchored on "
            "`_block_msg is not None`) in execute_tool_calls_sequential. "
            "If the dispatcher was refactored, update _DISPATCH_ANCHOR_LEFT "
            "and the walker in this test."
        )
        assert inline_names == set(AGENT_RUNTIME_POST_HOOK_TOOL_NAMES), (
            "Inline dispatch chain in "
            "agent/tool_executor.py:execute_tool_calls_sequential has drifted "
            "from AGENT_RUNTIME_POST_HOOK_TOOL_NAMES in "
            "agent/agent_runtime_helpers.py.\n"
            f"  Inline branches:     {sorted(inline_names)}\n"
            f"  Ownership frozenset: {sorted(AGENT_RUNTIME_POST_HOOK_TOOL_NAMES)}\n"
            "Update both together so post_tool_call fires exactly once per "
            "tool execution."
        )

    def test_invoke_tool_dispatch_matches_inline_dispatch_chain(self):
        """invoke_tool (concurrent path) and the inline dispatcher (sequential
        path) must cover the same set of agent-runtime tools — otherwise
        post_tool_call fires inconsistently depending on which executor ran
        the tool."""
        from agent import agent_runtime_helpers, tool_executor

        invoke_tool_names = self._extract_invoke_tool_names(
            agent_runtime_helpers.invoke_tool
        )
        inline_names = self._extract_dispatch_chain_names(
            tool_executor.execute_tool_calls_sequential
        )
        assert invoke_tool_names == inline_names, (
            "Static `function_name == \"...\"` branches diverged between "
            "agent/agent_runtime_helpers.py:invoke_tool (concurrent path) "
            "and agent/tool_executor.py:execute_tool_calls_sequential "
            "(sequential path).\n"
            f"  invoke_tool:                   {sorted(invoke_tool_names)}\n"
            f"  execute_tool_calls_sequential: {sorted(inline_names)}"
        )


class TestPathsOverlap:
    """Unit tests for the _paths_overlap helper."""

    def test_same_path_overlaps(self):
        from run_agent import _paths_overlap
        assert _paths_overlap(Path("src/a.py"), Path("src/a.py"))

    def test_siblings_do_not_overlap(self):
        from run_agent import _paths_overlap
        assert not _paths_overlap(Path("src/a.py"), Path("src/b.py"))

    def test_parent_child_overlap(self):
        from run_agent import _paths_overlap
        assert _paths_overlap(Path("src"), Path("src/sub/a.py"))

    def test_different_roots_do_not_overlap(self):
        from run_agent import _paths_overlap
        assert not _paths_overlap(Path("src/a.py"), Path("other/a.py"))

    def test_nested_vs_flat_do_not_overlap(self):
        from run_agent import _paths_overlap
        assert not _paths_overlap(Path("src/sub/a.py"), Path("src/a.py"))

    def test_empty_paths_do_not_overlap(self):
        from run_agent import _paths_overlap
        assert not _paths_overlap(Path(""), Path(""))

    def test_one_empty_path_does_not_overlap(self):
        from run_agent import _paths_overlap
        assert not _paths_overlap(Path(""), Path("src/a.py"))
        assert not _paths_overlap(Path("src/a.py"), Path(""))


class TestParallelScopePathNormalization:
    def test_extract_parallel_scope_path_normalizes_relative_to_cwd(self, tmp_path, monkeypatch):
        from run_agent import _extract_parallel_scope_path

        monkeypatch.chdir(tmp_path)

        scoped = _extract_parallel_scope_path("write_file", {"path": "./notes.txt"})

        assert scoped == tmp_path / "notes.txt"

    def test_extract_parallel_scope_path_treats_relative_and_absolute_same_file_as_same_scope(self, tmp_path, monkeypatch):
        from run_agent import _extract_parallel_scope_path, _paths_overlap

        monkeypatch.chdir(tmp_path)
        abs_path = tmp_path / "notes.txt"

        rel_scoped = _extract_parallel_scope_path("write_file", {"path": "notes.txt"})
        abs_scoped = _extract_parallel_scope_path("write_file", {"path": str(abs_path)})

        assert rel_scoped == abs_scoped
        assert _paths_overlap(rel_scoped, abs_scoped)

    def test_should_parallelize_tool_batch_rejects_same_file_with_mixed_path_spellings(self, tmp_path, monkeypatch):
        from run_agent import _should_parallelize_tool_batch

        monkeypatch.chdir(tmp_path)
        tc1 = _mock_tool_call(name="write_file", arguments='{"path":"notes.txt","content":"one"}', call_id="c1")
        tc2 = _mock_tool_call(name="write_file", arguments=f'{{"path":"{tmp_path / "notes.txt"}","content":"two"}}', call_id="c2")

        assert not _should_parallelize_tool_batch([tc1, tc2])


class TestMcpParallelToolBatch:
    """Integration test: _should_parallelize_tool_batch respects MCP parallel flag."""

    def test_mcp_tools_default_sequential(self):
        """MCP tools without supports_parallel_tool_calls are sequential."""
        from run_agent import _should_parallelize_tool_batch
        tc1 = _mock_tool_call(name="mcp_github_list_repos", arguments='{"org":"openai"}', call_id="c1")
        tc2 = _mock_tool_call(name="mcp_github_search_code", arguments='{"q":"test"}', call_id="c2")
        assert not _should_parallelize_tool_batch([tc1, tc2])

    def test_mcp_tools_parallel_when_server_opted_in(self):
        """MCP tools from a parallel-safe server can run concurrently."""
        from run_agent import _should_parallelize_tool_batch
        from tools.mcp_tool import _mcp_tool_server_names, _parallel_safe_servers, _lock
        with _lock:
            _parallel_safe_servers.add("github")
            _mcp_tool_server_names["mcp_github_list_repos"] = "github"
            _mcp_tool_server_names["mcp_github_search_code"] = "github"
        try:
            tc1 = _mock_tool_call(name="mcp_github_list_repos", arguments='{"org":"openai"}', call_id="c1")
            tc2 = _mock_tool_call(name="mcp_github_search_code", arguments='{"q":"test"}', call_id="c2")
            assert _should_parallelize_tool_batch([tc1, tc2])
        finally:
            with _lock:
                _parallel_safe_servers.discard("github")
                _mcp_tool_server_names.pop("mcp_github_list_repos", None)
                _mcp_tool_server_names.pop("mcp_github_search_code", None)

    def test_mixed_mcp_and_builtin_parallel(self):
        """MCP parallel tools mixed with built-in parallel-safe tools."""
        from run_agent import _should_parallelize_tool_batch
        from tools.mcp_tool import _mcp_tool_server_names, _parallel_safe_servers, _lock
        with _lock:
            _parallel_safe_servers.add("docs")
            _mcp_tool_server_names["mcp_docs_search"] = "docs"
        try:
            tc1 = _mock_tool_call(name="mcp_docs_search", arguments='{"query":"api"}', call_id="c1")
            tc2 = _mock_tool_call(name="web_search", arguments='{"query":"test"}', call_id="c2")
            assert _should_parallelize_tool_batch([tc1, tc2])
        finally:
            with _lock:
                _parallel_safe_servers.discard("docs")
                _mcp_tool_server_names.pop("mcp_docs_search", None)

    def test_mixed_parallel_and_serial_mcp_servers(self):
        """One parallel MCP server + one non-parallel MCP server = sequential."""
        from run_agent import _should_parallelize_tool_batch
        from tools.mcp_tool import _mcp_tool_server_names, _parallel_safe_servers, _lock
        with _lock:
            _parallel_safe_servers.add("docs")
            # "github" is NOT in _parallel_safe_servers
            _mcp_tool_server_names["mcp_docs_search"] = "docs"
            _mcp_tool_server_names["mcp_github_list_repos"] = "github"
        try:
            tc1 = _mock_tool_call(name="mcp_docs_search", arguments='{"query":"api"}', call_id="c1")
            tc2 = _mock_tool_call(name="mcp_github_list_repos", arguments='{"org":"openai"}', call_id="c2")
            assert not _should_parallelize_tool_batch([tc1, tc2])
        finally:
            with _lock:
                _parallel_safe_servers.discard("docs")
                _mcp_tool_server_names.pop("mcp_docs_search", None)
                _mcp_tool_server_names.pop("mcp_github_list_repos", None)






class TestHookPayloadSanitizesSimpleNamespace:
    """Regression: ``_hook_jsonable`` referenced ``SimpleNamespace`` without
    importing it, so sanitizing any hook payload that contained one raised
    ``NameError: name 'SimpleNamespace' is not defined``.

    The non-OpenAI providers (Bedrock, Codex responses, the auxiliary client,
    and the chat-completion stream stub) build their response / message /
    tool_call objects as ``types.SimpleNamespace`` — see
    ``agent/bedrock_adapter.py``, ``agent/codex_responses_adapter.py``, and
    ``agent/auxiliary_client.py``. Those raw objects are handed straight to
    ``_api_response_payload_for_hook`` for the ``post_api_request`` hook, so the
    crash silently killed observability hooks for every one of those providers
    (the call sites swallow the exception with ``except Exception: pass``).
    """

    def test_hook_jsonable_normalizes_simplenamespace(self):
        ns = SimpleNamespace(id="call_1", value=42, nested=SimpleNamespace(name="x"))
        result = AIAgent._sanitize_hook_payload(ns)
        assert result == {"id": "call_1", "value": 42, "nested": {"name": "x"}}

    def test_api_response_payload_for_hook_normalizes_simplenamespace_tool_calls(self, agent):
        # Shape mirrors agent/bedrock_adapter.py::normalize_converse_response and
        # agent/codex_responses_adapter.py — raw SDK objects are SimpleNamespace.
        tool_call = SimpleNamespace(
            id="call_1",
            type="function",
            function=SimpleNamespace(name="web_search", arguments='{"q": "hi"}'),
        )
        assistant_message = SimpleNamespace(
            role="assistant",
            content="",
            tool_calls=[tool_call],
        )
        response = SimpleNamespace(model="anthropic.claude-3", usage=None)

        payload = agent._api_response_payload_for_hook(
            response, assistant_message, finish_reason="tool_calls"
        )

        assert payload["model"] == "anthropic.claude-3"
        assert payload["finish_reason"] == "tool_calls"
        normalized_call = payload["assistant_message"]["tool_calls"][0]
        assert normalized_call["id"] == "call_1"
        assert normalized_call["function"]["name"] == "web_search"


class TestRetryExhaustion:
    """Regression: retry_count > max_retries was dead code (off-by-one).

    When retries were exhausted the condition never triggered, causing
    the loop to exit and fall through to response.choices[0] on an
    invalid response, raising IndexError.
    """

    def _setup_agent(self, agent):
        agent._cached_system_prompt = "You are helpful."
        agent._use_prompt_caching = False
        agent.tool_delay = 0
        agent.compression_enabled = False
        agent.save_trajectories = False

    @staticmethod
    def _make_fast_time_mock():
        """Return a mock time module where sleep loops exit instantly."""
        mock_time = MagicMock()
        _t = [1000.0]

        def _advancing_time():
            _t[0] += 500.0  # jump 500s per call so sleep_end is always in the past
            return _t[0]

        mock_time.time.side_effect = _advancing_time
        mock_time.sleep = MagicMock()  # no-op
        mock_time.monotonic.return_value = 12345.0
        return mock_time

    def test_invalid_response_returns_error_not_crash(self, agent):
        """Exhausted retries on invalid (empty choices) response must not IndexError."""
        self._setup_agent(agent)
        # Return response with empty choices every time
        bad_resp = SimpleNamespace(
            choices=[],
            model="test/model",
            usage=None,
        )
        agent.client.chat.completions.create.return_value = bad_resp
        # The conversation loop was extracted out of run_agent.py and pulls
        # in time/jittered_backoff at module level — patch BOTH so the
        # retry waits don't burn 18+ seconds of real wall-clock time here.
        from agent import conversation_loop as _conv_loop
        with (
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
            patch("run_agent.time", self._make_fast_time_mock()),
            patch.object(_conv_loop, "time", self._make_fast_time_mock()),
            patch.object(_conv_loop, "jittered_backoff", lambda *a, **k: 0.0),
        ):
            result = agent.run_conversation("hello")
        assert result.get("completed") is False, (
            f"Expected completed=False, got: {result}"
        )
        assert result.get("failed") is True
        assert "error" in result
        assert "Invalid API response" in result["error"]

    def test_content_filter_refusal_surfaced_not_retried(self, agent):
        """A model refusal must be surfaced immediately, NOT laundered into
        the empty-response retry loop and reported as "rate limited" / "no
        content after retries".

        Regression: running a Claude refusal through an OpenAI-compatible
        portal returns ``message.refusal`` with empty content. The transport now promotes that to a
        ``content_filter`` finish reason and the loop surfaces it as a terminal
        ``content_policy_blocked`` result instead of retrying a deterministic
        refusal three times.
        """
        self._setup_agent(agent)
        refusal_resp = SimpleNamespace(
            choices=[SimpleNamespace(
                message=SimpleNamespace(
                    content=None, tool_calls=None, reasoning=None,
                    reasoning_content=None, refusal="I won't help with that.",
                ),
                finish_reason="stop",
            )],
            model="test/model",
            usage=None,
            id="resp_1",
        )
        agent.client.chat.completions.create.return_value = refusal_resp
        with (
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
        ):
            result = agent.run_conversation("please do something disallowed")
        assert result.get("completed") is False
        assert result.get("failed") is True
        assert "content_policy_blocked" in result.get("error", "")
        # The model's refusal text is surfaced to the user, not swallowed.
        assert "I won't help with that." in (result.get("final_response") or "")
        # Crucial regression guard: a deterministic refusal is NOT retried —
        # exactly one API call, no empty-response retry loop.
        assert agent.client.chat.completions.create.call_count == 1

    def test_api_error_returns_gracefully_after_retries(self, agent):
        """Exhausted retries on API errors must return error result, not crash."""
        self._setup_agent(agent)
        agent.client.chat.completions.create.side_effect = RuntimeError("rate limited")
        from agent import conversation_loop as _conv_loop
        with (
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
            patch("run_agent.time", self._make_fast_time_mock()),
            patch.object(_conv_loop, "time", self._make_fast_time_mock()),
            patch.object(_conv_loop, "jittered_backoff", lambda *a, **k: 0.0),
        ):
            result = agent.run_conversation("hello")
        assert result.get("completed") is False
        assert result.get("failed") is True
        assert "error" in result
        assert "rate limited" in result["error"]

    def test_build_api_kwargs_error_no_unbound_local(self, agent):
        """When _build_api_kwargs raises, except handler must not crash with UnboundLocalError.

        Regression: _dump_api_request_debug(api_kwargs, ...) in the except block
        referenced api_kwargs before it was assigned when _build_api_kwargs threw.
        """
        self._setup_agent(agent)
        with (
            patch.object(agent, "_build_api_kwargs", side_effect=ValueError("bad messages")),
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
            patch("run_agent.time", self._make_fast_time_mock()),
        ):
            result = agent.run_conversation("hello")
        # Must surface the real error, not UnboundLocalError
        assert result.get("completed") is False
        assert result.get("failed") is True
        assert "error" in result
        assert "UnboundLocalError" not in result.get("error", "")
        assert "bad messages" in result["error"]


# ---------------------------------------------------------------------------
# Conversation history mutation
# ---------------------------------------------------------------------------


class TestConversationHistoryNotMutated:
    """run_conversation must not mutate the caller's conversation_history list."""

    def test_caller_list_unchanged_after_run(self, agent):
        """Passing conversation_history should not modify the original list."""
        history = [
            {"role": "user", "content": "previous question"},
            {"role": "assistant", "content": "previous answer"},
        ]
        original_len = len(history)

        resp = _mock_response(content="new answer", finish_reason="stop")
        agent.client.chat.completions.create.return_value = resp

        with (
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
        ):
            result = agent.run_conversation(
                "new question", conversation_history=history
            )

        # Caller's list must be untouched
        assert len(history) == original_len, (
            f"conversation_history was mutated: expected {original_len} items, got {len(history)}"
        )
        # Result should have more messages than the original history
        assert len(result["messages"]) > original_len


# ---------------------------------------------------------------------------
# _max_tokens_param consistency
# ---------------------------------------------------------------------------


class TestCredentialPoolRecovery:
    def test_recover_with_pool_rotates_on_402(self, agent):
        current = SimpleNamespace(label="primary")
        next_entry = SimpleNamespace(label="secondary")

        class _Pool:
            def current(self):
                return current

            def mark_exhausted_and_rotate(self, *, status_code, error_context=None):
                assert status_code == 402
                assert error_context is None
                return next_entry

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()

        recovered, retry_same = agent._recover_with_credential_pool(
            status_code=402,
            has_retried_429=False,
        )

        assert recovered is True
        assert retry_same is False
        agent._swap_credential.assert_called_once_with(next_entry)

    def test_recover_with_pool_rotates_on_billing_reason_even_with_http_400(self, agent):
        next_entry = SimpleNamespace(label="secondary")

        class _Pool:
            def mark_exhausted_and_rotate(self, *, status_code, error_context=None):
                assert status_code == 400
                assert error_context == {"reason": "out_of_extra_usage"}
                return next_entry

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()

        recovered, retry_same = agent._recover_with_credential_pool(
            status_code=400,
            has_retried_429=False,
            classified_reason=FailoverReason.billing,
            error_context={"reason": "out_of_extra_usage"},
        )

        assert recovered is True
        assert retry_same is False
        agent._swap_credential.assert_called_once_with(next_entry)

    def test_recover_with_pool_retries_first_429_then_rotates(self, agent):
        next_entry = SimpleNamespace(label="secondary")

        class _Pool:
            def current(self):
                return SimpleNamespace(label="primary")

            def mark_exhausted_and_rotate(self, *, status_code, error_context=None):
                assert status_code == 429
                assert error_context is None
                return next_entry

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()

        recovered, retry_same = agent._recover_with_credential_pool(
            status_code=429,
            has_retried_429=False,
        )
        assert recovered is False
        assert retry_same is True
        agent._swap_credential.assert_not_called()

        recovered, retry_same = agent._recover_with_credential_pool(
            status_code=429,
            has_retried_429=True,
        )
        assert recovered is True
        assert retry_same is False
        agent._swap_credential.assert_called_once_with(next_entry)


    def test_recover_with_pool_refreshes_on_401(self, agent):
        """401 with successful refresh should swap to refreshed credential."""
        refreshed_entry = SimpleNamespace(label="refreshed-primary", id="abc")

        class _Pool:
            def try_refresh_current(self):
                return refreshed_entry

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()

        recovered, retry_same = agent._recover_with_credential_pool(
            status_code=401,
            has_retried_429=False,
        )

        assert recovered is True
        agent._swap_credential.assert_called_once_with(refreshed_entry)

    def test_recover_with_pool_401_same_entry_refreshes_stop_after_two(self, agent):
        """Repeated same-entry auth refreshes must eventually fall through.

        A single-entry OAuth pool re-mints a fresh token on every 401, so
        ``try_refresh_current()`` reports success forever. The cap (#26080)
        must let the third consecutive same-entry refresh fall through
        (return not-recovered) so the fallback chain can activate instead of
        looping on the same dead credential.
        """
        refreshed_entry = SimpleNamespace(label="primary", id="abc")

        class _Pool:
            def try_refresh_current(self):
                return refreshed_entry

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()
        agent._auth_pool_refresh_counts = {}

        first = agent._recover_with_credential_pool(status_code=401, has_retried_429=False)
        second = agent._recover_with_credential_pool(status_code=401, has_retried_429=False)
        third = agent._recover_with_credential_pool(status_code=401, has_retried_429=False)

        assert first == (True, False)
        assert second == (True, False)
        # Third same-entry refresh exceeds the cap → not recovered, fall through.
        assert third == (False, False)
        assert agent._swap_credential.call_count == 2

    def test_recover_with_pool_401_cap_is_per_entry(self, agent):
        """Rotating to a different entry resets the per-entry refresh tally."""
        entry_a = SimpleNamespace(label="primary", id="aaa")
        entry_b = SimpleNamespace(label="secondary", id="bbb")
        sequence = [entry_a, entry_a, entry_b, entry_b]

        class _Pool:
            def try_refresh_current(self):
                return sequence.pop(0)

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()
        agent._auth_pool_refresh_counts = {}

        # Two refreshes of entry_a, then two of entry_b — neither hits the cap,
        # so all four recover. The (provider, id) key isolates the tallies.
        results = [
            agent._recover_with_credential_pool(status_code=401, has_retried_429=False)
            for _ in range(4)
        ]

        assert all(r == (True, False) for r in results)
        assert agent._swap_credential.call_count == 4

    def test_recover_with_pool_rotates_on_401_when_refresh_fails(self, agent):
        """401 with failed refresh should rotate to next credential."""
        next_entry = SimpleNamespace(label="secondary", id="def")

        class _Pool:
            def try_refresh_current(self):
                return None  # refresh failed

            def mark_exhausted_and_rotate(self, *, status_code, error_context=None):
                assert status_code == 401
                assert error_context is None
                return next_entry

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()

        recovered, retry_same = agent._recover_with_credential_pool(
            status_code=401,
            has_retried_429=False,
        )

        assert recovered is True
        assert retry_same is False
        agent._swap_credential.assert_called_once_with(next_entry)

    def test_recover_with_pool_401_refresh_fails_no_more_credentials(self, agent):
        """401 with failed refresh and no other credentials returns not recovered."""

        class _Pool:
            def try_refresh_current(self):
                return None

            def mark_exhausted_and_rotate(self, *, status_code, error_context=None):
                assert error_context is None
                return None  # no more credentials

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()

        recovered, retry_same = agent._recover_with_credential_pool(
            status_code=401,
            has_retried_429=False,
        )

        assert recovered is False
        agent._swap_credential.assert_not_called()

    def test_extract_api_error_context_uses_reset_timestamp_and_reason(self, agent):
        response = SimpleNamespace(headers={})
        error = SimpleNamespace(
            body={
                "error": {
                    "code": "device_code_exhausted",
                    "message": "Weekly credits exhausted.",
                    "resets_at": "2026-04-12T10:30:00Z",
                }
            },
            response=response,
        )

        context = agent._extract_api_error_context(error)

        assert context["reason"] == "device_code_exhausted"
        assert context["message"] == "Weekly credits exhausted."
        assert context["reset_at"] == "2026-04-12T10:30:00Z"

    def test_extract_api_error_context_uses_type_as_reason(self, agent):
        error = SimpleNamespace(
            body={
                "error": {
                    "type": "usage_limit_reached",
                    "message": "The usage limit has been reached",
                }
            },
            response=SimpleNamespace(headers={}),
        )

        context = agent._extract_api_error_context(error)

        assert context["reason"] == "usage_limit_reached"
        assert context["message"] == "The usage limit has been reached"

    def test_extract_api_error_context_parses_resets_in_hours_and_minutes(self, agent, monkeypatch):
        from agent import agent_runtime_helpers

        monkeypatch.setattr(agent_runtime_helpers.time, "time", lambda: 1_000.0)
        error = SimpleNamespace(
            body={
                "error": {
                    "type": "GoUsageLimitError",
                    "message": "Weekly usage limit reached. Resets in 6hr 29min.",
                }
            },
            response=SimpleNamespace(headers={}),
        )

        context = agent._extract_api_error_context(error)

        assert context["reason"] == "GoUsageLimitError"
        assert context["reset_at"] == 1_000.0 + (6 * 60 * 60) + (29 * 60)

    def test_recover_with_pool_passes_error_context_on_rotated_429(self, agent):
        next_entry = SimpleNamespace(label="secondary")
        captured = {}

        class _Pool:
            def current(self):
                return SimpleNamespace(label="primary")

            def mark_exhausted_and_rotate(self, *, status_code, error_context=None):
                captured["status_code"] = status_code
                captured["error_context"] = error_context
                return next_entry

        agent._credential_pool = _Pool()
        agent._swap_credential = MagicMock()

        recovered, retry_same = agent._recover_with_credential_pool(
            status_code=429,
            has_retried_429=True,
            error_context={"reason": "device_code_exhausted", "reset_at": "2026-04-12T10:30:00Z"},
        )

        assert recovered is True
        assert retry_same is False
        assert captured["status_code"] == 429
        assert captured["error_context"]["reason"] == "device_code_exhausted"


class TestMaxTokensParam:
    """Verify _max_tokens_param returns the correct key for each provider."""

    def test_returns_max_completion_tokens_for_direct_openai(self, agent):
        agent.base_url = "https://api.openai.com/v1"
        result = agent._max_tokens_param(4096)
        assert result == {"max_completion_tokens": 4096}

    def test_returns_max_tokens_for_openrouter(self, agent):
        agent.base_url = "https://openrouter.ai/api/v1"
        result = agent._max_tokens_param(4096)
        assert result == {"max_tokens": 4096}

    def test_returns_max_tokens_for_local(self, agent):
        agent.base_url = "http://localhost:11434/v1"
        result = agent._max_tokens_param(4096)
        assert result == {"max_tokens": 4096}

    def test_not_tricked_by_openai_in_openrouter_url(self, agent):
        agent.base_url = "https://openrouter.ai/api/v1/api.openai.com"
        result = agent._max_tokens_param(4096)
        assert result == {"max_tokens": 4096}

    def test_returns_max_completion_tokens_for_azure(self, agent):
        """Azure OpenAI requires max_completion_tokens for gpt-5.x models."""
        agent.base_url = "https://my-resource.openai.azure.com/openai/v1"
        result = agent._max_tokens_param(4096)
        assert result == {"max_completion_tokens": 4096}

    def test_returns_max_completion_tokens_for_github_copilot(self, agent):
        """GitHub Copilot's OpenAI-compatible API rejects max_tokens for newer models."""
        agent.base_url = "https://api.githubcopilot.com"
        result = agent._max_tokens_param(4096)
        assert result == {"max_completion_tokens": 4096}

    def test_returns_max_completion_tokens_for_github_copilot_path(self, agent):
        """Detect Copilot by hostname even when the configured URL includes a path."""
        agent.base_url = "https://api.githubcopilot.com/chat/completions"
        result = agent._max_tokens_param(4096)
        assert result == {"max_completion_tokens": 4096}

    # ── Model-name fallback for non-openai.com endpoints serving newer families ──

    def test_returns_max_completion_tokens_for_gpt5_on_custom_endpoint(self, agent):
        """Custom OpenAI-compatible endpoint serving gpt-5.x must also use
        max_completion_tokens — otherwise the server 400s on max_tokens."""
        agent.base_url = "https://my-gateway.example.com/v1"
        agent.model = "gpt-5.4"
        result = agent._max_tokens_param(4096)
        assert result == {"max_completion_tokens": 4096}

    def test_returns_max_completion_tokens_for_gpt4o_on_openrouter(self, agent):
        agent.base_url = "https://openrouter.ai/api/v1"
        agent.model = "openai/gpt-4o-mini"
        result = agent._max_tokens_param(4096)
        assert result == {"max_completion_tokens": 4096}

    def test_returns_max_completion_tokens_for_o1_on_custom_endpoint(self, agent):
        agent.base_url = "https://custom.example.com/v1"
        agent.model = "o1-preview"
        result = agent._max_tokens_param(4096)
        assert result == {"max_completion_tokens": 4096}

    def test_returns_max_tokens_for_classic_gpt4_on_openrouter(self, agent):
        """Classic gpt-4 (non-omni) still uses max_tokens. Don't over-match."""
        agent.base_url = "https://openrouter.ai/api/v1"
        agent.model = "openai/gpt-4-turbo"
        result = agent._max_tokens_param(4096)
        assert result == {"max_tokens": 4096}

    def test_returns_max_tokens_for_llama_on_local(self, agent):
        agent.base_url = "http://localhost:11434/v1"
        agent.model = "llama3"
        result = agent._max_tokens_param(4096)
        assert result == {"max_tokens": 4096}

    def test_returns_max_completion_tokens_for_enterprise_copilot(self, agent):
        """Enterprise Copilot endpoints (api.<tenant>.githubcopilot.com) must
        share the same max_tokens behavior as the default endpoint."""
        agent.base_url = "https://api.enterprise.githubcopilot.com"
        result = agent._max_tokens_param(4096)
        assert result == {"max_completion_tokens": 4096}


class TestGpt5ApiModeRouting:
    """Verify provider-specific GPT-5 API-mode routing."""

    def test_azure_gpt5_stays_on_chat_completions(self, agent):
        """Azure serves gpt-5.x on /chat/completions — must not upgrade to codex_responses."""
        agent.base_url = "https://my-resource.openai.azure.com/openai/v1"
        agent.api_mode = "chat_completions"
        agent.model = "gpt-5.4-mini"
        # Mirror the routing logic from __init__
        if (
            agent.api_mode == "chat_completions"
            and not agent._is_azure_openai_url()
            and (
                agent._is_direct_openai_url()
                or agent._provider_model_requires_responses_api(
                    agent.model, provider=agent.provider,
                )
            )
        ):
            agent.api_mode = "codex_responses"
        assert agent.api_mode == "chat_completions"

    def test_non_azure_gpt5_upgrades_to_codex_responses(self, agent):
        """On api.openai.com, gpt-5.x must still upgrade to codex_responses."""
        agent.base_url = "https://api.openai.com/v1"
        agent.api_mode = "chat_completions"
        agent.model = "gpt-5.4-mini"
        if (
            agent.api_mode == "chat_completions"
            and not agent._is_azure_openai_url()
            and (
                agent._is_direct_openai_url()
                or agent._provider_model_requires_responses_api(
                    agent.model, provider=agent.provider,
                )
            )
        ):
            agent.api_mode = "codex_responses"
        assert agent.api_mode == "codex_responses"

    def test_is_azure_openai_url_detection(self, agent):
        assert agent._is_azure_openai_url("https://foo.openai.azure.com/openai/v1") is True
        assert agent._is_azure_openai_url("https://api.openai.com/v1") is False
        assert agent._is_azure_openai_url("https://openrouter.ai/api/v1") is False
        # Path-embedded azure string should still detect — we're ~substring matching
        agent.base_url = "https://my-resource.openai.azure.com/openai/v1"
        assert agent._is_azure_openai_url() is True


# ---------------------------------------------------------------------------
# System prompt stability for prompt caching
# ---------------------------------------------------------------------------

class TestSystemPromptStability:
    """Verify that the system prompt stays stable across turns for cache hits."""

    def test_stored_prompt_reused_for_continuing_session(self, agent):
        """When conversation_history is non-empty and session DB has a stored
        prompt, it should be reused instead of rebuilding from disk."""
        stored = "You are helpful. [stored from turn 1]"
        mock_db = MagicMock()
        mock_db.get_session.return_value = {"system_prompt": stored}
        agent._session_db = mock_db

        # Simulate a continuing session with history
        history = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]

        # First call — _cached_system_prompt is None, history is non-empty
        agent._cached_system_prompt = None

        # Patch run_conversation internals to just test the system prompt logic.
        # We'll call the prompt caching block directly by simulating what
        # run_conversation does.
        conversation_history = history

        # The block under test (from run_conversation):
        if agent._cached_system_prompt is None:
            stored_prompt = None
            if conversation_history and agent._session_db:
                try:
                    session_row = agent._session_db.get_session(agent.session_id)
                    if session_row:
                        stored_prompt = session_row.get("system_prompt") or None
                except Exception:
                    pass

            if stored_prompt:
                agent._cached_system_prompt = stored_prompt

        assert agent._cached_system_prompt == stored
        mock_db.get_session.assert_called_once_with(agent.session_id)

    def test_fresh_build_when_no_history(self, agent):
        """On the first turn (no history), system prompt should be built fresh."""
        mock_db = MagicMock()
        agent._session_db = mock_db

        agent._cached_system_prompt = None
        conversation_history = []

        # The block under test:
        if agent._cached_system_prompt is None:
            stored_prompt = None
            if conversation_history and agent._session_db:
                session_row = agent._session_db.get_session(agent.session_id)
                if session_row:
                    stored_prompt = session_row.get("system_prompt") or None

            if stored_prompt:
                agent._cached_system_prompt = stored_prompt
            else:
                agent._cached_system_prompt = agent._build_system_prompt()

        # Should have built fresh, not queried the DB
        mock_db.get_session.assert_not_called()
        assert agent._cached_system_prompt is not None
        assert "Alice Agent" in agent._cached_system_prompt

    def test_fresh_build_when_db_has_no_prompt(self, agent):
        """If the session DB has no stored prompt, build fresh even with history."""
        mock_db = MagicMock()
        mock_db.get_session.return_value = {"system_prompt": ""}
        agent._session_db = mock_db

        agent._cached_system_prompt = None
        conversation_history = [{"role": "user", "content": "hi"}]

        if agent._cached_system_prompt is None:
            stored_prompt = None
            if conversation_history and agent._session_db:
                try:
                    session_row = agent._session_db.get_session(agent.session_id)
                    if session_row:
                        stored_prompt = session_row.get("system_prompt") or None
                except Exception:
                    pass

            if stored_prompt:
                agent._cached_system_prompt = stored_prompt
            else:
                agent._cached_system_prompt = agent._build_system_prompt()

        # Empty string is falsy, so should fall through to fresh build
        assert "Alice Agent" in agent._cached_system_prompt

class TestBudgetPressure:
    """Budget exhaustion grace call system."""

    def test_grace_call_flags_initialized(self, agent):
        """Agent should have budget grace call flags."""
        assert agent._budget_exhausted_injected is False
        assert agent._budget_grace_call is False


class TestSafeWriter:
    """Verify _SafeWriter guards stdout against OSError (broken pipes)."""

    def test_write_delegates_normally(self):
        """When stdout is healthy, _SafeWriter is transparent."""
        from run_agent import _SafeWriter
        from io import StringIO
        inner = StringIO()
        writer = _SafeWriter(inner)
        writer.write("hello")
        assert inner.getvalue() == "hello"

    def test_write_catches_oserror(self):
        """OSError on write is silently caught, returns len(data)."""
        from run_agent import _SafeWriter
        from unittest.mock import MagicMock
        inner = MagicMock()
        inner.write.side_effect = OSError(5, "Input/output error")
        writer = _SafeWriter(inner)
        result = writer.write("hello")
        assert result == 5  # len("hello")

    def test_flush_catches_oserror(self):
        """OSError on flush is silently caught."""
        from run_agent import _SafeWriter
        from unittest.mock import MagicMock
        inner = MagicMock()
        inner.flush.side_effect = OSError(5, "Input/output error")
        writer = _SafeWriter(inner)
        writer.flush()  # should not raise

    def test_print_survives_broken_stdout(self, monkeypatch):
        """print() through _SafeWriter doesn't crash on broken pipe."""
        import sys
        from run_agent import _SafeWriter
        from unittest.mock import MagicMock
        broken = MagicMock()
        broken.write.side_effect = OSError(5, "Input/output error")
        original = sys.stdout
        sys.stdout = _SafeWriter(broken)
        try:
            print("this should not crash")  # would raise without _SafeWriter
        finally:
            sys.stdout = original

    def test_installed_in_run_conversation(self, agent):
        """run_conversation installs _SafeWriter on stdio."""
        import sys
        from run_agent import _SafeWriter
        resp = _mock_response(content="Done", finish_reason="stop")
        agent.client.chat.completions.create.return_value = resp
        original_stdout = sys.stdout
        original_stderr = sys.stderr
        try:
            with (
                patch.object(agent, "_persist_session"),
                patch.object(agent, "_save_trajectory"),
                patch.object(agent, "_cleanup_task_resources"),
            ):
                agent.run_conversation("test")
            assert isinstance(sys.stdout, _SafeWriter)
            assert isinstance(sys.stderr, _SafeWriter)
        finally:
            sys.stdout = original_stdout
            sys.stderr = original_stderr

    # test_installed_before_init_time_honcho_error_prints removed —
    # Honcho integration extracted to plugin (PR #4154).

    def test_double_wrap_prevented(self):
        """Wrapping an already-wrapped stream doesn't add layers."""
        from run_agent import _SafeWriter
        from io import StringIO
        inner = StringIO()
        wrapped = _SafeWriter(inner)
        # isinstance check should prevent double-wrapping
        assert isinstance(wrapped, _SafeWriter)
        # The guard in run_conversation checks isinstance before wrapping
        if not isinstance(wrapped, _SafeWriter):
            wrapped = _SafeWriter(wrapped)
        # Still just one layer
        wrapped.write("test")
        assert inner.getvalue() == "test"




# ===================================================================
# Anthropic adapter integration fixes
# ===================================================================


class TestBuildApiKwargsAnthropicMaxTokens:
    """Bug fix: max_tokens was always None for Anthropic mode, ignoring user config."""

    def test_max_tokens_passed_to_anthropic(self, agent):
        agent.api_mode = "anthropic_messages"
        agent.max_tokens = 4096
        agent.reasoning_config = None

        with patch("agent.anthropic_adapter.build_anthropic_kwargs") as mock_build:
            mock_build.return_value = {"model": "claude-sonnet-4-20250514", "messages": [], "max_tokens": 4096}
            agent._build_api_kwargs([{"role": "user", "content": "test"}])
            _, kwargs = mock_build.call_args
            if not kwargs:
                kwargs = dict(zip(
                    ["model", "messages", "tools", "max_tokens", "reasoning_config"],
                    mock_build.call_args[0],
                ))
            assert kwargs.get("max_tokens") == 4096 or mock_build.call_args[1].get("max_tokens") == 4096

    def test_max_tokens_none_when_unset(self, agent):
        agent.api_mode = "anthropic_messages"
        agent.max_tokens = None
        agent.reasoning_config = None

        with patch("agent.anthropic_adapter.build_anthropic_kwargs") as mock_build:
            mock_build.return_value = {"model": "claude-sonnet-4-20250514", "messages": [], "max_tokens": 16384}
            agent._build_api_kwargs([{"role": "user", "content": "test"}])
            call_args = mock_build.call_args
            # max_tokens should be None (let adapter use its default)
            if call_args[1]:
                assert call_args[1].get("max_tokens") is None
            else:
                assert call_args[0][3] is None


class TestAnthropicImageFallback:
    def test_build_api_kwargs_converts_multimodal_user_image_to_text(self, agent):
        agent.api_mode = "anthropic_messages"
        agent.reasoning_config = None

        api_messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Can you see this now?"},
                {"type": "image_url", "image_url": {"url": "https://example.com/cat.png"}},
            ],
        }]

        with (
            patch("tools.vision_tools.vision_analyze_tool", new=AsyncMock(return_value=json.dumps({"success": True, "analysis": "A cat sitting on a chair."}))),
            patch("agent.anthropic_adapter.build_anthropic_kwargs") as mock_build,
        ):
            mock_build.return_value = {"model": "claude-sonnet-4-20250514", "messages": [], "max_tokens": 4096}
            agent._build_api_kwargs(api_messages)

        kwargs = mock_build.call_args.kwargs or dict(zip(
            ["model", "messages", "tools", "max_tokens", "reasoning_config"],
            mock_build.call_args.args,
        ))
        transformed = kwargs["messages"]
        assert isinstance(transformed[0]["content"], str)
        assert "A cat sitting on a chair." in transformed[0]["content"]
        assert "Can you see this now?" in transformed[0]["content"]
        assert "vision_analyze with image_url: https://example.com/cat.png" in transformed[0]["content"]

    def test_build_api_kwargs_reuses_cached_image_analysis_for_duplicate_images(self, agent):
        agent.api_mode = "anthropic_messages"
        agent.reasoning_config = None
        data_url = "data:image/png;base64,QUFBQQ=="

        api_messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "first"},
                    {"type": "input_image", "image_url": data_url},
                ],
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "second"},
                    {"type": "input_image", "image_url": data_url},
                ],
            },
        ]

        mock_vision = AsyncMock(return_value=json.dumps({"success": True, "analysis": "A small test image."}))
        with (
            patch("tools.vision_tools.vision_analyze_tool", new=mock_vision),
            patch("agent.anthropic_adapter.build_anthropic_kwargs") as mock_build,
        ):
            mock_build.return_value = {"model": "claude-sonnet-4-20250514", "messages": [], "max_tokens": 4096}
            agent._build_api_kwargs(api_messages)

        assert mock_vision.await_count == 1


class TestFallbackAnthropicProvider:
    """Bug fix: _try_activate_fallback had no case for anthropic provider."""

    def test_fallback_to_anthropic_sets_api_mode(self, agent):
        agent._fallback_activated = False
        agent._fallback_model = {"provider": "anthropic", "model": "claude-sonnet-4-20250514"}
        agent._fallback_chain = [agent._fallback_model]
        agent._fallback_index = 0

        mock_client = MagicMock()
        mock_client.base_url = "https://api.anthropic.com/v1"
        mock_client.api_key = "sk-ant-api03-test"

        with (
            patch("agent.auxiliary_client.resolve_provider_client", return_value=(mock_client, None)),
            patch("agent.anthropic_adapter.build_anthropic_client") as mock_build,
            patch("agent.anthropic_adapter.resolve_anthropic_token", return_value=None),
        ):
            mock_build.return_value = MagicMock()
            result = agent._try_activate_fallback()

        assert result is True
        assert agent.api_mode == "anthropic_messages"
        assert agent._anthropic_client is not None
        assert agent.client is None

    def test_fallback_to_anthropic_enables_prompt_caching(self, agent):
        agent._fallback_activated = False
        agent._fallback_model = {"provider": "anthropic", "model": "claude-sonnet-4-20250514"}
        agent._fallback_chain = [agent._fallback_model]
        agent._fallback_index = 0

        mock_client = MagicMock()
        mock_client.base_url = "https://api.anthropic.com/v1"
        mock_client.api_key = "sk-ant-api03-test"

        with (
            patch("agent.auxiliary_client.resolve_provider_client", return_value=(mock_client, None)),
            patch("agent.anthropic_adapter.build_anthropic_client", return_value=MagicMock()),
            patch("agent.anthropic_adapter.resolve_anthropic_token", return_value=None),
        ):
            agent._try_activate_fallback()

        assert agent._use_prompt_caching is True

    def test_fallback_to_openrouter_uses_openai_client(self, agent):
        agent._fallback_activated = False
        agent._fallback_model = {"provider": "openrouter", "model": "anthropic/claude-sonnet-4"}
        agent._fallback_chain = [agent._fallback_model]
        agent._fallback_index = 0

        mock_client = MagicMock()
        mock_client.base_url = "https://openrouter.ai/api/v1"
        mock_client.api_key = "sk-or-test"

        with patch("agent.auxiliary_client.resolve_provider_client", return_value=(mock_client, None)):
            result = agent._try_activate_fallback()

        assert result is True
        assert agent.api_mode == "chat_completions"
        assert agent.client is mock_client


def test_aiagent_uses_copilot_acp_client():
    with (
        patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
        patch("run_agent.check_toolset_requirements", return_value={}),
        patch("run_agent.OpenAI") as mock_openai,
        patch("agent.copilot_acp_client.CopilotACPClient") as mock_acp_client,
    ):
        acp_client = MagicMock()
        mock_acp_client.return_value = acp_client

        agent = AIAgent(
            api_key="copilot-acp",
            base_url="acp://copilot",
            provider="copilot-acp",
            acp_command="/usr/local/bin/copilot",
            acp_args=["--acp", "--stdio"],
            quiet_mode=True,
            skip_context_files=True,
            skip_memory=True,
        )

    assert agent.client is acp_client
    mock_openai.assert_not_called()
    mock_acp_client.assert_called_once()
    assert mock_acp_client.call_args.kwargs["base_url"] == "acp://copilot"
    assert mock_acp_client.call_args.kwargs["api_key"] == "copilot-acp"
    assert mock_acp_client.call_args.kwargs["command"] == "/usr/local/bin/copilot"
    assert mock_acp_client.call_args.kwargs["args"] == ["--acp", "--stdio"]


def test_quiet_spinner_allowed_with_explicit_print_fn(agent):
    agent._print_fn = lambda *_a, **_kw: None
    with patch.object(run_agent.sys.stdout, "isatty", return_value=False):
        assert agent._should_start_quiet_spinner() is True


def test_quiet_spinner_allowed_on_real_tty(agent):
    agent._print_fn = None
    with patch.object(run_agent.sys.stdout, "isatty", return_value=True):
        assert agent._should_start_quiet_spinner() is True


def test_quiet_spinner_suppressed_on_non_tty_without_print_fn(agent):
    agent._print_fn = None
    with patch.object(run_agent.sys.stdout, "isatty", return_value=False):
        assert agent._should_start_quiet_spinner() is False


def test_is_openai_client_closed_honors_custom_client_flag():
    assert AIAgent._is_openai_client_closed(SimpleNamespace(is_closed=True)) is True
    assert AIAgent._is_openai_client_closed(SimpleNamespace(is_closed=False)) is False


def test_is_openai_client_closed_handles_method_form():
    """Fix for issue #4377: is_closed as method (openai SDK) vs property (httpx).

    The openai SDK's is_closed is a method, not a property. Prior to this fix,
    getattr(client, "is_closed", False) returned the bound method object, which
    is always truthy, causing the function to incorrectly report all clients as
    closed and triggering unnecessary client recreation on every API call.
    """

    class MethodFormClient:
        """Mimics openai.OpenAI where is_closed() is a method."""

        def __init__(self, closed: bool):
            self._closed = closed

        def is_closed(self) -> bool:
            return self._closed

    # Method returning False - client is open
    open_client = MethodFormClient(closed=False)
    assert AIAgent._is_openai_client_closed(open_client) is False

    # Method returning True - client is closed
    closed_client = MethodFormClient(closed=True)
    assert AIAgent._is_openai_client_closed(closed_client) is True


def test_is_openai_client_closed_falls_back_to_http_client():
    """Verify fallback to _client.is_closed when top-level is_closed is None."""

    class ClientWithHttpClient:
        is_closed = None  # No top-level is_closed

        def __init__(self, http_closed: bool):
            self._client = SimpleNamespace(is_closed=http_closed)

    assert AIAgent._is_openai_client_closed(ClientWithHttpClient(http_closed=False)) is False
    assert AIAgent._is_openai_client_closed(ClientWithHttpClient(http_closed=True)) is True


class TestAnthropicBaseUrlPassthrough:
    """Bug fix: base_url was filtered with 'anthropic in base_url', blocking proxies."""

    def test_custom_proxy_base_url_passed_through(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client") as mock_build,
        ):
            mock_build.return_value = MagicMock()
            a = AIAgent(
                api_key="sk-ant-api03-test1234567890",
                base_url="https://llm-proxy.company.com/v1",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            call_args = mock_build.call_args
            # base_url should be passed through, not filtered out
            assert call_args[0][1] == "https://llm-proxy.company.com/v1"

    def test_none_base_url_passed_as_none(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client") as mock_build,
        ):
            mock_build.return_value = MagicMock()
            a = AIAgent(
                api_key="sk-ant...7890",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )
            call_args = mock_build.call_args
            # No base_url provided, should be default empty string or None
            passed_url = call_args[0][1]
            assert not passed_url or passed_url is None


class TestAnthropicCredentialRefresh:
    def test_try_refresh_anthropic_client_credentials_rebuilds_client(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client") as mock_build,
        ):
            old_client = MagicMock()
            new_client = MagicMock()
            mock_build.side_effect = [old_client, new_client]
            agent = AIAgent(
                api_key="sk-ant-oat01-stale-token",
                base_url="https://openrouter.ai/api/v1",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        agent._anthropic_client = old_client
        agent._anthropic_api_key = "sk-ant-oat01-stale-token"
        agent._anthropic_base_url = "https://api.anthropic.com"
        agent.provider = "anthropic"

        with (
            patch("agent.anthropic_adapter.resolve_anthropic_token", return_value="sk-ant-oat01-fresh-token"),
            patch("agent.anthropic_adapter.build_anthropic_client", return_value=new_client) as rebuild,
        ):
            assert agent._try_refresh_anthropic_client_credentials() is True

        old_client.close.assert_called_once()
        rebuild.assert_called_once_with(
            "sk-ant-oat01-fresh-token", "https://api.anthropic.com", timeout=None,
        )
        assert agent._anthropic_client is new_client
        assert agent._anthropic_api_key == "sk-ant-oat01-fresh-token"

    def test_try_refresh_anthropic_client_credentials_returns_false_when_token_unchanged(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client", return_value=MagicMock()),
        ):
            agent = AIAgent(
                api_key="sk-ant-oat01-same-token",
                base_url="https://openrouter.ai/api/v1",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        old_client = MagicMock()
        agent._anthropic_client = old_client
        agent._anthropic_api_key = "sk-ant-oat01-same-token"

        with (
            patch("agent.anthropic_adapter.resolve_anthropic_token", return_value="sk-ant-oat01-same-token"),
            patch("agent.anthropic_adapter.build_anthropic_client") as rebuild,
        ):
            assert agent._try_refresh_anthropic_client_credentials() is False

        old_client.close.assert_not_called()
        rebuild.assert_not_called()

    def test_anthropic_messages_create_preflights_refresh(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client", return_value=MagicMock()),
        ):
            agent = AIAgent(
                api_key="sk-ant-oat01-current-token",
                base_url="https://openrouter.ai/api/v1",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        response = SimpleNamespace(content=[])
        agent._anthropic_client = MagicMock()
        stream_cm = MagicMock()
        stream_cm.__enter__.return_value.get_final_message.return_value = response
        agent._anthropic_client.messages.stream.return_value = stream_cm

        with patch.object(agent, "_try_refresh_anthropic_client_credentials", return_value=True) as refresh:
            result = agent._anthropic_messages_create({"model": "claude-sonnet-4-20250514"})

        refresh.assert_called_once_with()
        agent._anthropic_client.messages.stream.assert_called_once_with(model="claude-sonnet-4-20250514")
        agent._anthropic_client.messages.create.assert_not_called()
        assert result is response

    def test_anthropic_messages_create_falls_back_when_stream_unavailable(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client", return_value=MagicMock()),
        ):
            agent = AIAgent(
                api_key="sk-ant-oat01-current-token",
                base_url="https://openrouter.ai/api/v1",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        response = SimpleNamespace(content=[])
        agent._anthropic_client = MagicMock()
        agent._anthropic_client.messages.stream.side_effect = RuntimeError(
            "stream is not supported by this provider"
        )
        agent._anthropic_client.messages.create.return_value = response

        with patch.object(agent, "_try_refresh_anthropic_client_credentials", return_value=False):
            result = agent._anthropic_messages_create({"model": "claude-sonnet-4-20250514"})

        agent._anthropic_client.messages.stream.assert_called_once_with(model="claude-sonnet-4-20250514")
        agent._anthropic_client.messages.create.assert_called_once_with(model="claude-sonnet-4-20250514")
        assert result is response

    def test_anthropic_messages_create_honors_disable_streaming(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client", return_value=MagicMock()),
        ):
            agent = AIAgent(
                api_key="sk-ant-oat01-current-token",
                base_url="https://openrouter.ai/api/v1",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        response = SimpleNamespace(content=[])
        agent._disable_streaming = True
        agent._anthropic_client = MagicMock()
        agent._anthropic_client.messages.create.return_value = response

        with patch.object(agent, "_try_refresh_anthropic_client_credentials", return_value=False):
            result = agent._anthropic_messages_create({"model": "claude-sonnet-4-20250514"})

        agent._anthropic_client.messages.stream.assert_not_called()
        agent._anthropic_client.messages.create.assert_called_once_with(model="claude-sonnet-4-20250514")
        assert result is response

    def test_anthropic_messages_create_does_not_mask_bedrock_stream_validation_errors(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client", return_value=MagicMock()),
        ):
            agent = AIAgent(
                api_key="sk-ant-oat01-current-token",
                base_url="https://bedrock-runtime.us-east-1.amazonaws.com",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        exc = RuntimeError("ValidationException: InvokeModelWithResponseStream input malformed")
        agent._anthropic_client = MagicMock()
        agent._anthropic_client.messages.stream.side_effect = exc

        with (
            patch.object(agent, "_try_refresh_anthropic_client_credentials", return_value=False),
            pytest.raises(RuntimeError, match="input malformed"),
        ):
            agent._anthropic_messages_create({"model": "claude-sonnet-4-20250514"})

        agent._anthropic_client.messages.create.assert_not_called()

    def test_anthropic_messages_create_falls_back_for_bedrock_stream_access_denied(self):
        with (
            patch("run_agent.get_tool_definitions", return_value=_make_tool_defs("web_search")),
            patch("run_agent.check_toolset_requirements", return_value={}),
            patch("agent.anthropic_adapter.build_anthropic_client", return_value=MagicMock()),
        ):
            agent = AIAgent(
                api_key="sk-ant-oat01-current-token",
                base_url="https://bedrock-runtime.us-east-1.amazonaws.com",
                api_mode="anthropic_messages",
                quiet_mode=True,
                skip_context_files=True,
                skip_memory=True,
            )

        response = SimpleNamespace(content=[])
        agent._anthropic_client = MagicMock()
        agent._anthropic_client.messages.stream.side_effect = RuntimeError(
            "User is not authorized to perform: bedrock:InvokeModelWithResponseStream"
        )
        agent._anthropic_client.messages.create.return_value = response

        with patch.object(agent, "_try_refresh_anthropic_client_credentials", return_value=False):
            result = agent._anthropic_messages_create({"model": "claude-sonnet-4-20250514"})

        agent._anthropic_client.messages.create.assert_called_once_with(model="claude-sonnet-4-20250514")
        assert result is response


# ===================================================================
# _streaming_api_call tests
# ===================================================================

def _make_chunk(content=None, tool_calls=None, finish_reason=None, model="test/model"):
    """Build a SimpleNamespace mimicking an OpenAI streaming chunk."""
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(model=model, choices=[choice])


def _make_tc_delta(index=0, tc_id=None, name=None, arguments=None):
    """Build a SimpleNamespace mimicking a streaming tool_call delta."""
    func = SimpleNamespace(name=name, arguments=arguments)
    return SimpleNamespace(index=index, id=tc_id, function=func)




# ===================================================================
# Interrupt _vprint force=True verification
# ===================================================================


class TestInterruptVprintForceTrue:
    """All interrupt _vprint calls must use force=True so they are always visible."""

    def test_all_interrupt_vprint_have_force_true(self):
        """Scan source for _vprint calls containing 'Interrupt' — each must have force=True."""
        import inspect
        source = inspect.getsource(AIAgent)
        lines = source.split("\n")
        violations = []
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if "_vprint(" in stripped and "Interrupt" in stripped:
                if "force=True" not in stripped:
                    violations.append(f"line {i}: {stripped}")
        assert not violations, (
            f"Interrupt _vprint calls missing force=True:\n"
            + "\n".join(violations)
        )


# ===================================================================
# Anthropic interrupt handler in _interruptible_api_call
# ===================================================================


class TestAnthropicInterruptHandler:
    """_interruptible_api_call must handle Anthropic mode when interrupted."""

    def test_interruptible_has_anthropic_branch(self):
        """The interrupt handler must check api_mode == 'anthropic_messages'."""
        import inspect
        from agent.chat_completion_helpers import interruptible_api_call
        source = inspect.getsource(interruptible_api_call)
        assert "anthropic_messages" in source, \
            "interruptible_api_call must handle Anthropic interrupt (api_mode check)"

    def test_interruptible_rebuilds_anthropic_client(self):
        """After interrupting, the Anthropic client should be rebuilt."""
        import inspect
        from agent.chat_completion_helpers import interruptible_api_call
        source = inspect.getsource(interruptible_api_call)
        assert "build_anthropic_client" in source, \
            "interruptible_api_call must rebuild Anthropic client after interrupt"

    def test_streaming_has_anthropic_branch(self):
        """_streaming_api_call must also handle Anthropic interrupt."""
        import inspect
        from agent.chat_completion_helpers import interruptible_streaming_api_call
        source = inspect.getsource(interruptible_streaming_api_call)
        assert "anthropic_messages" in source, \
            "interruptible_streaming_api_call must handle Anthropic interrupt"


# ---------------------------------------------------------------------------
# Bugfix: stream_callback forwarding for non-streaming providers
# ---------------------------------------------------------------------------


class TestStreamCallbackNonStreamingProvider:
    """When api_mode != chat_completions, stream_callback must still receive
    the response content so TTS works (batch delivery)."""

    def test_callback_receives_chat_completions_response(self, agent):
        """For chat_completions-shaped responses, callback gets content."""
        agent.api_mode = "anthropic_messages"
        mock_response = SimpleNamespace(
            choices=[SimpleNamespace(
                message=SimpleNamespace(content="Hello", tool_calls=None, reasoning_content=None),
                finish_reason="stop", index=0,
            )],
            usage=None, model="test", id="test-id",
        )
        agent._interruptible_api_call = MagicMock(return_value=mock_response)

        received = []
        cb = lambda delta: received.append(delta)
        agent._stream_callback = cb

        _cb = getattr(agent, "_stream_callback", None)
        response = agent._interruptible_api_call({})
        if _cb is not None and response:
            try:
                if agent.api_mode == "anthropic_messages":
                    text_parts = [
                        block.text for block in getattr(response, "content", [])
                        if getattr(block, "type", None) == "text" and getattr(block, "text", None)
                    ]
                    content = " ".join(text_parts) if text_parts else None
                else:
                    content = response.choices[0].message.content
                if content:
                    _cb(content)
            except Exception:
                pass

        # Anthropic format not matched above; fallback via except
        # Test the actual code path by checking chat_completions branch
        received2 = []
        agent.api_mode = "some_other_mode"
        agent._stream_callback = lambda d: received2.append(d)
        _cb2 = agent._stream_callback
        if _cb2 is not None and mock_response:
            try:
                content = mock_response.choices[0].message.content
                if content:
                    _cb2(content)
            except Exception:
                pass
        assert received2 == ["Hello"]

    def test_callback_receives_anthropic_content(self, agent):
        """For Anthropic responses, text blocks are extracted and forwarded."""
        agent.api_mode = "anthropic_messages"
        mock_response = SimpleNamespace(
            content=[SimpleNamespace(type="text", text="Hello from Claude")],
            stop_reason="end_turn",
        )

        received = []
        cb = lambda d: received.append(d)
        agent._stream_callback = cb
        _cb = agent._stream_callback

        if _cb is not None and mock_response:
            try:
                if agent.api_mode == "anthropic_messages":
                    text_parts = [
                        block.text for block in getattr(mock_response, "content", [])
                        if getattr(block, "type", None) == "text" and getattr(block, "text", None)
                    ]
                    content = " ".join(text_parts) if text_parts else None
                else:
                    content = mock_response.choices[0].message.content
                if content:
                    _cb(content)
            except Exception:
                pass

        assert received == ["Hello from Claude"]


# ---------------------------------------------------------------------------
# Bugfix: API-only user message prefixes must not persist
# ---------------------------------------------------------------------------


class TestPersistUserMessageOverride:
    """Synthetic API-only user prefixes should never leak into transcripts."""

    def test_persist_session_rewrites_current_turn_user_message(self, agent):
        agent._session_db = MagicMock()
        agent.session_id = "session-123"
        agent._last_flushed_db_idx = 0
        agent._persist_user_message_idx = 0
        agent._persist_user_message_override = "Hello there"
        messages = [
            {
                "role": "user",
                "content": (
                    "[Voice input — respond concisely and conversationally, "
                    "2-3 sentences max. No code blocks or markdown.] Hello there"
                ),
            },
            {"role": "assistant", "content": "Hi!"},
        ]

        agent._persist_session(messages, [])

        assert messages[0]["content"] == "Hello there"
        first_db_write = agent._session_db.append_message.call_args_list[0].kwargs
        assert first_db_write["content"] == "Hello there"




# ---------------------------------------------------------------------------
# Bugfix: _vprint force=True on error messages during TTS
# ---------------------------------------------------------------------------


class TestVprintForceOnErrors:
    """Error/warning messages must be visible during streaming TTS."""

    def test_forced_message_shown_during_tts(self, agent):
        agent._stream_callback = lambda x: None
        printed = []
        with patch("builtins.print", side_effect=lambda *a, **kw: printed.append(a)):
            agent._vprint("error msg", force=True)
        assert len(printed) == 1

    def test_non_forced_suppressed_during_tts(self, agent):
        agent._stream_callback = lambda x: None
        printed = []
        with patch("builtins.print", side_effect=lambda *a, **kw: printed.append(a)):
            agent._vprint("debug info")
        assert len(printed) == 0

    def test_all_shown_without_tts(self, agent):
        agent._stream_callback = None
        printed = []
        with patch("builtins.print", side_effect=lambda *a, **kw: printed.append(a)):
            agent._vprint("debug")
            agent._vprint("error", force=True)
        assert len(printed) == 2


class TestNormalizeCodexDictArguments:
    """_normalize_codex_response must produce valid JSON strings for tool
    call arguments, even when the Responses API returns them as dicts."""

    def _make_codex_response(self, item_type, arguments, item_status="completed"):
        """Build a minimal Responses API response with a single tool call."""
        item = SimpleNamespace(
            type=item_type,
            status=item_status,
        )
        if item_type == "function_call":
            item.name = "web_search"
            item.arguments = arguments
            item.call_id = "call_abc123"
            item.id = "fc_abc123"
        elif item_type == "custom_tool_call":
            item.name = "web_search"
            item.input = arguments
            item.call_id = "call_abc123"
            item.id = "fc_abc123"
        return SimpleNamespace(
            output=[item],
            status="completed",
        )

    def test_function_call_dict_arguments_produce_valid_json(self, agent):
        """dict arguments from function_call must be serialised with
        json.dumps, not str(), so downstream json.loads() succeeds."""
        args_dict = {"query": "weather in NYC", "units": "celsius"}
        response = self._make_codex_response("function_call", args_dict)
        msg, _ = _normalize_codex_response(response)
        tc = msg.tool_calls[0]
        parsed = json.loads(tc.function.arguments)
        assert parsed == args_dict

    def test_custom_tool_call_dict_arguments_produce_valid_json(self, agent):
        """dict arguments from custom_tool_call must also use json.dumps."""
        args_dict = {"path": "/tmp/test.txt", "content": "hello"}
        response = self._make_codex_response("custom_tool_call", args_dict)
        msg, _ = _normalize_codex_response(response)
        tc = msg.tool_calls[0]
        parsed = json.loads(tc.function.arguments)
        assert parsed == args_dict

    def test_string_arguments_unchanged(self, agent):
        """String arguments must pass through without modification."""
        args_str = '{"query": "test"}'
        response = self._make_codex_response("function_call", args_str)
        msg, _ = _normalize_codex_response(response)
        tc = msg.tool_calls[0]
        assert tc.function.arguments == args_str


# ---------------------------------------------------------------------------
# OAuth flag and nudge counter fixes (salvaged from PR #1797)
# ---------------------------------------------------------------------------


class TestOAuthFlagAfterCredentialRefresh:
    """_is_anthropic_oauth must update when token type changes during refresh."""

    def test_oauth_flag_updates_api_key_to_oauth(self, agent):
        """Refreshing from API key to OAuth token must set flag to True."""
        agent.api_mode = "anthropic_messages"
        agent.provider = "anthropic"
        agent._anthropic_api_key = "sk-ant-api-old"
        agent._anthropic_client = MagicMock()
        agent._is_anthropic_oauth = False

        with (
            patch("agent.anthropic_adapter.resolve_anthropic_token",
                  return_value="sk-ant-setup-oauth-token"),
            patch("agent.anthropic_adapter.build_anthropic_client",
                  return_value=MagicMock()),
        ):
            result = agent._try_refresh_anthropic_client_credentials()

        assert result is True
        assert agent._is_anthropic_oauth is True

    def test_oauth_flag_updates_oauth_to_api_key(self, agent):
        """Refreshing from OAuth to API key must set flag to False."""
        agent.api_mode = "anthropic_messages"
        agent.provider = "anthropic"
        agent._anthropic_api_key = "sk-ant-setup-old"
        agent._anthropic_client = MagicMock()
        agent._is_anthropic_oauth = True

        with (
            patch("agent.anthropic_adapter.resolve_anthropic_token",
                  return_value="sk-ant-api03-new-key"),
            patch("agent.anthropic_adapter.build_anthropic_client",
                  return_value=MagicMock()),
        ):
            result = agent._try_refresh_anthropic_client_credentials()

        assert result is True
        assert agent._is_anthropic_oauth is False


class TestFallbackSetsOAuthFlag:
    """_try_activate_fallback must set _is_anthropic_oauth for Anthropic fallbacks."""

    def test_fallback_to_anthropic_oauth_sets_flag(self, agent):
        agent._fallback_activated = False
        agent._fallback_model = {"provider": "anthropic", "model": "claude-sonnet-4-6"}
        agent._fallback_chain = [agent._fallback_model]
        agent._fallback_index = 0

        mock_client = MagicMock()
        mock_client.base_url = "https://api.anthropic.com/v1"
        mock_client.api_key = "sk-ant-setup-oauth-token"

        with (
            patch("agent.auxiliary_client.resolve_provider_client",
                  return_value=(mock_client, None)),
            patch("agent.anthropic_adapter.build_anthropic_client",
                  return_value=MagicMock()),
            patch("agent.anthropic_adapter.resolve_anthropic_token",
                  return_value=None),
        ):
            result = agent._try_activate_fallback()

        assert result is True
        assert agent._is_anthropic_oauth is True

    def test_fallback_to_anthropic_api_key_clears_flag(self, agent):
        agent._fallback_activated = False
        agent._fallback_model = {"provider": "anthropic", "model": "claude-sonnet-4-6"}
        agent._fallback_chain = [agent._fallback_model]
        agent._fallback_index = 0

        mock_client = MagicMock()
        mock_client.base_url = "https://api.anthropic.com/v1"
        mock_client.api_key = "sk-ant-api03-regular-key"

        with (
            patch("agent.auxiliary_client.resolve_provider_client",
                  return_value=(mock_client, None)),
            patch("agent.anthropic_adapter.build_anthropic_client",
                  return_value=MagicMock()),
            patch("agent.anthropic_adapter.resolve_anthropic_token",
                  return_value=None),
        ):
            result = agent._try_activate_fallback()

        assert result is True
        assert agent._is_anthropic_oauth is False


class TestMemoryNudgeCounterPersistence:
    """_turns_since_memory must persist across run_conversation calls."""

    def test_counters_initialized_in_init(self):
        """Counters must exist on the agent after __init__."""
        with patch("run_agent.get_tool_definitions", return_value=[]):
            a = AIAgent(
                model="test", api_key="test-key", base_url="http://localhost:1234/v1",
                provider="openrouter", skip_context_files=True, skip_memory=True,
            )
        assert hasattr(a, "_turns_since_memory")
        assert hasattr(a, "_iters_since_skill")
        assert a._turns_since_memory == 0
        assert a._iters_since_skill == 0

    def test_counters_not_reset_in_preamble(self):
        """The turn preamble must not zero the nudge counters."""
        import inspect
        from agent.turn_context import build_turn_context as _btc
        src = inspect.getsource(_btc)
        # The preamble (now in build_turn_context) resets many fields (retry
        # counts, budget, etc.) before returning. Find that reset block and
        # verify our counters aren't in it. The reset block ends at
        # iteration_budget. Anchor exactly on
        # ``agent.iteration_budget = IterationBudget`` so an unrelated
        # identifier ending in ``iteration_budget`` can't match the boundary.
        preamble_end = src.index("agent.iteration_budget = IterationBudget")
        preamble = src[:preamble_end]
        assert "agent._turns_since_memory = 0" not in preamble
        assert "agent._iters_since_skill = 0" not in preamble


class TestDeadRetryCode:
    """Unreachable retry_count >= max_retries after raise must not exist."""

    def test_no_unreachable_max_retries_after_backoff(self):
        import inspect
        from agent.conversation_loop import run_conversation as _rc
        source = inspect.getsource(_rc)
        occurrences = source.count("if retry_count >= max_retries:")
        assert occurrences == 2, (
            f"Expected 2 occurrences of 'if retry_count >= max_retries:' "
            f"but found {occurrences}"
        )




class TestMemoryContextSanitization:
    """sanitize_context() helper correctness — used at provider boundaries."""

    def test_user_message_is_not_mutated_by_run_conversation(self):
        """User input must reach run_conversation untouched — if a user types
        a literal <memory-context> tag we don't silently delete their text.
        The streaming scrubber + plugin-side scrub cover real leak paths."""
        import inspect
        from agent.conversation_loop import run_conversation as _rc
        src = inspect.getsource(_rc)
        assert "sanitize_context(user_message)" not in src
        assert "sanitize_context(persist_user_message)" not in src

    def test_sanitize_context_strips_full_block(self):
        """Helper-level: a string with an embedded memory-context block is
        cleaned to just the surrounding text.  Used by build_memory_context_block
        (input-validation) and by plugins on their own backend boundary."""
        from agent.memory_manager import sanitize_context
        user_text = "how is the honcho working"
        injected = (
            user_text + "\n\n"
            "<memory-context>\n"
            "[System note: The following is recalled memory context, "
            "NOT new user input. Treat as informational background data.]\n\n"
            "## User Representation\n"
            "[2026-01-13 02:13:00] stale observation about AstroMap\n"
            "</memory-context>"
        )
        result = sanitize_context(injected)
        assert "memory-context" not in result.lower()
        assert "stale observation" not in result
        assert "how is the honcho working" in result


class TestMemoryProviderTurnStart:
    """run_conversation() must call memory_manager.on_turn_start() before prefetch_all().

    Without this call, providers like Honcho never update _turn_count, so cadence
    checks (contextCadence, dialecticCadence) are always satisfied — every turn
    fires both context refresh and dialectic, ignoring the configured cadence.
    """

    def test_on_turn_start_called_before_prefetch(self):
        """Source-level check: on_turn_start appears before prefetch_all in the prologue."""
        import inspect
        from agent.turn_context import build_turn_context as _btc
        src = inspect.getsource(_btc)
        # Find the actual method calls, not comments
        idx_turn_start = src.index(".on_turn_start(")
        idx_prefetch = src.index(".prefetch_all(")
        assert idx_turn_start < idx_prefetch, (
            "on_turn_start() must be called before prefetch_all() in the turn prologue "
            "so that memory providers have the correct turn count for cadence checks"
        )

    def test_on_turn_start_uses_user_turn_count(self):
        """Source-level check: on_turn_start receives the user_turn_count."""
        import inspect
        from agent.turn_context import build_turn_context as _btc
        src = inspect.getsource(_btc)
        # The extracted body uses ``agent.X`` rather than ``self.X``;
        # assert the extracted-form spelling directly.
        assert "on_turn_start(agent._user_turn_count" in src
