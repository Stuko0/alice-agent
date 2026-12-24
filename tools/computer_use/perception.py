"""Screen perception sources for computer use.

AT-SPI gives us real widgets when an app exposes an accessibility tree, but
Electron/canvas apps often publish nothing useful.  This module adds two
pure-vision fallbacks — OmniParser v2 (icon/text detection + captions) and a
lightweight tesseract OCR — plus spatial deduplication so the SOM overlay does
not number the same control twice.

Everything here is optional: no third-party service is required, and a
failure returns an empty list so the caller keeps the AT-SPI tree.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

from tools.computer_use.backend import UIElement

logger = logging.getLogger(__name__)


def _ocr_elements(png_b64: str) -> List[UIElement]:
    """Tesseract TSV fallback: numbered text regions with screen-space bounds."""
    import csv
    import io

    if not shutil.which("tesseract"):
        return []
    try:
        raw = base64.b64decode(png_b64)
        with tempfile.NamedTemporaryFile(suffix=".png") as fh:
            fh.write(raw)
            fh.flush()
            proc = subprocess.run(
                ["tesseract", fh.name, "stdout", "tsv"],
                capture_output=True, text=True, timeout=10,
            )
        if proc.returncode != 0 or not proc.stdout:
            return []
        out: List[UIElement] = []
        for row in csv.DictReader(io.StringIO(proc.stdout), delimiter="\t"):
            text = (row.get("text") or "").strip()
            try:
                conf = float(row.get("conf") or 0)
            except ValueError:
                conf = 0.0
            if not text or conf < 30:
                continue
            x, y, w, h = (
                int(float(row.get(key) or 0))
                for key in ("left", "top", "width", "height")
            )
            if w < 2 or h < 2:
                continue
            out.append(UIElement(
                index=0, role="text", label=text[:120],
                bounds=(x, y, w, h), app="ocr", pid=0, window_id=0,
                attributes={"source": "ocr", "confidence": conf},
                element_token=f"ocr|{x}|{y}|{text[:40]}",
            ))
            if len(out) >= 120:
                break
        return out
    except Exception as exc:
        logger.debug("OCR fallback failed: %s", exc)
        return []


def _omniparser_elements(png_b64: str, endpoint: str) -> List[UIElement]:
    """Call a local OmniParser v2 FastAPI `/parse` endpoint.

    Expected response: {"elements": [{"bbox":[x,y,w,h], "label":str,
    "type":str, "score":float}, ...]}.  Configured via
    ``computer_use.omniparser_url``; absent by default.
    """
    import urllib.request

    try:
        boundary = "----alice-perception"
        raw = base64.b64decode(png_b64)
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="screen.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode() + raw + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            endpoint.rstrip("/") + "/parse/",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        out: List[UIElement] = []
        for i, item in enumerate(payload.get("elements") or []):
            box = item.get("bbox") or item.get("box") or []
            if len(box) < 4:
                continue
            x, y, w, h = (int(float(v)) for v in box[:4])
            if w < 2 or h < 2:
                continue
            label = str(item.get("label") or item.get("text") or "")
            out.append(UIElement(
                index=0,
                role=str(item.get("type") or "icon"),
                label=label[:120],
                bounds=(x, y, w, h),
                app="omniparser", pid=0, window_id=0,
                attributes={
                    "source": "omniparser",
                    "score": float(item.get("score") or 0),
                },
                element_token=f"omni|{i}|{x}|{y}",
            ))
        return out
    except Exception as exc:
        logger.debug("OmniParser call failed: %s", exc)
        return []


def _iou(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    overlap = ix * iy
    union = aw * ah + bw * bh - overlap
    return overlap / union if union else 0.0


def merge_elements(
    *sources: Sequence[UIElement], iou_threshold: float = 0.6
) -> List[UIElement]:
    """Merge perception sources, dropping spatially duplicate controls.

    AT-SPI elements win ties (they carry native actions and set-value),
    followed by OmniParser (captions) and OCR (plain text).
    """
    priority = {"atspi": 0, "omniparser": 1, "ocr": 2, "windows": 3}
    ordered: List[UIElement] = []
    for source in sources:
        ordered.extend(source)

    def rank(el: UIElement) -> int:
        return priority.get(str((el.attributes or {}).get("source") or ""), 4)

    ordered.sort(key=rank)
    kept: List[UIElement] = []
    for el in ordered:
        if any(_iou(el.bounds, other.bounds) >= iou_threshold for other in kept):
            continue
        kept.append(el)
    # Number only what the model can actually reference.
    for index, el in enumerate(kept, start=1):
        el.index = index
    return kept


def needs_vision(elements: Sequence[UIElement]) -> bool:
    """Only pay for OCR/OmniParser when the native tree has no usable targets."""
    return not any(
        str(el.role).lower() in {
            "push button", "check box", "radio button", "text", "entry",
            "combo box", "menu item", "link", "slider", "spin button",
        }
        for el in elements
    )


def perceive(png_b64: Optional[str], existing: Sequence[UIElement]) -> List[UIElement]:
    """Return the merged element list for a capture."""
    if not png_b64 or not needs_vision(existing):
        return list(existing)
    endpoint = ""
    try:
        from alice_cli.config import load_config_readonly

        cu = (load_config_readonly() or {}).get("computer_use") or {}
        endpoint = str(cu.get("omniparser_url") or "").strip()
    except Exception:
        pass
    vision: List[UIElement] = []
    if endpoint:
        vision = _omniparser_elements(png_b64, endpoint)
    if not vision:
        vision = _ocr_elements(png_b64)
    return merge_elements(existing, vision)
