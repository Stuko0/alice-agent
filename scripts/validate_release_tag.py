#!/usr/bin/env python3
"""Validate that a tag push belongs to the active SemVer release line."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.release_core import is_active_line_tag, parse_semver  # noqa: E402


def main() -> int:
    tag = sys.argv[1] if len(sys.argv) > 1 else ""
    init = (ROOT / "alice_cli" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', init)
    current = m.group(1) if m else ""
    if parse_semver(tag) is None or not is_active_line_tag(tag, current):
        print(
            f"::error::Tag {tag!r} is not on the active SemVer line "
            f"(current version {current!r}); skipping release publication.",
            file=sys.stderr,
        )
        return 1
    print(f"Valid SemVer release tag {tag} for active line {current}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
