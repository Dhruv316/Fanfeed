# Tech Stack
Chosen so that every part is free, needs no credit card, and fits the data sources (the sources decide the stack, not the other way round). [OWNER]

## Pipeline and API
| Part | Tool | Why |
|---|---|---|
| Language | Python (current stable 3.x, pin at setup) | Needed for `curl_cffi` |
| HTTP fetching | `curl_cffi` | Sends requests with a real browser TLS fingerprint. Flashscore is reported to need this [REPORTED] |
| HTML parsing | `selectolax` (fallback: BeautifulSoup) | Fast and light. Rubiscore is server-rendered HTML [OWNER-CONFIRMED for the homepage only] |
| Browser automation | Playwright, only if a source forces it | Heavy for the host. Avoid |
| Models and validation | Pydantic v2 | One schema language for sources, DB rows and the API |
| API | FastAPI + uvicorn | Built-in OpenAPI/Swagger |
| Scheduling | Plain `asyncio` tasks (no scheduler library) | Fewer dependencies, easy to test |
| Retries | `tenacity` | Backoff with limits |
| Database access | `psycopg` 3 (async) with plain SQL, plus `psycopg-pool` for the connection pool (a dependency since A04) | Real transactions and upserts. Supabase Realtime sees the changes no matter how they were written |
| Logging | `structlog` (JSON logs) | Structured logs |
| Tests | `pytest` + `pytest-asyncio` | Offline parser tests from saved samples |
| Lint, format, types | `ruff`, `mypy` | |
| Packages | `uv` with `pyproject.toml` and a lockfile | Revisit in A01 if it fails on the owner's Windows machine |
| Container | Docker (x86_64 image) | Render runs it |

Versions are NOT pinned here. At setup the builder checks current stable versions and official docs, then pins them with the lockfile.

## Hosting and data (all free, no card)
| Part | Tool | Key limits [REPORTED, checked 2026-11-27, re-check before deploying] |
|---|---|---|
| Host | Render free Web Service | 750 free hours per month per workspace. 512 MB RAM, about 0.15 CPU (Render's free-plan page shows 0.15; this file said 0.1 before A05). Sleeps after 15 min without INBOUND traffic (our outgoing scraping does not count). Resumes in about a minute. Can be restarted any time. Disk is wiped on restart. If the 750 hours run out, all free services are suspended until next month |
| Database and live push | Supabase free | About 500 MB database, about 2 million realtime messages per month. Project pauses after one week of inactivity. No card needed |
| Keep-alive | UptimeRobot free (5-minute checks, email alerts) or cron-job.org | Pings our own `/health` route so Render never sleeps |

Consequences for the design:
1. ONE Render service only, running the scraper loop and the API in one process. A second service would break the 750-hour limit.
   The scheduler runs inside the web service process (same event loop as the API), started only when `FANFEED_SCHEDULER_ENABLED` is true, supervised (a crashed runner is restarted with back-off) and shut down cleanly on SIGTERM (A12a).
2. The keep-alive ping must hit a route our own app answers, every 5 to 10 minutes.
3. Do NOT use Render's free Postgres. It expires after about 30 days. Use Supabase.
4. Keep all state in Supabase. The process must recover from a restart by itself (R17).
5. Write to the database only when something actually changed. Every change is broadcast to every connected user and counts against the realtime message limit.
6. Connect to Supabase through its pooled connection string. The direct connection may be IPv6-only, and whether Render can reach it is [UNVERIFIED]. Check Supabase docs.
7. A variable added with `sync: false` to a service that already exists in a Blueprint is NOT prompted for. It must be added by hand in the Render dashboard [OWNER-CONFIRMED against Render's docs during A04].
8. Whether the scraper's constant writes count as "activity" against the one-week pause is [UNVERIFIED]. The `/health` ping plus real traffic during matches should keep things active, but confirm.
9. Whether Render's small CPU share is enough for `curl_cffi` plus FastAPI is [UNVERIFIED]. Measure early, in A03, A04 and A12 (see roadmap).

## Not in the stack
Redis, a second database, Node/TypeScript, Convex, Oracle Cloud (needs a card), SofaScore (see 08_DECISIONS_LOG.md).

## Owner's machine
Windows. [OWNER, from earlier work, confirm] Docker Desktop availability is unknown (09_OPEN_ITEMS.md).
