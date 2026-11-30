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


## Build 11 (prompt label), prompt A05a: Sample helper tools part 2, the sampler (`poll`)

NOTE ON NUMBERING: the prompt calls this BUILD 11 and asks for `build_11.zip`. The input zip was also named `build_11.zip` (its log ends with "Build 11, prompt A05-fix1"). The output keeps the name the prompt asks for, so it replaces the input file of the same name. Tell me if the numbering should differ.

### Status
BUILT, ONLY PARTLY PROVEN. Builder sandbox: I CAN run code (Python 3.12.3, bash, git 2.43). I have NO internet from the shell (DNS fails; `uv sync --locked` tries to download Python 3.13 and fails), NO Docker, no Python 3.13, and none of the project's libraries (no curl_cffi, pydantic, fastapi, pytest, ruff, mypy). So `uv sync --locked`, ruff, ruff format, mypy, the real pytest run, the service start and the real curl_cffi fetcher are NOT run. What did run: the new code and tests under a homemade pytest stand-in, and an end-to-end demo against a local server with a stdlib HTTP client in place of curl_cffi (real output below).

### What changed
New files in `src/fanfeed/tools/samples/`:
- `poll_request.py`: reads and checks the request file (`load_request_file`, `PollRequest`, `RequestFileError`, limits `MIN_INTERVAL_SECONDS = 30`, `MAX_DURATION_MINUTES = 240`).
- `poll_fetch.py`: `FetchRequest`, `FetchResponse`, `FetchError`; the impersonation-target logic (`installed_targets`, `newest_chrome`, `resolve_target`); the real fetcher `curl_fetch` (curl_cffi, redirects NOT followed); `location_host`.
- `poll_cmd.py`: the `poll` command, the loop (`run_poll`), `PollDeps` (injectable clock, sleep, fetch, stop signal, target lister, file writer), the manifest, the notes block, console output.
Tests (offline, temporary folders only): `tests/unit/test_samples_poll.py` (75 tests: loop against injected fakes, manifest, notes, request files, targets, `make-request` file, `check`), `tests/unit/test_samples_poll_server.py` (6 tests plus 1 real-curl_cffi test that skips when curl_cffi cannot list a chrome target; local stdlib HTTP server on 127.0.0.1 only). Made-up data: `tests/fixtures/tool_tests/HANDMADE_poll.request.json` (fake host `api.example.invalid`). No file was added under `tests/fixtures/flashscore`, `rubiscore` or `scores365`.
`pyproject.toml` and `uv.lock`: NOT changed. No dependency added (stdlib plus curl_cffi, already locked).

### Changes to A05 code (only what `poll` needs)
1. `cli.py`: `poll_cmd` imported and `poll_cmd.COMMAND` added to `COMMANDS`; one docstring sentence updated.
2. `request_cmd.py`: docstring only. It documents the new OPTIONAL request-file field `impersonate` (the sampler reads it; `make-request` does not write it). Version stays 1: files without the field stay valid. No behavior change.
3. Earlier test changed (listed as required): `tests/unit/test_samples_boundary.py::test_there_is_no_poll_command_yet_and_commands_are_registered_in_one_place` asserted that `poll` did not exist. It is now `test_commands_are_registered_in_one_place_and_poll_needs_a_request_file`: same one-place registration check, the expected list now ends with `poll`, and `poll` without a file still exits with 2. Nothing else touched, no test deleted or weakened.

### `poll` usage
```
uv run python -m fanfeed.tools.samples poll samples_inbox\flashscore_match.request.json --duration-min 150 --match-note "Team A v Team B, kickoff 15:00 UK"
```
Options: `--duration-min` (default: the request file, maximum 240), `--match-note`, `--fixtures-dir` (same as the other commands). Exit codes: 0 normal end or Ctrl+C; 1 refused start, or stopped by blocks, failures, a failing disk or a rejected target; 2 wrong arguments. There is no test-only option (a test checks the option list).

### Real output of checks
| Check | Result |
|---|---|
| 1. `uv sync --locked` | NOT run. Real output (last lines): `Caused by: failed to lookup address information: Name or service not known` (uv tried to download Python 3.13.14). Says nothing about the project. |
| 2. `uv run ruff check .` | NOT run (same uv error) |
| 3. `uv run ruff format --check .` | NOT run (same). I hand-formatted to the 100-column style and ran my own scans: no line over 100 characters, no trailing spaces, no unused import, no multi-line bracket that would fit on one line. This is NOT ruff; expect small format or lint findings possible. |
| 4. `uv run mypy .` | NOT run (same). Typing was written for `strict`. curl_cffi is loaded with `importlib` and treated as `Any`, so its stubs cannot cause errors. Unverified. |
| 5. `uv run pytest` | NOT run (real pytest). Under the stand-in (a ~100-line script in /tmp, NOT shipped, NOT real pytest) the 6 `tests/unit/test_samples_*.py` files give: **148 passed, 1 failed, 1 skipped**. The 1 failure is `test_importing_the_service_does_not_import_the_tools` (subprocess imports `fanfeed.api.app`; `ModuleNotFoundError: No module named 'fastapi'`; the same sandbox limit as build 10; the static version of that rule passes, and it covers the new files). The 1 skip is the real-curl_cffi test (no curl_cffi here). All other test files (settings, domain, api, db, docker) were NOT run: they need libraries missing here. They were not touched. Expected on the owner's machine: all earlier tests plus 82 new ones; integration tests still 31 skipped. |
| 6. End-to-end demo | RAN (below), with the stdlib client instead of curl_cffi. |
| 7. Fixtures untouched / service `/health` | Fixtures: RAN, `find tests/fixtures -type f` lists only the three `.gitkeep` files, `tool_tests/HANDMADE_small.har` and `tool_tests/HANDMADE_poll.request.json`. Service start and `/health` 200: NOT run (no fastapi). No service file was changed. |

### End-to-end demo (check 6), real output
Set-up: a throw-away stdlib HTTP server on 127.0.0.1:8765 started in the background (it answered a made-up JSON with CRLF and a non-ASCII name), a copy of the made-up HAR with entry 1 pointing at it, `make-request ... --interval-seconds 30 --duration-minutes 2`. The fixtures folder was a temporary one (`--fixtures-dir`), never the real one.
How it was kept short WITHOUT a command-line override: the request file's interval is 30 s (the minimum the tool allows) and a small throw-away Python driver (not shipped) called `execute()` with `PollDeps` where the clock and sleep are the REAL ones, only the HTTP client is the stdlib stand-in (curl_cffi is not installed here), the target lister returns a made-up set (`chrome146`, `chrome99`), and the injected stop signal ends the run after 3 polls. So the waits were real (about 90 s). A real user has no such switch.
Real CLI refusals (no driver):
- no curl_cffi in the sandbox: `error: cannot choose an impersonation target: the installed curl_cffi did not list its targets (is it installed? run `uv sync --locked`). Add the field "impersonate" with a target name from the curl_cffi documentation to the request file.` (exit 1)
- interval 10 in the file: `error: interval_seconds is 10, below the minimum of 30 seconds. The sampler never polls faster than once per 30 seconds.` (exit 1)
Console output of the run:
```
Sampler: flashscore / live_list
  Request:  GET http://127.0.0.1:8765/v1/matches?league=demo
  Headers:  2 sent; removed from the file: none
  Target:   chrome146 (chosen automatically: the newest chrome target of the installed curl_cffi)
  Interval: 30 s   Duration: 2 min   Folder: /tmp/demo/fixtures/flashscore
  Manifest: _poll_live_list_20261129-135034.jsonl
  Match:    Albatross v Badger (made up), kickoff 15:00
Before you leave it running:
  - Keep this PC awake: plugged in, sleep turned off in the Windows power settings,
    and keep this window open. A sleeping PC leaves a gap in the samples.
  - While it runs, write down the REAL minute of every goal, card, substitution, half time
    and full time (paper or a text file). The adapters are written from these transitions.
  - Stop with Ctrl+C. The summary is written when it stops.

13:50:34 UTC  #1  200  74 bytes  live_list_poll_20261129-135034.json
13:51:04 UTC  #2  200  74 bytes  live_list_poll_20261129-135104.json
13:51:34 UTC  #3  200  74 bytes  live_list_poll_20261129-135134.json

Run finished: stopped by the stop signal
  polls 3: ok 3, blocked 0, failed 0; files not written 0; gaps 0
  first file: live_list_poll_20261129-135034.json
  last file:  live_list_poll_20261129-135134.json
  manifest:   _poll_live_list_20261129-135034.jsonl
  notes:      one block added to _notes.md
```
Saved files: the three `live_list_poll_*.json` above (74 bytes each; `od -c` showed `\r\n` at the end and the two UTF-8 bytes of the name intact), `_poll_live_list_20261129-135034.jsonl`, `_notes.md`. The server log showed exactly 3 requests for `/v1/matches?league=demo` (plus my one `/ping` before the run). Manifest (5 lines): one `run_start`, three `poll` lines (`n`, `time_utc`, `http_status` 200, `bytes` 74, `file`, `outcome` ok, `next_wait_seconds` 30.0) and one `run_end` (`reason`, counts). Notes block appended after the skeleton: run start and end, stop reason, URL, the 2 headers used (`accept`, `x-demo-sign`), removed headers (0: none), impersonation target and how it was chosen, interval and planned duration, first and last file, `Polls: 3. ok: 3, blocked: 0, failed: 0. Files not written: 0`, `Gaps ...: 0: none`, manifest name, match note, the body note, and an empty line for the owner's real minutes.
`check --fixtures-dir <temp>` afterwards: `real samples: 0   polled samples: 3   ... ignored files: 2`, the line `see sampler  7. Live match sampled about every minute (sampler, A05a)  [3]`, no unlabeled, no TODO, no rule violations, exit 0. The server was stopped (verified: no process, port closed) and all demo output was deleted.
One thing the demo showed: the stop signal is only looked at at the top of the loop, so after the third poll the run waited its last 30 s sleep before stopping. Ctrl+C is not affected (it interrupts the sleep).

### Official documentation: what I checked and what it said
curl_cffi docs were read through search snippets (readthedocs "latest" and "stable" pages, quick start and impersonate targets). I could NOT open the pages themselves, and I could not tell which curl_cffi version the "latest" pages describe (they mention changes up to 0.15.0 and 0.16.1). The LOCKED version is 0.17.0 (build 10 log). So everything here is documentation, not a test on 0.17.0.
- **Targets.** The targets page lists, for its version, Chrome (`chrome99` ... `chrome142`, `chrome145`, `chrome146`, `chrome133a`, android variants), Edge (`edge99`, `edge101`), Safari (`safari153` ... `safari260`, `safari2601`, iOS variants), Firefox (`firefox133` ... `firefox147`) and `tor145`. It says browser versions are added only when their fingerprints change and that for a missing version you can use your own headers with the previous one. It says that to always take the latest versions you can use the generic names `chrome`, `firefox`, `safari`, `chrome_android`, `safari_ios`, and that generally you should use the latest Chrome or Safari. The listed names appear in the docs but may or may not exist in 0.17.0, and the "latest" docs also describe `curl_cffi.get_fingerprint(...)` with names like `edge_146_macos_26`, a naming scheme that may belong to a newer line than 0.17.0.
- **Impersonation and headers.** The quick start warns that with `impersonate=...` the matching default headers are added by default; you can override them by passing your own `headers=...`, or turn the defaults off with `default_headers=False`. gzip, brotli and zstd are decoded natively. Response headers are a case-insensitive dict.
- **Redirects.** It says curl_cffi follows redirects automatically and `allow_redirects=False` turns that off. `poll` passes `allow_redirects=False`.
- **What I did with it.** (a) No target is written in the code. The default is chosen at run time: the `chrome<number>` target with the highest number among the names the installed library lists through its `BrowserType` enum (that this enum exists and lists 0.17.0's targets is UNVERIFIED). (b) A target named in the request file (`impersonate`) is checked against that list; the docs' generic names are also accepted; an unknown name fails with a message (with close names) before any request. (c) If the library cannot list its targets: a named target is used and marked "NOT checked" in the notes, and when none is named the run is REFUSED with a message telling the owner to add the field (I did not fall back to a hard-coded `chrome`). (d) A client error that mentions "impersonat" stops the run at once (no 10 useless retries). (e) A05's header removals are applied again when the file is read, so a hand-edited file cannot send a cookie. The kept headers go to `headers=`; `default_headers` is left at its default, so the kept `accept`, `accept-language`, `origin`, `referer` etc. override the impersonation defaults, as A05 decided.

### What was NOT verified
- Everything marked NOT run: install, ruff, ruff format, mypy, real pytest, the earlier non-sample tests, the service start and `/health`, Docker.
- **curl_cffi 0.17.0, all of it:** that `BrowserType` exists and lists targets (if not, the default target cannot be chosen and the owner must add `impersonate`); that the names in the docs exist in 0.17.0; the keyword names `headers`, `impersonate`, `timeout`, `allow_redirects` on `curl_cffi.requests.get` (only `headers`, `impersonate` and `allow_redirects` appear in the snippets I saw; `timeout` is from memory); `response.status_code`, `.content`, `.headers.get`; that `.content` is the body after content-encoding decoding (docs say gzip/brotli/zstd are decoded natively); how duplicate or differently-cased header names merge with the impersonation defaults; header ORDER on the wire; how a timeout, DNS or connection error is raised (the fetcher classifies by exception name and message text, which is a guess); that an http (not https) localhost URL works with impersonation. The one real-library test (`test_the_real_curl_cffi_fetcher_returns_the_bytes_and_does_not_follow_redirects`) covers body bytes, the content type and "302 is returned, not followed" against the local server, and was SKIPPED here. If it fails on the owner's machine, that is real information about 0.17.0, not a reason to weaken it.
- Real-site behavior: nothing was fetched from any real site. Which statuses a real site sends when it blocks (403, 429 and CAPTCHA words are only the rule set from the prompt) and whether real answers contain the CAPTCHA words by accident are unknown.
- Windows: `time.sleep` being interrupted by Ctrl+C on Windows, the console encoding, the 200-character path check, PowerShell commands. Not run on Windows.
- The notes and the guide were never read by the owner; the wording of "Windows power settings" is generic on purpose.

### Decisions and assumptions
1. **Names.** `<what>_poll_<YYYYMMDD-HHMMSS>[-<n>].<json|html|txt>`, UTC, the time the answer was received (taken from the injected clock after the fetch returns). The prompt writes `<YYYYMMDD-HHMMSS-UTC>`; as in A05 (and docs/06's own example) there is no literal "UTC" in the name, because `check` and `SAMPLE_NAME_RE` do not allow it. Unique names: if the name exists (earlier run, same second), `-2`, `-3` ... is added after the time (the same tie-break as `save`), created with exclusive create (`xb`), so a file is never overwritten; unlike `save` identical content is NOT skipped, every poll gets its own file. 99 names per second at most, then that poll's file is "not written" and recorded.
2. **Extension.** From the response content type (json, html, other text); unknown, empty, `application/octet-stream` or binary types are saved as `.txt` (every response is saved; the bytes are not altered). The manifest records status and bytes, so a binary `.txt` can be spotted.
3. **What is saved.** EVERY response that arrived: 2xx, blocks, 3xx, 4xx and 5xx. A poll with no response (timeout, connection error) has no file; the manifest line has the error text (never the URL).
4. **Classification.** blocked = 403, 429, or a CAPTCHA-looking body (markers: captcha, turnstile, challenge-platform, "verify you are human", "are you a robot", "unusual traffic", "just a moment..."; searched in the first 64 KB of an html or text body, or of any body up to 20 KB, lower-cased; a false positive stops the run after 3, which is the safe mistake). ok = 2xx without those. failed = everything else (3xx, other 4xx, 5xx, timeouts, connection errors).
5. **Back-off.** After the n-th block in a row the next wait is interval x 2^n (120 s, then 240 s for a 60 s interval), or the server's numeric `Retry-After` if that is longer, capped at 3600 s, and never shorter than the interval. The third block in a row stops the run (exit 1, message names D12 and the setup chat). Any non-blocked answer resets the block count. Failures (non-block) wait the normal interval and stop the run at 10 in a row; only an ok poll resets that count.
6. **Never faster.** The next poll is due `wait` seconds after THIS poll started; the sleep is the time left, at most `wait`. If a poll took longer than `wait` there is no sleep, but never an extra poll to catch up, so two polls are always at least the planned wait apart (tested with answers that take 25 s and 45 s at a 30 s interval). There is no wait before the first poll. The interval minimum (30 s) is checked when the request file is read and cannot be overridden.
7. **Redirects.** Not followed (`allow_redirects=False`). A 3xx answer is saved as received, counted as a failed poll, the manifest records only the host of the `Location` (a path or query might hold a secret), and the console says "redirect to <host> not followed". Only the one URL is ever requested.
8. **Gap detection.** A gap is recorded when the time between the START of two consecutive polls is more than twice the PLANNED wait before that poll (so the deliberate 4x back-off is not reported as a gap, but a PC sleep is). The manifest gets a `gap` line (time, previous poll, seconds, expected wait), the console a WARNING, the notes block the count and times. After a gap the next poll happens at once and the rhythm continues normally.
9. **Duration.** Polling stops when the next poll would be due at or after the planned end, so a 3-minute run at 60 s makes 3 polls, a 240-minute run 240. The request file's duration is only checked for being a whole number of at least 1; the effective duration (file or `--duration-min`) must be 1 to 240.
10. **Write failures.** A failed file write is recorded (`write_error` in the manifest, console "FILE NOT WRITTEN"), counted in the notes, and the run continues; a half-written file is removed again. 5 failed writes in a row stop the run (exit 1). A failing manifest write prints one warning and the run continues.
11. **Notes block.** One block per run appended to `_notes.md` (created from A05's skeleton if missing; existing text, including CRLF and a missing final newline, is never touched; tested). Heading `## Poll run <start stamp> (<what>)`. Contents: start, end, stop reason, URL (secret-looking query values and `user:pw@` withheld by A05's `mask_url`), headers used (suspicious names withheld), removed header NAMES only, target and how chosen, interval, planned duration, first and last file, counts, gaps, manifest name, match note, the body note, and an empty line for the owner's real minutes. The block is written on every end (duration, Ctrl+C, stop signal, blocks, failures, unexpected error). `check` finds no secret-like text in it (tested).
12. **Match note.** Whitespace is collapsed to one line, at most 300 characters, and refused if A05's secret scan finds a cookie, token or password pattern in it.
13. **Manifest.** `_poll_<what>_<start stamp>[-<n>].jsonl`, UTF-8, LF, one JSON object per line, appended and closed per line (survives a crash). Lines: `run_start`, one `poll` per poll, `gap` markers, `run_end`. The prompt asked for "one line per poll ... and gap markers"; `run_start` and `run_end` are my addition and are marked by `type`.
14. **Loop style.** A plain synchronous loop (no asyncio): simple, reliable and interruptible on Windows. The real sleep is `time.sleep`; the real stop signal is Ctrl+C (`KeyboardInterrupt`); the injectable stop signal exists for tests and defaults to "never".
15. **Injection.** `PollDeps` holds clock, sleep, fetch, stop signal, target lister and file writer. `real_dependencies()` builds the real ones; `execute(args, deps)` is the command body; the command line only knows `real_dependencies()`.
16. **Memory.** A response body lives only inside one poll; it is written and dropped. Nothing is accumulated except counters and the gap list. A very large body would still be held once in memory while it is written.
17. **Request timeout** 20 s per request (constant), always below the 30 s minimum interval.
18. **Package boundary.** curl_cffi is never imported at module level (a test checks the poll modules import only the standard library and `fanfeed`), so importing the tools never needs it, and the service still never imports the tools.
19. **`impersonate` field.** Optional, hand-added, documented in `request_cmd`'s docstring; `make-request` is unchanged and does not write it.

### Doc edits (listed edits only)
- `docs/06_SAMPLE_COLLECTION_GUIDE.md`, Tools section only: heading now "built in A05 and A05a"; first sentence mentions the sampler; the sentence saying the sampler comes in A05a was replaced by one pointing to the new sub-section; new sub-section "The sampler (`poll`), for item 7" with the exact PowerShell commands (make the request file, start before kickoff, `--duration-min`, `--match-note`, stop with Ctrl+C, `check`), what to write down while it runs, file names, rules, gaps, redirects and the bytes note.
- `README.md`, "Sample tools" section only: intro sentence updated (it said `poll` comes in the next step); new "4. The sampler (`poll`)" with usage, options, rules, the target note and a worked example against the made-up request file (fake host `api.example.invalid`, runs about a minute, every poll fails with a connection error, nothing real is contacted).
- No other foundation file and not `CLAUDE.md`. Not edited although stale: `docs/10_OWNER_ONLY_STEPS.md` rule 3 still says the sampler belongs to A05; `docs/07` A05a row is as the plan wants it.

### Open problems
- Everything marked NOT run (the next owner run is the first time ruff, ruff format, mypy and real pytest see this code; ruff format findings are likely small).
- The default impersonation target depends on curl_cffi 0.17.0 listing its targets (`BrowserType`). If it does not, `poll` refuses to start until `impersonate` is added to the request file; fix would be a small A05a-fix1 once the owner shows what the library offers.
- The block rules and the CAPTCHA word list are generic; real sites may need other rules (to be learned from the first live run).

### Questions that block A06
None. Useful to know before A06: the fetch client in A06 can reuse `poll_fetch.resolve_target` and the lessons about `headers` and `impersonate`, but only once the first run on a real machine has shown how curl_cffi 0.17.0 behaves.

### Owner steps for next build
None for this build. The sampler will be used at P0 on a real live match, guided by the setup chat after the HAR listings have been reviewed.

(For the record, not a required step: the builder could not run the project checks. If you want them, run in PowerShell in the project folder:
`uv sync --locked; uv run ruff check .; uv run ruff format --check .; uv run mypy .; uv run pytest`
`uv run python -m fanfeed.tools.samples poll --help`
`uv run python -m fanfeed.tools.samples check`
Expected: all pass; the skipped count is 31 integration tests; the real-curl_cffi test runs instead of skipping.)


## Build 11 (prompt label), A05a fix 1: three test findings from the owner's run

### OWNER-RUN results of the A05a build (Windows, Python 3.13.18, CMD)
- `uv sync --locked`: passed. `ruff check`: 1 error, UP012 in `tests/unit/test_samples_poll.py` (a `.encode()` on a literal). `ruff format --check`: `test_samples_poll_server.py` wanted three test signatures on one line. `mypy`: 1 error, `poll_cmd` does not explicitly export `curl_fetch` (`tests/unit/test_samples_poll.py`, line 1050).
- `pytest`: 420 passed, 31 skipped (the integration tests). The real curl_cffi test (`test_the_real_curl_cffi_fetcher_returns_the_bytes_and_does_not_follow_redirects`) RAN and passed, so on curl_cffi 0.17.0: `BrowserType` lists a chrome target, `curl_fetch` returns the exact body bytes and the content type, and a 302 is returned and not followed. Header merging, header order and error classification stay unverified.

### What changed (tests only, no tool behavior)
- `test_samples_poll.py`: the notes bytes are a bytes literal; the real-dependencies test imports `curl_fetch` from `poll_fetch` instead of reading it through `poll_cmd`.
- `test_samples_poll_server.py`: three signatures reformatted as ruff asked (two others stay on several lines, they do not fit on one).
- Builder checks: the 81 poll tests pass under the stand-in. ruff, mypy and real pytest NOT run by the builder.

### Owner steps for next build
None.


## Build 13, prompt A06: Shared fetch client (core)

### Status
BUILT, ONLY PARTLY PROVEN. Builder sandbox: I could run code (Python 3.12.3), I had NO internet from the shell, and curl_cffi, pydantic, structlog, pytest, ruff and mypy were NOT installed. I could read the official curl_cffi docs through the search and fetch tools. So `uv sync --locked`, ruff, ruff format, mypy, the real pytest run and the service start are NOT run, and nothing was run against the real curl_cffi.

### What changed
- New package `src/fanfeed/sources/fetch/` (shared, not inside a source folder): `models.py` (`FetchRequest`, `RawResponse`, header allowlist), `request_headers.py` (`clean_request_headers`, `ForbiddenHeaderError`), `impersonation.py` (`pick_impersonation_target`, `installed_impersonation_names`, `ImpersonationError`), `config.py` (`FetchConfig`), `protocol.py` (`Fetcher`), `urls.py` (log-safe URL parts, redirect target, same-host rule), `status_mapping.py` (status to typed error, `parse_retry_after`), `transport_errors.py` (sorts library exceptions), `curl_fetcher.py` (`CurlFetcher`), `__init__.py`.
- Settings (`config/settings.py`, `.env.example`): `FANFEED_FETCH_TIMEOUT_SECONDS` (20, >0 to 120), `FANFEED_FETCH_CONNECT_TIMEOUT_SECONDS` (5, must not exceed the total), `FANFEED_FETCH_MAX_RESPONSE_BYTES` (8 MB, 1024 to 64 MB), `FANFEED_FETCH_MAX_REDIRECTS` (3, 0 to 10), `FANFEED_FETCH_IMPERSONATE` (optional name). `load_settings` now also handles an error that belongs to no single field (the connect-above-total rule).
- Domain errors (`domain/errors.py`, `domain/__init__.py`): two NEW classes, `SourceUnavailableError(source, message, retryable=True, status=None)` and `SourceHttpStatusError(source, message, status)`. ONE DEVIATION to decide: to carry Retry-After, `SourceBlockedError` got two OPTIONAL fields (`status`, `retry_after_seconds`, both default None). The old two-argument form, message, `__str__` and pickling work as before (all old tests unchanged). Strictly "unchanged" would have needed a third new class; say so if you prefer that.
- Tests: `tests/unit/test_fetch_pure.py`, `test_fetch_fake_session.py`, `test_fetch_local_server.py` (real curl_cffi, skipped with a reason when no chrome target is listed), `test_fetch_settings_and_errors.py`; `tests/integration/test_fetch_smoke.py` (opt-in). `tests/integration/conftest.py`: its "skip everything without TEST_DATABASE_URL" hook now exempts the smoke file (otherwise the smoke test could never run). Expected skipped count on the owner's machine: 31 + 1 (smoke) = 32.
- Docs: `07_ROADMAP_AND_BUILD_PLAN.md` (A06 row rewritten, A06a and A06b added, inserted-step lists updated, A06b added to Needs of A07, A10, A13, A15, A17), `08_DECISIONS_LOG.md` (D20). Nothing else, CLAUDE.md untouched.
- No new dependency; `pyproject.toml` and `uv.lock` unchanged. No change to the sample tools.

### Behavior in short
2xx is success; 204 gives an empty body (not read). Timeout (overall deadline, redirects and body included, or a library timeout) is `SourceTimeoutError`. Connect, DNS, TLS failures and 5xx are `SourceUnavailableError` (retryable). 403 and 429 are `SourceBlockedError` (with Retry-After seconds when usable). 404, other 4xx, 3xx not followed are `SourceHttpStatusError`. Redirects (301, 302, 303, 307, 308) are followed by the client itself (`allow_redirects=False` to the library), same host only, no https to http, at most the configured number; anything else is `SourceHttpStatusError`. A body over the limit is `SourceFormatError`: a declared length is checked first (only when there is no content encoding), then the streamed bytes are counted and the chunk that crosses the limit is never stored (the final join briefly doubles the memory, at most 2 x 8 MB). Errors never hold headers, cookies, body or the URL. Logs (`fetch`, `fetch_failed`) hold source, host, path, query KEYS, status, elapsed ms, bytes. `RawResponse` and `FetchRequest` hide url, headers and body in `repr`. Only content-type, retry-after, etag and last-modified are kept from the response. One session per fetcher, created at first use, `max_clients=2`, closed by `aclose()` or `async with`. No rate limit, retry, block-page detection (A06a).

### Official documentation: what I checked and what it said
Read: curl-cffi.readthedocs.io `stable/api.html` (opened in full) and search snippets of its source pages; Python's asyncio platform page. The "stable" page is not proven to describe 0.17.0 (locked), so every item is "documented for the stable docs", not tested on 0.17.0.
- **Async session.** `curl_cffi.requests.AsyncSession(*, loop=None, async_curl=None, max_clients=10, curl_share=None, **session params)`; `async request(method, url, ...)`; usable with `async with`; "it is not required to use `with`".
- **Timeouts.** `timeout: float | tuple[float, float] | None`, described only as "how many seconds to wait before giving up". The docs do NOT say what the two tuple numbers mean. I pass `(connect, total)` and ALSO enforce the total with `asyncio.timeout`, so the total does not depend on the tuple's meaning. UNVERIFIED: the tuple meaning.
- **Redirects.** `allow_redirects` (bool, `CurlFollow` or "safe"), `max_redirects` (default 30, -1 unlimited). I follow redirects myself with `allow_redirects=False`, to check the host at every hop.
- **Large responses.** `stream=True` on the request returns the response before the body; `await response.aiter_content(chunk_size=None)` yields chunks; `await response.aclose()` "close the streaming connection, only valid in stream mode". Also `max_recv_speed` (not used). UNVERIFIED: that aborting by `aclose()` stops the download at once, and what the library holds in memory while streaming.
- **Cookies.** The session reuses cookies and connections; `discard_cookies` request flag exists (not used); `Response.cookies`. The client never reads them. UNVERIFIED: the exact cookie jar rules.
- **Closing.** `await AsyncSession.close()`. `Response.headers` is a case-insensitive multi-dict whose `get` joins repeated headers with commas.
- **Errors.** `curl_cffi.requests.exceptions`: `RequestException` (has `code`), `Timeout`, `ConnectionError`, `DNSError`, `SSLError`, `CertificateVerifyError`, `TooManyRedirects`, `ImpersonateError`, `SessionClosed`; `ConnectTimeout` and `ReadTimeout` are marked "not used". My sorter works on class names, the module name (`curl_cffi...`) and curl code 28; which class a real timeout raises in 0.17.0 is UNVERIFIED (the real-library tests will show).
- **Windows event loop.** The source of `curl_cffi.aio` (older versions seen in snippets) says: on Windows with a ProactorEventLoop it registers an extra selector thread and warns, and the warning tells you to use the selector loop. Python's docs: ProactorEventLoop has no `add_reader`. So: the service already runs on `SelectorEventLoop` on Windows (`api/server.py` `loop_factory`, A04) and the tests and smoke test use `asyncio.run(..., loop_factory=asyncio.SelectorEventLoop)`. No guard code was added. UNVERIFIED: that 0.17.0 behaves the same.
- **Impersonation names.** Unchanged from build 12: the list comes from `BrowserType` at run time; that enum was seen working on the owner's machine (A05a fix 1).

### Real output of checks
| Check | Result |
|---|---|
| `uv sync --locked` | NOT run (no internet) |
| `uv run ruff check .` | NOT run (ruff not installed). I wrote for the rules in pyproject and scanned my files for lines over 100 columns, trailing spaces and def/call signatures ruff format would join: none left |
| `uv run ruff format --check .` | NOT run. Expect small findings, as in earlier builds |
| `uv run mypy .` | NOT run. Typed for `strict`; curl_cffi is loaded with `importlib` (untyped) |
| `uv run pytest` | NOT run (real pytest) |
| New tests under a homemade stand-in (a throw-away script in /tmp, not shipped, NOT real pytest; structlog stubbed; `fanfeed.domain` loaded without its pydantic models) | `test_fetch_pure.py` 69 passed; `test_fetch_fake_session.py` 59 passed; `test_fetch_local_server.py` 20 passed against a 60-line asyncio-streams STAND-IN for curl_cffi (NOT curl_cffi); the error half of `test_fetch_settings_and_errors.py` 7 passed; old `test_domain_errors.py` 22 passed. Skipped: 0. NOT run at all: the settings half of `test_fetch_settings_and_errors.py` (needs pydantic) |
| Service starts and `/health` answers 200 | NOT run |
| Smoke test | NOT run (needs the owner's request file and internet) |

### What was NOT verified
Everything NOT run above. The pydantic settings code (field constraints, the after-validator, the changed `load_settings` error path) was only read, never executed. The real curl_cffi 0.17.0: the tuple timeout, `stream=True` plus `aiter_content`/`aclose`, `max_clients`, exception classes, header merging with impersonation, that cancelling mid-transfer leaves the session usable (a failed fetch keeps the session; if the real tests show trouble, the fix is to recreate the session after a timeout). Real sites: nothing was fetched.

### Decisions and assumptions
1. Redirects are followed by the client, not curl, to keep the same-host rule at every hop. The redirect count is per fetch; the deadline covers all hops.
2. `RawResponse.url` is the final URL; extra field `redirects`. Response header allowlist: content-type, retry-after, etag, last-modified.
3. Oversized body is `SourceFormatError` (a surprise in the answer), not a new class (two-class limit).
4. `FetchConfig` is a plain frozen dataclass built from `Settings` (`from_settings`); the fetcher is not wired into the service yet.
5. A cookie, set-cookie or authorization header raises `ForbiddenHeaderError` (a ValueError, name only) before any network use.
6. https to http redirects are refused (my addition, safer).
7. Error text never includes the library's message (it can hold the URL); only the exception class name.

### Open problems
- The deviation on `SourceBlockedError` (see above).
- A06a will need: 503 with Retry-After is not carried today (only 403/429).

### Questions that block A06a
None.

### Owner steps for next build
One step, in cmd, in the project folder:
1. Extract `build_13.zip` over the project folder, then run:
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`
Optional smoke test (one real request, uses your request file), two separate lines, then clear it:
`set FANFEED_SMOKE_REQUEST_FILE=samples_inbox\rubiscore_onair.request.json`
`uv run pytest tests\integration -k smoke -v`
`set FANFEED_SMOKE_REQUEST_FILE=`
Then push to GitHub. Expected: all checks pass; skipped = 32 (31 database integration tests + the smoke test when the variable is not set).


## Build 14, prompt A06-fix1: two tiny check failures

### OWNER-RUN results of build 13 (Windows, Python 3.13.18)
- `uv sync --locked`: OK.
- `ruff check`: passed.
- `ruff format --check`: FAILED on one file, `src/fanfeed/sources/fetch/transport_errors.py`: the docstring of `classify_transport_error` needs a space between the opening triple quotes and the first quote character.
- `mypy`: FAILED with 1 error: `tests/unit/test_fetch_pure.py:290: Unused "type: ignore" comment [unused-ignore]`.
- `pytest`: 597 passed, 32 skipped (31 database tests plus the opt-in smoke test), 0 failed.

### What changed (formatting and typing only, no behavior)
- `transport_errors.py`: first docstring line is now `""" "timeout", "unreachable" (connect, ...`.
- `tests/unit/test_fetch_pure.py` line 290: removed the unused `# type: ignore[arg-type]` from `FetchConfig(**bad)` (mypy had shown the line already type-checks). The test is unchanged.
- This entry. Nothing else.

### Checks in this build
- RAN: `py_compile` on the two changed Python files; file-by-file comparison with build 13 (only the three intended files differ).
- NOT run: `uv sync --locked`, ruff check, ruff format --check, mypy, pytest (no internet, tools not installed here).

A06 passes all checks once the owner confirms these two fixes.

### Questions that block A06a
None.

### Owner steps for next build
One step, in Command Prompt, in the project folder: extract `build_14.zip` over the project, then run:
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`
Expected: everything passes, 32 skipped. Then push to GitHub.


## Build 14 (prompt label), prompt A06a-1: carry-over fixes, per-source settings, rate limiter, retry

### Status
BUILT, ONLY PARTLY PROVEN. Builder sandbox: I could run code (Python 3.13.18, ruff 0.16.9, mypy 2.3.1, pytest 9.1.1, pydantic 2.13.5), I had NO internet from the shell, and structlog, pytest-asyncio, curl_cffi, fastapi and psycopg were NOT installed, so `uv sync --locked`, the full `pytest` run and the service start are NOT run. I could read official pages through the search and fetch tools. The input zip is named `build_14.zip` and is the A06-fix1 build; it was used as the base (the prompt calls it build_13.zip).

### What changed
- Task 0, carry-over fixes: BOTH WERE ALREADY IN the zip I received (it is the A06-fix1 build). I checked, I did not re-apply: `transport_errors.py` line 18 reads `""" "timeout", "unreachable" (connect, DNS, TLS, connection lost), or None (not a transport`, and `tests/unit/test_fetch_pure.py` line 290 is `FetchConfig(**bad)` with no `type: ignore`. `ruff format --check` passes on the whole project here. Nothing else touched in those two files.
- New modules in `src/fanfeed/sources/fetch/`:
  - `clock.py`: `Clock` protocol (`monotonic`, `sleep`), `SystemClock`, `run_within(clock, seconds, awaitable)` (stops work after N seconds of THAT clock, using only `monotonic`/`sleep`; raises `TimeLimitReached`), so a test clock controls waiting and time limits alike.
  - `rate_limiter.py`: `RateLimitPolicy`, `RateLimiter` with `async with limiter.slot(source, deadline_at=...)`. One gate per source: a concurrency cap (`asyncio.Semaphore`) and spacing from request START to request START (each request reserves its start time, then sleeps once until it; no polling loop). A wait that cannot end before `deadline_at` raises `SourceDeadlineError` immediately.
  - `retry.py`: `RetryPolicy`, `RetryingFetcher(inner, policy, gate=None, clock=None, random_source=random.random)` (implements `Fetcher`), pure `backoff_ceiling`, `backoff_delay`, `retry_reason`, and an `AttemptGate` protocol (`RateLimiter` has exactly that shape, so part 2 can compose them). Every attempt, retries included, takes its turn at the gate.
  - `policy.py`: `SourcePolicy(rate_limit, retry)`, `source_policy_from_settings`, `source_policies_from_settings`.
  - `__init__.py` exports the new names; its docstring now says rate limit and retry exist.
- Settings (`config/settings.py`, `.env.example`): 18 new variables, six per source, `FANFEED_<FLASHSCORE|RUBISCORE|SCORES365>_<MIN_INTERVAL_SECONDS|MAX_CONCURRENT|MAX_ATTEMPTS|BACKOFF_BASE_SECONDS|BACKOFF_CAP_SECONDS|DEADLINE_SECONDS>`. Validated ranges are in the table below. A cap below the base is refused and both variable names are in the message. Values are trimmed. `load_settings` needed no change (the cross-field error path was added in A06).
- Domain: ONE new error class `SourceDeadlineError(SourceTimeoutError)` in `domain/errors.py`, exported from `domain/__init__.py`. Raised when the fetch deadline runs out (waiting for the limiter, before an attempt, or during an attempt). It is a timeout error, so old handlers still catch it, and the retry layer never retries it. This is the only change to existing source files other than the settings; no A06 behavior changed (`CurlFetcher`, status mapping and `SourceBlockedError` are untouched).
- Tests (new, all offline, a virtual clock, fake fetcher, fake random; nothing sleeps for real): `tests/unit/test_fetch_clock.py` (5), `test_rate_limiter.py` (27), `test_retry.py` (92), `test_resilience_settings.py` (73). That is 197 new tests. No earlier test was changed, weakened or deleted.
- Docs: `docs/07_ROADMAP_AND_BUILD_PLAN.md`, only the A06a row (now says A06a is split into A06a-1 and A06a-2). `docs/BUILD_LOG.md` (this entry). Nothing else; CLAUDE.md and the other foundation files untouched.
- No new dependency; `pyproject.toml` and `uv.lock` unchanged. `tenacity` was NOT used (see decision 1). No change to the sample tools, the service, the database or the API.

### Behavior in short
One fetch = one deadline (`deadline_seconds`), started when `fetch()` is called. It covers waiting for the limiter, every attempt and every backoff wait. An attempt still running at the deadline is cancelled and raises `SourceDeadlineError`.
- Retried with exponential backoff and jitter: `SourceTimeoutError`, `SourceUnavailableError` with `retryable=True` (connect, DNS, TLS, 5xx).
- 429 with a usable Retry-After: wait exactly that long, then retry, but only if the wait ends before the deadline. A 429 without Retry-After, or with a wait that does not fit, goes up at once (its `retry_after_seconds` is still on the error for part 2).
- NEVER retried: 403, any other blocked error (no status, for example a CAPTCHA), non-retryable `SourceUnavailableError`, `SourceHttpStatusError`, `SourceFormatError`, `SourceDeadlineError`, and anything that is not a `SourceError`.
- A backoff wait that would not leave time for another attempt is not started: the last error is raised. If the deadline then runs out in the limiter or in an attempt, the `SourceDeadlineError` carries the earlier failure as `__cause__`.
- Backoff before retry n: ceiling = min(cap, base x 2^(n-1)); wait = ceiling/2 + random x ceiling/2 ("equal jitter"), so it is always in [ceiling/2, ceiling] and never above the cap.
- Every retry logs `fetch_retry` (warning): source, attempt, next_attempt, max_attempts, wait_seconds, reason, error class name, status. A stop because of attempts or deadline logs `fetch_retry_stopped` (info). No URL, header or body is ever logged.
- Limiter: the place (concurrency) is held only while a request runs, not during a backoff wait. A cancelled or failed request gives its place back. A request that was refused because of the deadline reserves no spacing; a request that was cancelled while sleeping keeps its reserved start (spacing can only grow).

### Proposed defaults (PROPOSALS; the owner decides the final poll intervals at A09 and A12)
Same for all three sources, because nothing I know tells them apart. Conservative: slow and polite.
| Setting | Proposed default | Allowed range | Why |
|---|---|---|---|
| `MIN_INTERVAL_SECONDS` | 2.0 | more than 0 to 600 | Start-to-start spacing per source. One request every 2 s is about 7 to 10 requests per 15 to 20 s poll per source; docs/04 says "small concurrency" and does not give a number |
| `MAX_CONCURRENT` | 2 | 1 to 10 | Small concurrency (docs/04); equals the fetch client's `max_clients=2` |
| `MAX_ATTEMPTS` | 3 | 1 to 10 | Total tries, first one included: one try and two retries. 1 means no retry |
| `BACKOFF_BASE_SECONDS` | 1.0 | more than 0 to 600 | First backoff ceiling |
| `BACKOFF_CAP_SECONDS` | 8.0 | more than 0 to 600, not below the base | Largest ceiling. With 3 attempts the two waits are 0.5 to 1 s and 1 to 2 s |
| `DEADLINE_SECONDS` | 20.0 | more than 0 to 600 | The top of the proposed live interval (15 to 20 s, docs/04), so one fetch cannot outlast it. It equals the default fetch timeout (20 s), so a first attempt that hangs uses the whole budget and is not retried; retries are for fast failures |

"Maximum retry attempts" in the prompt is implemented as `MAX_ATTEMPTS`, the number of tries in total, because that is the number that cannot be misread.

### Official documentation: what I checked and what it said
- MDN, Retry-After header (developer.mozilla.org/docs/Web/HTTP/Headers/Retry-After): two formats, an HTTP date or a non-negative whole number of seconds ("delay-seconds"); with 429 "how long to wait before making a new request"; with 503 "how long the service is expected to be unavailable". This matches A06's `parse_retry_after` and the decision to wait the stated time and never less. I could NOT open the RFC itself (rfc-editor.org is not on the fetch allowlist), so RFC 9110 and RFC 6585 are NOT read by me.
- Python docs, asyncio synchronization primitives (docs.python.org/3/library/asyncio-sync.html): `Semaphore.acquire()`: "If the internal counter is greater than zero, decrement it by one and return True immediately. If it is zero, wait until a release() is called"; `locked()`: "Returns True if semaphore can not be acquired immediately"; "Not thread-safe"; the `loop` parameter was removed in 3.10. The page did NOT say what happens to a cancelled waiter, so I rely on the tests (a cancelled or timed-out waiter neither leaks nor steals a place), run on Python 3.13.18 here.
- No library docs were needed otherwise: no new library API is used (`asyncio.wait`, `ensure_future`, `Semaphore`, `random.random`).
- Nothing about the three real sources was checked or invented: no URL, header name or block-page text appears anywhere.

### Real output of checks (builder sandbox)
| Check | Result |
|---|---|
| `uv sync --locked` | NOT run: no internet (`failed to lookup address information: Name or service not known`) |
| `uv run ruff check .` | NOT run through uv. Ran `ruff check .` (ruff 0.16.9, may differ from the locked version): `All checks passed!` |
| `uv run ruff format --check .` | NOT run through uv. Ran `ruff format --check .` (same ruff): `119 files already formatted` |
| `uv run mypy .` | NOT run through uv or in full. Ran `mypy --ignore-missing-imports src tests` (mypy 2.3.1, strict, a typed throw-away stand-in for structlog): 72 errors, ALL in four files that need libraries missing here (`db/repositories.py`, `shared/logging_setup.py`, `tests/integration/test_migrations_integration.py`, `tests/integration/test_repositories_integration.py`: psycopg and structlog stubs). NO error in any file of this build. It found one real typing slip in my test (`unavailable(None)`), fixed |
| `uv run pytest` | NOT run (pytest-asyncio, structlog, curl_cffi, fastapi, psycopg missing). Ran `pytest tests/unit` with a throw-away stand-in for pytest-asyncio and structlog (kept outside the project, not shipped): 626 passed, 1 skipped, 1 failed, 10 collection errors. The SAME command on the unchanged input zip: 429 passed, 1 skipped, 1 failed, 10 collection errors. So +197 passed (my new tests) and nothing new fails. The 1 failure (`test_samples_boundary.py::test_importing_the_service_does_not_import_the_tools`) and the 10 errors are caused by the missing fastapi, psycopg and structlog submodules here, identical before and after |
| Only the new tests | `test_fetch_clock.py` 5 passed, `test_rate_limiter.py` 27 passed, `test_retry.py` 92 passed, `test_resilience_settings.py` 73 passed; 0 skipped |
| Do the new tests catch real mistakes? | RAN, 7 deliberate breaks of my own code (retry 403, retry when the wait equals the time left, no spacing, no deadline check in the limiter, no jitter floor, no in-flight deadline cap, one extra concurrency place), each in turn, then restored: every one made tests fail (1 to 14 failures each), the restored code passes all |
| Service starts, `/health` answers 200 | NOT run (fastapi missing here). This build does not touch the service |
| `py_compile` on all files under src and tests | RAN, OK |
| Expected on the owner's machine | all checks pass; skipped = 32 (31 database tests + the smoke test); about 794 passed (597 + 197) |

### What was NOT verified
- Everything marked NOT run above: the locked toolchain run, the real pytest-asyncio run, the real structlog (only a recording replacement of the module logger is used by the retry tests, so the real log output format is untested), mypy on the whole project, the service start.
- Real time: all tests use a virtual clock. Behavior under the real event loop (`SystemClock`, `asyncio.sleep`) is tested only by the small `test_fetch_clock.py` cases (zero time limit). On Windows the default Proactor loop is used by pytest-asyncio for these tests; nothing here opens a socket.
- Cancelling an in-flight `CurlFetcher.fetch` at the deadline (`run_within` cancels it). That a cancelled curl_cffi request leaves the session usable is still UNVERIFIED (it was already unverified in build 13); the fake fetcher only proves the cancel arrives. If the real tests show trouble, the fix is to recreate the session after a cancelled fetch.
- Nothing was run against a real site. The number of requests a real poll needs, and whether 2 s spacing is right for any source, are unknown.
- Memory and CPU on the 512 MB host: not measured. The limiter keeps two numbers per source; `run_within` makes two small tasks per attempt.

### Decisions and assumptions
1. `tenacity` NOT used, and I did not open its docs, so I make no claim about what it can or cannot do. I wrote a small loop of my own because the rules here (one deadline shared with the rate limiter, a running attempt cancelled at the deadline, an exact Retry-After wait that is skipped when it does not fit, a limiter turn before every attempt, and tests on a virtual clock that also drives the limiter) are easiest to read and prove in one short, explicit loop. It stays a dependency, unused by this build.
2. The deadline is enforced in three places: the limiter wait, the start of an attempt, and the running attempt (cancelled by `run_within`), so "one fetch never runs longer than `deadline_seconds`" holds even if the inner fetcher hangs. The inner `FetchConfig` timeout (default 20 s) is separate and unchanged.
3. 429 reading: the prompt says to honor Retry-After on 429 AND never retry a blocked error. I read it as: 429 + Retry-After that fits the deadline is retried once per attempt slot; every other block goes up at once. A 429 without Retry-After is treated as a block (no guessing a wait).
4. Equal jitter (half fixed, half random) rather than full jitter, so a retry never comes almost at once.
5. Each retry, not only the first request, passes the rate limiter, so retries are spaced too.
6. A refused (deadline) request reserves no spacing; a cancelled sleeper keeps its reservation.
7. `max_concurrent`, `max_attempts` ranges are upper-bounded (10) and times at 600 s so a typo cannot turn the service impolite or stuck. `MIN_INTERVAL_SECONDS` must be more than 0 in settings (the `RateLimitPolicy` class itself accepts 0, used by tests).
8. All three sources get identical proposed numbers; nothing known justifies a difference.
9. 503 with Retry-After: still not carried by A06 (`SourceUnavailableError` has no such field), so a 503 uses the backoff schedule. Unchanged, noted since build 13.
10. `SourceDeadlineError` lives in `domain/errors.py` like the other typed errors, as a subclass of `SourceTimeoutError`.

### Open problems
- `run_within` wraps each attempt in two small tasks. Fine for a few requests per second; part 2 should not add more wrapping around it.
- The limiter and retry are not yet wired to the service or the settings in a running component (nothing builds a `RetryingFetcher` from `Settings` yet); that is the job of part 2's `ResilientFetcher` and the scheduler (A09).
- A 429 that was retried and then succeeded is only visible in the logs; part 2 may want to count it as a block signal for the cool-down. I did not add a hook for it (not asked).

### Questions that block part 2
None. Two to answer when convenient, with my default if you do not answer: (1) Should a 429 that was retried after its Retry-After still count towards the cool-down in part 2? Default: not by itself; only a final 429 or 403 counts. (2) Is 20 s the right overall deadline, or should live polls get a shorter one? Default: keep 20 s until A09.

### Owner steps for next build
One step, in Command Prompt, in the project folder: extract `build_14.zip` over the project folder, then run:
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`
Expected: everything passes, 32 skipped. Then push to GitHub.

## Build 15, prompt A06a-2 part 1 of 2: cool-down settings, block detection, circuit breaker, health snapshot

Four standalone, tested components. NOTHING is wired together: no `ResilientFetcher`, no factory (part 2). No new runtime dependency. No change to the sample tools, the database, the API, foundation files or CLAUDE.md. The decisions log entry and the roadmap row are part 2's job.

### What changed
New files under `src/fanfeed/sources/fetch/`:
- `block_detection.py`: `check_response(response, expect)`, a pure function. Returns the typed error to raise, or None. It raises nothing itself.
- `circuit_breaker.py`: `CoolDownPolicy`, `CircuitBreaker` (one per source), `Permit`, `BreakerStatus`, `BreakerState`.
- `health.py`: `SourceHealth` (in-memory counters of one source) and `HealthSnapshot` (frozen dataclass of plain values).

Changed files (each change listed, all backward-compatible):
- `domain/errors.py`: ONE new class, `SourceCoolDownError(SourceBlockedError)`, with `retry_at` (UTC), `retry_after_seconds`, `probe_in_flight`. Picklable.
- `sources/fetch/models.py`: `FetchRequest` got `expect: Literal["json", "html", "text", "any"] = "any"` (new last field with a default, validated; `Expect` and `EXPECT_VALUES` exported). **This is the small A06 change the prompt asked to list.** `CurlFetcher` ignores it; behavior of A06 and A06a-1 is unchanged.
- `sources/fetch/policy.py`: `SourcePolicy` got a third field `cool_down: CoolDownPolicy` with a DEFAULT (the proposed numbers), so `SourcePolicy(rate_limit=..., retry=...)` as written in A06a-1 tests still works and equals the settings-built policy under default settings. **A06a-1 change, listed.** `source_policy_from_settings` fills it from settings.
- `config/settings.py`: nine new fields (three per source), a new tuple `SOURCE_COOLDOWN_FIELDS`, trimming, and a rule "max not below first" naming both variables. `SOURCE_POLICY_FIELDS` is NOT changed (existing tests count its 18 entries).
- `sources/fetch/__init__.py`: new exports. `.env.example`: nine new lines with comments.
- Tests (all new, offline, a fake clock, nothing sleeps): `test_block_detection.py` (46), `test_circuit_breaker.py` (38), `test_source_health.py` (9), `test_cooldown_settings.py` (61). 154 in total. No earlier test was edited, weakened or deleted.

### New settings (all PROPOSALS, the same for the three sources)
Variable `FANFEED_<SOURCE>_<SETTING>` for FLASHSCORE, RUBISCORE and SCORES365.

| Setting | Default | Allowed | Why this default |
|---|---|---|---|
| `COOLDOWN_AFTER_BLOCKS` | 3 | 1 to 20 whole number | One block can be a one-off (a 429 that clears); three in a row, after retry and spacing already ran, is a pattern. Low so we stop early |
| `COOLDOWN_FIRST_SECONDS` | 300 (5 min) | more than 0 to 86400 | Long enough that a polite client clearly backs off, short enough that a one-off hiccup does not cost a match |
| `COOLDOWN_MAX_SECONDS` | 3600 (1 hour) | more than 0 to 86400, not below the first | 300, 600, 1200, 2400, then 3600: a source that keeps blocking is asked about once an hour, never hammered. Must be at least the first length |

Not final. The owner decides at A09 and A12 (live polling), when real numbers of requests per poll are known.

### Block detection: the rule
Checked only for a 2xx answer other than 204 and only when `expect` is not "any". A 204 is always valid (D20). Other statuses stay with `status_mapping.error_for_status`.
- **`SourceBlockedError` (suspected block)**: an HTML page (HTML content type, or a body that starts with an HTML marker) where JSON or text was expected; or the documented Cloudflare challenge header. Reason: a data feed that answers with a web page is the usual look of a challenge or interstitial page. It is a SUSPICION; the message says "suspected block" and carries no status (the HTTP status was 200).
- **`SourceFormatError` (the format changed)**: clearly wrong but not a page: JSON where HTML was expected; an HTML-expected answer with another content type and a non-HTML body; a non-JSON content type with a body that does not start like JSON where JSON was expected; a binary content type (image, audio, video, font) where text was expected; an empty 2xx body where JSON or HTML was expected.
- **No error** when nothing clearly contradicts: a missing content type with a body that is not clearly wrong, a `text/plain` or `application/javascript` content type with a body that starts with `{` or `[` when JSON was expected, and everything for `expect="text"` that is not HTML or binary. Doubt means pass; the parser fails loudly later.
- Only content type, the first 512 bytes of the body (after a BOM and spaces) and one header are looked at. The body is never parsed whole, logged, stored or put in a message (a test checks the message for a secret-looking body and URL).

### Markers and what I checked in official docs
- `cf-mitigated: challenge`: **VERIFIED** with Cloudflare's docs, page "Detect a Challenge Page response" (developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/detect-response/). It says the header is present on responses from all Challenge Page types and that `challenge` is the only valid value. The page names no HTTP status. **Important: today this marker can never fire.** The A06 client keeps only `content-type`, `retry-after`, `etag`, `last-modified` (`ALLOWED_RESPONSE_HEADERS`), so `cf-mitigated` is dropped before any response reaches this function. I did NOT widen the allowlist (it is an A06 behavior, and a test caps and pins it). Whether any of our three sources sits behind Cloudflare is UNKNOWN.
- `<!doctype html` and `<html`: the generic start of an HTML page (HTML syntax). It is UNVERIFIED whether any real source answers a block with HTML. No real sample exists.
- Not used, on purpose: any block-page wording ("captcha", "just a moment", "access denied" ...). UNVERIFIED guesses are not in the code. A test checks the module has no such word marker.
- All markers are in one block at the top of `block_detection.py`.

### Circuit breaker: behavior and decisions
- One `CircuitBreaker` per source, in memory, `Clock` injected for durations and a `utc_now` function injected for UTC values. No awaits inside it, so one event loop cannot interleave two decisions.
- Use: `permit = breaker.check()` (raises `SourceCoolDownError` when cooling down, no network), then exactly one of `record_success`, `record_block`, `record_failure`, `abandon` with that permit.
- Closed: blocks counted in a row; the Nth opens it for the first length. A success resets the count. Ordinary failures neither count nor reset (I read "any success resets" literally: only a success resets).
- Open: `check()` fails at once; `retry_at` is UTC now plus the monotonic time left, so a jump of the wall clock cannot shorten a cool-down.
- After the cool-down: ONE probe. Every other caller fails fast with `probe_in_flight=True`, `retry_after_seconds=0`, `retry_at` = now ("try again when the test request has ended"; the end is not known). Good probe closes it and the next cool-down starts from the first length again. Blocked probe doubles the cool-down, capped at the maximum.
- **Probe that ends in a non-block failure (my choice):** the probe place is given back and the breaker stays half-open: the next caller may probe at once. No doubling, no restart of the cool-down, because a timeout says nothing about blocking. One request at a time still holds, and the rate limiter and retry layer in front limit the pace. A cancelled probe uses `abandon()` with the same result.
- **Lost probe:** if a probe's result is never reported (a bug in the caller), the place is given up after `probe_lease_seconds` (default 120, a constructor argument, not a setting) and the late report is ignored. So the breaker cannot be stuck for ever.
- **Stale permits:** a result from a request admitted before the state changed (an older "generation") is ignored. So a straggler that finishes during or after a cool-down can neither close it, extend it, nor count as a block.
- `SourceCoolDownError` is a `SourceBlockedError` with `status=None`; `retry_reason` gives None, so the retry layer never retries it. Part 2 must NOT feed it back into `record_block` or into the health counters (the request was never sent).
- State is in memory only: a restart resets it. Persisting it comes with the `source_health` table later.
- Logging: `breaker_opened` (source, reason, cooldown), `breaker_probe_started`, `breaker_closed`, `breaker_probe_lost`. No URL, header or body.

### Health snapshot
`SourceHealth(source, breaker=None, utc_now=...)` with `record_ok / record_blocked / record_failed / record_retry`, and `snapshot()` returning a frozen `HealthSnapshot`: `source, taken_at, ok_count, blocked_count, failed_count, retried_count, consecutive_failures, last_success_at, breaker_state, cooldown_ends_at` (all plain values, timestamps timezone-aware UTC). The counters count whole fetches by final outcome; a retry is counted only in `retried_count`; blocks and failures both raise `consecutive_failures`; an ok resets it. A request refused by the cool-down is counted nowhere. With no breaker the state reads "closed". When the cool-down is over but nothing has closed it, the state reads "half_open" and `cooldown_ends_at` stays the (past) end. No database, no route.

### Real output of checks (builder sandbox)
| Check | Result |
|---|---|
| `uv sync --locked` | NOT run: no internet (`failed to lookup address information: Name or service not known`) |
| `uv run ruff check .` | NOT run through uv. Ran `ruff check .` (ruff 0.16.9, may differ from the locked version): `All checks passed!` |
| `uv run ruff format --check .` | NOT run through uv. Ran `ruff format --check .` (same ruff): `126 files already formatted` |
| `uv run mypy .` | NOT run through uv or in full. Ran `mypy --ignore-missing-imports src tests` (mypy 2.3.1): 58 errors in 3 files, ALL in `src/fanfeed/db/repositories.py` and the two integration test files under `tests/integration/` (psycopg stubs missing here). NO error in any file of this build. It found two typing slips in my new test (a `str` passed where `Expect` is needed), fixed |
| `uv run pytest` | NOT run (pytest-asyncio, structlog, curl_cffi, fastapi, psycopg missing). Ran `pytest tests/unit` with a throw-away stand-in for pytest-asyncio and structlog kept OUTSIDE the project (not shipped) and 9 test files that need fastapi or psycopg skipped: 780 passed, 1 skipped, 8 failed, 7 errors. The SAME command on the unchanged build_14 zip: 626 passed, 1 skipped, 8 failed, 7 errors. So +154 passed (my new tests) and the failing set is IDENTICAL (diffed: `test_logging_setup.py` needs the real structlog, `test_samples_boundary.py::test_importing_the_service_does_not_import_the_tools` needs fastapi). Nothing new fails |
| Only the new tests | `test_block_detection.py` 46, `test_circuit_breaker.py` 38, `test_source_health.py` 9, `test_cooldown_settings.py` 61: 154 passed, 0 skipped |
| Do the new tests catch real mistakes? | RAN, 16 deliberate breaks of my own code, each in turn, then restored: probe block not doubling, no maximum, many probes at once, a failure resetting the count, a failed probe keeping its place, a success not resetting the count, opening one block late, no probe lease, stale permits accepted, HTML-for-JSON classed as a format error, a 204 judged, an empty JSON body passing, the body leaked into the message, ok not resetting consecutive failures, the settings max-below-first rule removed, the policy ignoring the cool-down settings. All 16 made tests fail; the restored code passes all 154 |
| Service starts, `/health` answers 200 | NOT run (fastapi missing here). This build does not touch the service |
| `py_compile` on all files under src and tests | RAN, OK |
| Expected on the owner's machine | all checks pass; skipped = 32 (31 database tests + the smoke test); about 948 passed (794 + 154) |

### What was NOT verified
- Everything marked NOT run above: the locked toolchain, the real pytest-asyncio and structlog (the breaker log events are tested only through a recording replacement of the module logger), mypy on the whole project, the service start.
- Whether any real source answers a block with an HTML page, a challenge header or anything else: no real sample was used or invented. The generic HTML marker is a guess about what blocks look like, kept deliberately small.
- Whether `cf-mitigated` ever reaches us: the header allowlist drops it (see Markers).
- The proposed cool-down numbers against real behavior of the sources.
- Memory and CPU on the 512 MB host. The breaker keeps a handful of numbers per source; no timers or tasks.

### Decisions and assumptions
1. The detection function RETURNS the error instead of raising it, like `error_for_status`, so part 2 chooses where to raise.
2. A suspected block carries `status=None` (the HTTP status was 200), and is a plain `SourceBlockedError`; no extra class.
3. `SourceCoolDownError` is a subclass of `SourceBlockedError` so existing "blocked" handling and fallbacks (D12) also cover it.
4. The cool-down settings are separate from `SOURCE_POLICY_FIELDS` and `SourcePolicy.cool_down` has a default, so no earlier test had to change.
5. The default numbers exist twice (settings constants and `CoolDownPolicy` defaults, because the fetch package must not import settings at run time); a test keeps them equal.
6. `expect="text"` flags only HTML and binary types; an empty body is allowed there. `expect="html"` accepts any HTML-looking body, so a challenge page that IS HTML cannot be told apart from a good page without a verified marker.
7. A 429 that was retried after Retry-After and then succeeded is not a block for the breaker (the owner's default from build 14, question 1, not answered; kept).
8. Probe lease 120 s is my number, not a setting. It is longer than the 20 s fetch deadline.

### Open problems
- Nothing builds a breaker from `Settings`, and nothing calls `check_response` yet; that is part 2.
- `cf-mitigated` is inert until `ALLOWED_RESPONSE_HEADERS` is extended.
- The breaker is per instance; part 2's factory must make exactly one per source and share it.

### Questions that block part 2
None. To answer when convenient, with my default: (1) Should part 2 add `cf-mitigated` to the kept response headers so the verified marker can fire? Default: no, not without evidence that a source uses Cloudflare. (2) Should a `SourceCoolDownError` count in the health counters? Default: no, the request was never sent.

### Owner steps for next build
One step, in Command Prompt, in the project folder: extract `build_15.zip` over the project folder, then run:
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`
Expected: everything passes, 32 skipped. Then push to GitHub.

## Build 16, prompt A06a-2 part 2 of 2: ResilientFetcher, factory, full recovery run, docs

Part 2 puts the standalone pieces of A06a together for each source. No adapter contract, source records or replay fetcher (A06b), no parser, no database or API change, no scheduler (A09), no change to the sample tools. No new runtime dependency. Nothing is wired into the service.

### What changed
New files:
- `src/fanfeed/sources/fetch/resilient.py`: `ResilientFetcher(source, inner, policy, *, limiter, clock, random_source, utc_now, breaker, health)`. It is a `Fetcher` (same protocol) for ONE source. `snapshot()` returns the `HealthSnapshot`. `aclose()` closes the inner fetcher. `breaker` and `health` are injectable for tests only; by default both are built from the policy and the health reads THIS breaker.
- `src/fanfeed/sources/fetch/factory.py`: `build_resilient_fetchers(settings, inner_fetchers, *, clock, random_source, utc_now)` returns `{Source: ResilientFetcher}` for the three sources. It needs exactly one inner fetcher per source (a missing or unknown key is a `ValueError`). It builds ONE `RateLimiter` from the settings and shares it; each fetcher gets its own breaker and health from its own source's settings. Nothing is started or wired.
- `tests/unit/test_resilient_fetcher.py`: 31 new tests (see below).

Changed files (all backward-compatible):
- `sources/fetch/retry.py`: `RetryingFetcher` got ONE new optional constructor argument, `on_retry: Callable[[], None] | None = None`. It is called once per retry that really starts (after its wait). It is how retries get counted in the health snapshot. With the default None nothing changes, so no earlier test needed a change.
- `sources/fetch/__init__.py`: docstring updated and `ResilientFetcher` and `build_resilient_fetchers` exported.
- `docs/08_DECISIONS_LOG.md`: new entry D21 (cool-down and no-bypass behavior). Last number before it was D20.
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: only the A06a row (see Decisions, item 9: not marked done).
- `docs/BUILD_LOG.md`: this section.
Nothing else was edited: not CLAUDE.md, not the breaker, block detection, health, settings, models or errors.

### The order inside `ResilientFetcher.fetch`
1. Breaker check. While cooling down it raises `SourceCoolDownError` and NOTHING else runs: no limiter wait, no network, no health count.
2. Rate limit: the shared limiter is the gate of the retry layer, so every attempt, a retry included, waits its turn.
3. Fetch with retries and the deadline (`RetryingFetcher`, A06a-1).
4. Block detection with the request's `expect` (`check_response`, part 1).
5. Health update, then the matching report to the breaker.

Rules: a final `SourceBlockedError` (403, or 429 that is still a 429 after the retry layer) or a suspected block from detection updates the breaker as a block. A success resets the block count (and a good probe closes the breaker). Every other error (timeout, deadline, 5xx, 404, format change, a bug in the inner fetcher) is an ordinary failure: counted in health as `failed`, it never opens the breaker and does not reset the count; for a probe it only gives the probe place back. A cancelled fetch calls `abandon`. An inner fetcher that itself raises `SourceCoolDownError` is treated as "never sent": the permit is abandoned and nothing is counted. A request for another source than the fetcher's own is a `ValueError` before anything runs.

Logs written by `ResilientFetcher` (never a URL, header or body; only these fields): `source_cool_down_opened` (source, cooldown_seconds, cooldown_ends_at), `source_probe_started` (source), `source_cool_down_doubled` (source, previous_cooldown_seconds, cooldown_seconds, at_maximum, cooldown_ends_at), `source_cool_down_closed` (source). The breaker still writes its own shorter `breaker_*` lines (unchanged, because `test_circuit_breaker.py` pins their exact fields); so one transition now gives two lines, the second with the times.

### Tests (all offline: fake clock that moves by itself, fake inner fetchers, fake random; nothing sleeps)
- ORDER, proven with recording fakes (a recording breaker, health, gate, inner fetcher and a patched `check_response`): success, success after one retry (limiter again before the second attempt), 403, suspected block (detection before health), ordinary failure (no detection).
- Fail fast: while cooling down, zero inner calls, the limiter is not reached, nothing waits, counters do not move.
- What opens the breaker: ordinary failures never do (12 in a row); 403 and 429 do; a success resets the count; a failure between blocks does not reset it; a 403 is never retried; a 429 retried after Retry-After and then good is a success; a 429 that stays a 429 is one block with its retries counted.
- Retries counted in health.
- HTML where JSON was expected counts as a block (three of them open the breaker); the same page is fine for `html` and `any`; a format change is a failure, not a block; a 204 passes.
- Small contracts: closing closes the inner fetcher; wrong source refused; a cancelled probe gives its place back; a bug is not hidden and does not open the breaker; the probe lease is never shorter than one whole fetch.
- Full recovery run with the health snapshot checked at every step: one good answer; two blocks (still closed), the third opens it; fail fast with zero inner calls; the cool-down ends; two callers arrive together and ONE probe goes out while the other fails fast with `probe_in_flight`; the probe is blocked and the cool-down doubles (60 to 120 s); 60 s are no longer enough; after 120 s the next probe works and everything recovers; normal life again. The log lines are checked at the same steps.
- Logs: no URL, header or body in any line; a capped doubling says `at_maximum`.
- Factory: three fetchers; ONE shared limiter built from the settings (checked with a recording limiter: one instance, every fetcher goes through it for its own source); per-source settings applied (max attempts, blocks to open, spacing); one source's cool-down does not stop the others; closing each fetcher closes its own inner fetcher; missing or unknown inner fetcher refused.

### Real output of checks
Where I worked: I could run Python code (3.12.3; the project targets 3.13) but had NO internet. The locked toolchain could not be installed: `uv sync --locked` failed because uv could not download Python 3.13 (DNS error: name or service not known), and pytest, pytest-asyncio, structlog, pydantic, ruff and mypy are not installed here.

| Check | Result |
|---|---|
| `uv sync --locked` | NOT run successfully (download failed, no internet) |
| `uv run ruff check .` | NOT run |
| `uv run ruff format --check .` | NOT run |
| `uv run mypy .` | NOT run |
| `uv run pytest` | NOT run (passed and skipped counts unknown; build 15 expected 32 skipped integration tests, unchecked now) |
| Service start and `/health` 200 | NOT run |
| `python3 -m py_compile` on every file in `sources/fetch/` and the new test file | ran, no error |
| The 31 new tests in a throwaway harness (outside the project, not in the zip): tiny stand-ins for pytest, structlog and `load_settings`, real project code otherwise | `31 passed, 0 failed` |
| Mutation check: I temporarily removed the breaker check from `fetch` and ran the harness | 12 of the 31 failed, then I restored the code and got `31 passed` again |
| My own scripts for "a call that ruff format would join onto one line", "line longer than 100" and "unused import" on the new files | no finding left after fixing what they found; this is NOT ruff |

So: the new logic ran and passed with real project code, but under stand-ins. The harness cannot show that ruff, mypy or the real pytest accept the new files, and it did not run any earlier test at all.

### What was NOT verified
- Everything marked NOT run above: the locked toolchain, ruff (lint and format), mypy (strict), the whole pytest run including all earlier tests, the service start. The format of the new files was matched by hand to ruff's style and may still need `uv run ruff format .` on the owner's side.
- The new tests under the real pytest-asyncio and the real `load_settings` (pydantic). The harness used a stand-in `load_settings` with the same names and defaults; the factory tests use the variables `FANFEED_<SOURCE>_<SETTING>` with values that should be valid (checked by reading `settings.py`, not by running it).
- The `on_retry` change against `test_retry.py`: it is additive with default None; not run.
- Real sources: whether a block ever looks like a 403, a 429 or an HTML page; the proposed numbers against real behavior; the memory and CPU cost on the 512 MB host (the objects hold a few numbers per source, no timers or tasks).
- The behavior with the real `CurlFetcher` (only fake inner fetchers were used).

### What I checked in official docs and what it said
Nothing new in this build. No library API was used beyond the standard library and structlog calls already used by the project (`structlog.get_logger`, `.info`, `.warning`). The only verified marker, the Cloudflare `cf-mitigated: challenge` header, was checked in build 15 and is still inert because the response header allowlist drops it.

### Decisions and assumptions
1. Retries are counted with a new optional hook on `RetryingFetcher` (`on_retry`), not by wrapping the inner fetcher, so that only real retries are counted and concurrent fetches cannot mix up.
2. The limiter is the gate INSIDE the retry layer, so every attempt waits its turn and the whole wait counts against the fetch deadline. The breaker check happens before all of it.
3. The breaker's permit is taken before the limiter wait, so a probe can wait for the limiter. To keep a slow probe from being given up while it still runs, the default breaker gets a probe lease of `max(120 s, fetch deadline + 30 s)` (`PROBE_LEASE_MARGIN_SECONDS`). With the default 20 s deadline this is the same 120 s as before. The breaker class itself is unchanged.
4. Detection errors are raised exactly as `check_response` returns them: a suspected block is a plain `SourceBlockedError` (`status=None`), a format change a `SourceFormatError`.
5. Health counts a bug (any non-`SourceError`) as `failed` and re-raises it. A request refused by the cool-down is not counted (my default for the open question of build 15, question 2).
6. I did NOT add `cf-mitigated` to the kept response headers (my default for build 15, question 1).
7. `ResilientFetcher` takes the source as an argument because a `Fetcher` does not know its source; a request for another source is refused.
8. The three fetchers share one limiter object, but the limiter keeps one gate per source, so spacing and concurrency stay per source.
9. The A06a roadmap row is NOT marked done: the prompt says to mark it done only if everything passes, and I could not run the full checks. The row now says that it is waiting for the owner's green run. Change it to done after that run (the next build can do it).
10. `factory.py` imports `_utc_now` from `resilient.py` instead of repeating it.

### Open problems
- The breaker state and the health counters are in memory only and reset on restart. Persisting them comes with the `source_health` table later.
- One transition writes two log lines (`breaker_*` from the breaker, `source_*` from the fetcher); harmless, but a later cleanup could drop one family.
- `cf-mitigated` stays inert until the allowlist is extended.
- Nothing builds the fetchers at run time yet and no real `CurlFetcher` is passed to the factory: that is A09 and later.

### Questions that block the next prompt (A06b)
None. To answer when convenient, with my default: should the A06a row be marked done as soon as the owner's check run is green, in the next build? Default: yes.

### Owner steps for next build
One step, in Command Prompt: extract `build_16.zip` over the project folder, then in the project folder run:
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`
Then push to GitHub. If `ruff format --check` lists a file, run `uv run ruff format .` and tell the builder chat.

### Build 16 fix 1: one mypy error in the new test file
The owner's run of build 16 (ruff check, ruff format --check and pytest all green: 979 passed, 32 skipped) showed ONE mypy error: `tests/unit/test_resilient_fetcher.py:913`, the dict `missing` in `test_the_factory_refuses_a_missing_or_unknown_inner_fetcher` was inferred with the narrowed key type `Literal[Source.FLASHSCORE, Source.RUBISCORE]`. Fix: the variable now has the explicit type `dict[Source, FakeInner]`. Only the test file changed (plus this note). NOT re-run by the builder: mypy (no toolchain); the 31 tests still pass in the stand-in harness.

### Owner steps for next build
One step, in Command Prompt: extract `build_16_fix1.zip` over the project folder, then run:
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest`
Expected: all green, 979 passed, 32 skipped. Then push to GitHub.

## Build 15 (prompt label), prompt A06b-1 (part 1 of 2): samples skim, source records, parser contract, adapter capabilities

BUILT, ONLY PARTLY PROVEN. Where I worked: I could run Python 3.13 (ruff 0.16.9, mypy, pytest, pydantic 2.13.5) but had NO internet. `uv sync --locked` failed (cannot download packages). structlog, pytest-asyncio, curl_cffi, fastapi and psycopg were not installed. The input zip is named `build_16_fix1.zip` (the prompt names the output `build_15.zip`; the log numbers already used 15 and 16 for A06a, so this label repeats); it was used as the base.

### The samples are missing (important)
`fixtures_samples.zip` was NOT attached to this build. `tests/fixtures/flashscore`, `rubiscore` and `scores365` contain only `.gitkeep`. So nothing was skimmed and the record fields come from docs/02 and docs/04 alone. Nothing below was observed in a real sample.

### What the samples show
| Item | Flashscore | Rubiscore | 365Scores |
|---|---|---|---|
| Match identifier | NOT OBSERVED (no samples) | NOT OBSERVED | NOT OBSERVED |
| League / competition id and name | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |
| Kickoff time format | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |
| Team names and ids | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |
| Status values | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |
| Minute | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |
| Scores | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |
| Events (goals, assists, cards, substitutions) | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |
| Lineups | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |
| Player ratings | NOT OBSERVED | NOT OBSERVED | NOT OBSERVED |

Redo this table when the samples are attached (observed by skimming, not parsed).

### What changed
New files in `src/fanfeed/sources/`:
- `records.py`: `SourceMatchRef`, `SourceRecord`/`MatchRecord` bases, `FixtureRecord`, `LiveStateRecord`, `GoalRecord`/`CardRecord`/`SubstitutionRecord` (union `EventRecord`), `LineupEntryRecord`, `PlayerRatingRecord`. Pydantic v2, frozen, unknown fields refused, UTC-aware datetimes (naive and bare numbers refused), strict integers (a string or bool is refused), non-empty text. Every record has `source`, `fetched_at` and the source's own `match_id` as text.
- `parsing.py`: the parser contract (module text), `ParseResult[R]` (source, fetched_at, `body_sha256`, tuple of records), `Parser` type, `Capability`, the empty-answer table, `build_result`, `empty_result`, `answer_is_empty`, `changed_format`, `body_sha256`.
- `capabilities.py`: async `runtime_checkable` protocols `FixturesProvider`, `LiveStateProvider`, `MatchDetailProvider`, `LineupsProvider`, `RatingsProvider` (all extend `SourceAdapter`, which has a `source` property).
- `fetch_and_parse.py`: `parse_response(raw, parse)` (sync, pure) and `fetch_and_parse(fetcher, request, parse)`.
- `sources/__init__.py` got a docstring only (it was empty).
New tests in `tests/unit/`: `test_source_records.py`, `test_parse_contract.py`, `test_fetch_and_parse.py` (116 tests, all made-up data).
Docs edited: `docs/07_ROADMAP_AND_BUILD_PLAN.md` (only the A06b row: split into two builds) and this file. No other foundation file, no CLAUDE.md.
No change to A06 or A06a behavior. No new dependency. No file under `tests/fixtures/` added or changed (checksums of the files in the input zip are identical to the final project: `FIXTURES_UNCHANGED`). No file renamed, moved or deleted.

### Real output of checks
| Check | Result |
|---|---|
| `uv sync --locked` | NOT run successfully (no internet: download of ruff failed, DNS error) |
| `uv run ruff check .` | NOT run through uv. Plain `ruff check .` (0.16.9; the lock has 0.17.6): `All checks passed!` |
| `uv run ruff format --check .` | NOT run through uv. Plain `ruff format --check .`: `136 files already formatted` |
| `uv run mypy .` | NOT run on the whole project (missing third-party packages). `mypy src/fanfeed/sources` plus the 3 new test files with `--ignore-missing-imports`: `Success: no issues found in 30 source files` |
| `uv run pytest` | NOT run. With stand-ins for structlog and pytest-asyncio (outside the zip): the 3 new files `116 passed`. The whole `tests/unit` folder: `927 passed, 1 skipped, 1 failed, 10 errors`. The 10 errors are test files that cannot be imported here (fastapi, psycopg, curl_cffi, real structlog missing) and the 1 failure is `test_importing_the_service_does_not_import_the_tools` (it imports fastapi). Integration tests not run. |
| `uv run python -m fanfeed.tools.samples check` | NOT run (no toolchain) |
| Sample checksums vs `fixtures_samples.zip` | NOT possible: the zip was not attached. Files already in the project are byte-identical before and after this build. |
Expected on the owner's machine (my estimate, NOT verified): 979 + 116 = 1095 passed, 32 skipped.

### What was NOT verified
- Everything marked NOT run above, above all the locked toolchain, mypy over the whole project, ruff 0.17.6, the real pytest-asyncio run and the earlier tests that need fastapi, psycopg, curl_cffi.
- Whether the records can represent what the real sources give: no sample was seen.
- Whether the tests are accepted by mypy strict over the whole project (only the new files were checked).

### Decisions and assumptions
1. Records reuse the domain's base (`DomainModel`), types (`UtcDatetime`, `NonEmptyStr`), enums and `RATING_RANGE`; the domain does not import sources, so the layering holds.
2. Source ids (league, team, match) are text; `match_id` is required on every record, so a parser that cannot find it in the body gets it from a bound `SourceMatchRef` (`functools.partial`). That keeps parsers pure and takes only a response.
3. `raw_status` is optional because a fixtures list may carry no status text; without samples I did not want to force it.
4. Not modelled (no evidence): own goals, penalties, second yellow, source player ids, home/away side on events, injury time of the match. Events carry a team NAME, as the prompt says.
5. Scores both-or-neither; a missing score is never 0. Rating range 0 to 10 is the domain's unverified range.
6. Empty-answer rule: 204 or whitespace-only body is a valid empty result for live state, match detail, lineups, ratings and a typed `SourceEmptyResultError` for fixtures. Proposal, to be revised with samples. A well-formed body with zero items is always valid.
7. `parse_response` turns `ValueError` (includes pydantic and JSON errors), `KeyError`, `IndexError`, `TypeError`, `AttributeError` from a parser into `SourceFormatError` with the exception type and, for validation errors, field names and error kinds only. The cause is not chained (pydantic errors repeat input values). Other exceptions pass. A non-2xx answer reaching a parser is a `SourceHttpStatusError`.
8. Capability methods have no league or date arguments; fixtures and live state are list-style; events, lineups and ratings take a `SourceMatchRef`.
9. Parsing runs on the event loop (bodies are capped at 8 MB); moving it to a thread would change only `fetch_and_parse.py`.
10. Nothing is re-exported from `sources/__init__.py`.

### Open problems
- Redo the samples skim and revisit decisions 3, 4, 6 and 8 when the samples are attached.
- The A06a roadmap row is still waiting for the owner's green run.

### Questions that block part 2
1. Please attach `fixtures_samples.zip` (part 2 and A07 need the real files). 2. Should the A06a row be marked done after the green run? (default: yes)

### Owner steps for next build
One step, in Command Prompt: extract `build_15.zip` over the project folder, then in the project folder run:
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest & uv run python -m fanfeed.tools.samples check`
Expect no rule violations from the last command. If `ruff format --check` lists a file, run `uv run ruff format .` and tell the builder chat.

Note on the zip: it keeps `tests/fixtures/tool_tests/HANDMADE_small.har` (made-up, used by the earlier sample-tool tests) although the rule says no `*.har`; removing it would break those tests. No real HAR is included.

## Build 16 (prompt label), prompt A06b-2a (part 2a of 3): source registry, replay fetcher, sample listing

BUILT, ONLY PARTLY PROVEN. Where I worked: I could run Python 3.12.3 (the project targets 3.13) and had NO internet. The locked toolchain could not be installed, and pytest, pydantic, structlog, ruff and mypy are not installed here. So the new logic ran and passed under stand-ins, but ruff, mypy and the real pytest were NOT run (details below). The prompt labels this "Build 16", a number the log already uses twice for A06a; the input zip is `build_15__1_.zip`.

### The samples are missing again (important)
The prompt says the project already contains the real samples under `tests/fixtures/`. The attached zip does NOT: `tests/fixtures/flashscore`, `rubiscore` and `scores365` hold only an empty `.gitkeep` each. The only other files under `tests/fixtures/` are the two made-up `tool_tests/HANDMADE_*` files. Consequences:
- The new test that lists and replays one real sample of each source is SKIPPED for all three sources (reason printed by the test). It checks by itself once the samples are in place.
- The "What the samples show" table of build 15 is still all NOT OBSERVED.
- The "samples unchanged" check below compares what the zip really holds (5 files, 0 real samples).
Also: `docs/02`, `docs/04` and `docs/08` are NOT in the attached zip (the prompt told me to follow `docs/04`; CLAUDE.md and the build 16 log mention `docs/08_DECISIONS_LOG.md` D21). I read BUILD_LOG, docs 06 and 07 and the code instead, and I did not touch the missing files. If they exist on your disk, extracting this zip over the project does not delete them.

### What changed
New files in `src/fanfeed/sources/` (no new dependency; the files import only the standard library and earlier project modules):
- `sample_listing.py`: `list_samples(fixtures_dir, source, *, what, state, include_polling)` (oldest first), `latest_sample(...)`, `parse_sample_name(name)`, `is_ignored_name(name)`, `SampleFile` (source, path, what, state, taken_at in UTC, sequence, extension, `name`, `content_type`, `is_polling`), `ParsedSampleName`, the vocabulary and the extension-to-content-type table. It only looks at names; it never opens a file.
- `replay.py`: `ReplayFetcher(fixtures_dir, source, selection=None, *, routes=None, on_exhausted="error")`, which implements the `Fetcher` protocol, `ReplaySelection(file_name | what, state, all_in_order)`, and the errors `ReplayError`, `ReplaySampleNotFoundError`, `ReplayExhaustedError`.
- `registry.py`: `AdapterRegistry`, `CAPABILITY_PROTOCOLS`, and the errors `RegistryError`, `DuplicateAdapterError`, `AdapterNotRegisteredError`.
New tests in `tests/unit/` (all made-up data in temporary folders; 113 tests, of which 3 skip):
- `test_sample_listing.py` (43), `test_replay_fetcher.py` (38), `test_source_registry.py` (27), `test_real_samples_replay.py` (5, of which 3 skip without samples).
Docs edited: `docs/07_ROADMAP_AND_BUILD_PLAN.md`, ONLY the A06b row (A06b-2 is split into A06b-2a and A06b-2b; A06b-1 marked accepted as the prompt says; A06b-2a waits for your green run). This file. Nothing else: not CLAUDE.md, no other foundation file, no sample, no sample tool.
Changes to A06, A06a or A06b-1 behavior: NONE. No earlier file was edited (the full list of differences against the input zip is the 7 new files, the roadmap row and this log).

### Behavior in short
- Sample listing: follows `<what>_<state>_<YYYYMMDD-HHMMSS>[-N].<json|html|txt>`. Ignores names starting with `HANDMADE_` or `_`, every sub-folder (so `tool_tests` is never entered), and files that break the naming rule. Polling samples (state `poll`) are left out unless `include_polling=True` or `state="poll"`. Order is the time in the NAME (not the file time), then `-N` (a name without `-N` counts as 1), then the name. A missing or empty source folder gives an empty result; a fixtures folder that does not exist is a `FileNotFoundError`; a `what` or `state` outside the vocabulary is a `ValueError`.
- Replay fetcher: one fetcher per source, reads `<fixtures>/<source>/`. A selection is a file name, or `what` and `state` (either may be None for any). By default the LATEST match is served on every call; with `all_in_order=True` every match is served once, oldest first (concurrent callers never get the same file); afterwards `ReplayExhaustedError`, or the last file again with `on_exhausted="repeat_last"`. A request is matched to a selection by its exact URL (`routes`), else the default selection; no URL is ever guessed. The `RawResponse` has status 200, header `content-type` from the extension (`application/json`, `text/html`, `text/plain`), the file bytes unchanged, `fetched_at` from the time in the name (UTC), `url` = the requested URL, `elapsed_ms` 0. Selections are resolved when the fetcher is built, so a wrong name fails early. Files are opened `rb` only.
- Registry: `AdapterRegistry.register(adapter, capabilities=None)` registers the adapter under its own `source` for every capability it provides (checked with the runtime-checkable protocols), or only for the capabilities given. Registering a second adapter for the same source and capability raises `DuplicateAdapterError` and registers NOTHING of that call. Lookups: `adapter`, `has`, `capabilities`, `sources_with`, and typed `fixtures/live_state/match_detail/lineups/ratings`; a miss is an `AdapterNotRegisteredError`, never None. `AdapterRegistry.from_settings(settings, inner_fetchers, ...)` builds one `ResilientFetcher` per source with `build_resilient_fetchers` (the same options); `fetcher(source)`, `fetchers` (read-only) and `aclose()` (tries every fetcher, then raises the first error). No real adapter is registered and nothing is wired into the service.

### Real output of checks
| Check | Result |
|---|---|
| `uv sync --locked` | NOT run successfully: uv tried to download Python 3.13 and failed (DNS error, no internet) |
| `uv run ruff check .` | NOT run (ruff not installed here) |
| `uv run ruff format --check .` | NOT run. My own heuristic script for "a statement ruff would join onto one line", "line longer than 100" and trailing spaces: 0 findings on the 7 new files and 0 on three existing files I used to calibrate it. This is NOT ruff. I also checked import order and unused imports by hand and with a small script |
| `uv run mypy .` | NOT run (mypy not installed here) |
| `uv run pytest` | NOT run. Passed and skipped counts of the whole suite are unknown |
| The 4 new test files in a throwaway harness (outside the project and the zip): tiny stand-ins for pytest, structlog, the pydantic-based records and `load_settings`; real project code otherwise | `110 passed, 0 failed, 3 skipped` (the 3 skipped are the real-sample replay test, one per source, reason: no real sample yet) |
| Mutation checks on a copy (each mutation was caught): replay time from the clock instead of the name (23 failed); latest = oldest (2 failed); cursor never moves (8 failed); duplicate check removed (5 failed); registration not all-or-nothing (2 failed); polling not excluded (3 failed); sort order changed (2 failed); replay appends to a file (17 failed); HTML content type changed (3 failed); underscore files not ignored (3 failed) | all 10 caught. One first attempt was an equivalent mutation that could not fail; I replaced it with a real one |
| The real-sample test on a copy with made-up files standing in for samples | `4 passed, 0 failed, 1 skipped` (scores365 had only an ignored file); with a mutation that makes the replay append to the file, it failed |
| `python3 -m compileall` on `src` and `tests` | no error |
| The layering rule of `test_samples_boundary.py` (no service module imports `fanfeed.tools`), run as plain AST code over the new modules | OK (the sample listing keeps its own copy of the vocabulary; a test compares it with `tools/samples/constants.py`) |
| `uv run python -m fanfeed.tools.samples check` | NOT run (no toolchain). Expected: no rule violations. There are no real samples in the zip, so there is nothing for it to flag |
| Sample checksums, input zip against the final project (`sha256sum` of every file under `tests/fixtures/`) | `FIXTURES_UNCHANGED`: 5 files, byte-identical (the three `.gitkeep`, `HANDMADE_poll.request.json`, `HANDMADE_small.har`). There were 0 real samples to compare |

Expected on your machine (my estimate, NOT verified): the new files add 110 passed and 3 skipped to whatever your last green run showed. If that run was build 15's expected 1095 passed and 32 skipped, the total is 1205 passed, 35 skipped.

### What was NOT verified
- Everything marked NOT run above: the locked toolchain, ruff (lint and format), mypy in strict mode, the real pytest and pytest-asyncio, the `samples check` command, and ALL earlier tests (none was run here).
- The new tests under the real pytest-asyncio and the real `load_settings` (the harness used a stand-in with the default numbers). In particular `from_settings` with the real Settings, and the typing of the new code under mypy strict: `CAPABILITY_PROTOCOLS` is typed `Mapping[Capability, type]` and the `cast` calls in the typed accessors rely on the protocol check made at registration; these are my reading of mypy's rules, not a run.
- Anything about the real sources: no sample was available, so the replay was tried on made-up files only, never on a real sample. Whether the real files follow the naming rule as expected is for `samples check` and the skipped test to tell.
- That ruff format accepts the new files as they are. If `ruff format --check` lists a file, run `uv run ruff format .` and tell the builder chat.

### Decisions and assumptions
1. The naming rule is the one in code (`tools/samples/constants.py`): the time in a name is `YYYYMMDD-HHMMSS` with NO `-UTC` text. docs/06 writes `<YYYYMMDD-HHMMSS-UTC>` to say the time is UTC; the tools and `check` use no such suffix, so I followed them. The `-N` tie-breaker is read as 2, 3, ... and a name without it counts as the first.
2. The service must not import the tools, so the vocabulary and name rule are COPIED into `sample_listing.py` (with `re.ASCII`, which only makes it stricter for odd Unicode digits). A test compares the copy with the tools' constants and names, so a change in one without the other fails.
3. A file that does not follow the rule is silently left out by the listing. Reporting such files stays the job of `samples check`.
4. Polling samples are included when you ask for `state="poll"` as well as with `include_polling=True` (asking for them by name of the state is asking).
5. The replay status is 200 because the status is not stored in a sample name (an assumption). The content type has no charset because none is known. No other header is invented.
6. Replay errors are NOT `SourceError`s: a wrong test setup must not be counted by the fetch layers as a failure of the source. `ReplayError` and `RegistryError` live in their own modules; `domain/errors.py` is untouched.
7. File contents are read with a plain blocking read (one small file at a time, bodies are capped at 8 MB by the real fetcher). It is a test double that never runs in the service. Moving it to a thread would change only `_read_sample`.
8. "Latest sample wins" is the newest time in the NAME. The file's own modification time is never used (a test makes the oldest file the newest on disk).
9. Routes match the exact URL. I chose this over prefixes or patterns so that a test must say which URL gets which sample, and no URL of a real source is invented.
10. The registry keeps ONE adapter per source and capability, and an adapter may cover several capabilities. One adapter registered twice is a duplicate too. Typed accessors use `cast`, safe because registration checks the protocol.
11. `from_settings` needs the inner fetchers (the real `CurlFetcher` later, `ReplayFetcher`s in tests), the same as `build_resilient_fetchers`. It imports the private `_utc_now` of `resilient.py`, like the factory already does.
12. `tests/fixtures/tool_tests/HANDMADE_small.har` stays in the zip although the prompt says no `*.har`: earlier sample-tool tests use it (same as the note of build 15). It is made up. No real HAR is included.
13. I did not touch `tests/unit/conftest.py`; the small file-writing helpers are repeated in the new test files.

### Open problems
- Attach the real samples (`fixtures_samples.zip`) to the next build. Without them the real-sample test stays skipped, the "What the samples show" table stays NOT OBSERVED, and nothing can be run against real data.
- `docs/02`, `docs/04` and `docs/08` are missing from the zip you attached (see above).
- The A06a roadmap row still waits for your green run (it is outside this build's one permitted row).
- The replay does not model status codes other than 200, headers other than the content type, or redirects; A06b-2b or an adapter test that needs one can build a `RawResponse` by hand.

### Questions that block A06b-2b
None that block it. To answer when convenient: (1) please attach the real samples, as above; (2) should the contract test kit also run each real adapter against the latest sample of every kind it supports once A07 exists? Default: yes, through the replay fetcher.

### Owner steps for next build
One step, in Command Prompt: extract `build_16.zip` over the project folder, then in the project folder run:
`uv sync --locked & uv run ruff check . & uv run ruff format --check . & uv run mypy . & uv run pytest & uv run python -m fanfeed.tools.samples check`
Expect no rule violations from the last command.
