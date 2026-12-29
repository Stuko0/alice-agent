"""XDG Desktop Portal backend selection and D-Bus input behavior."""

import base64
from unittest.mock import patch

import tools.computer_use.portal_backend as pb
import tools.computer_use.tool as cu


def test_portal_available_requires_both_interfaces():
    with patch.object(pb, "portal_interfaces", return_value={pb.REMOTE_DESKTOP_IFACE}):
        assert pb.portal_available() is False
    with patch.object(
        pb, "portal_interfaces",
        return_value={pb.REMOTE_DESKTOP_IFACE, pb.SCREEN_CAST_IFACE},
    ):
        assert pb.portal_available() is True


def test_portal_backend_reports_honest_capabilities():
    backend = pb.XDGPortalBackend()
    caps = backend.capabilities()
    assert caps["platform"] == "linux"
    assert caps["background_input"] is False
    assert caps["input"] == "portal-remotedesktop"


def test_portal_start_requires_interfaces():
    with patch.object(pb, "portal_available", return_value=False):
        try:
            pb.XDGPortalBackend().start()
        except RuntimeError as exc:
            assert "RemoteDesktop" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_portal_rejects_unstarted_input():
    try:
        pb.XDGPortalBackend().click(x=10, y=20)
    except RuntimeError as exc:
        assert "start()" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_portal_click_and_key_call_remotedesktop(monkeypatch, tmp_path):
    calls = []

    def fake_call(interface, method, *args, **kwargs):
        calls.append((method, args))
        if method == "CreateSession":
            return "('/org/freedesktop/portal/desktop/session/alice',)"
        if method == "Screenshot":
            img = tmp_path / "shot.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\n")
            return f"('{img.as_uri()}',)"
        return "()"

    monkeypatch.setattr(pb, "portal_available", lambda: True)
    monkeypatch.setattr(pb, "_gdbus_call", fake_call)
    backend = pb.XDGPortalBackend()
    backend.start()
    assert any(m == "SelectDevices" for m, _ in calls)
    assert backend.click(x=10, y=20).ok
    assert ("NotifyMotion", ("/org/freedesktop/portal/desktop/session/alice", "10", "20")) in calls
    assert backend.key("ctrl+s").ok
    assert any(m == "NotifyKey" and "Control_L" in a for m, a in calls)
    cap = backend.capture(mode="vision")
    assert base64.b64decode(cap.png_b64).startswith(b"\x89PNG")
    backend.stop()


def test_explicit_portal_backend_selection():
    cu.reset_backend_for_tests()
    with patch.dict("os.environ", {"ALICE_COMPUTER_USE_BACKEND": "portal"}):
        assert cu._configured_backend_name() == "portal"
    cu.reset_backend_for_tests()
