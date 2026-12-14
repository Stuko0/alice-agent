#!/usr/bin/env bash
# Submit every public sitemap to Google Search Console after OAuth re-auth.
# Requires the google-workspace skill token with webmasters scopes:
#   python skills/productivity/google-workspace/scripts/setup.py
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API="$REPO_ROOT/skills/productivity/google-workspace/scripts/google_api.py"
SITE="${GSC_SITE:-sc-domain:stuko.dev}"

SITEMAPS=(
  "https://stuko.dev/sitemap.xml"
  "https://store.stuko.dev/sitemap-index.xml"
  "https://alice-agent.stuko.dev/sitemap-index.xml"
  "https://alice-agent.stuko.dev/docs/sitemap.xml"
)

echo "Property: $SITE"
python "$API" searchconsole sites
for feed in "${SITEMAPS[@]}"; do
  echo "→ submitting $feed"
  python "$API" searchconsole sitemaps submit --site "$SITE" --feed "$feed"
done
echo "Done. Verify with: $API searchconsole sitemaps list --site $SITE"
