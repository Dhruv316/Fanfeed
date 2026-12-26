# FanFeed data pipeline

Free scraping pipeline and API that feed live football data to the FanFeed app.
Plan and rules: `CLAUDE.md` and `docs/`. Build history: `docs/BUILD_LOG.md`.

## Commands (Windows PowerShell, run in the project folder)

```powershell
uv sync --locked             # install exactly what uv.lock says (Python is pinned in .python-version)
uv run python --version
uv run ruff check .          # lint
uv run ruff format --check . # format check
uv run mypy .                # types
uv run pytest                # tests (offline)
uv run python -m fanfeed     # starts the service on http://localhost:8000 (stop with Ctrl+C)
```

While the service runs, in a second PowerShell window:

```powershell
curl.exe -i http://localhost:8000/health   # GET: 200 and a small JSON body
curl.exe -I http://localhost:8000/health   # HEAD: 200
```

`/health` is the only route. It reports `status`, `environment`, `uptime_seconds`, `memory_mb`,
`cpu_seconds` and `database`. A reading the platform cannot give is `null` (on Windows `memory_mb`
is `null`; on Linux and in Docker it is a number). `database` is
`{"status": "ok" | "unavailable" | "not_configured", "latency_ms": number or null}`. `/health`
answers 200 while the process is up, even when the database is unavailable (a database outage must
not make the host restart a healthy service). The database check is one `SELECT 1` with a 3 s limit,
cached for 10 s.

## Local Docker check (needs Docker Desktop running)

```powershell
docker build -t fanfeed:local .
docker run -d --name fanfeed-test -p 8000:8000 -e PORT=8000 -e FANFEED_ENVIRONMENT=local fanfeed:local
Start-Sleep -Seconds 5; curl.exe -i http://localhost:8000/health; curl.exe -I http://localhost:8000/health
docker logs fanfeed-test; docker stats --no-stream fanfeed-test
docker image ls fanfeed:local; docker image inspect fanfeed:local --format "{{.Architecture}}"; docker exec fanfeed-test id
docker stop fanfeed-test; docker rm fanfeed-test
```

Expected: `HTTP/1.1 200 OK` for both requests, every log line is JSON, architecture `amd64`,
`id` shows `uid=10001(app)` (not root). Keep the `docker stats` and `/health` output: build A04 needs it.

## Settings

Environment variables, see `.env.example`:

| Variable | Default | Meaning |
|---|---|---|
| `FANFEED_ENVIRONMENT` | `local` | Environment name |
| `FANFEED_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `PORT` | `8000` | Listening port, 1 to 65535 (plain `PORT`, no prefix) |
| `DATABASE_URL` | not set | Secret `postgresql://` connection URL. Optional: without it the service runs with no database. Never printed or logged |
| `FANFEED_DB_POOL_SIZE` | `3` | Pooled database connections, 1 to 10 |
| `FANFEED_DB_CONNECT_TIMEOUT_SECONDS` | `5` | Connect timeout, 1 to 30 |
| `TEST_DATABASE_URL` | not set | Only for the integration tests (a throw-away local PostgreSQL) |
| `FANFEED_SCHEDULER_ENABLED` | `false` | `true` starts the scheduler (fixtures refresh and live poll) inside the web service. Words: true, false, 1, 0, yes, no, on, off. A missing variable means off. `render.yaml` holds `"false"` until you switch it on on purpose |
| `FANFEED_LINEUPS_ENABLED` | `true` | `false` switches the lineups poll off (no lineups requests, no `lineups_poll` entry in `/health`). It matters only while `FANFEED_SCHEDULER_ENABLED` is `true` |
| `FANFEED_LINEUPS_WINDOW_BEFORE_KICKOFF_SECONDS` | `5400` | How long before kickoff lineups are first asked for, 60 to 21600 |
| `FANFEED_LINEUPS_SEARCH_INTERVAL_SECONDS` | `120` | Seconds between polls while a match has no official lineup stored, 30 to 3600 |
| `FANFEED_LINEUPS_SEARCH_JITTER_FRACTION` | `0.1` | Random share added to that interval, 0 to 0.5 |
| `FANFEED_LINEUPS_WATCH_INTERVAL_SECONDS` | `600` | Seconds between polls of a match that has its lineup, 60 to 3600, not below the search interval |
| `FANFEED_LINEUPS_GRACE_AFTER_KICKOFF_SECONDS` | `900` | How long after kickoff a match with no lineup is still asked, 0 to 3600 |
| `FANFEED_LINEUPS_MAX_MATCHES_PER_RUN` | `12` | Most matches asked in one lineups run, 1 to 50 |
| `FANFEED_LINEUPS_RUN_BUDGET_SECONDS` | `50` | A lineups run starts no new request after this, 1 to 55 |
| `FANFEED_EVENTS_ENABLED` | `true` | `false` switches the events poll off (no events requests, no `events_poll` entry in `/health`). It matters only while `FANFEED_SCHEDULER_ENABLED` is `true`; events are polled only while a match is live or just finished |
| `FANFEED_EVENTS_FINISHED_INTERVAL_SECONDS` | `60` | Seconds between polls of a finished match during its grace time, 10 to 3600 |
| `FANFEED_EVENTS_RUN_BUDGET_FRACTION` | `0.8` | Share of the live base interval one events run may use for its requests, 0.1 to 1.0 |
| `FANFEED_EVENTS_MAX_MATCHES_PER_RUN` | `12` | Most matches asked in one events run, 1 to 50 |
| `FANFEED_EVENTS_MISMATCH_POLLS` | `3` | Polls in a row with goals different from the score before it is reported as a problem, 1 to 100 |
| `FANFEED_SCHEDULER_START_DELAY_SECONDS` | `10` | Wait after the web server started before the scheduler starts, 0 to 300 |
| `FANFEED_SOURCES_FROM_SAMPLES` | `false` | Development only: the Flashscore adapters read the saved real samples instead of the network. The service refuses to start with it on when `FANFEED_ENVIRONMENT` is `production`, or when the samples are not found (the Docker image has none) |

An invalid value stops the program with a clear message and exit code 2.

To switch the events poll off on Render, set `FANFEED_EVENTS_ENABLED` to `false` in the service's environment and redeploy. On your own machine (cmd): `set FANFEED_EVENTS_ENABLED=false`. The fixtures refresh and the live poll are not affected.

## Database migrations (Windows PowerShell)

SQL migrations live in `supabase/migrations/`. The runner applies them in order, one transaction
each, and records them in `fanfeed_internal.applied_migrations`. It refuses to continue if an
already applied file was edited. It is safe to run repeatedly and is NOT run when the service starts.

```powershell
$env:DATABASE_URL = "postgresql://USER:PASSWORD@HOST:PORT/DBNAME"   # placeholder: use your own value
uv run python -m fanfeed.db.migrate        # run from the project root
uv run python -m fanfeed.db.migrate        # second run: "Nothing to apply"
Remove-Item Env:DATABASE_URL               # clear the secret from this session
```

## Load fixtures (Windows Command Prompt, cmd)

`python -m fanfeed.pipeline.load_fixtures` loads the fixtures of the two leagues into the database in
`DATABASE_URL` (run it from the project folder, after the migrations). One run, one request per
league. Options:

- `--league KEY`: only this league; repeat it for several. Keys: `premier-league`, `la-liga`
  (default: both).
- `--dry-run`: fetch and plan only. It prints what would be inserted, updated or held and writes
  nothing.
- `--from-samples`: no network. It replays the saved real pages in `tests\fixtures\flashscore`, to
  check the database behavior without a live fetch.

The report shows, per league, the counts (inserted, updated, unchanged, mappings added, held), the
held items, any error and the time, then the database summary. Exit code 0 means every requested
league succeeded (held items are not a failure). The connection string is never printed.

```
set DATABASE_URL=postgresql://USER:PASSWORD@HOST:PORT/DBNAME
uv run python -m fanfeed.pipeline.load_fixtures --dry-run
uv run python -m fanfeed.pipeline.load_fixtures
uv run python -m fanfeed.pipeline.load_fixtures --league la-liga --from-samples
set DATABASE_URL=
```

Type the real connection string only in your own window, each `set` on its own line. In cmd a
password with `&`, `%` or `^` in it must have those characters URL-encoded (`%26`, `%25`, `%5E`).

## Link 365Scores matches (Windows Command Prompt, cmd)

`python -m fanfeed.pipeline.link_fixtures` links 365Scores games to the matches already in the
database in `DATABASE_URL` (run `load_fixtures` first). A live run asks for TODAY's games, one
request per league. A stored link is never changed. Options:

- `--league KEY`: only this league; repeat it for several. Keys: `premier-league`, `la-liga`
  (default: both).
- `--source scores365`: the only source so far (and the default).
- `--dry-run`: print the plan, write nothing.
- `--from-samples`: no network. It replays saved real day lists. They are old, so make the
  look-back long enough with `FANFEED_LINK_LOOKBACK_DAYS`.

```
set DATABASE_URL=postgresql://USER:PASSWORD@HOST:PORT/DBNAME
uv run python -m fanfeed.pipeline.link_fixtures --dry-run
uv run python -m fanfeed.pipeline.link_fixtures
uv run python -m fanfeed.pipeline.link_fixtures --league la-liga
set DATABASE_URL=
```

With the saved samples:

```
set DATABASE_URL=postgresql://USER:PASSWORD@HOST:PORT/DBNAME
set FANFEED_LINK_LOOKBACK_DAYS=60
uv run python -m fanfeed.pipeline.link_fixtures --source scores365 --from-samples --dry-run
set FANFEED_LINK_LOOKBACK_DAYS=
set DATABASE_URL=
```

`set NAME=` with nothing after it removes the variable. Type the real connection string only in
your own window.

### The link job inside the scheduler

While the scheduler runs, the job `links_refresh` does the same linking by itself and reports its
counts and coverage in `/health`. It does nothing while the scheduler is off.

| Variable | Default | Meaning |
|---|---|---|
| `FANFEED_LINKS_ENABLED` | `true` | `false` switches the link job off; the other jobs go on |
| `FANFEED_LINKS_START_DELAY_SECONDS` | `60` | First run this long after the scheduler starts |
| `FANFEED_LINKS_INTERVAL_SECONDS` | `21600` | Time between runs (600 to 604800) |
| `FANFEED_LINKS_JITTER_FRACTION` | `0.1` | Added to the interval, up to this fraction |
| `FANFEED_LINKS_RETRY_INTERVAL_SECONDS` | `1800` | Next run after a source error |
| `FANFEED_LINKS_COVERAGE_HORIZON_DAYS` | `7` | How far ahead the coverage counts look (1 to 60) |

The job also uses `FANFEED_LINK_KICKOFF_WINDOW_MINUTES` (90), `FANFEED_LINK_LOOKBACK_DAYS` (3) and
`FANFEED_LINK_LOOKAHEAD_DAYS` (60).

To switch it off on Render, set `FANFEED_LINKS_ENABLED` to `false` in the service's Environment tab
and redeploy. On your own machine (cmd): `set FANFEED_LINKS_ENABLED=false`.

## Run the scheduler inside the service, locally (Windows Command Prompt, cmd)

Rehearsal with no network: the scheduler runs inside `python -m fanfeed` on the saved real samples
and a local database (run the migrations and `load_fixtures --from-samples` first, see above). Each
`set` goes on its own line. Open a second cmd window for the `curl` line.

```
set FANFEED_SCHEDULER_ENABLED=true
set FANFEED_SOURCES_FROM_SAMPLES=true
set FANFEED_SCHEDULER_START_DELAY_SECONDS=0
set DATABASE_URL=postgresql://USER:PASSWORD@HOST:PORT/DBNAME
uv run python -m fanfeed
```
```
curl.exe -i http://localhost:8000/health
```

`/health` then has a `scheduler` object (`enabled`, `state`, `restarts`, per-job and per-source
counters). Without `DATABASE_URL` the state is `not_configured` and `/health` still answers 200.
Stop with Ctrl+C. To unset (in cmd `set NAME=` with nothing after it removes the variable):

```
set FANFEED_SCHEDULER_ENABLED=
set FANFEED_SOURCES_FROM_SAMPLES=
set FANFEED_SCHEDULER_START_DELAY_SECONDS=
set DATABASE_URL=
```

With Docker (Docker Desktop running; the image has no samples, so do not set the sample switch).
Scheduler switched on and no database, the state must be `not_configured`; then switched off,
`/health` must show `enabled: false`:

```
docker build -t fanfeed:local .
docker run -d --name fanfeed-sched -p 8000:8000 -e PORT=8000 -e FANFEED_ENVIRONMENT=local -e FANFEED_SCHEDULER_ENABLED=true fanfeed:local
curl.exe -i http://localhost:8000/health
docker stop fanfeed-sched & docker rm fanfeed-sched
docker run -d --name fanfeed-off -p 8000:8000 -e PORT=8000 -e FANFEED_ENVIRONMENT=local fanfeed:local
curl.exe -i http://localhost:8000/health
docker stop fanfeed-off & docker rm fanfeed-off
```

## Run the scheduler (Windows Command Prompt, cmd)

`python -m fanfeed.scheduler run` starts the scheduler runner by hand (A09a). It is NOT part of
the Render service yet (that comes in A12). The only job that exists today is the fixtures
refresh (both leagues). Run it from the project folder, after the migrations. Options:

- no option: loop until you press Ctrl+C, then a clean shutdown.
- `--once`: start, run every job that is due once, wait for it, stop. Exit code 0 when no job
  failed, 1 when a job failed.
- `--duration-min N`: loop for N minutes (0.1 to 10080), then stop cleanly and print the summary.
- `--from-samples`: no network. The fixtures refresh replays the saved real pages in
  `tests\fixtures\flashscore`.

`--once` and `--duration-min` cannot be used together. A live fetch makes at most one request per
league per refresh. If it fails or is blocked, do not retry fast: wait, or add `--from-samples`.
The connection string is never printed. `python -m fanfeed.scheduler plan` still works as before.

```
set DATABASE_URL=postgresql://USER:PASSWORD@HOST:PORT/DBNAME
uv run python -m fanfeed.scheduler run --once
uv run python -m fanfeed.scheduler run --duration-min 3
uv run python -m fanfeed.scheduler run --once --from-samples
set DATABASE_URL=
```

Settings (all proposals, each `FANFEED_<NAME>`): `TICK_INTERVAL_SECONDS` 2,
`MATCH_LIST_REFRESH_SECONDS` 60, `JOB_TIMEOUT_SECONDS` 60, `SHUTDOWN_GRACE_SECONDS` 10,
`DB_RETRY_BASE_SECONDS` 5, `DB_RETRY_CAP_SECONDS` 60, `SUMMARY_LOG_INTERVAL_SECONDS` 300.

## Integration tests (need a real PostgreSQL, same major version as Supabase)

Without `TEST_DATABASE_URL` the tests in `tests/integration/` are SKIPPED with a reason. The tests
drop and recreate FanFeed's tables, so they refuse a database whose name does not contain `test`.
Replace `17` with the PostgreSQL major version that Supabase runs (see `docs/BUILD_LOG.md`, build 8).

```powershell
docker run -d --name fanfeed-pg -e POSTGRES_PASSWORD=test -e POSTGRES_DB=fanfeed_test -p 54329:5432 postgres:17
Start-Sleep -Seconds 8
$env:TEST_DATABASE_URL = "postgresql://postgres:test@localhost:54329/fanfeed_test"
$env:DATABASE_URL = $env:TEST_DATABASE_URL
uv run python -m fanfeed.db.migrate; uv run python -m fanfeed.db.migrate
uv run pytest tests/integration
Remove-Item Env:TEST_DATABASE_URL, Env:DATABASE_URL
docker stop fanfeed-pg; docker rm fanfeed-pg
```

## Sample tools (Windows PowerShell)

Owner-side helpers that turn Chrome captures (HAR files) into the sample files the adapters need,
and a sampler (`poll`) that saves a live match about every minute. They are not part of the live
service. Run everything from the project folder.

### 1. Export a HAR from Chrome (one per source)

1. Open the site's football or match listing in Chrome.
2. Press F12, open the **Network** tab. Tick **Preserve log** and **Disable cache** (without
   "Disable cache" a reload can return empty "not modified" responses with no body).
3. Make sure recording is on (the round button is red), then reload the page (F5) and wait until
   it has finished loading.
4. Click the download arrow (**Export HAR**) and choose **Export HAR (sanitized)**. That is the
   default and it leaves out cookies and authorization headers, which we do not want. Do not
   enable "with sensitive data". The menu wording can differ a little between Chrome versions.
5. Save the file in `samples_inbox\` (for example `samples_inbox\flashscore.har`). Git and Docker
   ignore that folder.

If a response body is missing from the HAR, use DevTools instead: right-click the request, Copy,
Copy response (this is also the byte-exact fallback).

### 2. The commands

```powershell
# List what is in the HAR. Add --out to also write the listing to a file you can paste in the chat.
uv run python -m fanfeed.tools.samples inspect samples_inbox\flashscore.har --out samples_inbox\flashscore_listing.txt
# Find the right request: search for a team name shown on screen (URL or response body).
uv run python -m fanfeed.tools.samples inspect samples_inbox\flashscore.har --contains "team name"
# Save chosen entries (numbers from inspect) into tests\fixtures\<source>\ plus _notes.md.
uv run python -m fanfeed.tools.samples save samples_inbox\flashscore.har --source flashscore --pick 3,5 --what fixtures --state na
# Write a request file for the sampler (A05a) from one GET entry.
uv run python -m fanfeed.tools.samples make-request samples_inbox\flashscore.har --pick 3 --source flashscore --what live_list --out samples_inbox\flashscore_live.request.json
# Report: coverage of the checklist, bad names, invalid JSON, secrets in notes.
uv run python -m fanfeed.tools.samples check
```

`--what` and `--state` take values from a fixed list (see `--help`). If you leave them out the
sample is saved as `unlabeled` and the notes get a TODO. A second identical `save` changes nothing.
`check` exits with 0 when items are only missing and non-zero for rule violations.

### 3. Worked example with the made-up HAR (touches no real samples)

```powershell
$demo = Join-Path $env:TEMP "fanfeed_demo"; New-Item -ItemType Directory -Force $demo | Out-Null
uv run python -m fanfeed.tools.samples inspect tests\fixtures\tool_tests\HANDMADE_small.har
uv run python -m fanfeed.tools.samples inspect tests\fixtures\tool_tests\HANDMADE_small.har --contains Albatross
uv run python -m fanfeed.tools.samples save tests\fixtures\tool_tests\HANDMADE_small.har --source flashscore --pick 1,2 --what fixtures --state na --fixtures-dir $demo
uv run python -m fanfeed.tools.samples save tests\fixtures\tool_tests\HANDMADE_small.har --source flashscore --pick 1,2 --what fixtures --state na --fixtures-dir $demo
uv run python -m fanfeed.tools.samples make-request tests\fixtures\tool_tests\HANDMADE_small.har --pick 1 --source flashscore --what fixtures --out "$demo\demo.request.json"
uv run python -m fanfeed.tools.samples check --fixtures-dir $demo
Remove-Item -Recurse -Force $demo
```

The second `save` reports "skipped" for both entries. The hosts in the made-up HAR end in
`.invalid` and its data is invented.

### 4. The sampler (`poll`)

`poll` reads a request file from `make-request` and polls its ONE URL about once a minute with
curl_cffi browser impersonation, saving every response exactly as received (after curl_cffi's
normal decoding of the transfer encoding) into `tests\fixtures\<source>\`:

```powershell
uv run python -m fanfeed.tools.samples poll samples_inbox\flashscore_match.request.json --duration-min 150 --match-note "Team A v Team B, kickoff 15:00 UK"
```

- Files: `<what>_poll_<YYYYMMDD-HHMMSS>.<json|html|txt>` (UTC time the answer arrived; `-2`, `-3`
  if the name is taken, never overwritten). Next to them `_poll_<what>_<start>.jsonl` (one line
  per poll, with gap markers) and one appended block per run in `_notes.md`.
- The interval comes from the request file (default 60 s) and can never be below 30 s.
  `--duration-min` defaults to the file's value and is at most 240.
- Never bypasses blocks: a 403, 429 or CAPTCHA-looking page is saved, the next poll waits longer
  (2x, then 4x the interval) and the run stops at the third block in a row. Timeouts and other
  errors are retried on the next tick; 10 failures in a row stop the run. Redirects are not
  followed (the answer is saved and counted as failed).
- Start it before kickoff, keep the PC awake, write down the real minute of every goal, card,
  substitution, half time and full time, stop with Ctrl+C (the summary is written either way).
- The impersonation target: if the request file has no `"impersonate"` field, `poll` takes the
  newest `chrome<number>` target that the installed curl_cffi lists. If curl_cffi cannot list
  its targets, add `"impersonate": "<a target name from the curl_cffi docs>"` to the file.

Worked example with the made-up request file. Its host is `api.example.invalid`, which never
resolves, so every poll fails with a connection error and nothing real is contacted. It runs for
about a minute and shows the console output, the manifest and the notes block:

```powershell
$demo = Join-Path $env:TEMP "fanfeed_poll_demo"; New-Item -ItemType Directory -Force "$demo\flashscore" | Out-Null
uv run python -m fanfeed.tools.samples poll tests\fixtures\tool_tests\HANDMADE_poll.request.json --fixtures-dir $demo --match-note "made-up demo"
Get-ChildItem $demo\flashscore
Get-Content $demo\flashscore\_poll_*.jsonl
uv run python -m fanfeed.tools.samples check --fixtures-dir $demo
Remove-Item -Recurse -Force $demo
```

## Deployment files

`Dockerfile`, `.dockerignore` and `render.yaml` (one free Render Docker web service). See
`docs/BUILD_LOG.md`, build 5, for what is and is not verified.
