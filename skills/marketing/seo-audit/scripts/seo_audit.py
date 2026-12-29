#!/usr/bin/env python3
"""Technical SEO & GEO/AEO audit helper (stdlib only, no live AI calls).

Usage:
  python3 skills/marketing/seo-audit/scripts/seo_audit.py <url> [--psi]

Checks robots.txt (including AI-bot directives), sitemap URLs, page metadata
(title, description, canonical, noindex, hreflang, OG), JSON-LD presence, and
optionally PageSpeed Insights Core Web Vitals (requires PSI_API_KEY secret).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

UA = "AliceAgent-SEOAudit/1.0 (+https://github.com/Stuko0/alice-agent)"
AI_BOTS = ("GPTBot", "ClaudeBot", "PerplexityBot", "Google-Extended", "OAI-SearchBot")


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self._in_title = False
        self.meta: Dict[str, List[str]] = {}
        self.link: List[Dict[str, str]] = []
        self.json_ld: List[str] = []
        self._in_ld = False
        self._ld_buf: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[tuple]) -> None:
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, []).append(a["content"])
        elif tag == "link":
            self.link.append({k.lower(): v for k, v in a.items() if v})
        elif tag == "script" and "ld+json" in (a.get("type") or "").lower():
            self._in_ld = True
            self._ld_buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._in_ld:
            self._in_ld = False
            self.json_ld.append("".join(self._ld_buf).strip())

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if self._in_ld:
            self._ld_buf.append(data)


def fetch(url: str, timeout: float = 15.0) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, body, resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), exc.headers.get("Content-Type", "")


def parse_robots(text: str) -> Dict[str, Any]:
    groups: Dict[str, List[str]] = {"*": []}
    sitemaps: List[str] = []
    agent = "*"
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = [p.strip() for p in line.split(":", 1)]
        key, value = key.lower(), value.lower()
        if key == "user-agent":
            agent = value
            groups.setdefault(agent, [])
        elif key in {"disallow", "allow"}:
            groups[agent].append(f"{key}: {value}")
        elif key == "sitemap":
            sitemaps.append(value)
    ai_access = {}
    for bot in AI_BOTS:
        bot_key = bot.lower()
        rules = groups.get(bot_key, groups["*"])
        ai_access[bot] = (
            "blocked" if any(r == "disallow: /" for r in rules) else "allowed"
        )
    return {"sitemaps": sitemaps, "ai_bot_access": ai_access, "groups": sorted(groups)}


def audit_sitemap(url: str) -> Dict[str, Any]:
    status, body, ctype = fetch(url)
    if status >= 400 or "xml" not in ctype.lower():
        return {"url": url, "valid": False, "status": status, "content_type": ctype}
    try:
        root = ET.fromstring(body)
        locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
        return {"url": url, "valid": True, "status": status, "urls": len(locs), "sample": locs[:5]}
    except ET.ParseError as exc:
        return {"url": url, "valid": False, "status": status, "error": str(exc)}


def audit_page(url: str) -> Dict[str, Any]:
    status, body, ctype = fetch(url)
    parser = _MetaParser()
    if "html" in ctype.lower() or body.lstrip().lower().startswith(("<!doctype", "<html")):
        parser.feed(body)
    title = parser.title.strip()
    description = (parser.meta.get("description") or [""])[0]
    robots = (parser.meta.get("robots") or [""])[0].lower()
    canonicals = [a.get("href", "") for a in parser.link if "canonical" in (a.get("rel") or "").lower()]
    hreflangs = [a.get("hreflang", "") for a in parser.link if a.get("hreflang")]
    og_title = (parser.meta.get("og:title") or [""])[0]
    issues: List[str] = []
    if status >= 400:
        issues.append(f"HTTP {status}")
    if not title or len(title) > 70:
        issues.append("missing or overlong title (>70 chars)")
    if not description or len(description) > 160:
        issues.append("missing or overlong meta description (>160 chars)")
    if "noindex" in robots:
        issues.append("noindex present")
    if len(canonicals) != 1:
        issues.append(f"expected 1 canonical, found {len(canonicals)}")
    if not parser.json_ld:
        issues.append("no JSON-LD structured data")
    return {
        "url": url,
        "status": status,
        "title": title,
        "description": description,
        "robots": robots,
        "canonical": canonicals,
        "hreflang": hreflangs,
        "og_title": og_title,
        "json_ld_blocks": len(parser.json_ld),
        "issues": issues,
    }


def page_speed_insights(url: str, api_key: str) -> Dict[str, Any]:
    endpoint = (
        "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
        f"?url={urllib.parse.quote(url, safe='')}&strategy=mobile&category=performance"
        f"&key={urllib.parse.quote(api_key, safe='')}"
    )
    status, body, _ = fetch(endpoint, timeout=45)
    if status >= 400:
        return {"error": f"PSI HTTP {status}"}
    data = json.loads(body)
    metrics = (data.get("loadingExperience") or {}).get("metrics") or {}
    return {
        "url": url,
        "strategy": "mobile",
        "field_metrics": {
            k: metrics.get(k, {}).get("percentile")
            for k in ("LARGEST_CONTENTFUL_PAINT_MS", "INTERACTION_TO_NEXT_PAINT", "CUMULATIVE_LAYOUT_SHIFT_SCORE")
            if k in metrics
        },
        "score": ((data.get("lighthouseResult") or {}).get("categories") or {}).get("performance", {}).get("score"),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Technical SEO & GEO/AEO audit")
    ap.add_argument("url", help="Full page URL to audit")
    ap.add_argument("--psi", action="store_true", help="Include PageSpeed Insights (needs PSI_API_KEY)")
    args = ap.parse_args()
    parsed = urllib.parse.urlparse(args.url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    report: Dict[str, Any] = {
        "origin": origin,
        "robots": parse_robots(fetch(origin + "/robots.txt")[1]),
        "sitemaps": [],
        "page": audit_page(args.url),
    }
    for sm in report["robots"]["sitemaps"][:5]:
        report["sitemaps"].append(audit_sitemap(sm))
    if args.psi:
        key = os.getenv("PSI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()
        report["psi"] = page_speed_insights(args.url, key) if key else {"error": "PSI_API_KEY not set"}
    print(json.dumps(report, indent=2, ensure_ascii=False)[:40000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
