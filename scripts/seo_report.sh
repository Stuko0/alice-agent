#!/usr/bin/env bash
# SEO report via Google Search Console (webmasters API).
# Configuration lives in config.yaml under `seo` (site, inspect_urls);
# GSC_SITE overrides the property for a single run.
# Requires the token with webmasters scopes (see skills/productivity/seo-search-console).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API="$REPO_ROOT/skills/productivity/google-workspace/scripts/google_api.py"
CFG="$REPO_ROOT/skills/productivity/seo-search-console/scripts/seo_config.py"

SITE="$(python3 "$CFG" | python3 -c 'import sys,json; print(json.load(sys.stdin)["site"])')"
if [ -z "$SITE" ]; then
  echo "Set seo.site in config.yaml (or GSC_SITE) first." >&2
  exit 1
fi

echo "=== sitemaps ($SITE) ==="
python "$API" searchconsole sitemaps list --site "$SITE"

mapfile -t URLS < <(python3 "$CFG" | python3 -c 'import sys,json; [print(u) for u in json.load(sys.stdin)["inspect_urls"]]')
for url in "${URLS[@]}"; do
  echo "=== inspect $url ==="
  python "$API" searchconsole inspect "$url" --site "$SITE" \
    | grep -E '"verdict"|"coverageState"|"lastCrawlTime"|"googleCanonical"|"userCanonical"|"robotsTxtState"' \
    | head -6 || true
done

echo "=== search analytics (28 days, brand + long tail) ==="
python "$API" searchconsole query --site "$SITE" --days 28 --dimensions query --limit 30
