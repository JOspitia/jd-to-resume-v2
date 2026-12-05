# Improvements from the open-source research

Research done on 2026-12-04 to compare our vacancy-search implementation
with what other projects do, and to extract concrete improvements. Sources
are cited per item.

## What the reference projects do

**JobSpy** (`speedyapply/JobSpy`, MIT, `python-jobspy` on PyPI) hits the
*same* LinkedIn guest endpoint we use, with `f_TPR=r{seconds}` for
freshness and `start` for pagination. Its techniques we do not have:
per-request proxy rotation, `curl_cffi` with `impersonate="chrome"`
(browser TLS/JA3 + HTTP/2 fingerprint), a random 3–7 s jitter between
pages, cookie-cleared sessions, dedup by job id, and an `empty_page`
sentinel to detect the end of results. Its README states that LinkedIn
"rate limits bursts of requests with a 429, which clears within about a
minute" and that most boards cap around 1000 jobs.
- https://github.com/speedyapply/JobSpy
- https://raw.githubusercontent.com/speedyapply/JobSpy/main/jobspy/linkedin/__init__.py
- https://raw.githubusercontent.com/speedyapply/JobSpy/main/jobspy/util.py

**spinlud/py-linkedin-jobs-scraper** (MIT) moved from HTTP to real Chrome
with a reusable profile and cookie pairs, and implements **adaptive rate
limiting**: on every 429 the inter-job delay doubles (capped at 10 s),
after 20 clean jobs it shrinks back, and a throttled page is retried at
5 s → 15 s → 45 s. It publishes both `date` (ISO) and `date_text`.
- https://github.com/spinlud/py-linkedin-jobs-scraper

**JobSpy reads the exact date from the `<time datetime>` attribute**, not
from the human string — the relative text is only a fallback. That is
what we already do, but we currently *prefer* the relative text.
- https://raw.githubusercontent.com/speedyapply/JobSpy/main/jobspy/linkedin/__init__.py

**Deterministic matching without an LLM**:
- `srbhr/Resume-Matcher` (Apache-2.0) scores a CV against a JD with a
  weighted composite and no LLM: `keyword_match 0.40`,
  `skills_coverage 0.20`, `title_match 0.15`,
  `section_completeness 0.15`, `date_consistency 0.10`, redistributing
  the weight of components that cannot be scored.
  https://github.com/srbhr/Resume-Matcher/blob/main/apps/backend/app/services/ats.py
- `rank-bm25` (Apache-2.0) and `bm25s` (MIT) for IDF-weighted ranking.
  https://pypi.org/project/rank-bm25/ · https://pypi.org/project/bm25s/
- `yake` (LGPLv3) for multilingual unsupervised keyword extraction.
  https://pypi.org/project/yake/
- `rapidfuzz` (MIT) for fuzzy skill matching, and skill alias taxonomies
  such as `tanova-ai/skills-taxonomy` (430+ aliases → 139 canonical
  skills). https://pypi.org/project/rapidfuzz/ ·
  https://github.com/tanova-ai/skills-taxonomy

**Second providers** worth knowing: SerpApi Google Jobs (keeps a
relative `posted_at`, ~$0.015–0.025/call), JSearch (200 req/month on the
basic plan, `date_posted` in buckets), Arbeitnow / Remotive / Jobicy
(free, explicit timestamps), Adzuna (free key, but its ToS reserves
commercial analysis). The Muse and Jooble are behind a Cloudflare
challenge and are not usable from a plain stdlib client.
- https://serpapi.com/google-jobs-api
- https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch
- https://www.arbeitnow.com/api/job-board-api
- https://remotive.com/api/remote-jobs
- https://jobicy.com/api/v2/remote-jobs
- https://developer.adzuna.com/docs/terms_of_service

**Colombian boards**: elempleo.com's `robots.txt` disallows its search
paths, so scraping it is off-limits; Computrabajo's robots returned 403.
Paid LATAM coverage exists through Apify actors, which is a paid
third-party dependency.

## Actionable improvements, ranked

### T7 — Stdlib only, no new dependency (implement these)

1. **Backoff and retry on 429** in
   `backend/adapters/jobs/linkedin_guest_provider.py`: retry with 5 s →
   15 s → 45 s (the spinlud pattern) before propagating
   `JobSearchThrottled`. A burst of requests should not lose the user's
   search.
2. **Prefer the exact `<time datetime>` date** over the relative text
   when deriving `posted_at`, keeping `age_text` for display. Today a
   posting whose text says "Hace 4 horas" but whose date says a
   different day resolves to the text.
3. **Pagination hygiene**: dedup by job id across pages, stop when a page
   returns fewer cards than requested, and cap the total results.
4. **Session reuse** with `urllib.request.build_opener(HTTPCookieProcessor)`
   instead of a fresh `Request` per call: fewer handshakes and fewer
   "brand new client" requests.
5. **Age buckets instead of a hard cutoff**: compare against the buckets
   the boards really have (≤24 h, ≤3 d, ≤7 d, ≤30 d, >30 d) so a
   posting dated today is not discarded by a "last hour" filter.

### T8 — Needs a human decision (new dependency or paid key)

6. **Browser TLS fingerprint** with `curl_cffi` (MIT) as an optional
   transport, keeping urllib as the fallback: fewer 403/429 from
   fingerprint checks. Adds a dependency.
7. **Weighted pre-score** in the style of Resume-Matcher (keyword match
   + skills coverage + title match, with weight redistribution) instead
   of the current plain overlap ratio.
8. **IDF-weighted ranking** with `rank-bm25`/`bm25s`, or skill aliases
   with `rapidfuzz` and a local alias table, so generic words stop
   dominating the score.
9. **A real second provider** (SerpApi or JSearch, or the free
   Arbeitnow/Remotive/Jobicy) as the fallback when LinkedIn throttles.
   The provider chain already exists, so this is a new adapter plus
   configuration.
