#!/usr/bin/env bash
# SEO report for alice-agent.stuko.dev using the google-workspace skill.
# Requires the token with webmasters scopes (see skills/productivity/seo-search-console).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API="$REPO_ROOT/skills/productivity/google-workspace/scripts/google_api.py"
SITE="${GSC_SITE:-sc-domain:stuko.dev}"

echo "=== sitemaps ($SITE) ==="
python "$API" searchconsole sitemaps list --site "$SITE"

for url in \
  "https://alice-agent.stuko.dev/en/" \
  "https://alice-agent.stuko.dev/en/features/" \
  "https://alice-agent.stuko.dev/en/blog/ai-agent-memory-across-sessions/" \
  "https://alice-agent.stuko.dev/en/blog/ai-agent-skills-that-actually-reuse/" \
  "https://alice-agent.stuko.dev/en/blog/open-source-computer-use-agent-grounding/" \
  "https://store.stuko.dev/" \
  "https://stuko.dev/en/"; do
  echo "=== inspect $url ==="
  python "$API" searchconsole inspect "$url" --site "$SITE" \
    | grep -E '"verdict"|"coverageState"|"lastCrawlTime"|"googleCanonical"|"userCanonical"|"robotsTxtState"' \
    | head -6 || true
done

echo "=== search analytics (28 days, brand + long tail) ==="
python "$API" searchconsole query --site "$SITE" --days 28 --dimensions query --limit 30
