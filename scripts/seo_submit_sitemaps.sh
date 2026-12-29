#!/usr/bin/env bash
# Submit configured public sitemaps to Google Search Console.
# Configuration lives in config.yaml under `seo` (site, sitemaps);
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

echo "Property: $SITE"
python "$API" searchconsole sites
mapfile -t FEEDS < <(python3 "$CFG" | python3 -c 'import sys,json; [print(u) for u in json.load(sys.stdin)["sitemaps"]]')
if [ "${#FEEDS[@]}" -eq 0 ]; then
  echo "No seo.sitemaps configured in config.yaml." >&2
  exit 1
fi
for feed in "${FEEDS[@]}"; do
  echo "→ submitting $feed"
  python "$API" searchconsole sitemaps submit --site "$SITE" --feed "$feed"
done
echo "Done. Verify with: $API searchconsole sitemaps list --site $SITE"
