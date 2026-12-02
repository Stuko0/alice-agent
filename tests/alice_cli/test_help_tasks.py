"""Task-scoped help: every indexed task resolves to a real doc + public URL."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from alice_cli import help_tasks  # noqa: E402


def test_every_task_has_a_bundled_doc():
    missing = [task.id for task in help_tasks.list_tasks() if not task.doc_path.is_file()]

    assert missing == [], f"help topics point at missing docs: {missing}"


def test_doc_urls_are_public_and_stable():
    for task in help_tasks.list_tasks():
        assert task.doc_url.startswith(help_tasks.DOCS_SITE + "/")
        assert task.doc_url.endswith(task.doc_rel)
        assert not task.doc_rel.endswith(".md")


def test_no_two_topics_render_the_same_markdown():
    """Two topics sharing one page must be scoped to different sections.

    Otherwise clicking between them changes the title but not the article,
    which reads as a broken panel.
    """

    rendered: dict[str, list[str]] = {}

    for task in help_tasks.list_tasks():
        markdown = help_tasks.task_markdown(task)

        assert markdown, f"{task.id} rendered no markdown"

        rendered.setdefault(markdown, []).append(task.id)

    clashes = {ids[0]: ids for ids in rendered.values() if len(ids) > 1}

    assert clashes == {}, f"topics render identical content: {clashes}"


def test_task_markdown_strips_nothing_but_trims_to_a_boundary():
    task = help_tasks.get_task("add-provider")
    assert task is not None

    markdown = help_tasks.task_markdown(task, max_chars=400)

    assert markdown
    assert len(markdown) <= 401  # 400 + the ellipsis marker
    assert markdown.endswith("…")


def test_section_slice_stops_at_the_next_sibling_heading():
    doc = "\n".join(
        [
            "# Page",
            "",
            "## Wanted",
            "",
            "wanted body",
            "",
            "### Nested",
            "",
            "nested body",
            "",
            "## Next",
            "",
            "other body",
        ]
    )

    sliced = help_tasks._slice_section(doc, "Wanted")

    assert "wanted body" in sliced
    assert "nested body" in sliced
    assert "other body" not in sliced


def test_section_slice_ignores_hashes_inside_code_fences():
    doc = "\n".join(
        [
            "## Wanted",
            "",
            "```bash",
            "# a shell comment, not a heading",
            "alice model",
            "```",
            "",
            "## Next",
            "",
            "other body",
        ]
    )

    sliced = help_tasks._slice_section(doc, "Wanted")

    assert "# a shell comment, not a heading" in sliced
    assert "alice model" in sliced
    assert "other body" not in sliced


def test_section_slice_falls_back_to_the_whole_doc():
    doc = "# Page\n\n## Something else\n\nbody\n"

    assert help_tasks._slice_section(doc, "Missing heading") == doc


def test_missing_doc_reports_none(tmp_path):
    task = help_tasks.HelpTask(
        id="ghost",
        title="Ghost",
        description="",
        doc_path=tmp_path / "nope.md",
    )

    assert help_tasks.task_markdown(task) is None


def test_docs_root_honours_the_env_override(tmp_path, monkeypatch):
    root = tmp_path / "docs"
    (root / "user-guide").mkdir(parents=True)
    monkeypatch.setenv("ALICE_DOCS_ROOT", str(root))

    assert help_tasks._resolve_docs_root() == root
