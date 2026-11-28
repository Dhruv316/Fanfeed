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

`/health` is the only route. It reports `status`, `environment`, `uptime_seconds`, `memory_mb`
and `cpu_seconds`. A reading the platform cannot give is `null` (on Windows `memory_mb` is
`null`; on Linux and in Docker it is a number).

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

An invalid value stops the program with a clear message and exit code 2.

## Deployment files

`Dockerfile`, `.dockerignore` and `render.yaml` (one free Render Docker web service). See
`docs/BUILD_LOG.md`, build 5, for what is and is not verified.
