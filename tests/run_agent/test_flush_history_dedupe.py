"""P0 regression: a resumed session must not re-insert its whole history.

The replay bug: `_flush_messages_to_session_db` recognised already-persisted
history by object identity (`id(msg)`). On resume the transcript is rehydrated
as fresh dicts, so every turn re-wrote the entire conversation. One real
session ended with 5,343 tool rows for 129 distinct tool calls.

These tests call the method on a bare agent shell (no model, no loop) with a
recording DB double.
"""

from run_agent import AIAgent


class FakeDB:
    def __init__(self):
        self.rows = []

    def append_message(self, **kwargs):
        self.rows.append(kwargs)


def make_agent():
    agent = object.__new__(AIAgent)
    agent._session_db = FakeDB()
    agent._session_db_created = True
    agent.session_id = "s1"
    agent._last_flushed_db_idx = 0
    agent._flushed_db_message_ids = set()
    agent._flushed_db_message_session_id = None
    agent._apply_persist_user_message_override = lambda messages: None
    agent._ensure_db_session = lambda: None
    return agent


def user(text):
    return {"content": text, "role": "user"}


def assistant(text=None, tool_calls=None):
    msg = {"content": text, "role": "assistant"}
    if tool_calls is not None:
        msg["tool_calls"] = tool_calls
    return msg


def tool_result(call_id, text):
    return {"content": text, "role": "tool", "tool_call_id": call_id}


HISTORY = [
    user("hola"),
    assistant(tool_calls=[{"function": {"arguments": "{}", "name": "terminal"}, "id": "call-1"}]),
    tool_result("call-1", "ok"),
    assistant("listo")
]


def test_history_prefix_is_not_rewritten():
    agent = make_agent()
    messages = list(HISTORY) + [user("nuevo")]

    agent._flush_messages_to_session_db(messages, list(HISTORY))

    assert [row["content"] for row in agent._session_db.rows] == ["nuevo"]


def test_rehydrated_history_is_skipped_across_turns():
    """Copies, not the same dicts: the identity check used to miss these."""
    agent = make_agent()

    for turn in range(2):
        history = [dict(message) for message in HISTORY]
        messages = history + [user(f"turno {turn}")]
        agent._flush_messages_to_session_db(messages, history)
        agent._last_flushed_db_idx = len(messages)

    assert [row["content"] for row in agent._session_db.rows] == ["turno 0", "turno 1"]


def test_a_genuinely_repeated_message_is_still_written():
    agent = make_agent()
    history = [user("hola")]

    agent._flush_messages_to_session_db(history + [user("hola")], history)

    # The prefix match consumes exactly one occurrence; the new one is kept.
    assert len(agent._session_db.rows) == 1
    assert agent._session_db.rows[0]["content"] == "hola"


def test_assistant_tool_calls_are_distinguished_by_signature():
    agent = make_agent()
    history = [assistant(tool_calls=[{"function": {"name": "a"}, "id": "call-a"}])]
    messages = [assistant(tool_calls=[{"function": {"name": "b"}, "id": "call-b"}])]

    agent._flush_messages_to_session_db(messages, history)

    assert len(agent._session_db.rows) == 1


def test_repaired_history_still_persists_the_new_tail():
    agent = make_agent()
    repaired = [dict(message) for message in HISTORY]
    repaired[1]["content"] = "reparado"
    messages = repaired + [user("cola")]

    agent._flush_messages_to_session_db(messages, repaired)

    assert "cola" in [row["content"] for row in agent._session_db.rows]
