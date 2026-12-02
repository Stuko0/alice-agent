"""Task-scoped help: "¿cómo hago X?" → the exact doc page.

A small curated index maps everyday tasks to markdown files under
``website/docs/``. The desktop Help panel and ``alice help <task>`` share
this index, so a task added here shows up in both surfaces.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

# Public docs site — used as the fallback whenever the markdown isn't bundled
# locally (packaged installs without website/, source-less deployments).
DOCS_SITE = "https://alice-agent.stuko.dev/docs"

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def _docs_root_candidates() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get("ALICE_DOCS_ROOT", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    candidates.append(_PACKAGE_ROOT / "website" / "docs")
    # Installed package beside a checkout (pip install . then run from the repo).
    candidates.append(Path.cwd() / "website" / "docs")
    # Packaged desktop app: <exe dir>/resources/docs (Wails/Electron bundle).
    exe = os.environ.get("ALICE_DESKTOP_EXE", "").strip()
    if exe:
        candidates.append(Path(exe).expanduser().parent / "resources" / "docs")
    return candidates


def _resolve_docs_root() -> Path:
    for candidate in _docs_root_candidates():
        try:
            if (candidate / "user-guide").is_dir() or (candidate / "index.mdx").is_file():
                return candidate
        except OSError:
            continue
    return _PACKAGE_ROOT / "website" / "docs"


DOCS_ROOT = _resolve_docs_root()

# task id → (title, one-line description, doc file relative to website/docs/)
_HELP_TASKS: dict[str, tuple[str, str, str]] = {
    "add-provider": (
        "Add a model provider",
        "Connect OpenAI, Anthropic, OpenRouter or a custom endpoint.",
        "user-guide/configuring-models.md",
    ),
    "custom-provider": (
        "Add a custom provider (any OpenAI-compatible endpoint)",
        "Register an endpoint manually — Together, Groq, local Ollama, …",
        "integrations/providers.md",
    ),
    "first-run": (
        "First run / quick setup",
        "Install Alice and get your first model working without a terminal.",
        "getting-started/quickstart.md",
    ),
    "windows": (
        "Windows setup",
        "Run Alice on Windows — native or WSL2.",
        "user-guide/windows-native.md",
    ),
    "backup": (
        "Backup and restore",
        "Snapshot ~/.alice and roll back after a bad update.",
        "user-guide/checkpoints-and-rollback.md",
    ),
    "sessions": (
        "Conversations (sessions)",
        "Resume, archive and search your chat history.",
        "user-guide/sessions.md",
    ),
    "telegram": (
        "Connect Telegram",
        "Chat with Alice from Telegram.",
        "user-guide/multi-profile-gateways.md",
    ),
    "voice": (
        "Voice mode",
        "Talk to Alice with speech.",
        "guides/use-voice-mode-with-alice.md",
    ),
    "update": (
        "Update Alice",
        "Install the latest version and see what changed.",
        "getting-started/updating.md",
    ),
    "cli": (
        "CLI reference",
        "Every alice command, explained.",
        "user-guide/cli.md",
    ),
    "terminal-backend": (
        "Terminal / tool execution",
        "Which terminal backend Alice uses for tools, and how to change it.",
        "user-guide/desktop.md",
    ),
}

# Some topics share a page with another topic. Scoping them to the section that
# actually answers the question keeps two entries from rendering byte-identical
# markdown (which reads as "the panel didn't change").
_HELP_SECTIONS: dict[str, str] = {
    "custom-provider": "Custom & Self-Hosted LLM Providers",
}


@dataclass(frozen=True)
class HelpTask:
    id: str
    title: str
    description: str
    doc_path: Path
    # Optional heading (without ``#``) to start the excerpt at. The slice runs
    # to the next heading of the same or a shallower level.
    section: Optional[str] = None

    @property
    def doc_rel(self) -> str:
        """Doc path relative to the docs root, POSIX style without ``.md``."""
        try:
            rel = self.doc_path.relative_to(DOCS_ROOT).as_posix()
        except ValueError:
            rel = self.doc_path.name
        return rel[:-3] if rel.endswith(".md") else rel

    @property
    def doc_url(self) -> str:
        """Public docs URL for this task (works when the file isn't bundled)."""
        return f"{DOCS_SITE}/{self.doc_rel}"


def list_tasks() -> list[HelpTask]:
    """All indexed help tasks, in registration order."""
    return [
        HelpTask(
            id=tid,
            title=title,
            description=desc,
            doc_path=DOCS_ROOT / rel,
            section=_HELP_SECTIONS.get(tid),
        )
        for tid, (title, desc, rel) in _HELP_TASKS.items()
    ]


def get_task(task_id: str) -> Optional[HelpTask]:
    """Look up a task by id (case-insensitive); None when unknown."""
    target = task_id.strip().lower()
    for task in list_tasks():
        if task.id == target:
            return task
    return None


def _slice_section(text: str, heading: str) -> str:
    """Return the section under ``heading``, up to the next sibling heading.

    Matching is a case-insensitive prefix on the heading text so the index can
    stay readable. A heading that isn't found returns the whole document —
    a stale index degrades to "show the page", never to an empty panel.
    """
    lines = text.splitlines()
    level: Optional[int] = None
    start: Optional[int] = None
    wanted = heading.strip().lower()
    in_fence = False

    for index, line in enumerate(lines):
        stripped = line.lstrip()

        # A ``# comment`` inside a fenced block is not a heading — without this
        # the excerpt stops at the first shell comment in its own code sample.
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue

        if in_fence or not stripped.startswith("#"):
            continue

        hashes = len(stripped) - len(stripped.lstrip("#"))
        title = stripped[hashes:].strip().lower()

        if start is None:
            if title.startswith(wanted):
                start = index
                level = hashes
            continue

        if hashes <= (level or 1):
            return "\n".join(lines[start:index]).rstrip() + "\n"

    if start is None:
        return text

    return "\n".join(lines[start:]).rstrip() + "\n"


@lru_cache(maxsize=64)
def _read_markdown(
    path_str: str, mtime_ns: int, max_chars: int, section: str
) -> Optional[str]:
    """Cached (path, mtime, section) read — the Help panel revisits pages."""
    try:
        text = Path(path_str).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if section:
        text = _slice_section(text, section)
    if len(text) > max_chars:
        text = text[:max_chars]
        last_newline = text.rfind("\n")
        if last_newline > 0:
            text = text[:last_newline]
        text += "\n\n…"
    return text


def task_markdown(task: HelpTask, max_chars: int = 24_000) -> Optional[str]:
    """Read + trim the task's doc file to renderable markdown.

    Returns None when the file is missing — the UI shows a fallback link to
    the docs site instead of a dead panel. Results are cached per (path,
    mtime) so switching between topics doesn't re-read or re-trim.
    """
    try:
        stat = task.doc_path.stat()
    except OSError:
        return None
    if not task.doc_path.is_file():
        return None
    return _read_markdown(
        str(task.doc_path), stat.st_mtime_ns, int(max_chars), task.section or ""
    )
