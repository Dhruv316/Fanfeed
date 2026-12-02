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

### Build 18, prompt A07 (Flashscore fixtures part 1): BLOCKED, no real samples

**What changed.** No code and no test changed. Only docs: docs/07 got the A07 row rewritten ("sample study, league configuration, raw entry reader"), new rows A07a, A07b and A07c, the Part A list of inserted steps now names them, and the A08 "Needs" is now A07c. The A07 row says it is not built yet.

**Why nothing was built.** `fixtures_samples.zip` was not attached, and `tests/fixtures/flashscore/` holds only `.gitkeep`: no `fixtures_*` files and no `_notes.md`. The sample study, league identifiers, request URL and headers, and the raw entry reader all depend on them. Nothing was guessed.

**Real output of checks.** `uv sync --locked`: NOT run (Python 3.12.3 here, 3.13 required, no internet). ruff check, ruff format --check, mypy, pytest, `samples check`: NOT run. No pytest counts exist. `/health`: NOT run. Sample checksums: nothing real to protect; the 5 files under `tests/fixtures/` are unchanged.

**What the fixtures samples show.** NOT STUDIED: no samples were available. This section will be written when they arrive.

**What was NOT verified.** Everything in the A07 task. Also still open from builds 16 and 17: every toolchain check.

**Decisions and assumptions.** The next zip is named `build_18.zip` (the prompt said `build_16.zip`, but the input was `build_17.zip`); the owner has not confirmed. A07 is not marked done.

**Open problems.** Real samples missing. The rule 3 owner decision from build 17 is still open. The checks of builds 16 and 17 have never run on the real toolchain.

### Build 20, prompt A07 (Flashscore fixtures part 1 of 4): sample study

**What changed.** No code under `src/`. The real samples from `fixtures_samples.zip` were extracted over `tests/fixtures/`. New test file `tests/unit/test_real_samples_unchanged.py`. `tests/unit/conftest.py` got a session guard (`real_sample_guard`, runs for every test session, hashes the real samples before and after) and a small helper. This section was added to docs/BUILD_LOG.md. No other doc, no CLAUDE.md, no roadmap edit.

**Real output of checks.** I could not run code that needs the project tools: no internet and no `uv` network access (`uv sync --locked` fails with a DNS error), Python here is 3.12.3 (the project needs 3.13). So these are all NOT run: `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy`, `pytest` (no passed or skipped counts exist), `samples check`, the `/health` start-up check. What I did run: `python3 -m py_compile` on the two edited test files (OK), a check that the new hash helper returns 5 hashes for the real samples folder, and the checksum comparison below. I wrote the new code in ruff style by hand and checked no line is over 100 characters in the files I touched. That is not the same as `ruff format --check`.

Checksums of `tests/fixtures/flashscore/` (SHA-256).
Before the extraction, the folder held only `.gitkeep`:
- `.gitkeep` e3b0c442...b855 (empty file)
After the extraction (sizes in bytes):
- `.gitkeep` e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 (unchanged)
- `_notes.md` b26ce948309667610439f40e94be33f32904adc3f29f26ac7b632a94ff2a10db (21176)
- `fixtures_na_20261129-091451.html` 4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076 (521354)
- `fixtures_na_20261129-091452.json` 08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae (53210)
- `fixtures_na_20261130-202219.html` a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74 (477643)
- `fixtures_na_20261130-202221.json` c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0 (44493)
Result: no pre-existing file differs (there was no earlier sample). `_notes.md` is now the owner's file from the zip; its entries for `match_detail_*` samples name files that are NOT in this project (they were not in the zip).

#### What the fixtures samples show

Everything below is "observed in samples" unless it says UNVERIFIED. Nothing was mapped or converted.

**Samples studied** (only `fixtures_*` files; sizes in bytes):
- EPL page `fixtures_na_20261129-091451.html` (521354), URL `https://www.flashscore.in/football/england/epl/fixtures/`, captured 2026-11-29 09:14:51 UTC.
- EPL data file `fixtures_na_20261129-091452.json` (53210), URL `https://26.ds.lsapp.eu/pq_graphql?_hash=lph&tournamentId=SY30SsKF&tournamentStageId=CfoA8Dmm&projectId=26`.
- La Liga page `fixtures_na_20261130-202219.html` (477643), URL `https://www.flashscore.in/football/spain/laliga/fixtures/`, captured 2026-11-30 20:22:19 UTC.
- La Liga data file `fixtures_na_20261130-202221.json` (44493), URL `https://26.ds.lsapp.eu/pq_graphql?_hash=lph&tournamentId=QeI1Oeyi&tournamentStageId=dWdJXP6U&projectId=26`.
All four were found via HAR export, status 200, GET. All decode as strict UTF-8 (the feed uses the characters `÷` and `¬`).

**Chosen sample kind per league: the HTML fixtures page, for both leagues.** Why: the match list sits inside the page (see below). Each match has the match id, kickoff time, home and away team names and ids, a status code, a round label, and the page also carries the league and stage ids. The JSON data file holds NO match at all (see "what the other kind is good for"). A plain GET of a stable URL looks possible: the URL path pattern is `/football/<country>/<league>/fixtures/`, and the headers `_notes.md` lists for the page are: accept, accept-encoding, accept-language, cache-control, pragma, priority, referer, sec-ch-ua (3 headers), sec-fetch-* (3), upgrade-insecure-requests, user-agent. No cookie header is listed. The owner's "Headers that were needed" field in `_notes.md` is empty. UNVERIFIED: whether a plain request (with fewer headers, or without the browser-style ones) gets the same page; nothing was fetched.

**Where the data sits (HTML).** In inline `<script>` blocks, `cjs.initialFeeds[<name>] = { data: ` ... ` }`. Each page has 4 feeds: `summary-results`, `summary-fixtures` (double-quoted names), `results`, `fixtures` (single-quoted names; the quote style differs). The data is a text format, not JSON: records are separated by `~`, fields by `¬`, and a field is `KEY÷value`. The first record is `SA÷1`; the second starts with `ZA÷` (the league header); every match record starts with `AA÷`. The `fixtures` feed is the one with matches that had not started; `results` holds played matches. `summary-fixtures` and `summary-results` are subsets of those two (checked by id: yes for all four).

**Where each field sits (match record, in the `fixtures` feed).**
- Match id: `AA` (8 characters, e.g. `U5EV20Ls`).
- Kickoff: `AD`; `ADE` is the same value in every record of every feed (0 differences).
- Status: `AB`; `AC` and `CR` carry the same value as `AB` in every record seen.
- Round: `ER` (text, e.g. `Round 12`).
- Home team: name in `AE`, `FH` and `CX` (all three equal in every fixtures record); id `PX`; 3-letter code `WM`; url slug `WU`. Away team: name `AF`, `FK`; id `PY`; code `WN`; slug `WV`. Team ids match the ids in the match page URLs in `_notes.md` (for example `ipswich-thqhB2MB` and `PX÷thqhB2MB`). `JA` and `JB` are further ids: meaning UNVERIFIED. Which side is "home" is inferred from the order (first group = home): UNVERIFIED, no field in the samples says it in words.
- League and stage (header record `ZA÷`): `ZA` league label (`ENGLAND: EPL`, `SPAIN: LaLiga`), `ZY` country, `ZE` tournament id (EPL `SY30SsKF`, La Liga `QeI1Oeyi`), `ZC` stage id (EPL `CfoA8Dmm`, La Liga `dWdJXP6U`), `ZEE` template id, `ZH` league key (`198_dYlOSQOD`, `176_QVmLl54o`), `ZL` path (`/football/england/epl/`, `/football/spain/laliga/`). `ZE`, `ZC`, `ZEE` and `ZH` equal the ids in the JSON data file of the same league and in the `_notes.md` URLs. The `<title>` also names the league and season (`EPL 2026/2027 Fixtures`, `LaLiga 2026/2027 Fixtures`).
- Other keys seen but not studied: `AL` (broadcasters as JSON text), `BGS`, `MW`, `QQ`, `HMC`, `RW`, `BW`, `BX`, `AX`, `AW`, `GRA`, `GRB`, `OA`, `OB`, `WL`. Not needed for fixtures; meaning UNVERIFIED.

**Kickoff time format and zone.** `AD` is a 10-digit Unix timestamp in seconds. A Unix timestamp has no zone of its own; read as UTC it gives for example 2026-11-29 12:00 for the first EPL fixture. Nothing in either page names a time zone (no `timezone`, `gmt` or `utc_offset` text found). The page is the `.in` site, so a local display zone may apply on screen: UNVERIFIED, and not needed if `AD` is a true epoch. Kickoff minutes seen in the `fixtures` feeds: EPL :00 (57), :30 (40), :15 (9), :05 (4); La Liga :00 (107), :15 (6), :30 (7).

**Status values seen.** Only `1` in all `fixtures` and `summary-fixtures` records (EPL 110 + 22, La Liga 120 + 16), and only `3` in all `results` and `summary-results` records (EPL 108 + 19, La Liga 107 + 15). `AB`, `AC` and `CR` always agreed. No other value appeared, so no live, half time, postponed or cancelled value is known. What `1` and `3` mean is only inferred from which feed they sit in (not started, finished): UNVERIFIED, not mapped.

**Round or stage markers.** `ER` holds `Round N`. Both leagues show a single stage (`stage: Main` in the JSON). EPL `fixtures` feed: Round 12 (6 matches) to Round 23 (4 matches). La Liga `fixtures` feed: Round 15 to Round 26, 10 each.

**Anything odd.**
- The `fixtures` feed is a window, not the whole season. EPL ends at Round 23 with 4 of 10 matches (the season has more rounds); the `results` feed starts at Round 1 with 4 of 10 matches (so 108 of 114 played matches are present). Why: UNVERIFIED.
- La Liga: 3 matches are in neither feed (Rounds 6, 8 and 14 have 9 matches each in total). Where they are, and why (postponed? moved?), is not shown by the samples.
- La Liga: two matches labelled `Round 23` are on Wed 2026-12-02 (18:00 and 20:30 as UTC), long before the rest of Round 23 (Feb 2027). Round label and date do not follow each other. Reason UNVERIFIED (rescheduled or brought forward are guesses).
- The EPL page was captured at 09:14 UTC on the day of Round 12; 4 of its 10 matches are already in `results` and 6 still in `fixtures`, so one round is split over two feeds.
- A `fixtures` page also carries a `results` feed (played matches), so "fixtures page" does not mean "only upcoming".
- No duplicate match ids in any feed; no match id is in both `fixtures` and `results`; each league shows 20 distinct team ids. No neutral venue marker was found (no venue field was seen at all).
- Quote style of the feed names differs (see above); `AL` holds JSON text with escaped slashes inside a field.

**Number of fixtures in each chosen sample (the `fixtures` feed).** EPL 110, La Liga 120. How I counted, three ways that agree: (1) `grep -o '~AA÷'` over the whole file gives 259 (EPL) and 258 (La Liga); these equal the sum over the four feeds: EPL 19 + 22 + 108 + 110 = 259, La Liga 15 + 16 + 107 + 120 = 258; (2) `str.count('~AA÷')` and `str.count('¬AD÷')` on the text of the `fixtures` feed alone: 110 / 120, both equal; (3) splitting the feed into records and counting records that have an `AA` key: 110 / 120, all ids unique. A throwaway script did the counting; no project code was used or added.

**What the other kind (the JSON data file) is good for.** It is season and stage information, not matches: `data.getTournamentSeasons.requested` has the tournament id, template id, league key, season `2026` to `2027`, `isCurrent: true`, the stage (`id`, `Main`, estimated start and end timestamps), and a `fallbackUpcomingEvents` setting; `other` lists the earlier seasons (EPL 114, La Liga 95) with winners. It can confirm the league, season and stage ids for the page. It cannot give fixtures. Whether the `_hash=lph` value stays valid over time: UNVERIFIED.

**What was NOT verified.**
- Every code check (see above): ruff, mypy, pytest, `samples check`, `uv sync --locked`, `/health`. No pytest counts exist.
- The A06b tests `test_real_samples_replay.py` and the contract kit tests now see real flashscore samples for the first time (before they skipped). I could not run them, so I do not know that they pass with these files.
- That a plain request returns the page; any header need; cookies; whether the page changes by region or time; how long the ids and the `_hash` stay stable.
- The meaning of the status values, `JA`/`JB`, and which side is home.
- The time zone of the page display.

**Decisions and assumptions.**
- The zip is named `build_20.zip`. The prompt said `build_16.zip`, but the project given was `build_19.zip` and the log already counts builds up to 18. A zip named `build_16.zip` would look older than the one you have. Tell me if you want another name.
- The guard is a session fixture in `tests/unit/conftest.py` (a fixture inside a test file would not cover the whole session). If a sample changes, the session ends with an error at the end, not a failed single test.
- The guard watches the `fixtures_*` files and `_notes.md` only, as asked. Samples of other kinds are not watched by this test (the A06b test already snapshots the whole fixtures folder).
- Counting used a throwaway script. No project code reads the feed yet.

**Open problems.** The toolchain checks of builds 16 to 18 and of this build have still never run on the real toolchain. docs/07 still says the A07 row is "NOT built yet"; I was told not to edit it in this step. The open decision from build 17 (rule 3) is still open.

### Build 21, prompt A07 step 2 of 4: Flashscore league configuration

**What changed.** New `src/fanfeed/sources/flashscore/config.py` (frozen dataclasses `FlashscoreLeague` and `FlashscoreFixturesConfig`, the constant `FLASHSCORE_FIXTURES_CONFIG`, the pure function `build_fixtures_url(league_key)` and `UnknownLeagueError`). New `tests/unit/test_flashscore_config.py` (14 tests). This section. No change to A06 to A06b code, the sample tools, the roadmap, CLAUDE.md or any sample. No adapter, reader, mapping or registry entry. No new dependency.

**The configuration, and where each value came from.** Sample kind used: the HTML fixtures page, for both leagues (chosen in A07 step 1).
- League keys: `premier-league` and `la-liga`. Source: the seed rows of `supabase/migrations/20261128120000_create_core_tables.sql` (the Python domain has no league constants; see decisions).
- Base URL `https://www.flashscore.in`: observed in samples (both page URLs in `_notes.md`).
- Path pattern `/football/{country_slug}/{league_slug}/fixtures/`: observed in samples. EPL `england` / `epl`, La Liga `spain` / `laliga` (observed in samples).
- Request URLs: `https://www.flashscore.in/football/england/epl/fixtures/` and `https://www.flashscore.in/football/spain/laliga/fixtures/`. A test compares them with the URLs in `_notes.md`.
- Tournament and stage ids, kept as the source's own ids and not used to build the page URL: EPL `SY30SsKF` / `CfoA8Dmm`, La Liga `QeI1Oeyi` / `dWdJXP6U`. Observed in samples (the JSON data URLs in `_notes.md`, and `ZE`/`ZC` in the pages, step 1).
- Method GET: observed in samples.
- Headers (5): `accept`, `cache-control: no-cache`, `pragma: no-cache`, `priority: u=0, i`, `upgrade-insecure-requests: 1`. Observed in samples: the value is identical in both chosen page requests, and A06 cleaning leaves them unchanged. Left out: `accept-encoding`, `user-agent`, `sec-*` (A06 drops them, impersonation sets them), `accept-language` (differs between the samples, it is the owner's browser setting), `referer` (differs; the La Liga one is a match page of another league, so it is not a rule). UNVERIFIED: that the site needs any of the five (the "Headers that were needed" field in `_notes.md` is empty and nothing was fetched).
- No cookie, set-cookie or authorization exists in the notes for the chosen samples. No header of the two chosen requests looks like a token or session value.

**Real output of checks.** See the report in the reply; the numbers are copied here by hand in the owner's next build. Summary of what ran in the build container: Python 3.13.18, ruff 0.16.9 and mypy 2.3.1 were present; `uv sync --locked` FAILED (no network: DNS error), so the project environment (curl_cffi, selectolax, psycopg, structlog, tenacity, fastapi, pytest-asyncio) was not installed.
- `ruff format .`: ran, 155 files left unchanged. `ruff check .`: All checks passed.
- `mypy` on the new files: the only errors are `structlog` not installed (in A06a files imported by the config). No error in the new files. Full `mypy .`: NOT run.
- `pytest`: the new file and the step 1 test file ran with throwaway stand-ins for structlog and tenacity (outside the project): 18 passed, 0 skipped. A wider run of 11 test files: 308 passed, 32 failed, all failures being async tests that need `pytest-asyncio` (not installed here), not caused by this step. Full `uv run pytest`: NOT run.
- `samples check`, service start and `/health`: NOT run.
- Sample checksums before and after: all four `fixtures_*` files match (`sha256sum -c`: OK), and `_notes.md` was not touched.

**What was NOT verified.** The full rule 4 check line; whether a request with these headers returns the page; whether the site needs any header; whether the URL pattern holds for other seasons or leagues; whether the ids stay stable; that the config works with `ReplayFetcher` or `ResilientFetcher` in a real fetch (nothing was fetched).

**Decisions and assumptions.**
- League keys: the domain has no Python league constants, only the database seed ids `premier-league` and `la-liga`. I used those (no new keys) and the test checks they are in the migration and accepted by the `League` model.
- The headers are limited to values identical in both chosen requests, to avoid copying one owner's browser settings.
- The tournament and stage ids are stored but unused by the URL; they belong to the JSON data kind and later steps may use them. They are public ids.
- `x-fsign` and `x-signature` appear in notes entries for other kinds (match feed) and look like a session or signature value. They were not copied and are out of scope here.
- Zip named `build_16.zip` as this prompt says.

**Open problems.** All toolchain checks of builds 16 to 21 have still not run together on the real toolchain. docs/07 still says A07 is not built (roadmap edit forbidden here).

### A07 step 3: Flashscore raw entry reader (build 22)

**What changed.** New `src/fanfeed/sources/flashscore/fixtures_reader.py`: the pure function `read_raw_fixture_entries(raw: RawResponse) -> RawFixtureEntries`, the frozen dataclasses `RawFixtureEntry` and `RawFixtureEntries`, and a few constants. New `tests/unit/test_flashscore_fixtures_reader.py` (27 test cases). This section. No change to A06 to A06b code, the step 2 configuration, the sample tools, the roadmap, CLAUDE.md or any sample. No adapter, mapping, status or time conversion, registry entry or new dependency.

**What the reader does.** Input: the HTML fixtures page (the sample kind chosen in step 1), as a `RawResponse`. It looks for `cjs.initialFeeds['fixtures']` in the body bytes, then `=`, `{`, `data:` and the opening backtick (spaces and line breaks between them are allowed), and takes the text up to the next backtick. Only the text of that feed is decoded (strict UTF-8), not the page. It splits the feed into records at `~`. A record that starts with `AA÷` is a fixture entry; any other non-empty record is a skipped marker and is only counted; empty records are nothing. No regex is used in the reader (only `find`, `split`, `partition`), so large input cannot blow up.

**The raw fields and where each sits.** Every value is text exactly as in the sample (no trim, no case change, no number or time conversion; `AD` stays text). A field is `KEY÷value` inside a match record; the Python name is the key in lower case. A key missing from a record is None (an empty value stays empty text). If a key repeats in one record the first is kept. All keys below were present, and non-empty, in all 110 EPL and 120 La Liga records (checked by the tests and by a throwaway script).
- `position`: index among the fixture entries in source order (observed: a made-up position, not a sample field).
- `aa` (`AA`) match id: observed in samples.
- `ad` (`AD`) kickoff, 10 digits as text; `ade` (`ADE`) same value in every record: observed in samples. That `AD` is a Unix timestamp in seconds: inferred, UNVERIFIED, not converted.
- `ab` (`AB`), `ac` (`AC`), `cr` (`CR`) status code, the same value in every record: observed in samples. Only `1` appears in this feed; its meaning is UNVERIFIED and not mapped.
- `er` (`ER`) round label, for example `Round 12`: observed in samples.
- Home: `ae`, `fh`, `cx` (`AE`, `FH`, `CX`) name; `px` team id; `wm` 3-letter code; `wu` url slug; `ja` (`JA`) a further id, meaning UNVERIFIED. Away: `af`, `fk` (`AF`, `FK`) name; `py` team id; `wn` code; `wv` slug; `jb` (`JB`) a further id, meaning UNVERIFIED. The keys are observed in samples; that the first group is "home" is inferred from the order, UNVERIFIED.
- Not kept (in the samples, not needed for fixtures, meaning UNVERIFIED): `AL`, `BGS`, `MW`, `QQ`, `HMC`, `RW`, `BW`, `BX`, `AX`, `AW`, `GRA`, `GRB`, `OA`, `OB`, `WL`. The league header record `ZA÷` (league label, tournament and stage ids) is counted as a skipped marker and its values are not kept.

**Markers.** Observed in samples: each `fixtures` feed has exactly two non-fixture records, `SA÷1` and the league header `ZA÷...`, so `skipped_markers` is 2 for both pages. The round label is a field of each match record (`ER`), not a separate record, so there are no round-title records in these samples. The feed ends with `~` (La Liga) or `~~` (EPL); the empty records that this gives are not counted.

**When it raises.** `SourceFormatError` through `changed_format` (source and a short description, never the body) only when the structure is not recognised: no feed marker, no data start, no data end, data that is not valid UTF-8, or data with no `KEY÷value` field at all. The error is raised `from None` so no exception chain carries the bytes. A feed with markers and zero fixture entries is a valid empty result (the adapter step decides what that means). Single broken entries, truncation and partial results are NOT handled here (A07b): a record with `AA÷` but no other key still gives an entry with None values.

**Real output of checks.** The build container had Python 3.12.3 only (the project needs 3.13), no `uv` network access, no internet, and NO ruff, mypy, pytest, pydantic or structlog installed. So these are all NOT run: `uv sync --locked`, `ruff check`, `ruff format --check`, `ruff format .`, `mypy`, the real `pytest` (no official passed or skipped counts exist), `samples check`, the service start and `/health`. What did run:
- `python3 -m py_compile` on both new files: OK.
- The 27 new test functions, run with a throwaway harness outside the project (a tiny stand-in for `pytest` plus the real project modules loaded by path, with `parsing.py` reduced to its real `safe_description` and `changed_format` source): 27 passed, 0 failed, 0 skipped, including both real samples of both leagues and the `ReplayFetcher` test. This is NOT the real pytest.
- Three deliberate breaks of the reader (count empty records as markers; last key wins; strip values) were each caught by the tests (7, 1 and 1 failures); the reader was then restored byte for byte.
- No line is over 100 characters in the new files. That is not `ruff format --check`: I wrote in ruff style by hand and could not run the formatter.
- Real sample counts from the tests: EPL 110 entries and 2 markers, La Liga 120 entries and 2 markers, equal to the independent `str.count('~AA÷')` and `¬AD÷` counts of the feed and to the step 1 counts.
- Sample checksums before and after: `md5sum -c` OK for all four `fixtures_*` files and `_notes.md`; the SHA-256 values equal those recorded in the build 20 section above. No sample was edited.

**What was NOT verified.** The full rule 4 check line, every part. That the new test file passes under real pytest, mypy strict and ruff (the `# type: ignore[misc]` comments copy the style of `test_parse_contract.py`). That the reader works on a live page: nothing was fetched, and a live page may differ (quote style of the feed name, other seasons, a live or finished state). That `AD` is a Unix timestamp; the meaning of the status code, `JA`, `JB`, and which side is home. Whether all other earlier tests still pass: none were run in this environment, and no earlier file was changed.

**Decisions and assumptions.**
- Only the `fixtures` feed is read, not `results` or the two `summary-*` feeds (step 1 chose the `fixtures` feed). The single-quote form of the name is what is looked for, as observed; a double-quoted `"fixtures"` would raise the format error (a loud failure, not a guess).
- The first backtick after the opening one ends the data. Neither sample has a backtick or escape of one inside the data. Values keep their JS escapes as they are (for example `\\/` in `AL`, which is not kept anyway).
- Entries hold only the 20 listed keys; other keys are ignored. Everything is `str | None` except `aa` (always present, since it is what makes a record an entry) and `position`.
- A repeated key keeps the first value; neither sample has one. This is a choice, covered by a made-up test.
- Records that are not entries are counted without looking at them, so a garbage record counts as one skipped marker; telling markers from garbage is A07b.
- The result has no `source`, `fetched_at` or body hash: the adapter step builds the `ParseResult` from the response.
- The reader takes no fetcher, so the "never touches the network" test holds a fetcher that fails if called, shows it was not called, and also makes any socket use fail while the reader runs.
- Zip named `build_16.zip` as the prompt says.

**Open problems.** The toolchain checks of builds 16 to 22 have still not run together on the real toolchain. docs/07 still says A07 is not built (roadmap edit forbidden in this step). The open owner decision from build 17 (rule 3) is unchanged.

## Owner steps for next build
One step, in Command Prompt: extract `build_16.zip` over the project folder, then in the project folder run the full check line, then push to GitHub:
`uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest && uv run python -m fanfeed.tools.samples check`
If `ruff format --check` fails, run `uv run ruff format .` and run the whole line again.
