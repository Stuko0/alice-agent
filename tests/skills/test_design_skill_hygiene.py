"""Invariants for design/creative skills: no duplicate names, pinned CLI, HARDLINE frontmatter."""

import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DESIGN_DIRS = (ROOT / "skills" / "creative",
               ROOT / "optional-skills" / "creative",
               ROOT / "optional-skills" / "dogfood",
               ROOT / "skills" / "software-development",
               ROOT / "optional-skills" / "software-development")


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
    assert m, path
    result = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            result[k.strip()] = v.strip()
    return result


def test_no_duplicate_skill_names_between_bundled_and_optional():
    names = []
    for folder in DESIGN_DIRS:
        for p in folder.glob("*/SKILL.md"):
            names.append(_frontmatter(p).get("name") or p.parent.name)
    duplicates = [n for n, c in Counter(names).items() if c > 1]
    assert duplicates == []


def test_design_md_cli_is_pinned():
    text = (ROOT / "skills" / "creative" / "design-md" / "SKILL.md").read_text(encoding="utf-8")
    cmds = re.findall(r"npx\s+-y\s+@google/design\.md(?:\S*)", text)
    assert cmds
    assert all(re.match(r"^npx -y @google/design\.md@\d+\.\d+\.\d+$", c) for c in cmds)


def test_creative_skill_descriptions_follow_hardline():
    for folder in (ROOT / "skills" / "creative", ROOT / "optional-skills" / "creative",
                   ROOT / "optional-skills" / "dogfood"):
        for p in folder.glob("*/SKILL.md"):
            fm = _frontmatter(p)
            desc = fm.get("description", "").strip().strip('"')
            assert 0 < len(desc) <= 60, (p, len(desc))
            assert desc.endswith("."), p
            assert fm.get("author"), p
