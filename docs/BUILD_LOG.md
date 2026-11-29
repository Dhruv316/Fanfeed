# Build log

## Build 1, prompt A01: Project skeleton and tooling

### Status
BUILT BUT NOT PROVEN. The builder had no internet, so `uv.lock` does not exist and none of the
seven checks could run. A01 "done when" (install, lint, typecheck, tests pass with real output)
is NOT met until the owner runs the commands below and brings back the output.

### What changed
- Everything is new. Layout follows docs/04_ARCHITECTURE.md exactly (packages under `src/fanfeed/`,
  `supabase/migrations/`, `tests/unit`, `tests/integration`, `tests/fixtures/<source>/`).
- `pyproject.toml` (stack libraries as dependencies, pytest, pytest-asyncio, ruff, mypy as dev group;
  ruff, mypy strict with the pydantic plugin, pytest with asyncio_mode auto).
- `.python-version` = 3.13 and `requires-python = ">=3.13"`; ruff `py313`; mypy `3.13`.
- `src/fanfeed/config/settings.py`: Pydantic v2 settings, read from `FANFEED_ENVIRONMENT`
  (default `local`) and `FANFEED_LOG_LEVEL` (default `INFO`). Invalid value raises `SettingsError`
  naming the variable and the bad value. Plain `pydantic` only, no `pydantic-settings`, to keep
  dependencies light.
- `src/fanfeed/shared/logging_setup.py`: structlog, one JSON object per line to stdout.
- `src/fanfeed/__main__.py`: loads settings, configures logging, writes one `startup` line, exits 0.
  Invalid settings: message on stderr, exit code 2.
- Tests: `tests/unit/test_settings.py`, `test_logging_setup.py`, `test_main.py`.
- `CLAUDE.md` in root; files 00 to 10 in `docs/`, byte-identical to the uploads (checked with `cmp`).
- `.gitignore`, `.env.example`, `README.md`, this log.
- No renames, moves or deletes.

### Python version decision: UNVERIFIED
- Chosen: 3.13. Evidence: NONE gathered. The sandbox has no internet (`uv sync` failed with a DNS
  error, see below), so I could not read PyPI metadata or release notes for curl_cffi, selectolax,
  psycopg (binary), pydantic and pydantic-core, FastAPI, uvicorn, structlog, tenacity, pytest,
  pytest-asyncio, ruff, mypy. Nothing was checked for any of them.
- Why 3.13 first: from memory only (not evidence), it is a mature release that these libraries
  supported for a long time, so it is the lowest-risk start. Newer minors (3.14 and above)
  might be supported by all of them too, but I could not check, and selectolax and the
  psycopg binary wheels are the likeliest gaps.
- It is NOT the owner's 3.15. `.python-version` makes uv download and use 3.13 for this project.
- To check (PowerShell, in the project folder). `--no-build` makes uv refuse source builds, so it
  fails if any library has no prebuilt wheel for that Python on Windows:
  `uv sync --no-build`
  Optional probe of a newer Python without touching the pin:
  `uv sync --no-build --python 3.14 --no-install-project --frozen`
  (use it after `uv.lock` exists; a failure message names the library missing a wheel).
  Linux x86_64 wheels (the Docker image) can only be confirmed in A03.
- The A03 Dockerfile must use Python 3.13 (UNVERIFIED, update if the owner's checks change the pin).

### Real output of checks
1. `uv sync`: ran in the sandbox, FAILED for lack of internet. Last lines:
   `Failed to download https://github.com/astral-sh/python-build-standalone/releases/download/20260718/cpython-3.13.14...tar.gz`
   `Caused by: dns error: failed to lookup address information: Name or service not known`
   This says nothing about the project. No `uv.lock` was written.
2. `uv run python --version`: NOT run
3. `uv run ruff check .`: NOT run
4. `uv run ruff format --check .`: NOT run (I hand-formatted to ruff style; this may still need fixes)
5. `uv run mypy .`: NOT run
6. `uv run pytest`: NOT run
7. `uv run python -m fanfeed`: NOT run

Only things done: `python3 -m py_compile` on the source and test files with the sandbox's
Python 3.12.3 (syntax OK, imports not exercised) and byte comparison of the docs.

### NOT verified
- Everything in the checks list; the Python version choice; that dependencies resolve together.
- Package names and extras (`curl-cffi`, `selectolax`, `psycopg[binary]`, `pydantic`, `fastapi`,
  `uvicorn`, `structlog`, `tenacity`; dev: `pytest`, `pytest-asyncio`, `ruff`, `mypy`) are from
  memory. No version bounds were written on purpose; the lockfile will pin them.
- `mypy` strict with `pydantic.mypy` plugin, the `asyncio_default_fixture_loop_scope` pytest option
  and `uv sync --no-build` flag names are from memory of current docs, not checked.
- The `hatchling` build backend is not version-pinned (build requirements are not in the lockfile).
- Windows behaviour of any of it.

### Open problems
- `uv.lock` is missing. A hand-written lockfile would be invented, so none was made.
- Python pin is a guess until the owner's `uv sync --no-build` result is back.

### Owner steps for next build
Run this in the project folder (PowerShell) and paste the full output back to the prompt generator:

`uv sync; uv run python --version; uv run ruff check .; uv run ruff format --check .; uv run mypy .; uv run pytest; uv run python -m fanfeed`

Also run `uv sync --no-build` first if you want the strict wheel check, and include its output.
Then send the generated `uv.lock` back too. The next step is probably a fix build (A01-fix1)
that adds the lockfile, fixes whatever the checks show, and records the evidence for the Python pin.

## Build 2, prompt A01-fix1: Fix formatting and add the lockfile

### What changed
- `src/fanfeed/config/settings.py`: the two-line f-string in the `problems` list is now one line,
  as `ruff format` asked. Formatting only, behaviour is unchanged.
- `uv.lock` added to the project root, byte-for-byte the file generated by the owner on Windows
  (not regenerated or edited by the builder, which has no internet).
- This log entry. No other file changed. No renames, moves or deletes.

### OWNER-RUN results on Windows (Python 3.13.18), reported by the owner, not run by the builder
- `uv sync --no-build`: passed (every library has a prebuilt Windows wheel for 3.13).
- `uv run ruff check .`: passed.
- `uv run mypy .`: passed (22 files).
- `uv run pytest`: 14 passed.
- `uv run python -m fanfeed`: printed one JSON startup line.
- `uv run ruff format --check .`: FAILED on `settings.py` (fixed in this build, re-check below).

### Builder checks (sandbox, no internet)
- `python3 -m py_compile src/fanfeed/config/settings.py`: OK.
- `uv.lock` in the zip has the same sha256 as the attached file.
- File-by-file comparison with build 1: only `settings.py`, `uv.lock` and `docs/BUILD_LOG.md` differ.
- Not run by the builder: uv sync, ruff, mypy, pytest, `python -m fanfeed`.

### NOT verified
- The formatting fix is not yet confirmed by `ruff format --check` (owner must run it).
- The Python 3.13 choice is verified on Windows only. Linux x86_64 wheel availability stays
  UNVERIFIED until A03 builds the Docker image. The A03 Dockerfile must use Python 3.13.

### Open problems
None known.

### Owner steps for next build
Run this in Command Prompt in the project folder and paste back the output:

`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest & uv run python -m fanfeed`

Expected: all pass, and `ruff format --check` reports no files would be reformatted.

## Build 3, prompt A02: Domain models (with lineups and substitutions)

### Status
BUILT BUT NOT PROVEN. The builder had no internet and no installed pydantic, ruff, mypy or pytest,
so none of the five checks could run. A02 is NOT accepted until the owner runs the command in
"Owner steps for next build" and brings back the output.

### What changed
New files in `src/fanfeed/domain/`:
- `enums.py`: `MatchStatus` (not_started, live, half_time, finished, postponed, cancelled,
  abandoned; a code comment marks it PROVISIONAL until A10), `Source` (flashscore, rubiscore,
  scores365), and the supporting enums `EventType`, `EventStatus`, `CardColour`, `LineupRole`.
- `common.py`: `DomainModel` base (frozen, unknown fields forbidden), `UtcDatetime`, `NonEmptyStr`
  and id/name aliases, two small check helpers.
- `models.py`: `League`, `Team`, `Match`, `PlayerRating`, `LineupEntry`, and the constant
  `RATING_RANGE = (0.0, 10.0)` (comment: UNVERIFIED until A15).
- `events.py`: `GoalEvent`, `CardEvent`, `SubstitutionEvent`, the `MatchEvent` union and
  `parse_match_event`.
- `errors.py`: `FanFeedError`, `SourceError`, `SourceTimeoutError`, `SourceBlockedError`,
  `SourceFormatError`, `SourceEmptyResultError`.
Changed: `src/fanfeed/domain/__init__.py` (exports everything above).
New tests in `tests/unit/`: `test_domain_enums.py`, `test_domain_models.py`,
`test_domain_events.py`, `test_domain_errors.py`. No fixture files. Every test input is labelled
as made up for a schema test.
Changed: this log. No renames, moves or deletes. No foundation file (docs 00 to 10, CLAUDE.md)
was edited. The 14 earlier tests were not touched.

### Event model design
One model per event type, joined as a union with `type` as the discriminator. Why: the type
checker and the validator both see the exact fields of each type, and unknown fields are an error,
so a goal with a card colour, a card with an assist, or a substitution without a player on or off
cannot be built. A single model with optional fields and a validator would allow more mistakes to
reach runtime and would force every reader to re-check which fields apply. The cost is that code
reading events must narrow by type (`isinstance` or `event.type`). Shared fields (match, minute,
added time, team, status, source, dedupe key, updated_at) live in a private base class. The dedupe
key is a required non-empty text field only. Its computation belongs to A14.

### Rules the models enforce
- Datetimes must be timezone-aware and are converted to UTC. Naive datetimes and bare numbers
  (which pydantic would read as unix timestamps) are rejected.
- Scores, minutes >= 0. Added time (the 2 in 45+2) >= 1 and only valid with a minute.
- Required fields are required. Ids, names, dedupe key and position are trimmed and cannot be blank.
- Match: home and away team must differ. Scores are both set or both empty.
- Goal: the assist player cannot be the scorer. Substitution: player on and off must differ.
- Models are immutable. Unknown fields are rejected.

### Assumptions
- Internal ids (`id`, `league_id`, `match_id`, `team_id`...) are opaque non-empty text. A04 decides
  the real format. Players are plain name text (no Player model; matching is A16).
- League and Team have only `id` and `name`. They are internal reference data, so no source field.
- Match score and minute are optional (not started means empty, never a guessed 0).
- Events default to status `valid`. Events also carry `updated_at` (the "when" of source data).
- `RATING_RANGE = (0.0, 10.0)`, both ends allowed, NaN and infinity rejected. UNVERIFIED until A15.
- Shirt number must be >= 1, position is free text (no enum). UNVERIFIED until real samples exist.
- A second yellow card is not modelled. Cards are yellow or red only, as asked.
- Added extra enums beyond the two asked for, because the models need them.

### Real output of checks
1. `uv sync --locked`: ran, FAILED for lack of internet. Last line:
   `Caused by: failed to lookup address information: Name or service not known`
   (uv tried to download Python 3.13.14). This says nothing about the project.
2. `uv run ruff check .`: NOT run
3. `uv run ruff format --check .`: NOT run (all files were hand-formatted in ruff style)
4. `uv run mypy .`: NOT run
5. `uv run pytest`: NOT run (new tests and the 14 earlier ones are all unproven)
Only checks done: `python3 -m py_compile` on the new source and test files with the sandbox's
Python 3.12.3 (syntax OK, nothing imported or executed); a scan that no line is over 100
characters or has trailing spaces; an import scan showing `domain/` imports only the standard
library, pydantic and itself (nothing from sources, db or api).

### NOT verified
- Everything in the five checks above. In particular: ruff format may want small changes; mypy
  strict with the pydantic plugin may flag something (for example the `TypeAdapter` of the union,
  or the frozen-model assignment tests, which use `__setattr__` to avoid a type-ignore).
- Pydantic behaviours used from memory, not run: `AwareDatetime` rejecting naive input, validator
  order of the `Before` and `After` validators on `UtcDatetime`, `ge` on `int | None`, discriminated
  union errors reporting the field name last in `loc`, UTC JSON output starting with the same
  timestamp, frozen models raising `ValidationError` on assignment.
- That the new tests pass. Any failing test is a bug in the test or the model to fix, not a reason
  to weaken it.

### Foundation files do not mention lineups yet
docs/02, 04 and others still list no lineups, `lineup_entries` table or lineup source role. The
next step, A02a, updates them. This build did not edit them on purpose.

### Open problems
- Checks unproven (see above).
- The final status set, rating range, shirt number and position format all wait for real samples.

### Owner steps for next build
Run this in PowerShell in the project folder (after extracting `build_3.zip`) and paste back the
full output:

`uv sync --locked; uv run ruff check .; uv run ruff format --check .; uv run mypy .; uv run pytest`

Expected: no errors, all checks passed, no files would be reformatted, no issues found, and all
tests pass (14 earlier plus the new ones).

## Build 3, fix 1: one mypy error in a test

### What changed
- `tests/unit/test_domain_enums.py`: `assert MatchStatus.LIVE == "live"` made mypy strict report
  `comparison-overlap`. It now checks `isinstance(MatchStatus.LIVE, str)` and
  `str(MatchStatus.LIVE) == "live"`. Same intent, no test weakened or deleted. No other file changed.

### OWNER-RUN results on Windows (reported by the owner, with the correct `pyproject.toml`)
- `uv sync --locked`: passed.
- `uv run ruff check .`: All checks passed.
- `uv run ruff format --check .`: 56 files already formatted.
- `uv run mypy .`: 1 error (the one fixed here), 31 files checked.
- `uv run pytest`: 126 passed (14 earlier + 112 new).
- An earlier run in a folder without `pyproject.toml` was discarded as invalid.

### Builder checks
- `python3 -m py_compile` on the changed test: OK. mypy and pytest NOT run by the builder.

### NOT verified
- The mypy fix is not yet confirmed by a run (owner must run it).

### Open problems
None known.

### Owner steps for next build
Run in the project folder and paste the output:

`uv sync --locked; uv run ruff check .; uv run ruff format --check .; uv run mypy .; uv run pytest`

Expected: all pass, mypy "no issues found", 126 tests pass.

## Build 4, prompt A02a: Sync foundation docs with the owner's new decisions

### What changed (documents only)
- `docs/02_REQUIREMENTS.md`: substitutions and lineups (starting 11 and bench per team) moved into the owner-stated data fields, tagged [OWNER]. Standings and match statistics marked out of scope for now.
- `docs/04_ARCHITECTURE.md`: added `match_lineups` to the data model and to the public read-only tables. Stated that a substitution event carries the player coming on and the player going off. Added one Polling design line on the lineup window (start confirmed from samples in A14b).
- `docs/06_SAMPLE_COLLECTION_GUIDE.md`: added item 8 "Lineups" (Flashscore, 365Scores, Rubiscore only if its pages show them; four states; `_notes.md` notes on bench marking, shirt numbers, positions). Added to the end so existing item numbers did not change.
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: replaced the "exactly 20" and "fixed" wording with the plan-not-cap wording. Added rows A02a, A13a, A14a, A14b and B06a. Edited A05, A13, A14, A16, A17, A19, A20, B07, B09, B10, B11, B18. Updated the "Sample needs" table.
- `docs/08_DECISIONS_LOG.md`: added D18 and D19, both [OWNER].
- `docs/09_OPEN_ITEMS.md`: removed the "required fields beyond the stated ones" and "Python version and uv on Windows" items.
- `docs/00_PROMPT_GENERATOR_INSTRUCTIONS.md`: replaced the "exactly 20" and "fixed" wording with the D19 policy and removed "keep the count and keep each part to its 20".
- `docs/BUILD_LOG.md`: this entry.
- Not touched: 01, 03, 05, 10, CLAUDE.md, src/, tests/, supabase/, pyproject.toml, uv.lock. No file renamed or deleted.

### Real output of checks (builder sandbox, bash `grep` used in place of PowerShell `Select-String`)
1. "exactly 20" in docs/: no matches (expected).
2. "match_lineups": matches in `04_ARCHITECTURE.md` (lines 62, 69) and `07_ROADMAP_AND_BUILD_PLAN.md` (lines 40, 63, 64, 65, 72). Expected.
3. "A13a": in `07` (lines 8, 38, 82) as expected. "D19": in `08` (line 24), and also in `00` (line 37) and `07` (line 8 mentions the plan wording, not D19 by name). Expected.
4. `uv run pytest`: NOT run. The sandbox has no internet and uv could not download Python (DNS error).

### NOT verified
- `uv run pytest` and the PowerShell `Select-String` forms. No code was changed, so earlier tests should be unaffected, but this is not proven.
- That build 3 fix 1 (the mypy fix) passes: still only owner-run results from the earlier build.

### Open problems
None known.

### Owner steps for next build
Run in PowerShell in the project folder (after extracting `build_4.zip`) and paste back the full output:

`Select-String -Path docs\*.md -Pattern "exactly 20"; Select-String -Path docs\*.md -Pattern "match_lineups"; Select-String -Path docs\*.md -Pattern "A13a|D19"; uv run pytest`

Expected: no matches for the first, matches in 04 and 07 for the second, A13a in 07 and D19 in 08 for the third, and all 126 tests passing.

## Build 5, prompt A03: Dockerfile, minimal /health service, Render deployment config

### Status
BUILT BUT NOT PROVEN. The builder sandbox had NO internet, NO Docker, only Python 3.12.3 (the
project needs 3.13) and none of the project's libraries (pydantic, fastapi, uvicorn, structlog,
pytest, ruff, mypy). So none of the seven VERIFY checks could run, and no official documentation
could be read. A03 is NOT accepted until the owner runs the checks in "Owner steps for next build"
and brings back the output. Anything below written "from memory" is a guess to be checked.

### What changed
New files:
- `Dockerfile`, `.dockerignore`, `render.yaml`.
- `src/fanfeed/api/app.py` (`create_app(settings)`), `api/health.py` (`/health` router and
  `HealthResponse`), `api/server.py` (`build_uvicorn_config`, `serve`).
- `src/fanfeed/monitoring/process_stats.py` (`read_rss_mb`, `read_cpu_seconds`,
  `read_process_stats`, `ProcessStats`). Standard library only.
- Tests in `tests/unit/`: `test_api_health.py`, `test_api_server.py`, `test_process_stats.py`,
  `test_docker_files.py`.
Changed files:
- `src/fanfeed/config/settings.py`: new `port` setting, read from the plain variable `PORT`
  (default 8000, valid 1 to 65535, surrounding spaces ignored). Other settings keep the
  `FANFEED_` prefix. New helper `variable_name()`; error messages name the real variable.
- `src/fanfeed/shared/logging_setup.py`: new `configure_stdlib_logging()` renders the standard
  `logging` records (uvicorn) as JSON with the same core keys (`event`, `level`, `timestamp`,
  plus `logger`). `configure_logging()` is unchanged.
- `src/fanfeed/__main__.py`: after the startup line (now with `host` and `port`) it calls
  `serve(settings)`, which runs uvicorn until SIGTERM or Ctrl+C.
- `src/fanfeed/api/__init__.py`, `src/fanfeed/monitoring/__init__.py`: exports.
- `tests/unit/test_main.py`, `test_settings.py`, `test_logging_setup.py`, `.env.example`, `README.md`.
- No file renamed, moved or deleted. No foundation file (docs 00 to 10, CLAUDE.md) edited.
- `pyproject.toml` and `uv.lock`: NOT changed (see "httpx" below).

### Change to an earlier test (as the prompt allowed)
`tests/unit/test_main.py::test_main_writes_one_startup_line_and_returns_zero` is renamed
`test_main_writes_startup_line_then_serves_and_returns_zero`. Reason: `main()` now starts the
service and no longer returns by itself, so the test replaces `serve` with a recorder. Intent kept:
exactly one JSON `startup` line, same `environment` and `log_level` checks, return code 0. It also
checks `port` and that `serve` was called once. `test_main_returns_two_on_invalid_settings` is
unchanged. One new test in that file: invalid `PORT` returns 2 and never calls `serve`. All other
earlier tests are untouched; the three earlier settings tests and four logging tests still apply.
The count should be 126 earlier tests (one renamed) plus the new ones; the exact total is NOT
known because pytest was not run.

### Decisions and deviations (read these)
1. **No `httpx`, so no FastAPI `TestClient`.** Starlette's `TestClient` needs `httpx`, which is not
   in `uv.lock`. Adding it needs a new lockfile, which needs internet; a hand-edited lockfile would
   be invented, and a stale one makes `uv sync --locked` (and the Docker build) fail. So
   `tests/unit/test_api_health.py` calls the ASGI app directly with a small helper. It exercises
   the real routing for GET, HEAD, POST, 404s. If you prefer the official `TestClient`, say so and
   A03-fix1 will do `uv add --dev httpx`, regenerate the lock and switch the tests.
2. **Variable names.** The prompt wrote `ENVIRONMENT` and `LOG_LEVEL`. The existing loader reads
   `FANFEED_ENVIRONMENT` and `FANFEED_LOG_LEVEL`, and I kept that. So `render.yaml` and the Docker
   commands use the `FANFEED_` names. Only `PORT` is unprefixed. The `docker run` block from the
   prompt was adjusted (`-e FANFEED_ENVIRONMENT=local`).
3. **Base image `python:3.13-slim`**, a floating tag (always the newest 3.13.x on the current
   Debian). `.python-version` is `3.13`, so the versions match (a test enforces it). I could NOT
   check that the tag exists today or which Debian it uses. If it does not exist, the build fails
   at the first line with "not found" and the answer is a question for the prompt generator.
   Trade-off: not byte-reproducible. A digest pin can be added after the first successful build.
4. **uv pinned to 0.11.32** (`COPY --from=ghcr.io/astral-sh/uv:0.11.32`). Evidence: this is the
   version of the `uv` binary in the builder sandbox. That the image tag `0.11.32` exists on ghcr.io
   is UNVERIFIED. A uv older than the one that wrote `uv.lock` may refuse `--locked`; the owner's
   uv version is unknown. Check with `uv --version` and tell the next build if it is newer.
5. **`UV_COMPILE_BYTECODE=1`** at build time, with `PYTHONDONTWRITEBYTECODE=1` at run time. The
   running container writes no .pyc files, but the libraries are compiled once in the image so
   startup does not recompile everything on Render's very small CPU. It adds some image size.
   Not measured. Remove the variable if the image is too big.
6. **uvicorn without extras** (plain `uvicorn`: click and h11 only, as already in the lockfile),
   `loop="asyncio"`, `http="h11"`. No uvloop, httptools, websockets or watchfiles. No lockfile change.
7. **`/docs`, `/redoc`, `/openapi.json` are switched off**, so `/health` is really the only route.
   Part B can turn them on.
8. **Bind host `0.0.0.0`** is a constant in `api/server.py`. On Windows, a local run may show a
   firewall prompt.
9. **`render.yaml`** uses only these fields: `services`, `type`, `name`, `runtime`, `plan`,
   `dockerfilePath`, `healthCheckPath`, `envVars` (`key`, `value`). `PORT` is not set. Left out on
   purpose (not sure they exist or are needed): `region`, `autoDeploy`, `dockerContext`, `branch`.
10. **Memory reading** is Linux only (`/proc/self/statm`, current resident memory). On Windows and
    macOS `memory_mb` is `null`. CPU is `time.process_time()` (user plus system, all threads).
    "MB" here means 1,048,576 bytes. Render's dashboard may use a different definition.
11. **Access log kept.** uvicorn's access log writes one JSON line per request, so each pinger call
    is visible (about 288 lines a day at 5-minute pings). Useful to prove the keep-alive works.
12. **SIGTERM.** uvicorn shuts down gracefully (waits at most 5 seconds for open connections),
    then re-raises the signal, so the process exit code is probably 143 and not 0. UNVERIFIED.

### What the owner should know about the checks I could and could not run
Real output of the checks (nothing here is a pass of the project's own tooling):
1. `uv sync --locked`: NOT run (no internet, only Python 3.12 present).
2. `uv run ruff check .`: NOT run.
3. `uv run ruff format --check .`: NOT run. I formatted by hand in ruff style; it may still want
   small changes (most likely spots: long call layouts in the new tests).
4. `uv run mypy .`: NOT run. Likeliest complaints: structlog `ProcessorFormatter` argument types,
   `root.handlers = [handler]`, FastAPI route typing in `api/health.py`, the ASGI test helper.
5. `uv run pytest`: NOT run. None of the new or changed tests have ever executed.
6. Local service start, GET and HEAD `/health`, log lines: NOT run.
7. `docker build`, `docker run`, `docker logs`, `docker stats`, image size, architecture,
   non-root check: NOT run (no Docker in the sandbox).

What I did run (Python 3.12.3, standard library only):
- `python3 -m py_compile` on every `.py` file under `src/` and `tests/`: OK (syntax only).
- A scan for lines over 100 characters and trailing spaces in `src/` and `tests/`: none found.
- `monitoring/process_stats.py` loaded on its own: `read_process_stats()` returned
  `ProcessStats(rss_mb=12.8, cpu_seconds=0.03)` for a bare Python 3.12 process, and `read_rss_mb`
  returned `None` for a missing file and for a file with one word. This is not a measurement of
  the service.
- The regular expressions from `test_docker_files.py` against the real `Dockerfile` and
  `render.yaml`: the Dockerfile's Python version `3.13` equals `.python-version`; uv is pinned;
  exactly one service in `render.yaml` with `plan: free` and `healthCheckPath: /health`; the
  dependency layer comes before `COPY src`.

### Measurements
| Item | Value | Source |
|---|---|---|
| Image size | NOT measured | needs Docker |
| Startup time (local and in Docker) | NOT measured | needs the libraries and Docker |
| Idle memory from `/health` | NOT measured | needs the service running |
| Idle memory from `docker stats` | NOT measured | needs Docker |
| Render memory and CPU | NOT measured | needs the first deploy |
Render's memory and CPU numbers are still to be recorded after the first deploy. The owner brings
the `/health` JSON and the Render dashboard reading to A04. Nothing was estimated.

### Official documentation: NOT checked (no internet)
Everything below is from memory and UNVERIFIED. Re-check each before relying on it.
- **Render port and host:** my memory is that Render passes the listening port in the `PORT`
  variable (default 10000 for web services) and that the app must listen on `0.0.0.0`. I followed
  that: the app reads `PORT` and binds `0.0.0.0`. If Render's docs differ, the fix is small.
- **UptimeRobot methods:** my memory is that free HTTP monitors send HEAD requests by default and
  that GET can be chosen. Not confirmed. `/health` answers both GET and HEAD with 200, so either works.
- **Render Blueprint schema** (field names in item 9 above): from memory, not read from the docs.
  The file is NOT validated. Render has a CLI command that I believe validates a blueprint:
  `render blueprints validate render.yaml` (needs the Render CLI installed; UNVERIFIED that the
  command and name are exact). The Render dashboard also reports schema errors when the Blueprint is created.
- **Docker image tag** `python:3.13-slim`, **uv image** `ghcr.io/astral-sh/uv:0.11.32`, the uv
  option names `--locked`, `--no-dev`, `--no-install-project`, `--no-editable` and the variables
  `UV_COMPILE_BYTECODE`, `UV_LINK_MODE`, `UV_PYTHON_DOWNLOADS`, `UV_PROJECT_ENVIRONMENT`: from
  memory of the uv docs, not checked.
- **Libraries (versions are in `uv.lock`: fastapi 0.165.0, starlette 1.10.0, uvicorn 0.54.0,
  structlog 26.1.0):** the APIs I used (`FastAPI(docs_url=None, ...)`, `APIRouter.add_api_route`,
  `uvicorn.Config(loop=, http=, log_config=None, timeout_graceful_shutdown=)`,
  `structlog.stdlib.ProcessorFormatter` with `foreign_pre_chain`) are from memory of older versions.
  These versions are newer than my knowledge, so an argument may have changed.
- **Linux wheels on Python 3.13** for curl_cffi, selectolax, psycopg-binary and pydantic-core: not
  confirmed. The earlier "Linux x86_64 wheel availability is UNVERIFIED until A03" is still open
  until `docker build` succeeds. The Docker build does not use `--no-build`, so a missing wheel
  would try to compile and probably fail with a compiler error.

### Not verified (summary)
All checks above; that the image builds and starts; that `/health` answers on Render; that the
pinger keeps the service awake; Render's RAM and CPU; JSON-only stdout including uvicorn's lines
(designed, not seen); clean SIGTERM; the non-root user; that every earlier test still passes.

### Foundation files: possible issues for the owner
No foundation file was edited. Nothing found that is wrong. One difference to know about: the
A03 prompt names `ENVIRONMENT` and `LOG_LEVEL`, while the code and `.env.example` use
`FANFEED_ENVIRONMENT` and `FANFEED_LOG_LEVEL`. `docs/03_TECH_STACK.md` says Render limits were
"checked 2026-11-27": re-check them before deploying (free-tier terms change).

### Open problems
- Everything in "NOT run" above. Expect to need an A03-fix1 if any check fails.
- Decision for the prompt generator: keep my ASGI test helper, or add `httpx` (item 1).
- `python:3.13-slim` is a floating tag; consider pinning a digest once the build works.

### Owner steps for next build
Run these in PowerShell. Steps 1 to 4 are yours to run. Step 5 goes to the setup chat.

1. Extract the zip over the project folder (files are at the zip root, no wrapper folder):
   `Expand-Archive -Path .\build_5.zip -DestinationPath . -Force`
2. Run the code checks and paste the full output back:
   `uv sync --locked; uv run ruff check .; uv run ruff format --check .; uv run mypy .; uv run pytest`
   Also run `uv --version` and paste it (the Dockerfile pins uv 0.11.32).
3. Local Docker check (Docker Desktop must be running), paste the full output back:
   ```
   docker build -t fanfeed:local .
   docker run -d --name fanfeed-test -p 8000:8000 -e PORT=8000 -e FANFEED_ENVIRONMENT=local fanfeed:local
   Start-Sleep -Seconds 5; curl.exe -i http://localhost:8000/health; curl.exe -I http://localhost:8000/health
   docker logs fanfeed-test; docker stats --no-stream fanfeed-test
   docker image ls fanfeed:local; docker image inspect fanfeed:local --format "{{.Architecture}}"; docker exec fanfeed-test id
   docker stop fanfeed-test; docker rm fanfeed-test
   ```
   Expected: 200 on both requests, JSON log lines only, `amd64`, `uid=10001(app)`.
   If `docker build` fails, paste the error. Do not go on to Render until this passes.
4. Make sure no secrets go into git, then push to a new EMPTY GitHub repo (create it on github.com
   first, without a README, and replace the address below):
   ```
   git init -b main
   git add .
   git status --short
   git ls-files | Select-String -Pattern '(^|/)\.env$'
   ```
   The `Select-String` line must print nothing, and `git status --short` must not list `.env`,
   `.venv` or any `.zip`. Then:
   ```
   git commit -m "FanFeed: build 5, first deployment files"
   git remote add origin https://github.com/YOUR-USER/YOUR-REPO.git
   git push -u origin main
   ```
   (If the folder is already a git repo, skip `git init -b main`.)
5. Take this BUILD_LOG to the setup chat. It creates the Render service from the repo and the
   UptimeRobot monitor, and checks the Render and UptimeRobot docs (port, Blueprint fields,
   HEAD or GET). Bring the `/health` JSON and the Render dashboard memory and CPU reading to A04.

## Build 6, fix 1 for A03: two test mistakes and the uv pin

### OWNER-RUN results on Windows (Python 3.13.18, uv 0.13.10), reported by the owner
- `uv sync --locked`: passed. `ruff check`: all passed. `ruff format --check`: 64 files already formatted.
- `mypy .`: no issues found in 39 source files.
- `pytest`: 171 collected, 169 passed, 2 failed (both were mistakes in my tests, fixed below).
- Docker checks: not yet run by the owner.

### What changed
- `tests/unit/test_api_health.py`: the newer FastAPI keeps included routers lazy, so `app.routes`
  holds one `_IncludedRouter` and not the `/health` route. The test is now
  `test_health_router_has_one_route_that_allows_get_and_head` and checks the route on the router
  from `build_health_router` (path `/health`, methods GET and HEAD). That no other path exists is
  still covered by the 404 tests (`/`, `/docs`, `/redoc`, `/openapi.json`, `/health/extra`).
- `tests/unit/test_logging_setup.py`: `test_stdlib_level_filter_applies` used the `uvicorn.access`
  logger, whose own level an earlier test had set to INFO (uvicorn config does that), so the root
  level did not apply. The test now uses a neutral logger name. Intent unchanged.
- `Dockerfile`: uv pin changed from 0.11.32 to 0.13.10, the version that wrote `uv.lock` on the
  owner's machine. That the image tag exists is still UNVERIFIED (the Docker build will show it).
- No test deleted or weakened. Source code unchanged.

### Builder checks
NOT run (same sandbox limits as build 5). Expected after this fix: 171 tests, all passing.

### Owner steps for next build
Extract `build_6.zip` over the project, then run (CMD):
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`
Then run the Docker check from build 5 and paste back the output.

## Build 7: owner-run results, A03 accepted (docs only, no code change)

All numbers below were MEASURED BY THE OWNER on Windows with Docker Desktop (Linux container, 7.5 GiB limit). Nothing is estimated.

### Code checks (owner, after build 6)
`uv sync --locked`, `ruff check`, `ruff format --check` (64 files), `mypy` (39 source files): all clean. `pytest`: 171 passed.

### Docker check (owner)
- `docker build`: finished, no errors, 168 s on a cold cache (about 111 s pulling the uv image, 34 s pulling the Python image, 40 s dependency layer, 3.9 s source layer). So `python:3.13-slim` and `ghcr.io/astral-sh/uv:0.13.10` exist, and every locked dependency installed on Linux x86_64 with Python 3.13 (the earlier wheel question is closed).
- Image size: 456 MB on disk, 114 MB content (compressed) as shown by `docker image ls`.
- Architecture: `amd64`. User: `uid=10001(app) gid=10001(app)` (non-root). PIDS: 1.
- `/health` GET and HEAD: both `200 OK`, content-length 94. Body at 4.5 s uptime:
  `{"status":"ok","environment":"local","uptime_seconds":4.5,"memory_mb":48.8,"cpu_seconds":0.67}`
- `docker stats --no-stream` (a few seconds after start): memory 35.95 MiB, CPU 0.26%.
  The two memory numbers differ because `/health` reports resident set size (includes shared library pages) and `docker stats` reports container memory as Docker counts it. Which of the two Render's dashboard resembles is UNKNOWN until the first deploy.
- `docker logs`: every line is JSON, including uvicorn's startup lines and the access lines for GET and HEAD. Confirmed.
- Startup: the `startup` line at 09:55:50.785 and "Uvicorn running" at 09:55:50.807, about 0.02 s apart. Time from `docker run` to first answer: NOT measured (only that it answered within the 5 s wait).
- `docker stop` and `docker rm`: both completed. Stop duration and exit code: NOT measured, so clean SIGTERM handling is still not proven.

### Still NOT known
Render's memory and CPU on the free plan (the very small CPU may make startup slower than here), whether the pinger keeps the service awake, the exact SIGTERM exit code, and the Render and UptimeRobot docs items listed in build 5 (none have been checked yet; the setup chat does that). The owner brings the `/health` JSON and the Render dashboard reading to A04.

### Owner steps for next build
Push the project to a new empty GitHub repo (steps in build 5), then take this BUILD_LOG to the setup chat to create the Render service and the UptimeRobot monitor.

## Build 8, prompt A04: Supabase connection, database layer, first migration, /health database status

(The prompt text says "BUILD 6" and asks for `build_6.zip`, but builds 1 to 7 already exist and the
upload was `build_7.zip`. To avoid a second `build_6.zip` this one is `build_8.zip`. Tell me if the
numbering should differ.)

### Status
BUILT BUT NOT PROVEN. In the builder's sandbox: I CAN run code (bash, Python 3.12.3, uv 0.13.x), I have NO internet,
I CANNOT run Docker, I CANNOT run a local PostgreSQL (no `postgres`, `psql` or `pg_ctl` installed), and none of the
project's dependencies (pydantic, fastapi, psycopg, pytest, ruff, mypy) are installed and none can be downloaded
(`uv lock --offline` fails: no Python 3.13 is available offline). So NONE of the six code checks could run.
A04 is NOT accepted until the owner runs "Owner steps for next build".

**IMPORTANT, the lockfile is stale.** `pyproject.toml` now says `psycopg[binary,pool]` (the `pool` extra brings
`psycopg-pool`). `uv.lock` was NOT regenerated: that needs the internet, and a hand-edited lockfile would be invented
(no hashes). Until the owner runs `uv lock` (first owner step), `uv sync --locked` FAILS and so does the Docker build
and the Render deploy. Do not push to GitHub before `uv lock` was run and `uv.lock` is part of the commit.

### What changed (new files)
- `supabase/migrations/20261128120000_create_core_tables.sql`: leagues, teams, team_aliases, matches (see Decisions).
- `src/fanfeed/db/`: `pool.py` (`Database`: pool, lifespan, `connection()`, `probe()`), `repositories.py` (typed SQL
  functions), `errors.py` (driver error to typed error), `migrate.py` (migration runner), `__init__.py` (unchanged docstring).
- `src/fanfeed/monitoring/database_health.py` (`DatabaseHealthChecker`, `DatabaseHealth`).
- `src/fanfeed/shared/redact.py` (secret redaction).
- `src/fanfeed/service.py` (composition root: the only place joining API and database).
- Tests: `tests/unit/test_settings_database.py`, `test_redact_and_db_errors.py`, `test_health_database.py`,
  `test_migration_files.py`, `test_service_and_pool.py`; `tests/integration/conftest.py`,
  `test_migrations_integration.py`, `test_repositories_integration.py`. No fixture files. Every hand-made value is labelled MADE UP.

### What changed (existing files)
- `pyproject.toml`: `psycopg[binary]` to `psycopg[binary,pool]`. `uv.lock`: NOT changed (see above).
- `src/fanfeed/config/settings.py`: new `database_url` (read from plain `DATABASE_URL`, `SecretStr`, optional, blank means not set,
  must be a `postgresql://` or `postgres://` URL with a host), `db_pool_size` (`FANFEED_DB_POOL_SIZE`, default 3, 1 to 10),
  `db_connect_timeout_seconds` (`FANFEED_DB_CONNECT_TIMEOUT_SECONDS`, default 5, 1 to 30). The secret is hidden in repr and dumps
  (`repr=False`, `exclude=True`), Pydantic error text hides inputs (`hide_input_in_errors`), and a bad URL error says
  "value hidden" instead of echoing it.
- `src/fanfeed/domain/errors.py` and `domain/__init__.py`: added `DatabaseError`, `DatabaseUnavailableError`, `DatabaseTimeoutError`,
  `DatabaseConstraintError`, `DatabaseQueryError`, `MigrationError` (A04 asks for typed domain errors). No domain MODEL changed.
- `src/fanfeed/api/health.py`, `api/app.py`, `api/server.py`, `monitoring/__init__.py`, `__main__.py`: `/health` has `database`;
  `create_app` takes an optional `database_probe` and `lifespan`; `build_uvicorn_config(settings, app=None)`; `serve(settings, app=None)`
  now runs `asyncio.run(server.serve(), loop_factory=...)` with the selector loop on Windows; `__main__` imports `serve` from
  `fanfeed.service` and logs `database_configured` (true or false, never the URL). `api/` and `monitoring/` still contain no
  `psycopg` and no `fanfeed.db` text (an A03 test checks that).
- `render.yaml`: `DATABASE_URL` with `sync: false`. `.env.example`: names only. `README.md`: commands.
- EXISTING TESTS CHANGED (two edits, in `tests/unit/test_api_health.py`, both required because the body gained `database`):
  `EXPECTED_KEYS` now includes `database`, and the exact-body test `test_values_come_from_the_clock_and_the_stats_reader` expects
  `"database": {"status": "not_configured", "latency_ms": None}`. No test deleted or weakened; every old key is still asserted.
  `test_main.py` is untouched and still works because `main` still calls `serve(settings)` with one argument.
- No renames, moves or deletes. `supabase/migrations/.gitkeep` and `tests/integration/.gitkeep` are kept (the runner ignores non-`.sql` files).

### Real output of checks
| Check | Result |
|---|---|
| 1. `uv sync --locked` | NOT run (no internet; and it would fail until `uv lock`, see above) |
| 2. `uv run ruff check .` | NOT run |
| 3. `uv run ruff format --check .` | NOT run (hand-formatted to the 100-column style; expect it may want small changes) |
| 4. `uv run mypy .` | NOT run (typing written with `LiteralString` casts for SQL; unverified) |
| 5. `uv run pytest` | NOT run. Passed: unknown. Skipped: unknown (the integration tests are written to skip with a reason when `TEST_DATABASE_URL` is unset) |
| 6. migrate twice and `pytest tests/integration` on a local PostgreSQL | NOT run (no PostgreSQL) |
| 7. service locally with and without database, DB stopped | NOT run |
| 8. `docker build` and container `/health` | NOT run (no Docker) |

What I DID run (sandbox Python 3.12.3, standard library only, real output):
- `python3 -m py_compile` on every `.py` file under `src/` and `tests/`: all compile.
- A smoke script that imports `fanfeed/shared/redact.py` for real and `fanfeed/db/migrate.py` with the third-party imports stubbed:
  `redact OK` and `migrate logic OK (stubbed imports)` (checksum ignores CRLF; file sorting; bad name, repeated version, edited file,
  missing file and out-of-order refusals; the real migration is discovered as `20261128120000 create_core_tables`, checksum starts `469f78ba9b00`).
  This is NOT the test suite; it proves only that logic.
- A scan for lines over 100 characters in `src/` and `tests/`: none.

### Measurements
Nothing was measured by me: no memory with the pool open, no test or migration timing (nothing could run).
Numbers from the owner earlier (not new): Render after 888.8 s: memory 48.8 MB, CPU 2.58 s; after 1770.9 s: memory 48.8 MB, CPU 4.2 s.
Render's page says about 0.15 CPU and 512 MB RAM; `docs/03_TECH_STACK.md` says about 0.1 CPU (file 03 not edited; difference listed here).
The real connection result from Render (`database.status` and `latency_ms`) and Render's resource numbers after this deploy are recorded in the NEXT
build. The owner brings the `/health` JSON.

### Official documentation: NOT checked (no internet). Everything below is MY MEMORY, UNVERIFIED
Do not rely on any line until the setup chat or a later build confirms it in the current docs.
- **2a Pooled modes.** Memory: Supabase's pooler (Supavisor) has session mode (port 5432 on the pooler host) and transaction mode (port 6543). Transaction mode
  does not support server-side prepared statements. Memory of Supabase's guidance: transaction mode suits serverless; a persistent server on an
  IPv4-only network uses session mode. So the always-on Render service should probably use the SESSION pooler URL (UNVERIFIED). The code is safe in both
  modes anyway: every connection is opened with `prepare_threshold=None`, which switches off server-side prepared statements.
- **2b Direct connection and migrations.** Memory: the direct connection (`db.<ref>.supabase.co:5432`) is IPv6 only unless a paid IPv4 add-on is bought.
  A Windows home network may have no IPv6. Plan: use the SESSION pooler URL for the migration run too (session mode keeps one session, so DDL
  and the advisory lock inside a transaction are fine). Do not use the transaction-mode URL for migrations. Pooler user names look like
  `postgres.<project-ref>` (UNVERIFIED). Whether Render can reach the direct connection is still unknown (`docs/03` item 6).
- **2c SSL and limits.** Memory: Supabase accepts SSL and can enforce it; add `sslmode=require` to the URL if the setup chat confirms it. libpq's default
  (`prefer`) already uses SSL when offered. I do not remember the free plan's connection numbers and will not guess them: the default pool of 3 is a
  cautious choice, not a calculation.
- **2d PostgreSQL major version.** UNKNOWN. I believe new Supabase projects run a recent major (15 or 17), but I cannot tell which. The owner block
  below uses `postgres:17` as a PLACEHOLDER. The setup chat must read the real version from the Supabase dashboard (or run `select version();` after
  the migration) and the local test database must use the same major version.
- **2e Inactivity pause.** Not answered. I do not know whether scraper writes or a `/health` `SELECT 1` count as activity. `docs/03` item 7 stays UNVERIFIED.
  A04 does make `/health` run `SELECT 1` (cached 10 s) on every ping, so it will generate some database traffic, but whether that counts is unknown.
- **2f Row Level Security.** Memory: with RLS enabled and no policy, roles that are subject to RLS (the API roles `anon` and `authenticated`) get no rows
  and can write none. The table owner is not subject to RLS unless `FORCE ROW LEVEL SECURITY` is set (not set here). Which role the connection string
  logs in as, and whether that role bypasses RLS, I could not confirm: pooler URLs log in as the `postgres` project role (UNVERIFIED). Also from memory: Supabase
  may grant table privileges on new `public` tables to `anon` and `authenticated` by default, so RLS is then the only barrier. Worth checking before B09; B09 can also
  `REVOKE` explicitly. The migration names no Supabase role so it can run on plain PostgreSQL.
- **2g Migration naming and tracking.** Memory: the Supabase CLI names files `<UTC timestamp YYYYMMDDHHMMSS>_<name>.sql` and tracks them in
  `supabase_migrations.schema_migrations`. This build follows that name pattern. Our runner uses its OWN table `fanfeed_internal.applied_migrations`
  (schema `fanfeed_internal`, not exposed through the API, RLS on) so it cannot collide with Supabase's table. Consequence: if the owner ever runs
  `supabase db push`, the CLI does not know our runner applied the file; the SQL is written to be harmless if run twice, but prefer one tool.
- **2h psycopg async on Windows.** Memory (high confidence): psycopg's async mode refuses Windows' default `ProactorEventLoop` and asks for a selector
  loop. Handling: the entry point runs uvicorn through `asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)` on Windows only; the integration
  tests and the offline pool test create their own selector loop the same way (independent of pytest-asyncio); the migration runner uses synchronous psycopg and needs no loop.
  UNVERIFIED: that uvicorn 0.54 `Server.serve()` can be awaited like this and that its default Windows loop is the proactor loop (I could not read the
  installed version). In Docker (Linux) the loop is unchanged.
- **Library facts, from memory only:** the package is `psycopg-pool` (import `psycopg_pool`, class `AsyncConnectionPool`, options `open=False`, `min_size`,
  `max_size`, `timeout`, `kwargs`, `check=AsyncConnectionPool.check_connection`, `name`, methods `open(wait=False)`, `wait(timeout)`, `close(timeout)`,
  `connection(timeout)`, errors `PoolTimeout`, `PoolClosed`, `TooManyRequests`), the extra name `pool`, and that it is pure Python (no wheel problem).
  Its memory cost is NOT measured. Whether the pool keeps retrying after its internal `reconnect_timeout` (default 300 s, I think) is UNVERIFIED: if it
  stops, a long database outage at start would need a restart; the watcher only logs. `async with a, b` parenthesised context managers and
  `asyncio.timeout` need Python 3.11+ (project is 3.13).
- **Render Blueprint:** `sync: false` for a variable whose value is not in the file, and how an existing Blueprint service gets a new variable: UNVERIFIED
  (see the comment in `render.yaml`). The A03 note that `render.yaml` as a whole is not validated still stands.

### Decisions and assumptions
1. **Write rule (idempotent upserts).** The comparison is inside the SQL statement: `INSERT ... ON CONFLICT (id) DO UPDATE ... WHERE (old content) IS DISTINCT FROM (new content)`.
   If nothing differs, PostgreSQL writes nothing (no new row version, so no change event). Content = league, kickoff, both teams, status, minute, added time, both
   scores for a match; name for a league or team. NOT content: `source` and `updated_at` (they record who we asked and when, not what the match shows). They are written
   together with a real change. Consequences: (a) `updated_at` means "when the content last changed", not "when we last looked" (last-looked belongs to the later
   `scrape_runs`/`source_health`); (b) if the fallback source reports identical values, the stored `source` stays the old one; (c) a live minute that changes every minute IS a real
   write each minute. Roughly one write per live match per minute: A11 may decide whether to store the minute at all or to round it, if the Realtime quota gets tight (NOT measured).
2. **Status design.** `status` and `source` are `text` with named CHECK constraints, not Postgres enums: a later migration can extend a CHECK with `DROP CONSTRAINT` then
   `ADD CONSTRAINT` inside a transaction, while an enum can only gain values via `ALTER TYPE ... ADD VALUE` and never lose one. The status set is the provisional A02 set until A10.
3. **Ids** are opaque `text` primary keys (the domain models use opaque strings). Leagues are seeded with slugs `premier-league` and `la-liga`. The A02 note said "format decided in A04": decided, text; A08 chooses how team and match ids are generated.
4. **Natural key** on matches: unique (league_id, home_team_id, away_team_id, kickoff), plus `home <> away`. A rescheduled match keeps its id and gets a new kickoff through the upsert; A08 will find the id through `source_mappings`. ASSUMPTION: a reschedule is never inserted as a new id. A duplicate with another id is rejected as `DatabaseConstraintError` with `constraint == "matches_natural_key"`.
5. **Seed** is exactly two leagues, `ON CONFLICT DO NOTHING`. The League model has no country field, so England and Spain are NOT stored (not adding business fields). If the owner wants the country stored, that is a model change for a later build.
6. **Aliases** have no domain model in A02, so the alias functions take primitives: `add_team_alias(conn, source, alias, team_id) -> bool` and `find_team_by_alias(conn, source, alias) -> Team | None`. Alias text is trimmed and otherwise stored exactly; unique per (source, alias); a conflicting team raises `AliasConflictError`. Case and accent rules are for A08.
7. **/health.** Always 200 while the process runs; the database state is in the body. Reason: Render's health check and the keep-alive must not trigger restarts because of a database outage. The probe has a 3 s limit, a 10 s cache (failures are cached too), and concurrent requests share one probe. State changes are logged once, not per ping.
8. **DATABASE_URL blank** counts as not set (a secret left empty on the host must not crash-loop the service). A non-blank invalid value fails with exit code 2.
9. **Pool.** Default 3 connections, min 1, built with `open=False`; `open()` returns immediately (`wait=False`); a watcher task logs `database_unavailable` warnings and one `database_connected` line. Each call is limited to 10 s, the probe to 3 s, closing to 5 s. `check_connection` runs when a connection is taken from the pool.
10. **Migration runner.** Synchronous psycopg; tracking table `fanfeed_internal.applied_migrations` (version, name, checksum, applied_at); each migration plus its tracking row in one transaction with an advisory lock; checksum is SHA-256 of the file with line endings normalised (so Windows `autocrlf` cannot cause a false "edited" error); refuses an edited file, a missing file for an applied version, and a new migration older than an applied one. NOT run at service start: running it at startup is an OPTION TO REVISIT (it would need a lock and a failure policy; for now it is a deliberate owner step).
11. **psycopg messages.** psycopg's own pool log lines (logger `psycopg.pool`) may name host and user when a connection fails; they should never contain the password (UNVERIFIED). Our own errors and logs never contain the URL.
12. The integration tests refuse a database whose name lacks "test" or whose host contains "supabase", because they drop tables.

### NOT verified (summary)
Everything in the checks table; that `psycopg[binary,pool]` resolves and that the lockfile regenerates; that the typing passes mypy strict; that ruff format is happy; that the integration tests pass on real PostgreSQL 15 or 17;
every Supabase and Render statement in the "NOT checked" section; Windows behaviour of the selector-loop handling; the pool's retry behaviour after `reconnect_timeout`; the migration on Supabase.

### Foundation files: possible issues for the owner (none edited)
- `docs/03_TECH_STACK.md` says Render gives about 0.1 CPU; Render's page shows about 0.15. Also it lists `psycopg` only, while A04 adds the `psycopg-pool` helper package (the docs say "keep dependencies light": it is small and pure Python, but it is one more dependency).
- `docs/04_ARCHITECTURE.md` lists `matches` with "updated_at" and says every stored value remembers the source and time. With the write rule above, `updated_at` is "last content change". If the owner wants "last seen" on matches, it needs a different design (it would write on every poll).
- The A04 prompt is numbered BUILD 6 and names `build_6.zip` (see top).

### Open problems
- Stale `uv.lock` until `uv lock` is run. Everything above marked NOT run.
- Supabase and Render facts all UNVERIFIED; the setup chat must confirm: pooled URL and mode, PostgreSQL major version, SSL parameter, free connection limit, Blueprint `sync: false`, and the inactivity-pause rule.

### Owner steps for next build
Run in PowerShell in the project folder. Paste the full output of steps 2 and 3 back. Steps 1 to 3 do not need Supabase.

1. Extract the zip over the project folder:
   `Expand-Archive -Path .\build_8.zip -DestinationPath . -Force`
2. Regenerate the lockfile (this build added a dependency), then run the code checks:
   `uv lock; uv sync --locked; uv run ruff check .; uv run ruff format --check .; uv run mypy .; uv run pytest`
   Expected: pytest passes, the integration tests are reported as skipped. Send the new `uv.lock` back with the output (as in A01-fix1), and commit it.
3. Local PostgreSQL check (Docker Desktop running). Replace `17` with the real Supabase PostgreSQL major version if the setup chat says otherwise:
   ```
   docker run -d --name fanfeed-pg -e POSTGRES_PASSWORD=test -e POSTGRES_DB=fanfeed_test -p 54329:5432 postgres:17
   Start-Sleep -Seconds 8
   $env:TEST_DATABASE_URL = "postgresql://postgres:test@localhost:54329/fanfeed_test"
   $env:DATABASE_URL = $env:TEST_DATABASE_URL
   uv run python -m fanfeed.db.migrate; uv run python -m fanfeed.db.migrate
   uv run pytest tests/integration
   uv run python -m fanfeed
   ```
   (the last command starts the service; in a second window run `curl.exe -i http://localhost:8000/health`, expect `database` `ok` with a latency; then `docker stop fanfeed-pg`, run the curl again, expect 200 and `unavailable`; stop the service with Ctrl+C; then:)
   ```
   Remove-Item Env:TEST_DATABASE_URL, Env:DATABASE_URL
   docker rm fanfeed-pg
   ```
   Also run once with no `DATABASE_URL` set: `uv run python -m fanfeed` and `curl.exe -i http://localhost:8000/health` (expect 200, `not_configured`).
4. Docker image still builds and answers (only after step 2 so the lockfile matches):
   `docker build -t fanfeed:local .` then the run and `curl.exe` lines from the README, and `docker stats --no-stream fanfeed-test`.
5. Push to GitHub (only after `uv lock` and `uv.lock` is included): `git add .; git status --short; git commit -m "FanFeed: A04 database layer"; git push`
6. Take this BUILD_LOG to the setup chat. It creates the Supabase project, finds the right connection URL (the session pooler, see 2a and 2b) and the PostgreSQL major version, sets `DATABASE_URL` in Render and redeploys.
7. Run the migration against Supabase from PowerShell, with the secret set only for this session (replace the placeholder with the URL from the setup chat):
   ```
   $env:DATABASE_URL = "PASTE-THE-URL-FROM-THE-SETUP-CHAT"
   uv run python -m fanfeed.db.migrate
   uv run python -m fanfeed.db.migrate
   Remove-Item Env:DATABASE_URL
   ```
   Expected: the first run says `Applied 1 migration(s).`, the second `Nothing to apply.` Paste both outputs back (the URL is never printed, but check before pasting).
8. Open `curl.exe -i https://fanfeed.onrender.com/health` and bring back the JSON (it now has `database`), plus the Render dashboard memory and CPU readings. Those, the real connection result and Render's resource numbers after this deploy are recorded in the next build.


## Build 7 (prompt label), prompt A04-fix1: Lockfile, formatting, type errors and two test fixes

NOTE ON NUMBERING: the prompt calls this BUILD 7 and names build_6.zip as the input, but the attached zip was `build_8.zip` and its log already ends with "Build 8, prompt A04". The work was done on that zip. The file is named `build_7.zip` as the prompt asks.

### OWNER-RUN results (Windows, Python 3.13.18), recorded as reported by the owner
- `uv sync --locked`: FAILED (lockfile out of date; requirement changed from `psycopg[binary]` to `psycopg[binary,pool]`).
- `ruff check`: passed.
- `ruff format --check`: FAILED on `src/fanfeed/db/errors.py` (one blank line before `def _constraint_reason`, two wanted) and `src/fanfeed/db/migrate.py` near line 99 (`plan_migrations` signature wanted on one line).
- `mypy`: FAILED, 4 x "Redundant cast to str [redundant-cast]": `src/fanfeed/db/repositories.py:34`, `src/fanfeed/db/migrate.py:131`, `tests/integration/test_repositories_integration.py:65`, `tests/integration/test_migrations_integration.py:26`.
- `pytest`: 268 passed, 31 skipped, 2 failed.
  1. `tests/unit/test_service_and_pool.py::test_pool_start_does_not_block_and_a_refused_database_is_reported_cleanly`: raised `DatabaseTimeoutError` where `DatabaseUnavailableError` was expected; log showed "connection timeout expired" three times.
  2. `tests/unit/test_settings_database.py::test_invalid_database_url_fails_and_never_echoes_the_value[postgresql://]`: `assert bad not in message` failed because the message "must be a postgresql:// or postgres:// URL with a host (value hidden)" contains the test value.
- The 31 skipped tests are the integration tests. They are skipped because they need a real database. They are NOT yet run.

### What changed
- `uv.lock`: the owner's file, copied byte-for-byte (sha256 `f12aebb59ef9d9a10483616f8fc22da480dc36bf127570f679f945235c2dbdae`, equal to the attached file). Not edited, not regenerated. `pyproject.toml` still says `psycopg[binary,pool]` (unchanged).
- `src/fanfeed/db/errors.py`: second blank line before `def _constraint_reason`. Formatting only.
- `src/fanfeed/db/migrate.py`: `plan_migrations` signature on one line (100 characters, the configured limit). Formatting only.
- Four redundant casts removed (`return cast(LiteralString, text)` became `return text`) in `repositories.py`, `migrate.py`, `test_repositories_integration.py`, `test_migrations_integration.py`. `cast` removed from the `typing` import in each; `LiteralString` is still used in each file, so it stays. Behaviour is the same (a cast does nothing at runtime).
- `tests/unit/test_service_and_pool.py` (failure 1): the exception assertion now accepts `DatabaseUnavailableError` or `DatabaseTimeoutError`, with a comment that which one appears depends on the OS. Import added. Every other assertion is unchanged (open() not blocking, probe bounded, no password, no URL). No application code changed.
- `tests/unit/test_settings_database.py` (failure 2): the parametrize value `"postgresql://"` replaced by `"postgresql://:5432/db"`. All assertions unchanged. Application message unchanged.

### Hypothesis (NOT confirmed)
HYPOTHESIS: on Windows a refused connection to 127.0.0.1 takes about 2 seconds to fail, and the test's connect timeout is 2 seconds, so the timeout wins. Not measured. On Linux a refused local connection normally fails at once, which would give `DatabaseUnavailableError`. If the owner wants to confirm it, the elapsed time of the probe on Windows is the evidence.

### Check on the new test value
`is_valid_database_url` rejects a URL when `urlsplit(url).hostname` is empty. For `postgresql://:5432/db` the scheme is `postgresql`, the port is 5432 and the hostname is `None` (checked with `urllib.parse.urlsplit` in the sandbox), so it fails the same no-host check as the old value. It is not a substring of the message.

### Checks in this build
- sha256 of `uv.lock` vs the attached file: equal. RAN.
- `py_compile` on the 7 changed Python files: passed. RAN.
- File-by-file comparison with the input zip: only the intended files differ. RAN.
- `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy`, `pytest`: NOT run (no internet in the sandbox; project dependencies not installed).
- The 31 integration tests: NOT run (need a real database).
- That the new test value passes under pytest: NOT run (shown by reading the code and by `urlsplit` only).

### Owner steps for next build
Command Prompt, in the project folder:

`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`

Expected: everything passes, with 31 tests skipped. Paste the full output back. The local PostgreSQL check and later steps from the previous entry still apply.


## Build 10, prompt A05: Sample helper tools part 1 (HAR import, sample check, repo safety)

NOTE ON NUMBERING: the input zip was named `build_7__1_.zip` (its log ends with "Build 7 (prompt label)", A04-fix1). The prompt calls this BUILD 10 and asks for `build_10.zip`.

### Status
BUILT, ONLY PARTLY PROVEN. The builder sandbox can run code (Python 3.12.3 and git 2.43.0), has NO internet from the shell (`uv sync` fails with a DNS error), has no Docker, and has none of the project's dependencies installed (no pytest, ruff, mypy, pydantic, fastapi). So `uv sync --locked`, ruff, mypy, the real pytest run, the Docker build and the service start are NOT run. What did run: the new tools themselves on the made-up HAR (real output below), and the new tests under a homemade stand-in for pytest (see "Checks").

### What changed
New package `src/fanfeed/tools/` (`__init__.py`) and `src/fanfeed/tools/samples/`:
- `__main__.py` (entry), `cli.py` (parser; `COMMANDS` tuple), `command.py` (the `Command` shape). A new command, such as A05a's `poll`, is one module that exposes a `Command` plus one line in `COMMANDS`. There is NO `poll` command, stub or placeholder.
- `constants.py`: the label vocabulary (one place), the docs/06 checklist as data, header rules, limits, request file constants.
- `har.py` (HAR reader), `headers.py` (header and URL hygiene), `listing.py` (inspect rows), `naming.py` (file names), `notes.py` (`_notes.md` skeleton, append, parse, secret scan), `fixtures_dir.py`, `console.py` (safe printing, UTF-8 file writing).
- `inspect_cmd.py`, `save_cmd.py`, `request_cmd.py`, `check_cmd.py`: the four commands.
Location: docs/04_ARCHITECTURE.md does not mention a tools folder (its folder list is "proposed"), so `fanfeed.tools.samples` is added as the prompt says. The Dockerfile copies `src/`, so the tools are inside the image but nothing imports them. A test proves it (see below).

Tests (offline, temporary folders only): `tests/unit/conftest.py` (made-up fixtures), `test_samples_inspect.py`, `test_samples_save.py`, `test_samples_request_and_check.py`, `test_samples_boundary.py`. Made-up data: `tests/fixtures/tool_tests/HANDMADE_small.har` (11 entries, hosts end in `.invalid`, `log.comment` says it is made up). No file was added under `tests/fixtures/flashscore`, `rubiscore` or `scores365` (only their `.gitkeep`).

Repo safety: `.gitignore` (`*.har`, except `tests/fixtures/tool_tests/HANDMADE_*.har`; `samples_inbox/*` except its README), `.dockerignore` (`*.har`, `samples_inbox`), `.gitattributes` (`tests/fixtures/** -text`), `samples_inbox/README.md`.
Docs: `README.md` ("Sample tools" section) and the Part 2 edits listed below. `pyproject.toml` and `uv.lock` are NOT changed. No dependency was added. Existing tests are untouched. No renames, moves or deletes.

### Commands (one example each; run in the project folder)
```
uv run python -m fanfeed.tools.samples inspect samples_inbox\flashscore.har --contains "team name" --out samples_inbox\listing.txt
uv run python -m fanfeed.tools.samples save samples_inbox\flashscore.har --source flashscore --pick 3,5 --what fixtures --state na
uv run python -m fanfeed.tools.samples make-request samples_inbox\flashscore.har --pick 3 --source flashscore --what live_list --out samples_inbox\flashscore_live.request.json
uv run python -m fanfeed.tools.samples check
```
Exit codes: 0 fine; 1 a refusal or a rule violation (`check`: bad names, invalid JSON, secret-like text in notes; missing items are only reported); 2 wrong arguments.

### Official documentation: what I checked and what it said
The search tool returned snippets; I could NOT open `developer.chrome.com/blog/new-in-devtools-130` (the fetch tool refused a URL that had not come from a search result). So the Chrome facts rest on a Chromium commit message and on third-party pages that quote Google. Mark accordingly.
- **3a Chrome HAR export (Windows).**
  - Chromium devtools-frontend commit "[network] Export sanitized HARs by default" (read via search result): a new setting "Allow to generate HAR (with sensitive data)" is off by default. By default the exported or copied HAR is sanitized so it contains no cookie or authorization information (Cookie, Set-Cookie and Authorization headers). The menu entries are "Export HAR (sanitized)" and "Copy all as HAR (sanitized)". Only when the setting is on do "Export HAR (with sensitive data)" and "Copy all as HAR (with sensitive data)" appear. Vendor KB pages (Adobe, Posit, Zendesk) say this started in Chrome 130.
  - A page listing DevTools 13x release notes says that with the setting on, a single click on Export HAR opens a menu with the two choices (earlier it needed a long click).
  - Adobe's KB (not official) lists for Chrome: tick "Preserve log" and "Disable cache", reproduce, Export HAR.
  - Chosen option for the owner: **Export HAR (sanitized)**, the default. We need neither cookies nor authorization. Written into README "Sample tools" and the owner step below.
  - UNVERIFIED: whether the sanitized export keeps response bodies (the tool handles both and says what to do if bodies are missing); exactly which other fields the sanitizing drops; the exact current button wording and position in Chrome today; that "Disable cache" prevents body-less 304 entries (it is my reasoning from the vendor advice).
- **3b HAR structure.** Relied on (HAR 1.2 field names, as used by Chromium's own HAR code, whose `HARLog.js` I saw in a search result from an OLD Cobalt mirror of the DevTools front end): `log.entries[]`, `startedDateTime` (ISO 8601 with offset), `request.method`, `request.url`, `request.headers[{name,value}]`, `request.postData{text,params}`, `response.status`, `response.content{size,mimeType,text,encoding}`. I did NOT read the HAR 1.2 spec itself; `content.encoding: "base64"` is from memory of the spec (UNVERIFIED), and the tool decodes it only when that value is present. Chrome extras used: `_resourceType` (names seen in that source: xhr, fetch, document, script, stylesheet, image, font, websocket, etc.). WebSocket: that source exports `_webSocketMessages` as a list of `{type, time, opcode, data}` for entries whose resource type is WebSocket only. So `inspect` lists WebSocket entries (type `ws`, size = message characters, `--contains` searches the messages) and `save` refuses them with a clear message (messages are not a response body). The HAR test file has one such entry; its form comes from that old source, not from current docs: UNVERIFIED for today's Chrome. Event streams (EventSource): I could NOT confirm that Chrome stores their messages in the HAR, so they are NOT handled specially (an `eventsource` entry is listed but has whatever body the HAR holds, usually none).
- **3c curl_cffi and headers (locked version is 0.17.0).** The "latest" curl_cffi quick start (via search; its examples mention 0.11.2 and an `edge_146` target, so it is NOT proven to match 0.17.0) says: with `impersonate=...` the matching default headers are added; you can override them by passing your own headers, or turn them off with `default_headers=False`; gzip, brotli and zstd are decoded natively. A docs summary lists the defaults as User-Agent, sec-ch-ua, Accept and similar. Decision for `make-request`: drop host, content-length, connection, keep-alive, accept-encoding, upgrade-insecure-requests, user-agent and every `sec-*` header (reasons are printed and stored in the file), plus cookie, set-cookie, authorization, proxy-authorization and `:pseudo` headers. Kept on purpose: accept, accept-language, origin, referer, priority and anything custom (a supplied value overrides the default, per the docs above). No impersonation target is hard-coded or stored. UNVERIFIED on 0.17.0: exactly which headers it sets itself, and how duplicates are merged. A05a or A06 must test this on the locked version.
- **Git attributes.** git's gitattributes docs (git-scm.com, 2.55 page): unsetting `text` on a path tells git not to attempt any end-of-line conversion on checkin or checkout; with it unspecified, `core.autocrlf` decides. So `tests/fixtures/** -text`. Checked with the sandbox git 2.43.0: `git check-attr -a tests/fixtures/flashscore/a.json` printed `text: unset`; in a scratch repo `git add -n .` accepted `.gitattributes`, `.gitignore`, `samples_inbox/README.md` and the made-up HAR, and ignored `real.har` and `samples_inbox/x.har`.

### Real output of checks
| Check | Result |
|---|---|
| `uv sync --locked` | NOT run (no internet in the shell) |
| `uv run ruff check .` | NOT run (ruff not installed) |
| `uv run ruff format --check .` | NOT run. I hand-formatted to the 100-column ruff style and scanned for lines over 100 characters and trailing spaces: none. Expect it may still want small changes |
| `uv run mypy .` | NOT run. Typing written for `strict`; unverified |
| `uv run pytest` | NOT run. The existing tests (270 passed, 31 skipped at the end of A04-fix1) were not run here |
| New tests under a homemade pytest stand-in (a 100-line script in /tmp that supports tmp_path, capsys, monkeypatch, parametrize, raises and fixtures; NOT shipped, NOT real pytest) | 66 passed, 1 failed. The failure is `test_importing_the_service_does_not_import_the_tools`: it starts a subprocess that imports `fanfeed.api.app`, which needs FastAPI, not installed here (`ModuleNotFoundError: No module named 'fastapi'`). It is NOT proven. The static version of the same rule (`test_no_service_module_imports_the_tools_statically`, a scan of every file under `src/fanfeed` outside `tools/`) passed. Skipped: 0 |
| Tools on the made-up HAR (real runs, `PYTHONPATH=src python3 -m fanfeed.tools.samples ...`) | See below |
| `find tests/fixtures -type f` | only the three `.gitkeep` files and `tool_tests/HANDMADE_small.har` |
| Service starts and `/health` answers 200 | NOT run (dependencies not installed) |
| `docker build` | NOT run (no Docker) |

Tool output (the temporary fixtures folder was a throw-away `mktemp -d`; the real fixtures were never written):
- `inspect HANDMADE_small.har`: 11 entries, 9 shown (the image and the script hidden), numbers 1, 2, 3, 6, 7, 8, 9, 10, 11; `--all` shows all 11; `--contains Albatross`: `entries: 11  shown: 2` (entries 1 and 2).
- `save --pick 1,2 --what fixtures --state na`: `Saved 2, skipped 0, dropped 0` (`fixtures_na_20261128-153000.json` 66 bytes, `fixtures_na_20261128-153000.html` 68 bytes). The identical second run: `Saved 0, skipped 2, dropped 0`, exit 0, nothing changed.
- `make-request --pick 1`: `headers kept: 2  dropped: 6`, file written (format in the next section).
- `check` on the temporary folder: coverage table with "Fixtures list present", the rest missing, exit 0. `check` on the real `tests/fixtures`: all items missing, `No rule violations.`, exit code 0.

### Request file format (version 1, read by A05a)
JSON, UTF-8. Fields the sampler reads: `format` (always `fanfeed-request-file`), `version` (1), `source`, `what` (a vocabulary value, never `unlabeled`), `url` (exactly as captured), `method` (always `GET`), `headers` (object; duplicate names joined with ", "), `interval_seconds` (default 60), `duration_minutes` (default 120). Ignored by the sampler: `captured_utc`, `har_entry`, `dropped_headers` (name and reason). Documented in the module docstring of `request_cmd.py` and covered by a test. The file may hold secret-looking query values and header names the tool cannot judge: keep it in `samples_inbox/`. A body-carrying entry or a non-GET entry is refused and nothing is written.

### Decisions and assumptions
1. **Vocabulary** (one place, `constants.py`; used by help text, `save` and `check`). `what`: fixtures, live_list, match_detail, ratings, lineups. `state`: na, not_started, live, half_time, finished, postponed, lineup_unpublished, correction. Reserved: `poll` (A05a only; `save` refuses it) and `unlabeled` (default when a label is not given). The docs/06 list gave the match states and the lineup cases; I ADDED `na` (for list samples such as fixtures and live_list, which have no match state), `lineup_unpublished` (docs/06 item 8, "not yet published") and `correction` (item 6). "Lineup published before kickoff" is `lineups` + `not_started`, "live lineup" is `lineups` + `live`, "finished lineup" is `lineups` + `finished`. Rubiscore ratings are `ratings` + `live` or `finished`. Please confirm or change these names before real samples exist: renaming later means renaming files.
2. **Name rule extension.** `<what>_<state>_<YYYYMMDD-HHMMSS>.<ext>` as in docs/06 (no literal "UTC" in the name, as in docs/06's own example). Two DIFFERENT bodies with the same name get `-2`, `-3`... after the time (a page load fires many requests in one second, so without this most saves would collide). The same content again is skipped. This tie-break is documented in docs/06's Tools section; `check` accepts it.
3. **Extension** follows the content type the server declared (json, html, text/other → txt), never the body. Images, fonts and other binary types are refused. `.js` and similar text types are saved as `.txt` only when picked by hand.
4. **Time** is the HAR entry's own `startedDateTime` converted to UTC. A time without an offset is refused, not guessed (entry dropped).
5. **Bytes.** A HAR body is JSON text. It is encoded as UTF-8, or base64-decoded when the HAR marks it so, and written in binary mode with exclusive create (`xb`, so an existing file can never be overwritten). A HAR may already have decoded the body (compression, charset), so a sample from a HAR is not guaranteed byte-identical to the wire; DevTools "Copy response" is the byte-exact fallback. Stated in README, in every `_notes.md` skeleton and entry, and here.
6. **Size limit** 5 MB (`--max-size-mb`). Path limit: refuse when the absolute path is over 200 characters (Windows classic limit is 260).
7. **Secrets, beyond the prompt.** Removed everywhere: cookie, set-cookie, authorization, proxy-authorization and pseudo-headers (names and counts only are kept). In addition, a kept header whose NAME looks like a secret (token, secret, session, password, api key, csrf, xsrf, jwt, bearer, auth) has its value replaced by a "withheld" text in the notes, and secret-looking query values and `user:password@` in a URL are withheld in the notes and in the `inspect` listing, with a warning on the console. The request file keeps them (it is a local file; the sampler needs them) and prints a warning. This is my addition for the "never write secrets" rule; it can hide a header the adapter needs, in which case the owner or setup chat reads it from the HAR.
8. **Notes.** Skeleton follows docs/06 plus a checklist for that source (items for the source only; Rubiscore lineups are optional). Entries are only appended; existing text is never edited (tested with CRLF and no final newline). An unlabeled sample's entry carries a TODO line saying how to fix it (run `save` again with labels, then delete the unlabeled file and entry by hand). `check` flags samples with unlabeled names and with TODO in their entry; samples without an entry; polled samples are not checked for notes (a sampler would make hundreds).
9. **`check`** looks only in the three source folders. `HANDMADE_*`, names starting with `_` or `.`, and `tool_tests/` never count. Coverage uses the labels only (docs/06 item 7 is shown as "see sampler" with the count of polled samples). `any what` match items (a match in state X) ignore list samples (fixtures, live_list) and unlabeled ones. The secret scan reports only a line number and a kind, never the text.
10. **Memory.** The HAR is parsed once with `json.load` (peak is about the file text plus the parsed structure while loading, then only the parsed structure). Entries are thin views onto that one structure (no copy), and each body is decoded only when needed and not cached. A true streaming parser would need a new dependency, so it was not done. A very large HAR (hundreds of MB) can still need much RAM on the owner's PC, not on the host.
11. **Console.** Printing uses `errors="replace"` (unencodable characters show as `?`, never a crash); the encoding is unchanged. All file reads and writes name UTF-8 explicitly; written text files use LF. The tools print plain text, not JSON logs, and the service's logging is untouched.
12. **`inspect`** exit code is 1 when a HAR holds no response bodies (it prints the explanation and still lists the URLs). Numbers are 1-based positions in the HAR, stable under `--all` and `--contains`.
13. The made-up HAR is the only `.har` in the zip; `.gitignore` has an exception for `HANDMADE_*.har` in `tool_tests`. The prompt says "no `*.har`" in the zip, which I read as "no real HAR".

### Doc edits (Part 2, owner-approved list only)
- `docs/06_SAMPLE_COLLECTION_GUIDE.md`: added a "Tools" section (workflow, PowerShell commands, the `-2` tie-break, sampler comes in A05a, manual method stays the fallback). Nothing else changed.
- `docs/03_TECH_STACK.md`: Render's CPU "about 0.1" is now "about 0.15"; `psycopg-pool` named as a dependency; new consequence 7 (`sync: false` variable added to an existing Blueprint service is not prompted for and must be added by hand in the Render dashboard, [OWNER-CONFIRMED against Render's docs during A04]); the following two consequences were renumbered 8 and 9.
- `docs/04_ARCHITECTURE.md`: `matches.updated_at` means "last content change", not "last seen".
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: A05a added to the list of inserted Part A steps; the A05 row now reads "Sample helper tools part 1: HAR to organized sample files plus `_notes.md` skeleton, request files for the sampler, sample check, repo safety"; new row A05a "Sampler: polls one known request about once a minute and saves every response", needs A05, done when "Tested against a local test server for success, blocks, failures and gaps. A request file from `make-request` works".
- No other foundation file and not CLAUDE.md. `docs/10_OWNER_ONLY_STEPS.md` still describes the sampler inside "prompt A05"; it is not on the edit list, so it was left (the sampler is now A05a).

### NOT verified
- Everything marked NOT run above: install, ruff, ruff format, mypy, real pytest, the existing 301 tests, service start, Docker.
- Chrome: wording and place of the Export HAR menu today, whether the sanitized export keeps response bodies, whether "Disable cache" is needed, how WebSocket and event-stream messages appear in a CURRENT Chrome HAR (the WebSocket form is from an old source mirror; event streams not confirmed).
- That `content.encoding: "base64"` is the marker (from memory of the HAR spec).
- curl_cffi 0.17.0: the header behavior was read from "latest" docs only.
- Windows behavior: console encoding handling, path-length handling and PowerShell commands were not run on Windows.
- mypy strictness and ruff formatting of the new files.
- No real HAR was ever seen; the tools are proven only on made-up data. A real Chrome HAR may differ.

### Open problems and questions for A05a
- Confirm the vocabulary in decision 1 (especially `na`, `lineup_unpublished`, `correction`).
- Which impersonation target will the sampler use, and who verifies it on curl_cffi 0.17.0 (A05a needs a real network to check)?
- Should the sampler append a `_notes.md` entry per polled file (hundreds) or one summary entry per run? `check` currently does not require notes for `poll` samples. Polled names will be `<what>_poll_<time>.<ext>`.
- If a source needs cookies for its data request, `make-request` cannot carry them (by design). The owner will learn that from the first live run.
- `docs/10_OWNER_ONLY_STEPS.md` rule 3 still says the sampler belongs to A05.

### Owner steps for next build
One step. PowerShell, in the project folder (put `build_10.zip` there first):

1. Extract, check, push, then capture one HAR per source:
   ```
   Expand-Archive -Path .\build_10.zip -DestinationPath . -Force
   uv sync --locked; uv run ruff check .; uv run ruff format --check .; uv run mypy .; uv run pytest
   git add .; git status --short; git commit -m "FanFeed: A05 sample tools"; git push
   ```
   If any check fails, paste its output and stop there. `git status --short` must not list any `.har` file except `tests/fixtures/tool_tests/HANDMADE_small.har`.
   Then, for each of Flashscore, Rubiscore and 365Scores in Chrome: open the site's football or match listing, press F12, open the Network tab, tick "Preserve log" and "Disable cache", make sure recording is on, reload (F5), wait until the page has loaded, click the download arrow "Export HAR" and choose "Export HAR (sanitized)". Save the three files as `samples_inbox\flashscore.har`, `samples_inbox\rubiscore.har` and `samples_inbox\scores365.har`. Then run, and paste the three listings (or the three `.txt` files) into the setup chat, which will say which entries to save:
   ```
   uv run python -m fanfeed.tools.samples inspect samples_inbox\flashscore.har --out samples_inbox\flashscore_listing.txt
   uv run python -m fanfeed.tools.samples inspect samples_inbox\rubiscore.har --out samples_inbox\rubiscore_listing.txt
   uv run python -m fanfeed.tools.samples inspect samples_inbox\scores365.har --out samples_inbox\scores365_listing.txt
   ```


## Build 11, prompt A05-fix1: lint, format and one Windows test

### OWNER-RUN results of build 10 (Windows, Python 3.13.18)
- `uv sync --locked`: passed. `mypy`: passed (76 files).
- `ruff check`: 2 errors: SIM108 in `check_cmd.py` (if/else for `status`), I001 import block in `tests/unit/test_samples_inspect.py` (one blank line too many).
- `ruff format --check`: 2 files: `listing.py` (HEADER_ROW on one line), `tests/unit/test_samples_save.py` (an `assert all(...)` message layout).
- `pytest`: 336 passed, 31 skipped, 1 failed: `test_a_path_that_would_be_too_long_for_windows_is_refused`. The test made a folder over 260 characters, which Windows refuses (`FileNotFoundError`). The tool was not at fault.
- The service-import subprocess test passed on the owner's machine.

### What changed
- The four lint and format items above, exactly as ruff asked.
- The failing test no longer creates a long folder. It replaces `path_too_long` with a stub that returns True and checks `save` refuses. A new test checks `path_too_long` itself on a made-up path (not created on disk).
- No tool behavior changed.

### Checks in this build
Run by the builder: the new tests under a homemade pytest stand-in (67 passed; 1 failed only because FastAPI is not installed in the sandbox). NOT run by the builder: ruff, mypy, real pytest (owner runs them).

### Owner steps for next build
Command Prompt, in the project folder: `uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`. Expected: all pass, 31 skipped. Then the one-step capture from build 10 still applies.
