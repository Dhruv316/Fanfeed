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

An invalid value stops the program with a clear message and exit code 2.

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

## Deployment files

`Dockerfile`, `.dockerignore` and `render.yaml` (one free Render Docker web service). See
`docs/BUILD_LOG.md`, build 5, for what is and is not verified.
