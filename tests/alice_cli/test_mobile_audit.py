"""Audit trail for actions performed from the paired Alice Mobile app."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from alice_cli import mobile_audit as audit  # noqa: E402


DEVICE = {"id": "dev_abc", "name": "Pixel 9", "scopes": ["read", "prompt"]}


@pytest.fixture(autouse=True)
def temp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    monkeypatch.setattr(audit, "_session_map", audit.OrderedDict())
    return tmp_path


def _req(method, **params):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


def test_anonymous_and_desktop_requests_are_not_recorded(temp_home):
    audit.record_request(None, _req("prompt.submit", text="hi"))
    audit.record_request({}, _req("prompt.submit", text="hi"))
    audit.record_request({"name": "no id"}, _req("prompt.submit", text="hi"))

    assert audit.read_audit() == []
    assert not (temp_home / "mobile_audit.jsonl").exists()


def test_unlisted_methods_are_ignored(temp_home):
    audit.record_request(DEVICE, _req("devices.list"))

    assert audit.read_audit() == []


def test_prompt_keeps_a_bounded_preview_not_the_whole_text(temp_home):
    text = "x" * 500
    audit.record_request(DEVICE, _req("prompt.submit", text=text), peer="10.0.0.5")

    entry = audit.read_audit()[0]
    assert entry["action"] == "prompt"
    assert entry["detail"]["chars"] == 500
    assert entry["detail"]["preview"].endswith("…")
    assert len(entry["detail"]["preview"]) <= 121
    assert entry["device_id"] == DEVICE["id"]
    assert entry["device_name"] == DEVICE["name"]
    assert entry["peer"] == "10.0.0.5"


def test_sensitive_answers_never_store_the_value(temp_home):
    for method in ("sudo.respond", "secret.respond", "clarify.respond"):
        audit.record_request(DEVICE, _req(method, password="hunter2", value="hunter2"))

    raw = (temp_home / "mobile_audit.jsonl").read_text()
    assert "hunter2" not in raw
    for entry in audit.read_audit():
        assert entry["detail"] == {"provided": True}


def test_approval_keeps_the_choice(temp_home):
    audit.record_request(DEVICE, _req("approval.respond", choice="approve", all=True))

    detail = audit.read_audit()[0]["detail"]
    assert detail == {"choice": "approve", "all": True}


def test_images_keep_only_the_file_name(temp_home):
    audit.record_request(DEVICE, _req("image.attach", path="/home/u/secret/shots/a.png"))

    assert audit.read_audit()[0]["detail"]["name"] == "a.png"


def test_session_id_is_translated_to_the_stored_id(temp_home):
    audit.remember_session("live-1", "stored-9")
    audit.record_request(DEVICE, _req("session.resume", session_id="live-1"))

    entry = audit.read_audit()[0]
    assert entry["session_id"] == "live-1"
    assert entry["stored_session_id"] == "stored-9"
    assert audit.resolve_session("unknown") == "unknown"


def test_read_is_newest_first_and_filters(temp_home):
    audit.record_request({"id": "dev_1", "name": "A"}, _req("prompt.submit", text="one"))
    audit.record_request({"id": "dev_2", "name": "B"}, _req("prompt.submit", text="two"))
    audit.record_request({"id": "dev_1", "name": "A"}, _req("session.delete", session_id="s1"))

    assert [e["device_id"] for e in audit.read_audit()] == ["dev_1", "dev_2", "dev_1"]
    assert [e["device_id"] for e in audit.read_audit(device_id="dev_1")] == ["dev_1", "dev_1"]
    assert [e["action"] for e in audit.read_audit(session_id="s1")] == ["session.delete"]
    assert len(audit.read_audit(limit=1)) == 1


def test_stats_group_by_action_and_device(temp_home):
    audit.record_request({"id": "dev_1", "name": "A"}, _req("prompt.submit", text="one"))
    audit.record_request({"id": "dev_1", "name": "A"}, _req("approval.respond", choice="deny"))
    audit.record_request({"id": "dev_2", "name": "B"}, _req("prompt.submit", text="two"))

    stats = audit.audit_stats(audit.read_audit())
    assert stats["total"] == 3
    assert stats["by_action"]["prompt"] == 2
    assert stats["by_device"] == {"A": 2, "B": 1}


def test_corrupt_lines_are_skipped(temp_home):
    path = temp_home / "mobile_audit.jsonl"
    path.write_text('not json\n{"ts": 1, "action": "prompt"}\n\n')

    entries = audit.read_audit()

    assert [e["action"] for e in entries] == ["prompt"]


def test_rotation_keeps_the_file_bounded(temp_home, monkeypatch):
    monkeypatch.setattr(audit, "AUDIT_MAX_BYTES", 200)
    for i in range(10):
        audit.record_request(DEVICE, _req("prompt.submit", text=str(i)))

    path = temp_home / "mobile_audit.jsonl"
    assert path.exists()
    assert path.with_suffix(".jsonl.1").exists()
    assert path.stat().st_size <= 2000


def test_never_raises_when_the_home_is_unwritable(temp_home, monkeypatch):
    def boom(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(audit.Path, "open", boom, raising=False)
    audit.record_request(DEVICE, _req("prompt.submit", text="hi"))  # must not raise


def test_entries_are_json_lines(temp_home):
    audit.record_request(DEVICE, _req("prompt.submit", text="hola"))

    lines = (temp_home / "mobile_audit.jsonl").read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["action"] == "prompt"
