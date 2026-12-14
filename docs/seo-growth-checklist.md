# SEO growth checklist — alice-agent.stuko.dev

## Baseline (2026-12-14)

- Search Console: home, `/features/` and blog posts were *Crawled – currently not indexed*; `/docs/` *Discovered – currently not indexed*.
- Sitemaps: 4 submitted, 0 errors (including 356 docs URLs).
- Head term "alice agent" is dominated by Alice Technologies (construction scheduling). Do not aim at it yet.

## Implemented in code

1. **Brand separation**: `Alice Agent by Stuko` in titles, `SoftwareApplication` JSON-LD with `Organization`/`Person` graph, PyPI `[project.urls]`, GitHub description/topics, portfolio and store cross-links.
2. **Evergreen content**: three new EN/ES guides with distinct intents (memory across sessions, reusable skills, computer-use grounding), linked from the footer and internal docs.
3. **Technical**: docs `og:url` is now per-page and synced on SPA navigation; `/docs/search` removed from the sitemap (robots disallows it).
4. **Measurement**: `scripts/seo_report.sh` prints sitemap status, URL inspection for key pages, and a 28-day Search Analytics query report.

## Manual actions (need a human with the Google account)

- [ ] Search Console → URL Inspection → request indexing for `/en/`, `/en/features/`, `/en/faq/`, the three new guides, and `/docs/`.
- [ ] Confirm in *Page indexing* that there are no soft-404s or duplicate-without-canonical exclusions.
- [ ] Publish one Show HN / dev.to / Reddit post linking the new computer-use grounding guide.
- [ ] Submit the repo to "awesome AI agents" lists; ask for one link from an existing authority site.
- [ ] Verify PyPI project page shows Homepage/Documentation/Source links after the next release.
- [ ] Check Google Business/YouTube/social profiles use the same "Alice Agent by Stuko" phrasing.

## Targets (4-6 weeks)

- [ ] ≥20 marketing pages indexed (currently ~0).
- [ ] Impressions for `alice agent stuko`, `local ai agent with memory`, `open source computer use agent`, `ai agent skills`.
- [ ] ≥5 referring domains to guides/docs.
- [ ] Only then consider competing for the generic head term.

## What not to do

- Do not resubmit sitemaps expecting instant indexing; they are already clean.
- Do not use GA4 as an SEO signal.
- Do not use the Indexing API for ordinary pages (it only accepts JobPosting/BroadcastEvent).
- Do not buy links or duplicate content across locales without hreflang.
