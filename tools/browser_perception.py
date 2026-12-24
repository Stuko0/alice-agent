"""Pure browser-perception helpers: snapshot parsing, DOM fallback, login-wall hints.

Inspired by Stagehand's observe/act split and Playwright MCP's stable refs.
No browser process is touched here — everything is unit-testable, and the
browser tool composes these primitives around its own snapshot calls.
"""

from __future__ import annotations

import hashlib
import json
import re
from threading import Lock
from typing import Any, Dict, List, Optional, Tuple

# Shared last-observable-page state for the browser tools. No extra browser
# round-trips: CLI actions already return url/title/snapshot when they change.
_page_state_lock = Lock()
_page_state: Dict[str, Dict[str, str]] = {}


def remember_page_state(task_id: Optional[str], data: Dict[str, Any]) -> Dict[str, str]:
    key = task_id or "default"
    state = {
        "url": str(data.get("url") or ""),
        "title": str(data.get("title") or ""),
        "snapshot": str(data.get("snapshot") or ""),
    }
    with _page_state_lock:
        if len(_page_state) > 256:
            _page_state.clear()
        _page_state[key] = state
    return state


def get_page_state(task_id: Optional[str]) -> Optional[Dict[str, str]]:
    with _page_state_lock:
        state = _page_state.get(task_id or "default")
        return dict(state) if state else None

# Roles that represent actionable controls in aria-snapshot output.
_ACTIONABLE_ROLES = frozenset({
    "button", "link", "textbox", "combobox", "checkbox", "radio", "slider",
    "tab", "menuitem", "option", "searchbox", "spinbutton", "switch",
})
# A line like:  - button "Submit" [ref=e12]
_LINE_RE = re.compile(
    r"^\s*(?P<tree>[|\s`\-]*?)(?:-\s*)?(?P<role>[a-zA-Z][\w-]*)"
    r"(?:\s+\"(?P<name>[^\"]*)\")?(?:\s+\[ref=(?P<ref>[^\]]+)\])?"
)
_REF_RE = re.compile(r"\[ref=([^\]]+)\]")
_TEXT_RE = re.compile(r"^\s*[|\s`\-]*-\s*text:\s*(.+)$")
_URL_RE = re.compile(r"url\(?\s*([^\s)]+)", re.IGNORECASE)
_LOGIN_WALL_HINTS = (
    "sign in to", "log in to", "password", "verify it's you",
    "choose an account", "welcome back", "2-step verification",
    "autenticarse", "iniciar sesión", "inicia sesión", "contraseña",
    "enter your email", "sign-in form",
)


def parse_snapshot(snapshot: str) -> List[Dict[str, Any]]:
    """Parse an aria-snapshot string into a flat list of elements.

    Each entry: {ref, role, name, depth, line}.  Tolerates the compact and
    full formats emitted by agent-browser/Camofox and never raises on odd
    lines (unknown lines are simply skipped).
    """
    out: List[Dict[str, Any]] = []
    if not isinstance(snapshot, str) or not snapshot:
        return out
    for line in snapshot.splitlines():
        # "- text: ..." must be handled before the generic role regex, which
        # would otherwise match role=text with an empty name.
        text_match = _TEXT_RE.match(line)
        if text_match:
            name = _REF_RE.sub("", text_match.group(1)).strip()[:300]
            out.append({
                "role": "text", "name": name,
                "ref": "", "depth": len(line) - len(line.lstrip()),
                "line": line.strip(),
            })
            continue
        match = _LINE_RE.match(line)
        if not match:
            continue
        role = match.group("role")
        ref = match.group("ref") or ""
        ref = ref.lstrip("@")
        tree = match.group("tree") or ""
        depth = max(0, tree.count("  ") + tree.count("|  "))
        out.append({
            "ref": ref,
            "role": role,
            "name": (match.group("name") or "").strip(),
            "depth": depth,
            "actionable": role.lower() in _ACTIONABLE_ROLES and bool(ref),
            "line": line.strip(),
        })
    return out


def stable_identity(element: Dict[str, Any]) -> str:
    """Identity that survives re-numbering between snapshots."""
    role = str(element.get("role") or "").strip().lower()
    name = str(element.get("name") or "").strip().lower()
    payload = f"{role}|{name}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def observe(snapshot: str, query: str, *, limit: int = 12) -> List[Dict[str, Any]]:
    """Return the most relevant elements for *query* from a snapshot.

    Ranking: exact name match > substring > role match > text-content match.
    Actionable controls win ties. This is the Stagehand-style `observe`
    primitive: the model sees a short list instead of an 80K snapshot.
    """
    elements = parse_snapshot(snapshot)
    needle = (query or "").strip().lower()
    if not needle:
        return [e for e in elements if e.get("actionable")][:limit]

    def score(element: Dict[str, Any]) -> int:
        name = str(element.get("name") or "").lower()
        role = str(element.get("role") or "").lower()
        line = str(element.get("line") or "").lower()
        relevance = 0
        if name == needle:
            relevance += 100
        elif needle in name:
            relevance += 60
        elif name and any(word in name for word in needle.split() if len(word) > 3):
            relevance += 30
        if needle in role:
            relevance += 20
        if relevance == 0 and needle in line:
            relevance += 10
        # An actionable bonus must never make an irrelevant element match.
        return relevance + (5 if relevance > 0 and element.get("actionable") else 0)

    ranked = sorted(
        ((score(e), index, e) for index, e in enumerate(elements)),
        key=lambda item: (-item[0], item[1]),
    )
    result = []
    for points, _, element in ranked:
        if points <= 0:
            continue
        item = dict(element)
        item["score"] = points
        item["identity"] = stable_identity(element)
        result.append(item)
        if len(result) >= limit:
            break
    return result


def dom_fallback(png_text: str, query: str, *, limit: int = 12) -> List[Dict[str, Any]]:
    """Extract candidate text from a DOM/vision-derived textual dump.

    Used when the accessibility tree is empty but page text is available
    (Search Console is the motivating case). Lines containing the query are
    ranked first; actionable-looking words are preferred.
    """
    needle = (query or "").strip().lower()
    candidates: List[Dict[str, Any]] = []
    for index, raw in enumerate((png_text or "").splitlines()):
        line = raw.strip()
        if not line or len(line) > 300:
            continue
        lowered = line.lower()
        points = 1
        if needle and needle in lowered:
            points += 50
        if re.search(r"\b(button|link|submit|save|send|inspect|request)\b", lowered):
            points += 10
        candidates.append({
            "role": "text", "name": line[:300], "ref": "", "score": points,
            "identity": stable_identity({"role": "text", "name": line}),
            "line": line,
        })
    candidates.sort(key=lambda item: -item["score"])
    return candidates[:limit]


def login_wall(snapshot: str) -> Optional[Dict[str, Any]]:
    """Detect a login/password wall in a snapshot or page text."""
    lowered = (snapshot or "").lower()
    for hint in _LOGIN_WALL_HINTS:
        if hint in lowered:
            return {
                "detected": True,
                "hint": hint,
                "guidance": (
                    "This page requires authentication. Prefer the service's "
                    "API/OAuth path over browser login; continue in the UI only "
                    "if the task explicitly requires it and the user is present."
                ),
            }
    return None


def fingerprint_page(snapshot: str = "", *, url: str = "", title: str = "") -> str:
    """Stable fingerprint of the observable page state for change detection."""
    payload = json.dumps(
        {"url": url or "", "title": title or "", "snapshot": snapshot or ""},
        sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def resolve_identity(snapshot: str, identity: str) -> Optional[str]:
    """Resolve a stable element identity back to the current snapshot ref.

    ``browser_observe`` returns ``identity`` (role+name hash) precisely so a
    later click/type can survive ref re-numbering after re-snapshots. Returns
    None when the element is no longer present.
    """
    if not identity:
        return None
    for element in parse_snapshot(snapshot):
        if stable_identity(element) == identity and element.get("ref"):
            return element["ref"]
    return None


def api_route_for_login(snapshot: str = "", url: str = "") -> Optional[Dict[str, Any]]:
    """Suggest a non-browser API route when a login wall is detected."""
    lowered = f"{url} {snapshot}".lower()
    if "accounts.google.com" in lowered or "google" in lowered:
        return {
            "service": "google",
            "route": (
                "Use the google-workspace skill with OAuth instead of browser "
                "login: python skills/productivity/google-workspace/scripts/"
                "google_api.py <service> <command>. For Search Console use "
                "`searchconsole sites|sitemaps|inspect|query`."
            ),
        }
    if "github.com" in lowered:
        return {
            "service": "github",
            "route": "Use `alice github` / the GitHub API with a token instead of browser login.",
        }
    if "cloudflare.com" in lowered:
        return {
            "service": "cloudflare",
            "route": "Use the Cloudflare API with a scoped token from ~/.alice/.env.",
        }
    return {
        "service": "generic",
        "route": "Prefer the service's official API/OAuth path over browser login. "
                 "If the UI is explicitly required, retry with allow_login_ui=true.",
    }


def truncate_snapshot(snapshot: str, max_chars: int = 8000) -> Tuple[str, Dict[str, int]]:
    """Truncate at line boundaries and return explicit accounting metadata."""
    text = snapshot or ""
    total_lines = len(text.splitlines()) if text else 0
    if len(text) <= max_chars:
        return text, {
            "total_lines": total_lines, "kept_lines": total_lines,
            "omitted_lines": 0, "omitted_chars": 0, "truncated": False,
        }
    lines = text.split("\n")
    kept: List[str] = []
    chars = 0
    for line in lines:
        if chars + len(line) + 1 > max_chars - 160:
            break
        kept.append(line)
        chars += len(line) + 1
    omitted_lines = len(lines) - len(kept)
    omitted_chars = len(text) - chars
    marker = (
        f"\n[... {omitted_lines} of {len(lines)} lines and ~{omitted_chars} chars "
        "truncated. Use browser_observe(query=...) or "
        "browser_snapshot(full=true) for the rest ...]"
    )
    return "\n".join(kept) + marker, {
        "total_lines": len(lines), "kept_lines": len(kept),
        "omitted_lines": omitted_lines, "omitted_chars": omitted_chars,
        "truncated": True,
    }


def verification_result(
    before_snapshot: str = "", after_snapshot: str = "",
    *, before_url: str = "", after_url: str = "",
    before_title: str = "", after_title: str = "",
) -> Dict[str, Any]:
    """Build the verified/ block used by browser action results."""
    before_fp = fingerprint_page(before_snapshot, url=before_url, title=before_title)
    after_fp = fingerprint_page(after_snapshot, url=after_url, title=after_title)
    url_changed = bool(before_url) and bool(after_url) and before_url != after_url
    title_changed = bool(before_title) and bool(after_title) and before_title != after_title
    return {
        "changed": before_fp != after_fp,
        "url_changed": url_changed,
        "title_changed": title_changed,
        "before": before_fp[:12],
        "after": after_fp[:12],
    }
