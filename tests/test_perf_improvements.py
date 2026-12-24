"""Contract tests for the performance work: same behavior, less work.

These assert relationships (identical rows, bounded payloads, cache reuse),
not snapshots of current timings.
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import pytest


def test_session_db_batch_matches_per_message_rows():
    from alice_state import SessionDB

    with tempfile.TemporaryDirectory() as d:
        a = SessionDB(db_path=Path(d) / "a.db")
        b = SessionDB(db_path=Path(d) / "b.db")
        rows = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "ok",
             "tool_calls": [{"name": "read_file", "arguments": "{}"}]},
            {"role": "tool", "content": "world", "tool_call_id": "c1"},
        ]
        a.create_session("s", "test")
        b.create_session("s", "test")
        for row in rows:
            a.append_message("s", **row)
        with b.batch():
            for row in rows:
                b.append_message("s", **row)

        def normalize(db):
            return [
                {k: v for k, v in m.items() if k != "timestamp"}
                for m in db.get_messages("s")
            ]

        assert normalize(a) == normalize(b)
        assert len(a.get_messages("s")) == len(b.get_messages("s")) == 3


def test_session_db_uses_wal_normal_synchronous():
    from alice_state import SessionDB

    with tempfile.TemporaryDirectory() as d:
        db = SessionDB(db_path=Path(d) / "s.db")
        assert db._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        # 1 == NORMAL: durable across process crash without fsync per message.
        assert db._conn.execute("PRAGMA synchronous").fetchone()[0] == 1


def test_trigram_index_skips_tool_payloads_by_default():
    from alice_state import SessionDB, _trigram_indexes_tool_outputs

    if _trigram_indexes_tool_outputs():
        pytest.skip("trigram tool-output indexing explicitly enabled")
    with tempfile.TemporaryDirectory() as d:
        db = SessionDB(db_path=Path(d) / "s.db")
        db.create_session("s", "test")
        db.append_messages("s", [
            {"role": "user", "content": "你好世界"},
            {"role": "tool", "content": "工具输出 ZZTOOLMARKER " * 100},
        ])
        # External-content FTS returns a row per content row on a plain
        # SELECT, so verify via MATCH: tool-only text must not be indexed.
        hits = db._conn.execute(
            "SELECT rowid FROM messages_fts_trigram "
            "WHERE messages_fts_trigram MATCH ?", ('"工具输出"',)
        ).fetchall()
        assert not hits
        user_hits = db._conn.execute(
            "SELECT rowid FROM messages_fts_trigram "
            "WHERE messages_fts_trigram MATCH ?", ('"你好世界"',)
        ).fetchall()
        assert len(user_hits) == 1
        # The base FTS index still covers tool messages.
        base_hits = db._conn.execute(
            "SELECT rowid FROM messages_fts WHERE messages_fts MATCH ?",
            ('ZZTOOLMARKER',),
        ).fetchall()
        assert len(base_hits) == 1


def test_fts_external_content_migration_and_rollback():
    """Inline -> external content must preserve search and be reversible."""
    import sqlite3
    from alice_state import SessionDB

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "s.db"
        seed = SessionDB(db_path=path)
        seed.create_session("s", "test")
        seed.append_message("s", "user", "hola mundo")
        seed._conn.close()

        raw = sqlite3.connect(path)
        raw.executescript(
            "DROP TRIGGER IF EXISTS messages_fts_insert;"
            "DROP TRIGGER IF EXISTS messages_fts_delete;"
            "DROP TRIGGER IF EXISTS messages_fts_update;"
            "DROP TABLE messages_fts;"
            "CREATE VIRTUAL TABLE messages_fts USING fts5(content);"
            "CREATE TRIGGER messages_fts_insert AFTER INSERT ON messages BEGIN "
            "INSERT INTO messages_fts(rowid, content) VALUES(new.id, COALESCE(new.content,'')); END;"
            "CREATE TRIGGER messages_fts_delete AFTER DELETE ON messages BEGIN "
            "DELETE FROM messages_fts WHERE rowid=old.id; END;"
            "CREATE TRIGGER messages_fts_update AFTER UPDATE ON messages BEGIN "
            "DELETE FROM messages_fts WHERE rowid=old.id; "
            "INSERT INTO messages_fts(rowid, content) VALUES(new.id, COALESCE(new.content,'')); END;"
        )
        raw.commit()
        raw.close()

        db = SessionDB(db_path=path)
        ddl = db._conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='messages_fts'"
        ).fetchone()[0]
        assert "content='messages'" in ddl
        assert not [
            r[0] for r in db._conn.execute(
                "SELECT name FROM sqlite_master WHERE name LIKE 'messages_fts%_content'"
            )
        ]
        assert len(db.search_messages("hola")) == 1
        db.append_message("s", "user", "otro texto")
        assert len(db.search_messages("otro")) == 1

        assert db.rollback_fts_external_content() is True
        assert [
            r[0] for r in db._conn.execute(
                "SELECT name FROM sqlite_master WHERE name LIKE 'messages_fts%_content'"
            )
        ]
        assert len(db.search_messages("otro")) == 1


def test_token_count_update_is_one_transaction():
    from alice_state import SessionDB

    with tempfile.TemporaryDirectory() as d:
        db = SessionDB(db_path=Path(d) / "s.db")
        db.create_session("s", "test")
        commits = []
        original = db._execute_write

        def counting(fn):
            commits.append(1)
            return original(fn)

        db._execute_write = counting
        db.update_token_counts("s", input_tokens=3, api_call_count=1)
        assert len(commits) == 1


def test_delta_coalescer_batches_chunks(monkeypatch):
    import tui_gateway.server as server

    emitted = []
    monkeypatch.setattr(server, "_emit", lambda event, sid, payload: emitted.append(payload))
    coalescer = server._DeltaCoalescer("sid", interval=0.002)
    for chunk in ("a", "b", "c"):
        coalescer.feed(chunk)
    coalescer.flush()
    assert emitted == [{"text": "abc"}]


def test_compact_tool_args_keeps_small_payloads_and_todos():
    from tui_gateway.server import _compact_tool_args_for_event

    small = {"path": "a.py"}
    assert _compact_tool_args_for_event(small) is small
    big = {"content": "x" * 5000, "todos": [{"text": "step"}]}
    compacted = _compact_tool_args_for_event(big)
    assert len(compacted["content"]) < 300
    assert compacted["todos"] == big["todos"]
    assert len(json.dumps(compacted)) < 2048


def test_validated_tool_call_ids_skip_repeated_json_loads():
    from agent.agent_runtime_helpers import sanitize_tool_call_arguments

    tc = {"id": "c1", "function": {"name": "f", "arguments": '{"a": 1}'}}
    messages = [{"role": "assistant", "tool_calls": [tc]}]
    validated: set = set()
    calls = []
    real_loads = json.loads

    def counting_loads(text, *a, **kw):
        calls.append(text)
        return real_loads(text, *a, **kw)

    import agent.agent_runtime_helpers as helpers
    original = helpers.json.loads
    helpers.json.loads = counting_loads
    try:
        assert sanitize_tool_call_arguments(messages, validated_ids=validated) == 0
        first = len(calls)
        assert first >= 1
        calls.clear()
        assert sanitize_tool_call_arguments(messages, validated_ids=validated) == 0
        assert calls == []
    finally:
        helpers.json.loads = original


def test_prefetch_respects_deadline():
    from agent.memory_manager import MemoryManager
    from tests.agent.test_memory_provider import FakeMemoryProvider

    provider = FakeMemoryProvider("slow")
    original = provider.prefetch

    def slow(*args, **kwargs):
        time.sleep(0.6)
        return original(*args, **kwargs)

    provider.prefetch = slow
    manager = MemoryManager()
    manager.add_provider(provider)
    started = time.perf_counter()
    result = manager.prefetch_all("hello")
    assert (time.perf_counter() - started) < 0.5
    assert result == ""


def test_tool_module_manifest_reused(monkeypatch):
    from tools import registry

    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        (p / "a.py").write_text("from tools.registry import registry\nregistry.register(name='x')\n")
        first = registry._tool_module_manifest(p, sorted(p.glob("*.py")))
        calls = []
        original = registry._module_registers_tools

        def counting(path):
            calls.append(path)
            return original(path)

        monkeypatch.setattr(registry, "_module_registers_tools", counting)
        second = registry._tool_module_manifest(p, sorted(p.glob("*.py")))
        assert first == second
        assert calls == []
