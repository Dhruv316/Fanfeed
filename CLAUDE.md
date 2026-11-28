# FanFeed data pipeline
Scraping pipeline and API for live football (Premier League and La Liga to start). Target: 50 active users. Free tools only, no credit card.

Stack: Python, curl_cffi, selectolax, Pydantic v2, FastAPI, asyncio, psycopg 3, structlog, pytest, ruff, mypy, uv. Hosted on Render free (one Docker service) with Supabase free (Postgres and Realtime). Details are in docs/. Read the files that matter for the task.

## Rules
- Do only the requested step. No unrequested features.
- The project is built in two parts, one after the other: Part A the data pipeline, then Part B the API. Every step is final quality: no stubs, no throwaway code, no degraded versions. Extend the planned structure in docs/04_ARCHITECTURE.md instead of reshaping it. Keep earlier tests passing.
- Never invent selectors, endpoints, headers, response fields or test results. If information is missing, ask.
- Parsers work only from the real saved samples in tests/fixtures/<source>/. Hand-made fixtures must be named HANDMADE_ and prove nothing.
- Adapters fetch and parse only. Only validated, normalized data reaches the database.
- Parser tests run offline.
- On 403, 429 or CAPTCHA: back off, log, alert, switch to the fallback. Do not build CAPTCHA solving, login bypassing or ban-evasion proxy rotation.
- No secrets in code or git. Config comes from environment variables. Provide .env.example only.
- Check current official docs for library APIs and pin versions with the lockfile.
- Do not weaken or delete tests to make them pass.
- IMPORTANT: before saying done, run the checks and show the real output. If you cannot run something, say so, mark it NOT run, and give the owner the exact command. State what was not verified.
- Automate everything you can. The owner should only do the steps in docs/10_OWNER_ONLY_STEPS.md, and a separate guide chat walks the owner through them. Build scripts instead of asking for manual work, give exact commands, and end docs/BUILD_LOG.md with "Owner steps for next build".
- The host is tiny (512 MB RAM, very small CPU). Keep dependencies and memory light. Keep all state in the database, never in memory or on local disk.

## Commands (set up in prompt A01)
- `uv sync` install exactly what the lockfile says
- `uv run ruff check .` lint, `uv run ruff format --check .` format check
- `uv run mypy .` types
- `uv run pytest` tests (offline)
- `uv run python -m fanfeed` run the service locally

## Builds
Build rules and plan: docs/07_ROADMAP_AND_BUILD_PLAN.md. What each build did and what is unverified: docs/BUILD_LOG.md. The owner uses Windows.
