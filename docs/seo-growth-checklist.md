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

- [x] Search Console → URL Inspection → request indexing for `/en/`, `/en/features/`, `/en/faq/` (confirmed "Se ha solicitado la indexación" on 2026-12-14).
- [ ] Resume after the daily quota resets: `/docs/` and the six new guides. Google returned **"Cuota superada"** ("daily quota exceeded, try again tomorrow") on the 6th request, so the remaining ones were deliberately not attempted.
- [ ] Confirm in *Page indexing* that there are no soft-404s or duplicate-without-canonical exclusions.

### Resume helper (deep links)

The URL Inspection API returns an `id` token per URL that opens the exact inspection in the UI. Re-generate tokens after the quota resets with:

```bash
ALICE_HOME=/home/stuko/.alice .venv/bin/python \
  skills/productivity/google-workspace/scripts/google_api.py \
  searchconsole inspect <url> --site sc-domain:stuko.dev
```

Then open `https://search.google.com/search-console/inspect?resource_id=sc-domain:stuko.dev&id=<token>` in the logged-in browser and click **Request indexing**. Tokens captured on 2026-12-14 (may expire — regenerate if the URL doesn't load):

| URL | token |
|---|---|
| `/docs/` | `Pt_IkMngTei9WsN0zL2fFw` |
| `/en/blog/ai-agent-memory-across-sessions/` | `CgEW00zuFwX6kWyxaS2TDA` |
| `/es/blog/ai-agent-memory-across-sessions/` | `fZRs7KWpEo1RcQ1HgHPd2w` |
| `/en/blog/ai-agent-skills-that-actually-reuse/` | `V7iDAxS_nLvPPtCUdgLJQA` |
| `/es/blog/ai-agent-skills-that-actually-reuse/` | `UbzdbugwpQdE4I8ScJBVXw` |
| `/en/blog/open-source-computer-use-agent-grounding/` | `BDNGB0_oHd1lgNeJO-bYdQ` |
| `/es/blog/open-source-computer-use-agent-grounding/` | `0ILI4dIZ013CCLi8b3c_Sg` |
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
