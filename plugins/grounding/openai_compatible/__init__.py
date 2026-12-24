"""OpenAI-compatible vision grounding provider.

Works with any /chat/completions endpoint that accepts an image_url data URL:
OpenCUA served with vLLM, UI-TARS, Qwen-VL, or a hosted vision model.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, Optional

from plugins.grounding import GroundingProvider

logger = logging.getLogger(__name__)

_SYSTEM = """You are a GUI grounding model. Given a screenshot and a target
description, return ONLY a JSON object with normalised coordinates:
{"x": <0-1000>, "y": <0-1000>, "label": "<what you pointed at>"}.
x=0 is the left edge, y=0 the top edge. Do not explain."""


def _cfg() -> Dict[str, str]:
    from alice_cli.config import load_config_readonly

    cu = (load_config_readonly() or {}).get("computer_use") or {}
    cfg = cu.get("grounding") or {}
    return {
        "model": str(cfg.get("model") or ""),
        "base_url": str(cfg.get("base_url") or ""),
        "api_key_env": str(cfg.get("api_key_env") or ""),
    }


def _parse_coords(text: str) -> Optional[tuple]:
    match = re.search(r"\{[^{}]*\}", text or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        x = max(0, min(1000, int(float(data.get("x")))))
        y = max(0, min(1000, int(float(data.get("y")))))
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    return x, y, str(data.get("label") or "")[:120]


class Provider(GroundingProvider):
    name = "openai_compatible"
    description = "Ground GUI targets via an OpenAI-compatible vision endpoint"

    def is_available(self) -> bool:
        cfg = _cfg()
        return bool(cfg["model"] and cfg["base_url"])

    def ground(
        self, target: str, png_b64: str, *, width: int, height: int
    ) -> Optional[Dict[str, Any]]:
        if not self.is_available() or not png_b64 or not target:
            return None
        cfg = _cfg()
        api_key = os.environ.get(cfg["api_key_env"], "") if cfg["api_key_env"] else ""
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": cfg["model"],
            "messages": [
                {"role": "system", "content": _SYSTEM},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{png_b64}"},
                        },
                        {"type": "text", "text": f"Target: {target}"},
                    ],
                },
            ],
            "max_tokens": 128,
            "temperature": 0,
        }
        try:
            import urllib.request

            url = cfg["base_url"].rstrip("/")
            if not url.endswith("/chat/completions"):
                url += "/chat/completions"
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"), headers=headers
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            coords = _parse_coords(content if isinstance(content, str) else str(content))
            if coords is None:
                return None
            nx, ny, label = coords
            return {
                "x": round(nx / 1000 * width),
                "y": round(ny / 1000 * height),
                "normalized": [nx, ny],
                "label": label,
                "model": cfg["model"],
            }
        except Exception as exc:
            logger.debug("grounding call failed: %s", exc)
            return None
