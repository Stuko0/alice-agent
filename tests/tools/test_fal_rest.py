"""Direct FAL.ai queue REST client (no fal-client SDK)."""

import json
from unittest.mock import patch

import pytest

import tools.fal_rest as fr


class _FakeResponse:
    def __init__(self, payload=None, content=None, status=200):
        self._payload = payload
        self.content = content if content is not None else (
            json.dumps(payload).encode() if payload is not None else b""
        )
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    def json(self):
        return self._payload or {}


class _FakeClient:
    def __init__(self, responses, calls):
        self._responses = iter(responses)
        self._calls = calls

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, json=None):
        self._calls.append(("POST", url, json))
        return next(self._responses)

    def get(self, url):
        self._calls.append(("GET", url, None))
        return next(self._responses)


def test_fal_rest_submit_polls_and_returns_result(monkeypatch):
    monkeypatch.setenv("FAL_KEY", "id:secret")
    monkeypatch.setattr(fr.time, "sleep", lambda _s: None)
    calls = []
    responses = [
        _FakeResponse({"request_id": "req-1",
                       "status_url": "https://queue.fal.run/fal-ai/x/requests/req-1/status",
                       "response_url": "https://queue.fal.run/fal-ai/x/requests/req-1"}),
        _FakeResponse({"status": "IN_QUEUE"}),
        _FakeResponse({"status": "COMPLETED"}),
        _FakeResponse({"images": [{"url": "https://cdn/1.png"}]}),
    ]
    with patch.object(fr.httpx, "Client", lambda **kw: _FakeClient(responses, calls)):
        handle = fr.FALRestClient().submit("fal-ai/x", {"prompt": "hello"})
        result = handle.get()
    assert result == {"images": [{"url": "https://cdn/1.png"}]}
    assert calls[0][0] == "POST" and calls[0][1] == "https://queue.fal.run/fal-ai/x"
    assert calls[1][1].endswith("/status")


def test_fal_rest_requires_key(monkeypatch):
    monkeypatch.delenv("FAL_KEY", raising=False)
    with pytest.raises(fr.FALRestError, match="FAL_KEY"):
        fr.FALRestClient().submit("fal-ai/x", {})


def test_fal_rest_raises_on_failed_request(monkeypatch):
    monkeypatch.setenv("FAL_KEY", "id:secret")
    monkeypatch.setattr(fr.time, "sleep", lambda _s: None)
    calls = []
    responses = [
        _FakeResponse({"request_id": "req-2",
                       "status_url": "https://queue.fal.run/fal-ai/x/requests/req-2/status",
                       "response_url": "https://queue.fal.run/fal-ai/x/requests/req-2"}),
        _FakeResponse({"status": "FAILED", "error": "bad prompt"}),
    ]
    with patch.object(fr.httpx, "Client", lambda **kw: _FakeClient(responses, calls)):
        handle = fr.FALRestClient().submit("fal-ai/x", {})
        with pytest.raises(fr.FALRestError, match="bad prompt"):
            handle.get()


def test_image_tool_uses_direct_rest_when_opted_in(monkeypatch):
    import tools.image_generation_tool as img

    monkeypatch.setenv("FAL_DIRECT_REST", "true")
    seen = {}

    class _FakeRest:
        def submit(self, endpoint, arguments, headers=None):
            seen.update({"endpoint": endpoint, "arguments": arguments})
            return "rest-handle"

    monkeypatch.setattr("tools.fal_rest.FALRestClient", lambda: _FakeRest())
    monkeypatch.setattr(img, "_resolve_managed_fal_gateway", lambda: None)
    assert img._submit_fal_request("fal-ai/x", {"prompt": "hi"}) == "rest-handle"
    assert seen["endpoint"] == "fal-ai/x"
