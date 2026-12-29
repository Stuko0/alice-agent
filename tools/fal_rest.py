"""Direct FAL.ai queue REST client (no ``fal-client`` SDK required).

Implements the minimal ``submit(...).get()`` contract used by Alice's image
and video generation backends over ``httpx``:

1. ``POST https://queue.fal.run/<endpoint>`` with JSON arguments returns
   ``{"request_id": "...", "status_url": "...", "response_url": "...", ...}``.
2. Poll ``status_url`` until ``status == "COMPLETED"`` (or terminal failure).
3. ``GET response_url`` returns the final result dict.

Credentials come from ``FAL_KEY`` (``"<key_id>:<key_secret>"``) or the managed
gateway token passed in ``headers``. No extra Python dependency beyond the
core ``httpx``.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger(__name__)

QUEUE_BASE = "https://queue.fal.run"
DEFAULT_TIMEOUT_S = 600.0
POLL_INTERVAL_S = 1.5
_TERMINAL_FAILURES = {"CANCELLED", "FAILED", "EXPIRED"}


class FALRestError(RuntimeError):
    """Raised on FAL queue submission / polling / result failure."""


def fal_key() -> str:
    return os.getenv("FAL_KEY", "").strip()


class FALRestHandle:
    """Result handle with the same ``.get()`` interface as fal_client handles."""

    def __init__(self, submit_payload: Dict[str, Any], auth_headers: Dict[str, str]) -> None:
        self._payload = submit_payload
        self._headers = auth_headers
        self.request_id = str(submit_payload.get("request_id") or "")
        self.status_url = str(submit_payload.get("status_url") or "")
        self.response_url = str(submit_payload.get("response_url") or "")
        if not self.request_id:
            raise FALRestError("FAL queue response missing request_id")

    def _urls(self, endpoint: str) -> tuple[str, str]:
        base = QUEUE_BASE.rstrip("/")
        status = self.status_url or f"{base}/{endpoint.lstrip('/')}/requests/{self.request_id}/status"
        response = self.response_url or f"{base}/{endpoint.lstrip('/')}/requests/{self.request_id}"
        return status, response

    def get(self, timeout_s: float = DEFAULT_TIMEOUT_S) -> Dict[str, Any]:
        from tools.interrupt import is_interrupted

        status_url, response_url = self._urls(self._payload.get("_endpoint", ""))
        deadline = time.monotonic() + max(1.0, timeout_s)
        with httpx.Client(timeout=30.0, headers=self._headers) as client:
            while True:
                if is_interrupted():
                    raise FALRestError("Interrupted while waiting for FAL result")
                res = client.get(status_url)
                res.raise_for_status()
                data = res.json() if res.content else {}
                status = str(data.get("status") or "").upper()
                if status == "COMPLETED":
                    break
                if status in _TERMINAL_FAILURES or data.get("error"):
                    raise FALRestError(f"FAL request {self.request_id} {status}: {data.get('error') or data}")
                if time.monotonic() >= deadline:
                    raise FALRestError(f"Timed out waiting for FAL request {self.request_id}")
                time.sleep(POLL_INTERVAL_S)
            result = client.get(response_url)
            result.raise_for_status()
            return result.json() if result.content else {}


class FALRestClient:
    """Drop-in direct-REST replacement for ``fal_client.submit``."""

    def __init__(self, key: Optional[str] = None) -> None:
        self._key = key

    def _auth_headers(self, headers: Optional[Dict[str, str]]) -> Dict[str, str]:
        merged = {"Authorization": f"Key {self._key}"} if self._key else {}
        if headers:
            merged.update({str(k): str(v) for k, v in headers.items()})
        return merged

    def submit(
        self,
        endpoint: str,
        arguments: Dict[str, Any],
        headers: Optional[Dict[str, str]] = None,
    ) -> FALRestHandle:
        endpoint = endpoint.lstrip("/")
        if self._key is None:
            self._key = fal_key()
        if not self._key and not (headers or {}).get("Authorization"):
            raise FALRestError("FAL_KEY is required for direct FAL REST requests")
        url = f"{QUEUE_BASE}/{endpoint}"
        payload = {"_endpoint": endpoint}
        with httpx.Client(timeout=60.0, headers=self._auth_headers(headers)) as client:
            res = client.post(url, json=arguments or {})
            res.raise_for_status()
            data = res.json() if res.content else {}
            payload.update(data)
        return FALRestHandle(payload, self._auth_headers(headers))
