"""Device pairing (Alice Mobile) store, tokens and REST endpoints."""

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from alice_cli import device_pairing as dp  # noqa: E402


@pytest.fixture(autouse=True)
def clean_rate_limits():
    dp.reset_rate_limits()
    yield
    dp.reset_rate_limits()


class TestPairingStore:
    def test_code_is_single_use(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))

        created = dp.create_pairing(label="pixel")

        payload, error = dp.redeem_pairing(created["code"], device_name="Pixel 9")
        assert not error, error
        assert payload["device_id"].startswith("dev_")
        assert payload["device_token"]
        assert payload["scopes"] == ["read", "prompt", "approve"]

        again, error = dp.redeem_pairing(created["code"], device_name="Pixel 9")
        assert payload["device_token"] not in json.dumps(dp._load())
        assert again is None
        assert "expired" in error or "invalid" in error

    def test_codes_are_uppercase_and_unambiguous(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))

        code = dp.create_pairing()["code"]

        assert len(code) == dp.CODE_LEN
        assert set(code) <= set(dp.CODE_ALPHABET)
        for banned in "ILOU":
            assert banned not in code

    def test_hyphens_and_spaces_are_tolerated_when_typing(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        code = dp.create_pairing()["code"]
        typed = " ".join(code[:5] + "-" + code[5:])

        payload, error = dp.redeem_pairing(typed)

        assert not error and payload

    def test_expired_codes_are_rejected_and_pruned(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        created = dp.create_pairing(ttl=30)
        store = dp._load()
        for entry in store["pending"].values():
            entry["expires_at"] = time.time() - 1
        dp._save(store)

        payload, error = dp.redeem_pairing(created["code"])

        assert payload is None
        assert "expired" in error
        assert dp._load()["pending"] == {}

    def test_token_is_stored_hashed_and_verifies(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        code = dp.create_pairing()["code"]
        payload, _ = dp.redeem_pairing(code, device_name="Pixel")

        raw = (tmp_path / "mobile_devices.json").read_text()
        assert payload["device_token"] not in raw

        device = dp.verify_device_token(payload["device_token"])
        assert device["id"] == payload["device_id"]
        assert dp.verify_device_token("not-a-token") is None

    def test_revoke_and_list(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        a, _ = dp.redeem_pairing(dp.create_pairing()["code"], device_name="A")
        b, _ = dp.redeem_pairing(dp.create_pairing()["code"], device_name="B")

        assert {d["id"] for d in dp.list_devices()} == {a["device_id"], b["device_id"]}
        assert dp.revoke_device(a["device_id"]) is True
        assert dp.verify_device_token(a["device_token"]) is None
        assert dp.verify_device_token(b["device_token"]) is not None
        assert dp.revoke_device("dev_missing") is False
        assert dp.revoke_all_devices() == 1
        assert dp.list_devices() == []

    def test_rate_limit_blocks_after_five_attempts(self):
        for _ in range(dp._RATE_MAX):
            assert dp.check_rate_limit("1.2.3.4") is True

        assert dp.check_rate_limit("1.2.3.4") is False
        # A different client is unaffected.
        assert dp.check_rate_limit("5.6.7.8") is True

    def test_pair_link_round_trips(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        code = dp.create_pairing(profile="work")["code"]

        link = dp.build_pair_link("192.168.1.10", 9119, code, profile="work")

        assert link.startswith("alice://pair?v=1&")
        assert f"code={code}" in link
        assert "host=192.168.1.10" in link
        assert "port=9119" in link
        assert "profile=work" in link

    def test_dashboard_port_file_is_read(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(json.dumps({"host": "0.0.0.0", "port": 4321}))

        assert dp.running_dashboard()["port"] == 4321

        (tmp_path / "dashboard.port").write_text("not json")
        assert dp.running_dashboard() is None

    def test_a_dead_pid_is_not_advertised(self, tmp_path, monkeypatch):
        # The usual way a QR ends up pointing at a dead port: the dashboard
        # exited but left its port file behind.
        import subprocess

        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "0.0.0.0", "port": 4321, "pid": proc.pid})
        )

        assert dp.running_dashboard() is None
        assert dp.pairing_target()["reachable"] is False
        assert dp.pairing_target()["reason"] == "no_dashboard"

    def test_a_stale_file_falls_back_to_this_process_bind(self, tmp_path, monkeypatch):
        # The desktop's Mobile section calls pair.create inside the backend
        # process: even with a stale file, its own bind is the truth.
        import subprocess
        import types

        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "0.0.0.0", "port": 9119, "pid": proc.pid})
        )
        fake = types.SimpleNamespace(
            app=types.SimpleNamespace(
                state=types.SimpleNamespace(bound_host="127.0.0.1", bound_port=45017)
            )
        )
        monkeypatch.setitem(sys.modules, "alice_cli.web_server", fake)

        target = dp.pairing_target()

        assert target["port"] == 45017
        assert target["reachable"] is False
        assert target["reason"] == "loopback"

    def test_a_live_file_wins_over_this_process(self, tmp_path, monkeypatch):
        # A LAN server started for pairing must win while it is alive.
        import os
        import types

        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "0.0.0.0", "port": 9119, "pid": os.getpid()})
        )
        fake = types.SimpleNamespace(
            app=types.SimpleNamespace(
                state=types.SimpleNamespace(bound_host="127.0.0.1", bound_port=45017)
            )
        )
        monkeypatch.setitem(sys.modules, "alice_cli.web_server", fake)

        assert dp.pairing_target()["port"] == 9119

    def test_a_live_pid_is_trusted(self, tmp_path, monkeypatch):
        import os

        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "0.0.0.0", "port": 4321, "pid": os.getpid()})
        )

        assert dp.running_dashboard()["port"] == 4321


class TestPairEndpoints:
    @pytest.fixture
    def client(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        from starlette.testclient import TestClient

        from alice_cli import web_server

        return TestClient(web_server.app)

    def test_redeem_returns_a_device_token(self, client, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        code = dp.create_pairing()["code"]

        response = client.post(
            "/api/pair", json={"code": code, "device_name": "Pixel 9", "scopes": ["read"]}
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True
        assert body["protocol"] == 1
        assert body["ws_path"] == "/api/ws"
        assert body["device_token"]
        assert body["scopes"] == ["read"]

    def test_redeem_rejects_bad_codes(self, client):
        response = client.post("/api/pair", json={"code": "AAAAAAAAAA"})

        assert response.status_code == 401
        assert response.json()["ok"] is False

    def test_redeem_is_rate_limited(self, client):
        statuses = [
            client.post("/api/pair", json={"code": "BBBBBBBBBB"}).status_code
            for _ in range(dp._RATE_MAX + 1)
        ]

        assert statuses[: dp._RATE_MAX] == [401] * dp._RATE_MAX
        assert statuses[-1] == 429

    def test_me_requires_a_device_token(self, client, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        payload, _ = dp.redeem_pairing(dp.create_pairing()["code"], device_name="Pixel")

        unauthorized = client.get("/api/pair/me")
        assert unauthorized.status_code == 401

        response = client.get(
            "/api/pair/me", headers={"Authorization": f"Bearer {payload['device_token']}"}
        )
        assert response.status_code == 200
        assert response.json()["device"]["name"] == "Pixel"

    def test_revoke_self(self, client, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        payload, _ = dp.redeem_pairing(dp.create_pairing()["code"], device_name="Pixel")
        headers = {"Authorization": f"Bearer {payload['device_token']}"}

        response = client.post("/api/pair/revoke", headers=headers)

        assert response.status_code == 200
        assert dp.verify_device_token(payload["device_token"]) is None

    def test_upload_requires_auth_and_stores_the_file(self, client, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        payload, _ = dp.redeem_pairing(dp.create_pairing()["code"], device_name="Pixel")
        headers = {"Authorization": f"Bearer {payload['device_token']}"}

        assert client.post("/api/upload?name=a.png", content=b"x").status_code == 401

        response = client.post("/api/upload?name=shot.png", content=b"PNGDATA", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["bytes"] == 7
        assert Path(body["path"]).read_bytes() == b"PNGDATA"
        assert Path(body["path"]).parent == tmp_path / "uploads"

        bad_type = client.post("/api/upload?name=x.exe", content=b"x", headers=headers)
        assert bad_type.status_code == 415


class TestPairingTarget:
    def test_loopback_bind_is_flagged_unreachable(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "127.0.0.1", "port": 9119})
        )

        target = dp.pairing_target()

        assert target["reachable"] is False
        assert target["port"] == 9119
        assert target["host"] and target["host"] not in {"127.0.0.1", "localhost"}
        assert target["reason"] == "loopback"
        assert "0.0.0.0" in target["warning"]
        assert "--insecure" not in target["warning"]
        # Never suggest rebinding the live backend's own loopback port.
        assert target["suggest_port"] == 9119
        assert " --port 9119" in target["warning"]

    def test_lan_bind_is_reachable(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "0.0.0.0", "port": 4321})
        )

        target = dp.pairing_target()

        assert target["reachable"] is True
        assert target["warning"] == ""
        assert target["port"] == 4321
        # A wildcard bind is not dialable: advertise the LAN address instead.
        assert target["host"] != "0.0.0.0"
        assert target["host"] == dp.local_ip()

    def test_specific_interface_is_advertised_as_is(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "10.0.0.7", "port": 9119})
        )

        target = dp.pairing_target()

        assert target["host"] == "10.0.0.7"
        assert target["reachable"] is True

    def test_explicit_host_wins_and_clears_the_warning(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "127.0.0.1", "port": 9119})
        )

        target = dp.pairing_target(host="alice.tailnet.ts.net", port=9443, tls=True)

        assert target == {
            "host": "alice.tailnet.ts.net",
            "port": 9443,
            "tls": True,
            "reachable": True,
            "warning": "",
            "reason": "",
            "suggest_port": 9443,
        }

    def test_no_running_dashboard_is_flagged(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))

        target = dp.pairing_target(port=9119)

        assert target["reachable"] is False
        assert "No running dashboard" in target["warning"]
        assert target["reason"] == "no_dashboard"


class TestQrRendering:
    def test_renders_an_svg_data_url(self):
        qr = dp.render_qr_data_url("alice://pair?v=1&code=ABC123")

        assert qr.startswith("data:image/svg+xml;base64,")
        import base64

        decoded = base64.b64decode(qr.split(",", 1)[1])
        assert b"<svg" in decoded

    def test_degrades_to_empty_without_qrcode(self, monkeypatch):
        import builtins

        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "qrcode" or name.startswith("qrcode."):
                raise ImportError("no qrcode")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)

        assert dp.render_qr_data_url("alice://pair?v=1&code=ABC123") == ""


class TestPairMobileCommand:
    def _args(self, **overrides):
        from types import SimpleNamespace

        base = dict(
            host="",
            port=0,
            tls=False,
            ttl=300,
            label="",
            profile="",
            json=False,
            no_qr=False,
        )
        base.update(overrides)
        return SimpleNamespace(**base)

    def test_loopback_bind_refuses_to_hand_out_a_dead_qr(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "127.0.0.1", "port": 45017})
        )

        assert dp.pair_mobile_command(self._args()) == 0

        out = capsys.readouterr().out
        assert "not reachable" in out
        # 45017 is the running loopback backend's port: telling the user to bind
        # 0.0.0.0 on it can only fail with EADDRINUSE, so suggest the default.
        assert "alice serve --host 0.0.0.0 --port 9119" in out
        assert "45017" not in out.split("Fix it")[1]
        assert "--insecure" not in out
        assert "alice://pair" not in out  # no link the phone cannot dial
        assert "Code (still valid" in out

    def test_explicit_host_pairs_even_on_a_loopback_bind(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "127.0.0.1", "port": 45017})
        )

        assert dp.pair_mobile_command(
            self._args(host="alice.example.ts.net", port=443, tls=True, no_qr=True)
        ) == 0

        out = capsys.readouterr().out
        assert "host=alice.example.ts.net" in out
        assert "port=443" in out
        assert "tls=1" in out
        assert "not reachable" not in out

    def test_json_mode_reports_reachability(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "127.0.0.1", "port": 9119})
        )

        assert dp.pair_mobile_command(self._args(json=True)) == 0

        payload = json.loads(capsys.readouterr().out)
        assert payload["reachable"] is False
        assert payload["reason"] == "loopback"
        assert payload["code"]

    def test_bind_all_prints_a_working_link(self, tmp_path, monkeypatch, capsys, monkeypatch_local_ip):
        monkeypatch.setenv("ALICE_HOME", str(tmp_path))
        (tmp_path / "dashboard.port").write_text(
            json.dumps({"host": "0.0.0.0", "port": 9119})
        )

        assert dp.pair_mobile_command(self._args(no_qr=True)) == 0

        out = capsys.readouterr().out
        assert "host=192.168.7.7" in out
        assert "Server:   http://192.168.7.7:9119" in out


@pytest.fixture
def monkeypatch_local_ip(monkeypatch):
    monkeypatch.setattr(dp, "local_ip", lambda: "192.168.7.7")
