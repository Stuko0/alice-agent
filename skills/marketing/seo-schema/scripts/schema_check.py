#!/usr/bin/env python3
"""Generate or structurally validate JSON-LD schema.org markup (stdlib only).

Usage:
  python3 skills/marketing/seo-schema/scripts/schema_check.py template software --name "Alice Agent" --url https://example.com
  python3 skills/marketing/seo-schema/scripts/schema_check.py validate schema.json

Validation is offline/structural; always confirm markup in Google's Rich
Results Test and the Schema Markup Validator before shipping.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict

REQUIRED = {
    "SoftwareApplication": ("name", "applicationCategory", "operatingSystem"),
    "Article": ("headline", "datePublished", "author"),
    "FAQPage": ("mainEntity",),
    "BreadcrumbList": ("itemListElement",),
    "Organization": ("name",),
    "WebSite": ("name", "url"),
}


def template(kind: str, name: str, url: str) -> Dict[str, Any]:
    base: Dict[str, Any] = {"@context": "https://schema.org", "@type": kind}
    if kind == "SoftwareApplication":
        base.update({
            "name": name,
            "applicationCategory": "DeveloperApplication",
            "operatingSystem": "Linux, macOS, Windows",
            "url": url,
        })
    elif kind == "Article":
        base.update({"headline": name, "datePublished": "", "author": {"@type": "Person", "name": ""}, "mainEntityOfPage": url})
    elif kind == "FAQPage":
        base.update({"mainEntity": [{"@type": "Question", "name": "", "acceptedAnswer": {"@type": "Answer", "text": ""}}]})
    elif kind == "BreadcrumbList":
        base.update({"itemListElement": [{"@type": "ListItem", "position": 1, "name": name, "item": url}]})
    elif kind == "Organization":
        base.update({"name": name, "url": url})
    elif kind == "WebSite":
        base.update({"name": name, "url": url})
    else:
        raise ValueError(f"Unknown schema type: {kind}")
    return base


def validate(data: Any) -> Dict[str, Any]:
    issues = []
    if not isinstance(data, dict):
        return {"valid": False, "issues": ["Schema must be a JSON object"]}
    if data.get("@context") != "https://schema.org":
        issues.append("@context must be https://schema.org")
    kind = data.get("@type")
    if not isinstance(kind, str):
        issues.append("@type is required")
    else:
        for field in REQUIRED.get(kind, ()):
            if not data.get(field):
                issues.append(f"{kind} missing required field: {field}")
    return {"valid": not issues, "type": kind, "issues": issues}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "template" and len(argv) >= 4:
        kind, name, url = argv[1], argv[2], argv[3]
        print(json.dumps(template(kind, name, url), indent=2, ensure_ascii=False))
        return 0
    if cmd == "validate" and len(argv) >= 2:
        raw = open(argv[1], encoding="utf-8").read()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(json.dumps({"valid": False, "issues": [f"invalid JSON: {exc}"]}))
            return 1
        result = validate(data)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["valid"] else 1
    print(f"Unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
