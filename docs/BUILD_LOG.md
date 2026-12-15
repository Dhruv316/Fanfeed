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

### A07 step 4: reader tests on all samples and roadmap (build 23)

**What changed.** `tests/unit/test_flashscore_fixtures_reader.py` got 7 more test cases (34 in all; nothing earlier was changed, weakened or deleted): a check that the chosen samples are every `fixtures_*.html` page in the folder and cover both leagues; the reader checked against entries read by hand (one case per league, 5 EPL entries and 4 La Liga entries); a check of the hand-read positions with a plain `count`; and the "never touches the network" check on the real page of each league. `docs/07_ROADMAP_AND_BUILD_PLAN.md`: the A07 row lost the old "NOT built yet" note (its title and "done when" text were already the wanted ones). The rows A07a, A07b and A07c, the Part A list of inserted steps and A08 "needs A07c" were already in the file from an earlier build and already match this prompt, so nothing else was changed there. This section, "A07 summary" and new owner steps in docs/BUILD_LOG.md. No change under `src/`: the new tests found no bug. No sample, no CLAUDE.md, no other doc and no dependency was touched.

**The entry count check on every chosen sample.** Step 3 already compared the reader's count with independent counts (`str.count("~AA÷")`, `str.count("¬AD÷")` and a regular expression) for both chosen pages: EPL 110, La Liga 120. I did not duplicate it. The new test `test_the_chosen_samples_are_every_fixtures_page_of_both_leagues` closes the gap "no chosen sample left out": it checks that both leagues are in the list and that the set of `fixtures_*.html` files in the folder equals the chosen files (the `.json` files hold no match, as step 1 showed, so they are not chosen).

**Hand-checked entries (read by eye from the raw text, then written into the test).** All 20 fields of each entry are checked. In every case the whole feed is on line 922 of the page (the marker `cjs.initialFeeds['fixtures']` is on line 921). "Entry N" counts the match records of that feed from 0; "offset" is the character offset of `AA÷` after the opening backtick.
- EPL, `fixtures_na_20261129-091451.html`: entry 0 (first), offset 261, `U5EV20Ls`, Everton v Liverpool, Round 12, `AD` 1795953600. Entry 1, offset 1488, `6TzEpJ5D`, Brighton v Newcastle (away slug `newcastle-utd`), `AD` 1795961100. Entry 55 (middle), offset 42896, `GEQx986L`, Crystal Palace v Arsenal, Round 17, `AD` 1798398000. Entry 108, offset 71629, `biuwrlLl`, Newcastle v Brighton, Round 23. Entry 109 (last), offset 72177, `Y7dcVAyq`, Chelsea v Nottingham, Round 23, `AD` 1801330200.
- La Liga, `fixtures_na_20261130-202219.html`: entry 0 (first), offset 259, `SYXHE5ln`, Real Sociedad v Real Madrid, Round 23, `AD` 1796234400. Entry 1, offset 1501, `4v9a9AC6`, Barcelona v Atl. Madrid, `AD` 1796243400. Entry 60 (middle), offset 34136, `pGggprMt`, Rayo Vallecano v Sevilla, Round 20, `AD` 1800201600. Entry 119 (last), offset 58509, `GWTmfgPh`, Real Sociedad v Elche, Round 26, `AD` 1803830400.
- Each expected value (ids, codes, slugs, `JA`, `JB`) is written in the test, with a comment naming the file and the position. A second test finds each match id in the sample text and counts the `~AA÷` records before it, so the position does not rest on the reader.

**Real output of checks.** See the report in the reply. In this build container: Python 3.13.18, ruff 0.16.9, mypy 2.3.1 and pytest were installed outside the project; there was no internet, so `uv sync --locked` FAILED (DNS error, `pycparser` could not be downloaded) and the project environment (structlog, tenacity, curl_cffi, selectolax, psycopg, fastapi, pytest-asyncio) was NOT installed.
- `ruff format .` (installed ruff, not `uv run`): 157 files left unchanged. `ruff check .`: All checks passed. `ruff format --check .`: 157 files already formatted.
- `mypy` on `src/fanfeed/sources/flashscore` and the reader test file: Success, no issues in 4 source files. Full `mypy .`: NOT run to a clean result (91 errors, all from the missing packages, such as `structlog` and `psycopg`).
- `pytest`: with throwaway stand-ins for structlog and pytest-asyncio kept outside the project, the reader, configuration and unchanged-samples test files ran: 52 passed, 0 skipped. All of `tests/`, with collection errors allowed: 1100 passed, 3 skipped, 1 failed, 50 errors. The errors and the one failure come from the missing packages and my stand-ins (for example `psycopg`, `fastapi`, the sample tools tests), not from this step. This is NOT the real `uv run pytest`: no official passed or skipped counts exist.
- Two deliberate breaks of the reader (`jb` read from `JA`; leading zeros stripped from `AD`) were caught by the new and old tests (3 and 2 failures); the reader was restored byte for byte.
- `python -m fanfeed.tools.samples check`, run with the stand-ins: "No rule violations". The real `uv run` version: NOT run.
- Service start and `/health`: NOT run (fastapi, uvicorn and psycopg are not installed).
- Sample checksums before and after (`sha256sum -c`): all four `fixtures_*` files OK, same values as in the build 20 section; `_notes.md` was not touched.

**What was NOT verified.** The full rule 4 check line as `uv run` on the locked environment; whether ruff 0.16.9 and mypy 2.3.1 here equal the locked versions; the real pytest counts; `/health`; that the reader works on a live page (nothing was fetched); that `AD` is a Unix timestamp, what `AB` value `1` means, what `JA` and `JB` mean, and which side is home.

**Decisions and assumptions.**
- The "entry count equals an independent count" test was extended by a folder-coverage test, not duplicated.
- Five EPL and four La Liga entries were checked: the first two, the middle, and the last (EPL also the second to last), to include both ends of each sample.
- The expected `AD`/`ADE`, `AB`/`AC`/`CR` and name keys that always agree in the samples are written once per entry in the test (a helper), after reading each key in the sample.
- Roadmap: only the A07 row needed an edit; the rest already matched the prompt.
- The zip is named `build_16.zip` as the prompt says.

**Open problems.** The toolchain checks of builds 16 to 23 have still not run together on the real locked toolchain (no network here). The open owner decision from build 17 (rule 3) is unchanged.

### A07 summary

**What A07 built (steps 1 to 4).**
1. Sample study ("What the fixtures samples show") and the unchanged-samples test with a session guard.
2. Flashscore league configuration (`config.py`): page URLs, headers, league and stage ids, `build_fixtures_url`.
3. Raw entry reader (`fixtures_reader.py`): the `fixtures` feed of the HTML page to `RawFixtureEntry` values, text as in the sample, markers counted.
4. Reader tests on every chosen sample of both leagues with hand-checked entries, and the roadmap rewrite.

**What the samples showed (five lines).**
- Chosen kind: the HTML fixtures page for both leagues (the JSON data file has no matches); the feed named `fixtures` (110 EPL, 120 La Liga entries).
- Fields: `AA` id, `AD` kickoff, `AB`/`AC`/`CR` status, `ER` round, home `AE`/`PX`/`WM`/`WU`, away `AF`/`PY`/`WN`/`WV`, inside text records (`~`, `¬`, `÷`).
- Time: `AD` is a 10-digit number, read as a Unix timestamp in seconds (UNVERIFIED); no zone is named on the page.
- Status: only `1` in `fixtures` and only `3` in `results`; no live, postponed or cancelled value seen.
- Odd: the feed is a window, not the season; 3 La Liga matches are in neither feed; two La Liga "Round 23" matches are on 2026-12-02; the `fixtures` page also carries a `results` feed.

**Everything still UNVERIFIED.**
- The full check line on the real locked toolchain (builds 16 to 23), `/health`, and the real pytest counts.
- That a plain request (fewer headers) returns the page; whether any header, cookie or region matters; how long ids stay stable.
- That `AD` is a true Unix timestamp and the display zone of the page.
- The meaning of status `1` (and `3`), of `JA` and `JB`, and that the first team group is home.
- That a live page keeps the `cjs.initialFeeds['fixtures']` single-quote form, and has no backtick inside the data.
- How live, finished, postponed or cancelled matches look in the `fixtures` feed.

**Open questions for A07a.**
- Which status codes may A07a map, given only `1` was seen? (Proposed: `1` to "scheduled", every other value an explicit "unknown" result, not a guess.)
- Is `AD` read as UTC seconds? Nothing in the samples contradicts it, but nothing confirms it. Can the owner confirm one match kickoff against the live page?
- Fixtures page versus `results` feed: should A07a also read `results`, or only the `fixtures` feed?
- The two La Liga "Round 23" matches on 2026-12-02: keep them as given?
- Is the home side the first group? Can the owner confirm with one match page?

### A07a part 1: status table

**What changed.** New `src/fanfeed/sources/flashscore/status_mapping.py`: the table `FIXTURE_STATUS_TABLE` (the one place), the list `SEEN_BUT_UNMAPPED_RAW_STATUSES`, the frozen dataclass `MappedStatus` (`status`, `raw_status`, `is_known`) and the pure function `map_raw_status(raw_status: str | None) -> MappedStatus`. New `tests/unit/test_flashscore_status_mapping.py` (32 test cases, 2 of them read this file). This section and the owner step at the end. No change to the reader, the configuration, the records, the enums, any sample, any foundation file, CLAUDE.md or the roadmap. No new dependency. No change to A06 to A07 behavior.

**The status table, with evidence.** Raw values read from the real samples of both leagues. The reader (`read_raw_fixture_entries`) reads the `fixtures` feed only; the other feeds were counted by plain string methods (by a throwaway script and by the tests). "Entry" is the position among the match records of that feed, from 0. In every record `AB`, `AC` and `CR` carry the same value. No other value occurs in any feed of either page. The two `.json` samples hold no match, so no status.

| Raw value | Mapped to | Seen in (sample file, feed, count) | Example (feed, entry, match id) |
|---|---|---|---|
| `1` | `MatchStatus.NOT_STARTED` (meaning inferred, UNVERIFIED) | EPL `fixtures_na_20261129-091451.html`: `fixtures` 110 (read by the reader), `summary-fixtures` 22. La Liga `fixtures_na_20261130-202219.html`: `fixtures` 120 (read by the reader), `summary-fixtures` 16 | EPL `fixtures` entry 0 `U5EV20Ls` (Everton v Liverpool, Round 12) and entry 109 `Y7dcVAyq`; La Liga `fixtures` entry 0 `SYXHE5ln` (Real Sociedad v Real Madrid, Round 23) and entry 119 `GWTmfgPh` |
| `3` | not mapped: unknown on purpose | EPL page: `results` 108, `summary-results` 19. La Liga page: `results` 107, `summary-results` 15. Never in a `fixtures` feed | EPL `results` entry 0 `rTKoaIK6` (Ipswich v Aston Villa, Round 12) and entry 107 `ILLvry8r`; La Liga `results` entry 0 `lfJ3IJEt` (Real Sociedad v Sevilla, Round 14) and entry 106 `Au6uQzs2` |

**Seen by the reader (what A07a part 2 will get).** Distinct raw status values of the reader's entries: only `1`. EPL 110 of 110, La Liga 120 of 120. So in the real samples every reader entry maps to `NOT_STARTED` and nothing is unknown.

**Distinct raw values seen and deliberately left unknown: `3`.** Why: (1) it is not in the `fixtures` feed, the only feed the reader reads and the one step 1 chose, so no reader entry carries it; (2) the only hint for "finished" is that it sits in the `results` feed, which is a guess from a feed name, not a statement by the page; (3) a `3` inside the `fixtures` feed would be surprising (a finished match in the upcoming list), and silently calling it FINISHED could hide a page change. If the owner wants `3` mapped to `FINISHED` (for example when A07 reads `results` too), it is one table row plus one test.

**Not mapped, because never seen:** live, half time, postponed, cancelled, abandoned. No code for them appears in the samples. They stay unknown until a sample shows them (A10 live samples).

**How an unknown status is expressed.** The A06b `FixtureRecord.status` is a required `MatchStatus`, and `MatchStatus` has no "unknown" member (`not_started`, `live`, `half_time`, `finished`, `postponed`, `cancelled`, `abandoned`). The record model therefore CANNOT express "unknown". I did not add a member (that is a foundation file) and did not guess. `map_raw_status` returns `status=None` with the raw text, and the caller must decide. Options for A07a part 2 and A07b: (a) skip the entry (but the contract says a parser never returns half of a response, so this would be a loud error, `SourceFormatError`, for the whole page), (b) add an explicit unknown member to `MatchStatus`. This is a decision for the owner, see "Open problems". Note: the A06b section named in the prompt is not in this project's BUILD_LOG.md (the file has no A06b section); the rules above are read from `records.py` and `enums.py`.

**Behavior of `map_raw_status`, as tested.** The value must be exactly a key: `01`, ` 1`, `1 `, `LIVE`, `1.0` and a non-ASCII digit are all unknown (nothing is trimmed or lower-cased). `raw_status` is the text exactly as given (including spaces); it is None when there is no text to keep (None, empty or blank), because `FixtureRecord.raw_status` is `NonEmptyStr`. It never raises and does not change the table (a read-only `MappingProxyType`).

**Tests (32 cases).** Offline. One test for the mapped value `1` with a made up entry, and a guard test that fails if a row is added without a test. Ten unknown values and four "no usable text" values (made up, labeled, plus the seen `3`), plus odd input (`\x00`, 10,000 characters, separators). Per league (both samples): every reader entry's status is mapped or listed unknown; all entries map to `NOT_STARTED` with raw `1`; `AB`, `AC` and `CR` agree; every status in all four feeds of the page is mapped or listed (the test lists `3` explicitly); the per-value counts equal the numbers in the table above (132 and 127 for EPL, 136 and 122 for La Liga, counting the `summary-*` subsets). Two tests read this section: the values in the table's first column must equal the values read from the samples, and must equal the table keys plus the unmapped list, so table, code and samples cannot drift. A last test compares the hashes of the real samples before and after reading them. Tests that need a sample skip with a reason when it is absent.

**Real output of checks.** I could run code but NOT the project toolchain, and I had no internet. The container has Python 3.12.3 only (the project needs 3.13); `uv sync --locked` FAILED (DNS error while downloading Python 3.13.14); ruff, mypy, pytest, pydantic and structlog are not installed. So these are all NOT run: `uv sync --locked`, `ruff check .`, `ruff format .`, `ruff format --check .`, `mypy .`, `pytest` (no official passed or skipped counts exist), `python -m fanfeed.tools.samples check`, the service start and `/health`. What I did run: `python3 -m py_compile` on both new files (OK); a check that no line is over 100 characters (none); the new test file under a throwaway harness outside the project (stand-ins for pytest and for the pydantic and structlog imports, the real `enums.py`, `fixtures_reader.py` and `status_mapping.py` loaded by path): before this section existed, 30 passed and exactly the 2 documentation tests failed (no section yet); after, see the final report for the number. This is NOT the real pytest. I wrote the new files in ruff style by hand and could not run the formatter, so `ruff format --check` may still need `uv run ruff format .`.
Sample checksums (SHA-256) before and after, `sha256sum -c`: all four `fixtures_*` files and `_notes.md` OK, equal to the build 20 values (`4bd8a987...5076`, `08a2adca...aeee`, `a5da13d2...fc74`, `c1bd6426...76ce`, `b26ce948...10db`). No sample was edited, and nothing was added under `tests/fixtures`.

**What was NOT verified.** The full rule 4 check line on the real locked toolchain, ruff formatting, mypy strict on the new files (the `# type: ignore[index]` and `[misc]` comments are from memory of the style in the reader tests; an unused ignore would be an error under strict), the real pytest counts, `/health`. What `1` and `3` mean (inferred from the feed name only). That a live page uses the same codes. That any live, half time, postponed or cancelled code exists or looks different. Whether a `3` can appear in a `fixtures` feed.

**Decisions and assumptions.**
- Only `1` is mapped, to `NOT_STARTED`. The proposal of the A07 summary ("`1` to scheduled, every other value unknown") is followed; `scheduled` does not exist, `NOT_STARTED` is the matching member.
- `3` is seen but unmapped, with the reasons above. This goes slightly beyond "map what you saw": the value was seen, but not by the reader.
- The unknown result is `status=None`, not an invented member and not an exception, so the caller (A07a part 2/A07b) chooses the policy.
- Input is `entry.ab`; `AC` and `CR` equal it in all samples and are not used.
- The documentation test reads the first column of the one table above; keep that table's first column to raw values in backticks.
- Zip named `build_17_1.zip` as the prompt says.

**Open problems.**
- Owner decision (blocks A07a part 2): what happens to an entry with an unknown status, given `FixtureRecord.status` cannot hold "unknown" (skip the whole page loudly, or add an unknown member to `MatchStatus`)?
- Should `3` be mapped to `FINISHED` (only needed if `results` is ever read)?
- The toolchain checks of builds 16 to 23 and of this build have still not run together on the real locked toolchain.

### A07a part 2.1: kickoff time format, time-zone evidence and core conversion (build_17_2_1)

**What changed.** New `src/fanfeed/sources/flashscore/kickoff.py` (the one function `kickoff_to_utc(raw_kickoff: str) -> datetime`) and new `tests/unit/test_flashscore_kickoff.py` (24 test cases in a stand-in run, see below). This section and the owner step at the end. No change to the reader, the status mapping, the configuration, any sample, any foundation file, CLAUDE.md, the roadmap or the dependencies. No change to A06 to A07 behavior.

**Real output of checks.** I had no internet and no `uv` network access (`uv sync --locked` fails with a DNS error), Python here is 3.12.3, and ruff, mypy, pytest, pydantic and structlog are NOT installed. So these are all NOT run: `uv sync --locked`, `ruff check`, `ruff format .`, `ruff format --check`, `mypy`, the real `pytest` (no official passed or skipped counts exist), `samples check`, the service start and `/health`. What did run: `python3 -m py_compile` on both new files (OK); the 24 test cases of the new file in a throwaway stand-in for pytest outside the project, with `pydantic`-based modules replaced by small stand-ins and the real `config.py`, `fixtures_reader.py` and `kickoff.py` loaded by path: 24 passed, 0 failed, 0 skipped (NOT the real pytest); a check that no line of the new files is over 100 characters (not the same as `ruff format --check`; the code was written in ruff style by hand). Sample checksums (SHA-256) of every file in `tests/fixtures/flashscore/` before and after: identical (`diff` shows no difference).

#### Kickoff time format and time-zone evidence

**Format.** `AD` (raw entry field `ad`) is 10 ASCII digits: seconds since 1970-01-01 00:00:00 UTC (a Unix epoch). A Unix epoch has no zone of its own, so no local-time conversion and no `zoneinfo` is needed. The proof that it is a true UTC epoch and not "local time written as an epoch" is the page's own clock values, which I compared with the capture time that `_notes.md` records (UTC):
- `tudate = <value>;` in the page script. EPL page `fixtures_na_20261129-091451.html`: `tudate = 1795910400`, which is 2026-11-29 00:00:00 UTC (the capture day, captured 09:14:51 UTC). La Liga page `fixtures_na_20261130-202219.html`: `tudate = 1795996800`, which is 2026-11-30 00:00:00 UTC (captured 20:22:19 UTC). If the page used a local zone such as IST (+5:30), midnight would not be a multiple of 86400.
- The first `"from":<value>` in the page data (a server clock). EPL: 1795943505 = 2026-11-29 09:11:45 UTC, 186 s before the capture. La Liga: 1796070141 = 2026-11-30 20:22:21 UTC, 2 s after the capture time of the page. Both agree with the capture time in UTC, so the server's epoch values are UTC.
- All kickoffs of the `fixtures` feed are after the capture time and all kickoffs of the `results` feed are before it (EPL 110 and 108, La Liga 120 and 107 entries). The EPL boundary is the sharpest: the first fixture is 12:00 UTC on a capture at 09:14 UTC; a +5:30 shift would put it at 06:30, before the capture, which the samples contradict.
- Nothing in either page names a zone (no `timezone`, `gmt`, `offset` or `utc` setting found in the data; the `toUTCString` hit is a cookie helper).

**Entries worked out (raw value, read by hand with the A07 reader's field `ad`; UTC from `date -u -d @value`, and for the first, from `tudate` + 43200 s):**
- EPL `fixtures_na_20261129-091451.html`, entry 0, `U5EV20Ls` (Everton v Liverpool, Round 12): `AD÷1795953600` = 2026-11-29 12:00:00 UTC (tudate 1795910400 + 43200).
- EPL, entry 1, `6TzEpJ5D` (Brighton v Newcastle): `1795961100` = 2026-11-29 14:05:00 UTC (tudate + 50700).
- EPL, entry 109, `Y7dcVAyq` (Chelsea v Nottingham, Round 23): `1801330200` = 2027-01-30 17:30:00 UTC.
- La Liga `fixtures_na_20261130-202219.html`, entry 0, `SYXHE5ln` (Real Sociedad v Real Madrid, Round 23): `1796234400` = 2026-12-02 18:00:00 UTC (tudate 1795996800 + 237600).
- La Liga, entry 1, `4v9a9AC6` (Barcelona v Atl. Madrid): `1796243400` = 2026-12-02 20:30:00 UTC (tudate + 246600).
- La Liga, entry 119, `GWTmfgPh` (Real Sociedad v Elche, Round 26): `1803830400` = 2027-02-28 16:00:00 UTC.

**What the evidence does NOT prove.** It proves the page's clock values are UTC epochs. It does not prove, by a statement of the page, that `AD` itself is in the same epoch; that is shown only indirectly (the feed boundary at the capture time, EPL sharp, La Liga weak because its nearest fixture is two days after the capture). The hours of the kickoffs (for example La Liga 16:00 UTC in 89 of 120 fixtures) look like plausible local times for Spain in winter (UTC+1), which is consistent, not proof. No fixture in the samples lies in a daylight saving period, so a summer behavior is UNVERIFIED (and not needed for an epoch). The time shown on screen for the `.in` site: UNVERIFIED, nothing was rendered.

**The `zoneinfo` check.** Because the source gives an epoch, the conversion does not use `zoneinfo`. For the record: on this host (Linux) `zoneinfo.ZoneInfo("Europe/London")` and `("Asia/Kolkata")` load (TZPATH `/usr/share/zoneinfo`). Windows has no system time-zone data and the project has no `tzdata` dependency: not checked there and not needed now. If a later build needs a zone, that question comes back then.

**The conversion.** `kickoff_to_utc(raw_kickoff)`: exactly 10 ASCII digits are required; the value is read as seconds and returned as `datetime.fromtimestamp(value, UTC)`. The result is always aware with offset zero. A value of another form (empty, letters, 9 or 11 digits, spaces, non-ASCII digits) raises a plain `ValueError`: it never guesses and never returns a wrong value. This is a placeholder: the typed errors and the handling of missing (None), empty and unparseable values come in the next build. Passing None gives a Python `TypeError` for now.

**What was NOT verified.** The full rule 4 check line (every part), the real pytest counts, `/health`. That the tests pass under real ruff, mypy strict and pytest (the stand-in run is not the same). Anything about a live page. That the displayed kickoff on the site equals `AD` in UTC. Behavior in a daylight-saving period (no sample covers it).

**Decisions and assumptions.**
- The conversion needs no zone: epoch seconds are UTC. This follows from the evidence above; if the owner sees the site show times that differ from the UTC values, tell me.
- Only 10 digits are accepted (what all 230 entries show). Longer values (for example milliseconds) are refused, not guessed.
- Plain `ValueError` is used for now so that nothing is silently wrong; it will be replaced by the typed errors of the next build.
- The tests compare the documented evidence (`tudate`, `from`) with the samples, and check that every real fixture is after its capture time.
- Zip named `build_17_2_1.zip` as the prompt says.

**Open problems.**
- The toolchain checks of builds 16 to 23, of A07a part 1 and of this build have still not run together on the real locked toolchain.
- Still open from A07a part 1: what happens to an entry with an unknown status (`FixtureRecord.status` cannot hold "unknown"), and whether `3` is mapped to `FINISHED`.
- docs/BUILD_LOG.md is the only doc changed here; the roadmap still shows A07a part 2 as not done.

### A07a part 2.2: typed errors and edge cases for the kickoff conversion (build_17_2_2)

**What changed.** `src/fanfeed/sources/flashscore/kickoff.py` hardened (same function name and result for every valid value) and new `tests/unit/test_flashscore_kickoff_hardening.py` (144 test cases in the stand-in run). This section and the owner step. No change to the reader, the status mapping, the configuration, any sample, `tests/unit/test_flashscore_kickoff.py` (unchanged, still passes), any foundation file, CLAUDE.md, the roadmap or the dependencies. No change to A06 to A07 behavior. No bug found in the earlier code.

**Real output of checks.** Same situation as the last builds: no internet, `uv sync --locked` fails with a DNS error (it wants to download Python 3.13), Python here is 3.12.3, and ruff, mypy, pytest, pydantic and structlog are NOT installed. NOT run: `uv sync --locked`, `ruff check`, `ruff format .`, `ruff format --check`, `mypy`, the real `pytest` (so there are no official passed or skipped counts), `samples check`, the service start and `/health`. What did run: `python3 -m py_compile` on both files (OK); a throwaway stand-in runner outside the project (real project modules loaded by path, tiny stand-ins for `pytest` and for the pydantic-based `records` module): `test_flashscore_kickoff.py` plus the new file, 168 passed, 0 failed, 0 skipped; `test_flashscore_fixtures_reader.py`, 34 passed, 0 failed, 0 skipped. This is NOT the real pytest. The status mapping and configuration tests could not be loaded without pydantic: NOT run (their code is unchanged). Four deliberate breaks of `kickoff.py` were each caught (naive result: 82 failures; `>` instead of `>=` at the ceiling: 2; negative check removed: 4; result shifted by one hour: 45) and the file was then restored byte for byte. No line of the new or changed files is over 100 characters; I wrote in ruff style by hand and could not run the formatter, so the format check is NOT run. Sample checksums (SHA-256) of every file in `tests/fixtures/flashscore/` before (original zip) and after: identical.

#### Error rules (single value only)

`kickoff_to_utc(raw_kickoff: str | None)` raises `KickoffValueError` and returns nothing, for each of these. The message always says what was wrong and what is expected (10 ASCII digits); `error.reason` holds the short name.
- `missing`: the value is None (the reader gives None for an absent `AD` key).
- `empty`: empty text or only whitespace (including a non-breaking space).
- `wrong_type`: not text (int, float, bytes, bool, list). Never converted.
- `negative`: text that starts with `-`.
- `not_10_digits`: any other text that is not exactly 10 ASCII digits (letters, 9 or 11 or 13 digits, spaces or a newline around the value, a decimal point, an exponent, a plus sign, non-ASCII digits, ISO text). Nothing is trimmed or guessed.
- `out_of_range`: 10 digits but at or after 2100-01-01 00:00:00 UTC (4102444800). This is my ASSUMPTION, not from the samples (they span 2026 to 2027): a kickoff of 2100 or later is a data fault, not a fixture. The value is shown in the message (at most 30 characters of any bad text are shown).
Error type: `KickoffValueError`, a new small class in `kickoff.py` that is BOTH a `SourceFormatError` (the existing type that fits: the source's data is not in the expected form; source is always `flashscore`) and a `ValueError`. The second base is the reason it is new: the build_17_2_1 test `test_made_up_values_in_another_form_are_not_guessed` expects a `ValueError` whose message contains `10 ASCII digits`, and I must not weaken it, so it passes unchanged. `domain/errors.py` is not changed. The error survives `pickle` and `copy` (tested).
"Parses but cannot be a real date": with exactly 10 digits every value is a valid calendar date (the largest, 9999999999, is year 2286), so the only way to be unreal is the ceiling above. I did not add an unreachable `except` branch. The conversion now uses `1970-01-01 UTC + timedelta(seconds)` instead of `datetime.fromtimestamp`, so it does not depend on the platform clock functions (same results; the earlier tests pass).

#### Ambiguous and missing hour rule

The source gives a UTC epoch (see the evidence in the A07a part 2.1 section), not a local time. So the conversion never reads a local time, and the missing hour of spring and the repeated hour of autumn cannot occur in it. The rule for every place in the code: a kickoff is converted only from the epoch, and no local-time conversion exists. If a later source gives a local time without an offset, that build must decide the rule again (and would need a time-zone database; Windows has none and the project has no `tzdata`); until then a local wall time is never guessed. The tests prove what can be proved: at the UTC instants where the clocks of Europe change (the last Sunday of March and of October at 01:00 UTC: 2026-03-29, 2026-10-25, 2027-03-28, 2027-10-31, each checked to be a Sunday and the last of its month), the second before, the instant and the second after are one second apart, and the hours before and after are exactly one hour apart: no gap, no repeat. That England and Spain change at those instants is general knowledge, UNVERIFIED in the samples (no sample is in a clock-change period); the assertions do not depend on it. Both leagues are covered by the same instants for that reason.

#### Edge-case results (all values MADE UP, expected values worked out by hand and checked with `date -u -d`)

- Midnight 2026-12-02 00:00:00 UTC = 1796169600 (La Liga `tudate` 1795996800 + 2 x 86400); the minute before, the second before, the second after and the minute after convert to 23:59:00, 23:59:59, 00:00:01 and 00:01:00. Passed.
- UTC day versus another day: 23:30 UTC on 1 December stays 1 December and 00:30 UTC on 2 December stays 2 December; a viewer at a made-up fixed offset of one hour would see another day, but the function never applies an offset. Passed.
- First second (1796169600) and last second (1796255999) of a day, then the next day. Passed.
- Leap day: 2028-02-28 23:59:59 to 2028-02-29 00:00:00, noon, 23:59:59 and 2028-03-01; and 2027 (no leap day) goes from 28 February straight to 1 March. Passed.
- 2026-12-31 23:59:59 to 2027-01-01 00:00:00, and 2027-12-31 to 2028-01-01. Passed.
- Last accepted value 4102444799 (2099-12-31 23:59:59) and first refused 4102444800. Passed.
- Every made-up pair is also checked with `calendar.timegm` (not the code under test), and no converted value is ever naive (offset zero, `tzinfo is UTC`).
- The real samples are not changed by the tests (hash comparison); the test skips with a reason when no real page is present.

**What was NOT verified.** Everything listed under "Real output of checks" as NOT run (the whole rule 4 line, real pytest counts, `/health`). That the tests pass under real ruff, mypy strict and pytest (the stand-in is not the same; one `Any` use in tests and the `Literal` alias are the parts most likely to need a look under mypy). Behavior in a real daylight-saving period of the live site. That the date shown on the site equals `AD` in UTC. That the 2100 ceiling is right for every future use.

**Decisions and assumptions.**
- One error class for all single-value problems, with a `reason` field, so callers and tests can tell them apart without reading the text.
- Nothing is trimmed: a value with a space around it is refused, not repaired.
- The 2100 ceiling is an assumption (see above). The floor is NOT tightened: `0000000000` (1970) is still accepted because the build_17_2_1 test `test_made_up_epoch_zero_is_utc_midnight_of_1970` requires it. A real kickoff in 1970 is not plausible; the owner can decide later whether to refuse it and change that earlier made-up test.
- Wrong types are refused rather than converted, because the reader always gives text.
- Zip named `build_17_2_2.zip` as the prompt says.

**Open problems.**
- The toolchain checks of builds 16 to 23, of A07a part 1, part 2.1 and this build have still not run together on the real locked toolchain.
- Still open from A07a part 1: what happens to an entry with an unknown status, and whether `3` is mapped to `FINISHED`.
- Whether the floor should be tightened (see decisions).
- docs/BUILD_LOG.md is the only doc changed; the roadmap still shows A07a part 2 as not done.

### A07a part 2.3: kickoff invariants over every real sample, closing checks, A07a-2 summary (build_17_2_3)

**What changed.** New `tests/unit/test_flashscore_kickoff_invariants.py` (46 test cases in the stand-in run). This section and the owner step. No change under `src/`: the invariants found no bug, so there is no fix and no regression test. No change to the status mapping, the reader, the configuration, any earlier test, any sample, any foundation file, CLAUDE.md, the roadmap or the dependencies.

**Real output of checks.** No internet, no ruff, no mypy, no pytest in this build container (Python 3.12.3; the project needs 3.13; `uv sync --locked` fails with a DNS error). NOT run: `uv sync --locked`, `ruff check`, `ruff format .`, `ruff format --check`, `mypy`, the real `pytest` (so there are no official passed or skipped counts), `samples check`, the service start and `/health`. What did run: `python3 -m py_compile` on the new file (OK); the 46 cases in a throwaway stand-in runner outside the project (real `kickoff.py`, `fixtures_reader.py`, `config.py`, `enums.py`, `errors.py` loaded from the project; stand-ins for `pytest` and the pydantic-based `records` module): 46 passed, 0 failed, 0 skipped (NOT the real pytest). Three deliberate breaks of `kickoff.py` (result shifted by one hour, result rounded down to a 30-minute grid, naive result) were each caught (26, 24 and 25 failures) and the file was restored byte for byte. No line of the new file is over 100 characters; I wrote it in ruff style by hand and could not run the formatter, so the format check is NOT run. Sample checksums (SHA-256, `sha256sum -c`) of all four `fixtures_*` files and `_notes.md`, before and after: OK, identical.

#### Invariant results per sample (the `fixtures` feed of each HTML page)

| | EPL `fixtures_na_20261129-091451.html` | La Liga `fixtures_na_20261130-202219.html` |
|---|---|---|
| Entries (reader = independent count) | 110 | 120 |
| Different raw `AD` values | 62 | 41 |
| First and last kickoff (UTC) | 2026-11-29 12:00 to 2027-01-30 17:30 | 2026-12-02 18:00 to 2027-02-28 16:00 |
| Hours (UTC) | 12 to 20 | 13 to 20 |

All of these held on both samples: every raw value converts; the converted count equals the independent count; no value is naive and every offset is zero; every value is after the capture time and inside the season stage window; every value reads back to its raw value (`calendar.timegm`, 10-digit zero-padded text); equal raw values give equal UTC values and different raw values give different UTC values (62 and 41 distinct on each side); the order of different raw values is the order of the converted values.

**Counts.** How: `str.count("~AA÷")`, `str.count("¬AD÷")` and a regular expression over the feed text found by a plain `find` (not the reader), written into the test with a comment; they equal the numbers of A07 step 1.

**Date range.** `_notes.md` and the A07 section of this log state NO date range (only rounds: EPL 12 to 23, La Liga 15 to 26, and that every fixture is after capture). What the samples do state: the JSON data files of the same leagues hold `stageStartEstimated` and `stageEndEstimated` (EPL 1787338800 to 1811689200 = 2026-08-21 19:00 to 2027-05-30 15:00 UTC; La Liga 1786815000 to 1811689200 = 2026-08-15 17:30 to 2027-05-30 15:00 UTC). The fixtures must lie inside that window; a test re-reads the JSON to prove the numbers in the test are the sample's. The exact first and last kickoffs in the table are WORKED OUT from the raw values (not stated), and they equal the entries 0 and last that A07 step 4 and A07a part 2.1 recorded by hand.

**Unusual values found (listed by position and tested by position).**
- Odd minute (:05 or :15, not :00 or :30): EPL positions 1, 2, 3, 4 (14:05 on 2026-11-29), 11, 12, 13, 14 (20:15 on 2026-12-02), 58 (2026-12-29), 64, 65 (2026-12-30), 80 (2027-01-05), 84 (2027-01-06), all 20:15; La Liga positions 4, 8, 14, 18, 23, 27 (15:15 on 2026-12-05, 06, 12, 13, 19, 20). Each raw value and expected UTC time (from `date -u -d @value`) is in the test.
- Shared latest value: La Liga positions 110 to 119 all have 1803830400 (the final round on one instant); EPL's latest is the single position 109.
- Not found: no boundary hour (none before 12:00 or after 20:59 UTC, none at midnight), no second other than :00, and no kickoff on a European clock-change day (2026-10-25, 2027-03-28 and the other two checked in A07a part 2.2). So no sample covers a daylight-saving change; the epoch needs none (see A07a part 2.1).

**Closing checks (tests).**
- One place: no module of `src` calls `fromtimestamp`, `utcfromtimestamp` or `timegm`; `kickoff_to_utc` is defined only in `kickoff.py`; the raw key `AD`/`ADE` is read only in `fixtures_reader.py` and nothing reads the `ad` or `ade` field. The only `strptime`/`fromisoformat` calls in `src` are the three that read sample file names and HAR times (`sources/sample_listing.py`, `tools/samples/naming.py`, `tools/samples/har.py`); the test names them, so a new one fails until a person looks.
- Independence: from the imports (read with `ast`, followed through every `fanfeed` module they reach), `status_mapping.py` does not reach `kickoff.py` and `kickoff.py` does not reach `status_mapping.py`, and neither imports the package `fanfeed.sources.flashscore`.
- Samples unchanged: a test hashes every file of `tests/fixtures/flashscore` before and after converting every entry of both leagues; the existing session guard in `tests/unit/conftest.py` also checks the `fixtures_*` files and `_notes.md` after the whole session.
- Skips: every test that needs a sample skips with a reason when the file is absent. With the samples present the stand-in run skipped 0; the real pytest count is NOT known.

#### A07a-2 as a whole (builds 17_2_1, 17_2_2, 17_2_3)

- 17_2_1: the format and the evidence. `AD` is 10 digits, a UTC Unix epoch (page `tudate` is midnight UTC of the capture day, the page's `"from"` clock agrees with the capture time, feed boundary at the capture). `kickoff_to_utc` returns an aware UTC datetime and needs no time zone.
- 17_2_2: `KickoffValueError` (a `SourceFormatError` and a `ValueError`) with six reasons (missing, empty, wrong_type, negative, not_10_digits, out_of_range); a ceiling at 2100-01-01 (assumption); the clock-change rule (no local time is ever read); edge cases (midnight, day edges, leap day, year edges, ceiling).
- 17_2_3: the invariants over all 230 real entries (110 + 120), the unusual-value list and the closing checks above.
- No bug was found in the kickoff conversion at any step.

**What was NOT verified.** The whole rule 4 line (see above), real pytest counts, `/health`. That the new file passes real ruff, mypy strict and pytest (the stand-in run is not the same; the parts most likely to need a look are the `ast` helper code and the `zip(..., strict=...)` calls). That the site shows kickoff times equal to `AD` in UTC. Behavior in a real daylight-saving period of the live site. That a live page keeps the same form.

**Decisions and assumptions.**
- The stated outer window comes from the JSON samples, because `_notes.md` and this log give none; the exact first and last values are worked out and marked so.
- Odd minutes are listed by position; the test also fails if a new odd-minute entry appears or one moves.
- A brittle test of the exact source text of `kickoff.py` was NOT used; the one-place check looks at calls and definitions only.
- The unknown-status question and the floor of the ceiling check (1970 is still accepted) stay open as before.
- Zip named `build_17_2_3.zip` as the prompt says.

**Open problems.**
- The toolchain checks of builds 16 to 23 and of all A07a parts have still not run together on the real locked toolchain.
- Still open from A07a part 1: what happens to an entry with an unknown status, and whether `3` is mapped to `FINISHED`.
- Whether the floor should be tightened (1970).
- docs/BUILD_LOG.md is the only doc changed; the roadmap still shows A07a part 2 as not done.

### A07a part 3: mapping of the other fields (build_17_3)

**What changed.** New `src/fanfeed/sources/flashscore/fields.py`: the frozen dataclass `MappedFields` (`match_id`, `home_team_name`, `away_team_name`, `home_source_team_id`, `away_source_team_id`, `league_key`), the typed error `FieldValueError` and the pure function `map_entry_fields(entry, league_key, config=FLASHSCORE_FIXTURES_CONFIG) -> MappedFields`. New `tests/unit/test_flashscore_fields.py` (110 test cases). This section and the owner step. No change to the reader, the status mapping, the kickoff conversion, the configuration, any earlier test, any sample, any foundation file, CLAUDE.md, the roadmap or the dependencies. No change to A06 to A07 behavior. It does NOT build the `FixtureRecord` (next build).

**Real output of checks.** See "Checks run in this build" below. Short version: I could run Python 3.13, ruff 0.16.9, mypy and pytest here, but NOT the locked project toolchain (`uv sync --locked` fails: no internet, DNS error), so the rule 4 line did not run as a whole.

#### Field locations (evidence)

Read with the A07 reader on the real HTML pages, and checked again by hand with plain string methods on the text of the `fixtures` feed (records split on `~`, fields on `¬`, `KEY÷value`). "Position" is the index among the records that start with `AA÷`, from 0. Both samples: 8 characters for every match id and team id (letters and digits only), no id is all digits.

| Value | Raw key / reader field | EPL `fixtures_na_20261129-091451.html` | La Liga `fixtures_na_20261130-202219.html` |
|---|---|---|---|
| match id | `AA` / `aa` | position 0 `U5EV20Ls`, 1 `6TzEpJ5D`, 109 `Y7dcVAyq` | position 0 `SYXHE5ln`, 1 `4v9a9AC6`, 119 `GWTmfgPh` |
| home name | `AE` / `ae` (equal to `FH` and `CX` in all 230 entries) | position 0 `Everton`, 2 `Crystal Palace`, 54 `Manchester Utd` | position 0 `Real Sociedad`, 1 `Barcelona`, 54 `Betis` |
| away name | `AF` / `af` (equal to `FK` in all 230 entries) | position 0 `Liverpool`, 5 `Manchester City`, 109 `Nottingham` | position 1 `Atl. Madrid`, 3 `Dep. A Coruna`, 119 `Elche` |
| home team id | `PX` / `px` | position 0 `KluSTr9s` (Everton), 109 `4fGZN2oK` (Chelsea) | position 0 `jNvak2f3` (Real Sociedad), 119 `jNvak2f3` |
| away team id | `PY` / `py` | position 0 `lId4TMwf` (Liverpool), 109 `UsushcZr` (Nottingham) | position 0 `W8mj7MDD` (Real Madrid), 119 `4jl02tPF` (Elche) |
| round | `ER` / `er` | position 0 `Round 12`, 109 `Round 23` | position 0 `Round 23`, 2 `Round 15`, 119 `Round 26` |
| league | NOT in the entry | from the configuration (`premier-league`) | from the configuration (`la-liga`) |

Present in every entry of both samples (none missing, none empty): `AA`, `AE`, `AF`, `PX`, `PY`, `ER`. Match ids are unique inside each sample (110 and 120) and the two samples share none. Each team id goes with exactly one name and each league has 20 team ids and 20 names; `PX` is never equal to `PY` in one entry. Home is still "the first group": UNVERIFIED (inferred from order, as in A07).

**Fields the A06b `FixtureRecord` cannot hold, or the samples do not show.**
- Round or stage (`ER`, `Round N`): the record has NO field for it. It is NOT mapped and NOT added (a field must not be added to the record). The reader still holds it as `er`.
- Our league key: the record has `league_name` and `source_league_id`, but no field for our league key (`premier-league`, `la-liga`). `MappedFields.league_key` carries it; how it reaches the record (and what goes into `league_name`, `source_league_id`) is for the assembly build. The league header `ZA÷ENGLAND: EPL` / `ZE÷SY30SsKF` is not read by the reader.
- Not shown by the samples: a numeric match id, an HTML entity, an extra space or an odd character in any name or id. Nothing to convert.
- The record's `NonEmptyStr` strips surrounding spaces when a record is built. `map_entry_fields` does not strip; no sample name has a surrounding space, so no real case is affected. The assembly build must keep this in mind.

#### Name-handling rule (one rule, applied everywhere)

Text is returned exactly as the raw entry holds it: no trimming, no case change, no translation, no HTML entity decoding, no matching to our teams (A08). Samples: all 40 team names (20 per league) are plain ASCII, no entity, no `&` or `;`, no surrounding or double space; the odd-looking ones are `Atl. Madrid`, `Dep. A Coruna` (with a dot, La Liga) and `Manchester Utd`, and the longest are `Racing Santander` and `Manchester City`; all are kept whole. Because nothing in the samples needs decoding, no decoding is done (decoding a name that has no entity would only risk changing real text). If a later sample shows an entity, that is a new decision.
The name comes from `ae` (home) and `af` (away); `fh`, `cx` and `fk` carry the same text in every entry of both samples and are not read.

#### Error rules (single entry only)

`FieldValueError` (a `SourceFormatError` and a `ValueError`; attributes `field`, `position`, `reason`, `source`). The field is named as in `MappedFields`. Reasons: `missing` (None), `empty` (empty or only whitespace), `wrong_type` (not text: an int, float, bool, bytes or list). The message names the entry position, the field and the raw key and says what was wrong; it holds at most 30 characters of the bad value and no body. The first problem found is reported, in this order: match id, home name, away name, home team id, away team id. A match id given as a NUMBER is `wrong_type`, not converted: the samples show no numeric form (every real id is 8 letters and digits), so there is nothing to convert. Source team ids are required (error when missing), although the record allows `None`: the samples show them in all 230 entries, and a missing one would mean the page changed. An unknown league key raises the existing `UnknownLeagueError` (a wiring mistake, not a data problem). The round is not checked at all. Many bad entries, duplicate ids and truncation: A07b.

#### Invariants over the real samples (both pages, 230 entries)

All held: mapped count equals the independent count (`str.count("~AA÷")` on the feed text, found with `find`): EPL 110, La Liga 120; every id, name and team id is non-empty text; every match id is unique in its sample (no duplicate found); the league key is the expected one; every mapped value equals the raw field; home and away differ in name and in id. Entries listed by position and tested: first and last (0 and 109, 0 and 119), longest names (EPL 5, La Liga 3), the 23 La Liga entries with a dot in a name (1, 3, 10, 17, 18, 27, 30, 33, 38, 44, 45, 52, 54, 64, 72, 78, 85, 91, 93, 102, 104, 114, 115; EPL has none), La Liga entries 0 and 1 are `Round 23` while entry 2 is `Round 15` (round is not mapped). Ten entries (five per league) are checked in full against values read by hand.

#### Closing checks (tests)

- `fields.py` reaches `fixtures_reader` and `config` only (followed through every `fanfeed` import); it does not reach `status_mapping` or `kickoff`, and those two do not reach `fields`.
- No module of `src` other than `fixtures_reader.py` holds the keys `AA`, `AE`, `AF`, `PX`, `PY`; no module reads the attributes `aa`, `ae`, `af`, `px`, `py`; `map_entry_fields` is defined only in `fields.py`.
- Samples unchanged: the test hashes every file of `tests/fixtures/flashscore` before and after mapping all entries of both leagues; the session guard in `tests/unit/conftest.py` checks again at the end.

#### Checks run in this build

Environment: Python 3.13.18, ruff 0.16.9 (installed here; the version in `uv.lock` was not compared), mypy and pytest installed here, no internet. The packages `structlog`, `curl_cffi`, `selectolax`, `psycopg`, `fastapi`, `tenacity` and `pytest-asyncio` are NOT installed, so `uv sync --locked` fails (DNS) and the project is not fully importable.
- `uv sync --locked`: NOT run (fails, no internet).
- `ruff check .` (whole project): passed ("All checks passed!").
- `ruff format --check .` (whole project, after `ruff format .`): passed, 165 files already formatted. `tests/contract_kit/runner.py` was not touched.
- `mypy` on the two new files with strict settings from `pyproject.toml`: no error in them; the only errors left are `structlog` not installed in other files. The full `mypy .`: NOT run.
- pytest: the new file alone, 110 passed, 0 skipped. The Flashscore and sample test files together (config, reader, status mapping, kickoff x3, samples unchanged, fields), run with a throwaway stand-in for `structlog` kept outside the project: 406 passed, 2 failed. The 2 failures are `test_real_sample_through_the_replay_fetcher` (both leagues), which are async tests that need `pytest-asyncio` (not installed here); they are not affected by this build. The complete `uv run pytest` with real counts: NOT run. Skipped in the new tests: 0 (the samples were present).
- Checks that the new tests can fail: with `fields.py` changed to strip names, 2 of the new tests failed; with it changed to read `fh` instead of `ae`, 55 failed (then restored).
- `uv run python -m fanfeed.tools.samples check`: NOT run (needs the project dependencies). Service start and `/health` 200: NOT run (needs `fastapi`).
- Sample checksums (SHA-256 of the 5 files in `tests/fixtures/flashscore`, before and after, `sha256sum -c`): see the report; the files are unchanged.

**What was NOT verified.** The whole rule 4 line on the locked toolchain; real pytest counts; the project-wide `mypy .`; `/health`. That the live Flashscore page keeps these keys and these name spellings. Which side is home. That a name never carries an HTML entity on another day or in another league (none in 230 entries).

**Decisions and assumptions.**
- `ae` and `af` are the name fields (see above); `px` and `py` the team ids.
- Team ids are required, a numeric match id is refused, a surrounding space in a name is kept (see above).
- The function takes the league key as an argument (the league of the sample), checks it against the configuration and returns the configuration's own key.
- The result is a small dataclass, not a pydantic model, to match the reader and the status mapping holders.
- Zip named `build_17_3.zip` as the prompt says.

**Open problems.**
- How the league key and round reach the `FixtureRecord` (league name, `source_league_id`) is open for the assembly build; the round has no place.
- Still open from A07a part 1: what happens to an entry with an unknown status (the record cannot express "unknown"), and whether `3` becomes `FINISHED`.
- Whether `NonEmptyStr` stripping of record names is acceptable for the assembly build.
- The toolchain checks of builds 16 to 23 and of all A07a parts have still not run together on the real locked toolchain.

### A07a part 4: the parse function (build_17_4)

**What changed.** New `src/fanfeed/sources/flashscore/fixtures_parser.py`: `parse_fixtures(raw, league_key, config=FLASHSCORE_FIXTURES_CONFIG) -> ParseResult[FixtureRecord]` and the typed error `FixtureEntryError` (`position`, `step`). New `tests/unit/test_flashscore_fixtures_parser.py` (39 test cases). One guard test changed (see "Changes to earlier tests"). This section and the owner step. No change to the reader, the status mapping, the kickoff conversion, the field mapping, the configuration, any sample, any foundation file, CLAUDE.md or the dependencies.

**How the pieces are assembled.** `read_raw_fixture_entries` gives the entries. For each, in this order: `map_entry_fields` (id, names, team ids, league key), `map_raw_status(entry.ab)`, `kickoff_to_utc(entry.ad)`, then one `FixtureRecord`. The result comes from `build_result`, so `source`, `fetched_at` (from the raw response, never the clock) and the SHA-256 of the raw body follow the A06b contract. No mapping logic is added: the assembly test compares every record of both samples with the pieces called directly. The league is bound by the caller (`functools.partial(parse_fixtures, league_key=...)` is an A06b `Parser`).
Record fields no piece fills: `source_league_id` = the configuration's `tournament_id` (observed as `ZE`); `league_name` = our league key (see the open question); scores stay empty; the round has no field.

**The failure rule.** First failing entry stops the parse; nothing is dropped and no partial result is returned. Reader errors (`SourceFormatError`), `UnknownLeagueError` and `FieldValueError` (already names position and field) pass through unchanged. `FixtureEntryError` (a `SourceFormatError` and `ValueError`) names the entry position and the step: `status` (raw status not in the table, or missing), `kickoff` (any `KickoffValueError`, its text is kept), `record` (the record model refused the values; only field names are shown). Messages never hold the body.

**UNKNOWN STATUS: not expressible, so it raises.** `FixtureRecord.status` is required and `MatchStatus` has no unknown member. No value was invented. The task asked for an unknown status to be "expressed as unknown, not crash": that cannot be done without a model change. So it raises `FixtureEntryError` (step `status`). The real samples contain no such entry (all 230 are `1`).

**Real samples.** EPL 110 records and La Liga 120 (independent count with `str.count("~AA÷")`), every one `NOT_STARTED` with raw `1`. Six records are checked by hand in full (EPL entries 0, 1, 109; La Liga 0, 1, 119) from the raw `AA/AD/AE/AF/PX/PY` fields, UTC from `date -u -d @value` (e.g. `1795953600` = 2026-11-29 12:00:00 UTC; zone evidence: A07a part 2.1).

**Changes to earlier tests.** `test_nothing_else_reads_the_raw_kickoff_field` (kickoff invariants) said that no module reads the attribute `ad`. The pieces take raw text, so the assembling module must pass `entry.ad`. The test now says that `fixtures_parser.py` is the only reader of the attribute (still strict, not removed). Nothing else was changed.

**Checks run in this build.** Environment: Python 3.13.18, ruff 0.16.9, mypy and pytest installed here; NO internet, so `uv sync --locked` FAILED (DNS), and `structlog`, `fastapi`, `curl_cffi`, `selectolax`, `psycopg`, `tenacity`, `pytest-asyncio` are NOT installed.
- `uv sync --locked`: NOT run successfully (fails, no internet).
- `ruff check .`: passed. `ruff format .` run; `ruff format --check .`: passed (167 files already formatted). `tests/contract_kit/runner.py` untouched.
- `mypy`: no error in the new files; the full `mypy .` is NOT run as such (91 errors here, all missing third-party packages in other files).
- pytest: new file 39 passed, 0 skipped. Flashscore, samples-unchanged, parse contract and source records tests together: 530 passed, 2 failed; the 2 are `test_real_sample_through_the_replay_fetcher` (async, need `pytest-asyncio`), not affected. Run with a throwaway `structlog` stand-in kept outside the project. The full `uv run pytest`: NOT run. With the league name made upper case in a throw-away change, 11 of the new tests failed (then restored).
- `python -m fanfeed.tools.samples check`, service start and `/health`: NOT run (need the dependencies).
- Sample checksums before and after (`sha256sum -c`): all five files OK.

**A07a as a whole.** Part 1: status table (`1` to NOT_STARTED, `3` seen in `results` but unmapped). Part 2: kickoff `AD` is a UTC epoch (10 digits), typed errors, invariants. Part 3: id, names, team ids and league key. Part 4: assembly into `FixtureRecord`s. Result: both real fixtures pages parse to 110 and 120 records.

**What was NOT verified.** The rule 4 line on the locked toolchain; real pytest counts; `/health`; live pages; which side is home; that `1` really means not started; behavior with live, finished, postponed codes (none in the samples); a name with an HTML entity.

**Decisions and assumptions.**
- Unknown status raises (above). `league_name` = our league key and `source_league_id` = `tournament_id`: UNVERIFIED choices, because the record needs a league name and no piece gives one.
- Order of steps: fields, status, kickoff, record.
- `NonEmptyStr` strips spaces on the record; no sample name has any.

**Open problems and questions for A07b / A07c.**
1. Owner decision: how should an unknown status be expressed? (a) add an unknown member to `MatchStatus` (foundation change), or (b) keep the loud error for the whole page.
2. What should `league_name` hold: our key (now), the source text from the `ZA` header (`ENGLAND: EPL`, needs the reader to expose it), or a display name added to the configuration?
3. Should `3` map to `FINISHED` (only matters if `results` is read)?
4. A07b: duplicate ids, truncation, many bad entries at once, contract kit run. A07c: adapter, registry, smoke test.
5. The full toolchain line has still not run together on the real locked toolchain.

### A07b part 1: duplicates, skipped entries, zero fixtures, empty answers and content type (build_18_1)

**What changed.** `src/fanfeed/sources/parsing.py`: `ParseResult` got two optional fields, `skipped: int = 0` and `warnings: tuple[str, ...] = ()` (checked in `__post_init__`), and `build_result` got matching optional arguments. `src/fanfeed/sources/flashscore/fixtures_parser.py`: the rules below (module text updated). New tests: `tests/unit/test_flashscore_fixtures_hardening.py` and `tests/unit/test_parse_result_notes.py`. One earlier test got different made-up data (see "Change to an earlier test"). No new dependency, no foundation file, no CLAUDE.md, no sample, no sample tool, no change to the status table, the kickoff conversion or the field mapping.

**Parse result had no room for warnings or a skipped count (A06b `ParseResult` had four fields).** Smallest clean extension: two new fields at the END with defaults, so every earlier call with four values and every earlier test still works. `skipped` is a whole number >= 0. `warnings` is a tuple of short text lines, never body text. The contract kit walks dataclass fields; a tuple of text and an int need no kit change (the kit was not run in this build, that is part 4).

**The rules (also in the parser's module text).**
1. HTTP 204 raises `SourceEmptyResultError` (the A06b table: a fixtures answer with no data is NOT a valid empty result).
2. A 200 answer whose body is empty or only whitespace raises `SourceFormatError` (the changed-format error). This follows rule 3 of the contract kit and docs/04 ("an empty body ... raises `SourceFormatError`").
3. A `content-type` header whose media type (before `;`, lower case) is not `text/html` or `application/xhtml+xml` raises `SourceFormatError`. A missing header, or one with no media type, is accepted (the same rule as the fetcher's block detection for an HTML answer). The text never repeats the header value or any body text.
4. A well-formed `fixtures` feed with zero match records is a valid EMPTY RESULT (no error). Evidence: the A06b text in `parsing.py` ("a well-formed body that lists zero matches is a valid empty result: it was understood") and the A07 reader text. The real samples do NOT show this state (110 and 120 entries), so it is tested only with a MADE UP page. A feed with no `KEY÷value` field at all stays the reader's `SourceFormatError`.
5. Duplicate match id (exact text of the mapped `match_id`): the first entry is kept, each later one is dropped, and one warning per dropped entry is added: `duplicate match id '<id>': kept the entry at position <first>, dropped the entry at position <later>`. Positions are the reader's entry positions (0, 1, 2...). The id is cut at 30 characters; no other body text is shown. Every entry is mapped and checked BEFORE the duplicate test, so a broken later copy of an id is an error like any broken entry, never dropped silently.
6. Skipped non-fixture entries (observed: `SA÷1` and the `ZA÷` league header, 2 in each sample) are counted by the A07 reader and shown as `ParseResult.skipped`. Duplicates are not counted there. Empty records are not counted.
Order of the checks: empty answer, content type, reader structure, then entry by entry in page order. The first failing entry still stops the parse (A07a rule).

**Where the A06b contract has two statements about an empty 200 body.** `answer_is_empty` (parsing.py) says an empty or whitespace body, at any status, is `SourceEmptyResultError` for fixtures. The contract kit rule 3 and docs/04 say an empty body on a 200 answer is `SourceFormatError`. They cannot both hold for a 200 answer. Decision: 204 follows `answer_is_empty` (empty-result error); an empty or whitespace 200 body follows the kit and docs/04 (changed-format error), because part 4 will run the kit on this parser and rule 3 would fail otherwise. See the question in "Open problems".

**What the real samples showed.** Both pages (EPL 110 entries, La Liga 120) have no duplicate match id, 2 skipped records each (`SA÷1`, `ZA÷`), and the saved content type is `text/html`. The replay fetcher serves them as `text/html`, and a test proves they pass the content-type rule through it.

**Tests (offline, `tests/unit/`).** Duplicates on a real copy in memory, for BOTH leagues: one entry duplicated (first kept, later dropped, warning text exact, record count = independent entry count + 1 - 1, records equal the unmutated parse); a copy placed BEFORE entry 0 (the first on the page wins); the same entry twice; two different entries once each. Skipped count equals an independent regex count on both pages (comment says how it was counted). Zero fixtures: made-up page. Empty body, 204, wrong content type: one group each, exact error type (`type(error) is ...`), no body text and no header text in the message. A07a unchanged: the SHA-256 of the records of both pages equals a digest taken with the unchanged build_17_4 code before any change in this build. Samples unchanged: hashes before and after (also the existing session guard).

**Change to an earlier test (no test weakened or deleted).** In `test_flashscore_fixtures_parser.py`, `test_no_partial_result_is_returned_on_failure` parsed two made-up entries with the SAME id and expected two records. Under the new rule the second is a duplicate. Its data now gives the second entry its own id (`MADEUP02`); the assertion and the intent are unchanged. All other earlier tests pass unchanged.

**Checks run in this build (this sandbox had no internet).** See the reply for the real output. `uv sync --locked` could NOT run (DNS failure), so `uv run ...` was not used: `ruff check .` (ruff 0.16.9, the lockfile has 0.17.6) passed and `ruff format --check .` passed; the full `mypy .` and the full `pytest` could not run on the locked toolchain because curl_cffi, selectolax, structlog, tenacity, psycopg, fastapi and pytest-asyncio were not installed. The pure-parser tests were run with a local stand-in for the missing packages kept outside the project. NOT run: `uv sync --locked`, `uv run mypy .`, `uv run pytest` (full, with async tests), the service start and `/health` check, the contract kit on the new parser (part 4).

**Not verified.** That the rules hold on the real locked toolchain; the async tests; `/health` after this change; that an empty-feed page (zero fixtures) exists on the real site; that real responses always carry `text/html` (only the saved header of two samples is known).

**Decisions and assumptions.** Duplicates are compared on the exact mapped id text (no trimming). A missing content-type header is accepted. `warnings` are plain text lines (no code field) to keep the extension small. Skipped entries are shown in `skipped`, not as warnings, so a normal page gives no warnings.

**Open problems / questions.**
1. Empty 200 body for fixtures: keep the kit's changed-format error (done here) or change the kit and docs/04 to follow `answer_is_empty` (empty-result error)? A06b contradicts itself; needs an owner decision before part 4.
2. Should a whitespace-only 200 body be the same case as an empty one (done here) or an empty-result?
3. Earlier open items (the `league_name` value, the status `3`) are unchanged.

### A07b part 2: missing fields, sanity checks and garbage input (build_18_2)

**What changed.** `src/fanfeed/sources/flashscore/fixtures_parser.py`: rules 6 to 9 below (module text and code). New test file `tests/unit/test_flashscore_fixtures_sanity.py`. One earlier test file got a data-only change (see below). No new dependency, no foundation file, no sample touched. Mapping behavior (A07a) and the part 1 rules are unchanged.

**Rules.**
6. MISSING REQUIRED FIELD. Required fields (the ones the A07a field mapping reads, present in all 230 entries of both samples): `AA` match id, `AD` kickoff, `AB` status, `AE` home name, `AF` away name, `PX` home team id, `PY` away team id. A missing one raises a `SourceFormatError` that names the entry position: `FieldValueError` for AE, AF, PX, PY (field and position), `FixtureEntryError` step `status` for AB and step `kickoff` for AD. The text holds only the position, step or field name, never a value. This behavior already existed from A07a; this build documents the list and tests it on real data. NOT required: every other key of `RawFixtureEntry` (ADE, AC, CR, ER, FH, CX, FK, WM, WN, WU, WV, JA, JB); a test removes each from the first real entry and the records stay equal.
7. SANITY, KICKOFF. A kickoff more than 365 days before or after `fetched_at` of the raw response (never the clock) adds one warning, entry kept: `kickoff far from fetch time: entry <position> is <days> days <before|after> fetched_at (limit 365 days)` (days rounded up). Exactly 365 days is inside; one second more is flagged. Checked for every entry, including a later copy that the duplicate rule then drops.
8. SANITY, TEAMS. Home equal to away (same name ignoring case and outer spaces, or the same team id) raises `FixtureEntryError` step `record` naming the position. The record model already refused this (also step `record`, with an empty field list in the text); the explicit check comes first so the message is clear. The step stays `record` because an A07a test requires it.
9. GARBAGE INPUT. The parser reads the page as bytes and text (`KEY÷value`), never as JSON or a nested structure. Random bytes, `null`, `[]`, `{}`, nested brackets and non-UTF-8 bytes end in the marker-not-found error, the empty-body error or the not-valid-UTF-8 error: all `SourceFormatError`. No recursion exists, so no depth or size guard was added (nothing to guard); size and memory are part 4.

**Sanity threshold choice.** A06b (`parsing.py`, docs/04) defines NO kickoff threshold and NO flag-or-error choice for it, so the contract gave nothing to follow: one year was chosen (the task's fallback) and a WARNING (not an error). Reasons: `ParseResult.warnings` exists for exactly this, a parser does not judge values (A11 does), and a real fixture list must not be lost for one odd date. The real samples need no warning with their own capture times (kickoffs from 3 days to about 3 months after capture).

**Tests.** 36 real-sample missing-field cases (2 leagues x 6 required fields x first, middle, last entry), exact error type, position, field or step, no body text; a missing `AA` pins the part 1 behavior; other keys not required; kickoff far past, far future, just inside and just outside the limit, both ways, with exact warning text; fetched_at not the clock; home equal to away (4 variants) with step and position; the real samples trip nothing with their own capture time; garbage: 63 cases (13 named plus 40 seeded random plus 10 marker-then-random, seed 20261203) each with two header settings, a JSON content type, non-UTF-8 inside and outside the feed, 10 s limit each; records of both real pages equal to the digest taken before part 1; sample hashes before and after.

**Changes to earlier tests (none weakened or deleted).** `test_flashscore_fixtures_hardening.py`: its made-up `FETCHED_AT` was 2031, years after the 2026/27 kickoffs, so every entry would now get the new warning and the `warnings == ()` assertions would fail. `FETCHED_AT` is now 2026-12-01 08:00 UTC (made up), the old 2031 value is kept as `DIGEST_FETCHED_AT` and used by the "records as before" test, so the digests stay valid; that test also still asserts `warnings == ()` (with the near time). The A07a parser tests keep their 2031 time and do not look at warnings.

**Checks run in this build (sandbox had NO internet, and no uv environment, ruff, mypy, pytest or pydantic).** NOT run: `uv sync --locked`, `ruff check`, `ruff format --check` (formatting was done by hand to the 100-column ruff style, so it MAY need `uv run ruff format .`), `mypy`, the real `pytest`, the samples tool check, the service start and `/health`. What was run: the new and earlier Flashscore test files under a small stand-in runner kept outside the project, with the pydantic-backed record stubbed. Results: new file 196 passed, 0 failed; the A07b-1 file 48 passed; the A07a parser file 37 passed with 2 failing only because the stand-in lacks pydantic `model_validate`. The two digest tests could not run there (they need real pydantic JSON). Sample files: SHA-256 of all files in `tests/fixtures/flashscore` before and after: identical.

**Not verified.** Everything marked NOT run above; the digest tests; typing under mypy strict; that the real site keeps kickoffs within a year; that missing-field behavior holds for the other feeds.

**Decisions and assumptions.** One year and a warning (above). Home equal to away compares names (case-insensitive, trimmed) and ids. Warnings carry positions and day counts only.

**Open problems / questions.**
1. Flag or error for a far kickoff? A06b says nothing. A warning was chosen; an owner decision is needed before A11.
2. A fixture record that loses its `AA` field is counted in `skipped`, not raised, because the reader only treats `AA÷` records as fixtures. If the site dropped `AA` everywhere, the result would be a valid empty result. Should a high skipped count, or a record with other match fields but no `AA`, be an error? (Reader change, outside this build.)
3. Earlier open items (empty 200 body, `league_name`, status `3`) are unchanged.

### A07b part 3: truncation detection (build_18_3)

**What changed.** `src/fanfeed/sources/flashscore/fixtures_parser.py`: rule 10 (module text and code): a new private check `_check_page_end`, called in `parse_fixtures` right after the reader, and two small module constants. New test file `tests/unit/test_flashscore_fixtures_truncation.py` (20 test functions, 31 cases). This section. No new dependency, no foundation file, no CLAUDE.md, no sample, no sample tool, no change to the reader, the status table, the kickoff conversion, the field mapping or any earlier test. The A07a mapping and the A07b part 1 and part 2 rules are unchanged (the earlier test files give the same results before and after this change in my stand-in runs, see below).

**Truncation finding per sample kind (evidence).** Chosen kind: the HTML fixtures page, for both leagues. All numbers below were measured on the real files with a throwaway script (no project code).
- Where the feed sits. The `fixtures` feed is the fourth of four feeds and the data between its two backticks is at about 53% to 69% of the page. EPL page (521354 bytes): marker at byte 277841, data from 277892 to 357799 (53.3% to 68.6%). La Liga page (477643 bytes): marker at 253852, data from 253903 to 320578 (53.2% to 67.1%). After the feed the page goes on for about a third of its length (more scripts, markup).
- Is there a terminator that a cut removes? Yes, two. (1) The closing backtick of the feed: the feed holds no backtick of its own in either sample, so any cut inside the feed (in an entry, a string, a separator, right before the backtick) removes it, and the reader already raises "the fixtures feed has no end". Every record ends with `~`, and the feed ends with `~~` (EPL) or `~` (La Liga). (2) The end of the document: each file holds `</html>` exactly once, at the very end (EPL byte 521346, La Liga 477635), followed by one line break (the last byte). The page opens with `<html lang="en-IN">` at byte 16.
- Does the page declare its own count? Yes, but not one that can be compared. After each feed there is `allEventsCount: N`. EPL: `fixtures` feed 110 entries, declared 266; `results` feed 108 entries, declared 114. La Liga: `fixtures` 120, declared 240; `results` 107, declared 138. The declared number is larger than the feed in all four cases, so it is not the length of the feed. It looks like the season total of that kind (EPL 114 + 266 = 380, which is a full 20-team season; La Liga 138 + 240 = 378). That reading is an INFERENCE, UNVERIFIED. As an upper bound it holds in all four cases but can never trip on a cut (a cut only makes the entry count smaller).
- Can a cut copy still parse? Inside the feed: no (typed error). After the feed: before this build yes, it returned all 110 or 120 fixtures, because the reader only needs the closing backtick. That is the one gap the study found (the cuts at 75%, 90%, 99% of both pages: they are after the feed).
- Verdict. EPL and La Liga HTML page: truncation is FULLY DETECTABLE for what matters (a cut that loses fixtures always raises), with one harmless exception: a cut that removes only the final line break after `</html>` is not detectable and loses nothing. Not detectable at all, and not a cut: a complete answer whose feed is shorter than the site really holds (the feed is a window, see A07).
- The other kind, the JSON data file (`fixtures_*.json`): holds no match (A07), this parser never reads it, so truncation of it is not studied or tested here.

**The rule (rule 10, also in the parser's module text).** Two parts, both raise `SourceFormatError` (the changed-format error), text without body: (a) a cut inside or before the feed raises the reader's errors ("no end", "marker not found", "does not start with its data"); (b) a body that opens an HTML document (`<html` followed by a space, a line break, a tab or `>`, any case) must hold a closing `</html>` (any case, spaces allowed inside) after the feed marker, else "the page is cut: no closing HTML tag after the feed". Bytes after the closing tag are not judged (an earlier part 2 test wraps a real page in garbage and requires it to parse). Order of the checks: empty answer, content type, reader structure, end of the page, then entry by entry. The message holds no position, field or count apart from fixed words (there is no body text to show).

**Plausibility guard: none added.** The only count the page declares (`allEventsCount`) is not the length of the feed, so it cannot be compared for equality, and as an upper bound it cannot detect a cut. Nothing was invented. With rule 10 no cut of the samples needs a guard.

**Tests (offline, `tests/unit/test_flashscore_fixtures_truncation.py`).**
- 17 cuts per real page, 34 in all, cut in memory: 1 byte, 10%, 25%, 50%, 75%, 90%, 99%, full length minus 1 byte (8 standard), and 9 at awkward places worked out from the structure: middle of an entry (halfway through the 51st match record), middle of a string (halfway through the home team name `AE÷` of that entry), middle of a character (between the two bytes of the divider `÷`), right after a record separator (`~` that opens that entry), right after a field separator (the `¬` in front of `AE÷`), right before the closing backtick, right after the closing backtick, right before `</html>`, inside `</html>`. A test checks that each position really sits where its label says.
- Result in the stand-in run: 34 cuts, 32 raised the typed error (exactly `SourceFormatError`, no subtype), 2 parsed without error, 0 other exception types. The 2 are "full length minus 1 byte" of each page (EPL cut at 521353 of 521354, La Liga at 477642 of 477643): only the final line break is missing, the records, `skipped` and `warnings` equal the full parse (110 and 120 records), so nothing is lost. That cut is the same cut as "right after `</html>`" (a test shows `rindex(</html>) + 7 == length - 1`), so there is no separate entry for it.
- Extra sweeps (not part of the task's cut points): a cut right before and right after every `~` of the feed (226 cuts EPL, 244 La Liga: 470, all typed error) and a cut every 997 bytes from byte 1 up to the last byte before `</html>` (523 EPL, 480 La Liga: 1003, all typed error).
- Messages: for all 16 raising cuts of each page the message, its repr and its args hold none of the first entry's id or team names, `÷`, `¬`, `cjs.initialFeeds`, `<script`, `allEventsCount`, `~AA`, or the 24 bytes before the cut, are ASCII and under 250 characters. Three cuts also check the exact reason text.
- The full uncut pages: 110 and 120 records, 2 skipped, no warning, and the SHA-256 of the records equals the digest taken with the unchanged build_17_4 code (same values as in the part 1 and part 2 tests).
- MADE UP pages for rule 10b alone: complete document (upper case tags, `</html >`, line breaks inside the tag), never closed, closing tag only in front of the feed, cut inside the closing tag, zero fixtures plus cut, `<htmlx>` is not a document, bytes after the closing tag.
- Real files unchanged: a module fixture hashes both pages before and after, a test compares them with the recorded SHA-256, and the session guard in `conftest.py` still runs. Tests that need a real page skip with a reason when it is absent: 0 skipped in my runs (the pages are present).
- Mutation check: with the call to `_check_page_end` removed, 17 of the 31 new cases fail (all the cuts after the feed and the made-up cut pages), so the tests do test the rule.

**Checks run in this build.** Environment: Python 3.12.3 only; NO internet (`uv sync --locked` fails with a DNS error while downloading Python 3.13); no ruff, mypy, pytest or pydantic installed, and pip cannot download them.
- `uv sync --locked`: NOT run successfully (no internet).
- `uv run ruff check .`: NOT run. `uv run ruff format .` and `uv run ruff format --check .`: NOT run. The new code was written in the project's style by hand (no line over 100 characters, checked with a script; double quotes; import order as isort sorts it), which is not the same as ruff. It may need `uv run ruff format .`.
- `uv run mypy .`: NOT run. The new code is fully annotated.
- `uv run pytest`: NOT run (no passed or skipped counts from the real toolchain). What was run instead: the new test file and the earlier Flashscore test files with a throwaway stand-in for pydantic, structlog and a mini test runner, all kept outside the project. New file: 29 passed, 2 failed; the 2 are `test_the_full_real_page_is_parsed_exactly_as_before` (both pages), which need real pydantic to produce the record JSON for the digest; the count, skipped and warnings parts of those tests were checked by hand and are right (110 and 120 records, 2 skipped, no warning). The earlier files (config, fields, hardening, parser, reader, sanity, kickoff x3, status mapping, parse result notes, parse contract) give the SAME numbers of passed and failed cases on the received build_18_2 and on this build (the failures are limits of the stand-in, for example digests and pydantic validation); that shows no change in behaviour for them, not that they pass on the real toolchain. The contract kit test could not be loaded in the stand-in; it only damages a body by emptying it, by a wrong content type or by cutting JSON, and the real HTML samples still parse, so no kit change is expected (the run itself is part 4).
- `uv run python -m fanfeed.tools.samples check`: NOT run (needs the dependencies). Service start and `/health` 200: NOT run.
- Sample files: SHA-256 of every `fixtures_*` file and `_notes.md` before and after this build are identical, and identical to the files in the received zip (the full list is in build 20: for example EPL page `4bd8a987...5076`, La Liga page `a5da13d2...fc74`).

**Not verified.** Everything marked NOT run; the two digest tests on real pydantic; that the rule holds on real, live pages (only two saved pages exist: whether every real answer ends with `</html>`, and whether a live answer could be served without it, is UNVERIFIED); what `allEventsCount` really means; truncation of the other feeds (not read); a body cut by the network before it reaches the parser (the fetcher's job; this build does not look at `Content-Length`).

**Decisions and assumptions.**
- The page-end anchor is `</html>` because it is the only anchor in the samples that sits after the feed. It is applied only when the body opens `<html`, so the bare script fragments that earlier made-up tests use (A07a to A07b-2) keep working without a data change. A cut of a real page always keeps `<html` (byte 16), so the rule still bites. The price: a body with no `<html` at all is not checked by 10b (feed-internal cuts still are). Option for the owner: make 10b unconditional (needs data-only changes in the made-up pages of four earlier test files).
- The closing tag must appear AFTER the feed marker, not at the very end, because an earlier part 2 test appends garbage after a real page and requires it to parse. A closing tag only before the feed does not count.
- No check on the final `~` of the feed: a cut inside the feed always removes the closing backtick, so it adds nothing.
- Exactly `SourceFormatError` (not a subtype) is what the cut tests demand.

**Open problems / questions.**
1. Open risk, as stated in the study: a complete answer whose feed is a shorter window than the site holds is not detectable (no anchor: `allEventsCount` is a season total). Options for later: (a) accept it; (b) in A11, compare the number of fixtures with the previous good parse and warn on a large drop; (c) treat `allEventsCount` as a loose upper bound only. Needs an owner decision; nothing was built.
2. Option: make rule 10b unconditional (see above).
3. Earlier open items (empty 200 body, `league_name`, status `3`, far kickoff as warning or error, a record without `AA` counted as skipped) are unchanged.
4. Part 4 (contract kit run, size and memory) is still to do.

### A07b part 4.1: contract kit run on `parse_fixtures` (build_18_4_1)

**What changed.** New `tests/unit/test_flashscore_contract_kit.py` (8 test cases) and this section. No change to `src/`, to `tests/contract_kit/` (read only, `runner.py` untouched), to any real sample, to CLAUDE.md or to any foundation file. No parser bug was found, so no parser change. No new dependency.

**Wiring.** The kit had no pytest entry point on a real parser (`test_contract_kit.py` proves the kit with MADE UP parsers only), so the new file is the entry point: it calls `check_parser_contract(partial(parse_fixtures, league_key=...), Capability.FIXTURES, [sample])`. It is a normal test file under `tests/unit/`, so `uv run pytest` (rule 4 line) runs it.

**Chosen samples.** The two real HTML fixtures pages: `fixtures_na_20261129-091451.html` (Premier League, 110 fixtures) and `fixtures_na_20261130-202219.html` (La Liga, 120). The two JSON data files are not fixtures pages (no match in them, see Build 20), so `parse_fixtures` is not run on them. Each page is its own test id (the file name), so a failure names the sample.

**Kit results by check name** (5 rules x 2 samples = 10 checks, from the run in this build, see below):
- rule 1 `same-input-same-output`: passed on both pages.
- rule 2 `no-network`: passed on both pages.
- rule 3 `malformed-input-is-changed-format`: passed on both pages for the sub-cases "empty body" and "wrong content type". Sub-case "truncated JSON": NOT APPLICABLE (see below).
- rule 4 `no-naive-datetimes`: passed on both pages.
- rule 5 `records-validate`: passed on both pages.

**Not applicable: rule 3, sub-case "truncated JSON".** Why: the kit builds this sub-case only when the sample's extension is `json` (`_truncated_json_body` in `tests/contract_kit/rules.py`), and the chosen samples are `.html`. The JSON samples cannot be used instead because they are not fixtures pages. Evidence: the test `test_every_defined_rule_runs_and_the_not_applicable_case_is_listed` records the sub-cases the kit really built for each page (exactly "empty body" and "wrong content type") and compares them with the three sub-cases the kit knows minus the listed one. The nearest real behavior for an HTML page, a page cut off, is covered by the A07b-3 tests (`test_flashscore_fixtures_truncation.py`), not by the kit.

**Tests.** (1) The kit on each real page, separate ids. (2) Both leagues covered, `checks == rules x samples`. (3) The kit's rules equal the five expected (number and name): a rule added or dropped fails the test. (4) A recording copy of every rule shows each rule ran once on each page, and the not-applicable list is explicit with a reason. (5) MADE UP check of the check: a run with a rule dropped is detected. (6) The real `fixtures_*` files have the same hashes before and after the kit run, and equal to the SHA-256 recorded in Build 20. Tests skip with a reason if a real page is absent; in this build 0 skipped.

**Real output of checks.** Environment: Python 3.13 and `ruff 0.16.9` were available; NO internet, so `uv sync --locked` failed (DNS error) and the locked packages (pytest-asyncio, curl_cffi, structlog, tenacity, fastapi, psycopg, selectolax) are not installed. pydantic 2.13.5, pytest 9.1.1 and mypy are installed (not the locked versions).
- `uv sync --locked`: FAILED (no internet), NOT run successfully.
- `ruff format .`: 172 files left unchanged (new file already formatted). `ruff format --check .`: passes through that run (NOT run through `uv`).
- `ruff check .`: 1 error, in a file this build did not touch: `tests/unit/test_flashscore_fixtures_sanity.py:234` (rewrite `MAX_KICKOFF_DISTANCE == timedelta(days=365)`, a rule of this ruff 0.16.9, which may not be the locked version). Not changed here (no earlier test or ruff setting may change). Please check with the locked ruff. The new file has no ruff error.
- `uv run mypy .`: NOT run. A run on the new file with throwaway stand-ins for missing packages gave only errors from the stand-in `structlog`, none in the new file.
- `uv run pytest`: NOT run with the locked toolchain. With throwaway stand-ins (outside the project) for structlog: the new file 8 passed, 0 skipped; the Flashscore, contract-kit, parse-contract and record test files: 866 passed, 3 failed. The 3 failures are `async` tests that need the missing pytest-asyncio (`test_real_sample_through_the_replay_fetcher[...]` x2, `test_the_kit_can_be_called_from_inside_a_running_event_loop`); they are not related to this build. The whole suite could not be collected (fastapi, psycopg missing).
- `uv run python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run (fastapi missing).
- Sample files: SHA-256 of all `tests/fixtures/flashscore` files before and after are identical (`diff` empty), and equal to the Build 20 list.

**Not verified.** Everything marked NOT run, above all the full rule 4 line on the locked toolchain, the 3 async tests, `/health`, and whether the locked ruff accepts `test_flashscore_fixtures_sanity.py:234`.

**Decisions and assumptions.**
- The test imports `_damaged_responses` from the kit (a private name) only to read which rule 3 sub-cases the kit built; the kit file is not changed.
- Only the two HTML pages are chosen samples; the JSON files are not fixtures pages.
- The pinned hashes in the new test come from Build 20 and equal the received files.

**Open problems / questions.**
1. The kit, `ruff check` and the async tests must be confirmed on the owner's locked toolchain (rule 4 line).
2. Earlier open items (empty 200 body, `league_name`, status `3`, far kickoff as warning or error, a record without `AA` counted as skipped) are unchanged.
3. Parts 2 (size and memory) and 3 (determinism, closing checks, A07b summary) are still to do.

### A07b part 4.2: size and memory of `parse_fixtures` (build_18_4_2)

**What changed.** New `tests/unit/test_flashscore_size_and_memory.py` (6 test cases) and this section. No change to `src/`, to `tests/contract_kit/` (`runner.py` untouched), to any real sample, to CLAUDE.md, to `pyproject.toml` or to any foundation file. The measurements found no bug, so there is no parser change. No new dependency.

**How measured.** Chosen samples: the two real HTML fixtures pages (the JSON files hold no match). The raw body is read from the file BEFORE the measurement starts. Time: `time.perf_counter` around one `parse_fixtures` call, WITHOUT tracemalloc (tracemalloc slows Python). Peak memory: a separate run under `tracemalloc` (`reset_peak()` right before the parse, peak read right after, so only the parse is counted; `gc.collect()` before starting). One warm-up parse was done first. Numbers come from: Python 3.13.18, Linux 6.18 x86_64, 2 vCPU Intel Xeon 2.3 GHz, 8 GB RAM (a cloud container, not the 512 MB host and not the owner's Windows PC). Numbers differ per machine; only the order of magnitude carries over.

**Single-run measurement, largest sample.** Largest by bytes of the chosen samples: `fixtures_na_20261129-091451.html` (Premier League), 521,354 bytes, 110 fixtures returned. 5 repeated single runs:

| | min | median | max |
|---|---|---|---|
| time | 0.00205 s | 0.00211 s | 0.00216 s |
| peak traced memory | 267,215 B | 267,215 B | 267,215 B |

The memory peak is identical in all 5 runs (about 261 KiB, about half the size of the page): the parse is deterministic in allocations.

**Repeated-run measurement (20 parses in a row, one process, same sample).**
- Peak of the whole series: 276,703 B (about 1.04 times one parse: no growth of the peak).
- Traced memory still held after `gc.collect()`: after run 1 = 8,396 B; after run 20 = 9,538 B. Difference +1,142 B (the same in two runs of the series).
- Extra check (not in the tests): the same loop with 200 and 2,000 runs held 18,270 B after 200 and 12,702 B after 2,000. It does not grow with the number of runs.
- Result: NOT accumulating. The ~1 KB difference is interpreter and tracemalloc bookkeeping, about 0.4 % of one parse peak. Had the parse result been kept, 19 runs would hold about 5 MB.

**Per-sample table** (every chosen real sample; time is the median of 5 timed runs, memory the peak of a tracemalloc run):

| sample | bytes | fixtures | seconds | peak memory (bytes) |
|---|---|---|---|---|
| `fixtures_na_20261129-091451.html` (Premier League) | 521,354 | 110 | 0.0021 | 267,215 |
| `fixtures_na_20261130-202219.html` (La Liga) | 477,643 | 120 | 0.0023 | 290,780 |

The La Liga page is smaller but has more fixtures, so it uses a little more memory and time: cost follows the number of fixtures, not only the bytes. Both are tiny next to the 512 MB host (the peak is about 0.05 % of it).

**Tests** (all offline, in `tests/unit/test_flashscore_size_and_memory.py`):
1. Largest sample: time under 10 s and peak under 50 MB, plus the same number of records in the timed and the traced run.
2. The largest sample is the one measured here (name, 521,354 bytes, 110 fixtures): a changed sample or a changed fixture count is noticed.
3. 20 runs: held memory after run 20 minus after run 1 is at most 1 MiB, and the series peak is under 50 MB.
4. Largest-sample selection checked against an independent listing (`os.scandir` / `stat`, not reading the files), and unique.
5. MADE UP files of known sizes: the selection function picks the biggest in any order, errors on an empty list and on a tie.
6. The real `fixtures_*` files have the same SHA-256 before and after the parse and measurement runs, and equal to the Build 20 hashes.
Tests that need a real sample skip with a reason when it is absent; in this build 0 skipped. The tests print nothing and use no sleeps.

**How the limits were chosen.** Also written in the test file comment.
- Peak memory limit 50 MB: about 190 times the measured peak (the task: at least 50 times, never above 100 MB), a tenth of the host.
- Time limit 10 s: thousands of times the measured 2.1 ms (the task: at least 50 times, never below 5 s). A slow, busy machine cannot trip it.
- Retained-memory margin 1 MiB: about 900 times the measured +1.1 KB, so noise cannot trip it; a leak of even a tenth of one parse peak per run (about 27 KB x 19 runs) would.

**Real output of checks.** Environment: Python 3.13 and `ruff` were available; NO internet, so `uv sync --locked` failed (DNS error, same as the last build) and the locked packages (structlog, tenacity, fastapi, psycopg, curl_cffi, selectolax, pytest-asyncio) are not installed. The tests were run with throwaway stand-ins for `structlog` and `tenacity` kept OUTSIDE the project.
- `uv sync --locked`: FAILED (no internet), NOT run successfully.
- `ruff format .`: 173 files left unchanged after the final edit; `ruff format --check .`: 173 files already formatted (plain `ruff`, NOT through `uv`).
- `ruff check .`: 1 error, the same one as in build_18_4_1, in a file this build did not touch: `tests/unit/test_flashscore_fixtures_sanity.py:234` (`MAX_KICKOFF_DISTANCE == timedelta(days=365)`, a rule of the ruff version here, which may not be the locked one). Not changed (no earlier test may change). The new file has no ruff error.
- `uv run mypy .`: NOT run with the locked toolchain. Plain mypy reports 91 errors in 24 files, all from the missing packages (import-not-found and what follows from it); the new file has none.
- `uv run pytest`: NOT run with the locked toolchain; the whole suite cannot be collected (fastapi, psycopg missing). The new file alone: 6 passed, 0 skipped. The Flashscore, contract-kit, parse-contract, record and real-sample test files together: 871 passed, 3 failed, 0 skipped. The 3 failures are the same async tests as in the last build (they need the missing pytest-asyncio); not related to this build.
- `uv run python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run (fastapi missing).
- Sample files: SHA-256 of all files in `tests/fixtures/flashscore` before and after are identical (`diff` empty) and equal to the Build 20 list.

**Not verified.** Everything marked NOT run, above all the full rule 4 line on the locked toolchain, the 3 async tests, `/health`. Also: the numbers on the real 512 MB Render host (only this container was measured); behaviour on a page larger than the two saved ones (no larger real sample exists); memory of the whole service (only the parse call was traced, not the fetch, the database or the API); peak process memory (RSS), because tracemalloc counts only Python allocations.

**Decisions and assumptions.**
- Time and memory are measured in separate runs, because tracemalloc slows the parse down.
- "Chosen samples" are the two HTML pages (same as part 4.1); the JSON files are not fixtures pages.
- The test limits are far from the measurements on purpose; they catch a gross regression (a copy of the page per fixture, a kept result, a runaway loop), not small changes.
- The measured values (name, bytes, fixture count) are pinned in a test, so a replaced sample is noticed and the log has to be redone.

**Open problems / questions.**
1. The rule 4 line, the one `ruff check` error and the 3 async tests must be confirmed on the owner's locked toolchain.
2. Optional, for A11: measure peak RSS of the whole service on the Render host.
3. Earlier open items (empty 200 body, `league_name`, status `3`, far kickoff as warning or error, a record without `AA` counted as skipped) are unchanged.
4. Part 3 (determinism, closing checks, A07b summary) is still to do.

### A07b part 4.3: determinism, closing checks and A07b summary (build_18_4_3, build_18)

**What changed.** New `tests/unit/test_flashscore_determinism.py` (17 test functions, 30 cases) and `tests/unit/test_flashscore_closing_checks.py` (14 test functions, 62 cases). One minimal bug fix in `src/fanfeed/sources/flashscore/fixtures_reader.py` with a regression test (below). This section. No other change to `src/`, to `tests/contract_kit/` (`runner.py` untouched), to any earlier test file, any real sample, CLAUDE.md, `pyproject.toml` or any foundation file. No new dependency, no new parser rule.

**Bug found by the closing checks, fixed, with a regression test.** When the `fixtures` feed was not valid UTF-8, the reader raised its typed error with `from None`. That hides the cause when the error is printed, but the Python `UnicodeDecodeError` stayed reachable as `__context__` of our error, and that exception holds the whole feed bytes (its `repr` shows them). The A06b contract says an error "never holds the body or a piece of it", so this was a real (small) leak. Fix: the decode error is caught, and our error is raised AFTER the `except` block, so nothing is chained. Same error type (`SourceFormatError`), same text, `__cause__` still None (the earlier reader test that checks this is unchanged). Regression tests: `test_the_utf8_error_carries_no_other_exception_and_so_no_body_bytes` and the "feed is not UTF-8" case of `test_no_error_message_holds_body_text`. Both FAIL with the old code and pass with the fix (checked in this build by putting the old code back for a moment).

**Determinism result.** For BOTH real pages (EPL 110 fixtures, La Liga 120):
- the same response parsed twice, a byte-copy of it, and the bound `partial` form give equal results, also equal by one SHA-256 over every field of the result;
- 3 orders of the same job list (each sample 3 times): original, reversed and one fixed shuffle (`random.Random(20261204)`, a test checks the shuffle really differs from the original and the reversed order) give the baseline result for every job;
- a different working directory (`monkeypatch.chdir` to temporary folders): equal;
- changed `TZ`: APPLIED on this platform (Linux has `time.tzset`). Four POSIX rules that need no time zone database (`UTC0`, `IST-5:30`, a US rule, a New Zealand rule); each change is proved by `time.timezone`, the result is equal, and every kickoff and `fetched_at` has offset 0. On Windows `tzset` does not exist: the test then reports NOT APPLICABLE with its reason (`TZ_NOT_APPLICABLE_REASON`), and a second test checks that this sub-check is never dropped silently. So on the owner's Windows PC this sub-check will show as skipped (2 cases) with that reason: expected, not a failure;
- other environment values (`LANG`, `LC_ALL`, `LC_TIME`, `PYTHONHASHSEED`, `PYTHONIOENCODING`, `PYTHONUTF8`, a made-up one): equal, and parsing does not write the environment;
- random seed (three seeds): equal, and the global generator state is unchanged by a parse;
- clock (`time.time`, `monotonic`, `perf_counter` replaced by year 2100 and year 1970): equal, no warning;
- fixed `fetched_at` (made up, with microseconds, once in UTC and once written with a +05:30 offset): the result carries exactly that value (`is` the response's value), every record has that instant in UTC; the same instant in two offsets gives equal records; a different value changes nothing but `fetched_at`;
- the response is not changed: url, status, headers (same dict, same content), body (same object, same SHA-256), `fetched_at`, `elapsed_ms` and `redirects` before and after, for a good parse and for a failing one.
Result in the stand-in run: 30 passed, 0 failed, 0 skipped. NOT run with real pytest.

**Allowed error types (the contract's).** A06b (`parsing.py`, `fetch_and_parse.py`): a parser raises `SourceFormatError` (or a subclass) for data it cannot understand, and `SourceEmptyResultError` for an empty answer where data is needed. Both are `SourceError`s and pass through `parse_response` unchanged. The kit (rule 3) demands `SourceFormatError` for damaged input. Every typed error `parse_fixtures` can raise:
- `SourceEmptyResultError`: HTTP 204.
- `SourceFormatError` (exactly this class): empty or whitespace body on a 200; content type not HTML; marker not found; "does not start with its data"; feed has no end (a cut); feed not valid UTF-8; no `KEY÷value` field; page cut (no closing `</html>`).
- `FieldValueError` (subclass of `SourceFormatError` and `ValueError`): missing, blank or non-text AE, AF, PX, PY, AA.
- `FixtureEntryError` (subclass of `SourceFormatError` and `ValueError`): step `status` (AB missing or not in the table), step `kickoff` (AD missing or bad; its cause is a `KickoffValueError`, also a `SourceFormatError`), step `record` (home equals away; a record the model refuses, see "Not reachable" below).
- `UnknownLeagueError` (plain `ValueError`, NOT a `SourceError`): a wiring mistake (a league key that is not configured), not a data problem. Called through `parse_response` (what an adapter does) it becomes a `SourceFormatError` (that function turns `ValueError` into the changed-format error). Called directly it stays a `ValueError`. This is the one raise outside the contract's two types; it is by design since A07a part 4, tested, and listed as an open point below.
Tests: `test_every_kind_of_parser_error_is_an_allowed_type` triggers 22 kinds (exact type, step or field, and the same type through `parse_response`); `test_the_raise_statements_of_each_parser_module_are_the_listed_ones` reads the `raise` statements of the parse path (`fixtures_parser`, `fixtures_reader`, `fields`, `kickoff`, `status_mapping`, `config`, `parsing`) with `ast` and fails if a new kind of raise appears; `test_every_listed_raise_in_a_data_module_is_an_allowed_type` checks the list against the allowed set. `config.py` (UnknownLeagueError and checks that run at import) and `parsing.py` (the `ParseResult` self-checks, `ValueError`/`TypeError`, only a parser bug could raise them) are listed apart as "not data errors".
**Not reachable by data:** the `record` step's "the record was refused" branch (the model refusing values after all earlier checks passed) could not be triggered with any body, so it has no test. Its error is chained from pydantic's `ValidationError` (`from error`), and a `ValidationError` repeats input values in its text. `parse_response` avoids chaining for exactly that reason. This branch was NOT changed (it could not be tested with real pydantic here); see the open risks.

**Closing check: no body text in messages and warnings.** For each of the 22 error kinds a MADE UP response holds a unique marker (`ZZ-MARKER-...-MUSTNOTAPPEAR`, 47 characters) in the page text, the league header, the round, the team names, the URL or a header (as the kind allows). The test proves the marker is inside the response and then checks `str`, `repr`, `args`, `.message` and the whole chain of causes and contexts: no marker, no first 28 characters of it, no `¬`, no `÷` (apart from the fixed words "KEY÷value"), no `cjs.initialFeeds`, no `<script`. Exact message text is pinned for three kinds. For warnings: one made-up page with a duplicate id, a kickoff 400 days after and 400 days before `fetched_at`, and two extra skipped records that hold the marker: exact warning lines (positions, id, day counts), `skipped` = 4, none holds the marker.
**What the parser DOES show of the data (found, not changed):** short values, cut to 30 characters by earlier decisions: the match id in the duplicate warning (A07b-1, its exact text is pinned by earlier tests), the raw status in the "not in the status table" error (A07a) and the first 30 characters of a bad kickoff value (A07a). Three tests put the 47-character marker in exactly those fields: the shown part is at most 30 characters and the whole marker, and its first 28 characters, never appear. So "no body text" holds as "no body text apart from these three short, capped values". Whether even these should go is an owner decision (open point 5).

**Earlier test files (count per file before and after this build).** The earlier files were NOT edited: SHA-256 of all 14 files (A07, A07a, A07b-1 to A07b-4.2 and `test_parse_result_notes.py`) is identical before and after (`sha256sum -c`: 14 OK). Counts come from the stand-in runner below (NOT real pytest); before and after are the same. Passed / failed: status_mapping 32/0, kickoff 24/0, kickoff_hardening 144/0, kickoff_invariants 46/0, fields 110/0, fixtures_parser (A07a-4) 39/0, fixtures_hardening (A07b-1) 48/2, fixtures_sanity (A07b-2) 196/2, fixtures_truncation (A07b-3) 29/2, contract_kit (A07b-4.1) 8/0, size_and_memory (A07b-4.2) 6/0, fixtures_reader 34/0, config 14/0, parse_result_notes 5/0. The 6 failures are the digest tests (they need real pydantic to make the records' JSON; known since build_18_2 and unchanged). The fixtures_reader file also gave a "coroutine never awaited" warning for its async test (no pytest-asyncio here): not counted as a failure by the stand-in, a limit of the stand-in. New files: determinism 30 passed, closing checks 62 passed, 0 skipped (TZ applied). Test functions per file, counted by reading the files: parser 20, hardening 26, sanity 23, truncation 20, contract kit 6, size and memory 6, new determinism 17, new closing checks 14.

**Real samples unchanged.** SHA-256 of all files in `tests/fixtures/flashscore` before and after all runs (`diff` empty): `fixtures_na_20261129-091451.html` `4bd8a987...5076`, `fixtures_na_20261129-091452.json` `08a2adca...eaae`, `fixtures_na_20261130-202219.html` `a5da13d2...fc74`, `fixtures_na_20261130-202221.json` `c1bd6426...76ce0`, `_notes.md` `b26ce948...`. Same as the Build 20 list. Two new tests also compare the hashes before and after their runs, and the session guard in `conftest.py` still runs.

**Real output of checks.** Environment: Python 3.12.3 only; NO internet (`uv sync --locked` fails: DNS, it cannot even download Python 3.13); no pydantic, pytest, ruff, mypy or any locked package installed, and pip cannot download them. This is worse than the last builds (they had Python 3.13, ruff and pydantic).
- `uv sync --locked`: NOT run successfully.
- `uv run ruff check .`: NOT run. `uv run ruff format .` and `ruff format --check .`: NOT run. The new files were written by hand in the project's style (no line over 100 characters, checked with a script; double quotes; imports sorted by hand). That is not ruff: they MAY need `uv run ruff format .` (the owner's rules ask for it after every change; I could not do it). The `ruff check` error at `tests/unit/test_flashscore_fixtures_sanity.py:234` seen in builds 4.1 and 4.2 (a rule of a newer ruff) is still unconfirmed.
- `uv run mypy .`: NOT run. The new code is annotated; one risk: `time.tzset` is read with `getattr(time, "tzset", None)` so mypy on Windows does not complain.
- `uv run pytest`: NOT run (no passed or skipped counts from the real toolchain). What WAS run: the new files and all earlier Flashscore files with throwaway stand-ins for pydantic, structlog, curl_cffi, tenacity and a mini test runner, all kept in `/tmp`, outside the project. They are not pytest and not pydantic: they show that the logic of the tests holds, not that real pytest passes.
- `uv run python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run (fastapi not installed).

**A07b summary (parts 1 to 4.3).**
Rules built (all in `fixtures_parser.py`, module text has them in full):
1. Part 1 (build_18_1): HTTP 204 gives `SourceEmptyResultError`; an empty or whitespace 200 body gives `SourceFormatError`; a non-HTML content type gives `SourceFormatError` (a missing header is accepted); a feed with zero matches is a valid empty result (tested with a made-up page only); a duplicate match id keeps the first and drops the later ones with one warning each; skipped non-fixture records are counted in `ParseResult.skipped` (2 per real page). `ParseResult` got the optional `skipped` and `warnings`.
2. Part 2 (build_18_2): required fields AA, AD, AB, AE, AF, PX, PY (a missing one names position and field or step); kickoff more than 365 days from `fetched_at` is a warning; home equal to away is `FixtureEntryError` step `record`; garbage input (random bytes, `null`, `[]`, `{}`, nesting, non-UTF-8) ends in `SourceFormatError`, no recursion, nothing to guard.
3. Part 3 (build_18_3): truncation. A cut inside or before the feed is caught by the reader; a cut after the feed is caught by the missing closing `</html>` (applied only when the body opens `<html`). No count guard (`allEventsCount` is a season total). 34 real cuts plus 1,473 sweep cuts: all typed errors except the cut that only removes the final line break (harmless).
4. Part 4.1 (build_18_4_1), contract kit, 5 rules x 2 pages = 10 checks, all passed in the stand-in run: rule 1 `same-input-same-output`, rule 2 `no-network`, rule 3 `malformed-input-is-changed-format` (sub-cases "empty body" and "wrong content type"; "truncated JSON" NOT APPLICABLE for an HTML sample, reason in the test), rule 4 `no-naive-datetimes`, rule 5 `records-validate`.
5. Part 4.2 (build_18_4_2), measurements (this container, not the 512 MB host): largest sample 521,354 bytes, 110 fixtures, about 2.1 ms and 267 KB peak traced memory per parse; La Liga 477,643 bytes, 120 fixtures, about 2.3 ms and 291 KB; 20 parses in a row hold +1.1 KB (no accumulation). Limits in the tests: 50 MB, 10 s, 1 MiB.
6. Part 4.3 (this build): determinism result and closing checks above; one small leak fixed (UTF-8 error context).

**What was NOT verified.** Everything marked NOT run, above all the rule 4 line on the locked toolchain (ruff format of the two new files, ruff check, mypy strict, real pytest counts, the async tests, the 6 digest tests on real pydantic), the samples `check` command, `/health`. Also: the TZ sub-check on Windows (not applicable there); the `record`-refused branch (not reachable); behaviour on live pages (only two saved pages exist).

**Open risks of A07b.**
1. A complete answer whose `fixtures` feed is a shorter window than the site holds is NOT detectable (no anchor; `allEventsCount` is a season total). Truncation limit found in A07b-3. Option for A11: compare the fixture count with the previous good parse.
2. Rule 10b needs `<html` in the body; a body without it is checked only for cuts inside the feed.
3. Only one status code (`1`) is known for the `fixtures` feed; any other value raises and the whole page fails (no unknown status can be expressed).
4. The chained `ValidationError` of the `record` step (not reachable, not tested) repeats input values; `from None` after the `except` block would remove it. Not changed here because it could not be tested with real pydantic.
5. Three short values are shown (cut to 30 characters): match id, raw status, bad kickoff value.
6. The whole A07b stack was never run together on the locked toolchain: only stand-ins, in every A07a/A07b build.

**Decisions and assumptions.**
- The allowed set is `SourceFormatError` (with subclasses) and `SourceEmptyResultError`; `UnknownLeagueError` is treated as a wiring mistake, listed apart.
- The static `raise` scan lists the parse path modules; a new kind of raise there fails the test on purpose.
- The leak was fixed in the reader (not worked around in the test), because the contract forbids body content in errors.
- On Windows the TZ sub-check reports NOT APPLICABLE through `pytest.skip` with its reason (it shows in the skipped count), and another test pins that rule.
- POSIX TZ strings were used because they need no time zone database.

**Open items for A07c (the adapter).**
1. Build the request (`build_fixtures_url`, `FIXTURES_PAGE_HEADERS`) and the adapter with `fetch_and_parse` and `partial(parse_fixtures, league_key=...)`; registry entry; smoke test.
2. Decide how `UnknownLeagueError` is handled (the adapter should never pass an unconfigured key; `parse_response` would turn it into a format error).
3. The Flashscore request headers are UNVERIFIED (no plain request was ever tried).
4. Owner decisions still open: unknown status (a new `MatchStatus` member or the loud error), what `league_name` holds, status `3`, far kickoff as warning or error, a record without `AA` counted as skipped, empty 200 body (format error or empty-result error), whether the three short shown values should go.
5. Confirm the rule 4 line, the `ruff check` error at `test_flashscore_fixtures_sanity.py:234`, the digest tests, the async tests and `/health` on the owner's locked toolchain.

### Build 19, prompt A07c-1 (part 1 of 4 of A07c): Flashscore fixtures adapter

**What changed.** New `src/fanfeed/sources/flashscore/adapter.py` (class `FlashscoreFixturesAdapter`) and new `tests/unit/test_flashscore_adapter.py` (30 tests). This section. Nothing else: no registry entry (part 2), no end-to-end replay tests (part 3), no smoke test or edits to docs/07, 08, 09 (part 4), no edit to any earlier file, sample, foundation file, CLAUDE.md or dependency. No change to A06 to A07b behavior.

**What the adapter does.** `FlashscoreFixturesAdapter(fetcher, config=FLASHSCORE_FIXTURES_CONFIG)` takes an injected `Fetcher`. `await adapter.fetch_fixtures(league_key)` builds a `FetchRequest` and returns `fetch_and_parse(fetcher, request, partial(parse_fixtures, league_key=..., config=...))`. `source` is `Source.FLASHSCORE`.

**Request-building rule.** URL = `build_fixtures_url(league_key, config)`; headers = a fresh `config.request_headers()` (the 5 clean headers of A07; the configuration refuses unclean ones, so no cookie, authorization or other secret header can be there); `expect="html"` (the chosen sample kind is the HTML page). No URL, header or field is written in the adapter; a test scans its source for URL-like text and finds none, and another test changes the configuration's base URL and sees the request follow it.

**Error rules.** Nothing is caught, wrapped or hidden. Fetch errors (blocked, cool-down, timeout, and so on) pass through as the same object. Parse errors pass through as the same typed `SourceFormatError` or `SourceEmptyResultError`. An unknown league key raises `UnknownLeagueError` before any fetch (the fetcher is never called). The adapter does no I/O, reads no clock or environment variable, never closes the fetcher, and holds only the fetcher and the immutable configuration (a test checks `vars(adapter)` before and after a call).

**New error type: none.** `UnknownLeagueError` (A07, `flashscore/config.py`, a `ValueError`) is reused. It is not in `domain/errors.py`, and no error there fits: every `SourceError` means "the source answered badly or not at all", and `SourceFormatError` would raise a "format changed" alarm for what is a wiring mistake (the A07b log already treats it that way). The adapter calls `build_fixtures_url` first so the error is raised directly, not turned into a `SourceFormatError` by `parse_response`.

**One signature compromise (needs an owner decision, see open problems).** The A06b `FixturesProvider.fetch_fixtures(self)` takes no argument, but the task needs a league key per call. The adapter has `fetch_fixtures(self, league_key: str | None = None)`: an extra optional argument keeps it a valid `FixturesProvider` (mypy and `isinstance` both pass). Called with no key it raises `UnknownLeagueError("a league key is required; configured: ...")` and fetches nothing. A06b was NOT changed.

**Real output of checks (this container).** Environment: Python 3.13.18, ruff 0.16.9 and mypy 2.3.1 (the lockfile pins ruff 0.17.6 and mypy 2.4.1), pydantic 2.13.5 and pytest 9.1.1 (lock: 2.14.4 and 9.2.0). NO internet, no uv sync possible. NOT installed: pytest-asyncio, structlog, tenacity, curl_cffi, fastapi, selectolax, psycopg.
- `uv sync --locked`: NOT run (no internet).
- `ruff format .`: run with 0.16.9. It reformatted my two new files, and also one earlier file (`test_flashscore_closing_checks.py`, line 87, a quote-style difference between ruff versions). I put that earlier file back exactly as it was (no earlier file is changed). `ruff format --check .` therefore reports that one earlier file with 0.16.9; with the locked 0.17.6 it should pass. NOT confirmed.
- `ruff check .`: one error with 0.16.9, in an EARLIER file (`tests/unit/test_flashscore_fixtures_sanity.py:234`, SIM300). It is the same error noted in A07b, not touched. No error in the new files.
- `mypy` (not the project run): `mypy --ignore-missing-imports` on the two new files: "Success: no issues found in 2 source files" (it checks the `typed: FixturesProvider = adapter` assignment). The full `uv run mypy .`: NOT run.
- `pytest`: not the real command (pytest-asyncio and other packages are missing). With real pytest 9.1.1 and real pydantic, plus a throwaway async runner and a fake `structlog` kept outside the project: `test_flashscore_adapter.py` 30 passed, 0 skipped. All `test_flashscore_*.py` plus registry, fetch_and_parse, replay fetcher, parse contract, contract kit and real-sample guard tests, 1029 passed, 0 skipped (includes the 30 new). The other test files were NOT run (they need the missing packages). Full `uv run pytest`: NOT run.
- `python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run (fastapi missing).
- Real samples: SHA-256 of all 5 files in `tests/fixtures/flashscore` before and after: identical (`sha256sum -c`, 5 OK).

**What was NOT verified.** The whole rule 4 line on the locked toolchain; `ruff format --check` and `ruff check` on ruff 0.17.6; full mypy; full pytest with pytest-asyncio; `/health`; any real fetch (headers still UNVERIFIED against the live site, as before).

**Decisions and assumptions.**
- Reused `UnknownLeagueError` (no new type); the adapter does not wrap it.
- `league_key` is optional in the signature only to fit the no-argument A06b protocol (see above).
- The adapter takes the configuration as an optional second argument (default: the A07 constant) so a test can prove nothing is hard-coded.
- Real sample pages are the body of a made-up fake fetcher in the success tests; the fake is labeled MADE UP. The tests also block `socket.connect` and `getaddrinfo`.

**Open problems.**
1. Owner decision for part 2: `FixturesProvider.fetch_fixtures()` has no league argument, so the registry's consumer cannot ask for a league. Recommended: change the protocol to `fetch_fixtures(self, league_key: str)` in part 2 (it also changes the made-up fakes in `test_source_registry.py` and `test_fetch_and_parse.py`, which would need an edit), or keep the optional argument and let the scheduler pass the key.
2. The ruff version difference above (closing_checks line 87 and the SIM300 error).

### Build 19, prompt A07c-2 (part 2 of 4 of A07c): registry registration

**What changed.** New `src/fanfeed/sources/default_adapters.py` and new `tests/unit/test_flashscore_registration.py` (17 tests). This section. Nothing else: the adapter, `registry.py`, every earlier test, the samples, foundation files, CLAUDE.md and dependencies are unchanged. No end-to-end replay tests (part 3), no smoke test or docs/07, 08, 09 edits (part 4).

**How it is registered.** `register_default_adapters(registry)` builds `FlashscoreFixturesAdapter(registry.fetcher(Source.FLASHSCORE))` and calls the registry's own `register(adapter, [Capability.FIXTURES])`. `build_registry(settings, inner_fetchers, ...)` is `AdapterRegistry.from_settings(...)` (the existing factory: one `ResilientFetcher` per source) followed by that registration. The adapter reuses the registry's Flashscore fetcher, so no second fetcher exists. Registering the same adapter twice on one registry is the registry's `DuplicateAdapterError`. Building twice gives two separate registries, each with the adapter once. Nothing is fetched, no clock, environment variable, cookie or authorization value is read.

**Registry change: none to `registry.py`.** The registry's normal build path (`from_settings`) registers nothing, and the A06b tests require that (one asserts that no adapter is registered after `from_settings`; another registers a made-up Flashscore adapter on such a registry, which would become a duplicate). So registration is a new function beside it, not a change inside it. This is the smallest change that keeps those tests unchanged. The registry still has one mechanism (`register`).

**Real output of checks (this container).** Environment: Python 3.12.3. NO internet; `uv sync --locked` fails (DNS). No pydantic, pytest, ruff, mypy or any locked package is installed, and pip cannot download them. This is the same situation as the A07a/A07b builds.
- `uv sync --locked`: NOT run successfully.
- `uv run ruff check .`, `uv run ruff format .`, `uv run ruff format --check .`: NOT run. The two new files were written by hand in the project style; no line is over 100 characters (checked with a script) and both pass `py_compile`. They MAY need `uv run ruff format .`.
- `uv run mypy .`: NOT run.
- `uv run pytest`: NOT run. No passed or skipped counts exist for the new tests. Not even a stand-in run was possible (pydantic is missing).
- `uv run python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run.
- Real samples: SHA-256 of the 5 files in `tests/fixtures/flashscore` before and after: identical (see the report).

**What was NOT verified.** The whole rule 4 line. Above all: that the new tests pass, that `ResilientFetcher` (block detection on an HTML answer with empty headers) lets the real page through in `test_the_registered_adapter_returns_what_a_directly_built_adapter_returns`, that mypy accepts the `CountingFetcher` subclass, and ruff's import order and format of the new files. Tests that need the real samples skip when the samples are absent (2 of the 17: the registry-versus-direct comparison and the sample-hash test); the count of skips in a real run is unknown.

**Decisions and assumptions.**
- New module instead of editing `registry.py` or `from_settings` (reason above). `registry.py` does not import the adapter, so no import cycle can appear.
- `register_default_adapters` is limited to the fixtures capability with an explicit `[Capability.FIXTURES]`, so it stays correct if the adapter later gains another method.
- Nothing calls `build_registry` yet: the service does not use the registry until A09.
- The private attribute `_fetcher` of the adapter is read in one test to prove that the registry's fetcher is the one used.

**Open problems.**
1. The `fetch_fixtures(league_key)` signature question of part 1 is still open: the registry hands out a `FixturesProvider`, whose method takes no key. A caller must pass the key to the concrete adapter or the protocol must change (owner decision before A09).
2. The ruff version differences noted in part 1 (`test_flashscore_closing_checks.py` line 87, SIM300 at `test_flashscore_fixtures_sanity.py:234`) are still unconfirmed on the locked ruff.
3. If the new tests fail on the owner's machine, the likeliest cause is the block-detection point above; the fix would be in the test's fake answer, not in the registration.

### Build 19, prompt A07c-3 (part 3 of 4 of A07c): end-to-end replay tests and the ruff fix

**What changed.** New `tests/unit/test_flashscore_replay_end_to_end.py` (27 tests) and ONE edit to an earlier test: `tests/unit/test_flashscore_fixtures_sanity.py` line 234, `assert MAX_KICKOFF_DISTANCE == timedelta(days=365)` became `assert timedelta(days=365) == MAX_KICKOFF_DISTANCE` (the SIM300 fix, same meaning, no test deleted). The adapter, the registration, every other earlier test, the samples, foundation files, CLAUDE.md, pyproject.toml (no ruff setting touched) and dependencies are unchanged. No bug was found, so no source change.

**What the end-to-end tests cover.** The adapter is served by `ReplayFetcher` with the REAL pages, for both leagues (the chosen samples are the two HTML fixtures pages; the JSON samples are not used by the adapter):
- the adapter result equals `parse_fixtures` called directly on a raw response written out by hand (source, url, status 200, content type `text/html`, body, `fetched_at` = the capture time from the file name and `_notes.md`); source, `fetched_at` and body SHA-256 are checked too;
- the record count (110 and 120) equals an independent count: the number of `AA÷` keys between the backticks of the `fixtures` feed, counted at run time on the file (comment in the test says how); skipped is not part of it (2 header records per page, as in A07b);
- the `ReplayFetcher` receives the configured request: the replay serves ONLY the exact URL of the league, so a wrong URL would fail with `ReplayError`; the URL is also compared with the URL written in `_notes.md`; headers equal the configuration's, `expect` is `html`, no cookie or authorization header;
- the same run through `build_registry` (`ResilientFetcher` around the `ReplayFetcher`; the other sources get a fetcher that fails the test if used): result equals the direct adapter result, and no other source was asked to fetch;
- errors: made-up empty body, made-up wrong content type (a JSON body in a `.json` sample), and two truncated copies of each real page (inside the feed and after the feed, before `</html>`) give `SourceFormatError` with the same text as calling the parser directly; no team name of the page, no body text and no header value appears in the message. A copy that lost only the final line break still gives the full result (control). A made-up 204 answer shows the adapter passes `SourceEmptyResultError` through, because `ReplayFetcher` always answers 200;
- nothing reaches the network (socket guard; a fetcher that fails if reached, with a call counter); real sample files are hashed before and after (module fixture over all five files) and the two pages are compared with the SHA-256 recorded in this log.
Made-up samples are written only to pytest's temporary folder, never under `tests/fixtures`.

**Ruff version used: NOT 0.17.6.** `uvx ruff@0.17.6 --version` FAILED in this container (no internet, DNS error). Only ruff 0.16.9 is installed. Per the ruff fix rules, no check below is reported as the locked-ruff check.
- `uv sync --locked`: NOT run (no internet).
- `uv run ruff check .`, `uv run ruff format .`, `uv run ruff format --check .`: NOT run as the project command. Stand-in with 0.16.9 (NOT the check): `ruff check .` "All checks passed!" (the SIM300 error of earlier builds is gone). `ruff format --check .` reports 1 file: `tests/unit/test_flashscore_closing_checks.py` line 87 (quote style: 0.16.9 wants double quotes with an escaped quote; the file has single quotes). I did NOT change that file, as in build 19_1. The new test file was formatted with 0.16.9 and has no quote that could differ.
- What ruff changed: nothing in earlier files. In the new file, `ruff format` (0.16.9) re-wrapped a few lines.
- `uv run mypy .`: NOT run. Stand-in: `mypy --ignore-missing-imports` on the new file and the edited sanity file: "Success: no issues found in 2 source files".
- `uv run pytest`: NOT run (pytest-asyncio, structlog, fastapi, curl_cffi and others are not installed). Stand-in with real pytest 9.1.1 and real pydantic, plus a throwaway async runner and a do-nothing structlog kept outside the project: new file 27 passed, 0 skipped; all `test_flashscore_*.py`, registry, fetch_and_parse, replay fetcher, parse contract, contract kit and real-sample tests: 1073 passed, 2 skipped (the two skips are the rubiscore and scores365 replay checks: no samples for those sources yet). Other test files NOT run.
- `python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run (fastapi missing).
- Real samples: SHA-256 of the 5 files in `tests/fixtures/flashscore`, compared with the files inside the received zip: identical.
- The owner's `git status --short` output was NOT pasted (the prompt had nothing under it), so the file that ruff reformats on the owner's machine is unknown. The likeliest candidate is `tests/unit/test_flashscore_closing_checks.py`, because it is the one file where ruff versions disagree here, but this is a guess and was not confirmed.

**What was NOT verified.** The whole rule 4 line on the locked toolchain (ruff 0.17.6, mypy 2.4.1, pytest-asyncio); that the zip is format-clean for 0.17.6; `/health`; any real fetch (headers are still UNVERIFIED against the live site).

**Decisions and assumptions.**
- The "chosen" real samples are the two HTML pages: the adapter only requests HTML.
- `ReplayFetcher` gives 200 and the capture time from the file name, so the 204 case is tested with a made-up fetcher instead.
- Made-up samples go to pytest's temporary folder because `ReplayFetcher` serves files; nothing is added under `tests/fixtures`.
- Comparisons are written with the variable first and the literal or call second; the constant-on-the-left form appears only in the SIM300 edit.

**Open problems.**
1. The ruff version problem is unsolved from the builder's side: it can only be settled by running the owner step below with the locked ruff, and by pasting `git status --short`.
2. The `fetch_fixtures(league_key)` signature question from part 1 is still open (owner decision before A09).

### Build 19, prompt A07c-4.1 (part 1 of 2 of A07c-4): opt-in smoke test and its offline guard tests

**What changed.**
- New `tests/integration/test_flashscore_smoke.py`: ONE opt-in smoke test (`test_flashscore_fixtures_real_world_smoke`). It is skipped unless the environment variable `FANFEED_SMOKE_FLASHSCORE` is exactly `1` (unset, empty, `0`, `true`, ` 1` and every other value skip it, with the reason shown). When switched on it builds the real `CurlFetcher`, wraps it in a `ResilientFetcher` and hands that to `FlashscoreFixturesAdapter`, then asks for each configured league once.
- New `tests/unit/test_flashscore_smoke_guard.py`: the offline guard tests (50 test cases counted by hand, see below).
- One small edit to `tests/integration/conftest.py`: the constant `SMOKE_TEST_FILE` (one name) became `SMOKE_TEST_FILES` (a set of two names: `test_fetch_smoke.py` and `test_flashscore_smoke.py`). Without this edit the conftest would have skipped the new smoke test with the DATABASE reason, because it skips every file in `tests/integration` except the named smoke file. This is a test-setup change, not a change of any A06 to A07c-3 behavior; a guard test covers it.
- Unchanged: the adapter, the registration, every end-to-end test, every earlier test, the real samples, `pyproject.toml` (no ruff setting touched), dependencies (none added), foundation files, CLAUDE.md, docs/07, docs/08 and docs/09. No bug was found, so no source change and no regression test were needed.

**Rules of the smoke test.**
- At most one request per league. The policy is the default Flashscore policy from `Settings()` with `max_attempts` set to 1 (`smoke_policy()`), so the retry layer makes no second try, and the file has no retry loop. After the first error the test stops, so the second league is not asked and a block is not hammered (D12).
- It prints only counts (`<league>: N fixtures, M entries skipped`) and the first three fixtures per league (home team, away team, kickoff time). It never prints a body, a header or an address.
- No address is in the file: the leagues and their addresses come from `FLASHSCORE_FIXTURES_CONFIG`.
- No credentials of any kind are read or printed. The only environment variable the file reads is the switch.
- A fetch or parse error fails the test with `<league>: <ErrorType>: <short message>` (the message goes through `safe_description`, at most 200 characters, no body text). An error that is not a typed source error (a bug) is not hidden.
- Checks: more than zero fixtures per league; every kickoff timezone-aware UTC; MOST kickoffs in the future, where "most" means MORE THAN HALF of them are after the `fetched_at` of that answer (`future * 2 > total`).

**What the guard tests prove (all offline; no real request is possible).**
- The skip condition: for 11 values that are not `1` the file's skip mark is true and its reason names the variable; for `1` it is false (the file is imported with `monkeypatch.setenv` and `monkeypatch.delenv`, once per value). Three of those values (unset, `0`, `true`) are also run through a REAL pytest in a child process, which must report `1 skipped` with the reason and no pass or fail. The value `1` is never run, only evaluated and collected.
- The file source has no URL-like text, no cookie, authorization, bearer, key, password, secret or token word, no configured host, address or league path, and no environment variable other than the switch.
- Importing the file starts nothing (socket calls and the curl session factory are replaced by recorders; none is called). Collecting it in a child process with the switch at `1` and a socket guard also starts nothing, and finds exactly the one smoke test.
- The smoke functions, run with test doubles: against the two REAL pages through `ReplayFetcher` (inside a `ResilientFetcher` with the smoke policy) there is exactly one request per league, in the configured order, with the configured URL; the printed output is exactly 2 x (1 count line + 3 fixture lines) and holds none of `<`, the feed key, the feed name, `content-type`, `text/html`, `http`, `www`. A retryable outage (made up) is fetched ONCE, fails with the typed name and message, and the second league is never asked. A junk body (made up) fails with `SourceFormatError` and the made-up body text is not in the message. A network-forbidden fetcher is built into the stack and closed with zero calls, and it fails the test when a fetch reaches it.
- The three checks: made-up records show that 4 of 4, 3 of 4 and 1 of 1 in the future pass and 2 of 4, 1 of 4 and 0 of 4 fail; no fixtures fails; a kickoff with no time zone (built with `model_construct`, which skips validation) fails; the real pages replayed offline pass all three.
- The real samples: a module fixture hashes all five files before and after the module; the two pages are also compared with the SHA-256 recorded in this log. Tests that need a real sample skip with a reason when it is absent: 4 test cases (the one-request/printing test, the replayed-pages test and the two hash cases). Expected with the samples present: 0 of the guard tests skipped; the smoke test itself is always skipped unless the owner switches it on.
- A socket guard (loopback allowed, as in A07c-3) is active in every guard test, in the test process.

**Ruff version used: NONE. Ruff 0.17.6 did NOT run.** `uvx ruff@0.17.6 --version` FAILED in this container (no internet: DNS error). No other ruff was run and none is reported as a check. Therefore NOTHING was formatted or linted by ruff; the new files were written by hand in the project style (double quotes, trailing commas where a call or def is split, import order as ruff's isort sorts it, every line at most 100 characters: checked with a script) and pass `py_compile`. "What ruff changed": nothing, because ruff did not run. They MAY need `uv run ruff format .` (the owner step does it).

**Real output of the checks.**
- `uv sync --locked`: NOT run (no internet).
- `uv run ruff check .`, `uv run ruff format .`, `uv run ruff format --check .`: NOT run.
- `uv run mypy .`: NOT run (no project dependencies installed here, Python 3.13 missing).
- `uv run pytest`: NOT run. No passed or skipped counts exist.
- `uv run python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run.
- What WAS done: `py_compile` of the three edited or new test files (OK); a script that checks line length (at most 100), unused imports (none) and, on the smoke file, URL-like text, credential words and environment variable names (all clean); and a throwaway script, outside the project, that read the two real pages independently of the parser: every one of the 110 and 120 kickoff values is later than the capture time in the file name (110 of 110 and 120 of 120), which is why the replayed-pages test is expected to pass.
- Real samples: SHA-256 of the 5 files in `tests/fixtures/flashscore` before and after this build: identical (see the report).
- The owner's `git status --short` output was NOT pasted (the prompt had nothing under it), so which file ruff reformats on the owner's machine is unknown. The likeliest candidate is still `tests/unit/test_flashscore_closing_checks.py` (a quote-style difference between ruff versions seen in A07c-3), unconfirmed.

**What was NOT verified.** Everything that needs the toolchain: ruff 0.17.6 check and format of the new files, mypy on them, that the 50 guard test cases pass, the skipped count, `/health`. Specifically at risk: the two child-process tests (they start `python -m pytest` and need `pytest-asyncio` and the project installed, as with `uv run`); the `ResilientFetcher` message for the outage test (the test expects the typed name `SourceUnavailableError` to pass through unchanged, as `RetryingFetcher` re-raises it); and that the junk body gives `SourceFormatError` (A07c-3 showed this for empty and wrong-type bodies, not for this exact body). The smoke test itself was never run, and it is the owner's to run: nothing here was fetched from the live site, so the request headers in the configuration remain UNVERIFIED.

**Decisions and assumptions.**
- The skip condition is `value == "1"` exactly, with no trimming, so ` 1` and `1 ` skip.
- `smoke_enabled`, `smoke_policy`, `smoke_fetcher`, `fetch_each_league`, `print_report` and `check_results` are plain functions of the smoke file, so the guard tests can run them with test doubles. The test body only joins them.
- "Future" is measured against the `fetched_at` of the answer, not the clock of the test machine, so the check is the same offline and online.
- The smoke test stops at the first league error. The second league is then not fetched, which is the polite choice after a block.
- The impersonation target is the library default (`FetchConfig()` with no `impersonate`), so no environment variable of the owner is read.
- The guard tests use a network-forbidden fetcher where no data is needed, and `ReplayFetcher` or small made-up fetchers where the test needs an answer; none of them can reach the network.

**Open problems.**
1. The ruff problem is unsolved from the builder's side and stays so until the owner step below runs with the locked ruff and the owner pastes `git status --short`.
2. The `fetch_fixtures(league_key)` signature question (registry versus protocol) from A07c-1 is still open (owner decision before A09).
3. Season end: the "most kickoffs in the future" check can fail for a good reason when a league has almost no matches left (end of season). If it fails, look at the printed fixtures before suspecting the adapter.

### Build 19, prompt A07c-4.2 (part 2 of 2 of A07c-4): docs edits and closing summary of A07c and A07

**What changed.** Docs only. No code, no test, no sample, no `pyproject.toml`, no dependency, no CLAUDE.md, no other foundation file. Edits, one by one:
1. `docs/08_DECISIONS_LOG.md`: five new rows after D22, no existing row changed or renumbered.
   - D23: Flashscore is the source for fixtures [OWNER] (the tag is from the prompt; D2 already names Flashscore as primary).
   - D24: the chosen sample kind (the HTML fixtures page, the `fixtures` feed, both leagues; the JSON data file holds no match). Taken from the "Build 20" section of this log.
   - D25: parser rule, duplicates (A07b part 1).
   - D26: parser rule, truncation, with its known limit (A07b part 3).
   - D27: parser rule, sanity checks (A07b parts 1 to 3: far kickoff is a warning, home equal to away, required fields, unknown status raises).
   D25, D26 and D27 say in their "Why" column that they are builder choices of A07b, not yet confirmed by the owner, because the A07b sections of this log say the owner has not decided them. No decision was invented: every statement in the five rows comes from an earlier section of this log.
2. `docs/09_OPEN_ITEMS.md`: the row "Which source provides fixtures? (Flashscore proposed) | A07" was found (exactly once) and removed. No other row was touched.
3. `docs/07_ROADMAP_AND_BUILD_PLAN.md`: NOT edited. The rows A07, A07a, A07b and A07c already match what was built (sample study, configuration and reader; status and kickoff mapping into records; hardening and contract kit; adapter, registry and smoke test). The "done when" text of A07c says the smoke test returns fixtures for both leagues; that is still the owner's to confirm (see the smoke test status below), so the row is left as the target it is.
4. This section and the new "Owner steps for next build" at the end of this file.

**Real output of checks: NONE could run.**
- First, the ruff version check: `uvx ruff@0.17.6 --version` FAILED (no internet: `client error (Connect)`, `dns error`). Ruff 0.17.6 did NOT run. No other ruff version was run and none is reported as a check.
- Environment: Python 3.12.3 only (the project needs 3.13), no `pytest`, `ruff`, `mypy`, `pydantic` or `fastapi` installed. `uv sync --locked` FAILED with the same DNS error.
- NOT run: `uv sync --locked` (failed), `ruff check`, `ruff format`, `ruff format --check`, `mypy`, `pytest` (no passed or skipped counts exist), `python -m fanfeed.tools.samples check`, the service start and `/health` 200.
- What ruff changed: nothing, because ruff did not run. Only Markdown files were edited, and ruff does not read them, so no Python file changed in this build.
- The owner's `git status --short` output was NOT pasted (the prompt had nothing under it), so the file that ruff reformats on the owner's machine is still unknown. The likeliest candidate is still `tests/unit/test_flashscore_closing_checks.py` (a quote-style difference between ruff versions, seen in A07c-1 and A07c-3). This is a guess, not confirmed.
- Sample files: SHA-256 of every file under `tests/fixtures` before and after this build: see the report in the reply (`sha256sum -c`).

**What was NOT verified.** The whole rule 4 check line on the locked toolchain. That the docs edits break no test: no test reads docs/08 or docs/09 as far as this log shows (the tests that read this log are the A07a status-mapping tests, which read the first column of the status table in the "A07a part 1" section; that section was not touched), but the real pytest did not run to prove it. `/health`. The smoke test (the owner's to run).

**Decisions and assumptions.**
- D25 to D27 are recorded as they were built, with the owner's confirmation marked as missing, instead of being presented as owner decisions.
- The roadmap was not edited because nothing in its A07 to A07c rows is wrong.
- The zip is named `build_19.zip` as the prompt says.

#### Closing summary of A07c (adapter, registration, end-to-end tests, smoke test)

**What exists now, and where.**
- Adapter: `src/fanfeed/sources/flashscore/adapter.py`, class `FlashscoreFixturesAdapter(fetcher, config)`, method `fetch_fixtures(league_key)`. It builds the request from the configuration (URL, 5 clean headers, `expect="html"`) and calls `fetch_and_parse` with `partial(parse_fixtures, league_key=...)`. It catches and wraps nothing.
- Registration: `src/fanfeed/sources/default_adapters.py`, `register_default_adapters(registry)` and `build_registry(settings, inner_fetchers, ...)`. `registry.py` is unchanged. Nothing calls `build_registry` yet (the service does not use the registry until A09).
- End-to-end replay tests on the two real pages: `tests/unit/test_flashscore_replay_end_to_end.py`.
- Opt-in smoke test: `tests/integration/test_flashscore_smoke.py` (one test, skipped unless `FANFEED_SMOKE_FLASHSCORE` is exactly `1`), plus the offline guard tests `tests/unit/test_flashscore_smoke_guard.py`. `tests/integration/conftest.py` names both smoke files in `SMOKE_TEST_FILES`.
- The SIM300 fix of A07c-3: one line in `tests/unit/test_flashscore_fixtures_sanity.py` (the constant on the right side of `==` became a call on the left).

**Tests that protect A07c** (counts as listed in the earlier sections; they come from stand-in runs or hand counts, NOT from the real `uv run pytest`, which has never run in any A07 to A07c build): `test_flashscore_adapter.py` 30, `test_flashscore_registration.py` 17 (2 skip without the samples), `test_flashscore_replay_end_to_end.py` 27, `test_flashscore_smoke_guard.py` 50 (4 skip without the samples; two of them start a child pytest), `tests/integration/test_flashscore_smoke.py` 1 (skipped by default).

**Smoke test status: written, NOT yet run by the owner.** No smoke test output was pasted, so nothing is claimed about it. It makes at most one request per league and stops at the first error. The request headers in the configuration are still UNVERIFIED against the live site: nothing has ever been fetched from Flashscore. The command is in the "Build 19, prompt A07c-4.1" section's owner step of the previous build (`set FANFEED_SMOKE_FLASHSCORE=1`, then `uv run pytest tests\integration -k flashscore -s -v`, then `set FANFEED_SMOKE_FLASHSCORE=`); run it once, not in a loop. If it fails near the end of a season, look at the printed fixtures before suspecting the adapter (the "most kickoffs in the future" check).

#### Closing summary of A07 as a whole (A07, A07a, A07b, A07c)

**What exists now, and where** (all under `src/fanfeed/sources/flashscore/` unless a path says otherwise):
- `config.py` (A07): league keys `premier-league` and `la-liga`, page URLs, 5 clean headers, tournament and stage ids, `build_fixtures_url`, `UnknownLeagueError`.
- `fixtures_reader.py` (A07): `read_raw_fixture_entries`, the `fixtures` feed of the HTML page to `RawFixtureEntry` values (text as in the sample, markers counted).
- `status_mapping.py` (A07a): only raw `1` is mapped, to `NOT_STARTED`; `3` is seen in `results` and deliberately unmapped.
- `kickoff.py` (A07a): `AD` is read as a 10-digit UTC Unix epoch, with the typed `KickoffValueError`.
- `fields.py` (A07a): id, names, team ids, league key, with `FieldValueError`.
- `fixtures_parser.py` (A07a part 4, A07b): `parse_fixtures`, rules 1 to 10 (empty answer, content type, zero fixtures, duplicates, skipped count, required fields, far kickoff warning, home equal to away, garbage input, truncation), `FixtureEntryError`.
- `src/fanfeed/sources/parsing.py` got the optional `skipped` and `warnings` fields (A07b part 1).
- `adapter.py`, `default_adapters.py` and the smoke test (A07c, above).
- The real samples under `tests/fixtures/flashscore/` (never edited) and the session guard in `tests/unit/conftest.py`.
- Result on the real samples: the EPL page gives 110 records and the La Liga page 120, every one `NOT_STARTED` with raw status `1`, 2 skipped header records per page, no warning.

**Tests that protect A07** (counts as listed in the earlier sections; stand-in or hand counts, NOT real pytest): `test_real_samples_unchanged.py` (count not stated in the log), `test_flashscore_config.py` 14, `test_flashscore_fixtures_reader.py` 34, `test_flashscore_status_mapping.py` 32, `test_flashscore_kickoff.py` 24, `test_flashscore_kickoff_hardening.py` 144, `test_flashscore_kickoff_invariants.py` 46, `test_flashscore_fields.py` 110, `test_flashscore_fixtures_parser.py` 39, `test_flashscore_fixtures_hardening.py` 48, `test_parse_result_notes.py` 5, `test_flashscore_fixtures_sanity.py` 196, `test_flashscore_fixtures_truncation.py` 31, `test_flashscore_contract_kit.py` 8, `test_flashscore_size_and_memory.py` 6, `test_flashscore_determinism.py` 30, `test_flashscore_closing_checks.py` 62. Known stand-in limits: 6 digest tests need real pydantic, and 3 async tests need `pytest-asyncio`; on Windows the time-zone sub-check of the determinism file shows as 2 skipped cases with its reason, which is expected.

**Measurements** (a cloud container, not the 512 MB host): the largest sample (521,354 bytes, 110 fixtures) parses in about 2.1 ms with a peak of about 267 KB traced memory; La Liga (477,643 bytes, 120 fixtures) about 2.3 ms and 291 KB; 20 parses in a row hold +1.1 KB (no accumulation).

**Open risks carried over from A07b** (from the A07b summary, unchanged):
1. Truncation limit: a complete answer whose `fixtures` feed is a shorter window than the site holds is NOT detectable (`allEventsCount` is a season total). Option for A11: compare the fixture count with the previous good parse.
2. Rule 10b needs `<html` in the body; a body without it is checked only for cuts inside the feed.
3. Only status `1` is known for the `fixtures` feed; any other value raises and the whole page fails.
4. The chained pydantic `ValidationError` of the `record` step (not reachable by data, not tested) repeats input values.
5. Three short values (cut to 30 characters) appear in messages: match id, raw status, bad kickoff value.
6. The whole A07 stack has never run together on the locked toolchain (every build used stand-ins or nothing), and ruff 0.17.6 has never run on any A07 file in a builder container.
7. Everything about the live site is UNVERIFIED: the headers, whether a plain request returns the page, that `AD` is a true epoch, that `1` means not started, which side is home, that a live page keeps the same feed form.

**Open items for A08** (owner decisions, none has been answered in this log):
1. What happens to an unknown status: a new `MatchStatus` member, or the loud error for the whole page (now: loud error).
2. What `league_name` holds in the record (now: our league key; the `ZA` header text and a configured display name are the alternatives).
3. Whether status `3` is mapped to `FINISHED` (only matters if `results` is ever read).
4. A far kickoff: warning (now) or error.
5. A fixture record without `AA`: counted as skipped (now) or an error.
6. Empty 200 body: changed-format error (now, follows the kit and docs/04) or empty-result error (follows `answer_is_empty`).
7. Whether the three short shown values should go from the messages.
8. The signature of `fetch_fixtures`: the `FixturesProvider` protocol has no league argument and the adapter takes an optional `league_key`; the protocol or the caller must change before A09.
9. The smoke test output (headers and a plain request are UNVERIFIED until it runs).
10. The owner's `git status --short` after `ruff check --fix` and `ruff format`, to find which file ruff 0.17.6 changes.
A08 itself (team alias matching, normalizing, validation, saving to `matches`) is not started. The records the parser returns keep the source's own names and ids on purpose (D22).

### Build 20, prompt A08-1 (part 1 of 4 of A08): the team study and the distinct-teams function

**Reply status: code could NOT be run as the project needs it.** The builder container had no internet and no Python 3.13, and none of the project's packages. `uvx ruff@0.17.6 --version` failed with a DNS error, so ruff 0.17.6 did NOT run (no other ruff version was run either). The owner's `git status --short` output was NOT pasted with the prompt, so nothing is claimed about which file ruff changes on the owner's machine.

#### What was built
- `src/fanfeed/matching/distinct_teams.py` (new): `DistinctTeam` (league key, name, source team id or None) and `distinct_teams(results)`, where `results` maps a league key to the `ParseResult[FixtureRecord]` of that league. Pure: no database, no network, no clock. It changes no name and does no normalizing. One team is one (league key, name, id): home and away count once, a team in two leagues is listed once per league, and the same id with two names (or the same name with two ids, or a missing id) stays separate entries, never merged or guessed. Order: league key, then name, then id, in plain Python text order (code points, so `Z` sorts before `a`); the same records in any order give the same result.
- `tests/unit/test_matching_distinct_teams.py` (new, 23 tests collected by hand count): 9 on MADE UP records (labeled), 8 on the real pages (the independent count, exact raw names and ids, order, completeness), 6 that check the study below against the real samples. 14 of them need the real files and skip with a reason when a page or JSON sample is absent.
- `docs/BUILD_LOG.md`: this section and the new "Owner steps for next build". No other file was edited. No change to A04 to A07c behavior, no ruff setting, no dependency, no migration, no foundation file, nothing under `tests/fixtures`.

#### What the teams samples show
How this was made: the A07c parser could not run in this container, so the table was made by reading the raw pages with a separate stdlib script (the `fixtures` feed between the two backticks, records split at `~`, fields at `¬`, `AE`/`PX` home and `AF`/`PY` away). It is NOT yet confirmed through `parse_fixtures` and `ReplayFetcher`. The tests below do that on the owner's first `uv run pytest`: if the table, a count or a number here differs from what the parser gives, they fail and the document must be corrected. The pages: `fixtures_na_20261129-091451.html` is the EPL page (110 entries) and `fixtures_na_20261130-202219.html` is the La Liga page (120 entries). The record has a team id (`home_source_team_id` and `away_source_team_id`, from `PX` and `PY`), as 8 letters and digits.

- Count: premier-league = 20, la-liga = 20
- Odd-name counts: non-ASCII = 0, outer spaces = 0, double spaces = 0, entity-like = 0, with a dot = 2
- Name length: shortest = 4, longest = 16
- Id and name consistency: ids with two names = 0, names with two ids = 0, ids in both leagues = 0, names in both leagues = 0
- Full rounds: premier-league = 10, la-liga = 12
- Fixtures per team: premier-league min = 10, premier-league max = 12, la-liga min = 12, la-liga max = 12
- Other sample kind: ids with another name = 2, premier-league teams only in the pages = 7, la-liga teams only in the pages = 11

The seven lines above are read by the tests. How to read them:
- Odd names: no name has a non-ASCII character, an outer or double space, or an entity-like `&` or `;` (the A07a note that nothing needs decoding still holds). Two names hold a dot: `Atl. Madrid` and `Dep. A Coruna`. Shortest name `Hull` (4), longest `Racing Santander` (16). The names are Flashscore's short spelling (`Manchester Utd`, `Nottingham`, `Ath Bilbao`): they are kept as written, nothing is expanded.
- Same page, same spelling: inside each page `AE`, `FH` and `CX` are equal in every entry and `AF` equals `FK`, so one team has one spelling per page. No id has two names and no name has two ids, inside a league and across both leagues. The two leagues share no team id and no team name.
- Only one sample kind: the two JSON samples (`fixtures_na_...092.json` and `...221.json`, tournament-season lists the adapter does not read) hold no fixtures. They hold team names only as past-season winners (`Participant` objects with an id and a name). Of the 20 EPL teams 13 ids occur there, of the 20 La Liga teams 9. So 7 EPL teams and 11 La Liga teams appear only in the HTML pages. For two ids the JSON spelling differs from the page: `p6ahwuwJ` is `Newcastle` in the page and `Newcastle Utd` in the JSON, and `ppjDR086` is `Manchester Utd` in the page and `Manchester United` in the JSON. That is the same id under two spellings of Flashscore itself, across sample kinds. Our list uses the page spelling only (the owner decision, recorded in part 4).
- Completeness: this is evidence, not proof. Each page has full rounds (a round label with 10 matches): 10 in the EPL page and 12 in the La Liga page. In every round of both pages no team plays twice, and the team ids of every full round are exactly the 20 ids of the page, so no team appears only in a partial round. A 20-team league has 10 matches per round, which fits. In La Liga every team plays exactly 12 fixtures in the page. In the EPL page the counts differ (4 teams 10, 12 teams 11, 4 teams 12) because the page starts and ends inside a round (Round 12 has 6 matches, Round 23 has 4). The sample alone cannot show that no 21st team exists, and a live page could hold a different window: so no total is claimed beyond the 20 per page.
- Odd order: in the La Liga page `Round 23` is listed twice: 2 matches at the very start of the feed and 8 matches after Round 22. The 10 matches together make a full round with 20 different teams. No team plays twice in it.
- The record model strips outer spaces: `FixtureRecord` uses `NonEmptyStr`, which strips the text, so a record cannot hold a name with outer spaces even though `map_entry_fields` returns text unchanged. No sample name has outer spaces, so nothing differs here. A name that had them would be changed by the model before `distinct_teams` sees it. A test records this.

Teams, in the order of `distinct_teams` (league key, then name; fixtures counted for home and away together):

| League | Name | Flashscore team id | Fixtures in the page |
|---|---|---|---|
| la-liga | Alaves | hxt57t2q | 12 |
| la-liga | Ath Bilbao | IP5zl0cJ | 12 |
| la-liga | Atl. Madrid | jaarqpLQ | 12 |
| la-liga | Barcelona | SKbpVP5K | 12 |
| la-liga | Betis | vJbTeCGP | 12 |
| la-liga | Celta Vigo | 8pvUZFhf | 12 |
| la-liga | Dep. A Coruna | Q51ZzMS6 | 12 |
| la-liga | Elche | 4jl02tPF | 12 |
| la-liga | Espanyol | QFfPdh1J | 12 |
| la-liga | Getafe | dboeiWOt | 12 |
| la-liga | Levante | G8FL0ShI | 12 |
| la-liga | Malaga | 25tIqYiJ | 12 |
| la-liga | Osasuna | ETdxjU8a | 12 |
| la-liga | Racing Santander | nVpEwOrl | 12 |
| la-liga | Rayo Vallecano | 8bcjFy6O | 12 |
| la-liga | Real Madrid | W8mj7MDD | 12 |
| la-liga | Real Sociedad | jNvak2f3 | 12 |
| la-liga | Sevilla | h8oAv4Ts | 12 |
| la-liga | Valencia | CQeaytrD | 12 |
| la-liga | Villarreal | lUatW5jE | 12 |
| premier-league | Arsenal | hA1Zm19f | 11 |
| premier-league | Aston Villa | W00wmLO0 | 11 |
| premier-league | Bournemouth | OtpNdwrc | 11 |
| premier-league | Brentford | xYe7DwID | 10 |
| premier-league | Brighton | 2XrRecc3 | 12 |
| premier-league | Chelsea | 4fGZN2oK | 11 |
| premier-league | Coventry | GOvB22xg | 10 |
| premier-league | Crystal Palace | AovF1Mia | 11 |
| premier-league | Everton | KluSTr9s | 12 |
| premier-league | Fulham | 69ZiU2Om | 11 |
| premier-league | Hull | S66R0t75 | 11 |
| premier-league | Ipswich | thqhB2MB | 11 |
| premier-league | Leeds | tUxUbLR2 | 10 |
| premier-league | Liverpool | lId4TMwf | 12 |
| premier-league | Manchester City | Wtn9Stg0 | 11 |
| premier-league | Manchester Utd | ppjDR086 | 10 |
| premier-league | Newcastle | p6ahwuwJ | 12 |
| premier-league | Nottingham | UsushcZr | 11 |
| premier-league | Sunderland | WSzc94ws | 11 |
| premier-league | Tottenham | UDg08Ohm | 11 |

#### Checks of this build
- NOT run (no internet, no Python 3.13, no packages): `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `uv run python -m fanfeed.tools.samples check`, and the start of the service with `/health`.
- Ruff version used: none. `uvx ruff@0.17.6 --version` failed (DNS error), and no other ruff was run. What ruff changed: nothing, it never ran. By hand only: no line is longer than 100 characters, comparisons have the variable or call on the left and the constant on the right (rule C), imports are in the order the isort setting wants, every multi-line call has a trailing comma. None of this replaces `ruff format`.
- What did run: the study above (stdlib script on the raw pages); `python3 -m py_compile` of both new files with Python 3.12 (syntax only, not the 3.13 the project needs); a scratch run of the logic of `distinct_teams` on the raw entries with stand-in records (40 teams, 20 per league, same result with the records and the leagues in reverse order). The new test file was also run with stand-ins instead of pytest and pydantic (plain Python 3.12, fake record and result objects built from the raw pages, no real parser): the logic of 13 real-sample and study tests and 8 of the 9 made-up tests passed (the 9th needs the real `FixtureRecord`), and changing one number in this section made the matching test fail, as intended. This is NOT a pytest run.
- Samples: SHA-256 of every file in `tests/fixtures/flashscore` before and after the build is the same (see the reply of this build). The EPL page is `4bd8a987...f895076`, the La Liga page `a5da13d2...46fc74`.

#### What was NOT verified
- That the new files pass ruff 0.17.6 (lint and format), mypy strict, or pytest. The first real run is the owner's. Likely trouble spots: ruff format may re-lay a few lines of the new test file; mypy strict on `Counter[DistinctTeam]` and `ParseResult(...)` with a tuple of records.
- That the table equals what `parse_fixtures` returns through `ReplayFetcher` (the test `test_the_log_table_lists_exactly_the_real_teams_in_order` does it).
- That `asyncio.run(..., loop_factory=asyncio.SelectorEventLoop)` inside a module fixture works next to `pytest-asyncio` (the same call is used in `tests/integration`).
- Anything about the live site.

#### Decisions and assumptions
1. The league key is an argument (the key of the mapping), not read from `FixtureRecord.league_name`, because that field holds our league key only by the still-open A07a decision.
2. A team is (league key, name, id); nothing is merged when an id or a name repeats. None of this occurs in the samples.
3. The order is plain code-point order. It is not a normalization (that is part 2) and it does not change a name.
4. Names stay in Flashscore's short spelling as written. Whether any is later shown with a longer display name is not decided here.
5. The study is checked against the samples by tests (counts, table, odd names, id and name findings, completeness, the other sample kind), so the numbers in this section cannot drift without a test failing.

#### Open problems
- Run the full check and `git status --short` once (owner step below). Until then ruff 0.17.6 has never run on any A07 or A08 file in a builder container (same as before).
- Two ids carry two Flashscore spellings across sample kinds (`Newcastle` / `Newcastle Utd`, `Manchester Utd` / `Manchester United`). Part 2 (name keys) and part 4 (alias helpers) should decide whether the JSON spelling is an alias. Nothing is decided here.
- The record model strips outer spaces (above). If that ever matters, the change belongs to a later step on the record, not to this function.
- The 10 open items for A08 from the A07 summary still stand, in particular the owner's `git status --short` after ruff (item 10).

### Build 20, prompt A08-2.1 (part 1 of 2 of A08 part 2): the name key function (build_20_2_1)

#### What changed
- New: `src/fanfeed/matching/name_key.py` (the pure function `name_key(name) -> str`, stdlib `unicodedata` only).
- New: `tests/unit/test_matching_name_key.py` (82 test cases when run with stand-ins, see below).
- Changed: `docs/BUILD_LOG.md` (this section and the owner steps). No other file, no database or migration change, no new dependency, no ruff setting touched, no change to A04 to A08-1 behavior. No real sample was touched.

#### The key rules, and why
1. Unicode form NFKD. It splits an accented letter into the letter and its marks, so the marks can be removed, and its compatibility part turns a no-break space, a full-width letter or a ligature into plain text. NFC and NFD do not do that.
2. `str.casefold()` (not `lower()`): stronger, and not locale dependent.
3. NFKD again, because casefolding can make a new mark (a dotted capital I becomes `i` plus a combining dot).
4. Every combining mark (category `M...`) is removed (not turned into a space), so `Atletico` and `Atl\u00e9tico` are one key.
5. Every character that is not a letter (`L...`) or a number (`N...`) becomes a space: dots, hyphens, apostrophes, ampersands, slashes, brackets, tabs, line breaks, no-break spaces.
6. Runs of spaces become one, the ends are stripped.
7. Letters that do not decompose: NO mapping of our own. They stay as casefold gives them.
8. A name with no letter or digit left (empty, blank, only punctuation) gives the empty key `""`. Nothing is raised. The matcher of 2.2 decides (it will refuse an empty key).
Pure and deterministic: no locale, clock, environment, file or network. It returns a new string. No fuzzy matching, nicknames, stop words or abbreviations: `Atl. Madrid` is `atl madrid`, and `atletico madrid` is a different key (that is the alias table's job).

#### Decision on non-decomposing letters, with the evidence
The A08-1 study found NO non-ASCII character in any of the 40 real names (non-ASCII count 0). So no real letter needs a mapping, and the build instruction forbids a mapping for a letter the samples do not show. The rule is therefore "leave them as casefold gives them": the stroked o, the stroked d, the stroked l and the ligature ae stay as they are; the German sharp s becomes `ss` because of `str.casefold()` itself, not a rule of ours. The consequence is that `Odegaard` and the stroked-o spelling are two keys. If a later source needs them to match, that belongs to the alias table (part 4) or to a decision with real evidence. Tests: one per rule, including this one; a test also checks that the real names are all ASCII, so the rule touches no real letter.

#### Real-name results
- Reading the two real pages with a separate stdlib script (the parser could not run here): 40 real names (20 per league), 40 different keys, no empty key, no collision between any two teams. Only two names change in more than case: `Atl. Madrid` gives `atl madrid` and `Dep. A Coruna` gives `dep a coruna`. All other keys are the lower-case name.
- The test file repeats this through `ReplayFetcher`, `parse_fixtures` and `distinct_teams` (the A08-1 function). It checks: no empty key, all keys unique across both leagues (a clash would FAIL the test and must be reported, never hidden), every key matches `[a-z0-9]+( [a-z0-9]+)*` (a-z, 0-9, single spaces, none at the ends), every real name is untouched, and six variants of every real name (upper, lower, accents added, accents removed, other punctuation, extra and odd spaces) give the same key as the name and never the key of another team.
- Skipped real-sample tests: 0 expected when both pages are present. Each real test skips with a reason if a page is absent.

#### Checks of this build
- NOT run (no internet, no Python 3.13, no packages in this container): `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `uv run python -m fanfeed.tools.samples check`, and the start of the service with `/health`.
- Ruff version used: none. `uvx ruff@0.17.6 --version` failed (DNS error: no internet) and no other ruff was run. What ruff changed: nothing, it never ran. By hand only: no line is longer than 100 characters, comparisons have the variable or call on the left and the constant (or literal) on the right, imports are in the order the isort setting wants, multi-line calls have trailing commas. This does not replace `ruff format`.
- The owner's `git status --short` (after ruff on build_20_1) WAS pasted: it lists `M docs/BUILD_LOG.md`, `?? src/fanfeed/matching/distinct_teams.py` and `?? tests/unit/test_matching_distinct_teams.py`. These are exactly the A08-1 files, so no other file was changed by ruff. It cannot show whether ruff reformatted those new files, because untracked files have no earlier version to compare with. If the owner's ruff did reformat them, the build_20_1 versions in this zip are the old ones and the owner's own copies are the formatted ones: extract this zip over the project only after checking `git diff` (see the owner step).
- What did run: `python3 -m py_compile` of both new files (Python 3.12, syntax only); the function on made-up edge cases and on the 40 real names read from the raw pages by a stdlib script; an idempotence pass over every code point of the first plane (`name_key(name_key(x)) == name_key(x)`, 0 failures); the new test file with stand-ins for pytest and for the A08-1 function (82 cases passed, 0 failed, 0 skipped), where the real names came from the raw pages and NOT from `parse_fixtures`; three deliberate breaks of the function (NFC instead of NFKD, marks not removed, punctuation kept) each made 15 to 23 cases fail. This is NOT a pytest run and NOT a mypy or ruff run.
- Samples: SHA-256 of every file in `tests/fixtures/flashscore` before and after the build is the same.

#### What was NOT verified
- That the new files pass ruff 0.17.6 (lint and format), mypy strict, or pytest on Python 3.13. Likely trouble spots: ruff format may re-lay a few lines of the new test file; mypy strict on `dict[str, Callable[[str], str]]` holding `str.upper`.
- That the real names through `parse_fixtures` equal the names read from the raw pages (A08-1 tests cover this on the owner's first run).
- That the service starts and `/health` answers 200 (nothing in the service changed).
- Anything about the live site.

#### Decisions and assumptions
1. NFKD, then casefold, then NFKD again, then marks removed, so a key never keeps a mark that folding made.
2. Marks are dropped, everything else that is not a letter or number is a space. An apostrophe therefore splits a word: `O'Higgins` is `o higgins`.
3. No mapping for non-decomposing letters (no real evidence). `ss` for the sharp s is casefold's own.
4. The function accepts any string and never raises; an empty key is the caller's problem (2.2).
5. The key rule for the real names is `[a-z0-9]+( [a-z0-9]+)*`. A key of another script holds other letters, so that rule is checked on the real names only.

#### Open problems
- Run the full check and `git status --short` once (owner step below). Until then ruff 0.17.6 has never run on any A07 or A08 file in a builder container.
- The two ids with two Flashscore spellings (`Newcastle` / `Newcastle Utd`, `Manchester Utd` / `Manchester United`) give different keys. Whether the JSON spelling is an alias is for part 4.
- Part 2.2 (the matcher) must refuse the empty key.


### Build 20, prompt A08-2.2 (part 2 of 2 of A08 part 2): the alias matcher (build_20_2_2)

**Reply status: code could NOT be run as the project needs it.** The builder container had no internet, no Python 3.13 (only 3.12) and none of the project's packages (no ruff, mypy, pytest or pydantic). `uvx ruff@0.17.6 --version` failed with a DNS error, so ruff 0.17.6 did NOT run (no other ruff version was run either). The owner's `git status --short` output was NOT pasted with the prompt, so nothing is claimed about which file ruff changes on the owner's machine.

#### What changed
- New: `src/fanfeed/matching/alias_matcher.py` (`AliasMatcher`, `AliasRow`, `TeamMatch`, `UnknownTeam`, `MatchResult`, `SourceCounts`).
- New: `src/fanfeed/matching/errors.py` (`AliasTableError`, `EmptyAliasKeyError`, `AmbiguousAliasError`).
- New: `tests/unit/test_matching_alias_matcher.py` (43 test functions, 81 cases when run with stand-ins: 59 on MADE UP rows, 22 that need the real samples).
- Changed: `docs/BUILD_LOG.md` (this section and the owner steps). No other file. No database or migration change, no new dependency, no ruff setting touched, no change to A04 to A08-2.1 behavior (`name_key`, `distinct_teams` and `domain/errors.py` are untouched). Nothing under `tests/fixtures` was touched.

#### The matcher rules
Pure class: no database, network, clock, environment or global state. It is built from an iterable of `AliasRow(source, alias, team_id)` and the build computes `name_key(alias)` (A08-2.1) for every row. Rows are read in order; the first problem stops the build.
1. An alias whose key is empty raises `EmptyAliasKeyError` (source, row position counted from 0, the alias text as given).
2. Same source, same key, SAME team id: a harmless duplicate, kept once (even when the alias texts differ, for example in case).
3. Same source, same key, DIFFERENT team ids: `AmbiguousAliasError` (source, key, both team ids in plain text order, so the error does not depend on the row order). Nothing is dropped, merged or fixed. The same key with different ids under two DIFFERENT sources is fine: each source has its own aliases.
4. `match(source, raw_name)` returns `TeamMatch(source, team_id, key)` or `UnknownTeam(source, raw_name)` (the raw name exactly as given). It raises nothing: an empty, blank or punctuation-only name has an empty key and is unknown. Only the aliases of the asked source are used.
5. Exact on the key. No fuzzy matching, nickname, stop-word removal, fallback to another source or closest candidate.
6. Immutable: the matcher copies what it needs, never changes the given rows, is not reached by a later change of the given list, has only two public methods (`match`, `counts`), refuses setting or deleting an attribute (`AttributeError`), and its results are frozen dataclasses.
7. `counts()` returns a read-only mapping with an entry for EVERY source (zeros when it has no alias): `aliases` is the number of distinct keys (a duplicate counts once), `teams` the number of distinct team ids.

#### The result types and the typed errors, and why
- Result types are plain frozen dataclasses with slots. `Source` and `InternalId` (the A04 types) are used for the source and the team id. `AliasRow` is new because the A04 code has no row type (`add_team_alias` takes loose arguments); part 4's loader will fill it.
- The errors are new classes in `matching/errors.py` below `FanFeedError` (the domain base). No existing type fits: `SourceError` is for getting data from a source and `DatabaseError` is about the database, and neither is about the content of an alias table. `domain/errors.py` was not edited. Both errors keep their values as attributes and as `args` (picklable, like the A04 errors) and say source, position or key and team ids in the message.

#### Real-sample results
Alias rows were made from the real teams (the official name is the alias, a MADE UP team id `made-up-team-NN` for each team, since the seed data does not exist yet). Run with a stand-in that reads the two real pages from the raw bytes (NOT through `parse_fixtures`):
- 40 teams, 40 aliases, 40 distinct team ids (20 per league).
- premier-league: 110 fixtures, 220 sides, 220 matched, 0 unknown, 0 wrong id. la-liga: 120 fixtures, 240 sides, 240 matched, 0 unknown, 0 wrong id. Total 460 sides.
- The independent fixture count (feed records that start with `AA÷`, counted from the bytes) gives 110 and 120, equal to the parser-side counts of A08-1.
- Variants of every real name (upper, lower, accents added, accents added then removed, punctuation changed, odd spaces) match the same team and never another one. A prefix, a clipped name, a name with an extra word, a made-up team, and the two second spellings found in the JSON samples (`Manchester United`, `Newcastle Utd`) are unknown, as are all real names under Rubiscore and 365Scores.
- Expected skips on the owner's machine: 0 (each real-sample test skips with a reason when a page or JSON sample is absent).

#### Checks of this build
- NOT run (no internet, no Python 3.13, no packages): `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `uv run python -m fanfeed.tools.samples check`, and the start of the service with `/health`. Earlier tests were not run either (no file of them was changed).
- Ruff version used: none. `uvx ruff@0.17.6 --version` failed (DNS error) and no other ruff was run. What ruff changed: nothing, it never ran. By hand only: no line is longer than 100 characters (checked with a script), comparisons have the variable or call on the left and the constant on the right, imports are in the order the isort setting wants, multi-line calls have trailing commas. This does not replace `ruff format`.
- What did run: `python3 -m py_compile` on the three new files (Python 3.12, syntax only); the new test file with a stand-in runner for pytest and stubs for pydantic and the `sources` modules (plain Python 3.12; the real names came from the raw pages and NOT from `parse_fixtures`): 81 passed, 0 failed, 0 skipped. Six deliberate breaks of the matcher (fallback to another source, ambiguity ignored, empty key accepted, setattr guard removed, prefix matching added, raw name stripped in the unknown result) each made 1 to 7 cases fail, and the restored file passes again. This is NOT a pytest run and NOT a mypy or ruff run.
- Samples: SHA-256 of every file in `tests/fixtures/flashscore` before and after the build is the same (checked with `sha256sum`: `_notes.md` b26ce948...a10db, EPL page 4bd8a987...f895076, EPL json 08a2adca...ceeaae, La Liga page a5da13d2...46fc74, La Liga json c1bd6426...76ce0).

#### What was NOT verified
- That the new files pass ruff 0.17.6 (lint and format), mypy strict, or pytest on Python 3.13. Likely trouble spots: `ruff format` may re-lay a few lines of the test file; mypy strict on the `__slots__` class with class-level annotations, on `@final`, and on `cast(MutableMapping[...], counts)` in a test.
- That the real names through `parse_fixtures` and `ReplayFetcher` give what the stand-in read from the raw pages (the real-sample tests do it on the owner's first run).
- That `asyncio.run(..., loop_factory=asyncio.SelectorEventLoop)` in a module fixture works next to `pytest-asyncio` (same call as in A08-1 and A08-2.1).
- That the service starts and `/health` answers 200 (nothing in the service changed).
- Anything about the live site, and any earlier test.

#### Decisions and assumptions
1. New error classes below `FanFeedError`, not reuse (above).
2. The row position is counted from 0 and the message says so.
3. The first problem in row order stops the build; the ambiguity error sorts the two ids so its text is the same for any row order.
4. `counts()` lists every source, with zeros, so a log line has a stable shape.
5. A duplicate keeps one row: its alias text is not kept, only the key and the team id.
6. Team ids are opaque and not checked (the alias table points to a team by a foreign key).
7. The matcher refuses attribute changes with `AttributeError`; copy and pickle of the matcher are not supported (not needed).
8. The made-up team ids of the real-sample tests are `made-up-team-NN` by running number; no id is taken from a site.

#### Fix after the owner's first run (same build, zip re-sent)
- The owner ran the full check on build_20_2_2: `ruff check` passed, `ruff format` reformatted 2 files (not named in the output; the owner's `git status --short` shows which), `ruff format --check` passed, and `mypy` failed with 2 errors in `src/fanfeed/matching/name_key.py` (lines 46 and 47, `arg-type`): `_NORMAL_FORM = "NFKD"` was typed as `str`, but `unicodedata.normalize` accepts only the four literal form names. This was an A08-2.1 file that no mypy had ever run on.
- Fix (owner's edit, taken into the zip): `from typing import Final` and `_NORMAL_FORM: Final = "NFKD"`. Behavior is unchanged (same value), so no regression test applies; mypy is the check. `pytest` and the `samples check` have still NOT been seen to run (the chain stopped at mypy).

#### Open problems
- Run the full check again and `git status --short` (owner step below).
- The two second spellings (`Newcastle Utd`, `Manchester United`) are unknown to the matcher; whether they become aliases is for part 4 (alias helpers) with the seed data of part 3.
- The matcher is built only from rows given to it; loading them from the database (part 4) must pass the alias text as stored and must not drop a row, so that a clash is reported.


### Build 20, prompt A08-3.1 (part 3.1 of A08): the seed data file (build_20_3_1)

**Reply status: ruff 0.17.6 did NOT run.** `uvx ruff@0.17.6 --version` failed with a DNS error (the container has no internet), so `ruff check`, `ruff format`, `ruff format --check` and the full check line are marked NOT run below. Only an older ruff (0.16.9) was installed; it was used as a rough guide while writing and is NOT reported as the check. Code could run: Python 3.13 with pytest, pydantic and mypy, but not `uv`'s locked environment (structlog, selectolax, curl_cffi, tenacity, psycopg, fastapi and pytest-asyncio were missing and could not be installed). The owner's `git status --short` output was NOT pasted with the prompt, so nothing is claimed about which file ruff changes on the owner's machine.

#### What changed
- New data: `src/fanfeed/matching/data/team_seed.json` (the seed file) and `src/fanfeed/matching/data/.gitattributes` (`team_seed.json -text`, see decision 5).
- New code: `src/fanfeed/matching/team_seed.py` (`SeedTeam`, `SEED_PATH`, the field names, `render_team_seed`, the pure generator), `src/fanfeed/matching/team_seed_reader.py` (`parse_team_seed`, `load_team_seed`), `src/fanfeed/matching/regenerate_team_seed.py` (the small command that writes the file from the real samples).
- Changed code: `src/fanfeed/matching/errors.py` gets seven new error classes at the end (`TeamSeedError`, `TeamSeedFormatError`, `TeamSeedEntryError`, `MissingSeedFieldError`, `EmptySeedFieldError`, `MalformedSeedEntryError`, `DuplicateSeedEntryError`); the A08-2.2 errors in it are untouched.
- New tests: `tests/unit/test_matching_team_seed.py` (44 test functions, 71 cases; 6 of them need the real pages and skip with a reason when a page is absent).
- Changed docs: this section and the owner steps. No other file. No migration or database change, no change to `name_key`, `distinct_teams` or the matcher, no new dependency, no ruff setting, nothing under `tests/fixtures`, no foundation file.

#### The seed file: place, format, counts
- Place: `src/fanfeed/matching/data/team_seed.json`, next to the code that reads it. The reader finds it from its own location, so it works in the repository and in the installed package (the Dockerfile copies `src`). Part 3.2 (the migration) will take its team list from this file.
- Format: JSON, because it needs no new dependency, keeps every character and space of a name exactly, tells a missing field from an empty one (which the reader's errors need), and is read by the standard library. UTF-8 without BOM, LF, one final newline, one team per line. The top level is `{"comment": ..., "teams": [...]}`; the comment says the file is generated from the real samples and how to regenerate it. An entry is `league_key`, `name` and `flashscore_team_id`. Nothing else is in the file: no URL, no secret, no alias row (the alias "Flashscore, official name" is derived from the team entry by the migration of 3.2).
- The record HAS a team id (`PX` and `PY`, 8 letters and digits), and all 40 teams have one, so every entry carries `flashscore_team_id`. The format still allows an entry without it (the field is then absent) because `DistinctTeam.source_team_id` may be None; no entry of the committed file is like that.
- Counts: premier-league = 20 teams, la-liga = 20 teams, 40 in total, in the A08-1 order (league key, then name, plain text order). The file is 3865 bytes, SHA-256 `396a6d2c77a4281b8c1531454a52a8b88b245c47d6d3d8109c5df3aa4618d482`.
- Names are Flashscore's page spelling exactly as in the samples (owner decision, recorded in docs/08 in part 4). The two names with a dot are `Atl. Madrid` and `Dep. A Coruna`. No name has an outer space or a non-ASCII letter, so no entry is listed by position as special. The two second spellings of the JSON samples (`Manchester United`, `Newcastle Utd`) are NOT in the file; they are later aliases.
- How to regenerate (cmd, in the project folder): `uv run python -m fanfeed.matching.regenerate_team_seed`. It reads the two real pages (read only), parses them with `ReplayFetcher` and `parse_fixtures`, and writes `render_team_seed(...)`. A missing page stops it with a message and exit code 1, writing nothing. The committed file was made with this command's code (run in this container with a stub for `structlog`, which is only logging; the parse path is the real one). A test makes the tool write the file again and compares the bytes.

#### The generator and the reader
- `render_team_seed(results)` is pure: it takes the same input as `distinct_teams` (league key to `ParseResult`), uses that function for the teams and the order, and returns the file text. Same input, same text, whatever the order of the input. It merges and fixes nothing: if one name had two ids, both entries would be written (see the reader).
- `parse_team_seed(text)` (pure) and `load_team_seed(path=SEED_PATH)` (reads one UTF-8 file, no network, no database, no environment). First problem in file order stops the read. Entries are counted from 0 and the message says so.
  - File not UTF-8, not JSON, wrong top level (not exactly `comment` text and `teams` list): `TeamSeedFormatError`.
  - Entry not an object, a field that is not text, or a field the format lacks: `MalformedSeedEntryError`.
  - No `league_key` or no `name`: `MissingSeedFieldError`.
  - `league_key`, `name` or `flashscore_team_id` empty or only spaces: `EmptySeedFieldError`.
  - Same league key and name twice, or the same Flashscore id twice in the SAME league: `DuplicateSeedEntryError` (both positions). The same id in two leagues is allowed by the reader (a team may play in two leagues); the test of the real file checks it anyway.
  - A name is returned as written: no trim, no case change. A name with inner or outer spaces is kept (only a blank name is an error).
  - Every message names a position and one of our own field names. No text from the file is ever in a message (a test puts a made up marker text into each bad field and checks it is not in the message). The errors are picklable.
- Why new error types: no existing one fits. `SourceError` needs a source and is about getting data from a source, `DatabaseError` is about the database, and the file is neither. They sit below `FanFeedError` in `matching/errors.py`, with the A08-2.2 errors.

#### Tests (what they check)
- Generator: deterministic (twice, and with the input in reverse order), layout and order on MADE UP records, an entry without an id has no id field, a name with a quote and an accent round-trips and is written as the letter (no `\u` escape), no teams give a valid empty file, one name with two ids is written twice and the reader then refuses the file.
- Reader on MADE UP texts: each case of step 4 (missing name, missing league key, empty and blank name, empty league key, empty id, duplicate entry, duplicate id, malformed rows of nine kinds, bad top level of eleven kinds including a BOM) raises the right type with the right position; first problem wins; no text echo; pickle; non-UTF-8 file; missing file is a plain `FileNotFoundError`.
- Committed file (no real page needed): UTF-8, no BOM, no CR, ends with exactly one newline, no tab; only `comment` and `teams`, no `http`; the reader returns what an independent `json.loads` reading gives; 40 entries, 20 per league; every entry has an id; stable order; no duplicate name keys (A08-2.1 key function) and no duplicate ids over the whole file; every league key is a league of the A04 migration and of the A07 configuration and both leagues are present; the two names with a dot; no name has an outer space.
- Real pages (skip when absent): the seed file equals the generator output byte for byte; the generator is deterministic on the real pages; the file equals the set of teams of the pages, compared with an independent reading of the raw bytes of the pages (the rule of the A08-1 test repeated in this file, not its code): 20 and 20, every name and id; the matcher built from the seed teams (alias = official name, source Flashscore, MADE UP ids `made-up-team-NN`) matches all 460 sides of the 230 real fixtures (110 EPL, 120 La Liga) with 0 unknown and the right team; the regeneration tool writes the committed bytes. A module-level guard hashes the samples folder before and after the module, and the two pages are compared with the recorded SHA-256.
- Expected skips on the owner's machine: 0. With the real pages removed, exactly 6 tests skip (checked in a copy of the project without the pages).

#### Checks of this build
- NOT run: `uvx ruff@0.17.6 --version` (DNS error), so `uv run ruff check .`, `uv run ruff format .`, `uv run ruff format --check .` and the full check line (it starts with `uv sync --locked`, which also needs the internet). The format check is NOT run with the locked ruff.
- NOT run: the start of the service and `/health` (fastapi is not installed here; nothing in the service changed).
- Run with Python 3.13 and a stub for `structlog` kept outside the project (not a project file): `pytest tests/unit/test_matching_team_seed.py` 71 passed, 0 skipped, with the real pages in place (6 skipped without them). With the A08-1, A08-2.1 and A08-2.2 test files together: 257 passed. Two deliberate breaks of the seed file (a name changed; a CRLF added at the end) each made 3 to 4 tests fail, as intended.
- Whole `tests` folder in this container: 2050 passed, 216 failed, 50 errors, 1 skipped. The same run on the unchanged build_20_2_2 zip gives 1979 passed and EXACTLY the same 216 failures and 50 errors (the lists were compared and are equal): they come from packages missing here (pytest-asyncio for `async` tests, fastapi, curl_cffi, selectolax and others), not from this build. The difference is the 71 new tests. This is NOT the owner's `uv run pytest`.
- `python -m fanfeed.tools.samples check` (run with the same stub): no rule violation, exit code 0.
- mypy (version 2.3.1 installed here, NOT the locked one) with `--follow-imports=silent` on `src/fanfeed/matching` and the new test file: no issues in 9 files. This is not the locked mypy and not the owner's `uv run mypy .`.
- Ruff: an older ruff (0.16.9) reported no lint error on the new and changed files and formatted them. Informational only. The same ruff would reformat 2 OLD files that are in the received zip and were NOT touched here (`tests/unit/test_flashscore_closing_checks.py`, quote style of one f-string; `tests/unit/test_matching_alias_matcher.py`, a blank line at the end). They are most likely the two files the owner's ruff 0.17.6 already reformatted after build_20_2_2, because they differ by ruff version. What ruff 0.17.6 changes in the new files is unknown.
- Samples: SHA-256 of every file in `tests/fixtures/flashscore` before and after the build is the same (`sha256sum -c` result OK for all 5 files: `_notes.md`, the two pages, the two JSON files).

#### What was NOT verified
- That the new files pass ruff 0.17.6 (lint and format) and the locked mypy. Likely trouble spots: `ruff format` may re-lay a few lines or change a quote in the new test file; mypy strict on `dict[str, Any]` in the reader (`_text_field`) and on `pickle.loads` in a test.
- That the tests pass under `uv run pytest` with pytest-asyncio (the new tests are all synchronous; `asyncio.run(..., loop_factory=asyncio.SelectorEventLoop)` is used in a module fixture, as in A08-1 to A08-2.2).
- That the service starts and `/health` answers 200 (not run).
- That git on Windows keeps the seed file's line endings (the nested `.gitattributes` is the protection; the test of the line endings is the check on the owner's machine).
- Anything about the live site.

#### Decisions and assumptions
1. JSON with one team per line, and a `comment` key as the header (JSON has no comments). The file holds only the comment and the teams.
2. The generator takes the parse results (not a list of teams) so that team set and order are exactly those of `distinct_teams`; the order is not re-implemented.
3. Duplicate rule of the reader: same league key and name, or same id in one league. The same name or id in two leagues is allowed by the reader. A person has to look at a file that holds one name with two ids (A08-1 keeps such cases apart), so the reader refuses it.
4. Blank (only spaces) counts as empty. A name with spaces inside or around is NOT changed or refused by the reader; the real file has none.
5. `src/fanfeed/matching/data/.gitattributes` was added instead of editing the root `.gitattributes`: the root file only protects `tests/fixtures`, and with `core.autocrlf` on Windows git could turn the seed file's LF into CRLF, which would fail the byte test. The nested file is the only change of this kind; the root file is untouched.
6. `regenerate_team_seed.py` lists the two real page names (the same names as the A08 tests). If the owner collects newer pages later, that tool and the tests are updated in the same build.
7. The reader accepts a different path for tests; the default is only the committed file.
8. No change to A04 to A08-2.2 behavior.

#### Open problems
- Run the full check on the owner's machine (owner step below), and paste `git status --short`.
- Part 3.2 (the migration) must take the teams from this file and keep their order; the team id of our own (`teams.id`) is not in the file and is for 3.2 to decide (the seed file has the Flashscore id only).
- The two second spellings (`Newcastle Utd`, `Manchester United`) are still unknown to the matcher (part 4 and later aliases).


### Build 20, prompt A08-3.2 (part 3.2 of A08): the team seed migration (build_20_3_2)

**Reply status: ruff 0.17.6 did NOT run, and no ruff of any version was available.** `uvx ruff@0.17.6 --version` failed with a DNS error (the container has no internet). Code could run only in a reduced way: Python 3.12 (the project wants 3.13) with no pytest, pydantic, mypy, ruff or the other project packages, and `uv sync --locked` could not run. So `ruff check`, `ruff format`, `ruff format --check`, mypy, the real `uv run pytest` and the full check line are all marked NOT run below. The owner's `git status --short` output was NOT pasted with the prompt, so nothing is claimed about which file ruff changes on the owner's machine.

#### What changed
- New migration: `supabase/migrations/20261205120000_seed_teams_and_aliases.sql` (generated, 4022 bytes, SHA-256 `5e1ce90e8df7302482d14fde0d7c0429d2fe0f2aaad07493607719cd63d6c47d`).
- New code: `src/fanfeed/matching/team_seed_sql.py` (`render_team_seed_migration`, the pure generator; `sql_literal`; `MIGRATION_FILE_NAME`) and `src/fanfeed/matching/regenerate_team_seed_sql.py` (the command that writes the migration from the seed file).
- New data: `supabase/migrations/.gitattributes` (one line: the new file is `-text`, so git on Windows never changes its line endings; the first migration is not listed and is handled exactly as before).
- New tests: `tests/unit/test_matching_team_seed_sql.py` (59 cases).
- Changed test: `tests/unit/test_migration_files.py`. Its helper `real_sql()` asserted that the folder holds exactly one migration, which is no longer true. It now reads the A04 file by its name (`FIRST_MIGRATION`). No assertion about the A04 migration was weakened or removed; the "exactly these two files" check moved into the new test file.
- Changed docs: this section and the owner steps. No other file. No change to the seed file, `name_key`, the matcher, `errors.py`, any earlier migration, any ruff setting, `pyproject.toml`, the samples or a foundation file. No new dependency.

#### The migration: place, generation, method
- Name: `20261205120000_seed_teams_and_aliases.sql`, the Supabase CLI naming of the first migration (14-digit UTC timestamp, then the name). It is newer than `20261128120000_create_core_tables.sql`, so it is the last in order; the runner lists it second (test through `discover_migrations`, no database).
- Generation: `render_team_seed_migration(load_team_seed())`, pure and deterministic. To regenerate (cmd, in the project folder): `uv run python -m fanfeed.matching.regenerate_team_seed_sql`. A test checks that the committed file equals the generator output byte for byte, and that the command writes the same bytes. Never edit the file by hand. The header comment of the file says it is generated and how to regenerate it.
- Content: two inserts, `teams` first, then `team_aliases`. Rows are in the order of the seed file, with one comment line per league (`-- la-liga`, `-- premier-league`) that only groups the rows.
- Team id (decision): `teams.id` is the `flashscore_team_id` of the seed entry, exactly as written there. The seed file is the only source, so no id is invented. `teams.name` is the official name from the seed. The alias row is (`flashscore`, official name, the same id), so it points to the team by the real key of the table (`teams.id`, a text primary key), not by a numeric id.
- League: the `teams` table has NO league column (A04: `id`, `name`, `created_at`), and a league is linked only through `matches.league_id`. So there is nothing to reference and the league key is not stored (no schema change was made to add one). The league rows already exist from the first migration and are not touched.
- Idempotence: each insert ends with `on conflict do nothing`, the pattern of the first migration. The real unique keys are `teams.id` (primary key) and `team_aliases (source, alias)` (primary key `team_aliases_pkey`). A second run inserts nothing; a run when some rows exist inserts only the missing ones. Note: if a row with the same key but another content already exists, it is left as it is (`do nothing` does not update). The migration has no `delete`, `truncate`, `drop`, `alter` or `update`, and no `create`.
- Escaping: standard SQL string literals in single quotes, each single quote doubled (`'O''Brien'`). Nothing else is changed: a backslash is a plain character (PostgreSQL default `standard_conforming_strings = on`), letters with accents are written as they are (UTF-8). The generator refuses (with an error that names a position and a field, never a text of the input): no teams, an entry without an id, a blank league key, name or id, a league key that is not lower case letters, digits and single hyphens (it goes into a comment), a control character or a Unicode line or paragraph separator in a name or id, and the same id or the same name twice over both leagues (the alias key is global, and `on conflict do nothing` would drop the second row without a word).
- Plain PostgreSQL: no Supabase role, function or extension, no policy, no change of Row Level Security (it stays enabled with no policy), no `begin` or `commit` (the runner wraps the file in a transaction).
- Encoding: UTF-8 without BOM, LF, one newline at the end (the committed file is pure ASCII).
- Counts in the SQL: la-liga 20 teams and 20 aliases, premier-league 20 teams and 20 aliases, 40 and 40 in total, equal to the seed file. The two real names with a special character are `Atl. Madrid` and `Dep. A Coruna` (a dot); no real name has a quote, a backslash or a non-ASCII letter.
- Schema change: none.
- A new season with promoted or relegated teams needs a NEW seed migration (a new generated file with a newer timestamp). That is the planned way to change teams. Never edit an applied migration: the runner refuses it.

#### Tests (what they check)
- Committed file equals generator output (bytes); generator deterministic; the regeneration command writes the committed bytes and stops without writing on a missing or unusable seed file.
- File name follows the numbering and is last; the folder holds exactly the two files; the first migration's SHA-256 is unchanged (`469f78ba...6919`); the runner lists the new file second and plans only it when the first is applied (no database).
- Counts, independent of the generator (a line-by-line regex reading of the SQL against a plain `json.loads` reading of the seed file): 20 and 20 per league, 40 in total, rows under the right league, order of the seed file.
- Every seed name is in the SQL as an escaped literal in both inserts; the real special names are listed explicitly; MADE UP names with an apostrophe and a quote, a backslash, accents, an injection attempt (`x'); drop table ...`) are escaped and stay inside their literal; the exact layout of a MADE UP two-league output.
- Refusals of the generator (made up input) and the rule that no error echoes a text of the input.
- Exactly two statements, each `insert ... on conflict do nothing`; the conflict keys exist in the A04 migration; no `delete`, `truncate`, `drop`, `alter`, `update`, `create`, `grant`, `revoke`, `policy`, `begin`, `commit`, `rollback` (the allowed-exceptions list is empty on purpose); no Supabase-only name; no policy or Row Level Security change; only the two tables are touched.
- Encoding checks of the committed file and of the generator output; the header; the `.gitattributes` line; the five real samples against their recorded SHA-256 (skip with a reason when a sample is absent: 0 skips expected on the owner's machine).
- Deliberate breaks of the committed file (a name changed, an `on conflict` removed, CRLF, a `drop table` line added) each made several tests fail, as intended.

#### Checks of this build
- NOT run: `uvx ruff@0.17.6 --version` (DNS error), `uv sync --locked`, `uv run ruff check .`, `uv run ruff format .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `uv run python -m fanfeed.tools.samples check`, so the full check line of rule 4 was NOT run. Ruff changed nothing because it did not run.
- NOT run: the start of the service and `/health` (the packages are not installed here; nothing in the service changed).
- NOT run: applying the migration to PostgreSQL (none is installed here).
- Run in a reduced way (Python 3.12, the real source files loaded with stand-ins for the missing packages, and a small stand-in for pytest, none of them project files): `tests/unit/test_matching_team_seed_sql.py` 59 passed, 0 failed, 0 skipped. `tests/unit/test_migration_files.py`: 21 passed; the 3 `main(...)` tests failed only because the stand-in replaces the settings loader (not a project problem; they were not run for real). This is NOT `uv run pytest`.
- Hand checks of the new files: no line longer than 100 characters, `py_compile` of the four Python files is fine.
- Samples and earlier migration, SHA-256 before and after the build: identical for all five files of `tests/fixtures/flashscore` and for `20261128120000_create_core_tables.sql` (`sha256sum` listings compared; the values are in the new test file).

#### What was NOT verified
- That the new files pass ruff 0.17.6 (lint and format), the locked mypy strict and `uv run pytest`. Likely trouble spots for `ruff format`: a few line breaks in the new test file (the `SAMPLE_SHA256` dictionary, the `made_up` signature, the `parse_sql` row calls). The owner step below fixes layout automatically.
- That the migration runs on a real PostgreSQL, twice (that is for part 4).
- That `/health` answers 200.

#### Decisions and assumptions
1. `teams.id` = the Flashscore team id from the seed (the seed note of 3.1 left the choice to 3.2). It is the least invented option. Question for the owner below.
2. The league is not stored, because the schema has no place for it.
3. Bare `on conflict do nothing`, like the first migration, with the primary keys as the real conflict keys.
4. Doubled single quotes, not dollar quoting: simplest, standard, and safe for every name the seed can hold (control characters are refused).
5. The nested `supabase/migrations/.gitattributes` lists only the new file, so the first migration's handling does not change.
6. No change to A04 to A08-3.1 behavior except the `real_sql()` helper of `test_migration_files.py` (above).

#### Open problems
- `tests/integration/test_migrations_integration.py::test_both_leagues_are_seeded_once_and_no_teams` asserts that `teams` is empty after migrating. Once this migration exists that test will fail on a real database (40 teams). It was NOT changed here (it needs a database and part 4 owns the database tests). Part 4 must update it, and add the checks that the migration applied twice gives 40 teams and 40 aliases.
- Do NOT apply this migration to Supabase yet (after part 4).
- `Newcastle Utd` and `Manchester United` (second spellings) are still not aliases (later builds).

## Build 20, prompt A08-4.1: alias helpers and the async alias loader (build_20_4_1)

#### Where this build ran (read first)
- The build container had NO internet and no `psycopg`, `fastapi`, `structlog`, `selectolax` or `pytest-asyncio`. `uvx ruff@0.17.6 --version` FAILED (could not reach pypi.org). The only ruff in the container is 0.16.9, which is NOT the locked version.
- Therefore these are NOT run: `uv sync --locked`, `ruff check` and `ruff format` / `ruff format --check` with ruff 0.17.6, `mypy .`, `uv run pytest`, `python -m fanfeed.tools.samples check`, and the `/health` check. No claim is made that any of them passed.
- The owner did not paste `git status --short` (the prompt file ends after OUT OF SCOPE). So whether ruff changed any file on the owner's machine after build_20_3_2 is unknown.
- What WAS done: the new tests were run with plain pytest in the container against throw-away stand-ins for `psycopg`, `psycopg_pool`, `structlog` and `pytest-asyncio` (they live outside the project and are not in the zip). 24 new tests passed, 0 skipped. The whole `tests/` tree gave 2379 passed, 3 skipped, 19 failed, 54 errors; the untouched build_20_3_2 gave the same 19 failed and 54 errors with 2355 passed, so the difference is exactly the 24 new tests. The failures and errors come from the container (no fastapi, the stand-in psycopg, and `tests/fixtures/tool_tests/HANDMADE_small.har` being absent from the zip because `*.har` is excluded), not from this build. This is NOT the real check.
- Informal only, not the required check: ruff 0.16.9 was used as a guide. `ruff check .` passed with it and the new and changed files were formatted with it. It also reports three older files as "would be reformatted" (`test_flashscore_closing_checks.py`, `test_matching_alias_matcher.py`, `test_matching_team_seed_sql.py`), which were NOT touched: that is a 0.16.9 versus 0.17.6 difference, not a change in this build.
- Checksums of `tests/fixtures/` and `supabase/migrations/` (every file) before and after the work are identical (`sha256sum`, diff empty).

#### What changed
- `src/fanfeed/db/repositories.py` (A04 module, same layout, async style, bound parameters, `translating_errors`).
- NEW `src/fanfeed/matching/alias_loader.py`: `load_alias_matcher(conn)`.
- NEW `tests/unit/test_repository_aliases.py` (15 tests) and `tests/unit/test_matching_alias_loader.py` (9 tests).
- `tests/unit/conftest.py`: a session guard `migration_guard` that hashes `supabase/migrations/` before and after the session (the same pattern as the existing `real_sample_guard`). Nothing removed.
- No migration, no change to the seed file, name key, matcher, sample tools, API or any other docs file.

#### Alias helpers: what existed, what was added
- EXISTED (A04): `add_team_alias(conn, source, alias, team_id) -> bool` (idempotent insert, trims the alias, `AliasConflictError` on a different team), `find_team_by_alias`, `get_team`. The table key is `(source, alias text)` (`team_aliases_pkey`), so "the same alias" means the same source and the same trimmed text. The name key is not part of the table, and the storage layer does not compute it.
- So the owner's `add_alias` is the existing `add_team_alias`: no second function with the same job was added. CHANGED in it (A04 behavior, needed by this build): (1) the team is looked up first and an unknown id raises the new `UnknownTeamError`, before any insert (nothing is written and the transaction is not left aborted by a failed statement); (2) `AliasConflictError` now takes `(source, existing_team_id, requested_team_id)` and names the source and both ids, never the alias text; it keeps its base class, its place in `repositories.py` and its constraint name `team_aliases_pkey`; (3) if the alias row disappears between the insert and the look-up, it raises `DatabaseQueryError` (before it raised a conflict error with no ids). Return values and the other errors are unchanged.
- ADDED: `list_aliases(conn) -> list[AliasRow]`: `SELECT source, alias, team_id ... ORDER BY source COLLATE "C", alias COLLATE "C"` (the primary key, in byte order, so the order is total and does not depend on the database locale). Read only. It reuses `AliasRow` of the matcher (no second row type).
- Typed errors: `AliasConflictError` (existing type, reused) and `UnknownTeamError` (NEW, a `DatabaseConstraintError`; no existing type says "this team id does not exist", and as a subclass the existing integration test, which expects `DatabaseConstraintError` for a missing team, still holds). Driver errors are translated as before.
- `repositories.py` now imports `AliasRow` from `fanfeed.matching.alias_matcher`. That module imports only the domain, so there is no import cycle.

#### The loader
`load_alias_matcher(conn)` calls `list_aliases(conn)` and returns `AliasMatcher(rows)`. No other I/O, no cache or global (every call reads again and builds a new matcher), nothing caught: `EmptyAliasKeyError`, `AmbiguousAliasError` and database errors leave unchanged. It takes an open connection like the repository functions, so the caller decides the transaction.

#### Tests (offline)
- The A04 tests have no fake connection (only integration tests on a real PostgreSQL), so the smallest fake that follows the repository's own interface was built (`conn.cursor(row_factory=...)`, `execute`, `fetchone`, `fetchall`). It answers only the exact SQL texts of the repository (any other text, for example a value written into it, fails the test), checks that parameters are bound, and copies two table rules: the unique key and the byte order of the list. All data is labeled made up. It proves the Python logic, not the SQL.
- Helpers: stable order and typed rows; no side effect; the ORDER BY columns equal the primary key read from the migration text; new alias added after trimming; same alias same team twice changes nothing; same text under another source is another alias; same alias different team raises `AliasConflictError` naming the source and both ids and changes nothing; unknown team raises `UnknownTeamError` with no insert; blank alias; vanished row; timeout becomes a typed error; a hostile alias and a hostile team id (quotes, semicolons, `%s`, backslash, `DROP TABLE`) reach the database only as parameters and never inside the SQL text; every alias statement has the right placeholder count and no formatting; both new errors pickle and copy.
- Loader (fake `list_aliases` put in place of the name in the loader module): matches by the loaded rows; reads again on each call (rows changed between two calls; the first matcher stays a snapshot); empty table; empty-key and ambiguity errors unchanged (same type, values, args, text, no cause or context); a database error is the same object; it opens no file and only passes the connection on once; its source imports only the repository and the matcher.
- Loader on the committed seed (alias = official name, Flashscore, made up id `made-up-team-NN`): matches all 460 sides of the 230 real fixtures (110 and 120), no unknown. The test skips with a reason when a real page is absent (0 skipped here).
- Real samples are unchanged (existing session guard plus the checksum comparison above); migration files likewise (new `migration_guard` plus the checksums above).

#### What was NOT verified
- That the SQL runs on a real PostgreSQL (`list_aliases`, the team look-up, the insert, the conflict path, `COLLATE "C"`): part 4.2.
- Everything listed as NOT run above, including ruff 0.17.6 lint and format, mypy strict and `/health`.

#### Decisions and assumptions
1. No second `add_alias` function (see above); the owner is asked below whether the name matters.
2. `UnknownTeamError` is raised by a look-up BEFORE the insert, not by catching the foreign key error: it does not depend on the auto-generated name of that constraint and it keeps the transaction usable.
3. Conflicts follow the table's real key (source, exact trimmed text). Two spellings that differ only in case or punctuation are different rows for the database and for `add_team_alias`.
4. `ORDER BY ... COLLATE "C"`: capital letters sort before small ones; stable on every database.

#### Open problems
- Because of decision 3, an alias that differs only by case or punctuation from another alias of the same source and points to a DIFFERENT team is accepted by `add_team_alias`, and then `load_alias_matcher` raises `AmbiguousAliasError`. Nothing is guessed or hidden, but the problem shows at load time. Whether `add_team_alias` should also refuse a name-key clash is a question for the owner.
- Still open from 3.2: `tests/integration/test_migrations_integration.py::test_both_leagues_are_seeded_once_and_no_teams` asserts that `teams` is empty, which the seed migration contradicts (part 4.2). Do NOT apply the migration to Supabase yet.

## Build 20, prompt A08-4.2: team integration tests, docs edits and closing summary of A08 (build_20_4_2)

#### Where this build ran (read first)
- The build container had NO internet. `uvx ruff@0.17.6 --version` FAILED (DNS error: no lookup possible). The only ruff in the container is 0.16.9, which is NOT the locked version. So with ruff 0.17.6 these are NOT run: `ruff check`, `ruff format`, `ruff format --check` and the full check line of rule 4 (it starts with `uv sync --locked`, which also needs the internet). Ruff changed nothing, because the locked ruff never ran.
- The Python driver `psycopg` and the packages `structlog`, `fastapi`, `pytest-asyncio` are NOT installed here, and nothing can be installed. So the new integration tests could NOT be run with pytest, and neither could the unit tests. A PostgreSQL 16 server WAS available (started by hand, throw-away, outside the project, stopped after the work); it was used only through `psql` (see below). Integration tests: NOT run.
- The owner's `git status --short` was NOT pasted (the prompt file ends after OUT OF SCOPE). So whether ruff 0.17.6 changed a file on the owner's machine after build_20_4_1 is unknown.

#### What changed
- NEW `tests/integration/test_teams_integration.py` (14 tests, all skipped without `TEST_DATABASE_URL`, with the reason of `conftest.py`).
- CHANGED (expectations only, no test weakened or deleted): `tests/integration/test_migrations_integration.py` (`test_both_leagues_are_seeded_once_and_no_teams` is now `..._and_the_seed_teams_exist`: teams 0 became 40, as the part 3.2 note required) and `tests/integration/test_repositories_integration.py` (a constant `SEEDED_TEAMS = 40`; three counts now include the 40 seeded teams and aliases: teams 1 became 41, aliases 1 became 41, teams 0 became 40 after the rollback test). These tests were written when the database held no team; the seed migration changes that. No other line changed.
- Docs (the three foundation edits): `docs/07_ROADMAP_AND_BUILD_PLAN.md`, `docs/08_DECISIONS_LOG.md`. `docs/09_OPEN_ITEMS.md` was NOT touched (see below).
- `docs/BUILD_LOG.md`: this section and the new "Owner steps for next build".
- No source code, no migration, no seed file, no ruff setting, no dependency, nothing under `tests/fixtures`.

#### The integration tests (what they check)
Each test starts from an empty database with the real migrations applied (the `conn` and `migrated` fixtures of `conftest.py`), so repeated runs do not interfere.
- Migrations applied twice: the first run applies all, the second applies 0; every team and alias row and its row version (`xmin`) is identical after the second run and after running the SQL files again by hand. The checksums stored in the database equal the checksums of the files.
- Counts: 20 and 20 teams per league and 40 in total (expected side counted with `json.loads` of the seed file and the fixed numbers of A08-1; actual side counted by the database with `count(*)`; a league is read from the seed because `teams` has no league column); 40 aliases, all Flashscore.
- Every seeded team has exactly one alias, source Flashscore, equal to its official name, and the team name equals the seed name.
- The matcher loaded by `load_alias_matcher` from the database matches both sides of all 230 real fixtures (110 and 120; 460 sides), none unknown, the id equals the seed id of that name, the team is in the expected league, and its database name equals the raw name. Skips with a reason when a real page is absent.
- MADE UP variants of the 40 real names (upper case, lower case, extra spaces, punctuation changed, an accent added): 200 spellings, all match the same team for Flashscore and are unknown for 365Scores.
- Alias helpers on a real database: `list_aliases` has a stable byte order and the 40 rows; `add_team_alias` adds a new alias (MADE UP, source 365Scores); the same alias for the same team again returns False and changes nothing; the same alias for another team raises `AliasConflictError` (source and both ids, no alias text) and changes nothing; an unknown team id raises `UnknownTeamError` and changes nothing; a hostile MADE UP alias (quotes, semicolon, `DROP TABLE`, comment marks, backslash, `%s`) is stored and read back exactly and both tables stay whole.
- After adding a MADE UP 365Scores alias: all 40 Flashscore answers are unchanged, the alias matches only for 365Scores (also in upper case), is unknown for Flashscore and Rubiscore, and an official Flashscore name stays unknown for 365Scores. The test deletes what it added.
- Row Level Security is on for `teams` and `team_aliases` and no policy exists for them.
- The real samples and the migration files are unchanged by the tests (hashes before and after the module; the first migration against its recorded SHA-256).

#### Checks of this build
- NOT run: `uvx ruff@0.17.6 --version` (DNS error), `uv sync --locked`, `uv run ruff check .`, `uv run ruff format .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `uv run python -m fanfeed.tools.samples check`. The full check line of rule 4 was NOT run. Ruff changed nothing (it did not run).
- NOT run: the new integration tests, and all earlier tests (packages missing). Passed and skipped counts: none to report.
- NOT run: the start of the service and `/health` (fastapi is not installed here; nothing in the service changed).
- Run, informal only: ruff 0.16.9 (NOT the locked version, so NOT the check): `ruff check .` reported no error and `ruff format --check tests/integration` reported the 6 files there as formatted (it flagged one wrap in the new file, which was then fixed by hand and re-checked). It also says 3 older files "would be reformatted"; they are old files that were not touched (the 0.16.9 versus 0.17.6 difference noted in A08-3.1 and A08-4.1). `python3 -m py_compile` of the new test file: fine. No line is longer than 100 characters (checked with a script).
- Run with `psql` on a throw-away PostgreSQL 16 (database named `fanfeed_test`, local socket, nothing written into the project): both migration files applied in order, then both applied again (the second run only printed "already exists, skipping" notices and no error). Result: `teams` 40, `team_aliases` 40, Row Level Security on for `teams` and `team_aliases`, 0 policies. This checks the SQL itself. It does NOT run any of the new tests, `apply_migrations`, the repository or the loader.
- `python3 -m fanfeed.tools.samples check` (plain python, not `uv run`) printed "No rule violations" here. That is NOT counted as the check of rule 4.
- Samples and migrations, before and after: identical. `diff` of the SHA-256 listing of `tests/fixtures` (every file) and of `supabase/migrations` (every file) between the received zip and the delivered tree: no difference. The files changed in this build are exactly: the two edited docs, the two edited integration test files and the new test file (plus this log).

#### Docs edits
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: row A08 rewritten to "Teams: team study, name keys, seed data and migration, alias matcher" (needs A04, A07c; done when offline tests pass on every real fixture team and the migration seeds teams and aliases); new rows A08a ("Fixtures normalize and validate: records to internal matches, source mappings for matches, validation flags", needs A08) and A08b ("Fixtures save: idempotent write to `matches`, first real load", needs A08a); A08a and A08b added to the list of inserted steps (the sentence above the table and the heading of the Part A table); A09 now needs A08b; A18 now needs A08b (was A08, A17; now A08b, A17). Nothing else touched.
- `docs/08_DECISIONS_LOG.md`: new D28 (official names are Flashscore's spelling [OWNER]; exact matching on a normalized key; unknown teams flagged, never guessed; teams change through seed migrations). Every statement is in this log (A08-1 to A08-3.2). No existing decision changed or renumbered.
- `docs/09_OPEN_ITEMS.md`: NOT edited. The only item that names A08 ("Are the leagues still Premier League and La Liga only?") is not answered by this build.

#### Closing summary of A08 as a whole (builds 20_1 to 20_4_2)
**What exists now, and where**
- Team study (A08-1): `src/fanfeed/matching/distinct_teams.py` (`distinct_teams`), the study in this log (section "What the teams samples show").
- Name key (A08-2.1): `src/fanfeed/matching/name_key.py` (`name_key`: NFKD, casefold, NFKD, marks removed, non letters or digits become spaces).
- Alias matcher (A08-2.2): `src/fanfeed/matching/alias_matcher.py` (`AliasMatcher`, `AliasRow`, `TeamMatch`, `UnknownTeam`, `SourceCounts`) and `errors.py` (`EmptyAliasKeyError`, `AmbiguousAliasError`). Exact, per source, no fuzzy matching.
- Seed data (A08-3.1): `src/fanfeed/matching/data/team_seed.json` (40 teams), `team_seed.py` (generator), `team_seed_reader.py` (reader), `regenerate_team_seed.py`.
- Seed migration (A08-3.2): `supabase/migrations/20261205120000_seed_teams_and_aliases.sql`, built by `team_seed_sql.py` and `regenerate_team_seed_sql.py`. `teams.id` is the Flashscore team id; one Flashscore alias per team (the official name).
- Alias helpers and loader (A08-4.1): `add_team_alias`, `list_aliases`, `AliasConflictError`, `UnknownTeamError` in `src/fanfeed/db/repositories.py`; `src/fanfeed/matching/alias_loader.py` (`load_alias_matcher`).
- Integration tests (this build): `tests/integration/test_teams_integration.py`.

**Which tests protect it** (counts copied from the earlier sections; `def test` counts of the files in brackets): `test_matching_distinct_teams.py` and `test_matching_name_key.py` (A08-1 and A08-2.1: no count was recorded as passed; 22 and 33 test functions); `test_matching_alias_matcher.py` (81 passed in A08-2.2 on stand-ins; 43 functions); `test_matching_team_seed.py` (71 passed in A08-3.1, 6 skipped without the real pages; 44 functions); `test_matching_team_seed_sql.py` (59 passed in A08-3.2; 37 functions); `test_repository_aliases.py` (15) and `test_matching_alias_loader.py` (9) (24 new tests passed in A08-4.1); `tests/integration/test_teams_integration.py` (14, NOT run). All earlier runs were with stand-ins, never with `uv run pytest`.

**Real-sample results**: 40 teams, 20 per league (Premier League 20, La Liga 20), 40 aliases. Premier League 110 fixtures (220 sides), La Liga 120 fixtures (240 sides): 460 sides, all matched, 0 unknown (offline, A08-2.2 and A08-4.1, with made up ids). The two second spellings found in the JSON samples (`Newcastle Utd`, `Manchester United`) are unknown on purpose.

**Verified on a real database**: only this build, only with `psql` and only the SQL of the two migrations (applied twice: 40 teams, 40 aliases, RLS on, no policy). NOT verified on a real database: `apply_migrations`, the repository SQL (`list_aliases`, `add_team_alias`, `COLLATE "C"`), the loader, and every new integration test. NOT verified on Supabase: the migration was never applied there.

**Open risks**
- `add_team_alias` accepts two spellings of one source that differ only by case or punctuation and point to different teams; the loader then raises `AmbiguousAliasError`. Nothing is hidden, but it shows at load time (open from A08-4.1).
- Nothing in this log was run with ruff 0.17.6, the locked mypy or `uv run pytest` since build_20_2_2; the owner's first full run is still the real check.
- Two spellings per team exist across Flashscore sample kinds; only the fixtures spelling is an alias.
- A team that is not in the seed (a new season) is unknown until a new seed migration exists.

**Open items for A08a (fixtures normalize and validate)**
- Source mappings for matches (the internal match id and how a kickoff change keeps it): the schema has no `source_mappings` table yet (planned in A18); A08a must decide where the mapping lives.
- How an unknown team is flagged on a record (a validation flag, and what is saved or not saved in A08b).
- The meaning of `FixtureRecord.league_name` (the open A07a decision) and how the league id for `matches.league_id` is taken.
- Whether `add_team_alias` should refuse a name-key clash (question from A08-4.1).

#### What was NOT verified
- Everything marked NOT run above: ruff 0.17.6, the full check line, mypy, `uv run pytest`, the integration tests, `/health`, the migration on Supabase, the live site.
- That the new test file passes mypy strict with the real `psycopg` types. Likely trouble spots: `dict(team_rows)` on rows from `fetchall()`, the lambda sort key on `AliasRow`, and `Any` parameters.
- That `ruff format` keeps the new file as it is (it was formatted by hand and checked with ruff 0.16.9 only).
- That the `-k "alias or team"` selection catches every new test (every test name contains `team` or `alias`, and so does the file name).

#### Decisions and assumptions
1. Teams in the tests are told apart from the real data by the prefix `MADE UP` (aliases) and `made-up-` (ids).
2. The league of a matched team is read from the seed file, because `teams` has no league column.
3. "Accents removed" is tested as "an accent added" to the real name (the real names hold no accent), which the key must remove.
4. The three old tests that counted rows on an empty `teams` table were updated, not weakened: only the expected numbers changed, because the seed migration puts 40 teams in. The part 3.2 notes asked for this.
5. No bug fix in the code and no listed bug was found (the tests could not run against the driver).
6. D28 was added for the decision the owner recorded; it states nothing that this log does not support.

#### Open problems
- Run the integration tests on a test database (owner step below). If one fails, paste its name and the short error, never the connection string.
- Do NOT apply the migration to Supabase before the full check and the integration tests pass.

#### Fix after the owner's first run (same build, zip re-sent)
- The owner ran the full check on build_20_4_2 with ruff 0.17.6: `ruff check` passed, `ruff format` reformatted 3 files (not named in the output), `ruff format --check` passed (213 files), `mypy` passed (184 source files), `pytest` 2553 passed, 49 skipped. The samples check printed no rule violation.
- The owner ran the integration tests on a throw-away PostgreSQL 16 in Docker: 20 passed, 1 failed. The failure was a mistake in the NEW test `test_team_files_the_real_samples_and_migrations_are_what_the_tests_expect`: it compared the count of ALL files in `supabase/migrations` (4, with `.gitattributes` and `.gitkeep`) with the count of SQL migrations (2). Fixed: it now counts only the `.sql` files. No other change.
- The first attempt had typed the placeholder with `<` and `>`, which cmd reads as redirection, so nothing ran and nothing was applied to Supabase.

## Build 21, prompt A08a-1: fixtures normalize and validate, part 1 of 2 (build_21_1)

#### Where this build ran (read first)
- The build container had NO internet. `uvx ruff@0.17.6 --version` FAILED (DNS error). There is NO ruff at all in the container (not even another version). So with ruff 0.17.6 these are NOT run: `ruff check`, `ruff check --fix`, `ruff format`, `ruff format --check`, and the full check line. Nothing in this log says ruff passed.
- `pydantic`, `pytest`, `pytest-asyncio`, `structlog`, `mypy`, `psycopg`, `fastapi` are NOT installed and nothing can be installed (Python in the container is 3.12, the project needs 3.13). So `uv run pytest` and `uv run mypy .` are NOT run, and the earlier tests were NOT run.
- The owner's `git status --short` output was NOT pasted (the prompt ends after OUT OF SCOPE). So whether ruff 0.17.6 changed a file on the owner's machine after build_20_4_2 is unknown. The log of build 20_4_2 only says that `ruff format` reformatted 3 files (not named).
- Informal runs that are NOT the check: the 96 new tests were run once with a throw-away stand-in for pydantic and a stand-in for pytest (both written in /tmp, not in the project, not delivered): 96 passed, 0 failed, 0 skipped. The stand-in pydantic does not check types, so this proves the logic only. The real `uv run pytest` must still run.
- By hand (a small script, NOT ruff): every new line is at most 100 characters, no trailing spaces, one newline at the end of each file, no unused import, and no multi-line call that ruff would join into one line. Imports were ordered by hand after the isort rule (constants, classes, functions).

#### What changed
- NEW `src/fanfeed/validate/fixture_flags.py`: the flags in ONE place (enum of codes, severity, fixed message, two pure checks).
- NEW `src/fanfeed/pipeline/fixture_model.py`: the pipeline model `FixtureToSave`, `MatchResolution`, `HeldFixture`.
- NEW `src/fanfeed/normalize/lookup.py`: the lookup protocol `MatchLookup`, `MatchNaturalKey`, `MappedMatch`.
- NEW `src/fanfeed/normalize/fixtures.py`: `normalize_fixtures`, `NormalizedFixtures`, `NormalizeCounts`.
- NEW `tests/fakes/__init__.py`, `tests/fakes/match_lookup.py` (the in-memory fake), `tests/fakes/made_up_fixtures.py` (MADE UP builders).
- NEW tests in `tests/unit/`: `test_fixture_flags.py`, `test_fixture_model.py`, `test_normalize_fixtures.py` (MADE UP data), `test_normalize_fixtures_real_samples.py` (the real pages).
- `docs/BUILD_LOG.md`: this section and the new "Owner steps for next build".
- No migration, no database code, no dependency, no ruff setting, no change to `pyproject.toml`, `uv.lock`, A02 to A08 code, earlier tests, the docs other than this log, or anything under `tests/fixtures`. No change to the A02 `Match` model.

#### What the fixtures records look like when normalized
Observed in samples (the two real HTML pages, through `ReplayFetcher` and the A07c adapter; the kickoffs and ids were also read from the raw bytes of the pages by a second, independent reading):
- Scores: none. Neither page has a score field (`AG` and `AH`, the score keys of this feed, do not occur in any of the 230 entries) and the parser never fills one. Both leagues carry only upcoming matches.
- Status: all 110 Premier League and all 120 La Liga records are raw status `1`, provisional status `not_started`. No other status occurs. No minute exists in a fixtures record at all.
- Kickoff range (UTC): Premier League 2026-11-29 12:00 to 2027-01-30 17:30 (page fetched 2026-11-29 09:14:51, so 2 h 45 min to 62 days 8 h after the fetch). La Liga 2026-12-02 18:00 to 2027-02-28 16:00 (page fetched 2026-11-30 20:22:19, so 1 day 21 h to 89 days 19 h after the fetch). No kickoff is further than 365 days from the fetch, so the parser raised no warning (0 warnings, 2 skipped marker records per page, as in A07b).
- Duplicates and pairs: no repeated natural key, no repeated source id and no ordered pair of teams that meets twice in either page (so `duplicate_in_batch` and `suspect_pair` cannot fire on the real samples). The same pair meeting twice would come in a later part of the season, which the pages do not list.
- Teams: every one of the 460 sides matches the seed, so no `unknown_team`. The league key on every record is our league key (the A07a decision for `league_name`).
- Flags raised on the real samples: none. The normalizer output on both pages: 110 and 120 fixtures ready to save, 0 held, 0 flags (informal run, see above). Every fixture is `new` (the fake lookup is empty).
- Not shown by the samples, so only tested on made-up data: a finished fixture, a fixture with a score, a live fixture, a mapping, a changed kickoff, any held case.

How "no score yet" and "no minute yet" are expressed: the A02 `Match` has `minute`, `added_time`, `home_score` and `away_score` as `None` by default, and the A04 `matches` table has them as nullable columns with the checks "both scores or none", "added time needs a minute". So the existing model CAN say it without inventing a 0. A score of 0 or a minute of 0 is never written anywhere in this build.

#### The pipeline model decision
`Match` cannot be filled by the normalizer, but not because of a score: it needs an internal `id` (a new match has none until A08b creates it) and an `updated_at` (A04: "when the content last changed", which only the save step can say). So a smaller model, `FixtureToSave`, lives in the pipeline layer (`src/fanfeed/pipeline/fixture_model.py`): internal league id, home and away team ids, kickoff (UTC), status, the scores only if the record had them, source, source match id, `fetched_at` of the record (never the clock), the resolution, the internal match id or None, `kickoff_changed`, and the stored kickoff for a mapped match. It has no minute and no added time, because a fixtures list has none. It checks itself (UTC kickoff, two different teams, both scores or none, the fields that go with each resolution). A08b builds the `Match` from it, with `minute` None. The A02 model was not changed: no real defect was found.

#### The lookup protocol
`MatchLookup` (`src/fanfeed/normalize/lookup.py`) has two ASYNC methods, because the A04 repository functions that part 2 will use are `async def` functions that take an open connection:
- `find_mapped_match(source, source_match_id) -> MappedMatch | None` (the internal match id and the stored kickoff). The kind `match` is fixed by the method (`MAPPING_KIND_MATCH`), not an argument, because the lookup only asks about matches.
- `find_match_by_natural_key(key) -> str | None`, where `MatchNaturalKey` is (league id, home team id, away team id, kickoff), the A04 constraint `matches_natural_key`. Exact comparison only.
The in-memory fake is `tests/fakes/match_lookup.py` (it also records every question, so a test can prove that a held fixture was never looked up). The database version is part 2.

#### The resolution order (documented in `normalize/fixtures.py`, tested)
For each fixture that passed the checks without a lookup: (a) a mapping for (source, match, source match id) exists: that internal match is used, and if the kickoff differs from the stored one the fixture has `kickoff_changed` and the warning `kickoff_changed`; (b) otherwise a match with the exact natural key exists: it is used and `needs_mapping` is true; (c) otherwise the fixture is new (`needs_mapping` is true too). A mapping wins over a natural key match, and the natural key is not even asked then. No fuzzy criteria, no time window (that is A18).

#### The flags (one place: `FLAG_RULES` in `validate/fixture_flags.py`)
| Code | Severity | What happens | Rule |
| --- | --- | --- | --- |
| `unknown_team` | error | held | a team name matched no alias |
| `same_team` | error | held | home and away are the same team after matching |
| `league_mismatch` | error | held | the record's league key is not the league asked for |
| `duplicate_in_batch` | error (the later one) | later held, first kept | same natural key with another source id (also the same source id twice) |
| `status_score_mismatch` | error | held | not started with a score, or finished without a full score |
| `suspect_pair` | warning | both kept | same ordered pair, same league, kickoffs at most 14 days apart (exactly 14 days counts), different source ids |
| `kickoff_changed` | warning | kept | a mapped match whose kickoff differs from the stored one (A08b uses it) |
A flag message is a fixed sentence per code. It never holds a name, an id or any text from a page. The raw team names and the source id are on the held item. A held fixture lists every reason, in the order league, team, same team, status and score, duplicate.

#### What was reused from the parser (and not repeated)
The same raw name or the same source team id for home and away (a parse error), a kickoff more than 365 days from the fetch time (a parser warning), a repeated source match id (dropped with a warning), missing fields and unknown statuses (errors). New at this level: `same_team` after matching, `league_mismatch`, `unknown_team`, the duplicate and pair checks across the batch, the status and score check, and the linking. The parser's `skipped` and the number of its warnings are carried in `NormalizeCounts`.

#### Ruff
- Ruff 0.17.6 was NOT available and NO ruff ran, so there is nothing to report about what ruff changed. The owner's `ruff check . --fix && ruff format .` is the first real run on these files. The rules written into the new files follow the owner's list: constants on the right of `==` (only calls and variables are on the left in the new code), no ruff setting touched, `tests/contract_kit/runner.py` untouched.

#### Checks of this build
- NOT run: `uvx ruff@0.17.6 --version`, `uv sync --locked`, `uv run ruff check .`, `uv run ruff format .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `uv run python -m fanfeed.tools.samples check`. Passed and skipped counts of `uv run pytest`: none to report. The full check line is in the owner step below.
- NOT run: the start of the service and `/health` (fastapi is not installed here; nothing in the service changed).
- Run, informal only (stand-ins, see above): the 4 new test files, 96 tests, 0 skipped. The real-sample tests ran against the real pages (both present).
- Samples and migrations, before and after: identical. SHA-256 of every file in `tests/fixtures` and in `supabase/migrations` (13 files) compared between the received zip and the delivered tree: no difference. The new tests also hash the real samples, `_notes.md` and the migrations before and after the normalizer runs.

#### What was NOT verified
- Everything marked NOT run above, above all `mypy --strict` on the new files (likely spots: the `# type: ignore[misc]` on a frozen dataclass in `test_fixture_model.py`, and the generic `ParseResult[FixtureRecord]` in the made-up builders), and `ruff format` leaving the new files as they are.
- The real pydantic checks on made-up records (for example that `FixtureRecord` strips spaces from names); the informal run used a stand-in.
- The database lookup and the `source_mappings` table (part 2). Whether the protocol fits the real SQL.

#### Decisions and assumptions
1. The matcher class is `AliasMatcher` in the code (the prompt calls it `TeamMatcher`; no class of that name exists). Its `match(source, raw_name)` is used as is.
2. `normalize_fixtures(result, *, league_key, league_ids, matcher, lookup, now)` is async because the lookup is. `league_ids` maps our league key to the internal league id. In the seed both are the same slug; a test checks the two slugs in the first migration. A league key without an id, or a naive `now`, raises `ValueError`.
3. `now` is used for `normalized_at` only. A test runs everything with two different values and checks that nothing else differs.
4. `status_score_mismatch` is an ERROR (held), a choice of this build: a fixture that contradicts itself is not saved. The prompt did not give a severity. The real samples cannot show either direction, so both are tested on made-up data.
5. `duplicate_in_batch` also holds the later one of two records with the same source match id (the prompt only named different source ids). Reason: both would point at the same match with possibly different kickoffs. The parser already drops such a copy, so this only guards a parse result made another way.
6. The duplicate and pair checks look only at fixtures that are kept (a held fixture does not start a duplicate). The lookup is asked only for kept fixtures.
7. `suspect_pair` uses 14 days with the limit included, as asked; the same ordered pair only (the reversed pair is the return match and is not flagged).
8. `league_mismatch` relies on the A07a decision that `FixtureRecord.league_name` holds our league key. That decision is still an open question for the owner; if it changes, this check changes with it.

#### Open problems
- A mapped match whose NEW kickoff already exists as the natural key of ANOTHER match would break the unique constraint at save time. This build only asks the natural key for fixtures without a mapping, as the resolution order says, and has no flag for that case. A08b (or part 2) must decide: a new flag code, or a failed save that is reported.
- A mapped match whose teams differ from the stored match is not checked (the lookup returns only the id and the kickoff).
- One lookup question per fixture (up to two per fixture, 230 fixtures): fine for the free host, but part 2 may want one query for a whole batch.

#### Questions that block the next build
- None for part 2. Please answer the two open problems above before A08b.

## Build 21, prompt A08a-2: source_mappings, mapping repository, database lookup, closing summary of A08a (build_21)

#### Where this build ran (read first)
- Code: only plain Python 3.12 ran. NO internet, so `uvx ruff@0.17.6 --version` FAILED (DNS error) and there is no ruff at all. NOT run: `ruff check`, `ruff check --fix`, `ruff format`, `ruff format --check`, `uv sync --locked`, `mypy`, the real `pytest`, `samples check`, and the full check line.
- NO PostgreSQL in the container (no `psql`, no server). The integration tests were NOT run. Nothing here claims a real database accepted the migration or the SQL.
- The owner's `git status --short` output was NOT pasted (the prompt ends after OUT OF SCOPE), so whether ruff changed a file on the owner's machine after build_21_1 is unknown.
- `pytest`, `pydantic`, `psycopg`, `structlog`, `mypy` are not installed. Informal runs only, with throw-away stand-ins in /tmp (not delivered): a small pytest runner, and stubs for psycopg and a pydantic that does NOT validate or convert (so it does not turn a kickoff into UTC). Under them the 4 new offline test files gave 49 passed, 0 failed (21 + 7 + 17 + 4), and the earlier migration, seed-SQL, alias, normalizer and real-sample tests gave 151 passed and 1 failed: `test_made_up_kickoffs_are_utc_aware_in_every_fixture`, which fails only because the stand-in pydantic does not convert to UTC (unrelated to this build). This proves the logic only. The real `uv run pytest` must still run.
- By hand (small scripts, NOT ruff): no line over 100 characters, no trailing space, no unused import, and no multi-line call that ruff would join into one line (the script gave no false alarm on the already formatted project files).

#### What changed
- NEW migration `supabase/migrations/20261205150000_create_source_mappings.sql`; `supabase/migrations/.gitattributes` got one `-text` line for it (same rule as the seed migration: byte exact, LF).
- `src/fanfeed/db/repositories.py` (A04 file, additions only): `MappingKind`, `UnknownMatchError`, `MappingConflictError`, the SQL texts for mappings, `find_match_id_by_natural_key`, `find_source_mapping`, `get_mapped_match`, `add_source_mapping`. No existing function or error changed.
- NEW `src/fanfeed/db/match_lookup.py`: `DatabaseMatchLookup(conn)`, the database implementation of the part 1 `MatchLookup`.
- NEW tests: `tests/fakes/mapping_connection.py` (fake connection), `tests/unit/test_repository_mappings.py` (21), `tests/unit/test_database_match_lookup.py` (7), `tests/unit/test_source_mappings_migration.py` (17), `tests/unit/test_normalize_real_samples_database_lookup.py` (4), `tests/integration/test_source_mappings_integration.py` (14 tests, all skipped without TEST_DATABASE_URL).
- Earlier tests changed because a third migration file now exists (assertions adjusted, none weakened): `tests/unit/test_matching_team_seed_sql.py` (the seed file is now the SECOND of three, so "is the last in order" became "is the second in order", the exact file list has three names, the runner tests unpack three migrations), `tests/integration/test_migrations_integration.py` (the table list has `source_mappings`; `test_only_the_four_core_tables_exist_in_public` is now `test_only_the_known_tables_exist_in_public`), `tests/integration/conftest.py` (the `conn` fixture also drops `public.source_mappings`, first, because the foreign keys would otherwise leave it behind between tests).
- Part 1 protocol (`normalize/lookup.py`), normalizer, flags: NOT changed. The protocol could be implemented as written (async, two methods; the connection is given to the class, not to the methods).
- No new dependency, no change to `pyproject.toml`, `uv.lock`, any ruff setting, `tests/contract_kit/runner.py`, the real samples, or earlier migrations.

#### The migration
- File name: `20261205150000_create_source_mappings.sql` (after `20261205120000`). Creates `public.source_mappings` (source, kind, source_id, match_id, team_id, created_at), two indexes, RLS enabled, NO policy, no seed row, no BEGIN/COMMIT, plain PostgreSQL, all statements `if not exists` or idempotent.
- Unique key: `source_mappings_pkey` = primary key (source, kind, source_id). A primary key is a unique constraint on three NOT NULL columns.
- Checks: source in the three sources; kind in (`match`, `team`); source_id not blank.
- HOW `kind` IS HANDLED FOR THE FOREIGN KEY: two nullable columns, `match_id` references `matches (id)` and `team_id` references `teams (id)`, with the CHECK `source_mappings_one_target`: kind `match` needs match_id and no team_id; kind `team` needs team_id and no match_id. Both foreign keys use the default NO ACTION (a mapped match or team cannot be deleted by accident).
- The source's own id is stored exactly (no trimming); only an empty or blank one is refused (in Python and by the CHECK).

#### Repository and lookup
- `add_source_mapping(conn, source, kind, source_id, internal_id) -> bool`: checks the internal id exists first (nothing written otherwise), then `INSERT ... ON CONFLICT (source, kind, source_id) DO NOTHING`. True = new, False = same mapping already there (nothing written). Another internal id: `MappingConflictError` (a `DatabaseConstraintError`; names source, kind and both ids, never the source id). Unknown match: new `UnknownMatchError` (no existing error fits: `UnknownTeamError` names a team). Unknown team (kind `team`): the existing `UnknownTeamError`. A blank source id: `ValueError`.
- `find_source_mapping`, `get_mapped_match` (mapping joined with its match in ONE query; kickoff returned in UTC), `find_match_id_by_natural_key` (exact A04 key; A04 had no such function, it is new; a naive kickoff is a `ValueError`).
- All SQL is a fixed text with bound parameters; the kind is a bound parameter too. Errors leave through `translating_errors`.

#### Docs edits
- `docs/04_ARCHITECTURE.md`: one short paragraph under the data model (`source_mappings` exists; resolution mapping, then natural key, then new; held items are not saved).
- `docs/08_DECISIONS_LOG.md`: new row D29 (match resolution order; held fixtures are reported, not saved; no invented scores). No existing row changed.

#### Ruff
- Ruff 0.17.6 did NOT run, so there is nothing to report about what ruff changed. The first real run is the owner's `uv run ruff check . --fix && uv run ruff format .`. Constants are on the right of `==` in the new code; no ruff setting touched.

#### Checks of this build
- NOT run: `uvx ruff@0.17.6 --version`, `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest` (no passed or skipped counts to report), `uv run python -m fanfeed.tools.samples check`, the service start and `/health` (nothing in the service changed).
- NOT run: all 14 integration tests (no PostgreSQL).
- Run informally only: see "Where this build ran".
- Unchanged, compared with the received zip: every file in `tests/fixtures` (identical) and the two earlier migrations (SHA-256 469f78ba... and 5e1ce90e..., identical).

#### What was NOT verified
- Everything above marked NOT run. Above all: that PostgreSQL accepts the migration and enforces the keys (integration tests), `mypy --strict` on the new code, and that `ruff format` leaves the new files unchanged.
- The real-sample tests ran only under the non-validating stand-in.
- The migration was NOT applied to Supabase.

#### Decisions and assumptions
1. Mapping functions live in `repositories.py` (A04 style); the lookup class is a separate small module.
2. `get_mapped_match` uses one join query instead of mapping query plus `get_match` (halves the queries per fixture).
3. The conflict error does not carry the source id text (as for aliases).
4. Source ids are never trimmed or lower-cased.
5. The migration file gets a `-text` line in `.gitattributes`, as the seed migration did.
6. The integration module deletes the mappings and the `made-up-` matches after it ends; each test already starts from dropped tables.

#### Open problems
- A mapped match whose new kickoff equals the natural key of ANOTHER match would break `matches_natural_key` at save time (from part 1, still open for A08b).
- A mapped match whose teams differ from the stored match is not checked.
- Up to two queries per fixture (about 230 per run). Fine locally; over the Supabase network A08b may want one query per batch.
- Between the existence check and the insert a match could vanish; the foreign key then raises a typed `DatabaseConstraintError` (not `UnknownMatchError`). Harmless; nothing is written.

#### Closing summary of A08a as a whole (builds 21_1 and 21)
- What exists: the fixture pipeline model (`pipeline/fixture_model.py`), the flags in one place (`validate/fixture_flags.py`), the `MatchLookup` protocol and `normalize_fixtures` (`normalize/`), the `source_mappings` table (migration 3), the mapping functions and `DatabaseMatchLookup` (`db/`). It reads and normalizes; it writes no match (A08b).
- On the real samples (part 1 informal run, repeated here under the stand-in): 110 and 120 fixtures to save, none held, no flag, every fixture new.
- Protected by: part 1 tests (96 informal passes in its log), this build's 49 offline tests, 14 integration tests, the sample and migration hash guards.
- Verified on a real database: NOTHING yet. Verified without one: logic only, with fakes and stand-ins.
- Open items for A08b: save matches from `FixtureToSave` (build the `Match`, minute None), add the mapping after a natural-key hit or a new match, use `kickoff_changed` to change a kickoff, decide the natural-key clash above, one query per batch if needed, and the first real load.
- Migration name: `20261205150000_create_source_mappings.sql`. `kind`: one nullable column per kind plus a CHECK. Ruff: 0.17.6 not available, nothing changed by ruff known.

#### Questions that block the next build
- None. Please run the owner step below and paste the results.

## Build 22, prompt A08b-1: fixtures save step and its repository additions, part 1 of 3 (build_22_1)

**Built NOT RUN.** This build was made in a sandbox with no internet, no Python 3.13, no ruff 0.17.6, no mypy, no pytest and no PostgreSQL. Nothing below was executed: no test ran, no ruff command ran, no integration test ran. The code was only byte-compiled with Python 3.12 (syntax) and read by hand. Everything is therefore UNVERIFIED until the owner runs the check line. Ruff version used: none (0.17.6 could not be fetched, so ruff check, ruff format, ruff format --check and the full check are NOT run). What ruff changed: unknown. The code was written in ruff style (line length 100, no line over 100 characters found by a simple count) but never formatted by ruff, so `ruff format` may well rewrite some lines; that is expected and harmless. The `git status --short` output was not pasted with the prompt, so nothing could be said about other files.

**Files.** New: `src/fanfeed/pipeline/save_fixtures.py` (the two layers and the report), `src/fanfeed/db/fixture_store.py` (the database `FixtureStore`), `tests/fakes/fixture_store.py` (in-memory store, also a `MatchLookup`), `tests/fakes/recording_connection.py`, `tests/unit/test_save_fixtures.py`, `tests/unit/test_repository_batches.py`, `tests/unit/test_database_fixture_store.py`, `tests/integration/test_save_fixtures_integration.py`. Changed: `src/fanfeed/db/repositories.py` (additions at the end only; no existing function changed), `docs/BUILD_LOG.md`. No migration, no sample, no other document changed. No runtime service code changed, so `/health` was not checked.

**The two layers.** DECIDE is `decide_save(normalized, state, *, now, new_id)`: a plain function. Input: the `NormalizedFixtures` and a `StoredState` (the stored matches of the batch found by source match id and by natural key, already read). Output: a `SavePlan` (inserts, updates, mappings to add, a count of unchanged, held entries). It reads nothing, writes nothing, never calls `new_id` unless a match is new, and changes none of its inputs. The stored rows are the truth: the resolution the normalizer wrote on a fixture is not trusted, because the database may have moved. APPLY is `apply_plan(store, plan)`: insert matches, update matches, add mappings, in that order (a mapping needs its match). If the database reports another number of rows than planned, a `DatabaseQueryError` is raised and the transaction rolls back. `save_fixtures(store, normalized, *, now, new_id, timer)` runs read, decide and apply inside one `store.transaction()` and returns a `SaveReport`.

**Rules (each is tested in `test_save_fixtures.py`).**
1. HELD fixtures of the normalizer (an ERROR flag) are never written; they are in `report.held` with their flag codes, the source match id and the raw team names.
2. New match: match and mapping (source, kind `match`, source match id) are written in the one transaction.
3. Found by mapping: updated only if kickoff, status or score differ. Otherwise nothing is written and `updated_at` does not move. The comparison also runs inside the SQL statement (`IS DISTINCT FROM`), so a row whose content is already the new content gets no new version.
4. Found by natural key without mapping: the mapping is added; the match is updated only if its content differs. In the report such a fixture counts as `unchanged` (the match) and one `mappings_added`.
5. A kickoff change that would give the match the natural key of another stored match: the fixture is HELD with reason `key_conflict`, nothing is overwritten, other fixtures of the batch are saved. The error type is new, `MatchKeyConflictError` (a `DatabaseConstraintError` that names the two internal match ids and no source text). No existing error fits: `AliasConflictError` and `MappingConflictError` are about aliases and source ids. The error is built in DECIDE and its text goes in `HeldEntry.detail`; it is never raised, because nothing was written yet.
6. Two more holds, also for that fixture only, added because overwriting would be wrong: `identity_mismatch` (the mapped stored match has other teams or another league than the fixture) and `match_targeted_twice` (an earlier fixture of the batch already points to the same stored match, which would make one UPDATE statement ambiguous).
7. A fixture without a score never erases a stored score (the fixtures list simply has none). Minute and added time of a stored match are never touched. An inserted match has minute None.
8. One league = one transaction; a failure leaves nothing of that league; the step gets one league's result, so other leagues are never read or changed.
9. Saving the same input twice gives zero inserts, zero updates, zero mappings added and no write statement.

**Repository functions.** Existing and used unchanged by this build: `find_match_id_by_natural_key`, `get_mapped_match`, `add_source_mapping` (A08a, one fixture at a time; used by `DatabaseMatchLookup` only), `upsert_match` (A04, one match at a time; NOT used here, because it needs an `updated_at` decision per row and cannot be batched). Added (end of `repositories.py`, typed, bound parameters only, errors through `translating_errors`): `get_match_states_by_mapping`, `get_match_states_by_natural_keys`, `insert_matches`, `update_match_contents`, `add_match_mappings`, the types `StoredMatchState`, `MatchContentUpdate`, `NaturalKey` and the error `MatchKeyConflictError`. Each function is ONE statement for any batch size and makes no query for an empty batch. The many rows travel as ONE bound `jsonb` parameter that the statement unpacks with `jsonb_to_recordset`; the source id list is one bound text array (`= ANY(%s)`). Datetimes are sent as ISO text with offset and cast to `timestamptz` by the column types of the recordset. Why JSON and not arrays: a list of only `None` scores (every not-started fixture) has no type for the driver to see, and the JSON form avoids that question. UNVERIFIED on PostgreSQL until the integration tests run.

**Queries per league.** Read: 2 (mappings, natural keys). Write: at most 3 (insert matches, update matches, insert mappings); a step with nothing to do makes no query. So 4 for a first load of a league with only new fixtures, 2 for a second identical run, never more than 5, for 1 or 120 fixtures. The integration test counts them (one cursor per query) and expects exactly these numbers. NOT measured, because no database ran. Not included: the normalizer's `DatabaseMatchLookup` asks 1 or 2 questions per record (A08a); that is one query per fixture and breaks the "few queries" rule. It is an open problem for part 2 (below).

**Known limit.** A fixture that is missing from a later response is NOT deleted and NOT changed. This step only sees what the current response contains; a match that vanished from the page keeps its last stored content.

**Report.** `SaveReport`: source, league id, inserted, updated, unchanged, mappings_added, held (tuple of `HeldEntry`: source match id, home and away text, reason, flag codes, a fixed detail sentence), warning_flags (count), elapsed_seconds from the injected `timer`. No database URL, no secret, no page text. For a hold by flags the team text is the raw source names; for a hold made by this step it is the internal team ids (the names are no longer known there).

**Decisions and assumptions.**
- Internal match id: the injected `new_id`, default a random UUID without dashes (`uuid.uuid4().hex`). Nothing earlier fixed a format. If the owner wants another id format, only `new_internal_match_id` changes.
- `updated_at` of every inserted or really changed row is the injected `now` (UTC), never the fixture's `fetched_at`.
- `source` of a match is written together with a real change and never alone (A04 rule).
- The save step takes a `FixtureStore` protocol; `DatabaseFixtureStore` is the PostgreSQL version. Its `transaction()` is `conn.transaction()`: a real transaction on a fresh `Database.connection()`, a savepoint if the connection already ran queries.
- A swap of two kickoffs between two stored matches in one batch is treated as a collision (conservative): both are held.

**What was NOT verified.** Everything: no test, no ruff, no mypy ran. In particular: that the SQL is accepted by PostgreSQL (`jsonb_to_recordset` with `timestamptz`, the row-wise `IS DISTINCT FROM`, `INSERT ... SELECT ... RETURNING`); that the row counts the functions return are right; the query counts; the second-run proof (`xmin`, `updated_at`); ruff formatting and lint (including import order and SIM rules); mypy strict on the new code; that the earlier tests still pass (no earlier file was changed apart from the end of `repositories.py`). Sample and migration files were not touched; their checksums were not compared by a test run (the integration module compares them before and after when it runs).

**Open problems and questions for part 2.**
1. `normalize_fixtures` asks the lookup per record (1 or 2 queries each). For a league of 120 fixtures that is up to 240 queries before the save. Proposal: part 2 builds one batch-backed `MatchLookup` from `get_match_states_by_mapping` and `get_match_states_by_natural_keys` (a read of the whole batch, then answers from memory), so the normalizer needs no per-record query. Is that allowed (it changes no A08a behavior, only adds a lookup class)?
2. Whether the owner wants the held list also saved or logged somewhere (this step only returns it).
3. The internal match id format (see decisions).

## Build 22, prompt A08b-2: the `load_fixtures` pipeline function, part 2 of 3 (build_22_2)

**Built NOT RUN.** This build was made in a sandbox with no internet, no Python 3.13, no ruff, no mypy, no pytest and no PostgreSQL (and no project dependencies at all). Nothing below was executed. `uvx ruff@0.17.6 --version` was the first command and FAILED (no network: it could not fetch from pypi.org), so ruff check, ruff format, ruff format --check and the full check are NOT run, and no other ruff version was used. What ruff changed: unknown. The new files were only byte-compiled with Python 3.12 (syntax), scanned by a small script for unused imports and lines over 100 characters (none found), and read by hand. The integration tests were NOT run (no PostgreSQL). The `git status --short` output was not pasted with the prompt, so nothing could be said about other files; no file other than the build files below was changed. The checksums of all 14 files in `tests/fixtures/` and `supabase/` are identical before and after this build (compared with sha256sum).

**Files.** New: `src/fanfeed/pipeline/load_fixtures.py`, `tests/fakes/load_fakes.py`, `tests/unit/test_load_fixtures.py`, `tests/unit/test_league_summaries.py`, `tests/integration/test_load_fixtures_integration.py`. Changed: `src/fanfeed/db/repositories.py` (additions at the end only: `LeagueSummary` and `get_league_summaries`; no existing function changed) and this file. No migration, no sample, no docs/07, docs/08, README.md or CLAUDE.md change. No change to the save step, the normalizer, the loader, the registry or the fetchers. No runtime service code changed, so `/health` was not checked.

**The function.** `load_fixtures(league_keys, database, fixtures_source, *, mode, timer, now, new_id, league_ids, config, hooks) -> LoadResult`. `mode` (`LoadMode.WRITE` or `LoadMode.DRY_RUN`) has NO default on purpose, so a caller always says whether rows may be written. For each league key, in order: (1) the alias matcher is built from the database (A08 loader); (2) the Flashscore fixtures adapter, resolved once from the source side, fetches and parses the page (ONE call per league; it fetches through the source's `ResilientFetcher`); (3) the page is normalized (A08a, with the database `MatchLookup`); (4) WRITE: `save_fixtures` (A08b-1, one transaction for the league); DRY_RUN: the stored state is read (`read_state`) and only `decide_save` runs, and the plan is returned. It returns a `LoadResult`: one `LeagueLoadReport` per league (status SAVED, PLANNED or FAILED; the `SaveReport`; the `SavePlan` in dry-run; the failure) and `succeeded`, a boolean for the exit code of part 3.

**Rules (each is tested in `test_load_fixtures.py`).**
1. A typed source error (`SourceError`) is recorded in that league's report; nothing is written for that league; the next league still runs. A typed database error (`DatabaseError`, also one from building the matcher) is recorded the same way. The failure holds the stage (`source` or `database`), the error class name and the message with every URL replaced by `***` (`redact`), cut at 300 characters.
2. Any other exception is NOT caught. It propagates after the cleanup. Note: the matcher's own typed errors (`AliasTableError`, a `FanFeedError` that is neither a source nor a database error) also propagate, because the prompt names only the two kinds; a broken alias table would break every league anyway.
3. The fetchers and the pool are closed at the end, on success and on error (`fixtures_source.aclose()` first, then `database.close()`; both are tried). If an error is already on its way, an error of the cleanup is dropped so the first error is the one that is seen. After a good run an error of the cleanup is raised.
4. ONE adapter call per league, no loop that repeats, no schedule, no retry of its own. NOT changed and still in force: the retry layer inside `ResilientFetcher` and the A06a rate limit. If that retry layer retries, the source gets more than one HTTP request for that league; the number depends on the A06a settings (`flashscore_max_attempts`). The prompt rule "at most one request per league" is met by this function; it is not enforced below it.
5. `succeeded` is True only when every requested league succeeded (and at least one was requested). Held items are reported (`held_total`, `report.held`) and are not a failure. A failed summary read is recorded (`summary_failure`) and does not change `succeeded`.
6. The request is checked before anything is fetched or read: an empty list and a league key twice raise `LoadRequestError`; a key that is not configured raises the configuration's own `UnknownLeagueError` (it names the configured keys); a key without an internal league id raises `LoadRequestError`.
7. The source side is injected (`FixturesAccess`: `AdapterRegistry` fits as it is; `StaticFixturesAccess(adapter, *closers)` wraps one adapter, for part 3's `--from-samples` with a `ReplayFetcher`: pass `replay.aclose` as a closer). The function never reads an environment variable, never prints and never logs. A report holds counts, ids, flag codes, team names and short redacted error texts.

**Dry-run.** Same path up to and including the normalizer (those are database READS: aliases and the per-record lookups), then one `read_state` and `decide_save`. No transaction is opened, no write method of the store is called, and the report is the plan: `report` holds the counts of what WOULD be done (inserted, updated, mappings added, unchanged, held) and `plan` is the full `SavePlan`; `written` is always False. The unit test uses a store that fails on any write and checks that only `read_state` was called.

**The summary.** After the last league ONE query (`get_league_summaries`, one bound array, `GROUP BY league_id`) reads, for every requested league in the order asked: number of matches, earliest and latest kickoff in UTC. A league without matches has 0 and no kickoffs. It is returned in write and in dry-run (the current state). One more pooled connection is used for it.

**Connections.** Per league three short pooled connections, one after the other: matcher, normalizer lookups, save (a fresh connection, as `DatabaseFixtureStore` asks). None is held while the page is fetched. So a run of two leagues opens 7 connections one at a time (the unit test checks the number).

**Hooks.** The database pieces are `LoadHooks` fields with the real functions as defaults (`load_alias_matcher`, `DatabaseMatchLookup`, `DatabaseFixtureStore`, `get_league_summaries`). The unit tests replace them with in-memory fakes; a later build can replace one (for example the lookup, see open problem 1) without changing `load_fixtures`.

**Tests.** Unit (made up data, labeled): both leagues in order; the order asked is the order run; one league; a second identical run writes nothing; a typed source error in league one and in league two; a typed database error in one league (the fake store restores its data like a rollback); a database error while building the matcher (no request is made); held items are not a failure; an unexpected exception propagates after the cleanup (first and second league); a cleanup error does not hide the first error; a cleanup error after a good run is raised; unknown league key fails before any fetch (also with a fetcher that fails the test if it is reached); empty request, repeated key, missing league id; at most one call per league; dry-run writes nothing and returns the plan; dry-run on saved data plans nothing; dry-run isolates a source error; the summary (order, zero, dry-run, read once, a failed read); no secret in any report (an environment variable with a made-up URL is set and the function must not read it; URLs in error texts are redacted); the registry fits; the report checks itself; and one test on the REAL samples through `ReplayFetcher` (reads only; skips with a reason if a sample is missing) that runs the whole path with an empty alias table, so every fixture is held, nothing is written, there are exactly 2 requests and the replay fetcher is closed. Repository unit tests for `get_league_summaries` (no query for an empty list, one query, order and zero fill, UTC, typed error). Integration (real PostgreSQL after all migrations, skipped without TEST_DATABASE_URL): write mode on the REAL samples of both leagues and a second identical run (zero inserts, updates and mappings added; `xmin` and `updated_at` of every match and mapping unchanged although the second run has a later `now`); both pools closed (a closed pool refuses a probe); dry-run on an empty database (zero rows in `matches` and `source_mappings`, the plan equals what the next real run then does); dry-run after a real run changes nothing; one league forced to fail (MADE UP typed source error) while the other is saved and nothing of the failed league is stored; the returned summaries equal queries on the database. The integration module hashes the samples and migrations before and after.

**Decisions and assumptions.**
- The internal league id of a league key is the key itself by default (the seed migration uses the keys as ids, as `flashscore/config.py` says); `league_ids` can override it.
- `now` is read once per league and used for the normalizer's `normalized_at` and the save's `updated_at`; default `datetime.now(UTC)`.
- Failure text: `redact(str(error))[:300]`, class name kept. Typed errors already avoid secrets; this is a second guard.
- The source side takes the "registry or adapter" through the small `FixturesAccess` protocol, because an adapter alone has no way to close its fetcher.
- A run with `database` given to it is the run that closes it: a `Database` cannot be reopened, so every run needs a new one.

**What was NOT verified.** Everything: no test, no ruff, no mypy ran. In particular: that the new SQL (`GROUP BY`, `min`/`max` of `timestamptz`, `= ANY(%s)` with a text list) is accepted by PostgreSQL; the integration tests, the expected 110 and 120 fixtures (taken from the A08b-1 integration test, not measured); the second-run proof; that mypy strict accepts the protocols (`LoadDatabase` against `Database.connection`, `FixturesAccess` against `AdapterRegistry`, `LoadHooks` defaults), the `slots=True` dataclass with function defaults, and the structural fakes in `tests/fakes/load_fakes.py`; ruff lint and format; that the earlier tests still pass; timing and memory of a real run.

**Open problems and questions for part 3.**
1. `normalize_fixtures` still asks the database lookup per record (1 or 2 queries each, A08b-1 open problem 1, not answered in the part 2 prompt, so NOT changed). For a league of about 120 fixtures that is up to about 240 queries inside ONE `Database.connection()` block, which has a 10 second limit (`OPERATION_TIMEOUT_SECONDS`). On a remote database with ordinary latency this may run out and the league would fail with a `DatabaseTimeoutError` (typed, so it is recorded and isolated, but the league would not load). The first real run on a test database will show it. The fix is the batch-backed `MatchLookup` proposed in A08b-1 (one read per league, answers from memory); it can be passed through `LoadHooks.make_lookup` without changing this function. Is it allowed in part 3?
2. Should a typed alias table error (`AliasTableError`) be recorded per league like the two kinds above? Now it propagates.
3. Should a failed summary read turn `succeeded` False? Now it does not.
4. Part 3 needs a `Database` and a `Settings` object; this function does not read the environment, so the command must.

## Build 22, prompt A08b-3: the load command, docs and closing summary of A08b, part 3 of 3 (build_22)

**Built NOT RUN against the project's real toolchain.** This sandbox had NO internet (`uvx ruff@0.17.6 --version` was the first command and FAILED with a DNS error), no project dependencies (`psycopg`, `psycopg_pool`, `structlog`, `tenacity`, `fastapi`, `pytest-asyncio`, `curl_cffi` were not installed and `uv sync --locked --offline` failed), no `uv.lock` toolchain, and NO running PostgreSQL (the server binaries exist but there is no Python driver and no database was started). So: **ruff 0.17.6 did NOT run. `ruff check`, `ruff check --fix`, `ruff format`, `ruff format --check` and the full check line are NOT run.** No other ruff version is claimed as the check. The `git status --short` output was NOT pasted with the prompt, so nothing is known about files other than the build files. Integration tests: NOT run. Measurements: NOT measured.

**What did run (informal, NOT the check).** Only a different ruff, 0.16.9 (the one on this sandbox), as an aid: `ruff check` found nothing in `src` and `tests`, and I let `ruff format` of 0.16.9 format the 3 files this build wrote or touched (see below). `ruff format --check .` of 0.16.9 would still reformat 6 older files that this build did not touch (`tests/fakes/fixture_store.py`, `tests/unit/test_flashscore_closing_checks.py`, `tests/unit/test_load_fixtures.py`, `tests/unit/test_matching_alias_matcher.py`, `tests/unit/test_matching_team_seed_sql.py`, `tests/unit/test_repository_batches.py`); this may be a difference between ruff versions or hand formatting of earlier builds. The owner's `ruff format .` with 0.17.6 decides. The new unit tests also ran under pytest 9.1.1 with throw-away stand-ins for the missing libraries (empty stubs for `structlog`, `tenacity`, `fastapi`, `psycopg`, `psycopg_pool`; kept in /tmp, NOT delivered): `tests/unit/test_load_fixtures_command.py` gave **28 passed, 0 failed, 0 skipped** (the real-sample tests were not skipped: both pages and `_notes.md` are in the project). That is not the real run: the stand-ins replace the database driver, and `pytest-asyncio` was absent, so the earlier async file `tests/unit/test_load_fixtures.py` could not run here (30 of its tests fail without it for that reason only). mypy 2.3.1 with `--strict` on the new command module and its unit test file (the other libraries as `Any`): no issues; it found one real typing error in my first draft of the command (fixed). The three new files have no line over 100 characters and no unused import (ruff 0.16.9 lint).

**Files.** New: `src/fanfeed/pipeline/load_fixtures_command.py`, `tests/unit/test_load_fixtures_command.py`, `tests/integration/test_load_fixtures_command_integration.py`. Changed: `src/fanfeed/pipeline/load_fixtures.py` (see next paragraph), `docs/08_DECISIONS_LOG.md` (D30), `README.md` (section "Load fixtures"), this file. Not edited: `docs/07_ROADMAP_AND_BUILD_PLAN.md` (the A08b row, "Fixtures save: idempotent write to `matches`, first real load", still matches what was built), `CLAUDE.md`, any other foundation file, any migration, any sample, the sample tools, Dockerfile, render.yaml, the API. No runtime service code changed, so `/health` was not checked.

**One change to `load_fixtures.py`, listed on purpose.** The prompt asks for `python -m fanfeed.pipeline.load_fixtures`, and `load_fixtures` is a module (a file), not a package, so Python runs that file. The file got a short `if __name__ == "__main__":` block at its end that imports `main` from the new command module and exits with its code. Nothing above it changed in behavior; importing the module still does nothing. The command itself lives in `load_fixtures_command.py`, so the pipeline function stays free of environment, printing and exit codes. (The other way, turning the file into a package, would have moved a 490-line accepted file.) The formatter of ruff 0.16.9 also joined two signature lines in that file (formatting only).

**The command.** `uv run python -m fanfeed.pipeline.load_fixtures [--league KEY]... [--dry-run] [--from-samples]`.
- `--league` is repeatable, choices are the configured keys (`premier-league`, `la-liga`), default both; an unknown key is an argparse usage error that lists the keys (exit 2); a key given twice runs once.
- `--dry-run` runs `load_fixtures` with `LoadMode.DRY_RUN` (fetch, normalize, database reads, no write, no transaction).
- `--from-samples` never builds the live source side. It reads `tests/fixtures/flashscore/_notes.md`, takes for each requested league the NEWEST saved fixtures page whose `URL:` line equals that league's fixtures URL, and serves it through `ReplayFetcher` and the real `FlashscoreFixturesAdapter`. A missing samples folder, a missing `_notes.md` or a league without a saved page is a clear error, exit 2, before the database is opened. The samples are only read. The folder is found from the code's own location (project root), so the command does not depend on the current folder.
- `DATABASE_URL` is read through the existing `load_settings` (so a bad value is the usual "Invalid configuration ... value hidden" message). Missing or blank: "DATABASE_URL is not set", exit 2, nothing runs. The URL is never printed. Every printed line, error lines too, goes through `redact` with the pieces of the URL (the URL, user, password, host). No traceback is printed (a traceback can carry a driver text): an unexpected error prints its class name and a redacted text of at most 300 characters, exit 1.
- Live fetch: one request per league. The command builds one `CurlFetcher` per source inside the registry's `ResilientFetcher`s (`build_registry`) and, on a COPY of the settings, sets `flashscore_max_attempts` to 1, so the retry layer makes no second attempt (A08b-2 had noted that the "one request" rule was not enforced below `load_fixtures`). The A06a rate limit and cool-down still apply. Nothing is saved to the settings.
- Event loop: `asyncio.run(..., loop_factory=asyncio.SelectorEventLoop)`, the same approach as `regenerate_team_seed` and the tests, so it works on Windows cmd.
- Output is ASCII (accents dropped, anything else `?`). Per league: counts (inserted, updated, unchanged, mappings added, held, warnings), the held items (source match id, team names, flag codes, or for the save step's own holds the reason and its fixed text; at most 40 lines per league, the rest counted), an error line (stage, class, redacted text), elapsed seconds. Then the database summary per league (matches, earliest and latest kickoff, UTC), held in total, total elapsed and `RESULT: OK` or `RESULT: FAILED (leagues that failed: ...)`. In dry-run the counts read "would insert / would update / mappings would be added" and the summary says that nothing was written. No page text is printed.
- Exit codes: 0 every requested league succeeded (held items are not a failure; a failed summary read is printed and also not a failure, as decided in A08b-2); 1 a league failed or the run stopped on an unexpected error; 2 wrong usage, wrong settings, missing DATABASE_URL or missing samples; 130 Ctrl+C.
- Testability: `main(argv, environ, out, err, wiring)`. `Wiring` holds the database factory, the live source factory, the samples folder, the `LoadHooks`, the timer and the clock; the defaults are the real ones.

**Tests** (counts are test functions in the file; parametrized cases add to the collected number).
- `tests/unit/test_load_fixtures_command.py` (26 functions, 28 collected; 28 passed informally with the stand-ins above): option parsing (defaults, repeatable, order, duplicate, unknown league, combined flags, unknown option); missing, blank and invalid DATABASE_URL (nothing runs, nothing secret printed); the secret marker in the URL is in no output (stdout and stderr) on success, dry-run, a failed league and an unexpected crash whose text repeats the password and the URL, and in a samples error; exit codes (all ok 0, one league failed 1 with the other still saved, held only 0, unexpected error 1 without a traceback, failed summary read 0); the printed fields; a second run reports zero inserts and zero updates; dry-run writes nothing (every store handed out rejects writes) and plans nothing after a real run; `--from-samples` with a guard that fails if a socket connects, a live factory that fails if called, the REAL pages with an empty alias table (every fixture held: 110 for premier-league and 120 for la-liga, which also proves that each league got ITS page; no page text printed), one league only, a missing folder, a missing notes file, a league without a page (and the other league still accepted); ASCII output; no import-time side effects (a child process with sockets refused and a made-up DATABASE_URL in its environment: nothing printed, `curl_cffi` not loaded); `python -m fanfeed.pipeline.load_fixtures --help` works without a database.
- `tests/integration/test_load_fixtures_command_integration.py` (4 functions; NOT run, no PostgreSQL; skipped without `TEST_DATABASE_URL`): `--from-samples` for both leagues (write; rows per league 110 and 120, equal to the normalized fixtures of the earlier integration tests; the printed summary lines equal queries on the table), the same again (zero inserts, zero updates, zero mappings added; `xmin` and `updated_at` of every match and mapping unchanged although the real clock moved), `--dry-run` on a fresh database (zero rows in `matches` and `source_mappings`, then the real run does what the plan said), one league only touches that league, and a MEASUREMENT test (below). The module hashes the samples and the migrations before and after.
- Sample and migration files: the unit session guard (`real_sample_guard`) and the integration module compare hashes. Here the checksums of all 14 files in `tests/fixtures/` and `supabase/` are identical before and after this build (compared with sha256sum against the unzipped build_22_2_1).
- Never weakened or deleted: no earlier test file was changed.

**Measurements.** NOT measured. Time and peak memory (tracemalloc) of a full `--from-samples` load of both leagues, queries per league and in total, and rows written on the first and the second run need a PostgreSQL, and none ran. The integration test `test_command_measurement_of_a_full_from_samples_load` measures exactly these (statements counted on `psycopg.AsyncCursor.execute`, empty health checks excluded; premier-league alone, la-liga alone, both, then both again) and prints them; run `uv run pytest tests\integration -k measurement -s` with `TEST_DATABASE_URL` set. Nothing is estimated here. From the earlier sections only the DESIGN numbers are known (not measured): the save step reads with 2 queries and writes with at most 3 per league, plus 3 pooled connections per league and 1 for the summary; the normalizer asks the database 1 or 2 questions per fixture (open risk 1).

**Docs.** `docs/08_DECISIONS_LOG.md`: new row D30 (fixtures are saved only on a real content change and per league atomically; a fixture that disappears from the source is not deleted, a known limit; the first load is run by this command until the scheduler exists, A09). `README.md`: new section "Load fixtures (Windows Command Prompt, cmd)" with the three options and cmd examples. `docs/07`: no edit (still correct).

### Closing summary of A08b (parts 1, 2 and 3)
**What exists and where.**
- The save step, `src/fanfeed/pipeline/save_fixtures.py` (DECIDE and APPLY layers, `SaveReport`), with `src/fanfeed/db/fixture_store.py` and the batch functions added to `src/fanfeed/db/repositories.py` (A08b-1).
- The function, `src/fanfeed/pipeline/load_fixtures.py` (`load_fixtures`, per-league error isolation, dry-run, injected source side and database pieces, cleanup, database summary via `get_league_summaries`) (A08b-2).
- The command, `src/fanfeed/pipeline/load_fixtures_command.py`, started by `python -m fanfeed.pipeline.load_fixtures` (this build).
**Which tests protect it** (functions per file, from the files; NO earlier section recorded a pass count because A08b-1 and A08b-2 were also built without being able to run anything): `tests/unit/test_save_fixtures.py` 24, `tests/unit/test_repository_batches.py` 12, `tests/unit/test_database_fixture_store.py` 3, `tests/unit/test_load_fixtures.py` 32, `tests/unit/test_league_summaries.py` 4, `tests/unit/test_load_fixtures_command.py` 26; integration (need PostgreSQL): `test_save_fixtures_integration.py` 6, `test_load_fixtures_integration.py` 4, `test_load_fixtures_command_integration.py` 4. Of all of these only `test_load_fixtures_command.py` was executed (28 passed with stand-ins, see above).
**What was and was NOT verified on a real database.** Nothing of A08b was ever run on a real PostgreSQL, in any of the three builds. NOT verified: that PostgreSQL accepts the save step's SQL (`jsonb_to_recordset` with `timestamptz`, row-wise `IS DISTINCT FROM`, `INSERT ... SELECT ... RETURNING`) and the summary SQL (`GROUP BY`, `min`/`max`, `= ANY(%s)`); the second-run proof (`xmin`, `updated_at`); the expected 110 and 120 rows; the query counts; ruff 0.17.6 lint and format of everything A08b; mypy strict against the real libraries; that the earlier tests still pass; every number of time and memory. The first real load is the owner's.
**Known limits.** A fixture that disappears from the source is not deleted or changed (D30). Only the fixtures list is saved: no live, detail, lineups or ratings. No cross-source linking (A18). A match whose kickoff changes to the natural key of another stored match is held, not overwritten. The summary read does not turn a run into a failure. The command cannot enforce "one request" below the fetcher except by the attempts setting described above; it does not stop a run that the circuit breaker or the rate limit slows down.
**Open risks.**
1. The per-record database lookup of the normalizer (1 or 2 queries per fixture, about 240 for a league of 120) runs inside ONE `Database.connection()` block with a 10 second limit (`OPERATION_TIMEOUT_SECONDS`). On a remote Supabase connection with ordinary latency the league may fail with a typed `DatabaseTimeoutError` and nothing is loaded for it. This is not changed (part 3's scope forbids it). If the first real load shows it, the fix is the batch-backed `MatchLookup` proposed in A08b-1, passed through `LoadHooks.make_lookup`, without touching `load_fixtures`. The error is typed, redacted and isolated per league, so it shows as `League ...: FAILED ... [database] DatabaseTimeoutError` and the other league still loads.
2. The live fetch can be blocked or time out (Flashscore, D23). One attempt per league is made; the command does not retry. The fallback is `--from-samples`.
3. A `DatabaseError` raised outside the per-league blocks is not expected; any such or other unexpected error ends the run with exit 1 and one error line (class and redacted text).
4. A typed alias table error (`AliasTableError`) still propagates (A08b-2 open question 2) and ends the run with exit 1.
5. The owner's database needs ALL migrations (including `source_mappings`, A08a-2). If it lacks one, the dry-run fails with a database error for each league; apply the migrations (`uv run python -m fanfeed.db.migrate`) and repeat.
**Open items for A09.** The scheduler replaces the manual command (it should call `load_fixtures` once per refresh with the registry from `build_registry`, and build a new `Database` per call or keep one long-lived pool, because `load_fixtures` closes what it is given); watch windows per match; how a disappeared fixture is treated; the answer to open risk 1 and to the two A08b-2 questions (typed alias error per league; failed summary and `succeeded`).

**Ruff.** Version used: none for the check (0.17.6 could not run). What ruff changed: nothing was changed by 0.17.6. Ruff 0.16.9 (informal) formatted the 3 touched or new files: it joined two signature lines in `load_fixtures.py`, and re-wrapped a few lines in the two new test files. **What was NOT verified:** see the list above (everything that needs the real toolchain or a database).

**Fix after the owner's first check (mypy).** On the owner's machine ruff check and ruff format --check passed (0.17.6) and mypy reported `Cannot determine type of "REAL_HOOKS"` in `load_fixtures_command.py` (an import loop through the `__main__` block of `load_fixtures.py`). The command now builds `LoadHooks()` itself instead of importing `REAL_HOOKS`. Not re-run with the real mypy here.

**Fix after the owner's second check (pytest).** 3 tests of `test_load_fixtures_command.py` failed on Windows (2820 passed, 77 skipped, 3 failed; ruff and mypy passed). Cause: the `no_network` test guard refused every `socket.connect`, but on Windows the selector event loop builds its internal socket pair by connecting to 127.0.0.1, so the loop could not even start (exit 1 instead of the expected code). The guard now allows connections to this computer only (127.0.0.1, ::1, localhost) and still refuses everything else and every name lookup. The command code is unchanged by this fix. Not re-run on Windows here.

**Decisions and assumptions.**
- The command lives in a new module and `load_fixtures.py` only got the `__main__` block (above).
- The page of a league in `--from-samples` is chosen from `_notes.md` (URL per file name), not from a hard-coded file name, so a newer saved page is used automatically. Assumption: `_notes.md` keeps its `## <file name>` and `- URL: <url>` lines (the sample tool only appends to it).
- Live attempts set to 1 for this command only (a copy of the settings).
- A league key given twice is run once (the function itself would refuse it).
- `redact` is applied to every printed line with the pieces of the URL; a password of 3 or more characters that also appears as an ordinary word in the report would be masked there (safer than leaking).
- A missing `DATABASE_URL` is checked before anything else, also for `--from-samples` (the point of that option is to prove the database behavior).

## Build 23, prompt A09-1: scheduler settings and pure watch-window planning, part 1 of 3 (build_23_1)

**Built NOT RUN against the project's real toolchain.** This sandbox had NO internet: `uvx ruff@0.17.6 --version` was the first command and FAILED with a DNS error. So: **ruff 0.17.6 did NOT run. `ruff check`, `ruff check --fix`, `ruff format`, `ruff format --check`, mypy, pytest (the real run) and `python -m fanfeed.tools.samples check` are NOT run.** No other ruff version is claimed as the check (none was available). No project dependencies were installed (`pydantic`, `pytest`, `mypy` are missing; Python here is 3.12, the project needs 3.13). No PostgreSQL (not needed in this build). The `git status --short` output was NOT pasted with the prompt, so nothing is known about files other than the build files.

**What did run (informal, NOT the check).** The pure planning module `src/fanfeed/scheduler/windows.py` and the whole of `tests/unit/test_watch_windows.py` ran on Python 3.12 with throw-away stand-ins (a tiny pytest shim and plain-dataclass stand-ins for `Match` and `SchedulerSettings`, kept in /tmp, NOT delivered): **56 cases passed, 0 failed.** That proves the window rules and their boundaries; it does not prove the pydantic settings, the typing, the formatting or the real-sample test. `tests/unit/test_scheduler_settings.py` and `tests/unit/test_watch_windows_real_samples.py` were only byte-compiled, never executed. No line in the new files is longer than 100 characters.

**Files.** New: `src/fanfeed/config/scheduler.py`, `src/fanfeed/scheduler/windows.py`, `tests/unit/test_scheduler_settings.py`, `tests/unit/test_watch_windows.py`, `tests/unit/test_watch_windows_real_samples.py`. Changed: `docs/BUILD_LOG.md` only. No existing source file, test, sample, migration, Dockerfile, render.yaml or foundation document was changed. No runtime service code changed, so `/health` was not checked. This build runs no job, fetches nothing, reads no database, writes nothing.

**Owner decisions recorded ([OWNER]).** Live data polled every 15 to 20 s per live match; player ratings about every 5 MINUTES (changed by the owner from the proposed 60 s); each match watched from about 10 minutes before kickoff to about 15 minutes after the final whistle; fixtures refreshed a few times a day; stale-data alert after 2 minutes without update, built in A20, so there is NO setting for it here.

**Settings** (`SchedulerSettings`, variables `FANFEED_<FIELD>`, all times in seconds; a separate model, so `Settings` and its tests are untouched; `load_scheduler_settings(env)` raises the existing `SettingsError` with the variable name and the value):

| Field | Default | Allowed | Origin |
|---|---|---|---|
| `live_poll_base_seconds` | 15 | 10 to 120 | [OWNER] |
| `live_poll_jitter_seconds` | 5 (random extra of up to this per poll) | 0 to 60 | [OWNER] |
| `ratings_poll_interval_seconds` | 300 | 60 to 3600 | [OWNER] |
| `ratings_poll_jitter_fraction` | 0.10 (up to 10 %) | 0 to 0.5 | [OWNER] (the 10 % comes from the prompt) |
| `window_lead_seconds` | 600 (10 min) | 0 to 3600 | [OWNER] |
| `window_grace_seconds` | 900 (15 min) | 0 to 7200 | [OWNER] |
| `fixtures_refresh_interval_seconds` | 28800 (8 hours) | 900 to 86400 | PROPOSAL |
| `match_max_duration_seconds` (hard cap after kickoff) | 10800 (3 hours) | 7200 to 21600 | PROPOSAL |
| `max_concurrent_jobs` | 2 | 1 to 10 | PROPOSAL (0.15 CPU host) |
| `planning_lookahead_seconds` | 172800 (48 hours) | 3600 to 1209600 | prompt default, neither group |

`OWNER_FIELDS` and `PROPOSAL_FIELDS` in the module name the two groups; a test checks them. The bounds are my choice (the prompt only asked for "sensible bounds, for example live interval not below 10 s"). NaN and infinity are refused. The lookahead is validated but not used in this part.

**Window rules** (`plan_watch_windows(matches, settings, *, now)` returns one `WatchWindow` per match, same order; every boundary is INCLUSIVE, so a window is open from `opens_at` to `closes_at`, both moments included):
- `not_started`: opens at kickoff - lead, closes at kickoff + cap. Before: closed, `not_started_waiting`. Inside: open, `not_started_open`. After the cap: closed, `stale_fixture`.
- `live`, `half_time`: always open; `live_past_cap` (flag) when now is after kickoff + cap, else `live`. `closes_at` is the nominal kickoff + cap.
- `finished`: open until `updated_at` + grace (`finished_in_grace`), then closed (`finished_closed`). `opens_at` is the earlier of kickoff - lead and `updated_at`, so a window is never inverted.
- `postponed`, `cancelled`, `abandoned`: never open (`never_watched`), `opens_at` and `closes_at` are None.
- any other value: closed, `unknown_status`, no exception, times None.
- A naive `now` raises `ValueError("now must be timezone-aware")`; an aware `now` in another zone gives the same result. A test scans the module source for clock calls.

**Assumption about `updated_at`.** For a finished match `matches.updated_at` (A04: "last content change") is taken as the moment it became finished. A later correction moves `updated_at` and extends the grace, which is wanted. A match whose content changed for another reason after the final whistle also extends it; that is accepted.

**Statuses.** All seven needed statuses exist in the provisional A02 enum (`not_started`, `live`, `half_time`, `finished`, `postponed`, `cancelled`, `abandoned`); none is missing and none was invented. A real source status such as "interrupted" or "suspended" has no enum value yet (A10 decides the final set); until then it cannot be stored, and if it ever reaches the planner it is the unknown rule.

**Tests.** `test_scheduler_settings.py` (defaults equal exactly the approved values, proposals marked, 27 invalid cases, no stale-alert setting), `test_watch_windows.py` (kickoff in 9, 10, 11 minutes; just after kickoff; the cap and one second either side; live before the lead time and past the cap; finished 14, 15, 16 minutes after `updated_at`; the three never-watched statuses; stale not_started; unknown status; midnight and new-year crossings; naive `now`; no clock; only `now`-dependent fields change; input not mutated; one window per match; 5000 matches under 2 s), `test_watch_windows_real_samples.py` (real Flashscore pages through the adapter and the A08a normalizer into in-memory matches; Everton v Liverpool, kickoff 2026-11-29 12:00 UTC, open 5 minutes before and exactly 10 minutes before, closed 12 minutes before; a second check that only matches near a moment are open; the four real `fixtures_*` files compared with pinned sha256; planning leaves them unchanged; each test skips with a reason when the sample is absent). No earlier test was changed, weakened or deleted. No database test.

**Samples.** The sha256 of the four real files and `_notes.md` in `tests/fixtures/flashscore/` were taken from the input zip at the start and are unchanged (nothing in this build writes there).

**Ruff.** Version used: none (0.17.6 could not run). What ruff changed: nothing was changed by 0.17.6. Lint and format may still change a few lines when the owner runs it (for example the order or wrapping of the new test files).

**NOT verified.** Everything that needs the real toolchain: ruff check and format with 0.17.6, mypy strict (including `type: ignore[misc]` on the frozen assignment in the settings test, and `Match.model_construct` typing), the real pytest run of the three new files and of all earlier tests, pydantic behavior of the new settings (error texts, `"*"` validator, `"2.5"` refused for an integer field), the real-sample test, and the 5000-match speed on the owner's machine.

**Decisions.**
- Separate `SchedulerSettings` instead of new fields in `Settings`: keeps A01 to A06a behavior and tests unchanged.
- Times as seconds in the settings (same unit everywhere); no stale-alert setting.
- Inclusive boundaries (exactly lead, exactly cap, exactly grace are open). Easy to flip if you prefer exclusive.
- Reasons are one enum (`WindowReason`) instead of several flags; `past_cap`, `stale_fixture`, `unknown_status` are derived properties.
- The planner does not apply the planning lookahead and does not choose jobs; that is part 2.
- Nothing in A02 to A08b was changed.

**Open problems.** None blocking part 2.

**Questions for part 2.** (1) Is the live poll the same single job for a match's score, events and minute, or separate jobs per feed? (2) Are ratings polled only while the match is live, or also during the grace time? (3) Should a `live_past_cap` match be polled at the normal rate or slower? (4) How should the 8-hour fixtures refresh be spread over a day (fixed clock times or "8 hours after the last success")? (5) Is the worst-case request number to be computed per source or for all sources together?

**Fix after the owner's first check.** ruff 0.17.6 fixed 3 lint findings and reformatted 6 files on the owner's machine; mypy then reported one error: `test_watch_windows.py` passed a plain string as `status` to `Match.model_construct`. The test helper now uses `cast(MatchStatus, status)` (on purpose a wrong type, to model a future status value). Not re-run here (no toolchain).

## Build 23, prompt A09-2: pure due-job planning, part 2 of 3 (build_23_2): PARTLY DONE

**Status.** Step 2 (planner) and its offline tests are written. **Step 3 (worst-case request numbers) was NOT done: it is BLOCKED** (see below). No number in this section is measured; none was invented.

**Environment (first command, as required).** `uvx ruff@0.17.6 --version` FAILED (DNS error, no internet). So ruff check, ruff format, ruff format --check and the full check are **NOT run**. Also missing in this sandbox: Python 3.13 (only 3.12), pytest, mypy, pydantic, selectolax, a local PostgreSQL (not needed here). `git status --short` was NOT pasted, so I cannot tell which files ruff 0.17.6 changed on the owner's machine; I did not touch any file other than the ones listed below.

**Files.** New: `src/fanfeed/scheduler/due_jobs.py`, `tests/unit/test_due_jobs.py`. Edited: `docs/BUILD_LOG.md` only. `windows.py`, `config/scheduler.py`, A06a defaults, the samples and all earlier tests are unchanged.

**Planner rules** (`plan_due_jobs(now, windows, settings, state, rng) -> DuePlan(due, state, max_concurrent_jobs)`; also in the module text):
- Kinds (enum `JobKind`): `fixtures_refresh` (Flashscore), `live_poll` (Flashscore), `ratings_poll` (Rubiscore). Sources use the existing `Source` enum (`FLASHSCORE`, `RUBISCORE`); none was invented.
- Key = kind + match id + source (`JobKey`, match id empty for the fixtures refresh). `live_poll` and `ratings_poll` exist only for open windows; a key of a closed or missing window is dropped from the state; the fixtures key is always kept.
- New key (no history): first due = `now + u * longest step`, u from [0, 1) (live: 20 s, ratings: 330 s). So a new poll is normally not due in the call that first sees it. The fixtures refresh has no phase: due at once when never run, then only when its interval (8 h) has passed.
- Due when `now >= next_due_at`; reported once with `due_at = next_due_at`. Next due = `due_at + step`; if that is not after `now`, it is `now + step`. So after a long gap the job fires once, never a burst, and is never scheduled in the past.
- Steps: live 15 + u*5 s (15 to 20 s); ratings 300 * (1 + (2u-1)*0.10) (270 to 330 s); fixtures exactly 8 h.
- Deterministic (keys processed in sorted order; one draw per new key and one per fired jitter job); input state and windows not mutated; naive `now` raises `ValueError`; output sorted by due time, then key.
- `max_concurrent_jobs` is passed through unchanged, not enforced.

**State model.** `ScheduleState(jobs=(JobState(key, last_due_at, next_due_at), ...))`: frozen, sorted by key, no handles; `ScheduleState()` (empty) is always valid and a restart that discards it gives a valid plan. It refuses duplicate keys and naive times.

**What ran (informal, NOT the check).** The planner logic ran on Python 3.12 in a throw-away harness with stand-in settings and windows (outside the project): a 1-hour second-by-second simulation kept live gaps inside 15 to 21 s (1-s tick) and ratings gaps inside 270 to 330 s; a 5-hour gap fired each job once with next due in the future; a closed window dropped its keys; same seed gave equal output; 5000 matches planned in about 0.05 s; naive `now` was refused. `tests/unit/test_due_jobs.py` itself was only syntax-checked, NOT run.

**Tests written, NOT run** (`tests/unit/test_due_jobs.py`, made-up data, fake random source): empty state; fixtures refresh at start and only after its interval; phase inside interval; phases differ; zero phase; interval and jitter bounds over 6 simulated hours and at the edges; long gap fires once; closed window dropped; simulated restart; naive `now`; other time zone; determinism and no mutation; stable ordering; max jobs passed through; 5000 keys fast; no clock call in the source; bad state refused; real sample sha256 compare (skips with a reason if samples are absent). No earlier test changed.

**Step 3 BLOCKED.** The replay of the real samples through the adapter and normalizer needs Python 3.13, pydantic and selectolax, none available here, and I would not reproduce adapter logic by hand (that would not be the adapter). So these are NOT measured: largest same-kickoff count, largest overlapping-window count, requests per second per source, comparison with the A06a spacing and concurrency defaults, the real-data planner test and the test that pins the numbers. Nothing was proposed for A06a. Limit of evidence for later: the samples cover only the fixtures present in them.

**Samples.** sha256 of the 4 real files and `_notes.md` taken from the input zip (see the pinned values in the test) and unchanged; nothing here writes into `tests/fixtures/`.

**Ruff.** Version used: none. What ruff changed: nothing (not run). Expect `ruff --fix`/`format` to touch the two new files (line wrapping, import order).

**NOT verified.** ruff (any rule), mypy strict, the real pytest run (new and old), the `WatchWindow` and `SchedulerSettings` integration (only stand-ins were used), step 3 completely.

**Decisions and assumptions.**
- Ratings jitter is symmetric (270 to 330 s) as the A09 prompt says. The A09-1 comment in `config/scheduler.py` and the settings table say "a random extra of at most 10 %" (300 to 330 s). I followed the prompt; the comment was not changed (out of scope).
- First poll of a new key is delayed by its random phase (up to 20 s live, 330 s ratings); a ratings poll can therefore start up to 5.5 minutes after the window opens. Say if you want the first ratings poll sooner.
- A due job is reported with its scheduled time, which can be earlier than `now`.
- The planner gives both polls to every open window, including finished-in-grace and past-cap windows (A09-1 questions 2 and 3 are still unanswered).

**Open problems.** Step 3 numbers; the ratings jitter wording above.

## Build 23, prompt A09-3.1: read-only database read of matches for planning, part 3.1 of 3 (build_23_3_1)

**Environment (first command, as required).** `uvx ruff@0.17.6 --version` FAILED (DNS error, no internet). So `ruff check`, `ruff check --fix`, `ruff format`, `ruff format --check`, the real `uv sync --locked`, the real mypy run, the real pytest run and `python -m fanfeed.tools.samples check` are **NOT run**, and no other ruff version is claimed as the check. `git status --short` was NOT pasted with the prompt, so nothing is known about files other than the build files; I touched no other file. No Docker. A local PostgreSQL 16 server WAS available and was used by hand through `psql` only (see "What ran"); the project's integration tests were NOT run (the `psycopg` driver is missing here, and nothing can be installed).

**Files.** New: `src/fanfeed/db/planning_matches.py`, `tests/unit/test_planning_matches.py`, `tests/integration/test_planning_matches_integration.py`. Edited: `docs/BUILD_LOG.md` only. No migration, no write, no job execution, nothing fetched, nothing applied to Supabase. No planner, setting or repository function was changed. No runtime service code changed, so `/health` was not checked.

**The function.** `list_matches_for_planning(conn, *, now, hard_cap, grace, lookahead, slack=DEFAULT_PLANNING_SLACK) -> tuple[PlanningMatch, ...]`; `PlanningMatch(match: Match, flashscore_match_id: str | None)` is a frozen dataclass around the A02 `Match`. Times are `timedelta`s (the caller builds them from `SchedulerSettings`: `match_max_duration_seconds`, `window_grace_seconds`, `planning_lookahead_seconds`). `planning_range(...)` is the pure helper that computes the two bounds (also unit tested).
- **Range rule** (both bounds INCLUSIVE, UTC): `now - hard_cap - grace - slack <= kickoff <= now + lookahead`, PLUS every match whose status is `live` or `half_time`, whatever its kickoff. The status values come from `MatchStatus.LIVE` and `MatchStatus.HALF_TIME`, the source from `Source.FLASHSCORE`, the kind from `MappingKind.MATCH` (no string typed from memory). Any other status inside the range (finished, postponed, ...) is returned too: the planner decides what to do with it.
- **Slack: PROPOSAL, 5 minutes** (`DEFAULT_PLANNING_SLACK`), a margin on the lower bound only. Not an owner decision.
- **Flashscore source id:** a correlated sub-select inside the SAME statement (`source = flashscore`, `kind = match`, `match_id` = the match), so no second query. If a match has several Flashscore mappings (the table allows it) the smallest source id in byte order is taken, so the answer is always the same one. No mapping: `flashscore_match_id` is None.
- **Order:** `ORDER BY m.kickoff, m.id COLLATE "C"` (total order, same on every database).
- **Style (A04):** typed, async, one fixed SQL text (a module constant), named bound parameters only, errors through `translating_errors` (typed `DatabaseError`, no driver text, no chained cause). A naive `now` or a negative duration raises `ValueError` before any query. It sends exactly one SELECT: no write word, no lock, no transaction control.
- **Unknown status in a row:** `MatchStatus(...)` raises `ValueError` (loud, not hidden). It cannot happen while the table keeps its status CHECK.

**Query count: 1 query in total** (`PLANNING_QUERY_COUNT = 1`), for 0, 1 or 100 matches. Unit test: the fake connection records 1 call for 0, 1 and 100 rows. Integration test: counted at the cursor (a wrapper with only `cursor()`, so no other path to send SQL exists) on a real database: NOT measured yet (integration tests NOT run). The caller opens the connection; the function does not open a transaction of its own, so the one statement sees one consistent snapshot.

**Tests.** Unit (`tests/unit/test_planning_matches.py`, 27 cases, all data labeled made up): the range (default slack, other slack, other time zone, negative durations, date overflow); naive `now` rejected with zero queries; one fixed SQL text for any value, named parameters equal to the placeholders, the two moments never written into the text; statuses, source and kind from the enum members; hostile made-up values in the answer never reach a query; no write word and no `;` in the SQL, no write-style call in the module; a match without a mapping has no source id; A02 `Match` with enum status and UTC times; live and half-time rows far outside the range are returned and the SQL has the OR; order kept and the ORDER BY text; query count 1 for 0, 1 and 100 rows; nothing cached; error redaction (query error, connection error, timeout); an unknown status is a loud error; pinned sha256 of the real samples and migrations. Integration (`tests/integration/test_planning_matches_integration.py`, 4 tests, skipped with the conftest reason unless TEST_DATABASE_URL is set; names contain `planning`): (1) the REAL samples of both leagues loaded with the real A08b `load_fixtures` through `ReplayFetcher` (no network), `now` = the middle real kickoff, result equals an independent Python filter over the loaded rows (by plain arithmetic, not the SQL), every row has its Flashscore id, the query count is measured, the read ran in a READ ONLY transaction (checked with `SHOW transaction_read_only`), a second read is equal, and row counts, `xmin` and `updated_at` of all matches and mappings are unchanged; (2) same plus a made-up live match 30 days before, a made-up half-time match 300 days after (no mapping, comes back with None), a made-up old finished and a made-up far not-started match (both stay out), cleaned up in `finally`; (3) only made-up matches at the exact bounds (start, start - 1 s, end, end + 1 s), status not limiting the range, live and half time far outside; (4) an empty database. The module hashes the samples and migrations before and after. Skips: tests (1) and (2) skip with a reason if a real page is absent; all four skip without TEST_DATABASE_URL.

**What ran (informal, NOT the check).**
- On a throw-away PostgreSQL 16 (local socket, database `fanfeed_test`, outside the project, stopped after the work): the three real migrations applied; the exact SQL text of the function (placeholders replaced by `psql` variables) ran on made-up rows: matches in range returned, a live match 6 days outside returned, a finished match outside excluded, a half-time match with no mapping returned with an empty source id, the smaller of two Flashscore source ids chosen, a Rubiscore mapping ignored, order by kickoff then id as expected. The snapshot and clean-up statements of the integration test also ran there and were accepted. This checks the SQL. It does NOT run the Python function, the driver, the wrapper or any integration test.
- Python 3.13 with pydantic, pytest and mypy (no `psycopg`, `psycopg_pool`, `pytest-asyncio`): with throw-away stand-ins for `psycopg` and `psycopg_pool` and a tiny async runner (kept in the scratchpad, NOT delivered), the new unit file plus `test_repository_batches`, `test_due_jobs`, `test_watch_windows` and `test_scheduler_settings` ran: **172 passed, 0 failed, 0 skipped.** The earlier suite was not run as a whole. mypy `--strict` on the new source and the new unit test showed no error in them; its only errors were in `repositories.py`, caused by the missing `psycopg` types, and the integration test was not type-checked.
- Lines over 100 characters in the new files: none. No unused imports found by a small script.

**Samples and migrations.** sha256 of every file in `tests/fixtures/` and `supabase/` taken from the input zip at the start and compared again at the end: identical (see the report).

**Ruff.** Version used: none (0.17.6 could not run). What ruff changed: nothing (not run). Expect `ruff check --fix` and `ruff format` to rewrap some lines of the three new files (the integration test most likely). The result of the owner's ruff run on build_23_2 is unknown here.

**NOT verified.** Everything that needs the real toolchain: ruff 0.17.6 (lint, format), the real mypy strict run (above all the `Any` typed counting wrapper and its `cast(Connection, ...)`), the real pytest run of the new and of all earlier tests, and all four integration tests: that the async driver accepts the named parameters, the `timestamptz` bounds, `set_read_only`, the counting wrapper, and the real-sample load; the measured query count; the middle real kickoff giving a partial range (the test asserts `0 < expected < all`, taken from the data, not measured).

**Decisions and assumptions.**
- One query with a correlated sub-select instead of a join: a join would return a match twice if it ever had two Flashscore mappings.
- Only the Flashscore id is returned (the task). The planner's Rubiscore ratings poll needs the Rubiscore id: that is a question for part 3.2.
- The range uses `kickoff` only, not `updated_at`: a finished match whose kickoff is older than hard cap + grace + slack is out even if it was updated a minute ago. That matches the A09-1 window rules for the normal case; a match that finished very late after a long delay is the only exception. Say if you want `updated_at` in the range.
- Both bounds inclusive, as the window planner's boundaries are.
- `now`, durations and slack are arguments; nothing reads a clock or the settings inside the function.
- No statement timeout, limit or paging: the range is a few days of fixtures (two leagues), and the function returns whatever the rule selects. Live and half-time rows are unbounded by design.

**Open problems.** None blocking part 3.2, except the questions below.

**Questions that block part 3.2.** (1) Which matches without a Flashscore id are flagged, and how (a table column, a warning line)? (2) Does the ratings poll need a Rubiscore match id from `source_mappings`, and if so should the read function return it too (no Rubiscore mappings exist yet)? (3) Should the plan command open the connection with `Database.connection()` (a transaction that commits) or a read-only connection like the integration test?

## Build 23, prompt A09-3.2: the read-only plan command, part 3.2 of 3 (build_23_3_2)

**Environment (first command, as required).** `uvx ruff@0.17.6 --version` FAILED (DNS error, no internet). So `ruff check`, `ruff check --fix`, `ruff format`, `ruff format --check`, the real `uv sync --locked`, the real mypy run, the real pytest run and `python -m fanfeed.tools.samples check` are **NOT run**, and no other ruff version is claimed as the check. Python here is 3.12 (the project needs 3.13), and `pydantic`, `psycopg`, `psycopg_pool`, `structlog`, `fastapi`, `pytest`, `pytest-asyncio` and `mypy` are not installed. No local PostgreSQL (no server binaries), no Docker. **Integration tests: NOT run.** `git status --short` was NOT pasted with the prompt, so nothing is known about files other than the build files; I touched no other file.

**Files.** New: `src/fanfeed/scheduler/plan_command.py` (the command), `src/fanfeed/scheduler/__main__.py` (the `python -m fanfeed.scheduler` entry, like `fanfeed.tools.samples.__main__`), `tests/unit/test_scheduler_plan_command.py`, `tests/integration/test_scheduler_plan_integration.py`. Edited: `docs/BUILD_LOG.md` only. No migration, no write, no job execution, nothing fetched, nothing applied to Supabase. The read function, the planners and the settings are unchanged. No runtime service code changed (the service never imports the scheduler package), so `/health` was not checked.

**The command.** `uv run python -m fanfeed.scheduler plan [--hours N] [--now ISO]`.
- `DATABASE_URL` is read through the existing `load_settings` (the same as the load command). Missing or blank: "DATABASE_URL is not set", exit 2, nothing else happens (no clock read, no pool). A malformed value gives the usual "Invalid configuration ... value hidden" text. The URL is never printed; every printed line goes through `redact` with the pieces of the URL (URL, user, password, host); no traceback is printed (class name and at most 300 redacted characters).
- `--hours N`: replaces `planning_lookahead_seconds`. A plain number, **1 to 336** (the limits of the setting itself: 1 hour to 14 days). Decimals allowed (`1.5`). Rejected with exit 2: zero, negative, `0.5`, above 336, `nan`, `inf`, `1e3`, `1_0`, `+5`, empty, text.
- `--now ISO`: plan as if this were the current time. Must carry a time zone (`+00:00` or `Z`). Naive text (also a date alone) and malformed text are rejected with exit 2 and a message that says what to add. Another offset than UTC is accepted and converted to UTC (decision, see below).
- Clock: read ONCE, in `main`, only when `--now` is absent (`Wiring.now`). `now` is then passed to the range, the read and the planners; none of them reads a clock. A unit test proves two runs with the same `--now` print identical output with a different clock behind them and zero clock reads.
- Flow: settings, then `list_matches_for_planning` (A09-3.1, one SELECT) through `Database.connection()`, then `plan_watch_windows` (A09-1), then print. The pool is opened and ALWAYS closed (also when open fails or the read fails). Event loop: `asyncio.run(..., loop_factory=asyncio.SelectorEventLoop)`, the same as the load command, so it works on Windows cmd.
- Exit codes: 0 plan printed (flags are information; no matches is also 0); 1 database error or other unexpected error; 2 wrong usage (argparse), invalid option value, wrong settings, missing DATABASE_URL, a `--now` the planner cannot use (for example year 9999); 130 Ctrl+C.
- Output is plain ASCII (accents dropped, anything else non-ASCII or a control character is `?`), the same rule as the load command's `ascii_text`. The function is repeated in the new module on purpose: importing the load command module would load the whole source side into a read-only command (a test checks that no `fanfeed.sources` or `fanfeed.pipeline` code is imported, by reading the import list and in a child process).
- Teams: the read function returns only team ids, and the repository has no cheap way to get names (`get_team` is one query per team, there is no batch function). So **no extra query is made and the table shows team ids** (the internal ids are the Flashscore team ids); the output says so. Cells are cut at 10 characters with `...`.

**Output format.** Header (read only), plan time and where it came from, the range that was read, the settings in force (`[PROPOSAL]` marks values proposed and not decided by the owner: fixtures refresh interval, hard cap, jobs at once, and the fixed 5 minute slack of the read), the table, the summary, the job intervals. Table columns (fixed widths, `COLUMN_WIDTHS` in the module): kickoff (UTC), home v away (team ids), status, window opens (UTC), window closes (UTC), window (`open now` or `closed`), fs match (Flashscore match id, `-` if none), flags (last, `-` if none). Flags: `stale-fixture`, `unknown-status`, `past-cap`, `no-flashscore-id`. An empty result prints `No matches in the planning range.` and still the summary. The summary: matches in the plan, windows open now, windows opening in the next 24 hours (closed now, `opens_at` after now and at most now + 24 h, both ends inclusive; never-watched matches have no `opens_at` and are not counted), the four flag counts; then the intervals: live poll every 15 to 20 s (base to base + jitter), ratings poll every 270 to 330 s (about 5 min), fixtures refresh every 8 h, jobs at once (limit). Short example (MADE UP ids, from the unit test, at `--now 2026-12-12T14:50:00+00:00`):

```
Plan time: 2026-12-12 14:50:00 UTC (from --now)
kickoff (UTC)     home v away (team ids)   status       window opens (UTC)   window closes (UTC)  window    fs match  flags
2026-12-12 15:00  mu-h-on    v mu-a-on     not_started  2026-12-12 14:50:00  2026-12-12 18:00:00  open now  fs-on     -
2026-12-12 17:50  mu-h-nm    v mu-a-nm     not_started  2026-12-12 17:40:00  2026-12-12 20:50:00  closed    -         no-flashscore-id
Summary at 2026-12-12 14:50:00 UTC:
  windows open now: 4
  windows opening in the next 24 hours: 3
```

**Tests.** Unit (`tests/unit/test_scheduler_plan_command.py`, 49 functions, 73 collected; all data MADE UP except one test): option parsing (defaults, `--hours`, `--now` with Z and other offsets, combined, 14 invalid hours values, 8 naive or malformed `--now` values, no command, unknown command, unknown option); missing, blank and invalid DATABASE_URL (nothing runs, no clock read); a made-up secret marker in URL, user, password and host never in stdout, stderr or any raised message on success and on 3 kinds of error and a failing pool open (no exception leaves `main`); the table (open, closed, never watched, every flag on its own row only, unknown status and two flags, long ids, non-ASCII ids, tab and newline in an id, fixed cell positions on every line, empty result); the settings lines (PROPOSAL marks, `--hours`); `--now` changes the result (open counts 2, 4, 3 at three moments); two runs with the same `--now` identical; the clock read exactly once without `--now`; the summary counts including both 24 hour edges; the intervals follow the settings; one SELECT only and a fake connection that refuses every other statement; no source or fetch import; no import-time side effects and `python -m fanfeed.scheduler plan --help` and the missing-URL exit code in child processes; exit codes 0, 1, 2, 130; the pool closed on every path; sample and migration hashes unchanged. **Real-data test** (`test_real_samples_...`): replays the REAL pages through the A07c adapter and the A08a normalizer into 230 in-memory matches, serves them through the fake database to the real read function and the command, takes a real not_started kickoff from the middle, and checks the printed row is `open now` at kickoff - 5 minutes and `closed` at kickoff - 12 minutes; it skips with a reason when a page is absent.
Integration (`tests/integration/test_scheduler_plan_integration.py`, 4 functions, skipped without TEST_DATABASE_URL; every name has `scheduler_plan`): the real samples loaded with the real A08b load; the printed rows equal an independent SQL query plus the range rule in Python; the real match is `open now` at kickoff - 5 min and `closed` at - 12 min; row counts, `xmin` and `updated_at` unchanged after each run; `--hours 1` versus `--hours 336`; an empty database; an unreachable database (exit 1, secret not shown). The module hashes samples and migrations before and after.

**What ran (informal, NOT the check).** Python 3.12 with throw-away stand-ins kept in /tmp (NOT delivered): a mini `pydantic` (enough to run the REAL `config/scheduler.py`), empty stand-ins for `psycopg`, `psycopg_pool`, `structlog`, `fastapi`, simplified `config.settings`, `domain.common` and `domain.models` (a `Match` dataclass), and a mini pytest runner. With them the unit file gave **72 passed, 1 failed, 0 skipped**. The one failure is the real-sample test: it needs the real adapter, normalizer and `Match`, which the stand-ins replace (it fails with "stand-in ... cannot run"). So **the real-data test did NOT run**, and neither did the integration tests. The real `plan_command.py`, `planning_matches.py` (over the fake cursor), `windows.py`, `redact.py` and the real `db/errors.py` did run in those 72. No line over 100 characters; no unused import found by a small script. Samples and migrations: sha256 of all 14 files in `tests/fixtures/` and `supabase/` taken from the input zip and compared at the end: identical.

**Ruff.** Version used: none (0.17.6 could not run). What ruff changed: nothing (not run). Expect `ruff check --fix` (import order in the two test files) and `ruff format` to rewrap a few lines of the four new files.

**NOT verified.** Everything that needs the real toolchain: ruff 0.17.6, the real mypy `--strict` run (above all `Wiring.database_factory` with the real `Database`, the `OpenableDatabase` protocol, `model_copy(update=...)`, and the `Any` typed fakes in the tests), the real pytest run of the new and all earlier tests, the real-data test, all four integration tests, the real driver and the real pool through `Database.connection()`, and the run against Supabase (the owner's).

**Decisions and assumptions.**
- `Database.connection()` (a pooled connection in one transaction, committed at the end) is used, not a separate read-only connection: the only statement is the one SELECT, the unit tests refuse any other statement, and the integration test compares `xmin` and `updated_at` before and after. I did not add `SET TRANSACTION READ ONLY` because I could not test it against a real database; say if you want it as a second guard (answers question 3 of A09-3.1).
- Team ids, not names (see above). A batched `SELECT id, name FROM teams WHERE id = ANY(...)` would be one more query and a new repository function; not done because the prompt allows it only if the repository already offers it.
- `--hours` limits are the settings' own (1 to 336), so the override can never be a value the settings would reject.
- `--now` accepts any explicit offset and converts it to UTC; the prompt says "UTC-aware". Say if only `+00:00` and `Z` should be accepted.
- `now` is passed to the read, so the read range and the windows use the same moment.
- The table prints every match the read returns (no limit): two leagues over at most 14 days is a few hundred lines at worst.
- No Rubiscore match id is read or shown (A09-3.1 question 2 is still open: no Rubiscore mappings exist yet).
- "No Flashscore mapping" is a flag on the row (`no-flashscore-id`) and a count in the summary (answers question 1 of A09-3.1).

**Open problems.** None blocking.

**Questions that block part 3.3.** None. For your decision: team names in the table (one extra batched query), `--now` offsets, a read-only transaction guard.

## Build 23, prompt A09-3.3: docs edits and closing summary of A09, part 3.3 of 3 (build_23)

**Environment (first command, as required).** `uvx ruff@0.17.6 --version` FAILED (DNS error, no internet). So `ruff check`, `ruff check --fix`, `ruff format`, `ruff format --check`, `uv sync --locked`, mypy, pytest and `python -m fanfeed.tools.samples check` are **NOT run** (the full check is NOT run), and no other ruff version is claimed as the check. This build changes no code, so no code was run at all. `git status --short` was NOT pasted with the prompt, and the owner's plan output was NOT pasted, so nothing is described from either. The input zip was `build_23_3_2_fixed2.zip`; it was taken as the owner's version after ruff 0.17.6 and left otherwise unchanged.

**Files edited (only these six).** `docs/02_REQUIREMENTS.md`, `docs/04_ARCHITECTURE.md`, `docs/07_ROADMAP_AND_BUILD_PLAN.md`, `docs/08_DECISIONS_LOG.md`, `docs/09_OPEN_ITEMS.md`, `docs/BUILD_LOG.md`. No source file, test, sample, migration, `CLAUDE.md` or other foundation file was changed.

**Docs edits made (each old text was found exactly once).**
- `02_REQUIREMENTS.md`: "Ratings poll interval: about 60 s." is now "about 5 minutes [OWNER] (changed from the proposed 60 s)."
- `04_ARCHITECTURE.md`, Polling design: "Ratings: about every 60 s." is now "about every 5 minutes [OWNER] (changed from the proposed 60 s)." One line added after it: the window end after full time is measured from the last content change of the finished match (`matches.updated_at`). The stale-data line (proposed 2 minutes) was left as it was.
- `07_ROADMAP_AND_BUILD_PLAN.md`: the A09 row is rewritten to "Scheduler part 1: settings, watch windows from database state, due-job planning, read-only plan command" (needs A08b; done when tests pass for window rules, jitter, no catch-up bursts and a simulated restart). New row A09a after it: "Scheduler part 2: runner loop, no overlapping polls, fixtures refresh job, restart-safe startup, clean shutdown" (needs A09; done when tests pass for overlap prevention, a job failure not stopping the loop, startup from database state and shutdown). A09a is added to the Part A list of inserted steps (the Method paragraph and the Part A heading). The A12 row now needs A09a and A11 (it was A09 and A11).
- `08_DECISIONS_LOG.md`: three rows added at the end, nothing renumbered or changed. D31: approved polling values with the ratings change [OWNER], stale alert built in A20, final numbers re-measured at A12, the PROPOSAL values listed. D32: window rules (grace from the last content change, hard cap, postponed, cancelled and abandoned never watched). D33: scheduler state is rebuilt from the database and an empty state is always valid.
- `09_OPEN_ITEMS.md`: the item "Acceptable live delay, and the final poll intervals (proposed numbers in 02 and 04)" was found and removed. The final numbers are re-measured at A12 (also in D31).

## Closing summary of A09 (scheduler part 1)

**What exists and where.**
- `src/fanfeed/config/scheduler.py`: `SchedulerSettings`, `load_scheduler_settings`, `OWNER_FIELDS`, `PROPOSAL_FIELDS` (A09-1).
- `src/fanfeed/scheduler/windows.py`: `plan_watch_windows`, `WatchWindow`, `WindowReason` (A09-1). Pure.
- `src/fanfeed/scheduler/due_jobs.py`: `plan_due_jobs`, `DuePlan`, `ScheduleState`, `JobState`, `JobKey`, `JobKind` (A09-2). Pure.
- `src/fanfeed/db/planning_matches.py`: `list_matches_for_planning`, `PlanningMatch`, `planning_range` (A09-3.1). One read-only SELECT.
- `src/fanfeed/scheduler/plan_command.py` and `__main__.py`: `uv run python -m fanfeed.scheduler plan [--hours N] [--now ISO]` (A09-3.2). Read-only: writes nothing, fetches nothing, runs no job.
- Nothing runs jobs yet. The service never imports the scheduler package.

**Tests that protect it (counts copied from the earlier sections; none of them is a real toolchain run in the sandbox).**
- `tests/unit/test_scheduler_settings.py`: defaults equal the approved values, proposals marked, 27 invalid cases, no stale-alert setting.
- `tests/unit/test_watch_windows.py`: boundaries, statuses, time zones, no clock; 56 cases passed in a throw-away harness (A09-1). `tests/unit/test_watch_windows_real_samples.py`: real Flashscore pages (skips with a reason if a page is absent).
- `tests/unit/test_due_jobs.py`: jitter bounds over 6 simulated hours, no catch-up burst, simulated restart, determinism; only syntax-checked in A09-2, no count was recorded.
- `tests/unit/test_planning_matches.py`: 27 cases. `tests/integration/test_planning_matches_integration.py`: 4 tests, skipped without TEST_DATABASE_URL.
- `tests/unit/test_scheduler_plan_command.py`: 49 functions, 73 collected. `tests/integration/test_scheduler_plan_integration.py`: 4 functions, skipped without TEST_DATABASE_URL.
- Informal runs with stand-ins (A09-3.1: 172 passed, 0 failed; A09-3.2: 72 passed, 1 failed, the real-sample test, because the stand-ins cannot run the real adapter) are not the check. The only real toolchain result on record is the owner's run of build_23_1: ruff 0.17.6 fixed 3 lint findings and reformatted 6 files, mypy reported one error, fixed with `cast(MatchStatus, status)`. The owner's results for build_23_2, build_23_3_1 and build_23_3_2 are not known here.

**Settings** (`FANFEED_<FIELD>`, seconds; copied from the A09-1 table):

| Field | Default | Origin |
|---|---|---|
| `live_poll_base_seconds` | 15 | [OWNER] |
| `live_poll_jitter_seconds` | 5 | [OWNER] |
| `ratings_poll_interval_seconds` | 300 | [OWNER] (changed from 60 s) |
| `ratings_poll_jitter_fraction` | 0.10 | [OWNER] (10 % from the prompt) |
| `window_lead_seconds` | 600 | [OWNER] |
| `window_grace_seconds` | 900 | [OWNER] |
| `fixtures_refresh_interval_seconds` | 28800 | PROPOSAL |
| `match_max_duration_seconds` | 10800 | PROPOSAL |
| `max_concurrent_jobs` | 2 | PROPOSAL |
| `planning_lookahead_seconds` | 172800 | prompt default, neither group |

Also PROPOSAL: the 5 minute slack of the planning read (`DEFAULT_PLANNING_SLACK`). The stale-data alert (2 minutes, [OWNER]) is built in A20 and has no setting.

**Queries of the read function.** One SELECT in total for 0, 1 or 100 matches (`PLANNING_QUERY_COUNT = 1`), with a correlated sub-select for the Flashscore source id. Range: `now - hard_cap - grace - slack <= kickoff <= now + lookahead`, plus every `live` and `half_time` match whatever its kickoff. Order: kickoff, then id.

**Worst-case request numbers: NOT done.** Step 3 of A09-2 was blocked (no Python 3.13, pydantic or selectolax there), and this build cannot do it (no code, no toolchain). So no largest same-kickoff count, no largest overlapping-window count and no requests-per-second figure exists. Nothing is measured and none is invented. Possible conflict with the A06a defaults, from arithmetic on the settings and NOT measured: the A06a defaults in `config/settings.py` are `min_interval_seconds` 2.0 and `max_concurrent` 2 for each source. A live poll every 15 to 20 s per match needs about one request per 17.5 s per match if the live poll is one request (still open, A09-1 question 1), which would reach one request per 2 s at about 9 matches live at the same time. Whether that happens in the real fixtures is not known.

**What was and was not verified on a real database.** Not verified on a real database by any build in A09. In A09-3.1 the exact SQL text ran by hand on a throw-away PostgreSQL 16 with made-up rows (the three migrations applied, range, order, the live match outside the range, the smaller of two source ids, a Rubiscore mapping ignored). The Python function, the driver and all 8 integration tests (4 + 4) have not run. The owner's run against Supabase is still to come.

**Known limits.**
- The range uses `kickoff`, not `updated_at`: a match that finished very late after a long delay can fall out of the range (A09-3.1).
- The plan table shows team ids, not names (no batch query for names).
- A `live_past_cap` and a finished-in-grace window get both polls in the planner (A09-1 questions 2 and 3 unanswered).
- A real source status such as "interrupted" or "suspended" has no enum value; the planner closes and flags it (A10 decides the final set).
- The first ratings poll of a new window can start up to 330 s after it opens (random first phase).
- Ratings jitter in the planner is symmetric, 270 to 330 s, while the comment in `config/scheduler.py` says "a random extra of at most 10 %"; the comment was not changed.
- No Rubiscore match id is read; no Rubiscore mappings exist yet.
- The plan command uses `Database.connection()` (a transaction that commits) with no `SET TRANSACTION READ ONLY`.

**Open risks.** The whole A09 code has not passed the real mypy, pytest and ruff in this chain except as the owner's runs above; the integration tests and the real-data tests have never run; worst-case numbers are unknown.

**Open items for A09a.**
- Does the A06a spacing (2.0 s, 2 concurrent per source) need a decision once the worst-case numbers exist?
- Confirm or change the PROPOSAL values (fixtures refresh 8 h, hard cap 3 h, 2 jobs at once, 5 minute slack).
- Is the live poll one job per match for score, events and minute, or separate jobs? Are ratings polled in the grace time and for `live_past_cap` matches? How is the 8 hour fixtures refresh spread over a day? Is the worst case computed per source or for all sources together? (A09-1 questions 1 to 5.)
- Team names in the plan table, `--now` offsets other than UTC, a read-only transaction guard (A09-3.2 decisions).
- The ratings jitter wording above.
- Re-measure the final poll numbers at A12.

**Ruff.** Version used: none (0.17.6 could not run). What ruff changed: nothing (not run). No code file was touched, so no formatting change is expected from this build.

**Samples and migrations.** sha256 of every file in `tests/fixtures/` and `supabase/` was taken from the input zip before and after this build: identical (the whole project tree was also compared: only the six docs files above differ).

**NOT verified.** Ruff 0.17.6 (all commands), `uv sync --locked`, mypy, pytest (passed and skipped counts), `python -m fanfeed.tools.samples check`, the integration tests, the owner's plan against Supabase. The `/health` check was skipped on purpose (no runtime code changed).

**Decisions and assumptions.**
- D31 to D33 use the next free numbers after D30. D32's inclusive boundaries are a builder choice from A09-1, not confirmed by the owner, and the row says so.
- The five docs edits were applied only where the old text matched exactly; all matched.
- The A06a defaults were read from `src/fanfeed/config/settings.py` (read only) to state the possible conflict; their exact meaning (spacing of request starts or of request ends) was not re-checked.
- The zip was built from `build_23_3_2_fixed2.zip` with only the six docs files changed.

**Questions that block A09a.** None blocking. For your decision: the open items for A09a above.

## Build 24, prompt A09a: scheduler part 2, the runner (build_24)

**Environment (first thing checked).** This sandbox has NO internet, only Python 3.12.3 (the project needs 3.13), and none of the project's packages. `uv sync --locked` FAILED (it tried to download Python 3.13: DNS error). So `uv sync --locked`, `ruff check`, `ruff format` / `ruff format --check`, `mypy`, the real `pytest` run, `python -m fanfeed.tools.samples check`, the integration tests and the `/health` check are all **NOT run**. No local PostgreSQL and no Docker were available. No live fetch was made.

**What I could run.** A throw-away harness OUTSIDE the project (not in the zip) with small stand-ins for pydantic, structlog, psycopg and pytest, on Python 3.12, ran my new unit tests against the real new code. Result of the last harness run: 52 passed, 3 failed. The 3 failures are limits of the stand-ins, not of the code: the stand-in pydantic does not check field limits or the cap-below-base rule, so `test_wrong_runner_settings_are_a_usage_error_with_the_variable_name`, `test_wrong_values_are_clear_errors_that_name_the_variable` and `test_the_cap_cannot_be_below_the_base` cannot pass there. They have NOT run with the real pydantic. This is not the check and proves only the runner logic.

**What changed.**
- NEW `src/fanfeed/config/runner.py`: `RunnerSettings`, `load_runner_settings`, `PROPOSAL_FIELDS`. All seven values are PROPOSALS (below).
- NEW `src/fanfeed/scheduler/jobs.py`: `JobContext`, `JobResult` (outcome ok, failed, skipped; a safe summary of counts and short identifiers; short redacted error lines), the `JobHandler` protocol, `HandlerRegistry` keyed by job kind.
- NEW `src/fanfeed/scheduler/fixtures_job.py`: `FixturesRefresh`, the one real handler. It calls the A08b `load_fixtures` for both leagues in WRITE mode through the runner's pool and Flashscore fetcher. `load_fixtures` closes the pool and the fetchers when it ends, so the handler passes two thin wrappers whose close does nothing (A08b is unchanged). The report becomes the job result; a failed league makes the result failed and the other league's saved work stays.
- NEW `src/fanfeed/scheduler/runner.py`: `Runner` (start, tick, run, run_once, request_stop, shutdown, snapshot).
- NEW `src/fanfeed/scheduler/clock.py` (`RunnerClock`, `SystemClock`), `match_reader.py` (`DatabaseMatchReader`: the A09 read on the pool), `signals.py` (Ctrl+C and SIGTERM, Windows-safe), `run_command.py` (the `run` command).
- CHANGED `src/fanfeed/scheduler/__main__.py`: it now sends `run` to the new command and everything else to the unchanged `plan` command. `run_command` is imported only for `run`, so `plan` still loads no source code.
- CHANGED (A09 behavior, one addition): `plan_due_jobs` in `due_jobs.py` has a new optional last parameter `enabled_kinds` (default None = every kind = the A09 behavior). The private `_desired_keys` got a second argument. No A09 test was edited; they should pass unchanged (NOT run for real).
- NEW tests: `tests/unit/test_runner_jobs.py` (12 functions), `test_runner_lifecycle.py` (12), `test_fixtures_job.py` (5), `test_run_command.py` (14), `test_due_jobs_enabled_kinds.py` (5), `test_runner_settings.py` (5), `test_runner_measurements.py` (2); `tests/fakes/runner_fakes.py`; `tests/integration/test_scheduler_run_integration.py` (3, skipped without TEST_DATABASE_URL).
- Docs: `README.md` (new section "Run the scheduler"), `docs/08_DECISIONS_LOG.md` (D34 to D38), this file. `docs/07_ROADMAP_AND_BUILD_PLAN.md` was checked and NOT changed: the A09a row still matches what was built. No other foundation file, no `CLAUDE.md`, no migration, no dependency, no ruff setting, nothing under `tests/fixtures`.

**How the runner works (short).** One async loop. Each tick (2 s) it computes the windows from the cached match list (no query), asks the A09 planner what is due (only for kinds with a handler) and starts due jobs, at most `max_concurrent_jobs` at once. A due job that finds its key still running is counted as `skipped_overlap`, logged once per run, and never queued; a due job that only lacks a free slot waits (one entry per key) and starts when a slot frees. The match list is read in a background task every 60 s and right after any fixtures refresh finished; on a database error it logs one "unreachable" line, keeps the cached list, retries with 5 s doubled up to 60 s and logs one "recovered" line. Every handler exception is caught, logged and counted; a timeout cancels the job and counts it as failed (and as timed out). Shutdown: no new job, grace time, cancel the rest, close the fetchers, then the pool, log a summary; a second stop skips the grace time and bounds every close.

**`run` usage.** `uv run python -m fanfeed.scheduler run [--once | --duration-min N] [--from-samples]`. Example: `uv run python -m fanfeed.scheduler run --once --from-samples`. Exit codes: 0 clean (and `--once` with no failed job), 1 (`--once` with a failed job, or an unexpected error), 2 usage, settings, missing DATABASE_URL or missing samples.

**Real output of the checks.**
- `uv sync --locked`: NOT run (see above). `uv run ruff check .`: NOT run. `uv run ruff format --check .`: NOT run. `uv run mypy .`: NOT run. `uv run pytest`: NOT run (passed and skipped counts unknown; expected new skipped: the 3 new integration tests without TEST_DATABASE_URL). `uv run python -m fanfeed.tools.samples check`: NOT run.
- I kept every line at 100 characters or less in the new and edited files (checked with a script), sorted imports by hand and checked for unused imports with a script. This does NOT replace ruff: the owner must run `uv run ruff check . --fix && uv run ruff format .` first (owner step below).
- Samples: sha256 of every file under `tests/fixtures/` and under `supabase/` was compared between the input zip and the output tree: identical (tests/fixtures combined hash 33f8297b...5574e, supabase combined hash d3674fda...bf9e, both unchanged).

**Measurements (all measured by me in the stand-in harness on Python 3.12, NOT with the real toolchain; the owner can repeat them with `uv run pytest tests/unit/test_runner_measurements.py -s`).**
- CPU time of one idle tick (process time, mean of 200 ticks, a made-up list of mostly not-started and finished matches with some live): 100 matches 0.19 ms, 1000 matches 1.88 ms. These are with a stand-in pydantic for the `Match` object (attribute reads only, so the cost should be close, but it is not proven).
- Memory over a simulated hour (1800 ticks, 1000 matches, tracemalloc): growth 625 KiB, peak 830 KiB. The growth is mostly the test's own handler recording its calls (about 20 live matches polled every 15 to 20 s); the runner keeps only counters and a schedule state of a few keys. NOT measured: real process memory (RSS) on the host.
- Database queries in a simulated hour with the default settings: 60 match list reads (one SELECT each) and nothing else except the jobs' own queries (one fixtures refresh at the start of the hour, which makes its own queries in `load_fixtures`; its count was NOT measured here, A08b measured it).
- Is the idle cost acceptable for about 0.15 CPU? On these numbers yes: 1.9 ms of CPU every 2 s is about 0.1 percent of one CPU, against a budget of 300 ms per tick. NOT measured on the real host (about 0.15 CPU, slower clock), so the real figure may be several times larger; it would still be far below the budget.

**What was NOT verified.** Everything in the "NOT run" list above. The real pydantic validation of the new settings. The whole async behavior on Python 3.13 and on Windows (the harness ran Python 3.12 on Linux). Signal handling on Windows cmd (Ctrl+C is handled with `signal.signal` and wakes the loop within one tick; not tried). The integration tests on a real PostgreSQL, including the second-run-writes-nothing proof. A live Flashscore fetch through the runner. The service start and `/health` (no code in the service path was changed: `__main__.py` of the package, `service.py` and `api/` are untouched, and nothing imports the scheduler). Real log output (the logging tests use `structlog.testing.capture_logs`, not the JSON renderer).

**Decisions and assumptions (every proposed default is a PROPOSAL, not an owner decision).**
- Tick 2 s, match list re-read 60 s, job time limit 60 s, shutdown grace 10 s, database back-off base 5 s and cap 60 s (doubling), summary log every 300 s. Allowed ranges are in `config/runner.py`.
- The job lock is the dict of running tasks (one thread, no await between the check and the start), not an `asyncio.Lock` object. A due job without a free slot waits one entry per key (my addition: without it a job lost its turn when the two slots were busy).
- The re-read after a fixtures refresh happens after ANY finish of that job (also failed or timed out, because one league may have saved rows).
- `timed_out` is a part of `failed` in the counts; `cancelled` (shutdown) is counted separately and is not a failure.
- The match list read runs in its own task, so a slow database never delays a tick or a stop.
- The time limit and the grace time use the real event loop timer (tests set tiny values); the clock, the sleep and the random source are injected. The three tests that wait for real wait at most 0.3 s.
- The job result `now` (and so `updated_at` of changed rows) is the tick time of the runner clock.
- `run --duration-min` exits 0 after a clean shutdown even if a job failed (the failure is in the printed summary and counted); only `--once` turns a failed job into exit code 1.
- The `psycopg.pool` logger is silenced in the `run` command, because its warnings can repeat the database host name. The service path (A04) was NOT changed and may still print such a warning; this is a note, not a fix.
- The A06a cool-down state of a fetcher is in memory and resets when the process restarts (D21), as before.
- Change to A09: `enabled_kinds` only (above).

**Open problems and risks.**
- Nothing here has run on the real toolchain: expect possible ruff findings (import order, formatting) and mypy findings in the new files.
- On Windows the Ctrl+C is noticed at the next wake-up of the loop (up to one tick); a handler stuck in blocking code would delay it.
- The A09 open items are still open: the A06a spacing (2 s, 2 at once per source) against live polls (about 9 live matches at once reach one request per 2 s if a live poll is one request), the PROPOSAL values (fixtures refresh 8 h, hard cap 3 h, 2 jobs at once, 5 minute slack), whether ratings are polled in the grace time, the status set.
- With only the fixtures refresh registered, the windows are computed every tick but no live or ratings job exists, so nothing polls live data yet.

**Questions that block A10.** None blocking. For your decision: the A09 open items above, and what one live poll request returns (score, minute and events in one request or several).

## Build 25, prompt A13 step 1 of 2: match detail sample study and incident request configuration (build_25)

**Environment of this build.** I could run code. I could run ruff 0.16.9 (the lockfile pins 0.17.6, so the owner's run is the final word on formatting). I had NO internet: `uv sync --locked` failed with a DNS error, so the project's dependencies (selectolax, curl_cffi, structlog, tenacity, psycopg, fastapi, pytest-asyncio) were not installed, and the full `uv run mypy .`, the full `uv run pytest`, the samples `check` command and the service start with `/health` were NOT run. Details below.

**What changed.**
- New: `src/fanfeed/sources/flashscore/incidents_config.py` (typed immutable configuration, one pure URL builder, no I/O).
- New: `tests/unit/test_flashscore_incidents_config.py` (22 offline tests).
- Edited: `tests/unit/conftest.py` gained a second session guard, `match_detail_sample_guard`, that hashes every `match_detail_*` and `lineups_*` file before and after the session (the older guard for `fixtures_*` and `_notes.md` is unchanged and its tests are unchanged).
- Samples: `fixtures_samples.zip` extracted over `tests/fixtures/` (22 new files in `tests/fixtures/flashscore/`, plus new files under `rubiscore/`, `scores365/` and `tool_tests/`, as the owner's zip holds them). Of the 6 pre-existing files in `tests/fixtures/flashscore/`, 5 are byte-identical. `_notes.md` is the one file that differs: the owner's new `_notes.md` is the old file plus appended entries (I checked that the old bytes are an exact prefix of the new bytes). It is the notes file, not a sample.
- Formatting only (no behavior change), caused by build 24 having been made without ruff: `ruff check . --fix` fixed 6 findings (5 SIM300 comparison order, 1 unused import `fanfeed.scheduler.plan_command`) and `ruff format .` reformatted 16 older files (`scheduler/plan_command.py`, `scheduler/runner.py`, `tests/fakes/fixture_store.py` and 13 test files). `tests/contract_kit/runner.py` is byte-identical to the input (its `line()` is on one line).
- Not changed: any pyproject.toml or ruff setting, any dependency, any migration, any foundation doc, `CLAUDE.md`, the sample tools, any A02 to A09a behavior.

### Sample checksums (SHA-256) of `tests/fixtures/flashscore/`

Before extracting (6 files):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  tests/fixtures/flashscore/.gitkeep
b26ce948309667610439f40e94be33f32904adc3f29f26ac7b632a94ff2a10db  tests/fixtures/flashscore/_notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  tests/fixtures/flashscore/fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  tests/fixtures/flashscore/fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  tests/fixtures/flashscore/fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  tests/fixtures/flashscore/fixtures_na_20261130-202221.json
```
After extracting (28 files). Result: the 4 `fixtures_*` samples and `.gitkeep` are identical to before; `_notes.md` changed as explained above (append only); the 22 other files are new.
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  tests/fixtures/flashscore/.gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  tests/fixtures/flashscore/_notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  tests/fixtures/flashscore/fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  tests/fixtures/flashscore/fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  tests/fixtures/flashscore/fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  tests/fixtures/flashscore/fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  tests/fixtures/flashscore/lineups_finished_20261207-105333.json
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  tests/fixtures/flashscore/match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  tests/fixtures/flashscore/match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  tests/fixtures/flashscore/match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  tests/fixtures/flashscore/match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  tests/fixtures/flashscore/match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  tests/fixtures/flashscore/match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  tests/fixtures/flashscore/match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  tests/fixtures/flashscore/match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  tests/fixtures/flashscore/match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  tests/fixtures/flashscore/match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  tests/fixtures/flashscore/match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  tests/fixtures/flashscore/match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  tests/fixtures/flashscore/match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  tests/fixtures/flashscore/match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  tests/fixtures/flashscore/match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  tests/fixtures/flashscore/match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  tests/fixtures/flashscore/match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  tests/fixtures/flashscore/match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  tests/fixtures/flashscore/match_detail_live_20261129-164557.txt
```
The same hashes were computed again after ruff and the tests: identical to the "after" list (no test or tool changed a sample).

### What the match detail samples show

All entries are "observed in samples". File names were NOT changed; the labels below are the content-based corrections. "Request kind" is the URL pattern of `_notes.md` (host `26.ds.lsapp.eu`, path `/pq_graphql`, `_hash` value shown; event id written as `{id}`). Match A = Atletico Madrid v Betis (event `tUkaf7Sj`, finished, captured 2026-12-07). Match B = Arsenal v Manchester City (event `Y1N6nuy1`, captured 2026-11-29, about 15 minutes after kickoff; the owner's label "live").

| File | Size (bytes) | Request kind | What it holds by content | Match | Useful for A13 |
|---|---|---|---|---|---|
| lineups_finished_20261207-105333.json | 68182 | `?_hash=dlie2&eventId={id}&projectId=26` | **Lineups of both teams AND the incidents of every player** (per-player `incidents` list, `usedSubstitutions`), formation, ratings. The label "lineups" is only half the truth: this is the incident source | A, finished | YES, the main one |
| match_detail_finished_20261207-105306-3.json | 26379 | `?_hash=mmts&eventId={id}&providerId=7` | Match momentum chart: `matchEvents.entries` (11 goal events: type, playerId, teamId, minute) and a per-minute momentum curve. NO assists, cards or substitutions | A, finished | Cross-check only (goal ids, penalty type) |
| match_detail_finished_20261207-105306-2.json | 16466 | `?_hash=mmte&eventId={id}&projectId=26` | Momentum legend: 5 event type names (yellow_red_card, red_card, goal, own_goal, penalty_goal), team ids, 46 player names. Not occurrences | A, finished | Hint only (type words) |
| match_detail_finished_20261207-105303.html | 228380 | page `/match/football/atl-madrid-jaarqpLQ/betis-vJbTeCGP/?mid={id}` | Match page shell: `og:title` "Atlético Madrid - Betis 5-6", `participantsData` (team id and event participant id), page info with the event id. No incidents | A, finished | Score and id evidence only |
| match_detail_finished_20261207-105306.json | 1964 | `?_hash=dsos2&eventId={id}&projectId=26` | Team statistics summary (xG, possession, shots, big chances, touches in box) | A, finished | No |
| match_detail_finished_20261207-105333.json | 4861 | `?_hash=dmpe2&eventId={id}&projectId=26` | Missing players (injured or not selected) and 3 translation strings | A, finished | No (A13a at most) |
| match_detail_finished_20261207-105335.json | 72741 | `?_hash=epmsse&eventId={id}&projectId=26` | Player statistics (teams, 46 players, stats groups) | A, finished | No |
| match_detail_finished_20261207-105335-2.json | 1117020 | `?_hash=epmsd&eventId={id}&providerId=7` | Player statistics and ratings, full detail (the large file) | A, finished | No |
| match_detail_finished_20261207-105337.json | 12845 | `?_hash=dtsse&eventId={id}&projectId=26` | Team statistics, stages and teams | A, finished | No |
| match_detail_finished_20261207-105337-2.json | 38554 | `?_hash=dts&eventId={id}&providerId=101` | Team statistics, full | A, finished | No |
| match_detail_finished_20261207-105305.json | 240 | `?_hash=dco&eventId={id}&projectId=26` | Detail page configuration flags (topScorers, showForm, ...) | A, finished | No |
| match_detail_finished_20261207-105339.json | 240 | `?_hash=dco&eventId={id}&projectId=26` | Same configuration flags (the same request captured twice) | A, finished | No |
| match_detail_live_20261129-164504.json | 51531 | `?_hash=dlie2&eventId={id}&projectId=26` | Same shape as the finished lineups file: lineups of both teams with per-player `incidents` (here 1 yellow card at 12'), `eventStage` 12 (first half) | B, in play | YES (the live layout of the same source) |
| match_detail_live_20261129-164505-2.json | 3379 | `?_hash=dlieu&eventId={id}&projectId=26&providerId=7` | Lineup UPDATE (delta): per team `incidents` (3 yellow cards at 12', 13', 14'), `removedIncidents` (1), ratings, `usedSubstitutions`, `removedSubstitutions` | B, in play | Studied, live data: not for this build |
| match_detail_live_20261129-164505-3.json | 337 | `?_hash=dmpeu&eventId={id}&providerId=7` | Missing players update (empty for both teams) | B, in play | No |
| match_detail_live_20261129-164505.json | 3563 | `?_hash=dmpe2&eventId={id}&projectId=26` | Missing players and translation strings | B, in play | No |
| match_detail_live_20261129-164508.json | 37320 | `?_hash=epmsspe&eventId={id}&projectId=26&playerId=ID32TGhp` | Statistics of ONE player | B, in play | No |
| match_detail_live_20261129-164509.json | 23653 | `?_hash=epmsdp&eventId={id}&playerId=ID32TGhp&providerId=7` | Statistics detail of one player | B, in play | No |
| match_detail_live_20261129-164509-2.json | 113986 | `?_hash=epmsu&eventId={id}&providerId=7` | Player statistics update (446 stat entries, ratings) | B, in play | No |
| match_detail_live_20261129-164515.txt | 305 | `https://global.flashscore.ninja/26/x/feed/g_1_{id}` (headers x-fsign, x-signature) | A manifest of keys and hash-like values (CA, CD, CE, ... A1); no match data | B, in play | No (and its signature headers are NOT used) |
| match_detail_live_20261129-164521.txt | 540 | `https://global.flashscore.ninja/26/x/feed/df_lcpo_1_{id}` | Live COMMENTARY text (minute, clock, free text; one entry marks a yellow card) | B, in play | No (live) |
| match_detail_live_20261129-164557.txt | 606 | `https://global.flashscore.ninja/26/x/feed/df_lcpo_1_{id}` | Live COMMENTARY text, a later poll | B, in play | No (live) |

Polling files: none exist for Flashscore. `fixtures_*` files are left out as asked. There is NO odds, head to head, or unrelated sample in the match detail set.

### The incident source (evidence)

**Which sample.** Request `?_hash=dlie2&eventId={id}&projectId=26` (files `lineups_finished_20261207-105333.json` and `match_detail_live_20261129-164504.json`). The same request also holds the lineups, so A13a reads the same answer.

**Layout** (finished match A). `data.findEventById.eventParticipants` is a list of 2. Each has `type.side` (`HOME` or `AWAY`), its own `id` (the event participant id, for example `Kl4IpL2n`), `name`, and `lineup` with `players` (23 each: starters first, then substitutes; `groups` names them `STARTERS` and `SUBSTITUTES`), `usedSubstitutions` and `formation`. Every player has an `incidents` list (empty for most). There is NO single match-level incident list in this answer: the incidents of a match are the union of the players' lists, and the incidents of one team are in that team's players.

**One incident:** `{"__typename": "EventIncidentGoal", "incident": {"__typename": "EventLineupIncidentData", "id": "tlsZW4uT", "playerId": "8EZ7QILP", "minute": "6'", "reasons": [], "isHidden": false}, "linkedIncidents": ["tlsZW4uT", "A1hxtrIq"]}`. The kind is the `__typename` of the wrapper.

- **Team side:** by position: the incident sits inside a player of the participant whose `type.side` is HOME or AWAY. The incident itself has no side. (The momentum sample uses `teamId`, the team's own id: `jaarqpLQ` home, `vJbTeCGP` away. The event participant id `Kl4IpL2n` and the team id `jaarqpLQ` are two different ids of the same team; the page HTML `participantsData` holds both: `"id":"jaarqpLQ","eventParticipantId":"Kl4IpL2n"`.)
- **Minute:** text in `incident.minute`, with the tick: `"6'"`, `"56'"`, and added time as `"90+9'"` and `"90+5'"`. No separate added-time field in this layout (the momentum sample has `elapsedMinute`, `displayTime` and `addedTime`: for the 90+9 goal `elapsedMinute` 98, `displayTime` `90+9'`, `addedTime` 9). Not parsed here (A13b).
- **Players:** each player has `id` (equal to `participantId`), `fieldName` and `listName` (for example `Pubill M.`), `number`. `incident.playerId` equals the id of the player that holds the incident (checked for all 41 incidents: 0 mismatches). Names and ids are both present.
- **Assist:** a separate `EventIncidentAssistance` incident in the assisting player's list, with its own id, `isHidden: true` (all 10 assists are hidden; goals are not) and `linkedIncidents: [goalId, assistId]`, the same list as its goal. All 10 regular goals have a linked assist in the file. The penalty goal has none.
- **Penalty scored:** an `EventIncidentGoal` with `reasons: ["Penalty"]` (81', one in the file). Its `linkedIncidents` is `["GMBAM2sS", "nw07KFBs"]`: `nw07KFBs` is its own id here and `GMBAM2sS` is NOT an incident in this file; it is the id the momentum sample gives to the same goal (type `penalty_goal`). So for the 10 regular goals the lineup incident id equals the momentum event id, but for the penalty the two ids differ. Important for A14 dedupe.
- **Own goals, penalties missed, red cards, second yellow cards, cancelled or VAR incidents:** NONE occur in any sample. The momentum legend names `red_card`, `yellow_red_card`, `own_goal`, `penalty_goal` as type words, but that is a legend, not an occurrence, and the `__typename` words of those incidents in this layout are UNVERIFIED. Live sample B shows one removal: a `removedIncidents` entry (id `A1nhZTkT`, 14') for a yellow card that the same update lists in `incidents` again with another `playerId` (the removed copy has `PltB92yKu`, the new one `lAbHYaQM`): a card re-assigned to another player. That is the only correction-like data in the samples.
- **Card kinds seen:** yellow card only (2 in match A, 3 in the live update of match B). `reasons` holds a text such as `Tripping`, `Holding`, `Roughing` or is empty.
- **Substitutions:** two incidents per change: `EventIncidentSubstitutionIn` (in the incoming player's list, `playerOutId` = the outgoing player) and `EventIncidentSubstitutionOut` (in the outgoing player's list, `playerInId` = the incoming player). They have different ids. `usedSubstitutions` of each team repeats each change once with `id` equal to the id of the `SubstitutionIn` incident, `playerId` (in), `playerOutId`, `minute`. I checked that all 9 agree with the incidents. The reason `Injury` appears on one SubstitutionOut.
- **Order:** no global order. Inside a player's list there is usually one incident. Players are ordered starters then substitutes, not by time. A reader must sort by minute (the text needs added-time handling) and the incident ids are random text, so they give no order. Within one minute a goal and its assist have the same minute.
- **Own id:** YES. Every incident has `incident.id` (8 letters and digits), unique in the file (41 unique ids of 41). Goal ids are shared with the momentum sample (10 of 11, see the penalty above).
- **Hidden flag:** `isHidden` is true only for assists. Its meaning is UNVERIFIED (it looks like "not shown as its own line in the page").

**Incident kinds in match A, with counts.** Counted two ways on `lineups_finished_20261207-105333.json`: (1) a walk over `eventParticipants[].lineup.players[].incidents[]` with `collections.Counter` on the wrapper `__typename`; (2) `grep -o '"EventIncident[A-Za-z]*"'` over all JSON samples (match A and match B together), which gives Goal 11, Assistance 10, SubstitutionIn 9, SubstitutionOut 9, YellowCard 6; the 4 extra yellow-card words are match B (1 in the 164504 snapshot, and 3 in the 164505-2 update, which repeats the 12' card). So for match A both ways agree: Goal 11 (HOME 5, AWAY 6, one with reason Penalty), Assistance 10 (HOME 4, AWAY 6), SubstitutionIn 9 (HOME 5, AWAY 4), SubstitutionOut 9 (HOME 5, AWAY 4), YellowCard 2 (both AWAY). Total 41. Red card, second yellow, own goal, missed penalty: 0 (no such word in any sample).

**Cross-check with the score.** The score shown in the sample itself is the `og:title` of the match page: "Atlético Madrid - Betis 5-6". Goal incidents: HOME 5, AWAY 6. They MATCH. The external hint (ended 5 to 6) matches too. The momentum sample has 11 goal events (10 `goal`, 1 `penalty_goal`) with 5 for `jaarqpLQ` (home) and 6 for `vJbTeCGP` (away): also matches. No mismatch found.

**The live sample (match B).** It holds incidents in the SAME layout (`dlie2`, per-player `incidents`, here 1 yellow card at 12') and a delta request (`dlieu`, `updateLineupEnriched`) with `incidents`, `removedIncidents`, `usedSubstitutions` and `removedSubstitutions` per team. The text feed samples (`df_lcpo`) are commentary only and are not an incident source (the yellow card shows as a free text line with a `y-card` tag). The snapshot (16:45:04) shows 1 yellow card while the update captured one second later shows 3: the snapshot lags or the update is fresher; not explained by the samples. Nothing was built for live data.

**Does the event id equal the fixtures source match id?** YES, shown from the samples: in `fixtures_na_20261130-202219.html` (La Liga fixtures page) the entry `~AA÷tUkaf7Sj¬...¬AE÷Atl. Madrid¬...¬AF÷Betis¬` has match id `tUkaf7Sj` (the A07 `AA` field, which A07a maps to the source match id), and `eventId=tUkaf7Sj` is in every match A URL of `_notes.md`; in `fixtures_na_20261129-091451.html` (EPL) the entry for Arsenal v Manchester City has `AA÷Y1N6nuy1` and the match B URLs have `eventId=Y1N6nuy1`. A test does this comparison with a plain text scan, without the A07 reader.

**Size and time of reading.** The largest sample (`match_detail_finished_20261207-105335-2.json`, 1117020 bytes, player statistics, not an incident file) parses with `json.loads` in 0.007 s with a process peak of 18 MB (including the interpreter). The incident file is 68182 bytes. Measured here on a fast machine; NOT measured on the 512 MB host.

### Request configuration

- URL pattern: `https://26.ds.lsapp.eu/pq_graphql?_hash=dlie2&eventId={event_id}&projectId=26` (observed in samples, both URLs). Built by `build_incidents_url(event_id)`; an empty id, an id with spaces or with anything but ASCII letters and digits raises `InvalidEventIdError`.
- Headers (after A06 cleaning, only values equal in both sample entries): `accept: */*`, `cache-control: no-cache`, `origin: https://www.flashscore.in`, `pragma: no-cache`, `priority: u=1, i`, `referer: https://www.flashscore.in/`. Left out: `accept-language` (differs between the two samples), `if-none-match` (not on these requests). No cookie, set-cookie or authorization is in the notes for these requests. The `x-fsign` and `x-signature` headers exist only for the other host (the text feed); they look like token values, were NOT copied, and are listed as a question below.
- **This IS a persisted-query endpoint** (`_hash` selects a stored query; the hash `dlie2` is the same in both captures 8 days apart, but that proves little). The hash lives in ONE named place: `INCIDENTS_QUERY_HASH` in `incidents_config.py`. Its stability is UNVERIFIED. **What the adapter will do when the value stops working:** the next steps will turn any answer that is not the expected shape (for example an error object, a missing `findEventById`, or no `eventParticipants`) into the typed `SourceFormatError` (changed format), and an answer that has the shape but no players into a typed empty-result error, never a guess and never silently zero incidents. The fix is then changing that one value to the new hash from a fresh browser capture, plus a new sample. This reader is step 2; nothing of it exists yet.

### A13 step 1: sample study and request configuration (summary)

**Real output of the checks.**
- `uv sync --locked`: FAILED (no network: DNS lookup of the package index failed). Not a project problem.
- `uv run ruff check .`: NOT run through uv; with the installed `ruff 0.16.9`: `All checks passed!` (after the 6 fixes listed above). `ruff format --check .`: `269 files already formatted` (ruff 0.16.9; the lockfile pins 0.17.6: NOT confirmed with that version).
- `uv run mypy .`: NOT run (dependencies missing). With the installed mypy, `--strict --follow-imports=silent --ignore-missing-imports` on the two new files only: `Success: no issues found in 2 source files`. This is NOT the project's mypy run.
- `uv run pytest`: NOT run. In a stand-in harness (the missing libraries replaced by empty stand-in modules, only in my scratch folder, NOT in the project) the new test file and `test_real_samples_unchanged.py` gave `26 passed, 0 skipped`. The rest of the unit suite gave `524 failed, 2576 passed, 21 skipped` in that harness; the failures come from the stand-in modules (code that really parses with selectolax or uses structlog), not from the code, but this is NOT proven: the owner's real run decides. A mutation check (changing the hash to `dlieX`) made the 2 URL tests fail, as intended.
- `uv run python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run (fastapi not installed).
- Samples: unchanged by this build's tests and tools (hashes above).

**What was NOT verified.** Everything marked NOT run. That the request works without the other headers or without `accept-language`. That the hash `dlie2` stays valid. That a plain request (not from the browser page) is answered. What the incidents look like for red cards, second yellow cards, own goals, missed penalties and VAR corrections (not in the samples). What `isHidden` means. Whether the incident answer is complete for matches with extra time or a shoot-out. Anything on the live site.

**Decisions and assumptions (PROPOSALS, not owner decisions).**
- The incident source is the `dlie2` answer, read per player (there is no match-level list). The momentum answer (`mmts`) is not used as a source (goals and red cards only); it is a cross-check.
- The event id check accepts ASCII letters and digits only, any length (the length of 8 is only observed).
- The configuration is named for incidents but the same request serves lineups, so A13a can reuse it.
- A second sample guard (`match_detail_*` and `lineups_*`) was added instead of changing the older guard, so no earlier test changed.
- `_notes.md` of the owner's zip replaced the old one because it is the old file plus appended entries.

**Open problems and risks.**
- Penalty goals have two different ids (lineup incident id vs momentum id) and the lineup incident links to an id that is not in the file: A14 must pick ONE id source for dedupe.
- Substitutions come as two incidents each (in and out) with different ids: A13b must map one substitution event from one of them (the `usedSubstitutions` entry is a third copy).
- Assists are hidden incidents linked to goals and carry the minute of the goal: A13b must attach them to the goal.
- Corrections exist (`removedIncidents`, a card moved to another player) only in the live delta request, which is outside A13.
- Time text such as `90+9'` needs a parser (A13b).

**Questions that block step 2 (the raw incident reader).** None blocking. For your decision: (1) one live-delta request (`dlieu`) exists with removed incidents; should the A13 reader also accept that shape later, or only the full snapshot (`dlie2`)? (2) Is the `x-fsign` header of the text feed needed anywhere? It is not used by this request and I did not copy it. (3) Can you capture a finished match with a red card, an own goal and a missed penalty, so their incident names are known before A13b?

### Fix after the owner's check run of build 25 (build_25 re-issued)

The owner ran the full check line on build 25 on Windows: ruff, `ruff format --check` (280 files) and mypy (251 files) passed; pytest gave `3 failed, 3116 passed, 88 skipped`. The 3 failures were all the same cause, not a code bug: three older tests pin the SHA-256 of `_notes.md` as it was before this build (`b26ce948...`), and the owner's new `_notes.md` (the old file with entries appended; the old bytes are an exact prefix) hashes to `18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992`. Fix: the pinned `_notes.md` value in `tests/unit/test_due_jobs.py`, `tests/unit/test_matching_team_seed_sql.py` and `tests/unit/test_planning_matches.py` was changed to the new hash (one comment line added). Every other pinned hash is unchanged, and no test was weakened or deleted. My earlier remark that the harness failures "come from stand-in modules" was only partly right: these 3 were real. The earlier A13 note "the 5 other files are byte-identical" still holds.

Not re-run here (no network): the full check. The three re-pinned tests were run in my stand-in harness and pass.

## Build 25, prompt A13 step 2 of 2: raw incident reader, tests, roadmap and decision edits (build_25)

**Environment of this build.** I could run Python code, but only Python 3.12.3 (the project needs 3.13). I could NOT run ruff, mypy or pytest: they are not installed and there was NO internet (`uv sync --locked` fails: `uv` cannot download Python 3.13 or any package, DNS error). So the full check line of rule 4 was NOT run, `ruff format --check` was NOT run, and the service start with `/health` was NOT run. What I did instead is listed under "Real output of checks".

**What changed.**
- New: `src/fanfeed/sources/flashscore/pq_answer.py` (the shared FORMAT helpers for the `dlie2` JSON answer: decode the body, find `data.findEventById.eventParticipants`, hand out the players with the participant that holds them, small typed getters). No incident code in it, so the lineups adapter (A13a) can reuse it.
- New: `src/fanfeed/sources/flashscore/incidents_reader.py` (the incident-specific part: `RawIncidentEntry`, `RawIncidentEntries`, `read_raw_incident_entries(raw: RawResponse)`). Pure: no I/O, no network, no clock, no logging, no new dependency (only the standard `json`).
- New: `tests/unit/test_flashscore_incidents_reader.py` (21 test functions, 43 test cases).
- Edited docs (only these three): `docs/07_ROADMAP_AND_BUILD_PLAN.md`, `docs/08_DECISIONS_LOG.md`, `docs/BUILD_LOG.md`. Details below.
- Not changed: any sample, `tests/unit/conftest.py`, `tests/contract_kit/runner.py`, `pyproject.toml` or any ruff setting, the lockfile, the step 1 configuration, any A02 to A09a behavior, any foundation doc except the two that were asked for, `CLAUDE.md`. No adapter, no registry entry, no mapping, no minute parsing.

### Sample checksums (SHA-256) of `tests/fixtures/flashscore/`

The 28 files (27 listed below and `.gitkeep`, the empty file `e3b0c442...b855`) were hashed from the input zip before any work and again at the end from the finished project folder. The two lists are identical: no sample differs. The 27 hashes are the ones listed in "A13 step 1" above (the same values); they are not copied again here. The built-in guard tests (`test_real_samples_unchanged.py` and the `match_detail_sample_guard`) are unchanged.

### The raw fields and where each sits in the sample

All of these are "observed in samples" unless marked. Path: `data.findEventById.eventParticipants[i].lineup.players[j].incidents[k]` in `lineups_finished_20261207-105333.json` (41 incidents) and `match_detail_live_20261129-164504.json` (1 incident). In the raw files the tick of a minute is written as the JSON escape `\u0027` (for example `"minute":"90+9\u0027"`); the decoded text `90+9'` is what the reader returns.

| Field of `RawIncidentEntry` | Where it sits in the sample | Status |
|---|---|---|
| `position` | not in the sample: the index of the entry in source order (0, 1, 2...) | made by the reader |
| `participant_id` | `eventParticipants[i].id` (event participant id, for example `Kl4IpL2n`) | observed in samples |
| `participant_side` | `eventParticipants[i].type.side` (`HOME` or `AWAY`) | observed in samples |
| `holder_id`, `holder_field_name`, `holder_list_name` | `players[j].id`, `.fieldName`, `.listName` of the player whose `incidents` list holds the entry | observed in samples |
| `typename` | the wrapper `__typename` (`EventIncidentGoal`, `...Assistance`, `...SubstitutionIn`, `...SubstitutionOut`, `...YellowCard`): the kind | observed in samples |
| `linked_incidents` | wrapper `linkedIncidents` (goal, assist, penalty goal; 21 of 41) | observed in samples |
| `player_in_id` | wrapper `playerInId` (on a substitution OUT; 9 of 41) | observed in samples |
| `player_out_id` | wrapper `playerOutId` (on a substitution IN; 9 of 41) | observed in samples |
| `data_typename` | `incident.__typename` (`EventLineupIncidentData` in all 42) | observed in samples |
| `id` | `incident.id` (8 letters and digits, unique in the file) | observed in samples |
| `player_id` | `incident.playerId` | observed in samples |
| `minute` | `incident.minute`, text with a tick (`6'`, `90+9'`); NOT parsed | observed in samples |
| `reasons` | `incident.reasons`, a list of texts (`[]`, `["Penalty"]`, `["Tripping"]`, `["Injury"]`, `["Holding"]`) | observed in samples |
| `is_hidden` | `incident.isHidden` (true only for assists); its meaning | observed; meaning UNVERIFIED |

Wanted but NOT in the samples (so not built, listed as questions): a match-level incident list, an incident time in seconds, a side on the incident itself, a separate added-time number (the momentum answer has `addedTime`, the incident layout does not), a team id on the incident, and any incident kind for an own goal, a red card, a second yellow card or a missed penalty.

**The "non-incident marker" rule is UNVERIFIED.** No sample has an item in an `incidents` list that is not an incident (0 skipped markers in both samples). The reader treats an item as an incident when it is an object with a text `__typename` and an object `incident`; anything else is counted as skipped. This is a structural guess, tested only with made-up data.

### Hand-checked incidents and where each was read

I read these from the real file (by walking its JSON with plain Python, not with the reader) and typed the values into the test. The test also builds the raw text of each incident from the expected values and finds it exactly once in the raw bytes (so the expected values are proven against the file, not against the reader). Position = place in source order.

| Position | What | Read at (`eventParticipants[i].lineup.players[j].incidents[k]`) |
|---|---|---|
| 0 (FIRST) | goal, Pubill M. (HOME), 6', with linked assist | i=0, j=2, k=0 |
| 10 | the assist of that goal, Lee Kang-In, 6', hidden | i=0, j=10 |
| 4 | substitution OUT, Simeone G., 87', reason `Injury`, `playerInId` rNpy1dNg | i=0, j=5 |
| 12 | substitution IN, Grimaldo A., 73', `playerOutId` 6JSlzy9n | i=0, j=13 |
| 13 | penalty goal (reason `Penalty`), Grimaldo A., 81', links to an id that is not in the file | i=0, j=13 |
| 21 | yellow card, Bartra M. (AWAY), 78', reason `Tripping` | i=1, j=2 |
| 30 | goal in added time, Ezzalzouli A., `90+9'` | i=1, j=9 |
| 36 | yellow card in added time, Ceballos D., `90+5'` | i=1, j=16 |
| 40 (LAST) | goal, Parrott T., 86' | i=1, j=22 |
| live 0 | yellow card, Calafiori R. (HOME), 12', reason `Holding` (the only incident of match B) | i=0, j=4 |

The set has 10 incidents (9 finished, 1 live): both ends of the file, a goal with an assist, cards, substitutions, added time and the one penalty. There is NO own goal in any sample, so none is checked.

### Memory and time of reading (measured here)

Python 3.12.3 on a fast Linux machine, third-party libraries replaced by empty stand-ins in my scratch folder (the reader uses none of them). NOT measured on Python 3.13 or on the 512 MB host. `tracemalloc` peak of one read, the memory still held after it, the process peak RSS (including the interpreter) and the mean time of 200 reads:

| Sample | Size | Result | tracemalloc peak | Held after | Process peak RSS | Time per read |
|---|---|---|---|---|---|---|
| `lineups_finished_20261207-105333.json` (the largest incident answer) | 68,182 B | 41 entries | 336 KiB | 22 KiB | 22.1 to 22.8 MiB | 0.70 ms |
| `match_detail_live_20261129-164504.json` | 51,531 B | 1 entry | 252 KiB | 20 KiB | 22.1 to 22.5 MiB | 0.45 ms |
| `match_detail_finished_20261207-105335-2.json` (the largest sample of all: player statistics, not an incident file; the reader decodes it, finds no `findEventById` and raises the changed-format error) | 1,117,020 B | changed-format error | 4,255 KiB | 18 KiB | 23.3 to 31.7 MiB | 5.62 ms |

The reader decodes the body once with `json.loads` (no regex, no second copy of the body, no copy of the players: entries keep only the few texts they need, so the decoded answer is freed when the call returns). The traced peak is about 4 to 5 times the body size while decoding, then drops. A test (`test_real_sample_reading_stays_small`) keeps the peak under 10 MiB (about 30 times the measured value).

### Real output of checks

- `uv sync --locked`: FAILED here (no internet: `uv` could not download Python 3.13). NOT a project problem; the owner's run decides.
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run ruff format .`: NOT run (ruff is not installed and cannot be downloaded). Instead: every line of the three new files is at most 100 characters (checked with a script, counting characters); no unused import (checked with a small script); `python -m py_compile` passes on the three files; a crude script found three places that `ruff format` would have joined onto one line, and I joined them. This does NOT prove `ruff format --check` passes: the owner's run decides, and if it fails, `uv run ruff format .` fixes it.
- `uv run mypy .`: NOT run (not installed). I wrote the new files for `strict` (every function typed, no `Any` in the source files, narrowing with `isinstance`). NOT proven.
- `uv run pytest`: NOT run (pytest is not installed). I ran the new test file in a scratch runner OUTSIDE the project (a 40-line stand-in for `skip`, `raises`, `param` and `parametrize`, plus empty stand-ins for pydantic, structlog and the other libraries so that `fanfeed` can be imported): `43 passed, 0 failed, 0 skipped`. The earlier `test_flashscore_fixtures_reader.py` also ran there: `34 passed, 0 failed, 0 skipped`. The step 1 tests and `test_real_samples_unchanged.py` need pytest fixtures and the `match=` option that my stand-in does not have, so they were NOT run. This is not the real pytest: the owner's run decides (expected for the new file: 43 passed, 0 skipped when the samples are present).
- Mutation check (scratch runner): stripping the minute text made 1 test fail, reversing the walk order made 5 fail, not counting markers made 1 fail, and returning the participant id as the side made 3 fail. After each, the original file was restored (byte-identical, checked with `diff`).
- `uv run python -m fanfeed.tools.samples check`: NOT run (needs the project's environment).
- Service start and `/health` 200: NOT run.
- Samples: unchanged (checksums before and after identical, 28 of 28 files).

### Docs edits

- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: the A13 row now reads "Flashscore match detail part 1: sample study, request configuration, raw incident reader" (its "Done when" now names the independent count and the hand-checked incidents). New rows after it: A13b ("raw incidents to event records ...", needs A13, done when offline tests pass on the real samples with hand-checked events and the goal counts match the score) and A13c ("parser hardening, contract kit, adapter, registry, smoke test", needs A13b, done when the error and truncation tests and the contract kit pass and the smoke test returns events). A13b and A13c were added to the Part A list of inserted steps (the intro line and the Part A heading). A14 now needs A13c. A13a (lineups adapter) now needs A13, because the step 1 study shows that the lineups sit in the same `dlie2` answer as the incidents. The "Sample needs" table row for A13 and A14 got one addition: a finished match with a red card, an own goal and a missed penalty is missing (the study found none).
- `docs/08_DECISIONS_LOG.md`: new D39 (match events come from the `dlie2` answer; the version-bound hash is kept in one place, `INCIDENTS_QUERY_HASH`; a wrong-shaped answer must become a typed error, never a guess). D38 was the last number. A builder choice, not confirmed by the owner.
- `docs/BUILD_LOG.md`: this section, the "A13 summary" below, and the new "Owner steps for next build".

### What was NOT verified

Everything marked NOT run above (ruff, ruff format, mypy, the real pytest, the samples `check` command, the service and `/health`). Python 3.13 behavior. Memory and time on the 512 MB host. How the site answers when the hash `dlie2` stops working (no sample). Incident names for own goals, red cards, second yellow cards, missed penalties and VAR corrections. The meaning of `isHidden`. That an `incidents` list never holds a non-incident item. Matches with extra time or a shoot-out. Anything live.

### Decisions and assumptions (PROPOSALS, not owner decisions)

- The reader returns incidents in file order (by participant, then by player, then by incident). The file has no time order; sorting by minute is A13b's work.
- Each entry carries where it sits as raw values (`participant_id`, `participant_side`, `holder_*`). This is NOT team resolution: `HOME` stays the text `HOME`. A13b needs it, because the incident has no side of its own. The holder's names are kept because the domain's event models use player names: a goal needs the scorer (the holder of the goal) and the assist (the holder of the linked assist entry), and one substitution can be built from its `SubstitutionIn` entry (the player on) and its `SubstitutionOut` entry (the player off; they point to each other with `playerOutId` and `playerInId`), without a lookup of other players.
- A key that is missing and a value of another type both give None for now (A13c will tell them apart). So a number where text is expected is not kept as a number; no sample has that.
- The "overall structure not recognised" rule: not JSON (or too deeply nested), not an object, no `data.findEventById` object, no `eventParticipants` list. Nothing finer.
- A participant without `lineup.players` (for example a lineup that is not published; UNVERIFIED) gives no entries and no error.
- The shared helper module is named after the request kind (`pq_answer`) and holds no incident word.

### Open problems and risks

- **A wrong request can read as "zero incidents".** Three real answers of OTHER requests have an `eventParticipants` list but no lineups (`dsos2` team statistics, and the two `dmpe2` missing-players answers). The reader returns an empty result for them instead of an error. That is the "shape but no players" case that step 1 gave to a typed empty-result error in A13c; if the hash stops working and the site answers with another shape of this kind, A13b and the adapter must not take empty as "no incidents". A13c must decide this before the adapter exists.
- The live delta answer (`dlieu`, `updateLineupEnriched`) has no `eventParticipants` list, so the reader raises the changed-format error for it. That matches the step 1 decision to read only the full snapshot; it is still an open question below.
- Penalty goals have two different ids (lineup id and momentum id): A14 must pick ONE id source for dedupe (open since step 1).
- Substitutions are two entries with different ids: A13b must build one event from the pair.
- Assists are hidden entries that repeat the minute of the goal: A13b must attach each one to its goal through `linkedIncidents`.
- Minutes with added time (`90+9'`) need a parser (A13b).

## A13 summary

**What A13 built (steps 1 and 2).** Step 1: the study of the 22 match detail and lineups samples (what each holds), the incident source finding, the request configuration `incidents_config.py` (URL builder, the single place of the hash `dlie2`, headers) and its 22 tests, plus the second sample guard in `conftest.py`. Step 2: the shared answer helpers `pq_answer.py`, the raw incident reader `incidents_reader.py`, its 43 test cases, and the roadmap (A13b, A13c, A14, A13a), D39 and this log.

**What the samples showed (five lines).**
1. The incidents sit in the `dlie2` answer (`lineups_finished_20261207-105333.json`, `match_detail_live_20261129-164504.json`), inside each player of each team: there is no match-level list, and the same answer holds the lineups.
2. The finished match (Atletico Madrid v Betis) has 41 incidents: Goal 11, Assistance 10, SubstitutionIn 9, SubstitutionOut 9, YellowCard 2; the live match (Arsenal v Manchester City) has 1 (a yellow card at 12').
3. The goal incidents (HOME 5, AWAY 6) match the score 5-6 shown in the page title of the sample.
4. The event id equals the fixtures source match id (`tUkaf7Sj`, `Y1N6nuy1`); the tick of a minute is written as `\u0027` in the raw file.
5. The incident has no side, no added-time field and no order; one penalty goal exists and its id differs from the momentum answer's id.

**Everything still UNVERIFIED.** That the hash `dlie2` stays valid, and that the request works without the other headers or from a plain client. The incident names for own goals, red cards, second yellow cards, missed penalties and VAR or cancelled incidents. What `isHidden` means. Whether an `incidents` list can hold a non-incident item (the reader's marker rule is a guess). What the answer looks like when a lineup is not published. Extra time and shoot-outs. Everything from the NOT run list above (the real ruff, mypy, pytest and the service run).

**Open questions for A13b.**
1. Which id is the event's source id in the records: the lineup incident id (unique in the file, but different from the momentum id for the penalty goal) or another? (A14 dedupe depends on it.)
2. Should A13b read only the full snapshot (`dlie2`), or also the live delta (`dlieu`, with `removedIncidents`)? Step 1 asked this and it is still open.
3. Can the owner capture a finished match with a red card, an own goal and a missed penalty, so that their incident names are known before A13b maps them? Without it, A13b can only map goals, assists, yellow cards and substitutions, and must raise a typed error (never guess) for an incident name it does not know.
4. For a substitution, should the event record take the minute from the `SubstitutionIn` or the `SubstitutionOut` entry? (In the finished sample all 9 pairs show the same minute and point to each other; checked in this build with a plain script.)
5. How should A13b treat the `isHidden` flag (UNVERIFIED meaning): ignore it, or keep goals and cards only when it is false?

## A13b step 1: mapping table, minute parsing, team side (build 26)

**Environment of this build.** I could run Python code, but only Python 3.12.3 (the project needs 3.13). I could NOT run ruff, mypy, pytest or `uv sync --locked`: none of them is installed, and there was NO internet (the same as in build 25). So `uv run ruff check .`, `uv run ruff format --check .`, `uv run ruff format .`, `uv run mypy .`, the real `uv run pytest`, the samples `check` command and the service start with `/health` were all NOT run. What I did instead is listed under "Real output of checks". The owner's run of the check line decides.

**What changed.**
- New: `src/fanfeed/sources/flashscore/incident_kinds.py` (the mapping table `INCIDENT_KIND_TABLE` of typed immutable rows, the pure lookup `lookup_incident_kind`, and the small goal reason table `GOAL_REASON_TABLE` with `map_goal_reasons`).
- New: `src/fanfeed/sources/flashscore/incident_minute.py` (`ParsedMinute`, `parse_incident_minute(text, position)`).
- New: `src/fanfeed/sources/flashscore/incident_side.py` (`resolve_team_name(side, position, home_team_name, away_team_name)`).
- New tests: `tests/unit/test_flashscore_incident_kinds.py`, `tests/unit/test_flashscore_incident_minute.py`, `tests/unit/test_flashscore_incident_side.py` (139 test cases in all).
- Edited: `docs/BUILD_LOG.md` only (this section and the new "Owner steps for next build").
- Not changed: any sample, `tests/contract_kit/runner.py`, `tests/unit/conftest.py`, `pyproject.toml` or any ruff setting, the lockfile, any dependency, any foundation doc, `CLAUDE.md`, the A13 reader and configuration, and any A02 to A13 behavior (no change to earlier behavior was needed). Nothing of step 2 exists: no `parse_match_events`, no assembly of event records, no adapter, no registry entry.

### Sample checksums (SHA-256) of `tests/fixtures/flashscore/`

Computed with `sha256sum` on the input zip's files before any work, and again at the end. Result: `diff` of the two lists is empty (28 of 28 files identical). Before:
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  tests/fixtures/flashscore/.gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  tests/fixtures/flashscore/_notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  tests/fixtures/flashscore/fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  tests/fixtures/flashscore/fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  tests/fixtures/flashscore/fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  tests/fixtures/flashscore/fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  tests/fixtures/flashscore/lineups_finished_20261207-105333.json
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  tests/fixtures/flashscore/match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  tests/fixtures/flashscore/match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  tests/fixtures/flashscore/match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  tests/fixtures/flashscore/match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  tests/fixtures/flashscore/match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  tests/fixtures/flashscore/match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  tests/fixtures/flashscore/match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  tests/fixtures/flashscore/match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  tests/fixtures/flashscore/match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  tests/fixtures/flashscore/match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  tests/fixtures/flashscore/match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  tests/fixtures/flashscore/match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  tests/fixtures/flashscore/match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  tests/fixtures/flashscore/match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  tests/fixtures/flashscore/match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  tests/fixtures/flashscore/match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  tests/fixtures/flashscore/match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  tests/fixtures/flashscore/match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  tests/fixtures/flashscore/match_detail_live_20261129-164557.txt
```
After:
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  tests/fixtures/flashscore/.gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  tests/fixtures/flashscore/_notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  tests/fixtures/flashscore/fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  tests/fixtures/flashscore/fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  tests/fixtures/flashscore/fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  tests/fixtures/flashscore/fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  tests/fixtures/flashscore/lineups_finished_20261207-105333.json
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  tests/fixtures/flashscore/match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  tests/fixtures/flashscore/match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  tests/fixtures/flashscore/match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  tests/fixtures/flashscore/match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  tests/fixtures/flashscore/match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  tests/fixtures/flashscore/match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  tests/fixtures/flashscore/match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  tests/fixtures/flashscore/match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  tests/fixtures/flashscore/match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  tests/fixtures/flashscore/match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  tests/fixtures/flashscore/match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  tests/fixtures/flashscore/match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  tests/fixtures/flashscore/match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  tests/fixtures/flashscore/match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  tests/fixtures/flashscore/match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  tests/fixtures/flashscore/match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  tests/fixtures/flashscore/match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  tests/fixtures/flashscore/match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  tests/fixtures/flashscore/match_detail_live_20261129-164557.txt
```
The built-in session guards (`real_sample_guard`, `match_detail_sample_guard`) are unchanged. Each of the three new test files also hashes the whole folder before and after it reads the samples (`test_the_real_samples_are_unchanged_by_these_tests`).

### The mapping table, with the sample evidence per row

Looked up by the wrapper `__typename` of a raw incident entry (`RawIncidentEntry.typename`), exact text, no trimming and no change of case. All values are "observed in samples". Counts: finished = `lineups_finished_20261207-105333.json` (Atletico Madrid v Betis, 41 incidents), live = `match_detail_live_20261129-164504.json` (Arsenal v Manchester City, 1 incident). Counted by a JSON walk and by `grep -o`/`str.count` on the raw text: both agree. "Position" is the reader's index of the entry.

| Raw kind (exact text) | Our kind and role | Colour | Count in the samples | Where seen |
|---|---|---|---|---|
| `EventIncidentGoal` | goal, role GOAL | none | finished 11 (10 with `reasons: []`, 1 with `["Penalty"]`); live 0 | position 0 (`i=0, j=2, k=0`, Pubill M., 6'); 30 (`90+9'`); 40 (last) |
| `EventIncidentAssistance` | goal, role GOAL_ASSIST (part of a goal, never an event of its own) | none | finished 10; live 0 | position 10 (`i=0, j=10, k=0`, Lee Kang-In, 6', hidden) |
| `EventIncidentYellowCard` | card, role CARD | yellow | finished 2; live 1 (the snapshot). The live update `match_detail_live_20261129-164505-2.json` (not read by A13) holds 3 more cards in the same words | finished position 21 (`i=1, j=2, k=0`, Bartra M., 78', `Tripping`) and 36 (`90+5'`); live position 0 (Calafiori R., 12', `Holding`) |
| `EventIncidentSubstitutionIn` | substitution, role SUBSTITUTION_ON (the player coming on) | none | finished 9; live 0 | position 12 (`i=0, j=13, k=0`, Grimaldo A., 73') |
| `EventIncidentSubstitutionOut` | substitution, role SUBSTITUTION_OFF (the player going off) | none | finished 9; live 0 | position 4 (`i=0, j=5, k=2`, Simeone G., 87', reason `Injury`) |

Total in the finished sample: 11 + 10 + 2 + 9 + 9 = 41, as in A13. One substitution is TWO raw entries (In and Out); step 2 puts them together.

The goal reason table (also "observed in samples"): `reasons: []` (10 goals) maps to REGULAR and `reasons: ["Penalty"]` (1 goal, position 13, `i=0, j=13, k=1`, Grimaldo A., 81') maps to PENALTY. `map_goal_reasons` matches the exact list. Any other list, and a missing list, gives None (unrecognised), never a guess.

### Decisions on the special cases

- **Own goals: UNOBSERVED.** No sample has one. The momentum legend sample (`match_detail_finished_20261207-105306-2.json`) names an `own_goal` type word, but that is another request with its own vocabulary and no occurrence, so it proves nothing about this layout. Nothing is mapped. An own goal would reach the lookup as an unrecognised kind (or, if the site writes it as a goal with another reason, as a goal whose `reasons` are not in the goal reason table, which `map_goal_reasons` reports as None). Either way it is NOT counted for any team. Which team an own goal counts for, and how the sample shows it, is unknown: the holder's side would be the team of the player who scored it, which is the opposite of the team it counts for. `incident_side.py` documents this and does not decide it.
- **Penalty goals: observed, mapped as goals.** A penalty is a goal with `reasons: ["Penalty"]`, not another kind. The A06b `GoalRecord` has no penalty field, so in the record it is an ordinary goal. `map_goal_reasons` still tells the two apart, so step 2 can keep the raw reason text available. (Open since A13 and unchanged: the lineup id of this goal differs from the momentum id, A14.)
- **Missed penalties and every other incident that is not a goal, card or substitution: UNOBSERVED, not mapped.** The lookup returns the "unrecognised" result with the raw text kept. The parser skips and counts them in step 2. No event is invented. `SEEN_BUT_UNMAPPED_INCIDENT_KINDS` is empty because all five kinds that the samples hold are mapped; a test fails if a sample ever holds a kind that is in neither place.
- **Second yellow cards: UNOBSERVED, not mapped.** The A02 `CardColour` has only yellow and red ("a second yellow is not modelled"), so the rule cannot express one. No colour is invented. When one is seen, its raw kind stays available in the lookup result. A red card is not mapped either: no sample has one, and `RED` exists in A02 but its incident name here is unknown. A test pins that only yellow is mapped.
- **Goals cancelled by VAR: UNOBSERVED, nothing implemented.** No sample shows a cancelled incident, so `EventStatus.VOIDED` is not used anywhere. The only correction-like data is in the live update (`removedIncidents`, a yellow card re-assigned to another player at 14'): that is a re-assignment, not a cancelled event, and it is in the delta request that A13 does not read.

### Minute parsing

`parse_incident_minute(text, position)` reads exactly two forms, both ending in the tick `'`: `6'` (plain) and `90+9'` (added time). Seen in the samples: 55 `"minute"` values in the JSON samples (46 are incidents of the full answer, the live update and its removed entry, 9 are in `usedSubstitutions`), 22 distinct texts, all of the two forms: plain 1 or 2 digits (`6'`, `12'`, `56'`, `87'`, ...), added time only `90+5'` and `90+9'`. NOT in any sample: first-half added time (`45+2'`), extra time, a shoot-out, a text without the tick. The same two forms (digits, optional plus and digits, the tick) are accepted for them but this is UNVERIFIED; at most 3 digits for the minute and 2 for the added time (a guess to keep absurd numbers out). `45+0'` raises (the A06b `AddedTime` is at least 1). Nothing is trimmed: a leading or trailing space, a text without the tick, a curly apostrophe or non-ASCII digits raise. A leading zero (`06'`) is read as 6 (made up, not in the samples). A text that cannot be read, or None, raises `SourceFormatError` through `changed_format`; the message names the entry's position and what was wrong, never the text.

### Team side

`resolve_team_name(side, position, home_team_name, away_team_name)`: the marker `HOME` gives the home name and `AWAY` gives the away name, exactly as passed. These are the only two values in the samples (`"side":"HOME"` and `"side":"AWAY"`, once each in both `dlie2` samples), compared exactly. Any other marker, or None, raises `SourceFormatError` naming the position (never the marker). A blank name for the chosen side raises `ValueError` (a caller error); the name of the other side is not judged. A test counts the goals of the finished sample by team (Atl. Madrid 5, Betis 6, the score of the page title) using the Flashscore names of the A07 fixtures entry (`AE` and `AF`).

### Real output of checks

- `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run ruff format .`, `uv run mypy .`, `uv run pytest`, `uv run python -m fanfeed.tools.samples check`: all NOT run (no uv-managed Python 3.13, no packages, no internet).
- `ruff format` was NOT run, so I wrote every line the way ruff formats it and checked it with crude scripts: no line is longer than 100 characters (`awk`); no trailing spaces; no unused import (an `ast` script); `python -m py_compile` passes on all six files; a script that looks for a bracketed block without a magic trailing comma that would fit on one line (which ruff would join) found none. This does NOT prove `ruff format --check` passes: if it fails, `uv run ruff format .` fixes it.
- mypy: NOT run. The new files are written for `strict` (every function typed, no `Any` in the source files, `Final` constants). NOT proven.
- Tests in a scratch runner OUTSIDE the project (`/tmp`, 60 lines: a stand-in for `skip`, `raises`, `param` and `parametrize`, and empty stand-ins for pydantic and the other missing libraries): `139 passed, 0 failed, 0 skipped` for the three new files. The earlier `test_flashscore_incidents_reader.py` gave `43 passed` and `test_flashscore_status_mapping.py` gave `32 passed` there. This is not the real pytest; the owner's run decides (expected for the three new files: 139 passed, 0 skipped, when the samples are present).
- Mutation checks in the scratch runner (the original file restored after each, checked): table colour yellow to red (2 tests failed), penalty row mapped as regular (4), lookup trimming the text (3), minute pattern made loose (10), added time plus one (8), `match` instead of `fullmatch` (3), away name returned for HOME (6), case-insensitive side (1), marker echoed in the error (13). Every mutation was caught.
- Samples: unchanged (checksums above, 28 of 28 identical). Service start and `/health` 200: NOT run (fastapi is not installed).

### What was NOT verified

Everything marked NOT run (ruff, ruff format, mypy, the real pytest, the samples `check` command, the service and `/health`). Python 3.13 behavior. The incident names of own goals, red cards, second yellow cards, missed penalties and VAR cancellations (no sample). Whether a first-half added time, extra time or a shoot-out is written like `90+9'` (no sample). Whether the site ever writes a side other than `HOME` and `AWAY`. Whether a goal reason other than `Penalty` exists (the `reasons` of the other incident kinds, `Tripping`, `Holding`, `Roughing`, `Injury`, are free texts that are not mapped here). The meaning of `isHidden` (open since A13). Anything on the live site.

### Decisions and assumptions (PROPOSALS, not owner decisions)

- The assist is mapped as a role of a goal (`GOAL_ASSIST`), not as an event of its own, because the A06b record of a goal carries the assist name. Step 2 attaches it through `linkedIncidents`.
- Substitution In and Out are two roles of one substitution (`SUBSTITUTION_ON` and `SUBSTITUTION_OFF`); which of the two entries gives the minute is still open (A13 question 4).
- A penalty is a goal variant that the record cannot hold; it is kept only in the mapping result.
- A goal whose `reasons` are not exactly `[]` or `["Penalty"]` (or are missing) is reported as unrecognised, so that an unknown reason such as an own goal is never counted for the wrong team. Step 2 should skip and count it. This is stricter than strictly needed and can be relaxed when a sample shows the reasons.
- Exact text matching everywhere (the A07a convention): no trimming, no case change.
- The three pieces are separate modules, each with its own tests, so step 2 can use them without importing each other.
- `position` is a plain `int` (the reader's `RawIncidentEntry.position`).

### Open problems and risks

- All the A13 questions for step 2 are still open: which id is the event's `source_event_id` (the lineup incident id differs from the momentum id for the penalty goal), the minute of a substitution (In or Out entry; the 9 pairs of the finished sample agree), how to treat `isHidden`, and whether the live update (`dlieu`, `removedIncidents`) is read later.
- A finished match with a red card, an own goal, a second yellow and a missed penalty is still missing from the samples; until one exists, those incidents are skipped and counted, never mapped.
- `ruff format --check` and mypy have not been run on these files (see above).

**Questions that block step 2 (the parse function).** None block it if the proposals above are accepted. For your decision: (1) the id for `source_event_id` (see above); (2) In or Out entry for the minute of a substitution; (3) how to treat `isHidden`; (4) is skipping and counting an unrecognised incident, and a goal with unrecognised reasons, the behavior you want, or should step 2 raise the changed-format error?

## A13b step 2: parse_match_events and real-sample checks (build 26)

**Environment.** Code, ruff 0.17.6, mypy and pytest ran on Python 3.13.14. Package index reachable (`uv sync --locked` worked); the live sites were not accessed.

**What changed.** New `src/fanfeed/sources/flashscore/events_parser.py` (`parse_match_events`) and `tests/unit/test_flashscore_events_parser.py` (27 cases). This log. No earlier code, test, sample or setting changed. The roadmap A13b row still matches, so it was not edited.

### Sample checksums (SHA-256), before
```
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  tests/fixtures/flashscore/_notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  tests/fixtures/flashscore/fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  tests/fixtures/flashscore/fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  tests/fixtures/flashscore/fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  tests/fixtures/flashscore/fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  tests/fixtures/flashscore/lineups_finished_20261207-105333.json
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  tests/fixtures/flashscore/match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  tests/fixtures/flashscore/match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  tests/fixtures/flashscore/match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  tests/fixtures/flashscore/match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  tests/fixtures/flashscore/match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  tests/fixtures/flashscore/match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  tests/fixtures/flashscore/match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  tests/fixtures/flashscore/match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  tests/fixtures/flashscore/match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  tests/fixtures/flashscore/match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  tests/fixtures/flashscore/match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  tests/fixtures/flashscore/match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  tests/fixtures/flashscore/match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  tests/fixtures/flashscore/match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  tests/fixtures/flashscore/match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  tests/fixtures/flashscore/match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  tests/fixtures/flashscore/match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  tests/fixtures/flashscore/match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  tests/fixtures/flashscore/match_detail_live_20261129-164557.txt
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  tests/fixtures/flashscore/.gitkeep
```

After (`diff` is empty, 28 of 28 identical):
```
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  tests/fixtures/flashscore/_notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  tests/fixtures/flashscore/fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  tests/fixtures/flashscore/fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  tests/fixtures/flashscore/fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  tests/fixtures/flashscore/fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  tests/fixtures/flashscore/lineups_finished_20261207-105333.json
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  tests/fixtures/flashscore/match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  tests/fixtures/flashscore/match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  tests/fixtures/flashscore/match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  tests/fixtures/flashscore/match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  tests/fixtures/flashscore/match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  tests/fixtures/flashscore/match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  tests/fixtures/flashscore/match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  tests/fixtures/flashscore/match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  tests/fixtures/flashscore/match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  tests/fixtures/flashscore/match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  tests/fixtures/flashscore/match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  tests/fixtures/flashscore/match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  tests/fixtures/flashscore/match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  tests/fixtures/flashscore/match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  tests/fixtures/flashscore/match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  tests/fixtures/flashscore/match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  tests/fixtures/flashscore/match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  tests/fixtures/flashscore/match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  tests/fixtures/flashscore/match_detail_live_20261129-164557.txt
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  tests/fixtures/flashscore/.gitkeep
```

### Hand-checked events (`eventParticipants[i].lineup.players[j].incidents[k]`)
| Event | Read at |
|---|---|
| goal 6' Pubill M., assist Lee Kang-In (first) | 0,2,0 and 0,10,0 |
| penalty goal 81' Grimaldo A., no assist | 0,13,1 |
| yellow 78' Bartra M. | 1,2,0 |
| yellow 90+5' Ceballos D. | 1,16,2 |
| substitution 73' Grimaldo A. for Martinez D. | 0,13,0 and 0,4,0 |
| substitution 87' Ortiz A. for Simeone G. | 0,22,0 and 0,5,2 |
| goal 90+9' Ezzalzouli A., assist Antony | 1,9,1 and 1,19,1 |
| goal 86' Parrott T., assist Ceballos D. (last) | 1,22,1 and 1,16,1 |
| live: yellow 12' Calafiori R. | 0,4,0 |

No own goal, red card or second yellow exists to check.

### Results
- Finished sample: 22 events (11 goals, 2 yellow cards, 9 substitutions), 0 skipped, no warnings. Live: 1 yellow card.
- Goals: Atl. Madrid 5, Betis 6, equal to the page title and the external hint.
- Source order holds. It is team then player order, so minutes DO decrease across players (expected exception). Within one player they never decrease.
- Largest incident answer (68,182 B): tracemalloc peak 357 KiB, 41 KiB held, about 1.2 to 1.6 ms per parse, process peak RSS 38 MiB. Not measured on the 512 MB host. The 1.1 MB statistics sample is not an incident answer and was not measured with this parser.

### Real output of checks
- `uv sync --locked`: ok. `ruff check`: All checks passed. `ruff format --check`: 280 files already formatted. `mypy`: no issues in 262 files.
- `pytest`: 3291 passed, 86 skipped, 39 errors. All errors are in `test_samples_{inspect,poll,request_and_check,save}.py`; the input zip lacks `tests/fixtures/tool_tests/HANDMADE_small.har` (`FileNotFoundError`). The same 39 errors happened before any change (3264 passed then). So the `&&` chain does NOT pass here.
- `samples check` (run separately): no rule violations. Service start and `/health`: 200.

### Decisions and assumptions (PROPOSALS)
- `match_id` is a third bound parameter: the record requires it and the body has none.
- Player name is `listName`. `source_event_id` is the lineup incident id; for a substitution, the `SubstitutionIn` id and minute (a differing Out minute only warns).
- `isHidden` is ignored.
- Raises: a goal without a `reasons` list, an unpaired substitution half, an assist with no goal, two assists, an assist on the other side.
- Skips and counts: unknown kind, unknown goal reasons, the assist of a skipped incident, non-incident markers.
- The team name check is exact. So swapped names raise on a real sample; the "swapped parameters" test uses made-up input without names.

### What was NOT verified
Live site behaviour; the `&&` chain end to end (see above); the 86 skipped tests; the 512 MB host; own goals, red cards, second yellows, missed penalties, VAR, extra time, first-half added time.

### Open problems
- The A06b records have no field for the raw incident kind text (or the penalty reason). The model was not changed.
- An answer with participants but no lineups still parses as an empty result (A13c).

## A13b summary
**Built.** Step 1: kind table, goal reason table, minute parsing, team side. Step 2: `parse_match_events` and real-sample tests.

| Raw kind | Becomes |
|---|---|
| `EventIncidentGoal` (reasons `[]` or `["Penalty"]`) | goal |
| `EventIncidentAssistance` | the goal's assist |
| `EventIncidentYellowCard` | yellow card |
| `EventIncidentSubstitutionIn` / `Out` | one substitution |

**Special cases.** Penalty: an ordinary goal record (observed). Own goals, second yellows, cancelled goals: unobserved, nothing mapped.

**UNVERIFIED.** Hash `dlie2` stability and plain-client access; names of unobserved incidents; `isHidden`; the marker rule; other minute forms; unpublished lineups.

**Open questions for A13c.** (1) Is an answer without lineups an error? (2) Should the record gain a raw kind field? (3) In live data, should an unpaired substitution or assist raise, or skip? (4) Can you capture a match with a red card, own goal, second yellow and missed penalty? Until then an unknown own goal would make the goal count lower than the score.

## A13c step 1: parser hardening (build 27)

**Environment.** Code, ruff 0.17.6, mypy and pytest ran on Python 3.13.14 (installed with `uv python install 3.13`). Package index reachable. The live sites were not accessed.

**What changed.**
- New `src/fanfeed/sources/flashscore/events_checks.py`: the two limits, the structure check, the warning text helpers.
- `src/fanfeed/sources/flashscore/events_parser.py`: hardened (rules below). The A13b mapping is unchanged: the 27 A13b tests pass without edit, and the real samples give the same 22 + 1 events.
- `src/fanfeed/sources/flashscore/incidents_reader.py`: ONE additive change, listed as asked: `RawIncidentMarker` and `RawIncidentEntries.markers` (default empty), so the parser can tell a harmless marker from a known incident that lost its data. `position`, `skipped_markers` and all reader tests are unchanged.
- New `tests/unit/test_flashscore_events_hardening.py` (165 cases). No earlier test was edited, weakened or deleted. No `ParseResult` change: the warning room (`warnings`) from A07b was enough. No dependency, setting, sample or other doc was touched.

### Sample checksums (SHA-256) of `tests/fixtures/flashscore/`, before
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  tests/fixtures/flashscore/.gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  tests/fixtures/flashscore/_notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  tests/fixtures/flashscore/fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  tests/fixtures/flashscore/fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  tests/fixtures/flashscore/fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  tests/fixtures/flashscore/fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  tests/fixtures/flashscore/lineups_finished_20261207-105333.json
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  tests/fixtures/flashscore/match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  tests/fixtures/flashscore/match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  tests/fixtures/flashscore/match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  tests/fixtures/flashscore/match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  tests/fixtures/flashscore/match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  tests/fixtures/flashscore/match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  tests/fixtures/flashscore/match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  tests/fixtures/flashscore/match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  tests/fixtures/flashscore/match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  tests/fixtures/flashscore/match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  tests/fixtures/flashscore/match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  tests/fixtures/flashscore/match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  tests/fixtures/flashscore/match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  tests/fixtures/flashscore/match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  tests/fixtures/flashscore/match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  tests/fixtures/flashscore/match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  tests/fixtures/flashscore/match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  tests/fixtures/flashscore/match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  tests/fixtures/flashscore/match_detail_live_20261129-164557.txt
```
After the work, ruff, the tests and the full check: the same list (`diff` empty, 28 of 28 lines identical, computed again with `sha256sum`). No sample differs.

### The parser rules (also in the parser docstring)
1. Empty body or HTTP 204: valid empty result (A06b: match detail). Whitespace only is the same.
2. Not the expected JSON: typed `SourceFormatError` (not JSON, not UTF-8, nested too deeply, not an object, no `data.findEventById.eventParticipants` list, or a top-level `errors` key; the `errors` key is a GraphQL habit and UNVERIFIED for Flashscore, no sample has it).
3. Structure (`check_participants`): no participant; a participant that is not an object, has no `lineup.players` list, has a side other than HOME or AWAY or a side twice; a player that is not an object or has no `incidents` list: all raise, naming positions. Exactly two participants is not demanded (the A13b made-up tests use one).
4. Markers: an item with a known kind but no `incident` object, or with an `incident` object but no readable kind, raises (names `item index`, which equals the entry position when there is no marker). Other non-incident items are counted as before.
5. Duplicates: same incident id twice: first kept, later dropped, one warning each, same form as the fixtures parser: `duplicate incident id '<id>': kept the entry at position <a>, dropped the entry at position <b>` (id cut at 30 characters). Applies across kinds (an id is an id). A dropped copy of a known kind is still checked (minute, side), so a broken copy raises. Entries without an id are never merged. Dropped copies are not added to `skipped`.
6. Unknown kinds and unknown goal reasons: skipped and counted, as in A13b.
7. Required parts (a known incident missing one raises, naming the position, never content): goal: id, minute, side, player name, `reasons` list; card: id, minute, side, player name; substitution in: id, minute, side, player name, holder id, `playerOutId`; substitution out: player name, minute, holder id, `playerInId`. The assist needs `linkedIncidents`, minute and player name. The id of an assist or of a substitution out is NOT required (A13b never used it), so such an incident without an id is kept.
8. Sanity: player on equals player off (same holder id, or the same name ignoring case): raises, naming both positions. Minute above `MAX_PLAUSIBLE_MINUTE` = 130: FLAGGED, event kept, warning `implausible minute at position <n>: above 130, the event was kept` (A06b has no minute threshold and no flag-or-error choice; the A07b kickoff precedent is warning, kept). More than `MAX_GOALS_PER_SIDE` = 25 goal events for one side: raises (the real maximum is 6).
9. Zero incidents in a well-formed answer (lineups present, all `incidents` lists empty): empty result. Tested with a real copy emptied by the test (MADE UP).

### The truncation finding, per sample kind
- Finished `dlie2` answer (`lineups_finished_20261207-105333.json`, 68,182 B) and in-play `dlie2` answer (`match_detail_live_20261129-164504.json`, 51,531 B): truncation CAN be detected from the format. Evidence: each file is one JSON object written on one line, with no trailing newline (the last byte is `}`). A proper prefix of a single JSON object is never valid JSON, so `json.loads` fails for every cut. The build 26 parser already did this; it is now proved by 16 cuts, not changed. No plausibility guard was added and no count was invented.
- Limit: this catches a cut body. A body that is complete JSON but has fewer events is caught only by rules 3, 4 and 7. Content-Length is not compared (not in the samples; fetcher territory).
- No other sample kind is read by the events parser.

### Measurements (this machine, not the 512 MB host)
- `lineups_finished_20261207-105333.json` (68,182 B, 22 events): 1.71 ms per parse (mean of 200), tracemalloc peak 357 KiB, 42 KiB held.
- `match_detail_live_20261129-164504.json` (51,531 B, 1 event): 1.22 ms, peak 250 KiB, 20 KiB held.
- Process peak RSS of the measuring script: 36.5 MiB (the interpreter and imports dominate).
- The test asserts less than 2 s per parse and less than 64 MiB peak: far above the measured values, so it cannot flake, far below 512 MB.

### Tests and mutations (165 cases, all offline; the socket is blocked in the module)
- Truncation: 16 cuts (2 samples x 8: 1 byte, 10, 25, 50, 75, 90, 99 %, full length minus 1). All raise `SourceFormatError`; the message never holds sample text.
- Missing part: 33 cases (28 on the finished copy: goal 7, card 5, substitution in 7, substitution out 5, assist 4; 5 on the live copy). Each removes one part from ONE incident and expects the typed error naming that position (or another incident of the same player, the partner half, or the participant for a side).
- Duplicates: 10 cases (each of the 5 kinds duplicated; a copy on another team; same id with two kinds; a broken later copy; ids removed from 19 incidents; an id-less copy that must not merge).
- Garbage: 80 cases (60 seeded random bodies, 19 fixed garbage bodies including `null`, `[]`, nested lists and objects, non-UTF-8, a 6,000 digit number, and the empty body, which follows the contract).
- Stale-query bodies (MADE UP, UNVERIFIED): 8. Structure: 9. Markers: 1 test (3 harmless markers counted, 2 broken ones raise). Sanity: 4 tests (made up). Zero incidents: 1. Size and memory: 1. Samples unchanged: 2.
- Mutation total (truncation, missing part, duplicates, garbage, stale, structure): 156.
- Checked against the build 26 parser: 27 of the new cases fail there (duplicates, structure, missing incident objects, sanity, stale `errors` key). The truncation and garbage cases already passed there.

### Real output of checks
```
uv sync --locked             -> Checked 37 packages
uv run ruff check .          -> All checks passed!
uv run ruff format --check . -> 282 files already formatted
uv run mypy .                -> Success: no issues found in 264 source files
uv run pytest                -> 3456 passed, 86 skipped, 39 errors
uv run python -m fanfeed.tools.samples check -> No rule violations.
```
The 39 pytest errors are the same as in build 26: `test_samples_{inspect,poll,request_and_check,save}.py` need `tests/fixtures/tool_tests/HANDMADE_small.har`, and the project zip does not carry `*.har` files (the owner's rule). In a clean unzip the `&&` chain therefore stops at pytest. On the owner's machine the file is already there (the zip is extracted over the project), so those tests are expected to pass: NOT verified here. 3291 earlier tests + 165 new = 3456 passed. Service start with `PORT=18080 uv run python -m fanfeed`: `/health` answered 200.

### What was NOT verified
Live site behaviour; the 512 MB host; the 39 HAR tests and the chained command end to end (see above); what Flashscore really answers to a stale `dlie2` hash (all stale bodies are MADE UP and UNVERIFIED); an unpublished lineup; own goals, red cards, second yellows, extra time, first-half added time (no samples); the `errors` key; HTTP 204 and content type through `fetch_and_parse` (step 2).

### Decisions and assumptions (PROPOSALS, not owner decisions)
- A participant with no `lineup.players` list raises instead of returning an empty result. Reason: with one team's lineup missing, that team's events would vanish silently (a half result). Trade-off: if Flashscore answers a match before the lineups are published in this form, polling it raises until they exist. UNVERIFIED either way.
- The empty body returns an empty result, as the A06b table says for match detail. The task's garbage list also named the empty body as "typed error"; rule 3 said to follow A06b exactly, so A06b won.
- Minute above 130 is a warning (record kept); more than 25 goals for a side is an error. Both limits are guesses and live in `events_checks.py`.
- Duplicate ids are compared as exact text across all kinds over the whole answer.

### Open problems
- The A06b records still have no raw kind or penalty field.
- Own goals, red cards and second yellows are unknown kinds: skipped and counted, so a goal count can be lower than the score (A13b open question 4 stands).
- The parser decodes the JSON twice (reader and structure check, as build 26 did for the names). Measured peak is 357 KiB, so left as it is.

## A13c step 1 summary
Truncation, duplicates, missing parts, structure, garbage and the stale-query shapes all end in the typed error or a flagged result. Next: step 2 (contract kit, adapter, registry entry).

## A13c step 2: contract kit, adapter, registry (build 27)

Ran code: yes. Ran ruff: yes (0.17.x from `uv.lock`). Internet: yes, but only for `uv sync`; nothing was fetched from Flashscore.

### What changed
- NEW `src/fanfeed/sources/flashscore/events_adapter.py`: `FlashscoreEventsAdapter`, the A06b match detail (events) capability on an injected `Fetcher`.
- EDITED `src/fanfeed/sources/default_adapters.py`: `register_default_adapters` also registers the events adapter, for `Capability.MATCH_DETAIL` only, on the registry's one Flashscore `ResilientFetcher`. The fixtures registration is untouched.
- EDITED (the one earlier-behavior change this step needs) `events_checks.py` and `events_parser.py`: `check_content_type`. A `content-type` header whose media type is not `application/json` (or `*+json`) raises `SourceFormatError` ("the content type is not JSON", header value never shown). A missing header, or one with no media type, is accepted (the fixtures parser's rule). It runs AFTER the empty-answer check, so an empty answer is still the valid empty result. Needed because the kit's rule 3 feeds a wrong content type and the parser used to return 22 records for it. Real samples are served as `application/json`: nothing else changed.
- EDITED `tests/unit/test_flashscore_registration.py`: 4 tests asserted that Flashscore had ONLY the fixtures capability. They now expect fixtures + match detail (assertions made more exact, none removed): the registry grew by design.
- NEW tests: `test_flashscore_events_contract_kit.py` (8), `test_flashscore_events_fetch_and_parse.py` (21), `test_flashscore_events_adapter.py` (30), `test_flashscore_events_registration.py` (11).
- Not touched: `tests/contract_kit/` (read only, `runner.py` unchanged), the real samples, pyproject.toml, docs/07, 08, 09, CLAUDE.md.

### The adapter
- Input: `fetch_events(match: SourceMatchRef, home_team_name, away_team_name)`. `match.match_id` is the Flashscore event id (the A07 fixture source match id, proved in A13). The two names are as Flashscore writes them in the answer ("Atl. Madrid", "Betis"). The names have a default of `None` only so the method fits the A06b protocol (`fetch_events(match)`); without both names it raises `ValueError` before any fetch (same pattern as the fixtures adapter's `league_key`).
- Request: URL from `build_incidents_url` (for the finished match: `https://26.ds.lsapp.eu/pq_graphql?_hash=dlie2&eventId=tUkaf7Sj&projectId=26`), headers from `FlashscoreIncidentsConfig.request_headers()` (6 headers; no cookie, no authorization), `expect="json"`. Then `fetch_and_parse` with `parse_match_events` bound to the id and names.
- Before any fetch: a reference of another source is a `ValueError`; an event id with a space or any non-alphanumeric character is `InvalidEventIdError`. A blank id never gets that far: `SourceMatchRef` itself refuses it (pydantic `ValueError`, "at least 1 character").
- Fetch errors and parse errors pass through unchanged. No state, no I/O, no URL or header written in the module (a test reads the module text).

### Contract kit result
- 5 rules x 2 real samples (finished `lineups_finished_20261207-105333.json`, in play `match_detail_live_20261129-164504.json`) = 10 checks, all passed.
- Rule 3, sub-case "empty body": CANNOT APPLY as the kit states it. The kit wants `SourceFormatError` for an empty 200 body; the A06b table makes an empty answer a valid empty result for match detail and A13c step 1 follows it. So the test runs the kit with a local copy of rule 3 in which only that sub-case is turned around (an empty body must give an empty result, never an error or a crash); "truncated JSON" and "wrong content type" are the kit's own and pass (the kit builds all three for these `.json` samples; a test records that). The kit itself is not changed. A test runs the STOCK kit and proves it fails on exactly that one sub-case and nothing else.
- Before the content-type check the stock kit also failed on "wrong content type"; that is why the check was added.

### HTTP 204, empty body, wrong content type (made-up responses, labeled)
Through `fetch_and_parse`: HTTP 204 (also with a stray body), and bodies `""`, spaces, newlines: valid empty result (0 records, 0 skipped, no warnings), even with a wrong content type header. A JSON body with `image/png`, `text/html` or `text/html; charset=utf-8`: exactly `SourceFormatError`, no header text in the message. `application/json` in any case, with parameters, a missing header, an empty header: accepted. 301, 403, 404, 429, 500, 503 never reach the parser (`SourceHttpStatusError`).

### Registry
After `build_registry` Flashscore has fixtures (the A07c adapter, unchanged) and match detail (the events adapter), both on the same fetcher; no other source or capability. Building twice gives two registries with the adapter once each; `register_default_adapters` twice, or a second events adapter, is `DuplicateAdapterError`, and nothing changes. The events adapter cannot be registered for fixtures.

### End to end with the real finished sample
`ReplayFetcher` serves `lineups_finished_20261207-105333.json`: the adapter's records, `skipped`, `warnings`, `body_sha256` and `fetched_at` (2026-12-07 10:53:33 UTC from the file name) equal calling the parser directly. Goals: Atl. Madrid 5, Betis 6, 11 in all. External hint: the owner said the finished match ended Atletico Madrid 5, Real Betis 6; the sample's own goal events agree. The in-play sample gives its 1 yellow card. The replay fetcher is asked for exactly the configured URL.

### Real output of checks
Sample checksums (SHA-256 of all 28 files in `tests/fixtures/flashscore`) before and after: `diff` empty, 28 of 28 identical.
```
uv sync --locked            Checked 37 packages
uv run ruff check .         All checks passed!
uv run ruff format --check .  287 files already formatted
uv run mypy .               Success: no issues found in 269 source files
uv run pytest               3526 passed, 86 skipped, 39 errors
uv run python -m fanfeed.tools.samples check   No rule violations. Missing items are only a report, not an error.
```
- The 86 skips are the integration tests (`TEST_DATABASE_URL` not set). The new tests skip only when a real sample is absent; none skipped here.
- The 39 errors are all in `test_samples_inspect`, `test_samples_poll`, `test_samples_request_and_check`, `test_samples_save`: the fixture `tests/fixtures/tool_tests/HANDMADE_small.har` is not in the zip (the owner's rule leaves out `*.har`). They errored for that reason only, and did before this step. On the owner's folder, where the file exists, they run.
- Service started (`python -m fanfeed`, port 8123) and `/health` answered 200.

### What was NOT verified
- Live behavior: nothing was fetched from Flashscore. The request headers, the `dlie2` hash and what the site answers to 204, an empty body or another content type are all UNVERIFIED; the made-up responses prove only the code.
- The 39 HAR-dependent tests (above) on this machine.
- The `Content-Type` Flashscore really sends for `pq_graphql`: UNVERIFIED. If it is something other than `application/json` or `*+json`, every live answer would raise `SourceFormatError` (the smoke test of step 3 will show it).
- The 512 MB host.

### Decisions and assumptions (PROPOSALS)
- Input is `SourceMatchRef` plus two names, to fit the A06b `MatchDetailProvider` registration check.
- Content type: JSON only, missing header accepted, empty answer judged first.
- Rule 3 handled with a local copy of the rule in the test, not by changing the kit or the parser's empty-body behavior.

### Open problems
- The kit's rule 3 and the A06b table disagree about an empty body for live state, match detail, lineups and ratings; every later parser will meet this. Left to the owner.
- Nothing calls the events adapter yet (A14).

## A13c step 2 summary
The events parser passes the contract kit (10 checks; one sub-case documented as not applicable), the adapter is built and registered for match detail, and the real finished sample gives 5 and 6 goals end to end. Next: step 3 (smoke test, decision, open items, roadmap).

## A13c step 3: smoke test and docs (build 27)

**Environment.** I could run code. I could run ruff 0.16.9 (the lockfile pins 0.17.6, so the owner's run is the final word on formatting). I had NO internet: `uv sync --locked` failed with a DNS error, so selectolax, curl_cffi, structlog, psycopg, fastapi and pytest-asyncio were not installed. The full check line (rule 4), the full `uv run mypy .`, the full `uv run pytest`, and the service start with `/health` were therefore NOT run. What I did run, and how, is under "Real output of checks". The live sites were not accessed.

### What changed
- NEW `tests/integration/test_flashscore_detail_smoke.py`: the opt-in smoke test `test_flashscore_match_detail_real_world_smoke`. Skipped with a clear reason unless `FANFEED_SMOKE_FLASHSCORE_DETAIL` is exactly `1`. It builds the real `CurlFetcher` inside a `ResilientFetcher` (one attempt, no retry), asks `FlashscoreEventsAdapter` for the events of the finished sample match ONCE, and asserts (1) more than zero events and (2) the goal events per team equal what the parser gives on the saved finished sample (`lineups_finished_20261207-105333.json`, replayed offline). The event id is read from the `_notes.md` entry of that sample and the team names from the saved answer (`Atl. Madrid`, `Betis`); no URL or header is written in the file. Overrides: `FANFEED_SMOKE_DETAIL_EVENT_ID`, `FANFEED_SMOKE_DETAIL_HOME`, `FANFEED_SMOKE_DETAIL_AWAY` (empty means default). With another event id the saved sample cannot be compared, so only the first check applies and the report says so. It prints only counts and the first three events (minute, kind, player), never raw data. The name holds `detail`, so `-k detail` selects it.
- NEW `tests/unit/test_flashscore_detail_smoke_guard.py` (48 offline tests): skipped for every value except exactly 1 (11 values, as the file mark and as a real child pytest run for 3 of them: "1 skipped", nothing passed or failed); the file imports no network library (checked with `ast`), builds nothing at import, holds no URL-like text, no credential word, reads only its four variables and uses `os.environ` once; import and collection make no network attempt (also with the switch set to 1, collection only); the default match comes from `_notes.md` and the saved answer (the configured builder gives back the exact notes URL); the overrides; one request, no retry, typed error text without body text; the report (`events: 22`, goals home 5 away 6, three event lines, no raw fragments); the two checks fail with clear reasons; the real finished answer still has its recorded SHA-256. Plain functions with their own event loop, so they do not depend on the pytest-asyncio mode.
- EDITED `tests/integration/conftest.py`: `SMOKE_TEST_FILES` gained `test_flashscore_detail_smoke.py`. Without it the database skip of that conftest would hide the new test behind the wrong reason. Test setup only; a guard test covers it. The earlier guard test of that conftest is unchanged.
- No change to the parser, adapter, registry, pyproject.toml, any sample tool or any real sample. No new dependency. No file under `tests/fixtures/flashscore`, `rubiscore` or `scores365`. No bug found.

### Docs edits (each one)
- `docs/08_DECISIONS_LOG.md`: added D40 (Flashscore is the source for match events), D41 (the parser rules, ten rules in one row: nine from "A13c step 1" and the content type rule from step 2), D42 (the query hash lives in one place, failure ends in a typed error, the smoke test is the early warning). D1 to D39 untouched (a diff of the old and new file shows no removed line). D40 to D42 are PROPOSALS, marked as not yet confirmed by the owner.
- `docs/09_OPEN_ITEMS.md`: REMOVED: nothing. I checked all 13 old items: none is answered by A13 to A13c (the samples from all three sources are still not all there; the builder's internet and code access is still open; the Render CPU question was measured only on this machine, not on the host). ADDED 8: the hash stability and headers (UNVERIFIED); the real content type (UNVERIFIED); the unobserved incident kinds (own goal, red card, second yellow, missed penalty, VAR, extra time, first-half added time); the unpublished lineup case (UNVERIFIED); the empty body conflict between kit rule 3 and the A06b table (owner decision); the two guessed limits and the `errors` key rule; the missing raw kind or penalty field; the team names A14 must pass.
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: no change needed. The A13, A13b and A13c rows already match what was built (A13c: parser hardening, contract kit, adapter, registry, smoke test; "done when" holds, the smoke test returning events is the owner's run).
- `docs/BUILD_LOG.md`: this section, "A13c summary", and the new owner steps. No other foundation file and not CLAUDE.md.

### Sample checksums (SHA-256) of `tests/fixtures/flashscore/`
Before (computed from the input zip, 28 files with `.gitkeep`):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  _notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  lineups_finished_20261207-105333.json
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  match_detail_live_20261129-164557.txt
```
After (computed from the output folder):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  _notes.md
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  lineups_finished_20261207-105333.json
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  match_detail_live_20261129-164557.txt
```
`diff` of the two lists is empty: 28 of 28 identical. No sample differs.

### Real output of checks
Run here (Python 3.13.18, ruff 0.16.9, no internet):
```
uv sync --locked             FAILED: failed to lookup address information (no internet). NOT run.
ruff check .                 All checks passed!
ruff format --check .        289 files already formatted   (287 before + 2 new)
```
`ruff format` was run after every code change (it reformatted one of my new files; the second pass changed nothing).
The next lines were run with local STAND-IN modules for the packages that could not be installed (a permissive fake of structlog, psycopg, psycopg_pool, fastapi, selectolax, tenacity and curl_cffi, kept outside the project and NOT in the zip). This is NOT the real check: with stand-ins, 557 tests fail and 39 error (everything that really needs selectolax, fastapi, pytest-asyncio or the `.har` file). To prove my change caused none of them I ran the same command on the unchanged input zip:
```
input zip, stand-ins:   557 failed, 2948 passed, 107 skipped, 39 errors
this build, stand-ins:  557 failed, 2996 passed, 108 skipped, 39 errors
```
The two lists of failed and errored tests are identical (diff empty). The difference is +48 passed (the new guard tests) and +1 skipped (the smoke test, skipped with its reason: "FANFEED_SMOKE_FLASHSCORE_DETAIL is not set to 1 ..."). The 48 new tests also passed on their own: `48 passed`. `python -m fanfeed.tools.samples check`: No rule violations. NOT run: `uv run mypy .` (only the two new files were checked, with no error of their own; the other errors were the missing packages), the full `uv run pytest` with the real packages, the service start and `/health`. On the owner's machine the expected counts are the build 27 step 2 numbers plus 48 passed and 1 skipped (3526 + 48 passed, 86 + 1 skipped, and the 39 HAR tests passing there): that is an expectation, NOT verified.

### What was NOT verified
- The smoke test itself (it needs the live site and the owner's machine). The owner runs it (see "Owner steps").
- The full check line, mypy for the whole project, and the service start with real packages (no internet here).
- The format check with ruff 0.17.6 (I had 0.16.9).
- Everything the A13c summary lists as UNVERIFIED.

### Decisions and assumptions (PROPOSALS)
- The saved-sample comparison is made only for the default event id; a different match has no saved answer.
- The report prints the saved sample's goal counts too, so the owner's pasted output shows both sides.
- The smoke test has its own policy (one attempt) like the fixtures smoke test; it does not import from that file.
- The smoke test file name is added to the integration conftest's list; no other file of that list changed.

### Open problems
- If Flashscore sends another content type, or the hash is stale, the owner's run will fail with a typed error (`SourceFormatError` or a fetch error) naming it: that is the intended early warning, not a bug.
- The 39 `.har` tests cannot run from the project zip alone (the owner's rule leaves `*.har` out). They run in the owner's folder.

## A13c summary

**What A13c built.**
- Step 1 (parser hardening): `events_checks.py` and a hardened `events_parser.py` (rules below), one additive change to the raw incident reader (`markers`), 165 offline tests.
- Step 2: the contract kit run, `events_adapter.py` (`FlashscoreEventsAdapter`, match detail capability), its registry entry, the JSON content type check, 70 offline tests.
- Step 3: the opt-in smoke test (`-k detail`), its 48 guard tests, D40 to D42, 8 open items, this summary.

**The parser rules (D41).** (1) Empty body or 204: valid empty result. (2) Not the expected JSON, or an `errors` key: `SourceFormatError`. (3) Malformed participants, players, `incidents` lists or sides: raise. (4) A known kind with no `incident` object, or the reverse: raise. (5) Duplicate incident ids: first kept, one warning per dropped copy. (6) Unknown kinds and goal reasons: skipped and counted. (7) A known incident missing a required part: raise, naming the position. (8) Player on equals player off: raise; minute above 130: warning, kept; more than 25 goals for a side: raise. (9) No incidents in a well-formed answer: empty result. (10) A non-JSON content type: raise; missing header accepted.

**The truncation finding.** The finished and in-play answers are one JSON object on one line with no trailing newline. A cut of one JSON object never parses, so truncation is detected from the format (proved with 16 cuts). It cannot catch a complete JSON with fewer events: rules 3, 4 and 7 do. Content-Length is not compared.

**The measurements (this machine, not the 512 MB host).** Finished answer (68,182 B, 22 events): 1.71 ms per parse, tracemalloc peak 357 KiB. In-play answer (51,531 B, 1 event): 1.22 ms, 250 KiB. Process peak RSS 36.5 MiB. The test limits (2 s, 64 MiB) are far above these and far below 512 MB.

**The contract kit result.** 5 rules x 2 real samples = 10 checks, all passed. Rule 3, "empty body", cannot apply as the kit states it: the kit wants an error, the A06b table makes it a valid empty result. A local copy of the rule turns only that sub-case around; the stock kit is unchanged and a test proves it fails on exactly that sub-case. End to end with the real finished sample: Atl. Madrid 5 goals, Betis 6 (the owner's external hint said Atletico Madrid 5, Real Betis 6; the sample agrees).

**Everything still UNVERIFIED.**
- Live behaviour of everything: the smoke test is the first real request; the six request headers; whether a plain client works; how long the hash `dlie2` stays valid; the content type of the real answer.
- Own goals, red cards, second yellows, missed penalties, VAR or cancelled goals, extra time, first-half added time (no samples): skipped and counted, so a goal count can be lower than the score.
- The unpublished lineup case (the parser raises), the `errors` key, the meaning of `isHidden` (ignored), the limits 130 and 25 (guesses).
- The 512 MB host, ruff 0.17.6 on this build's new files, the full check on this build, the 39 HAR tests here.

**Open questions for A14.**
1. Which team names does A14 pass to the adapter, and where do they come from (the fixture record's names may differ from the incidents answer's names, which the parser checks exactly)?
2. A14 dedupe: is the lineup incident id (`source_event_id`) the dedupe base? A penalty goal's id differs from the momentum answer's id.
3. Does A14 want a raw incident kind or a penalty field on the event records (not there today)?
4. How should A14 treat an unpublished lineup (the parser raises) and an empty body (A06b says valid empty result, kit rule 3 says error)?
5. Voided goals and corrections: no sample shows one. Can the owner capture a finished match with a red card, an own goal, a second yellow, a missed penalty and a disallowed goal?
6. Should live polling use the full answer only (`dlie2`) or also the delta (`dlieu`, with `removedIncidents`)?

## Build 28, prompt A15 step 1 of 2: Rubiscore ratings, sample study and request configuration (build_28)

**Environment of this build.** I could run code. I could run ruff 0.17.6 (the lockfile version) and `uv sync --locked` worked, so the full check ran. The package registry was reachable ( worked); no other site was tried. No live Rubiscore request was made: only the real samples were read.

**STOP: `fixtures_all.zip` was NOT in the inputs of this build.** Only the prompt and `build_27_2.zip` arrived. The build 27 zip holds 8 files in `tests/fixtures/rubiscore/` and none of the polling files (`match_detail_poll_*`, `live_list_poll_*`, `_poll_*.jsonl`). So everything below that needs the polls is NOT done and is marked BLOCKED: the early, middle and last poll comparison, the observed rating minimum and maximum over the polls, and the full time behaviour. Nothing was invented to fill the gap. The owner must send `fixtures_all.zip` (see "Questions" in the report and "Owner steps for next build"). `build_28.zip` therefore holds the samples that build 27 had, NOT the polling files.

**What changed.**
- New: `src/fanfeed/sources/rubiscore/match_config.py` (typed immutable configuration, two pure URL builders, no I/O).
- New: `tests/unit/test_rubiscore_match_config.py` and `tests/unit/test_rubiscore_samples_unchanged.py`.
- Edited: `tests/unit/conftest.py` gained a session guard, `rubiscore_sample_guard`, that hashes EVERY file in `tests/fixtures/rubiscore` (polling files and `_notes.md` included) before and after the session. Earlier guards are unchanged.
- Not changed: any pyproject.toml or ruff setting, any dependency, `RATING_RANGE`, any foundation doc, `CLAUDE.md`, `tests/contract_kit/runner.py`, the sample tools, any A02 to A13c behavior. No sample was added, edited or renamed.

### Sample checksums (SHA-256)

`fixtures_all.zip` was absent, so nothing was extracted. Before and after: 47 files in `tests/fixtures/` (flashscore 28, rubiscore 8, scores365 9, tool_tests 1, plus the flashscore.zip file), 0 added, 0 changed, 0 pre-existing sample differs (`diff` of the two sorted checksum lists is empty). Full checksums of `tests/fixtures/rubiscore/` (identical before and after):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
5745d23841e79bf6b846e0533bde355ea55015fef1546482836bd9866c7eed1c  _notes.md
81bbd7240009f7ce67962146ca391794eee6208fba14f4a4d125361c4338561b  fixtures_na_20261129-092201.json
4b2f97362712a077d5d7bb75a9a39fa78798dbc2b8ffa8cdf8e093a9864d4195  live_list_na_20261129-092138.json
8b5bf81a6f19753370959a336e67a086b9858d390c2354026380125031d87d43  live_list_na_20261129-092200.html
6f823f282a2dd55e1ab57d15b05f55ef2af23284434f8d053616dd9fa99f2d60  live_list_na_20261129-164103.json
ac0e5999cff4dcd76f369f0a0cf9e2fa683a3c035c86b5247c656c4bbb9ce813  match_detail_live_20261129-164002.txt
b77fa289fb06be65fb7f10094b045a0d231434f2ac147c35ce95c35029d9d7cf  match_detail_live_20261129-164103.json
```

## What the Rubiscore samples show

All entries "observed in samples" unless marked. The labels in the file names were assigned by guess; the corrected labels are in this table only (no file was renamed). Times are UTC.

| Kind (file name) | Size | Request (from `_notes.md`) | What it holds, by content | Match | Useful for ratings |
|---|---|---|---|---|---|
| `live_list_na_20261129-092138.json` | 10,944 B | `GET /api/onair?locale=en-US&tz=Asia%2FCalcutta` | NOT a live list. One league block (English Premier League, `competitionId` 66): 30 matches, all `status: "pre"`, kickoffs 2026-11-29 12:00 to 2026-12-12 17:30. Entry: `time`, `status`, `home`/`away` (`code`, `name`, `score`, `id`, `countryCode`), `ts`, `eventId`, `internalId`, `customId`, `slug`, `hasOdds`, `indexable` | Arsenal v Manchester City is entry with `eventId` 10000167312 | No ratings. Identifiers only |
| `live_list_na_20261129-092200.html` | 371,448 B | `GET https://rubiscore.com/` | The Rubiscore homepage as HTML (title "Live Football Scores, Fixtures, Results & Standings"), 55 match links of the form `/football/match/{slug}-{customId}`. No `/api/` path, no `playerStats` | Contains `arsenal-manchester-city-laR` | No |
| `fixtures_na_20261129-092201.json` | 17,010 B | `GET /api/scheduled-events?date=2026-11-29&locale=en-US&page=1&limit=40&tz=Asia%2FCalcutta&_geo=IN&tzOffset=19800` | Fixtures of one day, page 1 of more (`hasNextPage: true`): 12 league groups, 40 matches, kickoffs 2026-11-28 19:30 to 2026-11-29 17:30, same entry shape as the on-air list | Arsenal v Manchester City, `status: "pre"` | No ratings. Identifiers only |
| `live_list_na_20261129-164103.json` | 18,765 B | `GET /api/live-events?locale=en-US` | A light live scoreboard: 154 matches, all `status: "live"`, entries `id`, `status`, `statusDesc` ("1st half", "2nd half", missing for 11), `periodTs`, `ts`, `homeScore`, `awayScore`. No team names | Entry `id` 10000167312, "1st half", 0-0 | No ratings. Gives status and score only |
| `match_detail_live_20261129-164103.json` | 23,873 B | `GET /api/match/10000167312?locale=en-US`, 2026-11-29 16:41:03 | **The match data JSON** (`{"ok": true, "data": {"match", "tabs", "breadcrumb", "seo"}}`), one line. `data.match` has 49 keys: identity, teams, `events`, statistics, `lineups`, `playerStats`, `motm`, `highlights`, `h2h`, `recentForm` | Arsenal v Manchester City, status `live`, about 10 minutes in | **YES: the ratings source** (`data.match.playerStats`) |
| `match_detail_live_20261129-164002.txt` | 46,195 B | `GET /football/match/arsenal-manchester-city-laR?_rsc=vnK4PaYVN0qlWCna` with header `rsc: 1`, 2026-11-29 16:40:02 | NOT plain match data. A Next.js "RSC" flight payload (content type `text/x-component`, 24 lines). Line 20 (`13:["$","$L14",null,{"initialMatch":{...`) embeds the SAME match model as the JSON, with the same `playerStats`, plus page chrome (messages, SEO) | Same match, about 10 minutes in | Yes, as a second copy of the same data. Harder to read than the JSON |
| `match_detail_poll_*.json` with `_poll_match_detail_*.jsonl` manifests | **files ABSENT in this build** | `GET /api/match/10000167312?locale=en-US` repeated every 60 s | Per `_notes.md` only (NOT observed in samples here): run 20261129-165211, 75 polls 16:52:12 to 18:06:12; run 20261129-181937, 12 polls 18:19:38 to 18:30:37; total 87, all "ok" per the notes | Arsenal v Manchester City, second half to full time | Expected to be the key kind. BLOCKED |
| `live_list_poll_*.json` with `_poll_live_list_*.jsonl` manifests | **files ABSENT in this build** | `GET /api/onair?locale=en-US&tz=Asia%2FCalcutta` | Per `_notes.md` only: runs 20261129-141710 (1 poll), 141739 (2), 142214 (120, 14:22:14 to 16:21:14); 123 polls; note says "EPL 14:05 UTC block". Given the content of the same URL in the sample above, they may hold the same league block, UNVERIFIED | Another set of matches | Probably no. BLOCKED |
| `_notes.md` | 20,837 B | not a response | Sampler notes; the unlabeled entries and the TODO fields are still empty. "Headers that were needed" is empty for every entry | | Source of URLs and headers |

## A15 step 1: sample study and request configuration

### Where the ratings are (observed in samples)

- **Location.** `data.match.playerStats` (JSON) or `initialMatch.playerStats` (RSC text). A list of 40 objects, one per squad member (20 per team, sorted by `playerId` ascending). Keys: `playerId` (int), `teamId` (int), `rating` (number), `minutes` (int), and sometimes `passes` and `passesAccurate` (21 of 40 have `passes`, 20 of those have `passesAccurate`).
- **NOT in `lineups`.** Every `lineups.home|away.starting|subs[].rating` (40 of 40, in both files) is `null`. The `rating` there must not be used.
- **Two more places repeat one rating:** `data.match.motm` (`name`, `side`, `playerId`, `rating`, `award: "topRated"`) and `highlights.topRated` (`name`, `team` code, `rating`, `side`, `href`). Both repeat a `playerStats` value.
- **Team side.** `teamId` equals `home.teamId` (44, Arsenal) or `away.teamId` (66, Manchester City): 20 entries each.
- **Player identity in `playerStats`:** only `playerId` and `teamId`. No name, shirt number or position. Those are in `lineups` (`num`, `name`, `pos` one of G, D, M, F, `playerId`, `href`, `club`, `clubCode`, `age`, `captain` on starters, `nav` on some) which is a separate list.
- **Joining the two by `playerId` works for 31 of 40 and FAILS for 9.** 9 `playerStats` ids are not in the lineups (10000275432, 10000276700, 10000296867, 10000305755, 10000356694, 10000468760, 10000606219, 10000696603, 10000707204) and 9 lineup players are not in `playerStats` (Tzolis, Calafiori, Saliba, Hincapie Reyna for Arsenal; Ndiaye, Gvardiol, Khusanov, Vitor nunes, allan for Manchester City). The counts agree per side and per role (2 unmatched Arsenal starters and 2 rated unmatched Arsenal ids; 3 and 3 for City; 2 and 2 unused substitutes each side), but nothing in the payload says which is which. ONE alias is proven: in the RSC file `motm` is Abdukodir Khusanov with `playerId` 10000606219 and rating 6.95, while the lineup gives him 1646651; `highlights.topRated.href` is `/football/player/abdukodir-khusanov-nc9nuz`, a third form. So a player can have a numeric lineup id and a long `1000...` stats id. UNVERIFIED for the other 8: do NOT guess (A16 matching, and a question for the owner below).

### The rating value (observed in samples)

- JSON number. Non-zero values are floats with 1 or 2 decimals (trailing zeros are dropped: 6.3, 6.5, 6.9, 5.89, 6.01). The unrated value is the integer `0`.
- **Observed minimum and maximum over the real samples that exist (non-zero):** minimum 5.89 (JSON file), maximum 6.95 (RSC file). Per file: JSON 5.89 to 6.9, RSC 6.05 to 6.95.
- **How counted, independently of any parser:** `grep -o '"rating":[0-9][0-9.]*'` on each raw file, drop the `0` lines, `sort -n`, take the first and last. Each file gives 42 numeric tokens (40 `playerStats` + `motm` + `highlights.topRated`), of which 18 are `0` and 24 are non-zero (22 distinct players + the 2 repeats). `grep -c '"rating":null'` gives 40 (the lineups). A Python read of the JSON gave the same numbers.
- **The scale is NOT shown.** Both files are about 10 minutes into the match, so the range is narrow (5.89 to 6.95). The site text in the RSC messages says only "Ratings combine 130+ on-ball events with positional impact and game state — updated live every 60 seconds." (key `rubiMethodDescription`); it gives no scale. The domain `RATING_RANGE` (0.0 to 10.0) is NOT changed in this build and is still UNVERIFIED. The observed range over the polls (which cover full time) is BLOCKED. Note that `0` is below any observed real rating, so the domain lower bound 0.0 would let a "not rated" 0 through as a real rating: A15a must treat `0` as "no rating", not convert it.

### Players without a rating (observed in samples)

- In `playerStats`: `rating: 0` together with `minutes: 0` and no `passes` keys. 18 of 40 in each file, and all 18 are the substitutes (9 per team; 14 checked through the lineups, the other 4 by team and count only). All 22 starters have a non-zero rating and `minutes` > 0.
- In `lineups`: `rating: null` for everybody.
- A starter who is on the pitch but not yet rated: NOT observed (no sample). Whether such a player shows `0` or a missing entry is UNVERIFIED.

### Early, middle and last poll: BLOCKED (polls absent)

I could not do the comparison the prompt asks for. What the two snapshots I do have show (RSC 16:40:02 and JSON 16:41:03, about one minute apart, both about 10 minutes into the match): the same 40 ids; 22 rated in both; **18 of the 22 ratings differ**, by -0.80 to +0.71 (for example 135295: 6.41 to 6.46; 240440: 6.7 to 6.3; 428410: 6.79 to 6.09); `minutes` goes from 7 to 10; `motm` changes (Khusanov 6.95 to Madueke 6.9); `lineups`, statistics and `momentum` also differ. So ratings move strongly early in a match, but the early to full time behaviour is not shown.

### What else is in the same payload (observed, nothing built for it)

- Lineups: `lineups.home|away.starting` (11) and `subs` (9), `lineupsStatus: "confirmed"`, `formation` empty, managers, `absentees` (injured or doubtful players).
- Events: `events` list (here one goal: `side`, `min` 10, `eid` "1:goal:1-0", `type`, `player` empty, `score` "1–0").
- Score and clock: `home.goals`, `away.goals`, `status` and `eventLifecycle` ("live"), `kickoffTs`, `periodTs`. A `minute` key exists only in the RSC file and then as the string `"$undefined"` (RSC's marker for a missing value); `finishKind`, `suspendedMs`, `statusDesc`, `penalties` are the same.
- Statistics, momentum per minute, `possessionHalves`, `h2h`, `recentForm`, referee, venue, weather.
- The on-air, fixtures and live-events lists hold NO ratings and no lineups: they give identifiers, kickoff, status and score only.

### Oddities (observed in samples)

1. The JSON (16:41:03) shows score 0-0 but its `events` list a goal at minute 10 with score 1-0; the RSC file captured a minute earlier shows 1-0. The `live-events` list at 16:41:03 shows 0-0 too. So `goals` can lag `events` or the reverse.
2. In the RSC file `playerStats.minutes` is 7 while the goal event is at minute 10.
3. `time` in the lists (e.g. "16:30") equals the UTC time of `ts` although the requests carried `tz=Asia/Calcutta` (UTC+05:30). UNVERIFIED what `tz` does.
4. The on-air endpoint returned an upcoming-matches league block, not live matches.

### Identifiers per match (for A16 and A18; nothing is linked here)

| Source (sample) | Fields |
|---|---|
| on-air and fixtures lists (`/api/onair`, `/api/scheduled-events`) | `eventId` (int, 10000167312; all 214 ids in the three lists are 11 digits starting 10000, but the rule is not proven), `internalId` (always equal to `eventId`), `customId` ("laR", mixed case, 2 to 4 letters in the samples), `slug` ("arsenal-manchester-city", home then away), `ts` (epoch seconds, UTC), `time` ("16:30", the UTC clock time, see oddity 3), `status` ("pre"), `home`/`away`: `id` (team id, 44 and 66), `name`, `code` (4 letters, "ARSE", "MANC", but "LIVE" for Liverpool FC), `score`, `countryCode`; league: `competitionId` 66, `leagueId` "premier-league-66" (on-air) or `leagueId` int, `leagueSlug` (fixtures) |
| live-events list | `id` (= `eventId`), `ts`, `periodTs`, `statusDesc`, `homeScore`, `awayScore`; no names |
| match data | `eventId`, `internalId`, `slug`, `shortcode` (= `customId`), `date` ("Sun, 29 Nov 2026"), `kickoff` ("16:30"), `kickoffTs` (1795969800 = 2026-11-29 16:30:00 UTC), `home`/`away`: `teamId`, `name`, `code`, `slug`, `href` |
| match page URL | `/football/match/{slug}-{customId}` |

### The request configuration

- **URL:** `https://rubiscore.com/api/match/{match_id}?locale=en-US`, `match_id` = `eventId`. The built URL for 10000167312 equals the URL in `_notes.md` for the live JSON sample and the URL of both polling runs (a test reads `_notes.md` itself).
- **Headers (4, all observed in every match data request):** `accept: */*`, `cache-control: no-cache`, `pragma: no-cache`, `priority: u=1, i`. Referer is built per match by `build_match_page_url(slug, short_code)` (`https://rubiscore.com/football/match/arsenal-manchester-city-laR`, equal to the notes' referer) and added with `request_headers(referer=...)`. Left out: `accept-language` (the owner's browser setting, `en-GB,en-US;q=0.9,en;q=0.8,hi;q=0.7` in these samples; `locale=en-US` already fixes the language), and everything A06 drops (accept-encoding, user-agent, sec-*).
- **Not copied:** `_rsc=vnK4PaYVN0qlWCna` and the `rsc`, `next-router-state-tree`, `next-url` headers of the page request. The `_rsc` value looks like a build or session token. Not needed, because the JSON endpoint holds the same data (question 3 below).
- **UNVERIFIED (also in code comments):** whether any header is needed (the polls used six headers plus browser impersonation and got 87 "ok" answers per the notes; no plainer request was tried); whether `internalId` works as well as `eventId`; the rate limits and terms (`_notes.md` terms field is empty); how long this endpoint stays as it is.

### Real output of the checks

See "Real output of the full check" below.

### What was NOT verified

- Everything about the polls: early, middle and last behaviour, full time, the rating range at full time, any change of the status or score fields (files absent).
- The rating scale. The domain range constant was not touched.
- Any live behaviour: no request was made.
- How the 9 unmatched ids map to players (one alias proven).
- Whether a starter on the pitch can be unrated.
- Whether the site needs any header, or the referer.

### Decisions and assumptions

1. Match id is a digits-only string (the samples' ids are plain integers); the length is not enforced.
2. `eventId` is the match id; `internalId` is equal in all samples but not used.
3. The referer builder is part of the configuration because all three match data requests in the notes show a match-specific referer; it is optional (`request_headers()` works without it).
4. Accept-language left out like in the Flashscore configuration.
5. The Rubiscore guard hashes every file in the folder (not only some patterns), so polling files are covered once they are present; one guard test skips with a reason until they are.

### Open problems

- Polling files missing (see top).
- The id mismatch in `playerStats` versus `lineups` (A16 and A15a).
- The `0` rating and the domain lower bound.

## Real output of the full check

Full check line (rule 4), run in this build:
```
uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest && uv run python -m fanfeed.tools.samples check
```
- `uv sync --locked`: OK (37 packages checked).
- `uv run ruff check .`: All checks passed!
- `uv run ruff format --check .`: 292 files already formatted.
- `uv run mypy .`: Success: no issues found in 274 source files.
- `uv run pytest`: **3601 passed, 88 skipped, 39 errors.** All 39 errors are the same `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har`. That made-up file is in git (`.gitignore` allows `HANDMADE_*.har`) but is NOT in the build 27 zip (the zip rule leaves out `*.har`), so the 39 HAR-based sample tool tests cannot run in this workspace. It is not caused by A15 (no file of those tests was touched). Same note as build 25 ("the 39 HAR tests"). On the owner's machine the file exists, so the line should show 0 errors. The 88 skips: 1 is the new polling-files guard test (reason above), 1 is the old smoke test needing `FANFEED_SMOKE_REQUEST_FILE`, 2 are Flashscore smoke tests, 84 need `TEST_DATABASE_URL` (a real PostgreSQL).
- New tests alone: 27 passed, 1 skipped (`tests/unit/test_rubiscore_match_config.py`, `tests/unit/test_rubiscore_samples_unchanged.py`).
- `uv run python -m fanfeed.tools.samples check`: "No rule violations." (it lists the 2 unlabeled samples of the other sources as TODO only).
- Service start: `python -m fanfeed` started and `GET /health` answered `200` (`{"status":"ok","environment":"local",...,"database":{"status":"not_configured"}}`).
- Sample checksums before and after: identical (see above).

## A15 step 1 summary

The ratings are in `data.match.playerStats` of `GET /api/match/{eventId}?locale=en-US` (also embedded in the page's RSC payload), not in the lineups' `rating` (always null). Unrated players show `rating: 0` with `minutes: 0`. Observed range of the two snapshots: 5.89 to 6.95, scale not shown. Ratings move a lot minute to minute (18 of 22 changed in one minute). 9 of 40 `playerStats` ids are not lineup ids. The poll comparison is BLOCKED: `fixtures_all.zip` was not provided.

## A15 step 2: raw ratings reader and roadmap (build 28)

**Environment of this build.** I could run code. I could run ruff (the lockfile version; `uv sync --locked` worked) and mypy, so the full check ran. The package registry was reachable (`uv sync` downloaded packages); no other site was tried and no live Rubiscore request was made: only the real samples were read.

**STOP, again: the polling files were NOT in the inputs.** The prompt says the zip holds "ALL the real samples, including the polling files". It does not. `build_28.zip` holds 8 files in `tests/fixtures/rubiscore/` (`.gitkeep`, `_notes.md` and 6 samples) and no `match_detail_poll_*.json`, `live_list_poll_*.json` or `_poll_*.jsonl`. `_notes.md` lists them (87 match data polls in two runs, 123 live list polls), but they are not in the project. So everything that needs the real polls is NOT done and is marked BLOCKED (never invented): the reader on an early, a middle and the last poll; the per-poll count check on the real polls; the time and memory of parsing the real polls; a substitute with a rating (no real sample shows one); the observed rating range at full time. The poll tests are written, proven on a MADE UP folder, and skip with a reason here. The `build_28.zip` of this step holds the same samples as the input (no polling files, none added, none lost). If the owner's own project folder has the polling files, extracting the zip over it leaves them in place and the poll tests will then run for the first time on the owner's machine (see "Owner steps").

**What changed.**
- New: `src/fanfeed/sources/rubiscore/match_answer.py`: the format helpers (decode the body, find `data.match`, whole-number and number readers, `MatchTeamIds` with `side_of`). Nothing about ratings, so a later lineups or events reader can use it.
- New: `src/fanfeed/sources/rubiscore/ratings_reader.py`: `RawRatingEntry`, `RawRatingEntries`, `read_raw_rating_entries(raw)`.
- New: `tests/unit/test_rubiscore_ratings_reader.py` (48 tests) and `tests/unit/test_rubiscore_ratings_polls.py` (7 tests, 3 skipped here).
- Edited: `docs/07_ROADMAP_AND_BUILD_PLAN.md` (A15 row rewritten; rows A15a and A15b added after it; A15a and A15b added to the Part A list of inserted steps, in the paragraph and in the heading; A16 now needs A15b; the "Sample needs" row for A15, A15a, A16 now says: the match data JSON of `/api/match/{id}`, live, at full time with a substitute with a rating, and before kickoff, and that the polling files must be in the project). `docs/BUILD_LOG.md` (this section, "A15 summary", owner steps).
- Not changed: any pyproject.toml or ruff setting, any dependency (no new runtime dependency), `RATING_RANGE`, any other foundation doc, `CLAUDE.md`, `tests/contract_kit/runner.py`, the sample tools, `tests/unit/conftest.py` (its Rubiscore guard already hashes every file), the A15 step 1 configuration, any A02 to A13c behavior, any sample. No registry entry, no adapter.

### Sample checksums (SHA-256)

Computed with `sha256sum` before any change and again at the end. Number of files in `tests/fixtures/rubiscore/`: **8 before, 8 after** (0 polling files, 0 added, 0 removed). Files in all of `tests/fixtures/`: 47 before, 47 after. **Result: no sample differs** (`diff` of the two sorted lists is empty, for `rubiscore/` and for the whole of `tests/fixtures/`). No polling file exists, so the full list below is the whole folder:
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
5745d23841e79bf6b846e0533bde355ea55015fef1546482836bd9866c7eed1c  _notes.md
81bbd7240009f7ce67962146ca391794eee6208fba14f4a4d125361c4338561b  fixtures_na_20261129-092201.json
4b2f97362712a077d5d7bb75a9a39fa78798dbc2b8ffa8cdf8e093a9864d4195  live_list_na_20261129-092138.json
8b5bf81a6f19753370959a336e67a086b9858d390c2354026380125031d87d43  live_list_na_20261129-092200.html
6f823f282a2dd55e1ab57d15b05f55ef2af23284434f8d053616dd9fa99f2d60  live_list_na_20261129-164103.json
ac0e5999cff4dcd76f369f0a0cf9e2fa683a3c035c86b5247c656c4bbb9ce813  match_detail_live_20261129-164002.txt
b77fa289fb06be65fb7f10094b045a0d231434f2ac147c35ce95c35029d9d7cf  match_detail_live_20261129-164103.json
```
These equal the list in "A15 step 1" above.

### The reader

`read_raw_rating_entries(raw: RawResponse) -> RawRatingEntries`. Input: the A06b raw response of `GET /api/match/{eventId}?locale=en-US`. Source chosen in step 1: `data.match.playerStats` of the JSON (the RSC payload holds the same list but is not JSON text and is NOT read). Pure: no I/O, no network, no clock, no logging. One `json.loads` of the body, no regex in the reader, no copy of the body; the entries are built and the decoded answer is dropped.

Output: `RawRatingEntries(entries: tuple[RawRatingEntry, ...], skipped_markers: int)`. Both classes are frozen dataclasses with slots.

| Field of `RawRatingEntry` | Where it sits in the sample | Status |
|---|---|---|
| `position` | the index of the entry in `playerStats`, 0, 1, 2... (markers not counted) | not a sample field: the place in the list |
| `team_side` | `home` or `away`: `playerStats[].teamId` compared with `data.match.home.teamId` and `data.match.away.teamId`. The words are the sample's own (`motm.side`, `events[].side`). None when the id is missing, equals neither side or both | observed in samples (the three ids); the rule is worked out here |
| `player_id` | `playerStats[].playerId`, whole number, always set | observed in samples (40 of 40) |
| `team_id` | `playerStats[].teamId`, whole number | observed in samples (40 of 40) |
| `rating` | `playerStats[].rating`: a float (22 entries) or the integer `0` (18 entries), kept as the file writes it (`6.9` stays 6.9, `0` stays the int 0) | observed in samples (40 of 40) |
| `minutes` | `playerStats[].minutes`, whole number (10 or 0) | observed in samples (40 of 40) |
| `passes` | `playerStats[].passes`, whole number | observed in samples (21 of 40); meaning UNVERIFIED, not used for ratings |
| `passes_accurate` | `playerStats[].passesAccurate`, whole number | observed in samples (20 of 40, always together with `passes`); meaning UNVERIFIED |

Fields I would like and the samples do not hold, NOT invented: a player name, a shirt number, a position and a starter or substitute flag in `playerStats` (they are only in `lineups`, joined by `playerId`, which fails for 9 of 40, see step 1); a rating scale; a "rated" flag; a timestamp of the rating. These are questions for A15a.

How markers are counted: an item of `playerStats` is an entry when it is an object with a whole-number `playerId` (a bool, a text or a float id does not count). Any other item is a skipped marker, counted and not read. UNVERIFIED: the real sample has 0 such items (0 skipped), so this rule is a guess; it is proven only on made up input.

When it raises: `SourceFormatError` through `changed_format` (source and a short safe description, never the body, no `__cause__` or `__context__`) only when the structure is not recognised at all: the body is not JSON text (or not UTF-8, or nested too deeply), the top level is not an object, there is no `data` object, no `data.match` object, or `data.match` has no `playerStats` list. `ok` is not looked at. An empty `playerStats` list gives an empty result. Real samples of other kinds (the RSC text, the home page HTML, the on-air, fixtures and live-events lists) all raise this error, which is tested. Single broken entries, truncation and partial results are A15b.

Anything odd in the samples, as seen by the reader: (1) `playerStats` is sorted by `playerId`, so the two teams are mixed (the first entry is an away player, the first 6 sides are away, home, home, home, home, away); (2) `rating` is the integer `0` for the 18 unrated players while rated values are floats, so a reader or test that converts to float would hide the difference; (3) `passes` can be present without `passesAccurate` (position 10), and a rated player can have neither (position 29); (4) the RSC copy parses as 40 entries by plain count but is not JSON, so the reader refuses it on purpose.

### Tests (offline)

- Entry count on the real browser-captured JSON: 40 by the reader, 40 by a fixed-pattern count of `{"playerId":N,"teamId":N,"rating":` in the raw bytes and 40 by counting `{` in the raw text of the `playerStats` list (no JSON decoding in either); 0 skipped. 20 per team id (44 and 66) by plain count; the raw text proves 44 is the object `"home":{"code":"ARSE"` and 66 is `"away":{"code":"MANC"`.
- Source order: each entry's raw text occurs once, offsets grow, positions are 0 to 39, ids ascend, sides start away, home, home, home, home, away.
- Ten players hand-checked in full (below). Each expected value was typed from the raw sample, and a second test proves from the raw bytes that the exact entry text (built from the expected values only) occurs once, sits at the expected index (that many entry starts come before it), is in the expected lineup group (`home starting`, `away subs`, ...) and has the expected team side. A mutation check was done by hand: rounding the rating, swapping the sides, turning `0` into None, sorting, not counting markers, converting the rating to float and putting body text in the error each made tests fail (7 of 7 caught); the reader was then restored byte for byte.
- Made up input (labelled MADE UP, built in the test): values stay exactly as given (7.25, 6.0 float, 0 int), a marker object and a text item are counted as 2 skipped, a team id that is neither side gives no side, missing keys are None (not 0), values of another type are None, ids of another type make markers, the same team id for both sides gives no side, empty list gives empty result.
- 14 made up unrecognised bodies (empty, not JSON, not UTF-8, nested 200,000 deep, list at the top, text at the top, error object, `data` a list, no `match`, `match` null, `match` a list, no `playerStats`, `playerStats` text, `playerStats` an object) raise the changed-format error; the message does not contain the secret text in the body, in `str`, `repr` or `args`, and there is no `__cause__` or `__context__`.
- No network: a fetcher that fails if called is never called, and `socket.socket`, `getaddrinfo` and `create_connection` are patched to fail; made up and real input.
- Polling files: see below.

### The ten hand-checked players

Read by hand from `match_detail_live_20261129-164103.json` (Arsenal v Manchester City, about 10 minutes in; home team id 44 Arsenal, away team id 66 Manchester City), position = index in `data.match.playerStats`. Role from `data.match.lineups` (the `starting` and `subs` lists).

| Position | playerId | Who (from lineups) | Side | Role | rating | minutes | passes | passesAccurate |
|---|---|---|---|---|---|---|---|---|
| 0 | 135295 | Jeremy Doku | away | starter | 6.46 | 10 | 1 | 1 |
| 2 | 201898 | Ben White | home | substitute, not played | 0 | 0 | none | none |
| 5 | 254579 | Phil Foden | away | substitute, not played | 0 | 0 | none | none |
| 10 | 468228 | Jurrien Timber | home | starter | 6.48 | 10 | 2 | none |
| 12 | 586156 | Marc Guehi | away | starter | 5.89 (the lowest of the file) | 10 | 3 | 2 |
| 17 | 691401 | Noni Madueke | home | starter | 6.9 (the highest of the file, equals `motm.rating`) | 10 | 3 | 3 |
| 19 | 774583 | David Raya | home | starter | 6.83 | 10 | 5 | 5 |
| 29 | 10000275432 | not in `lineups` (one of the 9 ids that do not join) | away | role UNVERIFIED | 6.01 | 10 | none | none |
| 38 | 10000759190 | Ayyoub Bouaddi | away | starter | 6.24 | 10 | 4 | 3 |
| 39 | 10000921471 | Floyd Samba | away | substitute, not played | 0 | 0 | none | none |

They cover: starters with a rating on both teams (6), unrated players on both teams (3 unused substitutes, shown as `rating` 0, `minutes` 0, no pass keys), the first and the last entry, and all three shapes of the optional keys. **A substitute WITH a rating is NOT covered: no real sample that exists shows one** (about 10 minutes in, no substitution yet, 22 rated = 22 starters, 18 unrated = 18 substitutes). That requirement of the prompt is BLOCKED until the polling files (second half to full time) are available. A test (`test_a_substitute_with_a_rating_is_not_in_the_real_samples`) says so in the results.

### Polling results

- **Real polls: BLOCKED (files absent).** Nothing was parsed. The 3 real-poll tests skip with the reason "the polling files (match_detail_poll_*.json) are not in tests/fixtures/rubiscore". Per-poll player count, any change of it, the early, middle and last poll comparison and the full time behaviour of `playerStats` are NOT known.
- What the tests check once the files exist: every file parses and none raises; per file, the entry count equals two plain raw-text counts; positions are 0, 1, 2...; every entry has a side; the count is the same in every poll unless the file is listed in `EXPLAINED_COUNT_CHANGES` (empty; a change makes the test fail with a message that says to report it); total time under 120 s and peak memory under 128 MiB (far above the numbers below, far below the 512 MB host).
- The same code was run on a MADE UP folder in the tests (stable counts pass; a count change is found unless explained; a poll that cannot be read fails; tracing is always stopped). It was also run by hand, outside the project, on a STAND-IN: the one real JSON sample copied 87 times into `/tmp` as `match_detail_poll_standin_NN.json` (87 is the poll count in `_notes.md`). This is NOT the real polls and says nothing about them.

### Time and memory (stand-in, NOT the real polls)

- One real answer (23,873 bytes): median 0.26 ms per parse (200 runs, max 0.49 ms, no tracemalloc); peak traced memory 135 KiB.
- 87 parses in a row (the stand-in): 3,480 entries, 22 ms without tracemalloc; with tracemalloc on (as the poll test measures, which slows it) 131 to 144 ms in 3 runs; peak traced memory 201 KiB each time (only one answer is alive at a time). Count 40 in all 87.
- The real polls' numbers still have to be recorded (BLOCKED). Run `uv run pytest tests/unit/test_rubiscore_ratings_polls.py -s` on a machine that has them: the test prints files, entries, markers, seconds, peak KiB and the distinct counts.

### Real output of the full check

Full check line (rule 4), run in this build:
```
uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest && uv run python -m fanfeed.tools.samples check
```
- `uv sync --locked`: OK ("Resolved 39 packages", "Checked 37 packages").
- `uv run ruff check .`: All checks passed!
- `uv run ruff format --check .`: 296 files already formatted. (`uv run ruff format .` was run after the last code change, and the files were never wrapped by hand.)
- `uv run mypy .`: Success: no issues found in 278 source files.
- `uv run pytest`: **3653 passed, 91 skipped, 39 errors.** All 39 errors are the same `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` (8 in `test_samples_inspect.py`, 1 in `test_samples_poll.py`, 8 in `test_samples_request_and_check.py`, 22 in `test_samples_save.py`). That made up file is in git but is NOT in the zip (the zip rule leaves out `*.har`), exactly as in build 28 step 1 and build 25. It is not caused by A15 (no file of those tests was touched). On the owner's machine the file exists, so the line should show 0 errors. Because of these errors, the `&&` chain stops at pytest in this workspace, so the last item was run on its own. Before this step: 3601 passed, 88 skipped, 39 errors; this step adds 52 passed and 3 skipped (the new tests). The 91 skips: 3 are the new real-poll tests (reason: the polling files are absent), 1 is the step 1 polling-files guard test, 1 is the old smoke test needing `FANFEED_SMOKE_REQUEST_FILE`, 2 are Flashscore smoke tests, 84 need `TEST_DATABASE_URL` (a real PostgreSQL).
- `uv run python -m fanfeed.tools.samples check`: "No rule violations. Missing items are only a report, not an error." (exit 0).
- Service start: `python -m fanfeed` started and `GET http://127.0.0.1:8000/health` answered `200` (`{"status":"ok","environment":"local",...,"database":{"status":"not_configured",...}}`).
- Sample checksums before and after: identical (8 files in `tests/fixtures/rubiscore/`, 47 in `tests/fixtures/`).

### What was NOT verified

- Everything that needs the polling files (see the STOP above): the reader on an early, middle and last poll, the per-poll count, the time and memory on the real polls, a substitute with a rating, the rating range and behaviour at full time.
- The rating scale and what `0` means (A15a). `RATING_RANGE` was not touched.
- The marker rule (no real marker exists), and what an answer for a match that has not started looks like (no sample: does `playerStats` exist? An answer without the key raises now).
- That `playerStats` always lists the full squad (40 in the one real sample).
- Anything live: no request was made.
- The 39 HAR-based sample tool tests ran as errors here (see the check output): the made up `HANDMADE_small.har` is not in the zip.

### Decisions and assumptions

1. The reader reads the JSON endpoint only. The RSC payload is refused (not JSON). This follows the step 1 request configuration.
2. Team side is the sample's own words `home` and `away` as text (None when unknown). Turning it into an enum or a domain value is A15a.
3. `team_side` is worked out from three ids because `playerStats` has no side. If both home and away ids are equal, or the entry's id is neither, the side is None: nothing is guessed.
4. An entry needs a whole-number `playerId`; everything else is optional and None when missing or of another type (as the Flashscore reader does). Distinguishing the two is A15b.
5. A missing `playerStats` list raises (the structure is not the one observed); an empty list does not. A15b may change the first once a pre-match sample exists.
6. `match_answer.py` repeats four tiny helpers of the Flashscore `pq_answer.py` instead of importing them, so one source does not depend on the other and no Flashscore code was touched.
7. The poll test fails on an unexplained count change instead of only printing it, because the prompt asks for changes to be explained or reported. It cannot be tuned here without the files; if it fails on the owner's machine the output says which files differ.

### Open problems

- The polling files must be put in the project (or sent) so that the poll tests and the full time facts can be done.
- The 9 `playerStats` ids that are not lineup ids (A15a and A16).
- `0` as "no rating" versus the domain rating range of 0 to 10 (A15a).

## A15 summary

**What A15 built.** Step 1: the Rubiscore sample study (`What the Rubiscore samples show`, the ratings source study) and the request configuration `src/fanfeed/sources/rubiscore/match_config.py` (match data URL, referer builder, four headers) with tests and a guard that hashes every Rubiscore sample. Step 2: the raw ratings reader (`match_answer.py`, `ratings_reader.py`) with 55 tests (52 pass, 3 skipped: the real-poll tests), the roadmap rewrite (A15 part 1, new A15a and A15b, A16 needs A15b) and this log. Not built, by plan: rating records and scale (A15a), hardening, contract kit, adapter, registry, smoke test (A15b), linking (A16, A18).

**What the samples showed (five lines).**
1. The ratings are in `data.match.playerStats` of `GET /api/match/{eventId}?locale=en-US` (40 entries, 20 per team, sorted by `playerId`), also embedded in the page's RSC payload; `lineups[].rating` is always null.
2. An entry has `playerId`, `teamId`, `rating`, `minutes` and sometimes `passes` and `passesAccurate`; there is no name, shirt number, position or side.
3. A player who has not played is `rating` 0 (integer) with `minutes` 0; all 18 are unused substitutes, all 22 starters are rated.
4. Ratings move a lot between two snapshots one minute apart (18 of 22 changed, by -0.80 to +0.71).
5. 9 of 40 `playerStats` ids are not lineup ids (one alias proven: Khusanov 10000606219 versus 1646651), so joining by id fails for them.

**Observed rating range.** Over the two real snapshots (about 10 minutes in): minimum 5.89, maximum 6.95 (JSON 5.89 to 6.9, RSC 6.05 to 6.95). The scale is NOT shown. The range over a whole match is BLOCKED (polls absent).

**Everything still UNVERIFIED.** The rating scale and the domain range 0 to 10; what `0` means in every case; whether a starter on the pitch can be unrated; a substitute with a rating; full time behaviour; the real polls (count, change, time, memory); a pre-kickoff answer; the marker rule; whether any header is needed; whether `internalId` works as well as `eventId`; rate limits and terms; how long the endpoint stays as it is; `tz` behaviour; the meaning of `passes` and `passesAccurate`.

**Open questions for A15a.**
1. Please put the polling files (or `fixtures_all.zip`) in the project so the real polls can be read. Without them the rating range, the full time behaviour and a substitute with a rating cannot be recorded.
2. Is `rating` 0 (with `minutes` 0) "not rated", always? (A15a would turn it into "no record", not a rating of 0.)
3. What is the rating scale? The samples only show 5.89 to 6.95 so far. Should `RATING_RANGE` stay 0.0 to 10.0 until the polls say otherwise?
4. For the 9 ids that are not in `lineups`: should A15a keep the raw `playerId` and leave the player unlinked (A16 matches), as proposed?
5. Should the record carry the side as the text `home` or `away`, or the existing domain side type?

## A15a step 1: mapping decisions, record fields, rating range (build 29)

**Environment.** I could run code and ruff (0.17.6, `uv sync --locked` worked, so the full check ran). The package registry was reachable; no other site was tried and no live Rubiscore request was made. Only the real samples were read.

**STOP, third time: the polling files are NOT in the zip.** The prompt says `build_28.zip` holds the polling files. It holds 8 files in `tests/fixtures/rubiscore/` (`.gitkeep`, `_notes.md` and 6 samples) and no `match_detail_poll_*`, `live_list_poll_*` or `_poll_*.jsonl`. So the observed rating minimum and maximum below are over the TWO answers that hold ratings, not over a whole match, and the scale is NOT established.

**STOP, new: names, shirt numbers and positions are not in the raw entries.** The prompt expects them in the player entry. In the samples `playerStats` has only `playerId`, `teamId`, `rating`, `minutes`, `passes`, `passesAccurate`. `name`, `num` and `pos` are only in `lineups`, joined by `playerId`, which works for 31 of 40 players. The other 9 (5 of them rated starters, 4 unused substitutes) have no name anywhere (checked by hand in the JSON sample). So 5 of the 22 rated players cannot get a `player_name` today. This is question 1 of the report.

**What changed.**
- New: `src/fanfeed/sources/rubiscore/rating_mapping.py` (all mapping decisions, small pure functions).
- Edited: `src/fanfeed/sources/records.py`: `PlayerRatingRecord` gained three OPTIONAL fields (`source_player_id`, `shirt_number`, `position`, all default None; same types as `LineupEntryRecord`; every old field and way of building the record is unchanged). Docstring updated.
- Edited: `src/fanfeed/domain/models.py`: comment on `RATING_RANGE` only. The value is unchanged (0.0, 10.0).
- New tests: `tests/unit/test_rubiscore_rating_mapping.py`, `tests/unit/test_rubiscore_rating_range.py`, `tests/unit/test_rating_record_extension.py`. No earlier test was edited, weakened or deleted (the A02 range tests pass unchanged).
- Not changed: pyproject.toml or any ruff setting, any dependency, any foundation doc, `CLAUDE.md`, `tests/contract_kit/runner.py`, the reader, the sample tools, any sample.

### Sample checksums (SHA-256)
`tests/fixtures/rubiscore/`: **8 files before, 8 after** (0 polling files). All of `tests/fixtures/`: 47 before, 47 after. `diff` of the sorted lists: empty, **no sample differs**.
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
5745d23841e79bf6b846e0533bde355ea55015fef1546482836bd9866c7eed1c  _notes.md
81bbd7240009f7ce67962146ca391794eee6208fba14f4a4d125361c4338561b  fixtures_na_20261129-092201.json
4b2f97362712a077d5d7bb75a9a39fa78798dbc2b8ffa8cdf8e093a9864d4195  live_list_na_20261129-092138.json
8b5bf81a6f19753370959a336e67a086b9858d390c2354026380125031d87d43  live_list_na_20261129-092200.html
6f823f282a2dd55e1ab57d15b05f55ef2af23284434f8d053616dd9fa99f2d60  live_list_na_20261129-164103.json
ac0e5999cff4dcd76f369f0a0cf9e2fa683a3c035c86b5247c656c4bbb9ce813  match_detail_live_20261129-164002.txt
b77fa289fb06be65fb7f10094b045a0d231434f2ac147c35ce95c35029d9d7cf  match_detail_live_20261129-164103.json
```

### Mapping decisions (evidence: `match_detail_live_20261129-164103.json` and `match_detail_live_20261129-164002.txt`)
| What | Decision | Evidence |
|---|---|---|
| Rating value | `float(value)`, no rounding, no rescaling. Type: JSON number; 22 floats with 1 or 2 decimals (6.9, 5.89, 6.46); whole numbers other than 0 never seen (a made up 7 becomes 7.0) | `playerStats[].rating` in both files |
| Unrated | the number `0` (int or float) is `NOT_RATED`, a value that is not a number, never a rating of 0 | 18 of 18 zeros have `minutes` 0 and are substitutes who did not play; no other "no rating" form in `playerStats` |
| Missing, `null`, wrong type | NOT unrated: raises, naming the position. The reader gives None for all three | none is in a real `playerStats` (`lineups[].rating` is `null` for 40 of 40 but is not read) |
| Out of scale | outside `RATING_RANGE`, NaN, infinity, bool, text: raises, naming the position, never the value | made up tests |
| Team side and name | `home` gives the home name, `away` the away name (names are parameters, returned as given); anything else, None included, raises with the position | `teamId` 44 is `home` Arsenal, 66 is `away` Manchester City |
| Player name | passed through exactly (no trimming, no case change); non-text or blank raises | lineups `name`: "allan", "Vitor nunes", "Rúben Dias" |
| Shirt number | whole number 1 or more as it is; None and 0 give None; other types or negative raise | lineups `num` is an int 1 to 82; `motm.num` is 0 for Madueke whose lineup `num` is 20 |
| Position | text as written; None and "" give None; no check against G, D, M, F | lineups `pos` is one of G, D, M, F; `motm.pos` is "" for Madueke whose lineup `pos` is M |
| Source player id | `playerStats[].playerId` as text | whole number in 40 of 40 (774583, 10000275432); 9 of them are not lineup ids |

The shirt number, position and name functions take a value that the caller found in `lineups`. HOW the caller finds the lineup entry is not decided here (step 2, and question 1).

### Rating range and scale decision
- **Observed minimum 5.89, maximum 6.95** (non-zero values), over every file in `tests/fixtures/rubiscore/`. Per file: JSON 5.89 to 6.9, RSC text 6.05 to 6.95. Only these two files hold ratings; the other 4 samples and `_notes.md` hold none.
- **Counted by:** `grep -o -E '\\?"rating\\?":[-0-9.eE+]+'` on each raw file, drop the `0` lines, `sort -n`, first and last. Each ratings file gives 42 tokens (40 `playerStats` + `motm` + `highlights.topRated`), 18 of them `0`, so 24 non-zero each, 48 in all; `"rating":null` is 40 per file (lineups). The test uses the same method with a regular expression over the raw bytes.
- **Scale: NOT established, so `RATING_RANGE` is unchanged at (0.0, 10.0).** Both answers are about 10 minutes into one match, and the only site text about ratings (`rubiMethodDescription`: "Ratings combine 130+ on-ball events ... updated live every 60 seconds.", and the labels "Player rating", "Average team rating") gives no scale. The extremes 5.89 and 6.95 are not a scale and were not used. The comment on the constant now says so. 0.0 stays the lower bound; the source's `0` never reaches it because the mapping reports it as unrated.

### Tests
New: 95 passed (mapping 81, range 5, record 9). Full `uv run pytest`: 3748 passed, 91 skipped, 39 errors (before this step: 3653 passed, 91 skipped, 39 errors). The 39 errors are the same missing made up `tests/fixtures/tool_tests/HANDMADE_small.har` as in builds 25 and 28 (the zip rule leaves out `*.har`); they are not caused by this step. Other checks: `uv sync --locked` OK; `ruff check` All checks passed; `ruff format --check` all files already formatted; `mypy` no issues in 282 source files; `samples check` No rule violations. The real values are copied from the raw sample with a comment each; made up values are labelled. The sample guard in `tests/unit/conftest.py` (all files, before and after the session) is unchanged, and the range test also hashes before and after reading.

### What was unobserved / NOT verified
- The scale; the range over a whole match; anything at full time; a substitute with a rating; every polling file.
- A `0` for a player with minutes above 0; a missing or `null` rating in `playerStats`; a starter not yet rated.
- Names, shirt numbers and positions of the 9 `playerStats` ids that are not in the lineups.
- That the lineup `playerId` equals the `playerStats` `playerId` for the 31 that join (the join was checked on the one sample only).
- That `0` for `num` and "" for `pos` mean "not given" in `lineups` too (seen only in `motm`).
- The record class strips surrounding spaces of text (the existing `NonEmptyStr`); the mapping does not. No real name has surrounding spaces.
- Service start: `python -m fanfeed` answered `/health` with 200.

### Decisions and assumptions
1. Unobserved "no rating" forms raise instead of being guessed as unrated (A15b may relax this).
2. The mapping looks at the rating value only, not at `minutes`.
3. Optional record fields, same types as `LineupEntryRecord`; the source id is text like the other source ids.
4. Team names are parameters (`data.match.home.name` and `away.name`: "Arsenal", "Manchester City"); step 2 reads them.
5. Scale unchanged; no outside knowledge was used.

### Open problems
- Where the player name comes from for the 9 unjoined ids (question 1).
- The polling files (third time).
- The scale.

## A15a step 2: parse_player_ratings and real-sample checks (build 29)

**Environment.** I could run code and ruff (0.17.6, `uv sync --locked` worked, so the full check ran). The package registry was reachable; no other site was tried and no live Rubiscore request was made. Only the real samples were read.

**STOP, fourth time: the polling files are NOT in the zip.** `build_29.zip` holds 8 files in `tests/fixtures/rubiscore/` (`.gitkeep`, `_notes.md`, 6 samples) and no `match_detail_poll_*`, `live_list_poll_*` or `_poll_*.jsonl`. So the early, middle, last-before-full-time and last poll checks are written but SKIP with a reason, and the "rating that differs between the early and the last poll" is checked on a STAND-IN: the RSC file (16:40:02) against the JSON (16:41:03), one minute apart.

**STOP, carried over: 5 rated players have no name.** Step 1 question 1 is still open. The record needs `player_name`; 5 of the 22 rated `playerStats` entries (positions 29, 31, 33, 34, 35) have ids that are not in `lineups`, and the answer holds no name for them. Nothing is invented: these entries are skipped, counted in `skipped`, and named in `warnings` with their position and source player id. This is a PROPOSAL (question 1 below); it is the only skip that is not "unrated".

### What changed
- New: `src/fanfeed/sources/rubiscore/ratings_parser.py` with `parse_player_ratings(raw) -> ParseResult[PlayerRatingRecord]`. No parameters besides the response: the match id (`data.match.eventId`) and both team names (`data.match.home.name`, `away.name`) are in the payload and are used as Rubiscore writes them.
- New: `tests/unit/test_rubiscore_ratings_parser.py` (50 tests: 46 pass, 4 skip, the 4 poll kinds).
- Not changed: any earlier source file (reader, mapping, records, domain), any earlier test, pyproject.toml or ruff settings, dependencies, `tests/contract_kit/runner.py`, foundation docs, `CLAUDE.md`, the sample tools, any sample. No bug fix was needed.

### How the parser works
Empty answer (204 or blank body): valid empty result (A06b table: ratings). Then the A15 reader, then `data.match` for the match id, team names and a `playerId` index of `lineups.home|away.starting|subs`. Per entry in source order: source player id, team side (`resolve_team_name`), rating (`map_rating_value`). NOT_RATED gives no record and the warning `skipped entry at position N: not rated`. A rated entry whose id is not in the lineups gives `skipped entry at position N: rated, but player id X is not in the lineups, so it has no player name`. Otherwise name, shirt number and position come from the lineup entry through the step 1 functions, and the record is built (model refusal raises outside the `except`). Reader markers are counted with one warning line. `skipped` = unrated + unnamed + markers. Raises `SourceFormatError` naming the position, never content, for: side not home or away (unrated entries too), rating missing, null, text, bool, list, not finite or outside `RATING_RANGE`, bad player id, broken lineup name, number or position of a rated player, lineup player on the other side. Raises without a position for: no whole-number `eventId`, missing or blank team name, equal team names, missing `lineups` or one of its four lists, a lineup item without a player id, a lineup player id listed twice.

### Counts per sample kind
| Kind | Records | Skipped unrated | Skipped unnamed | Entries | Independent count |
|---|---|---|---|---|---|
| browser-captured JSON `match_detail_live_20261129-164103.json` | 17 | 18 | 5 | 40 | 17 / 5 / 18 |
| RSC text `match_detail_live_20261129-164002.txt` | refused (not JSON), typed error | | | | |
| early poll, middle poll, last poll before full time, last poll | BLOCKED (files absent; tests skip) | | | | |

Independent count: a fixed regular expression over the raw bytes finds each `{"playerId":N,"teamId":N,"rating":X` entry start; `X` written `0` is unrated; a rated id is "named" when the raw text holds the lineup form `"playerId":N,"href":"/football/player/` exactly once. No JSON decoding.

### The hand-checked ratings
Read by hand from the raw `match_detail_live_20261129-164103.json`: rating from `data.match.playerStats[index]`, name, `num`, `pos` from the lineup entry with the same `playerId`. A test also finds each value in the raw text at that index and in that lineup entry.

| Index | playerId | Team | Name | Num | Pos | Rating | Why |
|---|---|---|---|---|---|---|---|
| 0 | 135295 | Manchester City | Jeremy Doku | 11 | M | 6.46 | first entry (start) |
| 1 | 189856 | Arsenal | Ezri Konsa | 15 | D | 6.5 | one decimal |
| 4 | 240440 | Arsenal | Gabriel dos Santos Magalhães | 6 | D | 6.3 | one decimal; 6.7 in the RSC file a minute earlier |
| 9 | 428410 | Manchester City | Gianluigi Donnarumma | 1 | G | 6.09 | away goalkeeper |
| 12 | 586156 | Manchester City | Marc Guehi | 6 | D | 5.89 | lowest |
| 17 | 691401 | Arsenal | Noni Madueke | 20 | M | 6.9 | highest, `motm` |
| 19 | 774583 | Arsenal | David Raya | 1 | G | 6.83 | home goalkeeper |
| 20 | 793684 | Manchester City | Matheus Nunes | 27 | D | 6.6 | one decimal |
| 21 | 900168 | Manchester City | Erling Haaland | 9 | F | 6.33 | forward |
| 38 | 10000759190 | Manchester City | Ayyoub Bouaddi | 32 | M | 6.24 | last record (end) |

Substitutes: Ben White (index 2, home) and Floyd Samba (index 39, the last entry) are `rating` 0 and give no record. A substitute WITH a rating and a whole-number rating are in no real sample (BLOCKED / not observed). Rating change: 240440 is 6.7 at 16:40:02 (RSC, line 20) and 6.3 at 16:41:03 (JSON); both values asserted.

### Time and memory (largest real sample that holds ratings, the 23,873-byte JSON)
Median 0.68 ms per parse over 200 runs (max 1.86 ms), without tracemalloc. With tracemalloc on: 5.65 ms, peak traced memory 146,006 bytes (about 143 KiB). The test limits are 5 s and 16 MiB.

### Sample checksums (SHA-256)
Before (from the input zip) and after: `tests/fixtures/rubiscore/` 8 files, all of `tests/fixtures/` 47 files; `diff` empty, **no sample differs**. 0 polling files.
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
5745d23841e79bf6b846e0533bde355ea55015fef1546482836bd9866c7eed1c  _notes.md
81bbd7240009f7ce67962146ca391794eee6208fba14f4a4d125361c4338561b  fixtures_na_20261129-092201.json
4b2f97362712a077d5d7bb75a9a39fa78798dbc2b8ffa8cdf8e093a9864d4195  live_list_na_20261129-092138.json
8b5bf81a6f19753370959a336e67a086b9858d390c2354026380125031d87d43  live_list_na_20261129-092200.html
6f823f282a2dd55e1ab57d15b05f55ef2af23284434f8d053616dd9fa99f2d60  live_list_na_20261129-164103.json
ac0e5999cff4dcd76f369f0a0cf9e2fa683a3c035c86b5247c656c4bbb9ce813  match_detail_live_20261129-164002.txt
b77fa289fb06be65fb7f10094b045a0d231434f2ac147c35ce95c35029d9d7cf  match_detail_live_20261129-164103.json
```

### Real output of checks
Full check line (rule 4):
```
uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest && uv run python -m fanfeed.tools.samples check
```
- `uv sync --locked`: Resolved 39 packages, Checked 37 packages.
- `uv run ruff check .`: All checks passed!
- `uv run ruff format --check .`: 302 files already formatted (`uv run ruff format .` was run after every change).
- `uv run mypy .`: Success: no issues found in 284 source files.
- `uv run pytest`: **3794 passed, 95 skipped, 39 errors** (before: 3748 passed, 91 skipped, 39 errors). The 39 errors are the same missing made up `tests/fixtures/tool_tests/HANDMADE_small.har` as in builds 25, 28 and 29 step 1 (the zip rule leaves out `*.har`); not caused by this step. Because of them the `&&` chain stops at pytest here, so the last item was run on its own. Skips: 4 new poll-kind tests, 3 old real-poll tests, 1 polling guard test, 1 fetch smoke, 2 Flashscore smoke, 84 need `TEST_DATABASE_URL`.
- New tests alone: 46 passed, 4 skipped.
- `uv run python -m fanfeed.tools.samples check`: No rule violations.
- Service: `python -m fanfeed` started, `GET /health` answered 200.
- Mutation check by hand (code restored byte for byte after): rounding the rating, using the home name for every record and not skipping unrated entries each made tests fail (1, 2 and 18 failures).

### What was NOT verified
- Everything on the polls: counts on an early, middle, last-before-full-time and last poll, a rating change between early and last poll, a substitute with a rating, full time.
- The scale (`RATING_RANGE` unchanged at 0 to 10).
- Names of the 5 rated and 4 unrated players whose ids are not in `lineups`.
- A pre-kickoff answer (does it have `lineups` and `playerStats`? Both missing raise now).
- Whether `eventId` in the body always equals the requested match id.
- Anything live.

### Decisions and assumptions
1. No team name parameters: the payload holds them.
2. The match id comes from `data.match.eventId` as text.
3. A rated player without a lineup entry is skipped with a warning naming position and source id (PROPOSAL, question 1). Unrated and unnamed are told apart by the warning text; both are in `skipped`.
4. The side is checked before the rating, so an unrated entry with a bad side still raises.
5. The lineups structure must be complete (both sides, `starting` and `subs`); a player id listed twice in lineups raises (the join would be ambiguous). Duplicates in `playerStats` are left to A15b.
6. Team names equal for both sides raise.

### Open problems
- The polling files (fourth time).
- The 5 unnamed rated players.
- The scale.

## A15a step 3: polling and series checks (build 29, step 3)

**Environment.** I could run Python 3.13, ruff (0.16.9 here; the earlier steps said 0.17.6) and pytest in part. I had NO internet: `uv sync --locked` failed (DNS), so `structlog`, `selectolax`, `fastapi`, `psycopg` and others were not installed. I ran the Rubiscore tests with a throwaway stub of `structlog` kept OUTSIDE the project (it is not in the zip). So the full check line of FORMATTING RULES rule 4 was NOT run (see "Real output of checks"). No live Rubiscore request was made; only the real samples were read.

**The polling files arrived this time.** The first try failed because `build_29_1.zip` had no polling files. The owner then sent `fixtures_all.zip` (223 files in `tests/fixtures/rubiscore/` after merging: 87 `match_detail_poll_*.json`, 123 `live_list_poll_*.json`, 5 `_poll_*.jsonl` manifests and the 8 old files). They were copied into the project folder without overwriting; the 8 old files were byte for byte the same as in `fixtures_all.zip`. Only the 87 match data polls and their 2 manifests are used here; the 123 live list polls and 3 live list manifests are in the project and untouched (A15a does not read them).

### What changed
- New: `tests/unit/test_rubiscore_ratings_series.py` (18 tests, all pass: 16 on the real series, 2 on a MADE UP folder; 1 of the 16 prints the time and memory). It skips with a reason if the manifests or any polling file are absent.
- Added to the project: the polling files and manifests listed above (real data, not edited).
- Not changed: anything under `src/`, `pyproject.toml` and every ruff setting, any dependency, `tests/contract_kit/runner.py`, `tests/unit/conftest.py` (its session guard already hashes EVERY file in the folder, so the polls and manifests are covered), the sample tools, `CLAUDE.md`, any other doc. No bug was found, so no source fix. The A15a row in `docs/07_ROADMAP_AND_BUILD_PLAN.md` still matches what was built: **no change needed**.
- Docs edits: this section, "A15a summary" and "Owner steps for next build" in `docs/BUILD_LOG.md`. Nothing else.
- Earlier tests: the 4 parser tests that skipped for lack of polls (early, middle, last-before-full-time, last) and the 3 real-poll tests of `test_rubiscore_ratings_polls.py` now RUN on the real polls and pass (105 passed, 0 skipped in the three Rubiscore reader and parser files).

### Sample checksums (SHA-256)
`tests/fixtures/rubiscore/`: 223 files as received in `fixtures_all.zip` (including `.gitkeep`) and 223 after all tests: **no sample differs** (`diff` of the sorted `sha256sum` lists is empty). Counts: 87 `match_detail_poll_*`, 123 `live_list_poll_*`, 5 `_poll_*.jsonl`, 8 others. The other folders of `tests/fixtures/` (39 files) are the same before and after. The 8 old files match the build 29 zip (listed in "A15a step 1"). The test `test_reading_the_series_does_not_change_a_single_sample_file` also hashes the folder (polls and manifests included) before and after reading it. Polling files and manifests are not listed one by one (87 + 123 + 5 hashes).

### What the manifests show
- 2 manifests for the match data: run `20261129-165211` (75 polls, 16:52:12 to 18:06:12 UTC) and run `20261129-181937` (12 polls, 18:19:38 to 18:30:37). Their `run_end` lines say 75 and 12 polls, all `ok`, 0 blocked, 0 failed, 0 files not written, 0 gaps (the first ended "the planned duration is over", the second "stopped with Ctrl+C").
- Every one of the 87 poll lines has `http_status` 200 and `outcome` "ok". No poll has a non-success status, so there was no poll that must be left unparsed. The tests parse only successful polls (a made up test proves a 403 line is skipped) and compare the polling files on disk with the manifests: the same 87 names, and each file's size equals the manifest `bytes`.
- Order: by the manifest `time_utc` (the two runs are joined; the run counter `n` restarts). It happens to equal the file name order. Between the two runs there is a 13 minute gap (18:06:12 to 18:19:38) with no polls. The poll rate is one per minute within a run.
- The status inside the answers: `live` for the first 83 polls, `ft` (minute 90) for the last 4 (from 18:27:37).

### Series results (the plain regular expression over the raw bytes and the parser agree)
| Poll | Time (UTC) | Players | Rated (rating not 0) | Records |
|---|---|---|---|---|
| 1 (start) | 16:52:12 | 40 | 22 | 17 |
| 44 (middle) | 17:35:12 | 40 | 22 | 17 |
| 87 (end) | 18:30:37 | 40 | 30 | 24 |
- Rated players over the series: 22 (polls 1 to 46), 23, 26 (from 17:50:12), 28 (from 17:59:12), 30 (from 18:19:38). The rated count never exceeds 40 and never fell between neighbouring polls (largest fall 0; largest rise 3, 23 to 26 at 17:50:12). The bound used in the test is the observed one (fall at most 0).
- Records are rated players minus the rated players that have no name (5 at the start, 6 at the end: one unnamed substitute, id 10000305755, got a rating of 6.33 at 17:38:12 with `minutes` 1). So the parser drops 6 of 30 ratings at full time. Every one is in a warning with its position and source id.
- **Observed range over the series: minimum 5.57 (Bruno Guimarães, 17:49:12), maximum 8.2 (Erling Haaland, last poll).** Both are in `RATING_RANGE` (0.0, 10.0). Parser records have the same minimum and maximum.
- **Same 40 players in every poll** (the `playerStats` ids and their order are identical in all 87 polls, and the lineups too). So the player list does not change during the match: no player appears or leaves. The parser output follows it: in each poll the set of record names equals the rated players that are in the lineups, and the set only grows (as substitutes get rated).
- Between first and last poll **30 players differ, 10 do not** (the 10 are unused substitutes with `rating` 0 and `minutes` 0 throughout; 3 of them have no lineup entry). No rated player kept one rating through the series: every one of the 30 moved at least 4 times. The ratings move a lot minute to minute (between 0 and 22 players changed per step, 86 steps).
- Players read by hand (first poll `match_detail_poll_20261129-165212.json`, last poll `match_detail_poll_20261129-183037.json`; each value is in a comment of the test): Haaland 900168 6.54 to 8.2; Havertz 612372 6.41 to 7.71; Raya 774583 `7` to 6.73; Eze 914645 `0` (not rated, `minutes` 0) to 5.99. Never changed: Ben White 201898, `0` in all 87 polls.

### Exceptions found and explained
1. **The series range is not the step 1 range.** Step 1 recorded 5.89 to 6.95 over two files about 10 minutes into the match. The whole match is 5.57 to 8.2. The step asked for equality with step 1; that cannot hold, because step 1 said itself that its range was over two files only. The test asserts that the series minimum and maximum equal the numbers read by hand (5.57, 8.2), lie in `RATING_RANGE`, and contain the step 1 numbers (5.57 < 5.89 and 6.95 < 8.2).
2. **A `0` with `minutes` above 0** (step 1 had never seen one). In `match_detail_poll_20261129-174912.json` three substitutes who have just come on (ids 659967, 914645, 7191903) are `"rating":0,"minutes":1`. One minute later they are 6.52, 6.3 and 6.07. The mapping (0 is unrated by value) gives no record at 17:49:12 and records one minute later. That is the right result; it is now tested.
3. **Whole-number ratings other than 0 exist** (step 1 said they were never seen). Raya has `"rating":7` in the first poll; plain `rating` values 6, 7 or 8 appear in `playerStats` of 18 of the 87 polls. The parser makes them floats (7.0), tested.
4. **Ratings keep changing after full time.** The players whose rating differs between: last live and first `ft` poll 9; then 0, 3 and 0. The range did not change.
5. **Nameless rated players grow from 5 to 6** (see above): one substitute (id 10000305755, rated from 17:38:12) is not in the lineups. The same 9 of 40 `playerStats` ids are not in the lineups in every poll, and (found while checking) the lineups hold 9 other ids that are not in `playerStats`. Nothing is linked here; whether they are the same people under other ids is UNVERIFIED.
6. The 13 minute gap between the runs: the rated count goes from 28 to 30 across it; nothing to explain beyond the gap.
7. The comment on `RATING_RANGE` in `src/fanfeed/domain/models.py` still says "the real samples hold ratings from 5.89 to 6.95". It is out of date (the polls show 5.57 to 8.2). I did NOT change it: the step allows `src` changes only for a real bug, and a comment is not one. Please allow a one line comment fix in A15b.

### Time and memory (all 87 polls in one test, reading each file and parsing it, tracemalloc on)
Total 0.490 s, peak 317 KiB (1630 records). A separate run that kept every result alive: 0.30 s, peak about 2.2 MB. Limits in the test: 120 s and 128 MB (far below the 512 MB host). These are on this workspace, NOT the Render host.

### Real output of checks
Run here, from the project folder:
- `ruff check .`: All checks passed! `ruff format --check .`: 303 files already formatted (after `ruff format .`). The line-length and every ruff setting are unchanged.
- `mypy --ignore-missing-imports tests/unit/test_rubiscore_ratings_series.py`: Success: no issues found in 1 source file. The full `uv run mypy .` was NOT run (`structlog` and others are missing here; without the flag mypy reports only `import-not-found` for them).
- Rubiscore tests (`test_rubiscore_ratings_series`, `_polls`, `_parser`, `_reader`, `test_rubiscore_rating_mapping`, `_rating_range`, `test_rating_record_extension`): **218 passed, 0 skipped**, run with the `structlog` stub outside the project.
- `uv sync --locked`: FAILED here (no internet). `uv run pytest` (whole suite): **NOT run**. With the stub and the missing packages, `tests/unit` gave 2916 passed, 330 failed, 70 errors, 1 skipped; those failures and errors are in modules that need packages not installed here (`fastapi`, `psycopg`, `curl_cffi` and others), the stub, and the missing `HANDMADE_small.har`. I did not compare them test by test with an unchanged project, so they are NOT evidence either way. `uv run python -m fanfeed.tools.samples check`: NOT run. Service start and `/health` 200: NOT run.
- The owner's machine must run the full check line (see "Owner steps for next build").

### What was NOT verified
- The full check line; the whole test suite; mypy over the project; the service start and `/health`.
- The scale of the ratings: the series is 5.57 to 8.2 in one match; nothing shows the scale, so 0 to 10 is still an assumption.
- Any other match, any other time of day, any other league; a postponed or pre-kickoff answer.
- Whether names for the 9 `playerStats` ids that are not lineup ids exist anywhere (question 1).
- The live list polls (123 files): not read.
- Time and memory on the Render host.

### Decisions and assumptions
1. Order and success come from the manifests (time order, HTTP 200 and `ok`).
2. The bound for the rated count is the observed one: a fall of at most 0 between neighbouring polls. Documented in the test next to the largest observed rise (3).
3. The expected numbers (22, 22, 30, 5.57, 8.2, 30 changed, 10 unchanged) were read by hand from the raw files with `grep` and are written into the test as constants with comments; they are not computed by the code under test. The plain regular expression is a second way and agrees with the parser.
4. No source change; the stale comment on `RATING_RANGE` is left for A15b.

### Open problems
- The 6 rated players with no name (20 % of the rated players at full time) are dropped with a warning (question 1, PROPOSAL).
- The scale; the stale `RATING_RANGE` comment; the full check on the owner's machine.

## A15a summary

**What A15a built (steps 1 to 3).** Step 1: the mapping decisions (`rating_mapping.py`), three optional fields on `PlayerRatingRecord` and the rating range decision. Step 2: `parse_player_ratings` (raw response to rating records) and its hand-checked tests on the real samples. Step 3: the checks over all 87 real polls (this build): `tests/unit/test_rubiscore_ratings_series.py`. Nothing was added to the database, the registry or the pipeline.

**Final mapping decisions.**
- Rating: the JSON number as a float, no rounding, no rescaling; a whole number (7) becomes 7.0.
- Unrated: the number `0`, whatever `minutes` says (a `0` with `minutes` 1 was observed and is unrated). It gives no record; it is counted in `skipped` and named in `warnings`.
- A missing, `null`, wrong type, non-finite or out-of-range rating raises `SourceFormatError` (naming the position, never the value).
- Team side: `teamId` against `home` and `away`; the names are read from the answer.
- Player name, shirt number and position: from `data.match.lineups`, found by `playerId`. `0` for a shirt number and "" for a position mean none. A rated player with no lineup entry has no name, so no record: skipped with a warning (PROPOSAL).
- Source player id: `playerStats[].playerId` as text. Match id: `data.match.eventId` as text.

**The settled rating range.** `RATING_RANGE` stays (0.0, 10.0). Observed over the whole match (87 polls): 5.57 to 8.2. The scale is NOT established: no site text and no sample shows it, and the extremes are not a scale. 0 is not a rating (it is "not rated"), so the lower bound never receives it.

**Record fields carried.** `source`, `fetched_at`, `match_id`, `team_name`, `player_name`, `rating`, plus the optional `source_player_id`, `shirt_number`, `position` (added in step 1; old ways of building the record are unchanged). No domain change besides a comment on `RATING_RANGE` (stale now).

**How unrated players appear.** Not at all as records. Each is one entry in `skipped` and one line "skipped entry at position N: not rated" in `warnings`. At the start 18 of 40 are unrated, at full time 10 of 40 (the substitutes who did not play).

**Series findings.** 87 polls, all HTTP 200 per the manifests; the same 40 players in every poll; rated players 22 at the start, 22 in the middle, 30 at the end, never falling; the records follow (17, 17, 24); 30 players changed between first and last poll, 10 never did (all unrated); ratings still moved after full time; 0.49 s and 317 KiB peak for all 87 polls.

**Still UNVERIFIED.** The scale and any value outside 5.57 to 8.2; a pre-kickoff or postponed answer (does `playerStats` exist?); other matches and leagues; whether `eventId` always equals the requested id; names of the 9 non-lineup ids; that lineup ids and `playerStats` ids are the same people when they join (checked on one match only); `0` for `num` and "" for `pos` in the lineups (seen in `motm` only); the live list polls; the full check line, the whole suite and the service start on this build; time and memory on the host.

**Open questions for A15b.**
1. Where does the name of the 9 `playerStats` ids that are not lineup ids come from? Are the 6 nameless rated players (20 % of the ratings at full time) to be dropped with a warning (now), or should the record allow no name?
2. May A15b fix the stale comment on `RATING_RANGE` and relax any "raises" decision (a `null` rating, a missing `playerStats`)?
3. Should a rating for a player who has just come on (`rating` 0, `minutes` 1) wait for the next poll (now) or be kept as a counted skip only?
4. Is the 13 minute gap between runs, or a failed poll, to be treated as a hole in the series by the ratings pipeline (A16)?
5. Is the 123-file live list series needed for A15b or A16?

## A15b step 1: parser hardening (build 30)

**Environment.** I could run code and ruff. Python 3.13.14 (installed by uv), ruff 0.17.6 (lockfile), `uv sync --locked` worked, so the package registry was reachable. No other site was tried and no live Rubiscore request was made. Only the real samples were read.

**Inputs.** `build_29__2_.zip` and `fixtures_all.zip`. The fixtures zip was extracted into a separate folder and compared first: its 223 files in `tests/fixtures/rubiscore/` (87 `match_detail_poll_*`, 123 `live_list_poll_*`, 5 `_poll_*.jsonl`, 8 others) are byte for byte the files already in the project zip. Nothing had to be added or overwritten.

### What changed
- New `src/fanfeed/sources/rubiscore/ratings_checks.py`: the limit, the `ok` check, the team id check, the `playerStats` checks (all pure).
- Edited `ratings_parser.py`: hardened (rules below), decodes the body ONCE (A15a decoded it twice).
- Two ADDITIVE helpers so the body is decoded once: `match_of_answer(raw, answer)` in `match_answer.py` and `read_entries_of_match(raw, match)` in `ratings_reader.py`. `read_match` and `read_raw_rating_entries` call them and behave as before.
- New `tests/unit/test_rubiscore_ratings_hardening.py` (324 tests). No earlier test was edited, weakened or deleted: all 308 earlier Rubiscore tests pass unchanged.
- Not changed: pyproject.toml or any ruff setting, any dependency, `RATING_RANGE` and its comment, the mapping functions, records, `tests/contract_kit/runner.py`, the sample tools, any sample, any other doc, CLAUDE.md.

**Changes of A15a behavior (all hardening; each one is tested).**
1. An object in `playerStats` with `teamId`, `rating` or `minutes` but no whole-number `playerId` used to be a counted marker; it now raises. (If Rubiscore wrote ids as text, all 40 entries used to become markers and the answer was a silent empty result.)
2. A non-empty `playerStats` with no rating entry at all used to be an empty result; it now raises.
3. Lineups are read only when an entry is rated. Before, missing lineups raised even for an empty or all-unrated `playerStats`.
4. Home and away team ids are checked up front (before: the first entry failed on its side).
5. `ok` present and not `true` raises (before: not looked at).
6. Bound of 120 players (new). 7. Duplicates are dropped with a warning (before: two records).

### Parser rules (also in the parser docstring)
1. Empty body, whitespace only or HTTP 204: valid empty result (A06b, ratings).
2. Not the expected JSON (HTML, text, bad UTF-8, nested too deeply, `null`, list, empty object, error object, no `data.match`, `ok` not true): `SourceFormatError`. The parser never raises `SourceBlockedError`: a block verdict belongs to the fetch layer (`check_response`, used by `fetch_and_parse` in step 2). A challenge page is reported as a format error and never worked around (D12).
3. Required (raise, naming the position, never content): per rated entry `playerId`, `teamId`, `rating`; lineup `name` and lineup `playerId`. Without a position: `eventId`, both team names and ids, `playerStats`, the four lineup lists (once an entry is rated). `num` and `pos` stay optional (A15a decision).
4. Rating outside `RATING_RANGE`, NaN, infinity, text, bool, list, null: raises with the position. 0.01 and 10 are accepted.
5. Duplicates: same side and same source player id: first kept, later dropped, warning `duplicate player id '<id>' for the <side> team: kept the entry at position <a>, dropped the entry at position <b>` (id cut at 30 characters). Every entry is checked BEFORE the duplicate test, so a broken copy raises. A dropped copy is a warning, not part of `skipped`. The key is always the id (an entry without one raises), so two players with the same name and number but other ids are never merged. The same id on the other side is no duplicate (the lineups then raise "other side").
6. Unrated (`0`): skipped and counted, as A15a. A well-formed answer with no rated player (empty `playerStats`, or only zeros) is an empty result. A MISSING `playerStats` key raises.
7. Sanity: more than `MAX_PLAYER_ENTRIES` = 120 items in `playerStats`, or in the lineups together, raises before any record is built. The real answers have 40. A06b has no flag-or-error choice for a count; the A13c precedent is an error for a count and a warning for one odd value.

### The truncation finding, per sample kind
Truncation CAN be detected from the format for all four kinds. Evidence: each is ONE JSON object on one line, starting `{"ok":true,"data":{` and ending with `}`, no trailing newline (checked for the browser file and for all 87 polls). A proper prefix of one JSON object is never valid JSON.
| Kind | File | Bytes |
|---|---|---|
| browser-captured | `match_detail_live_20261129-164103.json` | 23,873 |
| early poll | `match_detail_poll_20261129-165212.json` | 24,836 |
| middle poll (44th) | `match_detail_poll_20261129-173512.json` | 27,355 |
| last poll | `match_detail_poll_20261129-183037.json` | 37,433 |
The RSC text file (46,195 B) is not read by this parser (refused as not JSON). No plausibility guard was added and no count was invented. LIMIT: a body that is complete JSON but built by the site with fewer players cannot be told from a real one (a test shows it).

### Tests and mutations (324 tests, all offline, sockets blocked)
- Cuts: 32 (4 kinds x 8: 1 byte, 10, 25, 50, 75, 90, 99 %, length minus 1) + 8 on the RSC text + 23,872 (every byte of the browser sample) = 23,912. All raise `SourceFormatError`; no text holds the secret marker or a team name.
- Missing or wrong required parts: 96 (20 player fields, 20 wrong id types, 40 answer parts, 1 all ids as text, 7 `ok` values, 2 equal team ids, 1 `ok` false with a full match, 5 lists with no entry).
- Out of range or wrong type: 54 raise (13 values x 4 kinds, 2 more), 3 edge values accepted.
- Duplicates: 18 tests (164 duplicated or twin entries): first kept, copy before the original wins, every named player twice, unrated and unnamed copies, broken copy raises, no id raises, same name and number but other ids kept, other side.
- Garbage: 200 bodies (60 seeded random bytes, 24 fixed, 100 seeded random JSON values, 16 MADE UP error or stale bodies, labeled UNVERIFIED). Empty bodies and 204: valid empty result.
- Seeded fuzz: 600 changes inside the parts a real copy is read from; each gives a result or the typed error.
- Total mutated or garbage bodies: 24,880 (1,008 besides the every-byte cuts).
- Sanity: 120 accepted, 121 raises, lineups above 120 raise, 200,000 markers raise in 166 ms with 2.0 MB peak. The test writes the bound as 120 and asserts it equals the code constant.
- Against the build 29 parser, 43 of the 324 tests fail (ok flag, id types, no-entry lists, duplicates, bound, lineups not needed for empty). The truncation and garbage tests already passed there, as in A13c. Hand mutations of the new code (keeping the last duplicate, counting duplicates as skipped, no bound, no `ok` check) each made tests fail; code restored after.
- "Never a hang" is shown by time assertions, not a kill timer (a real hang would stall the run).

### Measurements (this machine, NOT the 512 MB host)
- Browser sample (23,873 B): median 0.36 ms per parse (200 runs), tracemalloc peak 138 KB.
- Largest real sample (`match_detail_poll_20261129-182937.json`, 37,433 B): median 0.54 ms, peak 234 KB.
- All 87 polls, read and parsed (1,630 records): 0.245 s and peak 314 KiB with tracemalloc on, 0.038 s with it off. Process peak RSS of the measuring script 38 MiB. Test limits: 5 s and 16 MiB single, 120 s and 128 MiB for all polls.

### Sample checksums (SHA-256)
`tests/fixtures/rubiscore/`: 223 files before, 223 after; all of `tests/fixtures/`: 262 before, 262 after. `diff` of the sorted lists is empty: **no sample differs**. Also identical to `fixtures_all.zip`. Non-polling files (the 87 polls, 123 live list polls and 5 manifests are not listed one by one):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
5745d23841e79bf6b846e0533bde355ea55015fef1546482836bd9866c7eed1c  _notes.md
81bbd7240009f7ce67962146ca391794eee6208fba14f4a4d125361c4338561b  fixtures_na_20261129-092201.json
4b2f97362712a077d5d7bb75a9a39fa78798dbc2b8ffa8cdf8e093a9864d4195  live_list_na_20261129-092138.json
8b5bf81a6f19753370959a336e67a086b9858d390c2354026380125031d87d43  live_list_na_20261129-092200.html
6f823f282a2dd55e1ab57d15b05f55ef2af23284434f8d053616dd9fa99f2d60  live_list_na_20261129-164103.json
ac0e5999cff4dcd76f369f0a0cf9e2fa683a3c035c86b5247c656c4bbb9ce813  match_detail_live_20261129-164002.txt
b77fa289fb06be65fb7f10094b045a0d231434f2ac147c35ce95c35029d9d7cf  match_detail_live_20261129-164103.json
```

### Real output of checks
```
uv sync --locked             -> Resolved 39 packages, Checked 37 packages
uv run ruff check .          -> All checks passed!
uv run ruff format --check . -> 305 files already formatted
uv run mypy .                -> Success: no issues found in 287 source files
uv run pytest                -> 4144 passed, 87 skipped, 39 errors
uv run python -m fanfeed.tools.samples check -> No rule violations.
```
Before this step: 3820 passed, 87 skipped, 39 errors (+324 new tests). The 39 errors are the same `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` as in builds 25 to 29: the made-up HAR is in git but the zip rule leaves out `*.har`. So the `&&` chain stops at pytest in a clean unzip; the last item was run on its own. The 87 skips: 84 need `TEST_DATABASE_URL`, 3 smoke tests. None of the new tests skipped. `ruff format .` was run after every change. Service: `PORT=18080 python -m fanfeed` answered `GET /health` with 200.

### What was NOT verified
- What Rubiscore really sends for an unknown match id, an error, a block, a pre-kickoff match or a postponed match (all such bodies are MADE UP).
- The 39 HAR tests and the chained check line end to end.
- Whether a missing `ok` key can happen (accepted).
- Any live behavior; time and memory on the Render host; the scale of the ratings.
- A complete answer with fewer players than the real one.

### Decisions and assumptions (PROPOSALS)
1. Duplicates: first kept, later dropped with a warning.
2. A count above the bound raises (not a warning).
3. Empty `playerStats` and all-zero ratings give an empty result; a missing `playerStats` key raises.
4. A missing `ok` is accepted; a present `ok` that is not true raises.
5. The empty body returns an empty result (A06b), although the task's garbage list also named it as an error.
6. The 5 or 6 rated players without a lineup entry are still skipped with a warning (A15a proposal, unchanged).

### Open problems
- The stale comment on `RATING_RANGE` ("5.89 to 6.95") is still there; it needs a one line change that was not allowed in this step.
- The polls' `playerStats` entries all have a `shots` key (688 entries in 87 polls) that the browser sample lacks. It is ignored.
- The 6 nameless rated players, the scale, and the 39 HAR tests in a clean unzip.

## A15b step 2: contract kit, adapter, registry (build 30)

**Environment.** I could run code and ruff. Python 3.13.14 (installed by uv), ruff 0.17.6 (lockfile), `uv sync --locked` worked, so the package registry was reachable. No live Rubiscore request was made. Only the real samples were read.

**Inputs.** `build_30.zip` (A15b step 1) and `fixtures_all.zip`. Compared before extracting: the 223 files of the fixtures zip are byte for byte the files already in the project, so nothing was added or overwritten. The 87 `match_detail_poll_*` files, the 123 `live_list_poll_*` files and the 5 `_poll_*.jsonl` manifests were all present, so no test needing them was skipped.

### What changed
- New `src/fanfeed/sources/rubiscore/ratings_adapter.py`: `RubiscoreRatingsAdapter` (see below).
- Edited `src/fanfeed/sources/default_adapters.py`: `register_default_adapters` also registers the Rubiscore ratings adapter, for `Capability.RATINGS` only, on the registry's own Rubiscore `ResilientFetcher`. The Flashscore registrations are untouched.
- Edited `ratings_checks.py` and `ratings_parser.py`: ONE change of A15b step 1 behavior (listed below): a content type check.
- New tests (all offline, 82 tests): `test_rubiscore_ratings_contract_kit.py` (14), `test_rubiscore_ratings_fetch_and_parse.py` (27), `test_rubiscore_ratings_adapter.py` and `test_rubiscore_ratings_registration.py` (41 together).
- Three earlier assertions were EXTENDED, not weakened (see "Earlier tests touched").
- Not changed: pyproject.toml or any ruff setting, any dependency, `tests/contract_kit/` (including `runner.py`), the sample tools, any sample, any other doc, CLAUDE.md, the mapping functions, `RATING_RANGE`, Dockerfile, render.yaml.

**The one change of earlier behavior.** The ratings parser now raises `SourceFormatError` for a `content-type` header whose media type is not `application/json` (or `*+json`). A missing header, or one with no media type, is accepted. It runs after the empty answer check, so HTTP 204 and an empty body are still the valid empty result. The header value is never in the message. Why: the kit's rule 3 feeds a wrong content type, and before this change the parser returned its full records for a JSON body with the header `image/png`. Same rule, same wording as the Flashscore events parser (A13c step 2). The real match data samples are served as `application/json` (the browser capture says so in `_notes.md`; the polls are served by `ReplayFetcher` with the type derived from `.json`), so no real answer changed.

**Earlier tests touched (3).** Registering a new adapter makes three exact "nothing else is registered" assertions false by design. Each was changed to say exactly what is now registered, and none became looser:
- `test_flashscore_registration.py::test_no_other_source_and_no_other_entry_is_registered` and `test_flashscore_events_registration.py::test_nothing_else_is_registered`: the exact entry list now has a third item, `(RUBISCORE, RATINGS)`, and Rubiscore must hold exactly `{RATINGS}`; 365Scores must still hold nothing.
- `test_flashscore_registration.py::test_the_fixtures_adapter_is_registered_for_the_fixtures_capability_only`: ratings are still not a Flashscore capability, and `sources_with(RATINGS)` must be exactly `(RUBISCORE,)` (before: `()`).

### The adapter
- Input: a `SourceMatchRef` for Rubiscore whose `match_id` is the Rubiscore match id (the `eventId`, digits only). No team names: the parser reads the match id and both team names from the answer itself. Method: `fetch_ratings(match)`, the A06b ratings capability. Constructor: an injected `Fetcher` and, optionally, a `RubiscoreMatchConfig` (default: the A15 one).
- Request: URL from `build_match_url` (`https://rubiscore.com/api/match/<id>?locale=en-US`), headers from `config.request_headers()` (`accept`, `cache-control`, `pragma`, `priority`; never a cookie or an authorization header; no referer, as the A15 configuration decided), `expect="json"`. One fetch call. `fetch_and_parse` with `parse_player_ratings`.
- Errors: a malformed id (not ASCII digits only) is `InvalidMatchIdError` before any fetch. A blank id cannot make a `SourceMatchRef` at all (and the reference trims spaces around an id itself: `" 123 "` arrives as `123`). A reference of another source is a `ValueError` before any fetch. Fetch errors and parse errors pass through as the same typed objects. Nothing is caught.
- No state, no clock, no environment variable, no file, no URL or header written in the module (a test reads the module text).

### Contract kit result
- 5 rules x 4 samples = **20 checks run, 20 passed**. Samples: `match_detail_live_20261129-164103.json` (browser capture), `match_detail_poll_20261129-165212.json` (first poll), `match_detail_poll_20261129-173512.json` (middle poll, number 44 of 87) and `match_detail_poll_20261129-183037.json` (last poll).
- Rule 3, sub-case "empty body": the kit wants `SourceFormatError`; the A06b table (`parsing.py`) makes an empty answer a VALID EMPTY RESULT for ratings, and the step 1 parser follows it. So, exactly as for the events parser in A13c step 2, the kit is called with a copy of rule 3 in which only this sub-case is turned around (an empty body must give an empty result and never an error or a crash). The other two sub-cases (truncated JSON, wrong content type) are the kit's own and unchanged. The stock kit is NOT edited. A test runs the stock kit and requires that it fails on exactly one thing per sample: rule 3, empty body.
- No sub-case is "not applicable": the test records the sub-cases the kit really built for each of the four samples, and they are all three (empty body, truncated JSON, wrong content type).
- The wrong content type sub-case passed only after the content type check above (before it, the parser accepted it).

### Other tests of this step
- `fetch_and_parse` (made-up responses, labeled): HTTP 204 (also with a stray body) and empty or whitespace 200 bodies give the valid empty result; a wrong content type (`image/png`, `text/html`) gives `SourceFormatError` without the header value or any body text in the message; `application/json` in any case with parameters passes; a missing header passes; non-2xx statuses never reach the parser (`SourceHttpStatusError`).
- Blocked or challenge answers: a made-up HTML challenge page reaches the parser alone as `SourceFormatError` (never a block verdict: that is not the parser's job and nothing works around it, D12). Through the registry's real `ResilientFetcher` (made-up inner fetcher, a clock that never waits): a 200 HTML page is `SourceBlockedError`; a 403 raised the way the real client raises it (the project's own `error_for_status`) is `SourceBlockedError` with status 403; 204 is the valid empty result.
- DOCUMENTED, not new: through the `ResilientFetcher` an EMPTY 200 body is refused by the fetch layer (`check_response`, `expect="json"`) as `SourceFormatError`, before the parser sees it. So in production the parser's "empty body is a valid empty result" is reached by HTTP 204 and by a body of whitespace only (checked by hand through the same stack: zero-length gives `SourceFormatError`, `"  \n "` gives an empty result), but not by a zero-length 200 body. A test pins the zero-length case.
- Adapter with a fake fetcher: exact URL, exact four headers, no cookie, one call, fetcher not closed; each call builds its own request; the configuration given is the one used; fetch errors (blocked, timeout, cool-down) are the same objects; a parse error is typed and holds no body text; 8 malformed ids fail before any fetch; another source's reference fails before any fetch.
- End to end: `ReplayFetcher` serving the LAST real poll through the adapter equals calling the parser directly (records, skipped, warnings, body hash, `fetched_at` = 18:30:37 UTC); the same for the browser capture and the first poll. The replay is asked for exactly the configured URL and headers.
- Registry: after the normal build path the registry holds the Rubiscore ratings adapter for RATINGS only, on the Rubiscore fetcher (not the Flashscore or 365Scores one); the Flashscore fixtures and events adapters are still there with the same classes and fetcher; the exact entry list has three items; building twice gives two registries with the adapter once each; registering the defaults again and registering a second ratings adapter both raise `DuplicateAdapterError` and leave the registry as it was; the adapter cannot be registered for FIXTURES, MATCH_DETAIL or LINEUPS; building fetches nothing.
- No network: a socket guard in every new test file and a fetcher that fails the test if it is reached.
- Samples unchanged: hashes of the whole Rubiscore folder before and after the kit run, the adapter tests and the registry build.
- Mutations checked: with the content type call removed, 11 tests fail (kit and `fetch_and_parse`); with the registration line removed, 7 registration tests fail. Both changes were put back.

### Sample checksums (SHA-256 of every file in `tests/fixtures/rubiscore/`)
222 files before, 222 after (7 non-polling files, 210 polling samples, 5 manifests). **No file differs** (`diff` of the two sorted lists is empty). The whole `tests/fixtures/` tree is also identical to the input zip. Non-polling files:
```
5745d23841e79bf6b846e0533bde355ea55015fef1546482836bd9866c7eed1c  _notes.md
81bbd7240009f7ce67962146ca391794eee6208fba14f4a4d125361c4338561b  fixtures_na_20261129-092201.json
4b2f97362712a077d5d7bb75a9a39fa78798dbc2b8ffa8cdf8e093a9864d4195  live_list_na_20261129-092138.json
8b5bf81a6f19753370959a336e67a086b9858d390c2354026380125031d87d43  live_list_na_20261129-092200.html
6f823f282a2dd55e1ab57d15b05f55ef2af23284434f8d053616dd9fa99f2d60  live_list_na_20261129-164103.json
ac0e5999cff4dcd76f369f0a0cf9e2fa683a3c035c86b5247c656c4bbb9ce813  match_detail_live_20261129-164002.txt
b77fa289fb06be65fb7f10094b045a0d231434f2ac147c35ce95c35029d9d7cf  match_detail_live_20261129-164103.json
```

### Real output of checks
- `uv sync --locked`: OK (39 packages resolved, 37 checked).
- `uv run ruff check .`: All checks passed!
- `uv run ruff format --check .`: 310 files already formatted. `uv run ruff format .` was run after every change.
- `uv run mypy .`: Success: no issues found in 292 source files.
- `uv run pytest`: **4226 passed, 87 skipped, 39 errors.** Before this step: 4144 passed, 87 skipped, 39 errors (+82 new tests, 0 new skips). The 39 errors are the same `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` as in builds 25 to 30: the made-up HAR is in git but the zip rule leaves out `*.har`. So the `&&` chain stops at pytest in a clean unzip. The 87 skips: 84 need `TEST_DATABASE_URL`, 3 are opt-in smoke tests. No real-sample test skipped.
- `uv run python -m fanfeed.tools.samples check`: No rule violations (run on its own, after pytest).
- Service: `PORT=18080 uv run python -m fanfeed` answered `GET /health` with 200.

### What was NOT verified
- Any live behavior: what Rubiscore answers to the configured request (the four headers, no referer, no cookie), to an unknown match id, an error, a block or a match before kickoff. All such bodies are MADE UP.
- The real `Content-Type` of the live polling answers. Only the browser capture records `application/json`; the poll files carry no header, `ReplayFetcher` derives it from `.json`. If the live site used another type, the new check would raise `SourceFormatError`; the smoke test (step 3) will show it.
- The real curl client with the adapter (only a made-up inner fetcher and `ReplayFetcher` were used). Time and memory on the Render host.
- The 39 HAR tests and the chained check line end to end in a clean unzip.

### Decisions and assumptions (PROPOSALS)
1. The content type check is added to the ratings parser (same rule as the events parser) rather than weakening or editing the kit.
2. Rule 3 is run with a local copy that turns the empty-body sub-case around, as A13c step 2 did.
3. The adapter takes only the match reference. Team names are not an input because the parser does not take them.
4. No referer is sent (A15 decision, unchanged); whether the site needs one is UNVERIFIED.
5. Rubiscore ratings are registered in `register_default_adapters` (the normal build path), so the running service now builds the adapter. Nothing calls it yet: no handler, no scheduler job.
6. Three earlier registry assertions were extended, not loosened.

### Open problems
- The adapter does not compare the match id of the answer with the id it asked for. If the site ever answered with another match (for example for an id it redirects), the records would carry the answer's own `eventId`. Linking (A16, A18) or the step 3 smoke test must compare `record.match_id` with the requested id. NOT done here: it was not asked, and the parser is by contract a function of the response alone.
- The 6 nameless rated players, the scale, the stale `RATING_RANGE` comment and the 39 HAR tests in a clean unzip (all from earlier steps).
- Step 3 decides whether the smoke test needs a request file or builds the request itself.

## A15b step 3: smoke test and docs (build 30)

**Environment.** I could run code and ruff. Python 3.13 (installed by uv), ruff 0.17.6 (lockfile). `uv sync --locked` worked, so the package registry was reachable; that is the only internet I had. `rubiscore.com` is not reachable from this workspace (not in its allowed list) and was NOT tried: no live Rubiscore request was made. The smoke test was therefore NOT run (it is the owner's to run).

**Inputs.** `build_30.zip` (A15b steps 1 and 2) and `fixtures_all.zip`. Compared before extracting: the 223 files of the fixtures zip (all in `tests/fixtures/rubiscore/`) are byte for byte the files already in the project, so nothing was added or overwritten. The polling files (87 `match_detail_poll_*`, 123 `live_list_poll_*`) and the 5 `_poll_*.jsonl` manifests were present in both zips.

### What changed
- NEW `tests/integration/test_rubiscore_ratings_smoke.py`: the opt-in smoke test `test_rubiscore_ratings_real_world_smoke`. Skipped with a clear reason unless `FANFEED_SMOKE_RUBISCORE_RATINGS` is exactly `1`. It builds the real `CurlFetcher` inside a `ResilientFetcher` (Rubiscore policy from the default settings, ONE attempt, no retry), asks `RubiscoreRatingsAdapter` for the ratings of the finished sample match ONCE, and asserts: (1) more than zero rating records, (2) every rating inside `RATING_RANGE`, (3) both teams present (exactly two team names), (4) every record carries the match id asked for (see "Decisions"). It replays the LAST saved poll (`match_detail_poll_20261129-183037.json`, status `ft`) offline through the same adapter and PRINTS the difference in the number of rating records, without asserting it. Default match id: read from the `Request URL` of the `_notes.md` poll run whose `Last file` is that last poll (today `10000167312`), and checked to be exactly the configured match data URL; no URL or header is written in the file. Override: `FANFEED_SMOKE_RATINGS_MATCH_ID` (empty means default; with another id the saved poll is not compared and the report says so). It prints only counts and the first three ratings (player, rating). The name holds `ratings`, so `-k ratings` selects it.
- NEW `tests/unit/test_rubiscore_ratings_smoke_guard.py` (37 offline tests, sockets blocked): skipped for every value except exactly 1 (11 values, as the file mark); a real child pytest run (switch unset and `0`) reports `1 skipped` and nothing passed, failed or errored, so it is not collected as failing; collecting with the switch set to 1 in a child process with a socket guard makes no network attempt and `-k ratings` selects it; the file imports no network library (checked with `ast`), builds no fetcher at import (constructors patched to fail), builds the fetcher only inside functions, holds no URL-like text and no credential word, reads only its two variables and uses `os.environ` once; the integration conftest leaves it to its own switch; the default id from `_notes.md` and two MADE UP notes that must fail; the override; one full run on the replayed last poll (one request to exactly the configured URL, fetcher closed, report `ratings: 24`, `teams with ratings: 2`, difference `+0`, three rating lines, no raw text); a difference is printed and not asserted; one attempt only on an outage; a junk body fails with `SourceFormatError` and no body text; the four checks fail with clear reasons on MADE UP results; the samples are unchanged.
- EDITED `tests/integration/conftest.py`: `SMOKE_TEST_FILES` gained `test_rubiscore_ratings_smoke.py` (ruff laid the set out one name per line). Without it the database skip of that conftest would hide the smoke test behind the wrong reason (`TEST_DATABASE_URL`). Test setup only; a guard test covers it.
- Mutation checks: with the skip condition removed, 13 guard tests fail; with 3 attempts instead of 1, 1 fails. The file was restored after each (byte compare).
- Not changed: the parser, adapter, registry, `RATING_RANGE` and its stale comment, pyproject.toml or any ruff setting, any dependency, `tests/contract_kit/` (including `runner.py`), the sample tools, any sample, Dockerfile, render.yaml, CLAUDE.md. No bug was found. No file under `tests/fixtures/`.

### Docs edits (each one)
- `docs/08_DECISIONS_LOG.md`: added D43 (Rubiscore is the source for player ratings), D44 (the parser rules: seven from "A15b step 1" and the content type rule from step 2, one numbered sentence each in one row, as D41 did), D45 (an unrated player produces no record). D1 to D42 untouched (only lines were appended). D43 to D45 are PROPOSALS, marked as not yet confirmed by the owner.
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: **no change needed**. The A15, A15a and A15b rows match what was built (A15b: parser hardening, contract kit, adapter, registry, smoke test; "done when" holds, the smoke test returning ratings is the owner's run).
- `docs/BUILD_LOG.md`: this section, "A15b summary" and the new owner steps. No other foundation file and not CLAUDE.md.

### Sample checksums (SHA-256 of every file in `tests/fixtures/rubiscore/`)
223 files before (computed from the input zip) and 223 after all checks (87 `match_detail_poll_*`, 123 `live_list_poll_*`, 5 manifests, 8 others including `.gitkeep`). `diff` of the two sorted lists is empty: **no sample differs**. The whole `tests/fixtures/` tree (262 files) is also identical to the input zip. Non-polling files:
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
5745d23841e79bf6b846e0533bde355ea55015fef1546482836bd9866c7eed1c  _notes.md
81bbd7240009f7ce67962146ca391794eee6208fba14f4a4d125361c4338561b  fixtures_na_20261129-092201.json
4b2f97362712a077d5d7bb75a9a39fa78798dbc2b8ffa8cdf8e093a9864d4195  live_list_na_20261129-092138.json
8b5bf81a6f19753370959a336e67a086b9858d390c2354026380125031d87d43  live_list_na_20261129-092200.html
6f823f282a2dd55e1ab57d15b05f55ef2af23284434f8d053616dd9fa99f2d60  live_list_na_20261129-164103.json
ac0e5999cff4dcd76f369f0a0cf9e2fa683a3c035c86b5247c656c4bbb9ce813  match_detail_live_20261129-164002.txt
b77fa289fb06be65fb7f10094b045a0d231434f2ac147c35ce95c35029d9d7cf  match_detail_live_20261129-164103.json
```

### Real output of checks
- `uv sync --locked`: Resolved 39 packages, Checked 37 packages.
- `uv run ruff check .`: All checks passed!
- `uv run ruff format --check .`: 312 files already formatted. `uv run ruff format .` was run after every change.
- `uv run mypy .`: Success: no issues found in 294 source files.
- `uv run pytest`: **4263 passed, 88 skipped, 39 errors.** Before this step: 4226 passed, 87 skipped, 39 errors (+37 new tests, +1 skip: the new smoke test, reason "FANFEED_SMOKE_RUBISCORE_RATINGS is not set to 1. This smoke test makes one real request and only runs when FANFEED_SMOKE_RUBISCORE_RATINGS=1."). The 39 errors are the same `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` as in builds 25 to 30 (the zip rule leaves out `*.har`), so the `&&` chain stops at pytest in a clean unzip; the last item was run on its own. The 88 skips: 84 need `TEST_DATABASE_URL`, 4 are opt-in smoke tests.
- `uv run python -m fanfeed.tools.samples check`: No rule violations.
- Service: `PORT=18080 uv run python -m fanfeed` answered `GET /health` with 200.
- The smoke test itself: **NOT run** (no access to the live site here).

### What was NOT verified
- The smoke test (the first real Rubiscore request of the project): whether the four headers without a referer and cookie are enough, the real content type, a block, and whether the finished match still answers. The owner runs it (see "Owner steps").
- The 39 HAR tests and the chained check line end to end in a clean unzip.
- Everything the "A15b summary" lists as UNVERIFIED.

### Decisions and assumptions (PROPOSALS)
1. "Both teams present" is checked as exactly two distinct team names in the records (the parser takes the names from the answer, so no name is compared with a saved value).
2. A fourth check was added: every record's match id equals the id asked for. It closes the open problem of step 2 (the adapter does not compare them) for the smoke test only; the adapter is unchanged.
3. The count compared with the last saved poll is the number of rating RECORDS (rated players with a lineup name: 24 in the last poll), the same thing the adapter returns; the skipped count is printed beside it.
4. The default id is found through the poll run that names the last poll, so the "finished sample match" is the match of the polls (status `ft` from 18:27:37 UTC).
5. The smoke test has its own one-attempt policy, like the two Flashscore smoke tests; it imports nothing from them.

### Open problems
- If Rubiscore needs a referer or another header, or answers with another content type, the owner's run fails with a typed error naming it: that is the intended early warning, not a bug.
- The stale comment on `RATING_RANGE` ("5.89 to 6.95") is still there (not allowed in this step).
- The 39 `.har` tests cannot run from the project zip alone.

## A15b summary

**What A15b built.**
- Step 1 (parser hardening): `ratings_checks.py`, a hardened `ratings_parser.py` that decodes the body once (two additive helpers in `match_answer.py` and `ratings_reader.py`), 324 offline tests.
- Step 2: the content type check, the contract kit run, `ratings_adapter.py` (`RubiscoreRatingsAdapter`, ratings capability), its registry entry in `register_default_adapters`, 82 offline tests (three registry assertions extended, none loosened).
- Step 3: the opt-in smoke test (`-k ratings`), its 37 guard tests, D43 to D45, this summary.

**The parser rules (D44).** (1) Empty body, whitespace only or HTTP 204: valid empty result. (2) Not the expected JSON, or `ok` present and not true: `SourceFormatError`; never a block verdict. (3) Missing required parts (per rated entry `playerId`, `teamId`, `rating`; lineup `name`, `playerId`; `eventId`, team names and ids, `playerStats`, the lineup lists): raise, naming the position. (4) Rating outside `RATING_RANGE`, NaN, infinity, wrong type: raise. (5) Duplicate player id on one side: first kept, copy dropped with a warning and still checked. (6) `0` is unrated: skipped and counted, no record (D45); no rated player at all: empty result. (7) More than 120 entries: raise. (8) Non-JSON content type: raise; missing header accepted; empty answer judged first.

**The truncation finding.** All four sample kinds (browser capture, early, middle and last poll) are one JSON object on one line with no trailing newline, so a cut body never parses: 23,912 cuts all raise `SourceFormatError`. A complete JSON with fewer players cannot be told from a real one. Through the `ResilientFetcher` a zero-length 200 body is refused by the fetch layer before the parser.

**The measurements (this machine, not the 512 MB host).** Browser sample (23,873 B): 0.36 ms per parse, peak 138 KB. Largest poll (37,433 B): 0.54 ms, peak 234 KB. All 87 polls (1,630 records): 0.245 s, peak 314 KiB with tracemalloc on. Process peak RSS 38 MiB.

**The contract kit result.** 5 rules x 4 real samples = 20 checks, all passed. Rule 3, "empty body", is run with a local copy that turns only that sub-case around (A06b makes an empty answer a valid empty result), as for the events parser in A13c; the stock kit is unchanged and a test proves it fails on exactly that sub-case. The wrong content type sub-case passed only after the step 2 content type check.

**Everything still UNVERIFIED.**
- Live behaviour of everything: the smoke test is the first real request; whether the four headers (no referer, no cookie) are enough; the real content type of the answer; blocks and rate limits; how long the endpoint stays as it is.
- The rating scale (0 to 10 is an assumption; observed 5.57 to 8.2 over one match); a pre-kickoff, postponed or unknown-id answer (all such bodies are MADE UP); other matches and leagues.
- Whether the answer's `eventId` always equals the requested id (only the smoke test checks it); names of the 9 `playerStats` ids that are not lineup ids (6 rated players dropped at full time); the bound 120; a missing `ok` key.
- The 512 MB host, the 39 HAR tests and the chained check line in a clean unzip.

**Open questions for A16.**
1. Which of our matches maps to a Rubiscore `eventId`, and where does that link come from (the on-air or fixtures list, A18)?
2. The 6 rated players without a lineup name (20 % of the ratings at full time): drop with a warning (now), or keep them with no name and the raw `playerId` for linking?
3. Player linking: by name, by shirt number from the lineups, or by a source mapping table? (One proven alias: a player with two different ids.)
4. Dedupe and saving: keep only the latest rating per player and match, or a history? Ratings keep moving after full time (seen in the last 4 polls): when is a rating final?
5. Should the pipeline check that the answer's match id equals the requested id (the adapter does not)?
6. May the stale `RATING_RANGE` comment be fixed in A16?

## Build 31, prompt A17 step 1 of 4: 365Scores adapter, sample study (build_31)

**Environment of this build.** I could run code. I could run ruff 0.17.6 (the lockfile version) and `uv sync --locked` worked, so the full check ran. The package registry was reachable; no other site was tried. No live 365Scores request was made: only the real samples were read.

**What changed.**
- New: `tests/unit/test_scores365_samples_unchanged.py` (2 tests).
- Edited: `tests/unit/conftest.py` gained `SCORES365_SAMPLES` and a session guard, `scores365_sample_guard`, that hashes EVERY file in `tests/fixtures/scores365` (`_notes.md` and any polling files included) before and after the session and fails the session if any hash differs. It reuses the folder-wide hasher of A15 (`hash_rubiscore_samples`, which does not depend on the source), so no hashing code is duplicated. The earlier guards are unchanged.
- Samples: `fixtures_all.zip` extracted over `tests/fixtures/` (see the checksums below).
- Docs: this section only. No source code under `src/`. Not changed: pyproject.toml and every ruff setting, any dependency, any foundation doc, docs/07, `CLAUDE.md`, `tests/contract_kit/runner.py`, the sample tools, any A02 to A15b behavior.

### Sample checksums (SHA-256)

Extraction rule: add new files, overwrite only identical files, never delete or rename. Result:
- Before: 262 files in `tests/fixtures/`. After: 271 files. 9 new, 0 deleted, 0 renamed.
- New: `scores365/fixtures_na_20261211-103835.json`, `scores365/fixtures_na_20261211-104139.json`, `scores365/match_detail_finished_20261211-103835.json`, `-103835-2.json`, `-103836.json`, `-103836-2.json`, `-104008.json`, `-104132.json`, and `tool_tests/HANDMADE_small.har` (the made-up HAR; it is in the owner's git but the zip rule leaves `*.har` out of `build_31.zip`, so it is not in the zip).
- No pre-existing SAMPLE differs: every `.json`, `.html`, `.txt`, polling file and manifest in flashscore, rubiscore and scores365 hashes the same before and after (checked with `join` of the two sorted checksum lists).
- **One pre-existing file differs: `tests/fixtures/scores365/_notes.md`** (13,607 B before, 25,660 B after). It is the sampler's notes, not a sample. I checked byte for byte that the old file is an exact prefix of the new one: the new one only APPENDS the entries of the 8 new samples (the sample tool only appends to this file). Without it the 8 new samples would have no URL. I therefore took the zip's `_notes.md`. If the owner wanted the old one kept, that is a question (see open problems).
- `tests/fixtures/scores365/` holds game data samples after extraction (yes).

Full checksums of `tests/fixtures/scores365/` after extraction (the guard checks they stay like this):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```

## What the 365Scores samples show

Every entry "observed in samples". There are NO 365Scores polling files. All requests are `GET`, status 200, `application/json`, captured from HAR exports. Every `webws.365scores.com` URL carries `appTypeId=5`, `langId` (9 in the 2026-11-29 list, catalogue and standings; 1 in the rest), `timezoneName=Asia%2FCalcutta` and `userCountryId=80`. Times are UTC for captures; `startTime` values are as the data shows them. No file was renamed: the corrected labels are in this table only.

| File | Size | Request (URL pattern from `_notes.md`) | What it holds, by content | Match or date | Useful for |
|---|---|---|---|---|---|
| `live_list_na_20261129-092659.json` | 215,977 B | `webws.365scores.com/web/games/allscores/?...&sports=1&startDate=29/11/2026&endDate=29/11/2026&showOdds=true&onlyMajorGames=true&withTop=true` | **Day list of games** (not a live-only list): 58 games of 2026-11-29 (all `startTime` between 00:00 and 23:00 `+05:30`), plus `competitions` (155), `competitors` (116), `countries`, `sports`. 6 Premier League (id 7) and 4 LaLiga (id 11) games. Mixed states: 36 Scheduled, 13 Final, 1 After Penalties, 3 Halftime, 3 1st Half, 2 2nd Half | 2026-11-29; Arsenal v Manchester City (4741992) is in it, Scheduled | Fixtures, live state (list level) |
| `fixtures_na_20261211-103835.json` | 165,254 B | same `allscores` path, `startDate=07/12/2026&endDate=07/12/2026`, `langId=1` | **Day list of games** of 2026-12-07 (51 games, `startTime` 00:00 to 23:45 `+05:30`): 47 Ended, 3 After Penalties, 1 Cancelled. Only 1 LaLiga game, 0 Premier League | 2026-12-07; holds Atletico Madrid v Real Betis (4750769), Ended 5-6 | Fixtures, final state |
| `fixtures_na_20261211-104139.json` | 145,293 B | `webws.365scores.com/web/standings/?...&competitions=11&live=false&stageNum=1&seasonNum=99` | **Standings** of LaLiga (competition 11, season 99, stage 1): 20 rows; each row has a `nextMatch` game object (one future game per team) | LaLiga table, 2026-12-11 | Not fixtures (only 1 next game per team). Gives the season and stage numbers |
| `unlabeled_unlabeled_20261129-092718.json` | 145,730 B | `/web/standings/?...&competitions=7&live=false&isPreview=true&stageNum=1&seasonNum=132` | **Standings** of the Premier League (competition 7, season 132, stage 1): 20 rows, each with `nextMatch` | PL table, 2026-11-29 | Competition and season identifiers only |
| `unlabeled_unlabeled_20261129-092715.json` | 37,638 B | `/web/competitors/top/?...&limit=100&withSeasons=true&isDashboard=true` | **Catalogue of popular teams**: `sports` (Soccer 1, Cricket 11, Tennis 3), `countries` (35), `competitors` (100: 63 soccer, 34 cricket, 3 tennis) with `id`, `name`, `mainCompetitionId`. No competitions list and no season data despite `withSeasons=true` | none | Team ids only (Arsenal 104, Manchester City 110, Atletico Madrid 134 are in it; Real Betis 146 is not) |
| `match_detail_live_20261129-164915.json` | 87,945 B | `/web/game/?...&gameId=4741992` | **Full game data** of a LIVE game: `game` (status, score, minute, `events`, `members`, both teams' `lineups`, `stages`, venue, officials, a shot chart), `ttl` 5 | Arsenal v Manchester City, 1st Half, 19', 0-0 | Live state, events, lineups |
| `match_detail_live_20261129-164915-2.json` | 19,557 B | `/web/game/stats/?...&games=4741992` | **Match statistics** (88 rows) plus a one-game `games` list (status, score, minute; no events, no members) | same, 1st Half 19' | Live state (light copy); statistics are out of scope (D18) |
| `match_detail_live_20261129-164952.json` | 10,716 B | `/web/news/?...&games=4741992&isPreview=false` | **News** (20 articles: title, url, image, date) | same | Unrelated |
| `lineups_live_20261129-164927.json` | 19,459 B | `lineup-insights-api.365scores.com/api/insights?GameId=4741992&CompetitionId=7&CompetitorId=104&...&Formula=Availability&GamesRange=EntireSeason&LineupKey=...` | **Lineup insights**, NOT the lineup: season availability metrics of Arsenal's players (`Insights`, `Filters`, `StatisticTypes`) | same, Arsenal only | Not lineups. Unrelated to the fallback fields |
| `match_detail_finished_20261211-103835.json` | 134,727 B | `/web/game/?...&gameId=4750769` | **Full game data** of a FINISHED game (same shape as the live one), `ttl` 300 | Atletico Madrid v Real Betis, Ended 5-6 | Final state, events, lineups |
| `match_detail_finished_20261211-103835-2.json` | 20,549 B | `/web/game/stats/?...&games=4750769` | **Match statistics** (90 rows, filters Match, 1st Half, 2nd Half) plus a one-game `games` list | same | Final state (light copy); statistics out of scope |
| `match_detail_finished_20261211-104132.json` | 5,125 B | `/web/game/stats/?...&games=4750769&onlyIsMajor=true` | **Smaller statistics**: 8 rows (Expected Goals, Possession, Shots On Target, Total Shots) plus the one-game list | same | Final state (light copy) |
| `match_detail_finished_20261211-103836.json` | 3,745 B | `/web/bets/teaser/?...&gameId=4750769` | **Odds teaser**: `odds` empty, `games` holds 2 OTHER scheduled games (4750761, 4750760) | not this match | Unrelated |
| `match_detail_finished_20261211-103836-2.json` | 1,451 B | `pbpgenerator.365scores.com/api/playbyplay/getcomments?fixtureid=...&sportifiergameid=4750769&...&onlyPreview=true` | **Play-by-play comments preview**: 3 `Messages` (`Timeline`, `Type`, `TypeName`, `Title`, `Period`...), `UpdateURL` (same feed with `afterItem=105`), `TTL` 86400 | same | Not needed: the game data already has the events |
| `match_detail_finished_20261211-104008.json` | 17,645 B | `/web/games/suggestions/?...&games=4750769&feedBy=1&matchupId=134-146-11` | **Suggested games**: 8 other games, plus the one-game list of 4750769 | same | Unrelated |
| `_notes.md` | 25,660 B | not a response | Sampler notes. It still has an entry for `unlabeled_unlabeled_20261129-092659.json`, a file that does not exist (same URL and time as `live_list_na_20261129-092659.json`, so it was most likely renamed; harmless) | | URLs and headers |

## 365Scores fallback fields: where they sit

Counting method: every count below was made by loading the JSON with `json.load` and counting the list items with `collections.Counter`. The goal and event counts were made a second time by an independent method (a regular expression over the raw text, see EVENTS). Nothing was mapped or converted.

### FIXTURES
- **No sample lists the games of one competition.** The prompt expected one among `fixtures_na_*`, but `fixtures_na_20261211-104139.json` is a standings table, and the standings' `nextMatch` gives only one future game per team. STOPPED here: see questions.
- The day lists (`allscores`, `games[]`) hold fixtures of all competitions for one day; filtering by `competitionId` (7 Premier League, 11 LaLiga, both observed) gives our leagues' games of that day. 2026-11-29 holds 6 PL and 4 LaLiga games; 2026-12-07 holds 1 LaLiga and 0 PL games.
- Per game (keys observed in both day lists): `id` (the 365Scores game id, e.g. 4750769), `competitionId`, `competitionDisplayName` ("Premier League", "LaLiga"), `seasonNum`, `stageNum`, `roundNum` with `roundName` "Round" (PL 12 on 2026-11-29, LaLiga 14 and 15), `stageName` and `groupNum` (only in cup or group games), `startTime` (ISO 8601 with offset, ALWAYS `+05:30`, the `timezoneName=Asia/Calcutta` of the request, e.g. `2026-12-07T01:30:00+05:30`), `homeCompetitor` and `awayCompetitor` (`id`, `name`, `shortName`, `longName`, `score`, `isWinner`, `redCards` only when present), `statusGroup`, `statusText`, `shortStatusText`, `gameTime`, `gameTimeDisplay`, `lineupsStatus` with `lineupsStatusText`. The day of `startDate` is the request time zone's day: all `startTime` values of each list fall between 00:00 and 23:45 `+05:30`.
- The competitions block of a day list gives `currentSeasonNum` and `currentStageNum` per competition (7: season 132 stage 1; 11: season 99 stage 1).
- **Status values seen (exactly as the data shows them).** The day lists have NO `statusId`; only `statusGroup` and the texts:

| `statusGroup` | `statusText` / `shortStatusText` | `gameTimeAndStatusDisplayType` | Where (count) |
|---|---|---|---|
| 2 | Scheduled / Sched. | 0 | 2026-11-29 list (36), standings `nextMatch`, suggestions, bets teaser |
| 3 | 1st Half / 1st Half | 2 | 2026-11-29 list (3), live game data, live stats |
| 3 | Halftime / HT | 1 | 2026-11-29 list (3) |
| 3 | 2nd Half / 2nd Half | 2 | 2026-11-29 list (2) |
| 4 | Final / Final | 1 | 2026-11-29 list (13), `langId=9` |
| 4 | Ended / Ended | 1 | 2026-12-07 list (47), finished game data and stats, `langId=1` |
| 4 | After Penalties / After Penalties | 1 | 2026-11-29 list (1), 2026-12-07 list (3); `gameTime` 125 to 128, `winDescription` e.g. "... has won 3-2 after Penalties", `penaltyScore` on the competitors |
| 4 | Cancelled / Canc. | 1 | 2026-12-07 list (1, competition 321); scores -1 |

  The finished text depends on the language: "Final" with `langId=9`, "Ended" with `langId=1` (same `statusGroup` 4). The game data has `statusId` too: 6 = "1st Half" (live game), 3 = "Ended" (finished game); the game data's `chartEvents.statuses` defines 6 "1st Half" and 8 "2nd Half" (with flags `isNotStarted`, `isFinished`, `isExtraTime`, `isPenalties`, `isAbnormal`). No sample defines the other `statusId` values.
- Scores: `homeCompetitor.score` / `awayCompetitor.score` as floats (`5.0`); a game not started has `-1.0` for both scores and `gameTime -1.0`, `gameTimeDisplay ""`.
- The `winner` field of the games is 0 in all 109 day-list games, finished ones included (`isWinner` on the competitor is the one that is true for Real Betis): `winner` looks unusable, UNVERIFIED.

### LIVE STATE
- Game data (`/web/game/`): `game.statusId`, `statusGroup`, `statusText`, `shortStatusText`, `homeCompetitor.score`, `awayCompetitor.score`, `gameTime` (float minute), `gameTimeDisplay` (text), `preciseGameTime` (`minutes`, `seconds`, `autoProgress`, `clockDirection`) and `stages` (per stage `homeCompetitorScore`, `awayCompetitorScore`, `isEnded`, `isCurrent`, `isLive`).
- Live sample (4741992): statusId 6, statusGroup 3, "1st Half", score 0.0-0.0, `gameTime 19.0`, `gameTimeDisplay "19'"`, `preciseGameTime` 18 min 46 s with `autoProgress: true`; stages HT and "End of 90 Minutes" have -1.0 scores, the stage "Current" has `isLive: true`; `ttl` 5.
- Finished sample (4750769): statusId 3, statusGroup 4, "Ended", 5.0-6.0, `gameTime 90.0`, `gameTimeDisplay ""`, `preciseGameTime` 90:00 with `autoProgress: false`, `justEnded false`; stages HT 2-1, 90 Min. 5-6, Current 5-6 `isEnded`; `ttl` 300.
- The day list and the stats files carry the same `statusGroup`, texts, scores and `gameTime` per game (no `statusId`); in the 2026-11-29 list live games show "12'", "26'", "70'", "71'" and half-time games show `gameTime 45.0`, `gameTimeDisplay "45'"`.
- **Added time of the game clock: not observed** (no live sample in added time). A game not started: `statusGroup` 2, "Scheduled", scores -1.0, `gameTime -1.0` (day list, standings `nextMatch`, suggestions, bets teaser). No game data sample of a game not started.

### EVENTS
- `game.events[]`, one object per event: `competitorId` (the team: equal to `homeCompetitor.id` or `awayCompetitor.id`), `statusId` (the game status at the time: 6 1st half, 8 2nd half), `stageId`, `order` (1..n over all events), `num` (count within the event kind and team), `gameTime` (minute, float), `addedTime` (int), `gameTimeDisplay`, `playerId` (the `id` of an entry in `game.members`, which has `name`, `shortName`, `jerseyNumber`, `athleteId`), `extraPlayers` (list of member ids), `isMajor`, `eventType` (`id`, `name`, `subTypeId`, `subTypeName`), and once `notInPlay: true`.
- Event type codes seen: 1 "Goal" (subtypes 1 "Field Goal", 3 "Penalty"); 2 "Yellow Card" (subtype -1); 1000 "Substitution" (subtype -1); 11 "Goal Disallowed" (subtype 25 "Var", live sample).
- **Assist**: on a goal, `extraPlayers[0]` is the assisting player. 10 of 11 goals have it; the penalty goal has NO `extraPlayers` key at all (yellow cards have none either). Cross-check: the count of `extraPlayers[0]` per player over the 10 goals equals, for all 9 players involved, the lineups' per-player "Assists" stat (type 26), e.g. Pablo Fornals 2. So assists exist in these samples (the prompt and D3 expected them to be absent).
- **Substitution**: `playerId` is the player who comes ON and `extraPlayers[0]` the player who goes OFF. Evidence: for all 9 substitutions `playerId` is a "Substitute" in the lineup and `extraPlayers[0]` a "Starting" player; the lineup entry of the incoming player also has `substitution.playerId` equal to the outgoing player.
- **Added time**: event 22 has `gameTime 90.0`, `addedTime 9`, but `gameTimeDisplay "90'"` (the display does not show the added time); event 21 has `addedTime 5`.
- **Cards**: only yellow cards. A card to a coach exists in the live sample (Mikel Arteta, 14', `notInPlay: true`). No red card, no second yellow, no own goal, no missed penalty in any sample ("Own Goal", "Red Card", "Second Yellow" do not appear anywhere in the game data texts). The day list has a `redCards` count on some competitors (2 games with 1/0).
- **Cancelled goal**: live sample, `eventType` 11 "Goal Disallowed" / "Var" at 10', Arsenal; its `playerId` is missing and `game.members` holds a fake member `{"competitorId": 104, "name": "Goal Disallowed"}` without `id`.
- **Finished match, all event kinds** (22 events): Goal / Field Goal 10, Goal / Penalty 1, Substitution 9, Yellow Card 2.
- **Goal cross-check.** Goals (`eventType.id` 1) per team: Atletico Madrid (134) 5, Real Betis (146) 6, which equals `homeCompetitor.score` 5.0 and `awayCompetitor.score` 6.0 in the same sample and the stage "Current" 5-6 (and the external hint 5-6). Independent method 1: a regular expression `"eventType":\s*\{"id":\s*1,` over the raw text finds 11 (and 9 for id 1000, 2 for id 2). Independent method 2: the sum of the per-player "Goals" stat (type 27) in the lineups gives 5 and 6 (Grimaldo's value is the text "1(1Pk)"). Every goal's `competitorId` equals its scorer's team in `members`. **No mismatch.**
- Live match events (4 events): Goal Disallowed 1, Yellow Card 3 (one to the coach).
- `game.chartEvents` is a SHOT chart (xG, outcome), not the event list: not used.

### LINEUPS
- `game.homeCompetitor.lineups` and `game.awayCompetitor.lineups`: `status` ("Confirmed" in both samples), `formation` (e.g. "4-4-2"), `hasFieldPositions`, `members[]`.
- Each lineup member: `id` (member id; name and shirt number are NOT here: they are in `game.members[]` with the same `id`, which has `name`, `shortName`, `jerseyNumber`, `competitorId`, `athleteId`), `status` with `statusText` (1 "Starting", 2 "Substitute", 3 "Missing", 4 "Management"), `position` (`id`, `name`: 1 Goalkeeper, 2 Defender, 3 Midfielder, 4 Attacker, 0 Management), `formation` (detailed role, e.g. "Centre Back"; missing on one "Missing" player), `yardFormation`, `ranking`, `stats`, `substitution` (on players who came on: `playerId` of the player replaced, `time`, `eventOrder`), `injury` (on "Missing" players).
- Team side comes from which competitor block holds the lineup (the lineup member's own `competitorId` was 0 for the coaches).
- Finished sample: per team 11 Starting, 12 Substitute, 2 Missing, 1 Management (26 each). Live sample: Arsenal 11 / 9 / 3 / 1 (24), Manchester City 11 / 9 / 2 / 1 (23). Every lineup id is found in `game.members`. **Lineups exist in the live and in the finished game data.** The day list has `lineupsStatus` 1 "Injury Report", 2 "Probable Lineups", 3 "Lineups" or absent: a game data sample with a probable (not confirmed) lineup is not observed.
- `lineups_live_20261129-164927.json` is NOT a lineup (see the table).

### DELTA MECHANISM
- **No sample was requested with a `lastUpdateId` parameter**: none of the 17 URLs in `_notes.md` has it. Every `webws` answer has `requestedUpdateId: -1`, a `lastUpdateId` (e.g. 5855999689) and a `ttl` (seconds: 5 for the live game and the live day list, 10 for stats, 300 for the finished game, standings and the 2026-12-07 list, 600 for suggestions). The bets teaser has none of the three.
- So the delta form was NOT observed and cannot be compared. Every sample is a full response. The play-by-play feed has its own paging (`UpdateURL` with `afterItem=105`), also not needed.
- **Recommendation:** the adapter uses the request WITHOUT `lastUpdateId` (the full response). Size of the full form: 87,945 B for a live game, 134,727 B for a finished game, 165,254 B and 215,977 B for day lists. At one game request per minute per live match this is about 5 to 8 MB per hour per match; acceptable for 50 users, a decision for step 2. `ttl` may be a hint for the poll interval, UNVERIFIED.

### Parameters bound to a season or stage
- `seasonNum=132`, `stageNum=1` with `competitions=7`: `unlabeled_unlabeled_20261129-092718.json` (PL standings).
- `seasonNum=99`, `stageNum=1` with `competitions=11`: `fixtures_na_20261211-104139.json` (LaLiga standings).
- `matchupId=134-146-11` (home team id, away team id, competition id): `match_detail_finished_20261211-104008.json`.
- The game data URLs (`/web/game/?gameId=`) and the day lists (`startDate`, `endDate`) carry no season or stage parameter; the season and stage appear only inside the data (`seasonNum`, `stageNum`, `roundNum`, and `currentSeasonNum` / `currentStageNum` in the competitions block).
- `lineup-insights-api` uses `CompetitionId`, `CompetitorId` and a `LineupKey` (a hash), not a season.

### Not observed in samples
Game data of a game not started; half time in game data (only in the day list); 2nd half, extra time and penalties in game data; added time of the live game clock; postponed, abandoned, suspended, delayed or interrupted; red card, second yellow, own goal, missed penalty; a lineup that is probable or not published in game data; `statusId` values other than 3 and 6 (8 only as an event status); a response to a `lastUpdateId` request; any error or block answer; any 365Scores polling series; a list of one competition's games.

### Memory and time of reading
Measured with `tracemalloc` and `time.perf_counter` around `json.loads` of the bytes (Python 3.12, this container, one run each):
- `match_detail_finished_20261211-103835.json` (134,727 B, the largest game data sample): 7.3 ms, 0.52 MB held after parsing, 0.66 MB peak.
- `live_list_na_20261129-092659.json` (215,977 B, the largest file): 8.3 ms, 0.49 MB held, 0.93 MB peak.

## A17 step 1: sample study

### Real output of the full check
The exact line of FORMATTING RULES rule 4, run once in the project folder after the last change (`uv run ruff format .` was run after every code change and changed nothing):
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages  -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     313 files already formatted
uv run mypy .                    Success: no issues found in 295 source files
uv run pytest                    4304 passed, 88 skipped in 66.15s
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
```
- Before this step (build 30's log): 4263 passed, 88 skipped, 39 errors. The 39 errors were the missing `HANDMADE_small.har`; that file came with `fixtures_all.zip` this time, so those 39 tests now pass. 4263 + 39 + 2 new = 4304. No new skip.
- The 88 skips are all in `tests/integration`: 84 need `TEST_DATABASE_URL`, 4 are opt-in smoke tests. No unit test and no real-sample test skipped.
- In a clean unzip of `build_31.zip` (no `*.har`), the same 39 tests error as in builds 25 to 30; the owner's copy of the HAR stays when extracting over the folder.
- `samples check` for scores365: 15 real samples, 0 polled; the two `unlabeled_unlabeled_*` files are still listed as unlabeled with TODO (they were not renamed, by rule).
- Service: `PORT=18080 uv run python -m fanfeed` answered `GET /health` with 200 (`"status":"ok"`, database `not_configured`).

### What was NOT verified
- That the HAR-saved bodies are byte-for-byte what came over the wire (note in `_notes.md`).
- What `lastUpdateId` requests return (never captured); whether `ttl` is a poll hint.
- The meaning of `statusId` values other than 3, 6 and 8, and of `statusGroup` beyond the pairs seen.
- That `extraPlayers[0]` on a goal is always the assist (it matched the "Assists" stat in the one finished match; not checked on more matches).
- Whether the day list's `onlyMajorGames=true` ever leaves out a Premier League or LaLiga game.
- Whether the same request without the browser headers works (`_notes.md` "Headers that were needed" is empty for every entry).
- Any live request; the site's terms and robots rules (empty in `_notes.md`).

### Decisions and assumptions
- Took the zip's `_notes.md` over the old one because the old one is an exact byte prefix (append only). Proposal, owner may object.
- Did not put `HANDMADE_small.har` into `build_31.zip` (zip rule: no `*.har`), although it is in the working copy and in the owner's git.
- Recommend the full request form (no `lastUpdateId`) and the `/web/game/?gameId=` game data as the one source of live state, events and lineups; the day list (`/web/games/allscores/`) is the candidate for fixtures. Proposals for step 2.
- The sample guard reuses `hash_rubiscore_samples` instead of a copy of it.

### Open problems
- No sample of a competition's games list: fixtures for a whole season or for days far ahead are not covered. Only day lists (one day per request) are observed.
- No game data sample of a game not started, at half time, in the 2nd half, in added time, or postponed.
- `langId` differs between captures (9 and 1) and changes the status texts; the request configuration must pick one.
- `_notes.md` keeps a stale entry for `unlabeled_unlabeled_20261129-092659.json` (the file does not exist).

### Questions for step 2 (request configuration)
1. Fixtures: may step 2 use the day list `/web/games/allscores/` one day per request (filtered by competition 7 and 11), or will you capture a list of a competition's games (for example from the competition's fixtures page on 365Scores) first? This blocks the fixtures request.
2. Which `langId` (1 or 9) should the configuration use? (1 gives "Ended", 9 gives "Final".)
3. Keep `timezoneName=Asia/Calcutta` and `userCountryId=80` as captured, or should another time zone be used? (`startTime` follows it.)
4. Is `onlyMajorGames=true` acceptable, or should the request leave it out (not observed)?
5. Can you capture, if possible, a game data sample before kickoff and one at half time of a PL or LaLiga game (optional, for A17a)?

## A17 step 1 summary
Samples extracted (8 new 365Scores samples, `_notes.md` extended by append, no sample changed), all 15 samples classified, the fallback fields located in the game data and the day lists, a session guard for the 365Scores folder added, full check green. Fixtures of a whole competition have no sample: question 1.

## A17 step 2: request configuration (build_31)

**Environment of this build.** I could run code and ruff, but NOT the project's own environment: this container had no package access, so `uv sync --locked` failed (could not download `mypy==2.4.1`: DNS error) and the project `.venv` could not be built. I used the container's own Python 3.13, its ruff 0.16.9 (the lockfile pins 0.17.6, so a format difference is possible), its mypy and pytest, and a stand-in `structlog` module kept OUTSIDE the project (in the scratchpad) so the new unit tests could import `fanfeed.sources.fetch`. fastapi, curl_cffi, selectolax and psycopg were missing, so the full suite could not run. No internet and no live 365Scores request: only the real samples were read.

**What changed.**
- New: `src/fanfeed/sources/scores365/request_config.py` (typed, immutable configuration and three small pure functions: `format_day`, `build_day_url`, `build_game_url`).
- New: `tests/unit/test_scores365_request_config.py` (39 tests).
- Edited: this file only. Nothing else. No dependency, no ruff setting, no earlier behavior, no sample, no registry entry, no adapter, no reader.

### What is built and where each value came from
Everything is a `GET` on `https://webws.365scores.com`, the full form WITHOUT `lastUpdateId` (the step 1 decision: no sample has it, so the delta form was never observed).

| Request | URL pattern | Source in `_notes.md` |
|---|---|---|
| (a) games of ONE competition | **Not built.** No sample shows a URL for it (the only competition level samples are standings tables). Asked in the report. | none |
| (b) games of ONE DAY | `{base}/web/games/allscores/?appTypeId=5&langId=1&timezoneName=Asia%2FCalcutta&userCountryId=80&sports=1&startDate={dd/mm/yyyy}&endDate={dd/mm/yyyy}&showOdds=true&onlyMajorGames=true&withTop=true` | observed in samples: entry `fixtures_na_20261211-103835.json` (2026-12-07); the `live_list_na_20261129-092659.json` URL is the same with `langId=9` |
| (c) FULL DATA of ONE GAME | `{base}/web/game/?appTypeId=5&langId=1&timezoneName=Asia%2FCalcutta&userCountryId=80&gameId={game_id}` | observed in samples: entries `match_detail_finished_20261211-103835.json` (4750769) and `match_detail_live_20261129-164915.json` (4741992) |

- Leagues (our keys are the ones seeded in the core tables migration, as in the Flashscore configuration): `premier-league` = competition id `7`, `la-liga` = competition id `11`. Observed in samples: `competitionId` and the `competitions` block of both day lists, and `competitions=7` / `competitions=11` in the standings URLs. The competition id is NOT part of the two URLs: a day list holds every competition of the day, so step 3 picks the leagues out of the answer by this id.
- Day input: a `date` or text `YYYY-MM-DD` (a real calendar day), written as `dd/mm/yyyy` (slashes not encoded) for both `startDate` and `endDate`, as both samples show. The day is the day in the configured time zone.
- Game id: digits only (all samples: 7 digits; length not enforced).
- Fixed choices where step 1 left questions open (all UNVERIFIED choices, the owner has not answered): `langId=1` (the majority of the samples; gives "Ended"), `timezoneName=Asia/Calcutta`, `userCountryId=80`, `onlyMajorGames=true` kept as captured, `appTypeId=5`.
- Headers (after A06's cleaning): `accept: */*`, `cache-control: no-cache`, `origin: https://www.365scores.com`, `pragma: no-cache`, `priority: u=1, i`, `referer: https://www.365scores.com/`. A test checks that each of them has this exact value in ALL `webws.365scores.com` entries of `_notes.md` (14 entries). Left out: `accept-language` (3 different values; `langId` fixes the language) and everything A06 drops (`accept-encoding`, `user-agent`, `sec-*`, pseudo-headers). No cookie, set-cookie or authorization. No header looks like a token or session value, so there is no header question. UNVERIFIED: whether the site needs any of them (the "Headers that were needed" field is empty everywhere).
- Not used: the `lineup-insights-api` and `pbpgenerator` hosts (their URLs hold a `LineupKey` hash and a `fixtureid` that we cannot build; not needed, the game data already has lineups and events), `/web/game/stats/`, `/web/news/`, `/web/bets/teaser/`, `/web/games/suggestions/`, `/web/standings/`, `/web/competitors/top/`.

### Season-bound parameters (one named place)
`SEASON_BOUND_PARAMETERS` in `request_config.py`: Premier League season 132 stage 1, LaLiga season 99 stage 1. The comment says they change each season. Observed in samples: the two standings URLs (`seasonNum=132&stageNum=1` with `competitions=7`, `seasonNum=99&stageNum=1` with `competitions=11`), and the same numbers are `currentSeasonNum` / `currentStageNum` in the day lists' `competitions` block and `seasonNum` / `stageNum` of every Premier League and LaLiga game. **UNVERIFIED stability**: how long they stay valid, when they change, whether the stage changes inside a season. `matchupId=134-146-11` (home id, away id, competition id) appears only in the suggestions sample and is not used.
- **Important:** neither the day list URL nor the game data URL carries a season or stage parameter (observed). So these values are NOT in any URL built in this step, and the prompt's test "change the value and see the URL change" cannot apply. The tests instead check: the entries are read only through the configuration object (a copy with other numbers answers with them), no built URL has `seasonNum`, `stageNum`, `competitions` or `matchupId`, and the numbers are written in ONE module only. If the owner wants the numbers inside a URL (a standings or competition request), that needs a sample (question 1 below).
- **What the adapter will do when one goes stale (planned for steps 3 and 4, not built here):** the readers compare the `seasonNum` / `stageNum` of the league's games (and the `currentSeasonNum` of the day list's `competitions` block) with this place. Games of the league found but with another season: a typed changed-format error. No game of the league at all on a day where the other source has games: a typed empty-result error. Either way the fallback fails loudly instead of returning wrong data, and the fix is changing ONE value (and the stage if needed) in `SEASON_BOUND_PARAMETERS`.

### Real output of checks
Run in this container with the tools named above (see "Environment of this build"):
```
sha256 of tests/fixtures/scores365/* before vs after: IDENTICAL (16 lines each, diff empty)
ruff format .          315 files left unchanged   (ruff 0.16.9, run after the last code change)
ruff check .           All checks passed!
mypy (2 new files)     Success: no issues found in 2 source files
pytest (new file)      39 passed          (with the stand-in structlog)
pytest (new file + step 1 sample test)  41 passed (the first draft of one of my tests matched the word "requests" in a comment; fixed)
```
**NOT run (could not): `uv sync --locked`, the full `uv run mypy .`, the full `uv run pytest` (so the earlier 4304 passed / 88 skipped is NOT re-confirmed), `uv run python -m fanfeed.tools.samples check`, and the `/health` start of the service.** The owner runs the full check line (owner steps below). Expected: 4304 + 39 = 4343 passed, 88 skipped (an expectation, not a result).

Sample checksums before and after are identical for all 16 files of `tests/fixtures/scores365/` (same list as in the A17 step 1 section above). The earlier guard `scores365_sample_guard` and the step 1 tests are unchanged.

### What was NOT verified
- That any URL works on the live site, and that the site accepts these headers or a request without them.
- That the stored form (no `lastUpdateId`) returns the full answer for these exact URLs (the same form as every sample).
- That `langId=1`, `Asia/Calcutta`, `userCountryId=80`, `onlyMajorGames=true` are right for production (owner questions of step 1, still open).
- That the season and stage numbers stay valid (UNVERIFIED), and that the day list lists every league game with `onlyMajorGames=true`.
- Anything of the full check listed as NOT run above.

### Decisions and assumptions
- Skipped (a): no sample URL. The day list (b) can cover fixtures day by day.
- Cross-source import avoided: the league keys are defined again in this module with a comment pointing to the migration, and a test checks both are seeded in it. (Flashscore's configuration does the same.)
- The headers include `origin` and `referer` because every entry has the same plain site value; they are constants of the page, not session values.
- Pure builders take the configuration as a default argument, as the Flashscore and Rubiscore ones do, so tests build changed copies with `dataclasses.replace`.

### Open problems
- The owner's step 1 questions 2 to 4 (language, time zone, `onlyMajorGames`) are answered by "as captured" only as a working assumption.
- No sample for the games of one competition, so no season-long fixtures; day by day is all that is covered.
- The `_notes.md` stale entry for `unlabeled_unlabeled_20261129-092659.json` is still there (harmless; the header test counts its URL like the other 13).

### Owner's full check and the fix (same build)
The owner ran the rule 4 line on Windows (Python 3.13.18). Real output: `uv sync --locked` ok, `ruff check` All checks passed, `ruff format --check` 326 files already formatted, `mypy` no issues in 297 source files, `pytest` **1 failed, 4340 passed, 90 skipped**, `samples check` not reached (the `&&` chain stopped at pytest). The one failure: `test_flashscore_kickoff_invariants.py::test_other_time_parsing_in_src_is_only_for_sample_file_names_and_har_files`. It lists every `src/` file that calls `fromisoformat` or `strptime`, and my `format_day` called `date.fromisoformat`. Cause: my mistake, I did not run that test.
- Fix: `format_day` no longer parses with `fromisoformat`. It matches `YYYY-MM-DD` with a regular expression and builds `date(year, month, day)`; an impossible day (month 13, 30 February) still raises `InvalidDayError`. The guard test was NOT changed or weakened.
- After the fix, in this container: `ruff format --check` 315 files already formatted, `ruff check` passed, `mypy` on the file passed, `test_scores365_request_config.py` plus `test_flashscore_kickoff_invariants.py` 85 passed.
- Skip count: the owner saw 90 skipped, my expectation was 88; the 2 extra skips are in `test_flashscore_determinism.py` (two `s` in the owner's output), a file this step did not touch. Not investigated; UNVERIFIED cause.
- The full check must be run again by the owner on this zip (including `samples check`, which did not run).

## A17 step 2 summary
Request configuration for 365Scores added: the day list and the one-game data request, two leagues (competition ids 7 and 11), headers, and ONE place for the season and stage numbers. The competition games request has no sample and was skipped. Full check NOT run here (no package access): the owner runs it.

## A17 step 3: games list reader (build_31)

**Environment of this build.** I could run code and ruff (0.17.6, the lockfile version, Python 3.13.18). `uv sync --locked` worked (the package registry was reachable); no other site was tried. No live 365Scores request was made: only the real samples were read.

**What changed.**
- New: `src/fanfeed/sources/scores365/answer_format.py` (the shared, format-only helpers: decode the body once, the top level must be an object, small typed getters, and `AnswerHeader` with `lastUpdateId`, `requestedUpdateId`, `ttl`). Step 4 reuses it.
- New: `src/fanfeed/sources/scores365/games_reader.py` (`read_games`, `RawGames`, `RawGameEntry`, `RawGameTeam`).
- New: `tests/unit/test_scores365_games_reader.py` (45 tests).
- Edited: this file only. Not changed: any dependency, pyproject.toml and every ruff setting, the A17 step 2 configuration, any sample, the sample tools, `tests/contract_kit/runner.py`, docs/07, CLAUDE.md, any earlier behavior. No adapter, no registry entry, no mapping, no game detail code.

### Which lists the reader covers
- **Day lists: yes, both samples** (`live_list_na_20261129-092659.json`, 58 games; `fixtures_na_20261211-103835.json`, 51 games). They have the SAME layout, so there is ONE reader. Observed: same first keys in the same order (`lastUpdateId`, `requestedUpdateId`, `ttl`, `summary`, `sports`, ...), `games` is a list of objects, every game has `id`, `competitionId` and `startTime`.
- **Competition list: NO sample exists** (step 1 and step 2 said so). The reader is not built or tested for it, and whether it would have the same layout is UNVERIFIED. Asked below.

### The raw fields and where each sits (all "observed in samples")
Top level of the answer: `lastUpdateId` (5843455760 and 5855999659), `requestedUpdateId` (-1 in both), `ttl` (5 and 300). Each is read as a whole number, as written (None if missing).

In `games[]` (counts are over the 109 games, 58 + 51): `id` (109), `competitionId` (109), `competitionDisplayName` (109), `seasonNum` (108), `roundNum` (89, missing in cups), `roundName` (109, always "Round"), `stageNum` (106), `stageName` (24), `groupNum` (38), `groupName` (13, only in the 2026-12-07 list), `legNum` (7), `startTime` (109, TEXT such as `2026-11-29T22:00:00+05:30`, kept as text), `statusGroup`, `statusText`, `shortStatusText`, `gameTimeAndStatusDisplayType`, `gameTime` (a float), `gameTimeDisplay`, `justEnded` (109 each), `winner` (109, always 0), `winDescription` (8), `lineupsStatus` and `lineupsStatusText` (84), `isHomeAwayInverted` (false in 109) and `homeAwayTeamOrder` (0 in 109), kept raw and NOT interpreted.
In `games[].homeCompetitor` / `awayCompetitor`: `id`, `name`, `score` (float), `isWinner` (109 each), `shortName`, `longName`, `symbolicName` (some), `penaltyScore` (floats, 4 games), `redCards` (13 games).
Values stay as written: `5.0` stays a float, `-1.0` stays `-1.0`, text is not trimmed. A key that is missing, or has another type than observed, gives None (the samples have no `null`). No `statusId` exists in the day lists, so there is no such field. NOT read on purpose: the many `has...` flags, `sportId`, `showCountdown`, `aggregateText`/`shortAggregateText`, the competitor colours, counts and images.

### What the reader does (five lines)
1. Input: the A06b `RawResponse` of a day list; it decodes the body once (`json.loads`), no other copy.
2. Output: `RawGames` = `entries` (tuple of `RawGameEntry`, source order, `position` 0, 1, 2...), `header` (`AnswerHeader`), `skipped_markers`.
3. Markers: an item of `games` that is not an object with a whole-number `id` is only counted (UNVERIFIED rule: the samples hold 0 such items).
4. Raises `SourceFormatError` (through `changed_format`, no body in the text, no `__cause__`/`__context__`) only for: not JSON text (also not UTF-8 or nested too deeply), a top level that is not an object, no `games` list. `games: []` is understood and empty; a missing `games` key raises (UNVERIFIED how the site answers a day without games).
5. Odd in the samples: see "Things to know" below.

### Things to know (found while reading the samples)
- **No finished or live game of our Premier League (competition id 7) is in any list.** All 6 PL games of 2026-11-29 are "Scheduled" and 2026-12-07 has none. The PL games checked by hand are therefore three scheduled ones, and the prompt's finished/live coverage is met with LaLiga (finished, scheduled) and with live games of other competitions (marked below).
- **Other competitions are also called "Premier League" in `competitionDisplayName`**: id 42 (the first game of the 2026-12-07 list: Beitar Jerusalem v Hapoel Beer Sheva), id 5799 (Hong Kong), id 7298 (Taiwan). Only the id is safe: the adapter must pick our leagues by `competitionId` 7 and 11, never by name.
- `seasonNum` is missing in 1 game (cancelled friendly, id 4905314), `stageNum` in 3, `roundNum` in 20: cup and friendly games.
- `winner` is 0 in all 109 games, `isWinner` is true for the winner and false for both sides in live and scheduled games. In the 2026-12-07 penalty game 4905511 `score` is 0.0-0.0 with `penaltyScore` 2.0 each and `isWinner` true for the HOME side (win text "Italy U17 has won 3-2 after Penalties"): the penalty scores do not match the text. Not judged here; a question for A17a.

### Hand-checked games (expected values written from the sample files, in `tests/unit/test_scores365_games_reader.py`)
Position is the 0-based index in `games`.
- `live_list_na_20261129-092659.json`: 0 Austria Lustenau v Rapid Vienna (first, Final 2-3); 10 Real Madrid v Alaves (LaLiga, Final 1-2, one red card); 12 Velez Sarsfield v Independiente (After Penalties, 1-1, pens 1-3); 14 Taichung v Leopard Cat FC (LIVE 2nd Half 70', 1-1); 16 Hong Kong FC v Hong Kong Rangers (Halftime 45', 0-0); 21 Slavia Praha II v Arsenal Ceska Lipa (LIVE 1st Half 12', 0-0); 27 Everton v Liverpool, 38 Sunderland v Tottenham, 53 Arsenal v Manchester City (all Premier League id 7, Scheduled); 28 Valencia v Osasuna and 46 Deportivo A Coruna v FC Barcelona (LaLiga, Scheduled); 57 KF Egnatia v Af Elbasani (last).
- `fixtures_na_20261211-103835.json`: 0 Beitar Jerusalem v Hapoel Beer Sheva (first, competition 42); 8 Atletico Madrid v Real Betis (LaLiga, Ended 5-6); 30 Oita Trinita v Kumamoto (Cancelled, no seasonNum); 50 Al Sadd v Quwa Al Jawiya (last, group "West region").
- LaLiga: 3 games in full (finished, scheduled, scheduled) plus Atletico v Betis (finished). Premier League: 3 in full, all scheduled (no other state exists). Live games exist only for other competitions (3 checked). Each game is checked in full (all fields of the entry and both teams).

### Memory and time (largest list, `live_list_na_20261129-092659.json`, 215,977 B, 58 games)
Measured here with `time.perf_counter` (best of 5) and `tracemalloc` (one run): **3.0 ms, peak 0.92 MB, 0.07 MB held** after the call (the entries only). The other list (165,254 B): 2.2 ms, 0.54 MB peak. No regex in the reader.

### Real output of checks
```
sha256 of tests/fixtures/scores365/* before vs after: IDENTICAL (16 files, diff empty)
uv sync --locked                       ok
uv run ruff check .                    All checks passed!
uv run ruff format --check .           318 files already formatted (ruff 0.17.6, after the last code change)
uv run mypy .                          Success: no issues found in 300 source files
uv run pytest                          4349 passed, 88 skipped, 39 errors
uv run python -m fanfeed.tools.samples check   No rule violations (exit 0, run on its own)
service start + GET /health            200
new tests only                         45 passed
```
**The 39 pytest errors are not from this step.** All 39 are `FileNotFoundError: tests/fixtures/tool_tests/HANDMADE_small.har` in `test_samples_save.py`, `test_samples_inspect.py`, `test_samples_request_and_check.py` and `test_samples_poll.py`: the zip rule leaves `*.har` out (step 1 said so), so that made-up HAR is absent from my copy. It is in the owner's git, so the owner's run should not have them. UNVERIFIED here: those 39 tests were not run with the file. Because pytest did not exit 0, the `&&` chain stopped before `samples check`, so I ran it separately.
A mutation check: swapping `homeCompetitor` and `awayCompetitor` in the reader made 17 of the 45 tests fail; reverted.

### What was NOT verified
- That the 39 HAR-dependent tests pass (see above), and the skip count on the owner's machine (88 here).
- That a competition list (games of one competition) has the day list layout: no sample.
- What `statusGroup`, `gameTimeAndStatusDisplayType`, `winner`, `isWinner` (draws), `legNum`, `isHomeAwayInverted`, `homeAwayTeamOrder` mean beyond what the samples show. Nothing is interpreted here.
- That a day without games answers `games: []` (it would be understood) and not a missing key (it raises).
- Any live request, and whether `onlyMajorGames=true` hides league games (step 2 open question).

### Decisions and assumptions
- One reader for both day lists; a competition list gets its own reader only if a sample shows another layout.
- `answer_format.py` is separate from the games part, so the game detail reader of step 4 reuses the decoding, getters and `AnswerHeader`. The getters are written again here (as Flashscore and Rubiscore do) instead of importing from `rubiscore`, to keep sources independent.
- A wrong type gives None, as in the Rubiscore reader; separating "missing" from "wrong type" is A17c.
- `lineupsStatus*`, `isHomeAwayInverted`, `homeAwayTeamOrder` and `winner` are read raw because step 1 listed them and later steps may need them.
- Skipped-marker rule (object without a whole-number `id`) is a guess, UNVERIFIED.

### Open problems
- Same as step 2: language, time zone and `onlyMajorGames` choices are still working assumptions.
- The `_notes.md` stale entry for `unlabeled_unlabeled_20261129-092659.json` is still there (harmless).

### Questions that block the next step (the game detail reader)
None blocks it: the `/web/game/` samples exist (live 4741992, finished 4750769) and `answer_format.py` is ready. Open for later: (1) is there a way to capture one competition's games list (a URL), or are day lists enough? (2) the penalty score oddity of game 4905511 for A17a.

## A17 step 3 summary
`read_games` reads the `games` list of a 365Scores day list as raw entries (source order, positions, values exactly as written) with the top-level `lastUpdateId`, `requestedUpdateId`, `ttl` and a count of skipped markers; shared format helpers are in `answer_format.py`. Both day-list samples share one layout; no competition-list sample exists. 45 new tests pass; 3.0 ms and 0.92 MB peak on the largest list. 39 existing tests error here only because the made-up HAR is left out of the zip.

## A17 step 4 part 1: game detail reader, game and events (build_31)

**Environment of this build.** I could run code and ruff, but NOT the full check: ruff was 0.16.9 (the lockfile has 0.17.6) and this container has no network for installs, so `uv sync --locked` FAILED (DNS error fetching `psycopg`), and `pytest-asyncio`, `fastapi`, `structlog`, `curl_cffi`, `selectolax`, `psycopg`, `tenacity` are not installed. No live 365Scores request was made: only the real samples were read.

**What changed.**
- New: `src/fanfeed/sources/scores365/game_detail_reader.py` (`read_game_detail`, `RawGameDetail`, `RawGameDetailGame`, `RawGameEvent`, `RawPreciseGameTime`, and the shared helpers `find_game` and `member_names` for the lineup reader of part 2).
- New: `tests/unit/test_scores365_game_detail_reader.py` (36 tests).
- Edited: this file only. Not changed: pyproject.toml and every ruff setting, any dependency, the step 2 and 3 code, `answer_format.py`, `tests/contract_kit/runner.py`, any foundation doc, docs/07, `CLAUDE.md`, any sample.
- Not built (by rule): lineups, mapping, minute parsing, status or score handling, records, adapter, registry entry.

### Raw fields and where each sits (all "observed in samples" unless marked)
The answer is ONE JSON object: `lastUpdateId`, `requestedUpdateId`, `ttl`, `game`, `sports`, `countries`, `competitions`.
- Top level: `lastUpdateId` 5855999689 / 5844034240, `requestedUpdateId` -1, `ttl` 300 / 5 (finished / live).
- `game`: `id`, `competitionId`, `competitionDisplayName` (here "Spain, LaLiga" and "England, Premier League", not "LaLiga" as in the day lists), `seasonNum`, `stageNum`, `roundNum`, `roundName`, `startTime` (text, `+05:30`), `statusId` (3 and 6), `statusGroup`, `statusText`, `shortStatusText`, `gameTimeAndStatusDisplayType`, `justEnded`, `gameTime` (float), `gameTimeDisplay` (text), `preciseGameTime` (`minutes`, `seconds`, `autoProgress`, `clockDirection`), `isHomeAwayInverted`, `homeCompetitor` / `awayCompetitor` (`id`, `name`, `shortName` (missing for Arsenal), `longName`, `score` (float), `isWinner`).
- `game.events[]`: `order`, `num`, `eventType` (`id`, `name`, `subTypeId`, `subTypeName` when present), `competitorId` (a team id, not a side), `statusId`, `stageId`, `gameTime` (float), `addedTime` (whole number), `gameTimeDisplay`, `gameTimeAndStatusDisplayType`, `playerId`, `extraPlayers` (list of member ids, 19 of 22 finished events, none in the live sample), `isMajor`, `notInPlay` (1 event).
- `game.members[]`: `id`, `name` (names are only here; the reader puts the member name next to each id by exact `id` match).
- Not read, on purpose: `game.stages` (score per period), `chartEvents`, lineups under each competitor, everything else. `penaltyScore`, `redCards`, `symbolicName`, `stageName`, `groupNum`, `legNum` are NOT in the game data samples (UNVERIFIED for game data), so they stay None or are not read.
- Skipped markers: 0 in both samples. The marker rule (an item of `events` that is not an object with an `eventType` object with a whole-number `id`) is UNVERIFIED, a guess.

### Hand-checked events (read from the sample files, not from the reader)
Finished game 4750769, `game.events[n]` (n counted from 0): [0] goal 6' Atletico (134), Marc Pubill, assist Lee Kang-in; [6] substitution 56' Koke on, Pablo Barrios off; [16] yellow card 78' Betis (146) Marc Bartra, no `extraPlayers`; [17] penalty goal 81' (subtype 3) Alex Grimaldo, no `extraPlayers`; [20] yellow card `gameTime` 90.0 `addedTime` 5 Dani Ceballos; [21] last event, goal `gameTime` 90.0 `addedTime` 9 Abde Ezzalzouli, assist Antony. Live game 4741992: [0] "Goal Disallowed" / "Var" 10' Arsenal, no player; [3] yellow card 14' Mikel Arteta with `notInPlay: true`. Each is a full-equality test with a comment on where it was read.

### Goal counts versus the score (independent count on the raw text)
Finished game: events with `"eventType":{"id":1,` per team: Atletico Madrid (134) 5, Real Betis (146) 6. Same sample's scores 5.0 and 6.0, and the external hint (Atletico 5, Betis 6, hint only). **No mismatch.** Event counts by `"eventType":` markers in the raw text: 22 and 4, equal to the reader's counts. Event type codes seen with counts: finished 1 Goal 11 (10 subtype 1, 1 subtype 3), 1000 Substitution 9, 2 Yellow Card 2; live 11 Goal Disallowed 1, 2 Yellow Card 3.

### Memory and time of reading (Python 3.13.18, this container)
`read_game_detail` on the largest game data sample, `match_detail_finished_20261211-103835.json` (134,727 B): 1.2 ms median of 20 runs, 0.64 MB peak (`tracemalloc`, includes the one JSON decode), 0.023 MB held by the result. Live sample (87,945 B): 0.7 ms, 0.41 MB peak. (Step 1's 7.3 ms was measured on Python 3.12 in another container: not comparable.)

### Checks that ran here (real output)
```
uv sync --locked               FAILED: DNS error downloading psycopg (no network in this container). NOT run.
ruff check .  (0.16.9)         All checks passed!
ruff format . (0.16.9)         320 files left unchanged (after the last change)
mypy (2 new files only, --ignore-missing-imports)   Success: no issues found in 2 source files
pytest tests/unit/test_scores365_game_detail_reader.py   34 passed, 2 failed
```
The 2 failures are the two `async` replay tests: `pytest-asyncio` is not installed here (the same happens to the 2 identical tests of the games reader). I ran both coroutines by hand with `asyncio.run`: both passed. The run used throw-away import stubs for the uninstalled packages, kept outside the project. The full unit suite, `mypy .`, `ruff format --check .` with ruff 0.17.6, the `samples check` and the `/health` start were NOT run.
- Sample checksums before and after (all 16 files in `tests/fixtures/scores365/`, `.gitkeep` included): identical (`diff` empty). They match the list in "A17 step 1".

### What was NOT verified
- The full check (rule 4) and the service start with `/health`: NOT run, see above. The owner runs the rule 4 line.
- ruff 0.17.6 formatting (0.16.9 was used; both formatted the files the same way as far as the 320 unchanged files show).
- `extraPlayers[0]` as the assist on more matches; `notInPlay`, `num` and `stageId` meanings; `clockDirection`.
- Anything on a game not started, at half time, or in the 2nd half in game data; whether `events` is absent for a game not started.

### Decisions and assumptions
- Names come from `game.members` by exact id match (an id-to-name lookup, no other mapping). The reader returns no member list of its own; the lineup reader will use `find_game` and `member_names`.
- `RawGameTeam` of step 3 is reused for the two competitors; `_side` builds it (the step 3 helper `_team` is private and step 3 code was not touched).
- A missing `events` list raises the changed-format error (as `read_games` does for `games`); an empty list gives no events. `game` without a whole-number `id` raises.
- `eventType` without a whole-number `id` makes an item a skipped marker (UNVERIFIED guess).

### Open problems
- `competitionDisplayName` differs between game data ("Spain, LaLiga") and day lists ("LaLiga"): A17a must not match on it.
- `game.stages` (HT, 90 Min., Current scores) is not read; A17a may want it.

### Questions that block the next part (the lineup reader)
None. Open for later: should `game.stages` be read raw in part 2?

## A17 step 4 part 1 summary
`read_game_detail` reads a 365Scores game data answer into a raw game entry, raw events in source order (positions, values exactly as written, player names beside ids) and the three top-level values, counting skipped markers. 22 and 4 events match an independent text count; goals 5 and 6 match the score. 36 new tests (34 ran here, 2 async ones checked by hand); the full check was NOT run here.

## A17 step 4 part 2a: lineup reader (build_31)

**Environment of this build.** I could run code and ruff 0.17.6 (the lockfile version), and `uv sync --locked` worked. The full check of rule 4 ran, with one known exception: 39 pytest ERRORS from the missing `tests/fixtures/tool_tests/HANDMADE_small.har` (see "Real output"). I had no internet beyond the package registry and made no live 365Scores request: only the real samples were read.

**What changed.**
- New: `src/fanfeed/sources/scores365/lineup_reader.py` (`read_lineups`, `RawLineups`, `RawLineupEntry`, `RawLineupTeam`, `RawYardFormation`, `RawLineupSubstitution`, `RawLineupInjury`).
- New: `tests/unit/test_scores365_lineup_reader.py` (56 tests).
- Edited: this file only. Not changed: `game_detail_reader.py` (so `read_game_detail` and its result are exactly as before), `answer_format.py`, `games_reader.py`, `request_config.py`, pyproject.toml and every ruff setting, any dependency, `tests/contract_kit/runner.py`, any foundation doc, docs/07, `CLAUDE.md`, any sample.
- Reused, not copied: `find_game`, `member_names` and the key names from `game_detail_reader.py`, and the typed getters and `read_header` from `answer_format.py`. Only one new helper exists for the member look-up (`_member_index`), because `member_names` returns names only.
- Not built (by rule): mapping, position mapping, team resolution, linking, records, adapter, registry entry, error handling for single entries.

### Which sample kind holds the lineups
The lineups sit INSIDE the game data (`/web/game/?gameId=...`) that `read_game_detail` reads: the finished sample `match_detail_finished_20261211-103835.json` (game 4750769) and the live sample `match_detail_live_20261129-164915.json` (game 4741992). Both have the SAME layout (one layout, no branch): `game.homeCompetitor.lineups` and `game.awayCompetitor.lineups`. `lineups_live_20261129-164927.json` is NOT a lineup (season availability metrics) and is not read. All entries below are "observed in samples".

### Raw fields and where each sits
Team level, in `game.<side>Competitor.lineups`: `status` (text, "Confirmed" in all four), `formation` (text: "4-4-2", "4-2-3-1" finished; "4-2-3-1" and "4-2-3-1" live), `hasFieldPositions` (true in all four). The team id is `game.<side>Competitor.id` (134 and 146 finished, 104 and 110 live). The competitor block is the team side marker.

Per player, in `lineups.members[]` (the lineup member): `id` (whole number, the member id), `status` (whole number: 1 "Starting", 2 "Substitute", 3 "Missing", 4 "Management") with `statusText`, `position` (`id` 1 Goalkeeper, 2 Defender, 3 Midfielder, 4 Attacker; `name`), `formation` (detailed role `id`, `name`, `shortName`, e.g. 5 "Centre Back"; missing on 1 to 2 players of some lineups), `yardFormation` (`line`, `fieldPosition` on 11 starters and the bench; `fieldLine`, `fieldSide` only on the 11 starters), `ranking` (float such as 4.6, only on players who played), `substitution` (`playerId`, `time` float, `type`, `status`, `eventOrder`; only on 5 and 4 finished bench players who came on, none in the live sample), `injury` (`categoryId`, `reason`, `expectedReturn`; only on "Missing" players), and `competitorId`.

Name, short name, shirt number and athlete id are NOT in the lineup member. They sit in `game.members[]` under the same `id`: `name`, `shortName`, `jerseyNumber` (whole number), `athleteId`. The reader puts them next to the lineup member by an exact `id` match (a look-up of values, not a mapping). All 99 lineup members of both samples (52 finished, 47 live) have a match.

Top level: `lastUpdateId`, `requestedUpdateId`, `ttl` (5855999689, -1, 300 finished; 5844034240, -1, 5 live), and `game.id`.

**Correction of step 1.** Step 1 wrote that the lineup member's own `competitorId` was 0 "for the coaches". It is 0 on EVERY lineup member of both samples (players too), so it says nothing about the team. The team side is the competitor block only. The reader keeps the value as `member_competitor_id`.

**Not in the samples:** a captain field (none of `captain` or `isCaptain` appears anywhere in either game data file: UNVERIFIED for other games); a lineup that is probable or not published (a competitor without a `lineups` object, or a `lineups.status` other than "Confirmed"): **not observed in samples**; a layout difference between the live and the finished sample: none found (the live lineups have one extra key, `lineupInsightsKey`, that is not read).

### The reader in five lines
- Input: the A06b `RawResponse` of a game data answer. Output: `RawLineups` with `game_id`, `teams` (one `RawLineupTeam` per competitor that has a `lineups` object: side, team id, status, formation, hasFieldPositions), `entries` (one `RawLineupEntry` per player, source order, `position` 0, 1, 2..., home block first, then away block), `header` (the three top-level values), `skipped_markers`.
- Values are exactly as in the sample: names are not trimmed or case-changed, `ranking` 4.6 stays a float, a whole number stays whole, a missing key stays None.
- Skipped markers (counted, nothing else): observed, the coach of each team (`status` 4 "Management", `position` id 0): 2 in each sample. UNVERIFIED guess for items the samples do not hold: an item of `members` that is not an object, or has no whole-number `id` or `status`. A player who is "Missing" (status 3) is a player and stays an entry.
- Raises `SourceFormatError` (through `changed_format`, never the body) only when the overall structure is not recognised: not JSON text, top level not an object, no `game` object with a whole-number `id`, or neither `homeCompetitor` nor `awayCompetitor` is an object. A competitor without `lineups` gives no team values and no entries, no error (not observed; UNVERIFIED for the real site).
- Odd in the samples: `competitorId` is 0 on every lineup member (see the correction); the finished away coach has `jerseyNumber` -1 in `game.members`; some players have no `formation` object (finished home: 1 bench player; finished away: 1 starter, Marc Roca, and 1 bench player; live home: 2 players).

### Counts per team (observed, then checked by two independent methods)
| Sample | Team (side, id) | Starting | Substitute | Missing | Coach (skipped) | Entries |
|---|---|---|---|---|---|---|
| Finished 4750769 | home 134 | 11 | 12 | 2 | 1 | 25 |
| Finished 4750769 | away 146 | 11 | 12 | 2 | 1 | 25 |
| Live 4741992 | home 104 | 11 | 9 | 3 | 1 | 23 |
| Live 4741992 | away 110 | 11 | 9 | 2 | 1 | 22 |

Every team has 11 starters in these samples (observed, not assumed). The independent counts: a regular expression over the raw text finds 52 and 47 `"nationalId":` markers (one per lineup member) and 2 `"statusText":"Management"` in each file, so 50 and 45 entries; and `"statusText":"Starting"` 22 and 22, `"Substitute"` 24 and 18, `"Missing"` 4 and 5; per team, a plain `json.loads` with a `Counter` in the test gives the table above.

### Hand-checked entries (read from the sample files, not from the reader)
Each is a full-equality test with a comment where it was read.
- Finished, home `lineups.members[0]` (entry 0, start of the sample): goalkeeper Jan Oblak, member 325326, shirt 13, status 1, ranking 4.6.
- Finished, home `members[5]` (entry 5): starter Álex Baena, 49550597, shirt 10, Attacker, role "Left Forward".
- Finished, home `members[12]` (entry 12): bench player Rodrigo Mendoza, 67212231, shirt 4, status 2, `substitution` (replaced 47057705 at 56.0, `eventOrder` 9).
- Finished, away `members[0]` (entry 25): goalkeeper Álvaro Vallés, 18094605, shirt 1.
- Finished, away `members[5]` (entry 30): starter Marc Roca, 3143139, shirt 21, NO `formation` object.
- Finished, away `members[24]` (entry 49, END of the sample; `members[25]` is the coach): Iker Losada, 35134894, shirt 14, status 3 "Missing", `injury` "Contusion", "Doubtful for the match".
- Live, home `members[0]` (entry 0): goalkeeper David Raya, 537419, shirt 1, ranking 6.5.
- Live, away `members[3]` (entry 26): starter Abdukodir Khusanov, 67820202, shirt 45, Defender, "Centre Back".
- Live, away `members[21]` (entry 44, END of the sample): Antoine Semenyo, 13600912, shirt 42, Missing, injury "Leg injury".

### Player ids in the lineups and in the events (observed fact)
In the finished sample, EVERY event player is a lineup entry: all 22 `playerId` values and all 19 `extraPlayers` ids are lineup member ids, and each one sits in the lineup of the team named by the event's `competitorId` (134 is the home block, 146 the away block). In the live sample the 3 events that have a `playerId` also match a lineup member, but one of them (the yellow card to Mikel Arteta, member 82034) matches the COACH, who is not an entry (status 4, skipped). The `Goal Disallowed` event has no `playerId`. Tests check four finished events by hand (`game.events[0]`, `[6]`, `[16]`, `[21]`: player id, side, status). No linking was built: this only helps A17b and A18. For goals the assist is `extraPlayers[0]`, and for substitutions the incoming player is a "Substitute" (status 2) and the outgoing one a "Starting" (status 1) player, as step 1 found.

### Memory and time of reading (Python 3.13.14, this container)
`read_lineups` on `match_detail_finished_20261211-103835.json` (134,727 B, the largest lineup sample): 1.28 ms median of 20 runs, 0.64 MB peak (`tracemalloc`, includes the one JSON decode). Live sample (87,945 B): 0.88 ms, 0.41 MB peak. No regex runs in the reader; the body is decoded once.

### Real output of the full check
The exact line of FORMATTING RULES rule 4, run once in the project folder after the last code change (`uv run ruff format .` was run after every code change):
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages  -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     322 files already formatted
uv run mypy .                    Success: no issues found in 304 source files
uv run pytest                    4441 passed, 88 skipped, 39 errors in 69.84s
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
```
- The 39 errors are NOT new and NOT from this build: all are `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` (8 in `test_samples_inspect.py`, 1 in `test_samples_poll.py`, 8 in `test_samples_request_and_check.py`, 22 in `test_samples_save.py`). The working copy used here came from the zip, which has no `*.har` by the zip rule. The owner's folder keeps its own copy of the HAR when the zip is extracted over it, so on the owner's side those 39 tests run and passed in the earlier builds. I did not recreate the HAR.
- The 88 skips are the same as before (84 need `TEST_DATABASE_URL`, 4 are opt-in smoke tests). No new test skipped here, no real-sample test skipped.
- The 56 new tests all pass. Mutation check: with `MANAGEMENT_STATUS` changed to 99 temporarily, 23 new tests failed; with the shirt number removed, 12 failed (both changes were undone).
- Samples: SHA-256 of all 17 files of `tests/fixtures/scores365/` (`.gitkeep` and `_notes.md` included) before and after: identical (`diff` empty). They match the list in "A17 step 1".
- Service: `PORT=18080 uv run python -m fanfeed` answered `GET /health` with 200 (`"status":"ok"`, database `not_configured`).

### What was NOT verified
- That the 39 HAR tests pass in this container (the HAR is not in the zip). They did pass in the owner's builds before.
- Lineups of a game not started, probable, or not published; a captain field; any status value other than 1 to 4; whether `competitorId` 0 holds on every game.
- The meaning of `substitution.type` and `substitution.status` (1 and 8), `injury.categoryId`, `yardFormation` numbers, and `lineups.status` values other than "Confirmed".
- That coaches are always `status` 4 and players never; the "not an object or no id or no status" marker rule (a guess).
- Anything on the live site; the site's terms and robots rules (empty in `_notes.md`).

### Decisions and assumptions
- Coaches (`status` 4 "Management") are non-player markers: counted and skipped, not entries. A17b or A18 may want the coach for events like the live card to Arteta; the id is still in `game.members`. Proposal, owner may object.
- Players with status 3 "Missing" stay entries (they are players, with their injury).
- Names, shirt numbers and athlete ids come from `game.members` by exact id (first member with an id and a text name wins, the same rule as `member_names`).
- The team side is the competitor block ("home" or "away"), kept with that block's `id`; nothing is resolved.
- `read_lineups` does not raise for a competitor without `lineups` (not observed), but raises when neither competitor is an object. A renamed `lineups` key would therefore give an empty result without an error: judging this is A17c.
- Statistics (`stats`, `heatMap`, `seasonStats`, `statsCategory`) are not read (D18).

### Open problems
- A game with lineups not yet published is not observed; the behavior for it is a guess until a sample exists (the owner could capture a game before kickoff, as asked in step 1).
- `game.members` is the only place of names and shirt numbers: a lineup id with no member gives None for them (no such case in the samples).

### Questions that block the next part (2b: all-sample run, roadmap, summary)
None.

## A17 step 4 part 2a summary
`read_lineups` reads the lineups of a 365Scores game data answer (they sit inside the game data, same layout live and finished) into raw entries, one per player in source order, with side, member id, name and shirt number (from `game.members`), status, position, role, yard position, rating, substitution and injury, plus the team formation and the three top-level values; the 2 coaches of each sample are counted and skipped. 50 and 45 entries match an independent text count; every team has 11 starters. 56 new tests; the full check ran, with the 39 known HAR errors of a zip without the HAR.

## A17 step 4 part 2b: all-sample run, roadmap

**Environment.** Code, ruff (lockfile version) and `uv sync --locked` ran. Only the package registry was used; no live 365Scores request.

### What changed
- New: `tests/unit/test_scores365_all_samples.py` (4 tests). No source code changed: no bug was found.
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: A17 row rewritten; rows A17a, A17b, A17c added; the three ids added to the inserted steps (intro and Part A heading); A18 now needs A17c; the "Sample needs" row now names A17a to A17c and the missing samples.
- `docs/BUILD_LOG.md`: this section, "A17 summary", new owner steps.

### Coverage
| File | Reader | Count checked (entries) |
|---|---|---|
| `live_list_na_20261129-092659.json` | `read_games` | 58 games |
| `fixtures_na_20261211-103835.json` | `read_games` | 51 games |
| `match_detail_live_20261129-164915.json` | `read_game_detail`, `read_lineups` | 4 events, 45 players |
| `match_detail_finished_20261211-103835.json` | `read_game_detail`, `read_lineups` | 22 events, 50 players |
| `fixtures_na_20261211-104139.json` | none: LaLiga standings | |
| `unlabeled_unlabeled_20261129-092718.json` | none: PL standings | |
| `unlabeled_unlabeled_20261129-092715.json` | none: team catalogue | |
| `lineups_live_20261129-164927.json` | none: availability metrics, not a lineup | |
| `match_detail_live_20261129-164915-2.json` | none: statistics (D18) | |
| `match_detail_live_20261129-164952.json` | none: news | |
| `match_detail_finished_20261211-103835-2.json` | none: statistics (D18) | |
| `match_detail_finished_20261211-104132.json` | none: statistics (D18) | |
| `match_detail_finished_20261211-103836.json` | none: odds teaser of other games | |
| `match_detail_finished_20261211-103836-2.json` | none: play-by-play preview | |
| `match_detail_finished_20261211-104008.json` | none: suggested games | |
| `_notes.md` | none: notes | |

The four read samples already had independent count checks in the reader tests. The new tests add the inventory guard (a new file in neither list fails), the joint run and the cross-reader checks. The joint run re-asserts counts from `json.loads` so that it cannot pass on empty results.

### Cross-reader results
- Finished game 4750769: id, team ids, team names and score (5.0, 6.0) agree between the game data and the 2026-12-07 day list.
- Its goals per team, counted from the raw JSON and from `read_game_detail`, are 5 and 6 and equal the score.
- Live game 4741992: it is in the 2026-11-29 day list; id, team ids and names agree.
- State disagrees: list "Scheduled", -1.0 and -1.0; game data "1st Half", 0.0 and 0.0.
- Explanation: the list was captured at 09:26 UTC (before kickoff), the game data at 16:49 UTC. Not a reader bug.

### Network, time, memory
- The three readers take a `RawResponse` and have no fetcher parameter, so the "fetcher that fails" is a socket `connect` and `getaddrinfo` that raise and are checked as never called.
- All 6 reads (4 files): 77 to 131 ms with tracemalloc on (3 runs), peak 0.93 MB (bodies loaded before tracing). Limits asserted: 64 MB and 30 s.

### Real output of checks
```
uv sync --locked            Checked 37 packages
ruff check .                All checks passed!
ruff format --check .       323 files already formatted
mypy .                      Success: no issues found in 305 source files
pytest                      4445 passed, 88 skipped, 39 errors
samples check (run alone)   No rule violations.
GET /health                 200, status "ok", database "not_configured"
```
The 39 errors are all `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har`: the received zip has no `.har` file. Because pytest failed, the `&&` chain stops there, so `samples check` was run separately. The full line is therefore NOT fully green here; it needs the owner's copy of that file.

### Sample checksums (SHA-256)
The new tests and the run changed nothing. `.gitkeep` is not listed (hidden file); `diff -r` of all of `tests/fixtures` against the received zip is empty.

Before:
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```
After:
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```

### Not verified
The live site; any state no sample shows (see "Not observed in samples"); behavior on the owner's Windows machine.

### Decisions and assumptions
- Stats, suggestions and teaser files hold a small `games` list but are not day lists, so they are marked not read.
- The live cross-check compares identity only, because the captures are hours apart.

### Open problems
- The season and stage numbers are stored but no code checks them against an answer yet.
- `_notes.md` still has the stale entry for a file that does not exist.

## A17 summary

### What A17 built
1. Step 1: the study of the 365Scores samples and the sample guard.
2. Step 2: request configuration (day list, one game), leagues 7 and 11, headers, season-bound values.
3. Step 3: `read_games`.
4. Step 4: `read_game_detail` (game and events), `read_lineups`, and the all-sample tests.

Not built: records (A17a, A17b), hardening, contract kit, adapter, registry, smoke test (A17c), linking (A18), fallback switch (A19).

### What the samples showed
1. Fixtures: the day lists (`live_list_na_20261129-092659.json`, `fixtures_na_20261211-103835.json`). Live state, events and lineups: the two `match_detail_*` game data files named in the coverage table.
2. Status: `statusGroup` 2 Scheduled; 3 1st Half, Halftime, 2nd Half; 4 Final or Ended (by `langId`), After Penalties, Cancelled. `statusId` (game data only) 3 Ended, 6 1st Half.
3. Events: Goal (Field Goal, Penalty), Yellow Card, Substitution, Goal Disallowed (VAR). Assists ARE present on non-penalty goals (`extraPlayers[0]`).
4. Lineups: inside the game data under each competitor, `lineups.members`; status 1 Starting, 2 Substitute, 3 Missing, 4 Management; names and shirt numbers in `game.members`.
5. Delta: no sample used `lastUpdateId`, so the full request without it was chosen.

### Season-bound values
Premier League season 132, stage 1; LaLiga season 99, stage 1 (`SEASON_BOUND_PARAMETERS`). Neither built URL carries them. When stale, nothing happens today: no code compares them yet. Planned: a typed error from the adapter, fixed by changing that one place.

### Still UNVERIFIED
That the URLs and headers work live; `appTypeId`, `userCountryId`, `langId=1`, the time zone and `onlyMajorGames=true` choices; meaning of `winner`, `statusGroup`, `ttl` and other unexplained codes; a competition games list; every state under "Not observed in samples".

### Open questions for A17a (none blocks it)
1. Day lists have no `statusId`: may A17a map status from `statusGroup` plus `statusText` (with `langId=1`)?
2. For states with no sample (postponed, extra time, and so on), should an unknown value raise a typed error, never be guessed?
3. Should A17a add the season and stage check?

## A17a step 1: status table and kickoff conversion

**Environment of this build.** I could run code and ruff 0.17.6 (the lockfile version, Python 3.13.14). `uv sync --locked` worked: the package registry (and the Python download) was reachable; no other site was tried. No live 365Scores request was made: only the real samples were read.

### What changed
- New: `src/fanfeed/sources/scores365/status_mapping.py`. `STATUS_TABLE` (a tuple of 8 frozen `StatusRow`), `MappedStatus` and `map_raw_status(status_group, status_text)`.
- New: `src/fanfeed/sources/scores365/kickoff.py`. `start_time_to_utc(raw_kickoff, position)`.
- New: `tests/unit/test_scores365_status_mapping.py` (57 tests) and `tests/unit/test_scores365_kickoff.py` (90 tests).
- Edited: this file only. Not changed: any dependency, `pyproject.toml` and every ruff setting, any sample, the sample tools, `tests/contract_kit/runner.py`, docs/07, `CLAUDE.md`, any foundation file, any A02 to A17 behavior, any earlier test.
- Not built (later steps): fixture records and `parse_fixtures` (step 2), the live state record and minute handling (step 3), the all-sample invariants and the A17a summary (step 4).
- The function is called `start_time_to_utc`, not `kickoff_to_utc`: an A07 invariant test (`test_the_one_kickoff_function_is_in_kickoff_py_and_no_module_converts_an_epoch`) requires that no module other than the Flashscore one defines a function with that name. I did not touch that test.

### The status table (observed in samples)

Key: the pair (`statusGroup`, `statusText`). It is the only pair that exists in every sample: the day lists have no `statusId`; the game data has `statusId` but only 3 and 6 were seen, and each comes with a pair that is a row below. `shortStatusText` and `statusId` are not part of the key. Counts were made by a regular expression over the raw text of all 15 json files (`"statusGroup": N, "statusText": "..."`), and cross-checked against `json.load` plus `Counter` on the two day lists. A game that appears in several files is counted in each. 365 pairs in total (one per game object, equal to the 365 `startTime` values).

| statusGroup | statusText | MatchStatus | Count (all samples) | Where, with an example game |
|---|---|---|---|---|
| 2 | Scheduled | NOT_STARTED | 86 | `live_list_na_20261129-092659.json` 36 (games[53] Arsenal v Manchester City 4741992); LaLiga standings `fixtures_na_20261211-104139.json` 20; PL standings `unlabeled_unlabeled_20261129-092718.json` 20; suggestions `match_detail_finished_20261211-104008.json` 8; bets teaser `match_detail_finished_20261211-103836.json` 2 |
| 3 | 1st Half | LIVE | 5 | day list of 11-29 3 (games[21] Slavia Praha II v Arsenal Ceska Lipa 4744085); game data `match_detail_live_20261129-164915.json` 1 (4741992, `statusId` 6); statistics `match_detail_live_20261129-164915-2.json` 1 |
| 3 | 2nd Half | LIVE | 2 | day list of 11-29 2 (games[14] Taichung v Leopard Cat FC 4858042, 70') |
| 3 | Halftime | HALF_TIME | 3 | day list of 11-29 3 (games[16] Hong Kong FC v Hong Kong Rangers 4803335, short text "HT") |
| 4 | Final | FINISHED | 113 | day list of 11-29 13 (games[0] Austria Lustenau v Rapid Vienna 4747920); PL standings 100. Only with `langId=9` |
| 4 | Ended | FINISHED | 151 | day list of 12-07 47 (games[8] Atletico Madrid v Real Betis 4750769); LaLiga standings 100; game data `match_detail_finished_20261211-103835.json` 1 (`statusId` 3); statistics 2 files, 1 each; suggestions 1 |
| 4 | After Penalties | FINISHED | 4 | day list of 11-29 1 (games[12] Velez Sarsfield v Independiente 4898845); day list of 12-07 3 |
| 4 | Cancelled | CANCELLED | 1 | day list of 12-07 1 (games[30] Oita Trinita v Kumamoto 4905314, short text "Canc.", scores -1.0) |

- Day list counts per file (also asserted by the tests): 11-29: Scheduled 36, 1st Half 3, 2nd Half 2, Halftime 3, Final 13, After Penalties 1 (= 58). 12-07: Ended 47, After Penalties 3, Cancelled 1 (= 51).
- **The meaning of each row is inferred** from the English text and the group, never stated by the source: UNVERIFIED. `After Penalties` is FINISHED because its games sit in group 4 with a win text (`MatchStatus` has no "penalties" member; the detail stays in the raw text). `statusGroup` 4 holds finished AND cancelled games, so the group alone cannot decide the status.
- The configuration asks for `langId=1` ("Ended"). `Final` is mapped because it is in the samples (`langId=9` captures), not because the adapter will ask for it.
- Matching is exact: nothing is trimmed or case-folded. A group that is not a whole number (a float, a bool) or a text that is not text is unknown and is not kept.

### How an unknown status is expressed
`MatchStatus` has no "unknown" member and the A06b `FixtureRecord.status` and `LiveStateRecord.status` are required, so **a record cannot say "unknown"**. As in A07a, I did not invent a member and did not guess: `map_raw_status` returns `status=None` with the raw group and text kept (`MappedStatus.is_known` is False) and never raises. The raw values for the record's `raw_status` field come from `MappedStatus.raw_status`, one text such as `3:1st Half` (my choice of format; only the part that exists is shown; a blank text is not kept because the record field cannot hold it). What the record step does with a `None` status is step 2 (Flashscore raises a loud error for the page; see question 1).

### States no sample shows (unobserved)
No row exists for them and the tests say so (`POSTPONED` and `ABANDONED` have no row; every other `MatchStatus` member has one):
- postponed, abandoned, suspended, delayed, interrupted, awarded or walkover;
- extra time (any extra-time period, break, or "End of 90 minutes" as a game status);
- a penalty shoot-out in progress (only the finished `After Penalties` exists);
- not started in game data (only in lists), half time in game data (only in the day list), 2nd half in game data;
- any `statusId` other than 3 (Ended) and 6 (1st Half); 8 (2nd Half) exists only as an event status;
- any `statusGroup` other than 2, 3 and 4.
All of these give `status=None` today.

### Kickoff time evidence
**Format (observed in samples).** All 365 `startTime` values in 11 of the 15 files (day lists, game data, standings, suggestions, teaser, statistics) have one form, `YYYY-MM-DDTHH:MM:SS+HH:MM`, and all 365 have the offset `+05:30`. No `Z`, no fraction, no value without an offset (regular expression over the raw text, plus a check that each is a full match of the form).

**Conversion.** `start_time_to_utc` reads the offset from the value: no zone is assumed and no zone database is used (the code, outside its docstrings, contains no `+05:30`, `Calcutta` or `zoneinfo`; a test reads the module to check). Only the exact form is accepted; anything else raises `SourceFormatError` through `changed_format` with the entry position (a parameter) in the message and never the value. The result is `datetime` with `tzinfo` `UTC`. There is no upper limit on the year (a "far future" check is a later step).

**Evidence that the written offset is the true one** (the value is `Asia/Calcutta` local time, the `timezoneName` of every request):
1. Three games equal the true UTC kickoff of the same game in Flashscore's `fixtures` feed (A07a: a UTC epoch). Everton v Liverpool: `17:30+05:30` = 12:00 UTC = Flashscore `AD` 1795953600. Sunderland v Tottenham: `19:35+05:30` = 14:05 UTC. Arsenal v Manchester City: `22:00+05:30` = 16:30 UTC. A fourth, Valencia v Osasuna (`18:30+05:30` = 13:00 UTC), agrees with a record of another feed on the Flashscore La Liga page; it is not in the feed the reader reads, so it is not used in a test.
2. The live sample's game clock: `match_detail_live_20261129-164915.json` was captured at 16:49:15 UTC (`_notes.md`) and its `preciseGameTime` was 18 min 46 s, so the game began about 16:30:29 UTC. The converted kickoff is 16:30:00 UTC. No time zone is used for this check. It also equals the 16:30 UTC of the A17 study.
3. The finished match (Atletico Madrid v Real Betis, 4750769): `2026-12-07T01:30:00+05:30` = 2026-12-06 20:00 UTC, the day the external hint gives (hint only). It is also in the day list requested for 07/12 in the Calcutta zone, as its local date requires.
4. All 109 day-list games start with the request day written in the value and all of them have `+05:30`.
5. The UTC times of the Premier League and LaLiga games in the samples fall on the usual slots (LaLiga 13:00, 15:15, 17:30, 20:00 UTC; Premier League 12:00, 14:05, 15:00, 16:30 and so on). Soft evidence only.

**A trap found in the samples (UNVERIFIED cause).** The statistics answers (`/web/game/stats/`: `match_detail_live_20261129-164915-2.json`, `match_detail_finished_20261211-103835-2.json`, `match_detail_finished_20261211-104132.json`) give a different `startTime` for the same game: `2026-12-06T20:00:00+05:30` for 4750769 (the game data and the day list say `2026-12-07T01:30:00+05:30`), and `2026-11-29T16:30:00+05:30` for 4741992 (the others say `22:00:00+05:30`). They are exactly 5 h 30 min earlier, the same clock reading as UTC but labelled `+05:30`, and they contradict Flashscore, the game clock and the request day. **Only the `startTime` of day lists and game data may be converted.** A test pins the 5 h 30 min gap. Statistics are out of scope (D18) and no reader reads them.

**Clock changes.** Because the value carries the offset in force, a clock change cannot change the result. The tests use made-up values around the 2026 changes of the United Kingdom and Spain (Sunday 2026-03-29 forward, Sunday 2026-10-25 back), including the repeated hour (`01:30+01:00` and `01:30+00:00` are one hour apart).

### Tests (offline)
- `test_scores365_status_mapping.py`: one test per mapped value with a pair copied from a sample (comment says where); the table equals the tested rows; no duplicate; immutability; 19 made-up unknown pairs; odd types; audit text; the lookup never raises and does not touch the network; every pair found by regular expression in all real samples is in the table or in `DELIBERATELY_UNKNOWN` (empty), and every row is seen in a sample; the counts of the table above; the two day lists map completely with their counts; 8 hand-picked real entries hold the copied values; both game data samples; the samples are unchanged; every table row is in this file's table.
- `test_scores365_kickoff.py`: 9 real raw values copied from the samples with the UTC time worked out by hand (finished match, live match, 7 list games, among them a local midnight and the last game of a list); three games compared with Flashscore; the live game clock; the request-day check; the statistics trap; all 109 list games and all 365 `startTime` values convert to aware UTC; made-up midnight, new year, negative offset, leap day, offset read from the value and the clock-change dates; 34 unreadable made-up values raise with the position and without the text (no `__cause__` or `__context__`); non-text input; no network; the samples are unchanged.
- Mutation checks: reversing the sign of the offset made 36 kickoff tests fail; changing `Halftime` to LIVE or adding a `Postponed` row made 4 status tests fail. All reverted.

### Real output of checks
```
uv sync --locked
Resolved 39 packages in 1ms
Checked 37 packages in 0.30ms

uv run ruff check .
All checks passed!

uv run ruff format --check .
327 files already formatted

uv run mypy .
Success: no issues found in 309 source files

uv run pytest
4592 passed, 88 skipped, 39 errors in 77.35s (0:01:17)

uv run python -m fanfeed.tools.samples check (run on its own)
    none

No rule violations. Missing items are only a report, not an error.
exit 0

GET /health on PORT=18080: 200 (status ok, database not_configured)
The 39 pytest errors are all FileNotFoundError for tests/fixtures/tool_tests/HANDMADE_small.har (left out of the zip by rule). Because pytest does not exit 0 here, the && chain stops, so samples check was run on its own.
88 skipped: 84 need TEST_DATABASE_URL, 4 are opt-in smoke tests. New this step: 147 tests, no new skip.
```

### Sample checksums (SHA-256, `tests/fixtures/scores365/`)
Before and after are identical (`diff` of the two `sha256sum` lists is empty; 17 entries including `.gitkeep`, `_notes.md` and all 15 json samples):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```

### What was NOT verified
- That the URLs and headers work live, and that `Asia/Calcutta` is what the site will answer with in production (it is what the samples were requested with).
- The meaning of every status row (inferred from the text and the group) and of every state under "States no sample shows".
- Why the statistics answers carry a `startTime` that is 5 h 30 min earlier.
- That the written offset stays the request zone's in answers we have no sample of (a competition list, a game not started).
- That the 39 HAR-dependent tests pass: the zip rule leaves `*.har` out, so my copy does not have `HANDMADE_small.har` (same as builds 25 to 31). On the owner's machine that file stays when the zip is extracted.

### Decisions and assumptions
- Key = (`statusGroup`, `statusText`); `statusId` and the short text are not used. Proposal, owner may object.
- `After Penalties` is FINISHED; `Final` is kept as a row because it is in the samples. Both meanings are inferred.
- Unknown status = `status=None` plus the raw values, never an invented member, never an exception (A07a convention).
- `MappedStatus.raw_status` is `group:text`. My format choice.
- The kickoff function reads the offset from the value instead of using a fixed zone, accepts only the observed form (no `Z`, no fraction), and refuses an offset of 24 h or more. Everything outside the form is an error, not a guess.
- Position is a parameter of the kickoff function, as asked; the status function has none (it never raises).

### Open problems
- The unknown-status policy of the record step (question 1).
- No competition list, no game data of a game not started, at half time or in the 2nd half, and no sample of any state under "States no sample shows".
- The `_notes.md` stale entry for `unlabeled_unlabeled_20261129-092659.json` is still there (harmless).

### Questions that block the next step (the fixture records)
1. Unknown status in a fixture record. `FixtureRecord.status` cannot hold "unknown". Proposal: as for Flashscore, the first entry with a `None` status stops the parse with a loud `SourceFormatError` naming only the entry position (nothing dropped, no partial result). The alternative is a new `MatchStatus` member, which is a foundation change. Which one?
2. Is it right for the fallback to fix `langId=1` and treat a `Final` text (the `langId=9` captures) as seen but not expected?
3. Not blocking: if you can capture a day list for a day with a game not started, half time and a postponed game, and a game data answer at half time, the table gains rows with evidence.

## A17a step 1 summary
Added the status table (8 rows seen in the samples, one pair key, unknown gives `status=None` with the raw values kept) and `start_time_to_utc` (reads the offset in the value, always returns aware UTC, raises with the position and never the text). The offset was checked against Flashscore's UTC epochs, the live game clock and the request day. The statistics answers carry a wrong `startTime` label and must not be converted. Full check results are above.

## A17a step 2: fixture records and parse_fixtures (build 32)

**Environment of this build.** I could run code and ruff 0.17.6 (the lockfile version). `uv sync --locked` worked: the package registry was reachable; no other site was tried. No live 365Scores request was made: only the real samples were read.

### What changed
- New: `src/fanfeed/sources/scores365/fixtures_parser.py`: `parse_scores365_fixtures(raw, config=SCORES365_REQUEST_CONFIG)` and the typed error `Scores365FixtureError` (a `SourceFormatError` and a `ValueError`, with `position` and `step`). The function is not called `parse_fixtures` so that it does not clash with the Flashscore one; it lives in its own module.
- New: `tests/unit/test_scores365_fixtures_parser.py` (97 tests).
- Edited: this file only. Not changed: any dependency, `pyproject.toml` and every ruff setting, any sample, the sample tools, `tests/contract_kit/runner.py`, docs/07, `CLAUDE.md`, any foundation file, any A02 to A17a step 1 behavior, any earlier test. No change to A02, the readers, the status table or the kickoff function was needed.
- Not built (later steps): the live state record, minute handling and `parse_live_state` (step 3); the live-state real-sample tests, the all-sample invariants and the A17a summary (step 4); duplicates, truncation, empty-answer and content-type checks, kickoff sanity warnings, the contract kit run, the adapter and the registry entry (A17c); linking to our games and teams (A18).

### How the function is assembled
`read_games` (raw entries) -> per entry: competition id -> (skip if not ours) -> teams -> `map_raw_status` -> `start_time_to_utc` -> scores -> same-team check -> `FixtureRecord`. The result is built with `build_result`, so the source, the `fetched_at` of the response (never the clock) and the SHA-256 of the body follow the A06b contract. One call handles BOTH leagues: the league of each game is found from its competition id in `SCORES365_REQUEST_CONFIG.leagues` (7 `premier-league`, 11 `la-liga`), so there is no `league_key` parameter (the Flashscore page holds one league, a day list holds many).

### Field mapping (observed in samples: both day lists)
| Record field | Taken from | Evidence |
|---|---|---|
| `match_id` | game `id` written as text | `4750769`; whole numbers in all 109 games |
| `league_name` | OUR league key from the competition id | same convention as Flashscore; `normalize/fixtures.py` compares `record.league_name` with the league key |
| `source_league_id` | `competitionId` as text (`7`, `11`) | all 109 games have a whole-number `competitionId` |
| `kickoff` | `start_time_to_utc(startTime, position)` | step 1; all 109 `startTime` values are `...+05:30` |
| `home_team_name`, `away_team_name` | `homeCompetitor.name`, `awayCompetitor.name`, as written (the record model strips outer spaces; no sample has any) | present in all 109 games |
| `home_source_team_id`, `away_source_team_id` | competitor `id` as text | present in all 109 games (checked with `json.load`) |
| `status`, `raw_status` | `map_raw_status(statusGroup, statusText)`; `raw_status` is `group:text` (`4:Ended`) | step 1 table |
| `home_score`, `away_score` | competitor `score` (a float such as `5.0`) as a whole number; `-1.0` becomes None | see below |
| not carried | competition name, round, stage, minute | `FixtureRecord` has no field for them (the minute is step 3) |

### How not-started, cancelled, penalty and live games look
- **Not started** (`2:Scheduled`): both scores are `-1.0` in every such game of the day lists (36 games in the 2026-11-29 list, 3 LaLiga and 6 Premier League games among them). The record gets `home_score=None`, `away_score=None`. Never 0, and no minute (the record has no minute field).
- **Cancelled** (`4:Cancelled`, one game, 4905314, competition 321): both scores `-1.0`, so None and None. A game of competition 321 is skipped (not ours); the mapping is tested on a COPY of that real game with the competition id changed to 7 (MADE UP, labeled in the test).
- **The `-1.0` mark is accepted only for not started and cancelled games.** A finished, live, half-time or after-penalties game with `-1` raises (step `scores`): no sample shows it, and turning it into None would hide a changed format. A score that is missing, not a number, not whole (`0.5`, `NaN`, `Infinity`), below -1 or a bool raises too. A score on a game that is not started is kept as the source gives it (UNVERIFIED: no sample has one).
- **After Penalties** (4 games, none ours): the competitor `score` is the score after the playing time (for example `1.0` and `1.0` for 4898845, whose `winDescription` says "Independiente has won 1-3 after Penalties"); the shoot-out is in `penaltyScore`, which the record has no field for. The record keeps the playing-time score and the raw status `4:After Penalties`. Observed in samples; the meaning is inferred: UNVERIFIED.
- **Live and half time**: the 2026-11-29 day list holds 5 live (3 `1st Half`, 2 `2nd Half`) and 3 half-time games, none in our leagues; the mapping is tested on COPIES with the competition id changed (made up). The record has scores and the status; the minute is step 3.

### Unconfigured competitions
Skipped and counted in `ParseResult.skipped` BEFORE the status, the kickoff or the teams are looked at (owner decision 1), so an odd value in another league never breaks a day list. The reader's non-game markers (0 in all samples) are added to the same counter. A game without a whole-number competition id cannot be sorted, so it raises (step `fields`); it is never dropped silently.

| Sample | Games | Records | Skipped (other competitions) | Premier League (7) | LaLiga (11) |
|---|---|---|---|---|---|
| `live_list_na_20261129-092659.json` | 58 | 10 | 48 | 6 | 4 |
| `fixtures_na_20261211-103835.json` | 51 | 1 | 50 | 0 | 1 |

Records plus skipped equal the reader's game count in both. The per-league counts equal an independent count: a regular expression `\{"id":(\d+),"sportId":1,"competitionId":(\d+),` over the raw text finds one match per game object (58 and 51), and the matches whose competition id is 7 or 11 are counted, with no JSON and no reader. Also the ids and their order in the records equal that list.

**No other sample is used.** There is no sample of one competition's games (`fixtures_na_20261211-104139.json` is a standings table). The `/web/game/stats/` samples are excluded by the owner's rule (their `startTime` is 5 h 30 min earlier). The bets teaser sample (`match_detail_finished_20261211-103836.json`, 2 scheduled LaLiga games) also has a `games` list but is neither a day list nor game data, so it is not used.

### Hand-checked fixtures (read from the raw files, UTC worked out by hand)
Position = index among the game objects of the sample. The test file has each row with the raw values and a comment. Kickoff UTC = local time minus 5 h 30 min.

| Sample, position | Game | League | Raw kickoff | UTC | Status | Score |
|---|---|---|---|---|---|---|
| 11-29 list, 10 (first of ours) | 4750774 Real Madrid (131) v Alaves (168) | la-liga | 2026-11-29T01:30+05:30 | 2026-11-28 20:00 | 4:Final | 1-2 |
| 11-29 list, 28 | 4750772 Valencia (139) v Osasuna (143) | la-liga | 18:30+05:30 | 2026-11-29 13:00 | 2:Scheduled | None-None |
| 11-29 list, 46 | 4750779 Deportivo A Coruña (148) v FC Barcelona (132) | la-liga | 20:45+05:30 | 2026-11-29 15:15 | 2:Scheduled | None-None |
| 11-29 list, 56 (last of ours) | 4750780 Celta Vigo (158) v Villarreal (133) | la-liga | 23:00+05:30 | 2026-11-29 17:30 | 2:Scheduled | None-None |
| 11-29 list, 27 (first PL) | 4741988 Everton (107) v Liverpool (108) | premier-league | 17:30+05:30 | 2026-11-29 12:00 | 2:Scheduled | None-None |
| 11-29 list, 38 | 4741982 Sunderland (117) v Tottenham (114) | premier-league | 19:35+05:30 | 2026-11-29 14:05 | 2:Scheduled | None-None |
| 11-29 list, 53 | 4741992 Arsenal (104) v Manchester City (110) | premier-league | 22:00+05:30 | 2026-11-29 16:30 | 2:Scheduled | None-None |
| 12-07 list, 8 (only one of ours) | 4750769 Atletico Madrid (134) v Real Betis (146) | la-liga | 2026-12-07T01:30+05:30 | 2026-12-06 20:00 | 4:Ended | **5-6** |

Both leagues have at least three (PL 3 of 6, LaLiga 5 of 5). The finished Atletico Madrid v Real Betis game shows 5 and 6 (the external hint says 5-6: a hint only; the sample itself has `5.0` and `6.0`). The first and the last record of the 11-29 list are checked (positions 10 and 56); the 12-07 list has one record, which is both. **Premier League has no finished or live game in a list sample** (all 6 are Scheduled: the list was captured at 09:26 UTC, before the first kickoff), so the finished game is a LaLiga one and no Premier League game with a score is checked by hand.

One mistake of mine, caught by the tests: I first wrote the UTC time of the cancelled game (07:30+05:30 on 2026-12-07) as 2026-12-06 in a made-up-copy test; it is 02:00 UTC on 2026-12-07. The parser was right; the test was corrected.

### Observation about the language parameter (owner decision 2: record only)
The status text depends on the `langId` of the capture, as step 1 found: the 2026-11-29 day list (URL `langId=9`) shows `Final` (13 games), the 2026-12-07 day list (`langId=1`) shows `Ended` (47 games). Both pairs map to FINISHED; the parser does not look at `langId` and the request configuration is unchanged. All eight mapped rows are kept. With the configured `langId=1`, a day list is expected to say `Ended`; `Final` would still be accepted. No sample shows another text for the same group under the same `langId`.

### Tests (offline)
97 tests: counts and independent counts on both real lists; order and ids from the raw text; every record valid, UTC-aware, no not-started record with a score; the 8 hand-checked records; first and last records; the Atletico v Betis 5-6 game; made-up COPIES of real live, half-time, 2nd-half, after-penalties and cancelled games with the competition id changed; unconfigured competitions with an unknown status, an unreadable kickoff and no teams (skipped, counted, no raise); a competition called "Premier League" with another id; 12 unknown statuses, 7 unreadable kickoffs, 9 missing required fields, 8 bad scores, `NaN`/`Infinity`, a 400-digit score, the same team on both sides, a blank team name (all raise with the position and without a team name, an id or the body in the text, with no `__cause__` or `__context__`); the reader errors pass through; pickle and copy of the error; same input equal output; contract (source, UTC `fetched_at` from the response, body hash); no network (sockets patched to fail); no clock call in the module; the input bytes unchanged; the real samples unchanged (hash compare, skip with a reason when absent); a comment in the test file says never to use a `/web/game/stats/` sample for kickoff.
- Mutation checks (made, then reverted): `-1` became 0: 9 tests failed; `league_name` set to the competition id: 15 failed; skipped games not counted: 10 failed; `match_id` taken from the position: 15 failed.

### Time and memory (largest list, `live_list_na_20261129-092659.json`, 215,977 bytes)
Measured with `time.perf_counter` (20 runs) and `tracemalloc` (one run, `parse_scores365_fixtures` on the whole body, Python 3.13): median 2.5 ms (min 2.3, max 3.2); 0.92 MB peak, 0.017 MB held after the parse (the reader alone also peaks at 0.92 MB: the JSON decode is the peak). A loose guard test asserts under 2 s and 25 MB. Well inside the 512 MB host.

### Real output of checks
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages  -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     329 files already formatted
uv run mypy .                    Success: no issues found in 311 source files
uv run pytest                    4689 passed, 88 skipped, 39 errors in 66.64s
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
GET /health on PORT=18080        200 {"status":"ok", ... "database":{"status":"not_configured"}}
```
- `uv run ruff format .` was run after every code change.
- The 39 errors are the KNOWN condition: `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` (the zip rule leaves `*.har` out); they pass on the owner's machine. They are not new failures. Because pytest does not exit 0 here, the `&&` chain stops at it, so `samples check` was run on its own.
- 88 skipped: 84 need `TEST_DATABASE_URL`, 4 are opt-in smoke tests (all in `tests/integration`). No unit test skipped. New this step: 97 tests (4592 + 97 = 4689), no new skip.

### Sample checksums (SHA-256, `tests/fixtures/scores365/`)
Taken before any change and again at the end: the two lists are identical (`diff` empty, 16 files: 15 json samples and `_notes.md`; `.gitkeep` is not in the glob and was not touched). See the list in "A17a step 1" above; the values are unchanged.

### What was NOT verified
- The meaning of every status row (inferred), of the unobserved states (postponed, abandoned, suspended, delayed, extra time, a shoot-out in progress), and of `isHomeAwayInverted` (false in all 109 games; if it were true, home and away would be wrong and nothing here notices).
- That a competition's games list has the day list layout (no sample).
- Live or half-time games of OUR leagues in a list: none in a sample; those states are tested only on copies of games of other leagues with the competition id changed.
- That a Premier League game with a score looks like the LaLiga ones (no finished PL game in a sample).
- That `onlyMajorGames=true` never hides one of our games (step 1 open question).
- That the 39 HAR-dependent tests pass in the zip (they pass on the owner's machine).
- That the written offset stays `+05:30` in answers we have no sample of.

### Decisions and assumptions
- The two owner decisions: an unknown status in a configured league raises a typed error naming the position (no new `MatchStatus` member, A02 unchanged), checked only after the competition filter; no `langId` filter, configuration unchanged, all eight rows kept.
- `league_name` is OUR league key (Flashscore convention; `normalize/fixtures.py` requires it). `source_league_id` is the competition id as text.
- Required (raise when missing): competition id, both team names, both team ids (they are in all 109 games; A18 will need them), both scores, the status pair, the kickoff. My choice; the prompt did not list them.
- `-1.0` means "no score" and becomes None only for not started and cancelled games; elsewhere it raises (my choice; no sample shows it).
- `skipped` counts games of other competitions plus the reader's non-game markers (0 in the samples).
- A kickoff error is the step 1 error unchanged (it already names the position and never the value); the other errors are `Scores365FixtureError` with `position` and `step`. The error is raised outside `except` blocks, so no validation error with values stays reachable.
- The kickoff far from `fetched_at` check, duplicates, empty-answer and content-type checks are NOT here (A17c).

### Open problems
- A game that appears twice in a list would give two records (A17c).
- The round, stage and competition name are not carried (no record field); a later step could add them if the validator or A18 needs them.
- Samples of a live, half-time, cancelled or postponed game of Premier League or LaLiga in a list would make the tests stronger.
- `_notes.md` still has the stale entry for `unlabeled_unlabeled_20261129-092659.json` (harmless).

### Questions that block the next step (the live state record and minute handling)
1. The day list gives `gameTime` (a float, `70.0`) and `gameTimeDisplay` (`"70'"`, `""` in a finished game); the live sample (game data) also has `preciseGameTime` and no added time was ever seen. Should the live state record take the minute from `gameTime` (whole number) and leave `added_time` None, since no sample shows added time? Proposal: yes.
2. For half time the list has `gameTime 45.0`, but A06b says `minute` is None at half time. Proposal: None at half time and for finished games, the minute only for `1st Half` and `2nd Half`.
3. The live source is the game data (`/web/game/`) or the day list? Both carry status, scores and the minute. Proposal: parse both shapes only if the owner wants it; otherwise the day list only (step 3 works from the samples of both).

## A17a step 2 summary
Added `parse_scores365_fixtures`: a pure function from a 365Scores day list to fixture records of Premier League (7) and LaLiga (11) in source order, built on `read_games`, the step 1 status lookup and `start_time_to_utc`. Games of other competitions are skipped and counted before their status is read; an unknown status, an unreadable kickoff, a missing field or a bad score in one of our games raises a typed error naming only the position. Not-started and cancelled games get no score (None, never 0). Both real day lists give 10 and 1 records (48 and 50 skipped); 8 games were checked by hand; parsing the largest list takes about 2.5 ms and 0.9 MB.

## A17a step 3: live state record and minute handling (build 32)

### What changed
- NEW `src/fanfeed/sources/scores365/game_minute.py`: `read_game_minute(game_time, game_time_display, position) -> Scores365Minute(minute, added_time)` (frozen dataclass) and `Scores365MinuteError` (a `SourceFormatError`, with `position`; the text never holds a value).
- NEW `src/fanfeed/sources/scores365/live_state_parser.py`: `parse_scores365_live_state(raw, config=SCORES365_REQUEST_CONFIG) -> ParseResult[LiveStateRecord]` and `Scores365LiveStateError` (`position`, `step` in `fields`, `status`, `scores`, `record`). The name follows `parse_scores365_fixtures` and does not clash with a Flashscore name.
- NEW tests: `tests/unit/test_scores365_game_minute.py` (47 cases) and `tests/unit/test_scores365_live_state_parser.py` (83 cases).
- No earlier file, test, sample, A02 to A17a step 2 behavior, `pyproject.toml` setting, `CLAUDE.md` or foundation doc was changed. No new dependency. `NO_SCORE` is imported from `fixtures_parser.py` (it was already public).

### Minute layout, with sample evidence per case (all "observed in samples")
The raw values are `gameTime` (a number with a decimal point) and `gameTimeDisplay` (text with a tick). Counts below are over every game object of the 15 files (day lists, game data, the statistics and suggestions answers).

| Case | `statusGroup` / `statusText` | `gameTime` | `gameTimeDisplay` | Where |
|---|---|---|---|---|
| Live, 1st half | 3 / `1st Half` | `19.0` | `"19'"` | game data `match_detail_live_20261129-164915.json` (game 4741992; also the statistics copy `-2`); day list 2026-11-29: `12.0`/`"12'"` (games[21]), `26.0`/`"26'"` (games[19], games[20]) |
| Live, 2nd half | 3 / `2nd Half` | `70.0`, `71.0` | `"70'"`, `"71'"` | day list 2026-11-29 only, games[14] and games[15] (no game data sample is in the 2nd half) |
| Half time | 3 / `Halftime` | `45.0` | `"45'"` | day list 2026-11-29, games[16], [17], [18] (no game data sample) |
| Finished | 4 / `Ended`, `Final` | `90.0` | `""` (empty) | game data `match_detail_finished_20261211-103835.json` (4750769) and both day lists; one suggestions entry of the same game has neither key (`None`) |
| Finished after penalties | 4 / `After Penalties` | `125.0` to `128.0` | `""` | both day lists (4 games) |
| Not started | 2 / `Scheduled` | `-1.0` | `""` | 38 games, day lists |
| Cancelled | 4 / `Cancelled` | `-1.0` | `""` | 2026-12-07 day list, games[30] |

Added time of the game clock, extra time, a shoot-out in progress, and any state between 1st half and 2nd half other than `Halftime`: NOT OBSERVED IN SAMPLES. (The EVENTS of the finished game have a separate `addedTime` next to their `gameTime`; that is the event's time and is not read here.) In the live game data, `gameTime` 19.0 sits next to `preciseGameTime` 18 min 46 s, so the source rounds the clock UP to a whole minute (observed once; the exact rule is UNVERIFIED).

### The rule
- `read_game_minute`: the minute is `gameTime`, which must be a number that is whole (`19.0` is 19; `19.5` is refused), not negative (`-1.0` is the source's "no time" mark and is never a minute), not a bool, not NaN or infinite. `gameTimeDisplay` is only a cross-check: absent or empty is accepted; otherwise it must be exactly the same number, no leading zero, at most four digits, then a tick (`19'`). Anything else (for example `45+2'`) is not a form a sample shows, so it is refused rather than guessed. `added_time` is therefore always None today; the field exists so a later sample can fill it.
- `parse_scores365_live_state` reads the clock ONLY for a game whose status is `live` (`1st Half`, `2nd Half`). A06b says the record's `minute` is None when the source gives none (not started, half time, finished), so half time, finished and cancelled games get no minute even though the source writes `45.0` and `90.0` for them. The clock of such a game is not read at all.

### The parse function
- Two input forms: an answer with a top-level `game` object is game data (one game, position 0, `read_game_detail`); any other answer is read as a games list (`read_games`). An answer that is neither raises through the readers' own errors. The body is decoded twice (once to choose the form); the largest sample is about 90 kB.
- Only competitions 7 and 11 (configuration) become records. Any other competition is skipped and counted in `skipped` BEFORE its status, clock or scores are looked at. The game data form counts no skipped markers (the detail reader's markers are events, not games). A game without a competition id raises.
- Record: `match_id` = game id as text; `status` and `raw_status` (`3:1st Half`) from the step 1 table; `home_score`/`away_score` as whole numbers; `minute`/`added_time` as above; `source`, `fetched_at` from the raw response, body hash from the raw body (`build_result`).
- Scores: `-1.0` becomes None only for not started and cancelled (never 0); in any other state it raises (step `scores`). Missing, not a number, not whole, below -1: raises. A score on a game not started is kept as the source gives it (no sample has one). One score only: the record model refuses it (step `record`).
- Per game: competition, (skip), fields, status, minute, scores, record. The first failing game stops the parse, no partial result.

### Hand-checked games (read from the raw text with plain `json`, not from the parser)
- LIVE game data, `match_detail_live_20261129-164915.json`, key `game`: id 4741992, competitionId 7, statusId 6, statusGroup 3, `1st Half`, gameTime 19.0, display `19'`, scores 0.0 and 0.0. Record: `4741992`, `live`, `3:1st Half`, minute 19, added None, 0-0. The statistics copy `-2` (a `games` list of one game) gives the same record.
- FINISHED game data, `match_detail_finished_20261211-103835.json`, key `game`: id 4750769, competitionId 11, statusGroup 4, `Ended`, gameTime 90.0, display empty, Atletico Madrid 5.0, Real Betis 6.0. Record: `finished`, `4:Ended`, 5-6, minute None. External hint (only a hint): the match ended 5-6; the sample agrees. The suggestions entry (`-104008`) and the statistics answer (`-103835-2`) agree on status and score.
- Games lists: 2026-11-29 day list games[10], id 4750774, competition 11, `Final`, 1.0 and 2.0, minute None; 2026-12-07 day list games[8], id 4750769, 5.0 and 6.0.
- NOT STARTED: in the 2026-11-29 list 9 of the 10 games of our leagues are `Scheduled` with gameTime -1.0 and both scores -1.0: records have scores None and minute None, never 0. (That list was captured before kickoff, so game 4741992 is `Scheduled` there and `1st Half` in the game data a few hours later.)
- No game of a configured league in a day list is live, at half time or cancelled. Those states are tested on COPIES of real game objects (day list positions named in the tests) with the competition id changed to 7: MADE UP, never saved as a file.

### Real output of checks
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages  -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     333 files already formatted
uv run mypy .                    Success: no issues found in 315 source files
uv run pytest                    4819 passed, 88 skipped, 39 errors in 66.02s
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
```
- The 39 errors are the KNOWN condition: `tests/fixtures/tool_tests/HANDMADE_small.har` is missing in a zip (the zip rule leaves `*.har` out); they pass on the owner's machine. They are not new failures. The 88 skips are the integration tests (database URL and opt-in smoke tests); no unit test and no real-sample test skipped.
- `uv run ruff format .` was run after every code change.
- Service: `PORT=18080 uv run python -m fanfeed` answered `GET /health` with 200 (`"status":"ok"`, database `not_configured`).
- Samples: SHA-256 of all 16 files of `tests/fixtures/scores365` (15 samples and `_notes.md`) taken before and after the work; `diff` shows no difference. Before the work:
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```
- Scratch mutation checks (original file restored and compared after each): reading the minute at half time too, turning a no-score mark into 0, counting the detail events as skipped games, and dropping `raw_status` each made at least one test fail.
- This build container had internet for the package registry only (`uv sync` installed the locked packages). The live sites were not reachable and were not used.

### What was NOT verified
- Any game clock in added time, in extra time or in a shoot-out, and any `Postponed`, `Abandoned`, `Suspended`, `Delayed` or `Interrupted` status: no sample shows them.
- A 2nd half or half time game in GAME DATA (only the day list shows them) and a game not started in game data: no sample. Whether the game data of a game not started has an `events` list is still UNVERIFIED (the detail reader raises without one).
- That the source always rounds the clock up to a whole minute, and that `gameTime` always equals the display; only the 7 live games of the samples were compared.
- That the meaning of each status row is right (inferred from the text: UNVERIFIED since step 1).
- Real behavior against the live site.

### Decisions and assumptions
- Owner decisions followed: (1) an unknown status of a configured league raises with the position, no new `MatchStatus` member, competition filter first; (2) no `langId` filter, all eight rows kept; (3) an unreadable minute of a LIVE game raises with the position and a minute is never invented, a game that is not live has none.
- My choice: the minute is `gameTime`; the display is a cross-check only. A display with a plus sign raises, because no format for added time was seen. When a source starts to show added time during a live game, the parse will raise loudly until the format is read from a real sample.
- My choice: the minute is carried only for `live`; none at half time, after full time, not started, cancelled (A06b record text).
- My choice: one function takes both input forms (a `game` object means game data).
- `_score` is a copy of the fixtures parser's, with the live state error type; merging the two is a possible clean-up in A17c.
- The record-refused message says "a combination of fields" when the model's check names no field (for example one score only). The fixtures parser still prints an empty field list in that case (not changed here).

### Open problems
- A live game in added time will raise (see above) until a sample shows how the clock is written.
- Duplicates, truncation, partial results, empty-answer and content-type checks, and the contract kit run are A17c.
- Samples of a Premier League or LaLiga game live, at half time and in the 2nd half in game data would make the tests stronger (optional, owner).

### Questions that block the next step (live-state real-sample tests, invariants, performance numbers, A17a summary)
None block it. For your decision: (1) is it acceptable that a live game in added time raises until a sample exists, or should it be flagged some other way? (2) If you can capture game data at half time and in added time (any competition), step 4 can add them.

## A17a step 3 summary
Added `read_game_minute` and `parse_scores365_live_state`: a pure function from a 365Scores game data answer or games list to live state records of Premier League (7) and LaLiga (11), in source order; other competitions are skipped and counted before their status is looked at. The minute (from `gameTime`, cross-checked with the display) is carried only for a live game; scores `-1.0` are None for not started and cancelled games; an unknown status, an unreadable minute of a live game, a missing score or field raise with the position. Checked on the real live game (19', 0-0), the real finished game (5-6) and real day lists; half-time and 2nd-half cases use labeled copies. 130 new tests; samples unchanged.

## A17a step 4: all-sample sweep and summary (build 32)

**Environment of this build.** I could run code and ruff 0.17.6 (the lockfile version, Python 3.13.14). `uv sync --locked` worked: the package registry was reachable (a quick `curl` to pypi.org answered 200); no other site was tried. No live 365Scores request was made: only the real samples were read.

### What changed
- New: `tests/unit/test_scores365_sweep.py` (20 tests, offline). It is a new file: `test_scores365_all_samples.py` (readers) and all earlier tests are untouched.
- Edited: `docs/07_ROADMAP_AND_BUILD_PLAN.md` (the "Sample needs" row only) and this file.
- No source file under `src/` changed: the sweep found no bug. No dependency, `pyproject.toml` or ruff setting, `CLAUDE.md`, sample, sample tool or `tests/contract_kit/runner.py` was touched.
- Docs edits, one by one: (1) docs/07 "Sample needs" row for A17, A17a, A17b, A17c, A18: the missing-sample list now also names what the sweep shows is missing (see below). (2) docs/07 A17a row and every other row: **no change needed** (the A17a row still says "fixtures and live state records (status mapping, UTC kickoff, scores, minute)" and "hand-checked records", which is what was built; A17b, A17c, A18, A19 still depend on the right steps). (3) This section, "A17a summary" and the new owner steps.
- Not built (later steps): events and lineups records (A17b); duplicate, truncation and missing-field hardening, empty-answer and content-type checks, the contract kit run, adapters, request building and the registry entry (A17c); linking (A18); the fallback switch (A19).

### What the tests do (they fill gaps; steps 1 to 3 have their own per-sample tests)
- Inventory: every file of `tests/fixtures/scores365` is in `PARSED` or `NOT_PARSED` (with a reason); a new file in neither fails. The three statistics answers are pinned as never parsed (the TRAP).
- Counts: records + skipped = the reader's game count (and an independent regular-expression count of game heads in the raw text); the live record count and ids equal the fixture record count and ids for each day list; per-league counts equal an independent count of the raw text.
- Invariants over all 24 records: model re-validation, source, `fetched_at` and body SHA-256 tie back to the input, no naive datetime, status mapped and equal to its own `raw_status` text, scores None for not started (never 0), whole non-negative ints for finished and live, a finished game always has a score, a minute only for a live game, ids non-empty text and unique per response, live state equals fixture for the same game in the same day list.
- Cross-sample: finished game (list v game data) and live game (list v game data), see below.
- Raw status values over all 15 json files by two methods (a JSON walk and a regular expression); the states no sample shows, checked as really absent.
- Time and memory for all parses and for the largest sample; no network; equal input gives equal output; samples unchanged.

### The sweep (samples, parser, records, skipped)
Counting method: the "games" column is the reader's count (`len(entries)` + markers; 1 for game data); it equals a regular expression `"id":(\d+),"sportId":1,"competitionId":(\d+),` over the raw text (one match per game head: 58, 51, 1, 1). The per-league numbers are counts of the heads with competition id 7 or 11, from the raw text only.

| Sample | Parser | Records | Skipped | Games | Leagues (PL 7 / LaLiga 11) |
|---|---|---|---|---|---|
| `live_list_na_20261129-092659.json` | `parse_scores365_fixtures` | 10 | 48 | 58 | 6 / 4 |
| `live_list_na_20261129-092659.json` | `parse_scores365_live_state` | 10 | 48 | 58 | 6 / 4 |
| `fixtures_na_20261211-103835.json` | `parse_scores365_fixtures` | 1 | 50 | 51 | 0 / 1 |
| `fixtures_na_20261211-103835.json` | `parse_scores365_live_state` | 1 | 50 | 51 | 0 / 1 |
| `match_detail_live_20261129-164915.json` | `parse_scores365_live_state` | 1 | 0 | 1 | 1 / 0 |
| `match_detail_finished_20261211-103835.json` | `parse_scores365_live_state` | 1 | 0 | 1 | 0 / 1 |
| `fixtures_na_20261211-104139.json` | not parsed: LaLiga standings, not a day list | | | | |
| `unlabeled_unlabeled_20261129-092718.json` | not parsed: Premier League standings | | | | |
| `unlabeled_unlabeled_20261129-092715.json` | not parsed: catalogue of popular teams | | | | |
| `lineups_live_20261129-164927.json` | not parsed: availability metrics, not a game or a lineup | | | | |
| `match_detail_live_20261129-164915-2.json` | not parsed: statistics (D18), `startTime` 5 h 30 min early (TRAP) | | | | |
| `match_detail_live_20261129-164952.json` | not parsed: news articles | | | | |
| `match_detail_finished_20261211-103835-2.json` | not parsed: statistics (D18), TRAP | | | | |
| `match_detail_finished_20261211-104132.json` | not parsed: small statistics (D18), TRAP | | | | |
| `match_detail_finished_20261211-103836.json` | not parsed: odds teaser of two OTHER games | | | | |
| `match_detail_finished_20261211-103836-2.json` | not parsed: play-by-play preview | | | | |
| `match_detail_finished_20261211-104008.json` | not parsed: suggested games (other games, not a day list) | | | | |
| `_notes.md`, `.gitkeep` | not parsed: notes, not a sample | | | | |

Totals: 6 parses (fixtures 2 samples, live state 4 samples), 24 records (11 fixture records, 13 live state records), 98 skipped games (48 + 50, all of other competitions; the reader's non-game markers are 0). `parse_scores365_fixtures` is not run on game data: it reads day lists only (the A17 table gives it no game data sample).

Statuses of the 24 records (one `raw_status` each): `2:Scheduled` 18, `4:Ended` 3, `4:Final` 2, `3:1st Half` 1. The other four rows of the table (`2nd Half`, `Halftime`, `After Penalties`, `Cancelled`) are in the samples only in games of other competitions (skipped) and are tested on labeled copies in steps 2 and 3.

### Cross-sample results
- **Finished game 4750769, Atletico Madrid (134) v Real Betis (146):** the 2026-12-07 day list (fixture record and live state record) and the game data agree on the kickoff (the day list record and `start_time_to_utc` of the game data's `startTime` are both 2026-12-06 20:00 UTC, worked out by hand), on both team names and ids, on the status (`4:Ended`, finished), on no minute, and on the score **5-6** (external hint, only a hint: the match ended 5-6). Read as JSON (not parsed), the three other samples that hold the game (`match_detail_finished_20261211-103835-2.json`, `match_detail_finished_20261211-104132.json`, the suggestions answer `match_detail_finished_20261211-104008.json`) also show Atletico Madrid 5.0 and Real Betis 6.0. **No disagreement.**
- **Live game 4741992, Arsenal (104) v Manchester City (110):** kickoff (list fixture record and game data) is 2026-11-29 16:30 UTC in both; team names agree. The STATE differs: the list says `2:Scheduled`, no score, no minute; the game data says `3:1st Half`, 0-0, minute 19. **Explanation (not a bug):** the list was captured at 09:26:59 UTC (before kickoff) and the game data at 16:49:15 UTC (`_notes.md` and the file names agree). A test checks that capture(list) < kickoff < capture(game data) and that the minute fits the clock: 19 min 15 s after kickoff, minute 19, so the source's rounding up (step 3) fits again.
- **Statistics samples:** not parsed (the TRAP). A test re-pins the gap (5 h 30 min) between the day list's `startTime` and the statistics answer's for game 4750769.
- **Live state against fixture, same game, same day list:** equal in status, raw status and scores for all 11 games of ours.

### Raw statuses over all samples
Two methods (a JSON walk over every dict with `statusGroup` and `statusText`, and a regular expression over the raw text) give the same 365 pairs, and every pair is in the table; `DELIBERATELY_UNKNOWN` is empty and every table row is seen:

| statusGroup | statusText | MatchStatus | Count over all 15 files |
|---|---|---|---|
| 2 | Scheduled | NOT_STARTED | 86 |
| 3 | 1st Half | LIVE | 5 |
| 3 | 2nd Half | LIVE | 2 |
| 3 | Halftime | HALF_TIME | 3 |
| 4 | Final | FINISHED | 113 |
| 4 | Ended | FINISHED | 151 |
| 4 | After Penalties | FINISHED | 4 |
| 4 | Cancelled | CANCELLED | 1 |

The counts equal the step 1 table. In OUR leagues' games of the two day lists only `Scheduled`, `Final` and `Ended` occur.

### States no sample shows (checked as absent by the test, from the samples)
1. postponed, abandoned, suspended, delayed, interrupted, awarded, walkover (`MatchStatus.POSTPONED` and `ABANDONED` have no table row; no status text contains these words);
2. extra time (any period or break) and a penalty shoot-out in progress (the only text with "penalt" is the finished `After Penalties`);
3. added time on the game clock;
4. not started, half time and 2nd half in GAME DATA (game data has only `1st Half` statusId 6 and `Ended` statusId 3; the day lists show the others);
5. any `statusId` other than 3 and 6 on a game (8 appears only as an event status), any `statusGroup` other than 2, 3 and 4;
6. a live, half-time or cancelled game of Premier League or LaLiga in a day list (their live, half-time, 2nd-half and cancelled rows come from other leagues);
7. a finished Premier League game (the only finished games of ours are LaLiga: 4750774 and 4750769).

### Time and memory
`tracemalloc` and `time.perf_counter`, Python 3.13.14, this container, three runs of the same test:
- **All 6 parses of the 4 assigned samples in one test:** 117.5 to 123.0 ms with `tracemalloc` on; peak 1.44 MB. Limits asserted: 64 MB and 30 s.
- **Largest assigned sample, `live_list_na_20261129-092659.json` (215,977 bytes, also the largest file):** `parse_scores365_fixtures` median 2.4 to 2.7 ms of 5 runs, peak 0.92 MB; `parse_scores365_live_state` median 4.1 to 4.7 ms, peak 1.41 MB (the live parser decodes the body twice, as its text says). Limits asserted: 64 MB and 10 s per parse.
- Far inside the 512 MB host.

### Real output of checks
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages  -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     334 files already formatted
uv run mypy .                    Success: no issues found in 316 source files
uv run pytest                    4839 passed, 88 skipped, 39 errors in 67.01s
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
PORT=18080 uv run python -m fanfeed -> GET /health: HTTP 200 {"status":"ok", ... "database":{"status":"not_configured"}}
```
- `uv run ruff format .` was run after every code change (the new test file was reformatted once by it; nothing was wrapped by hand).
- The 39 errors are the KNOWN condition: `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` (the zip rule leaves `*.har` out; they pass on the owner's machine). The count is the same 39 as before this step: they are not new failures. Because pytest does not exit 0 here, the `&&` chain stops at it, so `samples check` was run on its own.
- 88 skipped: 84 need `TEST_DATABASE_URL`, 4 are opt-in smoke tests (all in `tests/integration`). No unit test and no real-sample test skipped. New this step: 20 tests (4819 + 20 = 4839), no new skip.
- Mutation checks on a scratch copy of `src/fanfeed/sources/scores365/` (each made, the sweep run, then restored; `diff -r` of the folder against the original is empty): the no-score mark returned as 0 in the live parser (3 sweep tests failed); the kickoff offset sign reversed (2); the minute read for finished games (3); `Ended` mapped to LIVE (3); the two scores swapped in the fixture record (3); skipped games not counted in the fixtures parser (3). One apparent failure after restoring was a stale `__pycache__` (same-size edit within one second); it passed after the cache was cleared.

### Sample checksums (SHA-256, `tests/fixtures/scores365/`)
Taken before any change and after all work, with `sha256sum *` in the folder: **identical** (`diff` empty; 16 entries: 15 json samples and `_notes.md`; `.gitkeep` is hidden and was not touched). The values are the same as in "A17 step 4 part 2b" and "A17a step 1":
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```

### What was NOT verified
- The meaning of every status row (inferred from the text and the group), and every state under "States no sample shows".
- Any live, half-time, 2nd-half, cancelled or after-penalties game of OUR leagues: those are tested only on labeled copies of other leagues' games (steps 2 and 3).
- Whether the day list and the game data keep the same layout for a game not started, at half time or in extra time (no game data sample of them).
- That the clock rounds up to a whole minute every time (one game data sample, the day list's minutes were compared in step 3).
- Why the statistics answers' `startTime` is 5 h 30 min early (cause UNVERIFIED).
- The live site, the URLs and headers, and that `+05:30` stays the offset in answers we have no sample of.
- That the 39 HAR-dependent tests pass in this zip (they pass on the owner's machine).
- That the file-name stamp of a sample is its capture time: `_notes.md` says so for all samples used; not independently verifiable.

### Decisions and assumptions
- Followed the two owner decisions (unknown status of a configured league raises with the position and no new `MatchStatus`; no `langId` filter, all eight rows kept).
- The sweep never gives a statistics, standings, news, teaser or suggestions file to a parser. It reads some of them as plain JSON only (statuses, the finished game's score, the TRAP gap).
- The live parser is run on day lists and game data; the fixtures parser on day lists only (the A17 coverage table).
- `EXPECTED_TO_RAISE` and `DELIBERATELY_UNKNOWN` exist and are empty: no sample is expected to raise and no raw status is deliberately unknown.
- Time and memory limits (64 MB, 30 s, 10 s) are about 40 times the measured values.
- docs/07 A17a row: no change needed. The "Sample needs" row now also lists what the sweep shows is missing (a live, half-time or cancelled game of our leagues in a day list, a finished Premier League game, added time, extra time, a shoot-out in progress, abandoned, suspended, delayed, interrupted games); A17c and A19 need them.

### Open problems
- A live game in added time raises until a sample shows how the clock is written (step 3, unchanged).
- Duplicate games in a list would give two records (A17c).
- The three statistics answers carry the early `startTime`; nothing reads them.
- `_notes.md` still has the stale entry for `unlabeled_unlabeled_20261129-092659.json` (harmless).
- `_score` exists in both parsers (a possible clean-up in A17c).

## A17a step 4 summary
Added `tests/unit/test_scores365_sweep.py`: both parsers run over every assigned real sample (6 parses, 24 records, 98 skipped games of other competitions), every other file listed as deliberately not parsed, counts checked against independent counts of the raw text, invariants on all records, the finished 5-6 game and the live game compared across samples (no disagreement; the live state differs only because of the capture times), all raw statuses and the unobserved states listed, and time and memory recorded (about 120 ms and 1.4 MB for everything). No source change; samples unchanged.

## A17a summary

### What A17a built (steps 1 to 4)
1. Step 1: `STATUS_TABLE` (8 rows) with `map_raw_status`, and `start_time_to_utc`.
2. Step 2: `parse_scores365_fixtures` (day list to `FixtureRecord`s of Premier League 7 and LaLiga 11) with `Scores365FixtureError`.
3. Step 3: `read_game_minute` and `parse_scores365_live_state` (day list or game data to `LiveStateRecord`s) with `Scores365MinuteError` and `Scores365LiveStateError`.
4. Step 4: the all-sample sweep, invariants, cross-sample checks, numbers, roadmap check and this summary. No source change.

Not built: events and lineups records (A17b), hardening, contract kit, adapters, registry, smoke test (A17c), linking (A18), the fallback switch (A19).

### The final status table (key: `statusGroup` + `statusText`, observed in samples; the meanings are inferred: UNVERIFIED)
| statusGroup | statusText | MatchStatus |
|---|---|---|
| 2 | Scheduled | NOT_STARTED |
| 3 | 1st Half | LIVE |
| 3 | 2nd Half | LIVE |
| 3 | Halftime | HALF_TIME |
| 4 | Final (`langId=9`) | FINISHED |
| 4 | Ended (`langId=1`) | FINISHED |
| 4 | After Penalties | FINISHED (score is the playing-time score; the shoot-out is in `penaltyScore`, no record field) |
| 4 | Cancelled | CANCELLED |

Unknown pair: the map gives `status=None` and keeps the raw values; a game of a configured league with an unknown pair raises the typed error naming the position (owner decision 1). `statusId` is not part of the key (day lists have none).

### Time evidence and zone
All 365 `startTime` values have the form `YYYY-MM-DDTHH:MM:SS+05:30` (the request's `Asia/Calcutta`). `start_time_to_utc` reads the offset from the value (no zone database), accepts only that form and returns aware UTC. The offset is the true one: three games equal Flashscore's UTC epochs (Everton v Liverpool 12:00 UTC, Sunderland v Tottenham 14:05, Arsenal v Manchester City 16:30), the live game clock (18 min 46 s at 16:49:15 UTC) fits a 16:30 UTC kickoff, and the finished game's `01:30+05:30` on 2026-12-07 is 2026-12-06 20:00 UTC. TRAP: the `/web/game/stats/` answers say 5 h 30 min earlier for the same game (cause UNVERIFIED); they are never parsed.

### The minute layout
The minute is `gameTime` (a whole-number float, `19.0`); `gameTimeDisplay` (`"19'"`) is only a cross-check; `-1.0` is the source's "no time" mark. It is read only for a LIVE game (1st or 2nd half); half time (`45.0`), finished (`90.0`, `125.0` to `128.0` after penalties), not started and cancelled games get no minute. `added_time` is always None (no sample shows added time); a display such as `45+2'` raises.

### How games look
- **Not started** (`2:Scheduled`): both scores `-1.0` and `gameTime -1.0`; record scores None (never 0), no minute.
- **Cancelled** (`4:Cancelled`, one game, competition 321): scores `-1.0`; scores None, no minute. `-1.0` is accepted as "no score" only for these two states; anywhere else it raises.
- **Finished** (`4:Ended` or `4:Final`): scores whole numbers (5.0 and 6.0), `gameTime 90.0`, empty display; no minute. After penalties: playing-time score kept, raw status `4:After Penalties`.

### States no sample shows
See the list in "A17a step 4" (postponed, abandoned, suspended, delayed, interrupted, extra time, a shoot-out in progress, added time, game data of a game not started, at half time or in the 2nd half, other `statusId` or `statusGroup` values, a live, half-time or cancelled game of our leagues in a list, a finished Premier League game). All give an unknown status (a raise for our leagues) today.

### The two owner decisions
1. An unknown status in a game of a configured league: typed changed-format error naming the position; no new `MatchStatus` member, no change to A02; a game of an unconfigured competition is skipped and counted before its status is looked at.
2. No filtering by `langId` in the parser; all eight rows stay.

### Everything still UNVERIFIED
The meaning of each status row and of the states above; that the URLs, headers, `langId=1`, the time zone and `onlyMajorGames=true` work live; the clock's rounding rule; the cause of the early `startTime` in statistics answers; `winner`, `isHomeAwayInverted` and `ttl`; that a competition's games list has the day list layout; that `onlyMajorGames=true` never hides one of our games; the live site.

### Open questions for A17b (events and lineups records; none blocks it)
1. Event times: the event has `gameTime` (float) and `addedTime` (int) next to a display that does not show the added time (`90'` with `addedTime 9`). Proposal: the record `minute` is `gameTime` (whole number) and `added_time` the event's `addedTime`, only when it is above 0.
2. Event kinds with no record: "Goal Disallowed" (VAR), a card to a coach (`notInPlay: true`), and any kind no sample shows (own goal, red card, second yellow, missed penalty). Proposal: skip and count disallowed goals and coach cards as not events; an unknown kind in a configured league raises (as for status).
3. Goals and the score: the count of goals per team equals the score (5 and 6 in the finished game). Should the parse compare them and raise or warn on a mismatch, or leave it to the validator (A11)?
4. Lineups: take only "Starting" and "Substitute" and skip "Missing" and "Management" (the reader already skips status 4)? Is a "Missing" player (injured) a lineup entry or not?
5. Assists exist in 365Scores (`extraPlayers[0]`); D3 expected none. May the goal record carry them for the fallback?
6. No sample shows a probable lineup or a game data of a game not started: should a missing `events` list or lineup be an empty result (valid) or a raise?

## A17b step 1: event mapping, minute, team side, record room

**Environment.** Code, `uv sync --locked`, ruff and the full check ran. No live 365Scores request.

### What changed
- New in `src/fanfeed/sources/scores365/`: `event_kinds.py`, `event_minute.py`, `event_side.py`.
- Edited `src/fanfeed/sources/records.py` (record extension, below).
- New `tests/unit/test_scores365_event_mapping.py`. No dependency, setting or sample change.

### Event mapping table
Key: `eventType.id` + `eventType.subTypeId`. Counted with a regular expression over the raw text of the finished (F) and live (L) game data samples, and again by loading the JSON.

| Raw pair | Raw names | Our kind | F | L |
|---|---|---|---|---|
| 1, 1 | Goal / Field Goal | goal, regular | 10 | 0 |
| 1, 3 | Goal / Penalty | goal, penalty | 1 | 0 |
| 2, -1 | Yellow Card | card, yellow | 2 | 3 |
| 1000, -1 | Substitution | substitution | 9 | 0 |
| 11, 25 | Goal Disallowed / Var | unmapped on purpose | 0 | 1 |

### Decisions
- Own goals: unobserved. Which team they count for is unknown. An unknown goal subtype is unrecognised.
- Penalty goals: subtype 3, no `extraPlayers`. A penalty goal is an ordinary goal record.
- Missed penalties, red cards, second yellows: unobserved, so unrecognised. The raw ids and names stay in the lookup result.
- VAR: a cancelled goal IS shown (live sample), but it has no `playerId`, and event records have no status field. No `voided` record can be built, so it is unmapped.
- Coach card (`notInPlay: true`, live sample): the table maps it as a yellow card. Step 2 must decide whether to keep it.
- Assists: they exist. `extraPlayers[0]` on a goal (10 of 11 goals; see A17 step 1). Absent stays None.
- Substitution: `playerId` comes on, `extraPlayers[0]` goes off.

### Minute and side
- Minute: `gameTime` (float) is the minute; `addedTime` is separate (0 means none; 5 and 9 seen). The display (`90'`) hides added time. No text such as `45+2`, extra time or shoot-out marker was seen.
- Side: `competitorId` is a team id. The game data holds ids and names; payload names win, and caller names must match them exactly.

### Record extension
All optional, default None: `source_player_id` (goal, card, lineup entry), `assist_source_player_id` (goal), `player_on_source_id` and `player_off_source_id` (substitution). The lineup entry already had `shirt_number` and `position`. No assembly was built.

### Real output of the checks
- `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy` (320 files): passed.
- `pytest`: 4868 passed, 88 skipped, 39 errors (the known missing `HANDMADE_small.har`, left out of the zip).
- `samples check`: no rule violations. `GET /health`: 200.
- Sample checksums in `tests/fixtures/scores365/`: identical before and after.

### Not verified
Anything in the live site; every unobserved state above; `extraPlayers[0]` as assist on other matches.

### Open problems
For step 2: skip and count coach cards and disallowed goals? Should an unknown event kind raise, or be skipped and counted?

## A17b step 2: parse_match_events and real-sample checks

**Environment.** Code, `uv sync --locked`, ruff, mypy, pytest and the service ran (Python 3.13 fetched by `uv`). Internet only to the package hosts; no 365Scores request was made. The only data read is the real samples.

### What changed
- New `src/fanfeed/sources/scores365/events_parser.py`: `parse_scores365_match_events(raw, *, home_team_name=None, away_team_name=None)` and `Scores365EventError` (a `SourceFormatError` with `position` and `step`). The name follows `parse_scores365_fixtures` and `parse_scores365_live_state`, so it does not clash with the Flashscore `parse_match_events`.
- New `tests/unit/test_scores365_events_parser.py` (58 tests).
- Edited `docs/BUILD_LOG.md` only (this section and the owner steps). No dependency, setting, sample, record model or earlier test was changed. No bug was found in step 1 or earlier.

### How it works
It only assembles: `read_game_detail` (raw entries) -> `lookup_event_kind` (step 1 table) -> `read_event_minute` -> `resolve_team_name` -> the three A06b record models -> `build_result` (source, `fetched_at` from the response, SHA-256 of the body). Pure: no I/O, no clock. Records come in file order. `match_id` is the game `id` as text (the payload has it, so the caller binds nothing). The team names are the payload names; the optional caller names are a cross-check and must equal them (step 1 rule).

### Field mapping (evidence: finished sample F = game 4750769, live sample L = game 4741992)
| Record field | Raw source | Evidence |
|---|---|---|
| `match_id` | `game.id` as text | F "4750769", L "4741992" |
| goal: `player_name`, `source_player_id` | `playerId` -> `game.members[].name`, id as text | F events[0]: 64497047, "Marc Pubill" |
| goal: `assist_player_name`, `assist_source_player_id` | `extraPlayers[0]`; key missing or empty gives None | F events[0]: 5533521, "Lee Kang-in"; events[17] (penalty) has no key |
| card: player, `source_player_id`, `colour` | `playerId`; colour from the table (yellow) | F events[16]; L events[1] |
| substitution: on / off | `playerId` on, `extraPlayers[0]` off | F events[6]: Koke (79718) on, Pablo Barrios (63125761) off |
| `minute`, `added_time` | `gameTime` (6.0 -> 6), `addedTime` (0 -> None) | F events[20]: 90.0 and 5; events[21]: 90.0 and 9 |
| `team_name` | `competitorId` -> home or away payload name | F: 134 Atletico Madrid, 146 Real Betis |
| `source_event_id` | always None | no sample event has an incident id |
| raw kind text | not carried | the A06b event records have no field for it |

### Decisions
- **Coach card: skipped and counted.** L events[3] is a yellow card with `notInPlay` true for member 82034, Mikel Arteta. In the same sample he has `jerseyNumber` -1 in `game.members` and is lineup status 4 "Management" (position id 0). A coach is not a player, so no card record is made. A card with `notInPlay` true is skipped with the warning "a card marked not in play". `notInPlay` on a goal or substitution (never seen) raises (`Scores365EventError`, step `flags`) rather than being skipped, so a goal can never vanish silently. The meaning of `notInPlay` is UNVERIFIED beyond that one event.
- **VAR "Goal Disallowed" (11/25): skipped and counted**, with the warning "a kind seen in a sample and not mapped (type id 11, sub type id 25)". The live score is 0-0 and no goal record exists, so the goal counts stay consistent.
- **Unrecognised kinds: skipped, counted, one warning per entry** (`skipped entry at position N: unrecognised event kind (type id X, sub type id Y)`). Only the numeric ids are in a warning, never names or other body text. A known type with an unknown or missing sub type is unrecognised, never fatal.
- **`order` is not used as an id.** `order` (1..22 in F, 1..4 in L) and `num` are positions in the list. Whether `order` stays stable between two polls of one game is UNVERIFIED, so `source_event_id` stays None. This matters for the dedupe step (A14 / A17c).
- **Own goals, penalties, second yellows, cancelled goals follow step 1:** a penalty goal is an ordinary goal record (the record cannot tell it apart, see open problems); own goals, red cards, second yellows and missed penalties are unobserved, so they are unrecognised and skipped; a cancelled goal has no record.
- **More than one extra player:** only the first is read (the assist, or the player off) and a warning says so (never observed). An extra player id with no member name keeps the id, leaves the name None for an assist and raises for a player off; a warning is added for the assist.
- **Position** is the index among the event entries (the reader's number); non-event items would not move it (observed: 0 such items).
- **Not built here (A17c):** empty answer or HTTP 204, content type, duplicates, truncation, implausible minute or goal count warnings, contract kit run.

### Errors
All are `SourceFormatError`s that name the entry and never hold a value: the reader's structure errors pass through; `Scores365MinuteError` (unreadable minute, display text, missing added time); `Scores365SideError` (id is neither side, no name, a payload name differing from the caller's); `Scores365EventError` (missing player name or player off, `notInPlay` on a goal, a record the model refuses, for example an assist equal to the scorer). The first failing entry stops the parse: never a partial result.

### Results on the real samples
Independent count: plain `json.loads` over `game.events` grouped by `eventType.id` and `subTypeId`, and a second count with `str.count` over the raw text.

| Sample | Raw entries | Goals | Cards | Substitutions | Skipped |
|---|---|---|---|---|---|
| F (finished) | 22 | 11 (10 regular, 1 penalty) | 2 yellow | 9 | 0 |
| L (live) | 4 | 0 | 2 yellow (3 raw, 1 coach card) | 0 | 2 (VAR entry, coach card) |

- **Goal counts versus the score** (the sample's own score, read from the raw `homeCompetitor.score` and `awayCompetitor.score`): F Atletico Madrid 5 goal events, 5.0 in the sample; Real Betis 6, 6.0. External hint (a hint only): 5 and 6. L: 0 and 0, 0 and 0. No mismatch. Neither sample has an own goal.
- **Assists exist on this source.** 10 of 11 goals in F have `extraPlayers` with one id; the one without is the penalty goal (events[17], Alex Grimaldo), whose assist stays empty.
- **Minute consistency.** In file order the (`gameTime`, `addedTime`) pairs never decrease in either sample: no exception. `order` is 1..22 and 1..4 in file order. Two events have added time: 90+5 (yellow card) and 90+9 (goal).

### Hand-checked events (read from the raw sample, not from the parser; the tests carry the same comments)
- F events[0] (first event): goal, Atletico Madrid, 6', Marc Pubill, assist Lee Kang-in.
- F events[2]: goal, Real Betis, 39', Isco, assist Hector Bellerin.
- F events[6]: substitution, Atletico Madrid, 56', Koke on, Pablo Barrios off.
- F events[16]: yellow card, Real Betis, 78', Marc Bartra.
- F events[17]: penalty goal (1/3), Atletico Madrid, 81', Alex Grimaldo, no assist.
- F events[18]: goal, Real Betis, 86', Troy Parrott, assist Dani Ceballos.
- F events[20]: yellow card with added time, Real Betis, 90+5, Dani Ceballos.
- F events[21] (last event): goal with added time, Real Betis, 90+9, Abde Ezzalzouli, assist Antony.
- L events[1]: yellow card, Arsenal, 12', Riccardo Calafiori; L events[0] and [3] checked as skipped.
- **Kinds the samples do not show:** own goal, missed penalty, red card, second yellow, extra-time or shoot-out events, a VAR-confirmed goal, a card for a substitute or a player not on the pitch, and any event with more than one extra player. None of these is mapped.

### Time and memory (largest game data sample, F, 134,727 bytes, 22 records)
- Time: 1.64 ms fastest, 1.82 ms median, 1.99 ms slowest over 20 runs after a warm-up (Linux, this build host).
- Memory: `tracemalloc` peak 623 KiB while parsing; 37 KiB kept by the result. The test asserts generous bounds only (under 5 s, under 32 MiB).

### Real output of the checks (the line of FORMATTING RULES rule 4)
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages  -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     340 files already formatted
uv run mypy .                    Success: no issues found in 322 source files
uv run pytest                    4926 passed, 88 skipped, 39 errors in 72.90s
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
```
- `ruff format .` was run after every code change.
- 4868 passed before, 4926 now: 58 new tests, none skipped, none weakened or deleted.
- The 39 errors are the known missing `HANDMADE_small.har` (left out of the zip by the zip rule; they pass on the owner's machine). Not new failures.
- The 88 skips are in `tests/integration` (database and opt-in smoke tests).
- `GET /health` on `PORT=18080`: HTTP 200, `"status":"ok"`.
- SHA-256 of every file in `tests/fixtures/scores365/` (15 files, `_notes.md` included) before and after: identical.
- Mutation checks on the parser (added time dropped, coach card kept, `order` used as the event id, home id read from the away side, assist read from the last extra player, unrecognised kind raising) each made at least one test fail, then the file was restored.

### What was NOT verified
Anything on the live site; every kind in "not show" above; that `extraPlayers[0]` is the assist on any match but the one finished sample (it matched its goals, not other games); the meaning of `notInPlay`; that `order` is stable between polls; a game not started (no sample: whether `events` is missing or empty); a malformed `extraPlayers` (the reader turns a wrong-typed key into None, so the parser sees "no assist"); timing on the real 512 MB host.

### Open problems and questions
1. The A06b event records have no raw-kind field, so a penalty goal looks like any goal and the raw type ids survive only in the warnings of skipped entries. Do you want an optional `raw_kind` text field on the three event records (a record extension like step 1's)? Not built.
2. The VAR "Goal Disallowed" entry cannot become a record (no player, no status field). Do you want a voided or cancelled state on the event record in a later step?
3. Whether the dedupe step may use `order` (or `order` plus kind and team) as a key needs a second poll of one live game; no sample has one.
4. The empty answer (HTTP 204) is valid for match detail under A06b but is not handled here (A17c, as in A17a).

### Questions that block step 3 (the lineup mapping)
- `LineupRole` has only `starter` and `bench`. Which should "Missing" (status 3, injured or doubtful) players get, or should they be skipped and counted?
- The coaches (status 4 "Management") are skipped by the reader as non-player markers. Confirm that `parse_lineups` keeps skipping and counting them.
- What goes into `position`: the raw `position.name` (for example "Goalkeeper") as given, or the short `formation.shortName`?
- Is a team with no `lineups` object (not published) an empty result or an error?

## A17b step 3: lineup mapping and parse_lineups

**Environment.** Code, `uv sync --locked`, ruff, mypy, pytest and the service ran. Internet only to the package hosts; no 365Scores request was made. Only the real samples were read.

### What changed
- New `src/fanfeed/sources/scores365/lineup_mapping.py` (the mapping, typed frozen rows `LINEUP_STATUS_ROWS`, `lookup_lineup_status`).
- New `src/fanfeed/sources/scores365/lineups_parser.py`: `parse_scores365_lineups(raw, *, home_team_name=None, away_team_name=None)` and `Scores365LineupError` (a `SourceFormatError` with `position` and `step`). The name follows `parse_scores365_match_events`, so it does not clash with Flashscore names.
- New `tests/unit/test_scores365_lineups_parser.py` (39 tests).
- Edited `docs/BUILD_LOG.md` only. No dependency, setting, sample, record model, reader or earlier test was changed. No bug was found in earlier steps.

### The lineup mapping (evidence: finished F = game 4750769, live L = game 4741992)
The lineups sit in the game data, under `game.homeCompetitor.lineups.members` and `game.awayCompetitor.lineups.members` (A17 part 2a). Starter or bench is the member's own `status` (whole number) with `statusText`. Counted by `json.loads` with a `Counter` per side, and by `str.count` of `"statusText":"..."` in A17 part 2a (agree).

| `status` | `statusText` | Our role | F | L |
|---|---|---|---|---|
| 1 | Starting | starter | 22 | 22 |
| 2 | Substitute | bench | 24 | 18 |
| 3 | Missing | not a lineup entry (injured or doubtful): skipped, counted | 4 | 5 |
| 4 | Management | not a lineup entry (the coach): skipped, counted (by the reader) | 2 | 2 |

No other status value is in the samples: "not observed in samples". An unknown status is skipped, counted and warned (ids only), never guessed. A `statusText` that contradicts its `status` raises (step `marker`); a missing text is accepted.

**Record fields.** `match_id` = `game.id` as text. `team_name` = payload name of the side's team (step 1 rule; caller names must be equal). `player_name` = `game.members[].name` as written. `source_player_id` = the lineup member `id` as text (the same id as `playerId` in the events; the `athleteId` is a different number in every case: 0 of 99 lineup members have `athleteId` equal to `id`). `role` from the table. `shirt_number` = `jerseyNumber`. `position` = raw `position.name`.

**Position vocabulary (raw, NOT mapped).** The A06b `position` is free text with no defined vocabulary, so the raw `position.name` is carried. Counts over the players that become records (status 1 or 2):
- F (46 players): Goalkeeper 5, Defender 16, Midfielder 14, Attacker 11 (home: GK 3, Def 8, Mid 7, Att 5; away: GK 2, Def 8, Mid 7, Att 6).
- L (40 players): Goalkeeper 4, Defender 16, Midfielder 11, Attacker 9 (home: GK 2, Def 8, Mid 5, Att 5; away: GK 2, Def 8, Mid 6, Att 4).
The values are only "Goalkeeper", "Defender", "Midfielder", "Attacker" (checked by test against the raw text); the coach has "Management" (id 0), a "Missing" player has a normal position. The finer role (`formation.name`, e.g. "Centre Back") is left out.

**Shirt numbers.** Whole numbers 1 to 82 in the samples, from `game.members[].jerseyNumber`; the coach has -1 (not a record). Every record has one.

**Other raw fields seen on a lineup player, NOT carried (the record has no field):** `formation` (detailed role id, name, shortName; missing on 1 to 2 players per lineup), `yardFormation` (pitch place), `ranking` (rating, only on players who played: F 16 and 15, L 11 and 11), `substitution` (F 5 and 4 bench players), `injury` (only status 3), `athleteId`, `shortName`, `competitorId` (0 on every member), team `formation` text ("4-4-2", "4-2-3-1") and `lineups.status` ("Confirmed" in all four). No captain field exists in the samples. Questions for later: do we want a rating, the team formation text or a captain flag on the lineup record?

### How `parse_scores365_lineups` works
`read_lineups` (raw entries, the coach markers) + `read_game_detail` (payload team ids and names) + `lookup_lineup_status` + `resolve_team_name` + `build_result` (source, `fetched_at` of the response, SHA-256). Pure. Per entry: side check, status lookup (unknown: skip), text check, not-an-entry (skip), team name, record. The result's `skipped` = the reader's coach markers + status 3 + unknown statuses; `warnings` has one line for the coaches and one line per other skipped entry (position and status id only). Entry `position` is the reader's index over all entries (Missing players count, the coach does not).

**Raises** (`Scores365LineupError`, text names the position and step, never a value): contradicting status text, missing player name, a side that is not home or away or does not match the team id, a record the model refuses (field names only, e.g. a shirt number of 0). `Scores365SideError` for team names that disagree or are missing. The reader's structure errors pass through. The first failing entry stops the parse.
**Unpublished or empty lineup:** a competitor without `lineups`, or no members, gives an empty valid result per A06b. No sample shows it (A17 part 2a: "not observed in samples"), so the tests are MADE UP.

### Counts on the real samples
| Sample | Team | Starters | Bench | Missing (skipped) | Coach (skipped) | Records |
|---|---|---|---|---|---|---|
| F | home 134 Atletico Madrid | 11 | 12 | 2 | 1 | 23 |
| F | away 146 Real Betis | 11 | 12 | 2 | 1 | 23 |
| L | home 104 Arsenal | 11 | 9 | 3 | 1 | 20 |
| L | away 110 Manchester City | 11 | 9 | 2 | 1 | 20 |

Every team has eleven starters (observed, not assumed). Independent count: `json.loads`, members grouped by `status` per side. Records (46 and 40) + the entries skipped by the parser (4 and 5 Missing) = the reader's entries (50 and 45); the 2 coaches per sample are the reader's markers.

### Hand-checked entries (read from the raw sample; the tests carry the same comments)
| Where read | Player | Id | Shirt | Position | Role |
|---|---|---|---|---|---|
| F home `members[0]` (first record) | Jan Oblak, Atletico Madrid | 325326 | 13 | Goalkeeper | starter |
| F home `members[5]` | Álex Baena | 49550597 | 10 | Attacker | starter |
| F home `members[12]` | Rodrigo Mendoza | 67212231 | 4 | Midfielder | bench |
| F away `members[0]` | Álvaro Vallés, Real Betis | 18094605 | 1 | Goalkeeper | starter |
| F away `members[5]` | Marc Roca (no `formation` object) | 3143139 | 21 | Midfielder | starter |
| F away `members[22]` (last record) | Rodrigo Riquelme | 30465820 | 17 | Attacker | bench |
| L home `members[0]` (first record) | David Raya, Arsenal | 537419 | 1 | Goalkeeper | starter |
| L away `members[3]` | Abdukodir Khusanov, Manchester City | 67820202 | 45 | Defender | starter |
| L home `members[19]` | Viktor Gyökeres | 3287853 | 14 | Attacker | bench |
| L away `members[19]` (last record) | Allan Elias | 76945914 | 37 | Attacker | bench |
Also checked: Missing players Alexander Sorloth (392549) and Iker Losada (35134894) and the coach Mikel Arteta (82034) are NOT records.

### Time and memory (this build host, Linux, Python 3.13)
| Sample | Bytes | Records | Time (20 runs, min / median / max) | `tracemalloc` peak | Kept |
|---|---|---|---|---|---|
| F (largest) | 134,727 | 46 | 3.57 / 3.67 / 4.35 ms | 672 KiB | 65 KiB |
| L | 87,945 | 40 | 2.30 / 2.43 / 2.71 ms | 443 KiB | 54 KiB |
The body is decoded twice (`read_lineups` and `read_game_detail`); this is why it is about twice the events parser (1.8 ms). The test asserts only generous bounds (5 s, 32 MiB).

### Real output of the checks (rule 4 line)
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages  -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     343 files already formatted
uv run mypy .                    Success: no issues found in 325 source files
uv run pytest                    4965 passed, 88 skipped, 39 errors in 87.78s
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
```
- `ruff format .` was run after every code change.
- 4926 passed before, 4965 now: 39 new tests, none skipped, none weakened or deleted.
- The 39 errors are the known `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` (all 39 `E` lines name it; none other). Left out of the zip by the zip rule; they pass on the owner's machine. Not new failures.
- The 88 skips are `tests/integration` (database and opt-in smoke tests), as before.
- `GET /health` on `PORT=18080`: HTTP 200, `"status":"ok"`.
- SHA-256 of all 15 files in `tests/fixtures/scores365/` before and after: identical (`diff` empty).
- Mutation checks (bench mapped to starter, `athleteId` used as the id, `formation.name` used as the position) made 5, 4 and 6 tests fail; the files were restored byte for byte.

### What was NOT verified
Anything on the live site; a lineup that is probable or not published (no sample: the empty-result tests are MADE UP); a status other than 1 to 4; whether "Missing" players should ever be bench entries (decided below, not a sample fact); a captain; that `id` is stable between polls; the real host's time and memory.

### Decisions and assumptions
- Missing (status 3) players are skipped and counted, following the task rule that injured or unavailable players are not lineup entries. Their data stays in the raw reader.
- `position` = raw `position.name` (the four broad values), not `formation.shortName`, because it is the vocabulary the reader keeps for every entry (the finer role is missing on a few players).
- `source_player_id` = the lineup member `id`, not `athleteId`, so lineups and events share one id.
- A contradicting `statusText` raises; a missing one does not.
- The parse reads the body twice rather than changing the earlier readers.

### Open problems
1. The reader counts a lineup member with no whole-number `id` or `status` as a coach marker, so the parser cannot raise for "a missing marker" (the task asks for a raise). Not observed in samples; changing the reader is outside this step. Suggest A17c makes the reader report such items separately.
2. An empty answer (HTTP 204), duplicates, truncation and the contract kit run are A17c.
3. Whether a game with unpublished lineups returns no `lineups` object or another shape is unknown.

### Questions that block step 4 (consistency checks and summary)
- Should the check events versus lineups raise or only warn when an event player is not in the lineup (for example a coach card, which is already skipped) or a substituted-on player is a starter?
- Should a Missing player or the coach ever be needed by those checks (the coach Arteta has a card event)? Today neither is a lineup record.

## A17b step 4: consistency checks and summary

**Environment.** I could run code, `uv sync --locked`, ruff (lockfile version), mypy, pytest and the service (Python 3.13). Internet only to the package hosts (a request to the package index returned 200); no 365Scores request was made. The only data read is the real samples.

### What changed
- New `tests/unit/test_scores365_consistency.py` (16 tests). No source code under `src/` changed: the tests found no bug.
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: the A17b row and the other rows were checked and still match what was built (no change needed); the "Sample needs" row for A17 to A18 got the samples the sweep shows missing (below).
- `docs/BUILD_LOG.md`: this section, "A17b summary", new owner steps (the previous owner steps were replaced).
- No dependency, setting, record model, sample or earlier test was changed.

### The sweep (the A17 coverage table decides which sample goes to which parser)
| Sample | Parser | Records | Skipped |
|---|---|---|---|
| `match_detail_finished_20261211-103835.json` (F, game 4750769) | `parse_scores365_match_events` | 22 | 0 |
| F | `parse_scores365_lineups` | 46 | 6 (4 Missing + 2 coaches) |
| `match_detail_live_20261129-164915.json` (L, game 4741992) | `parse_scores365_match_events` | 2 | 2 (VAR entry, coach card) |
| L | `parse_scores365_lineups` | 40 | 7 (5 Missing + 2 coaches) |
| `live_list_na_20261129-092659.json`, `fixtures_na_20261211-103835.json` | not parsed: day lists, games only; used only as the A17a side of the cross-parser check | | |
| `fixtures_na_20261211-104139.json` | not parsed: LaLiga standings | | |
| `unlabeled_unlabeled_20261129-092718.json` | not parsed: Premier League standings | | |
| `unlabeled_unlabeled_20261129-092715.json` | not parsed: catalogue of popular teams | | |
| `lineups_live_20261129-164927.json` | not parsed: availability metrics, not a lineup | | |
| `match_detail_live_20261129-164915-2.json`, `match_detail_finished_20261211-103835-2.json`, `match_detail_finished_20261211-104132.json` | not parsed: statistics (D18) | | |
| `match_detail_live_20261129-164952.json` | not parsed: news | | |
| `match_detail_finished_20261211-103836.json` | not parsed: odds teaser of two OTHER games | | |
| `match_detail_finished_20261211-103836-2.json` | not parsed: play-by-play preview | | |
| `match_detail_finished_20261211-104008.json` | not parsed: suggested games | | |
| `_notes.md`, `.gitkeep` | not samples | | |

Records plus skipped equal the raw entries: events 22 and 4; lineup members 52 and 47 (26+26 and 24+23), counted by `json.loads`. The inventory test fails if a file is in neither the parsed nor the not-parsed list.

### Events versus lineups (real samples, 0 mismatches)
Checked per record, by source player id when both sides have one (always the case here), and the name must also be equal:
- 11 goal players, 10 assist players, 4 card players, 9 players on and 9 players off (F and L together): every one is in the lineup of the SAME team. Mismatches: 0. Nothing needed explaining (`EXPLAINED_MISMATCHES` in the test is empty; a new mismatch fails the test until it is explained or the parser bug is fixed).
- Every player coming on is a bench player (role `bench`).
- Substitutions against the lineups: the raw lineup member carries a `substitution` object (`playerId` = the player who went off, `time` = minute). The set (team, player on, player off, minute) built from those objects is EQUAL to the set built from the 9 substitution events (5 + 4 members; 9 events; none in L). So every bench player who came on is the "player on" of exactly one event, and every event is explained by one lineup member.
- Every substituted-off player is a starter (all 9 are) or a bench player who came on. A player never comes on twice or goes off twice.
- Cards: L has a card for the coach (skipped by step 2), so no card record names a non-player. Arsenal's yellow cards at 12' and 13' (Calafiori, Merino) are lineup players.
- Mutation checks (player on id read from the off player; wrong team name on events) made 2 and 4 of the new tests fail; the file was restored byte for byte.

### Cross-parser agreement with A17a (same game id)
- Fixture records come from the day list that holds the game: F from `fixtures_na_20261211-103835.json` (game 4750769: Atletico Madrid v Real Betis), L from `live_list_na_20261129-092659.json` (game 4741992: Arsenal v Manchester City).
- The set of lineup team names equals {fixture home, fixture away}; event team names are within it; passing the fixture names as the caller names gives results EQUAL to the payload-name parse; the home lineup block comes first.
- Goal events per team equal the live state record's score of the same game data sample: F Atletico Madrid 5, Real Betis 6 (sample 5.0 and 6.0); L 0 and 0. External hint (hint only): 5 and 6: agrees. No own goal is in the samples, so a goal counts for the team on the event.

### Invariants on all records (F and L, both parsers, 110 records)
- Every record re-validates against its model; `source` is 365Scores; `fetched_at` is UTC-aware and equals the response's; no datetime field is naive; `body_sha256` is present and equals the SHA-256 of the body; `match_id` is the game id.
- Every `source_player_id` (and assist, player on, player off id) is non-empty text without surrounding spaces; in the real samples every lineup entry and every event record has one.
- No lineup player appears twice for a team (checked by id and by name).
- Largest event minute seen: 90 (with added time 5 and 9, so 90+9; the minute field never goes above 90 in these samples). The test bound is 130, a sanity bound written in the test, NOT a source rule: A17c will document the bound it hardens with.
- Assists: a goal record has an assist exactly when the raw event has a non-empty `extraPlayers` (10 of 11 goals; the penalty has none), and the assist id equals `extraPlayers[0]`.

### Time and memory (this build host, Linux, Python 3.13; `tracemalloc` ON, which slows parsing a lot)
| What | Time | Peak (`tracemalloc`) |
|---|---|---|
| Both parsers over both assigned samples (4 parses, 110 records) | 59 to 62 ms (3 runs) | 703 KiB |
| Largest sample (F, 134,727 bytes), both parsers | 36 to 40 ms (3 runs) | 675 KiB |
Without `tracemalloc` the step 2 and step 3 numbers apply (1.8 ms and 3.7 ms for F). The test asserts only generous bounds (30 s and 10 s, 64 MiB), far below the 512 MB host.

### Network, determinism, samples
- Both parsers take a `RawResponse` and have no fetcher, so a socket `connect` and `getaddrinfo` that raise are patched in; both were called 0 times, and parsing again gives equal results.
- A test hashes the real samples before and after running both parsers and compares: equal (the session guard does the same for the whole run). Tests that need the real samples skip with a reason when they are absent.

### Real output of the checks (the line of FORMATTING RULES rule 4)
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages  -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     344 files already formatted
uv run mypy .                    Success: no issues found in 326 source files
uv run pytest                    4981 passed, 88 skipped, 39 errors
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
```
- Because the 39 known errors make pytest exit non-zero, the `&&` chain stops there in this build host; `samples check` was run separately and passed. On the owner's machine the `.har` file exists.
- `ruff format .` was run after every code change (one test file reformatted, then clean).
- 4965 passed before, 4981 now: 16 new tests, none skipped, none weakened or deleted. The 88 skips are `tests/integration` (database and opt-in smoke tests).
- The 39 errors are the known `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` (all 39 `E` lines name it; none other). Not new failures.
- `GET /health` on `PORT=18080`: HTTP 200, `"status":"ok"`, database `not_configured`.
- Mypy had one error in the first draft of the new test (an untyped list); fixed, not a source change.

### Sample checksums (SHA-256, all 16 files of `tests/fixtures/scores365/`, `.gitkeep` and `_notes.md` included)
Before:
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```
After:
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```
The two lists are identical (`diff` empty).

### What was NOT verified
Anything on the live site; every state no sample shows (own goal, red card, second yellow, missed penalty, VAR-confirmed goal, extra time or shoot-out events, a lineup that is probable, unpublished or of an abandoned game, a status other than 1 to 4); that `extraPlayers[0]` is the assist and that the lineup `substitution` object is the substitution on any match but F; that event `order` and member `id` are stable between polls; timing on the real 512 MB host (the numbers above are from this build host).

### Decisions and assumptions
- The events-versus-lineups check is a test that lists every mismatch and fails only on one that is not in `EXPLAINED_MISMATCHES` (empty): this keeps it informational on real data but makes a new quirk visible.
- The raw lineup `substitution` object is read only inside the test as independent evidence; no source code reads it and no record carries it.
- A goal counts for the team on the event (no own goal observed).
- Time and memory are measured with `tracemalloc`, which makes the parse about 10 to 20 times slower than a plain run; the bounds are generous so the test cannot be flaky.

### Open problems
1. Own goals, red cards, second yellows, missed penalties and VAR-confirmed goals have no sample, so their mapping (and an own goal's team side) cannot be checked.
2. The lineup reader counts a member with no whole-number `id` or `status` as a coach marker (step 3, open problem 1).
3. The two day lists used for the cross-parser check are the only A17a data of these games; a live game state is not compared (captured hours apart).

## A17b summary

### What A17b built (steps 1 to 4)
1. Step 1: the event mapping table (`event_kinds.py`), minute reading (`event_minute.py`), team side (`event_side.py`) and the optional record fields.
2. Step 2: `parse_scores365_match_events` with `Scores365EventError` and its real-sample tests.
3. Step 3: the lineup mapping (`lineup_mapping.py`) and `parse_scores365_lineups` with `Scores365LineupError`.
4. Step 4: the consistency checks (events versus lineups, cross-parser agreement with A17a, invariants, time and memory), the sample-needs update and this summary. No source change.

Not built: duplicates, truncation, empty answer, contract kit, adapters, registry, smoke test (A17c), linking (A16, A18), dedupe keys, pipelines and database (A14, A14a), the fallback switch (A19).

### The final event mapping table (key: `eventType.id` + `subTypeId`)
| Raw pair | Raw names | Our kind | F | L |
|---|---|---|---|---|
| 1, 1 | Goal / Field Goal | goal | 10 | 0 |
| 1, 3 | Goal / Penalty | goal (an ordinary goal record: the record cannot tell it apart) | 1 | 0 |
| 2, -1 | Yellow Card | card, yellow (a card with `notInPlay` true, the coach, is skipped and counted) | 2 | 3 (1 coach) |
| 1000, -1 | Substitution | substitution (`playerId` on, `extraPlayers[0]` off) | 9 | 0 |
| 11, 25 | Goal Disallowed / Var | not mapped on purpose: skipped and counted | 0 | 1 |
Any other pair: skipped, counted and warned with the numeric ids only.

### How the special cases appear
- Own goals: unobserved; unrecognised and skipped today.
- Penalties: observed once (1/3, F 81', no assist); an ordinary goal record.
- Second yellows and red cards: unobserved; unrecognised and skipped today.
- Cancelled goals: observed once in L as VAR "Goal Disallowed", with no player; skipped and counted, no record. The live score is 0-0.
- Assists: present (`extraPlayers[0]`, 10 of 11 goals in F); the assist stays empty when the source gave none (the penalty).

### The lineup mapping
Lineups are `game.homeCompetitor.lineups.members` and `game.awayCompetitor.lineups.members`. The marker is the member's `status`: 1 Starting is starter, 2 Substitute is bench, 3 Missing is skipped and counted, 4 Management (the coach) is skipped and counted by the reader. Roles seen: starter and bench; every team has 11 starters (F: 12 bench each side; L: 9 each). Position vocabulary (raw `position.name`, not mapped): Goalkeeper, Defender, Midfielder, Attacker. `shirt_number` is `jerseyNumber` (1 to 82 seen); `source_player_id` is the member `id` (the same id as `playerId` in events).

### The team side form
`homeCompetitor` or `awayCompetitor` of the game data, matched with `competitorId` on events; the record carries the PAYLOAD team name, and caller names must equal it.

### Record extension
Step 1 only: optional `source_player_id`, `assist_source_player_id`, `player_on_source_id`, `player_off_source_id` (default None). Steps 2 to 4 added none.

### The largest minute seen
90 (with added time 5 and 9); no extra-time minute exists in the samples.

### Everything still UNVERIFIED
The live site and all request details; the unobserved kinds above; `notInPlay`'s meaning beyond one coach card; that `order` and ids are stable between polls; `extraPlayers[0]` as the assist on other games; a lineup that is not published or of an abandoned game; the meaning of statuses other than 1 to 4; the real host's time and memory.

### Open questions for A17c
1. Should an unknown event kind in a game of our leagues stay "skipped and warned", or raise, as an unknown status does?
2. The event records have no raw-kind field and no cancelled state (a penalty looks like any goal; a disallowed goal has no record). Do you want an optional `raw_kind` and a cancelled marker (a record extension)? A17c's contract kit may need them.
3. Which maximum minute should the hardening use (90, plus 30 for extra time, plus added time)? The step 4 test uses a sanity bound of 130.
4. The reader treats a lineup member without a whole-number `id` or `status` as a coach marker: may A17c make the reader report such members separately?
5. An empty answer (HTTP 204), a game not started (no `events`, `lineups`) and unpublished lineups: valid empty result (A06b) for all three?

## A17c step 1: shared hardening and fixtures parser (build 34)

**Environment of this build.** I could run code and ruff 0.17.6 (Python 3.13.14). `uv sync --locked` worked (package registry reachable). No live 365Scores request was made: only the real samples were read.

### What changed
- New: `src/fanfeed/sources/scores365/answer_checks.py`, the ONE place for the shared pieces: `open_answer(raw, capability, required)` (the response check, truncation included), `check_content_type`, `duplicate_warning(first_seen, kind, item_id, position)`. Steps 2 to 4 call these.
- `fixtures_parser.py`: the hardening rules below. A17a mapping unchanged.
- `games_reader.py`: one small refactor, `games_of(source, top)` reads an already decoded answer so the body is decoded once; `read_games` now calls it and behaves as before.
- New tests: `test_scores365_answer_checks.py` (45), `test_scores365_fixtures_hardening.py` (49), `test_scores365_fixtures_contract_kit.py` (1).
- Not changed: the live state, events and lineups parsers, any earlier test, any sample, `pyproject.toml`, dependencies, `tests/contract_kit/`, records, `ParseResult`, CLAUDE.md, docs/07. No record or warning extension was needed (A07b's `ParseResult.warnings` is used).

### The shared check, in order
1. HTTP 204: the A06b table (`answer_is_empty`): fixtures raises `SourceEmptyResultError`; live state, events and lineups get None (valid empty result).
2. Empty or whitespace body with another status: fixtures raises the changed-format error (the A07b and contract kit rule); the other three get None (the A06b table, as the Rubiscore and Flashscore events parsers do). For steps 2 to 4 this means the kit's "empty body" sub-case is a documented exception, as in A13c.
3. A content type that is not JSON raises (a missing header is accepted).
4. A body that is not one JSON object raises (HTML or challenge page, text, `null`, a list, bad UTF-8, too deep, any cut).
5. A `requestedUpdateId` other than -1 raises.
6. No `games` list (or no `game` object, for the other parsers) raises.

A parser never raises `SourceBlockedError`: the fetch layer (`check_response`) does, when a web page arrives where JSON was asked for. A test shows it passing through `fetch_and_parse`. Nothing works around a block (D12).

### Fixtures parser rules
- A `games` list with items but no game entry raises. `[]`, or a list without games of ours, is a valid empty result.
- An item without a whole-number `id` that has `homeCompetitor`, `awayCompetitor` or `startTime`, of our competition or of an unreadable one, raises and names its position. Before this step such a game was silently counted as skipped. Of another competition it is still only counted.
- A missing required field raises with the position (13 fields tested). Home equal to away raises (A17a, unchanged).
- Kickoff more than 365 days from `fetched_at`: kept, one warning (exactly 365 days is inside).
- Not-started game with a score: kept, one warning. With a minute (`gameTime` other than -1, or a non-blank `gameTimeDisplay`): kept, one warning. A score on one side only is refused by the record model (A06b, unchanged).
- Finished game with no score: **still a typed error**, as since A17a. The prompt says "flagged"; a warning instead would have loosened A17a behavior and broken its test, and the prompt also says to keep that behavior.
- Same game id twice among our games: first kept, one warning. A later copy is fully checked first.

### Truncation finding
| Sample kind | Cuts tested | Result |
|---|---|---|
| Day lists (fixtures parser, both samples) | 16 through the parser (1 byte, 10, 25, 50, 75, 90, 99%, length - 1) | all raise the changed-format error |
| Every other JSON sample (game data, stats, standings and so on) | 8 each with `json.loads` only, a one-off run | all invalid JSON; their parsers are tested in steps 2 to 4 |

Evidence: every JSON sample starts with `{` and ends with `}` with nothing after it, so no proper prefix can be valid JSON. No plausibility guard was added. NOT detectable: a complete, well-formed answer that simply lists fewer games (the day lists carry no game count).

### Delta finding
No real sample is a delta-like response. Every sample that has `requestedUpdateId` holds -1; `ttl` (5 to 600) and `lastUpdateId` appear in full answers, so they are not used to judge. Small answers that do exist (statistics, suggestions, bets teaser) are full answers to other requests. The rules 5 and 6 above are therefore tested on MADE UP bodies only: what the site really returns is UNVERIFIED.

### Contract kit
`parse_scores365_fixtures` on both real day lists: 5 rules x 2 samples = 10 checks, all pass. No check is not applicable.

### Measurements
Largest games list (`live_list_na_20261129-092659.json`, 215,977 B), `parse_scores365_fixtures`: median 2.6 ms over 20 runs (2.5 to 3.2), 0.92 MB peak (`tracemalloc`), 0.017 MB held. The new test limits are 5 s and 50 MB through `fetch_and_parse`.

### Mutations tested
16 cuts; 26 missing-field removals (13 fields x 2 samples) plus 2 lost-id cases; 4 duplicate cases; 215 garbage bodies (seeded); 13 made-up bad bodies, each through the shared check and through `fetch_and_parse`; 204, HTML-as-block and empty-answer cases; 6 kickoff shifts and 6 not-started cases (controls included). Six deliberate code breakages (made, then restored) each made at least one new test fail. Home equal to away, the finished game without a score and determinism on unchanged samples are already covered by A17a tests and were not repeated.

### Real output of checks
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     348 files already formatted
uv run mypy .                    Success: no issues found in 330 source files
uv run pytest                    5076 passed, 88 skipped, 39 errors in 63.39s
uv run python -m fanfeed.tools.samples check   No rule violations.
GET /health on PORT=18080        200 {"status":"ok", ... "database":{"status":"not_configured"}}
```
The 39 errors are the KNOWN condition (`HANDMADE_small.har` is left out of the zip); 0 failures. Because of them pytest exits 1 here, so the parts of the check line were run one by one. 88 skipped: database and opt-in smoke tests in `tests/integration`. Before this step: 4981 passed, 88 skipped, 39 errors.

SHA-256 of every file in `tests/fixtures/scores365/` before and after: identical.

### What was NOT verified
- What the site returns for an error, a challenge, an unknown game, an update request or a day without games.
- Anything against the live site; the run on the 512 MB host; the database tests.
- The 39 HAR tests in this environment.

### Decisions and assumptions
- -1 is the only accepted `requestedUpdateId`; a missing key is accepted.
- Lost-id detection keys: `homeCompetitor`, `awayCompetitor`, `startTime`.
- 365-day threshold, as in A07b.

### Open problems
- The fixtures parser accepts other answers that hold a `games` list: the statistics samples give 1 record (their `startTime` is 5 h 30 min early), the suggestions sample 1, the bets teaser 2. Unchanged behavior; A17d must feed it the day list URL only, or a later step can add a layout check.
- A game that loses its `id` and all three detection keys is still only counted.

## A17c step 2: live state parser hardening

**Environment.** I could run code and ruff 0.17.6 (Python 3.13.14). `uv sync --locked` worked. No live 365Scores request was made.

### What changed
- `live_state_parser.py`: the hardening below. A17a mapping unchanged. It uses `open_answer` and `duplicate_warning` from step 1; the shared pieces are unchanged.
- New: `tests/unit/test_scores365_live_state_hardening.py`. No earlier test, sample, dependency or setting changed.

### Rules
1. Empty or whitespace body, status other than 204: changed-format error. HTTP 204: valid empty result.
2. Then the step 1 check: content type, one JSON object, not an update answer, `game` object or `games` list. A small first decode (`_form_of`) only picks which of the two keys to ask for.
3. A `games` list with items but no game entry raises. `[]` or no game of ours: valid empty result.
4. A game of ours (or with an unreadable competition) without `id` raises with its position. This is a local check, because the step 1 lost-id check is private to the fixtures parser and raises the fixtures error type.
5. Required: id, competition id, status pair, both teams, both scores; minute for a live game. Missing: typed error with the position.
6. Live minute above 130: kept, one warning. Evidence: live samples reach 71, finished after penalties 128, no sample shows live extra time.
7. Score of a side above 25: kept, one warning. Evidence: samples reach 6; same bound as Flashscore.
8. One warning each, game kept: not-started with a score; not-started or cancelled with a minute; finished with a non-blank minute display. Live without a readable minute raises (owner decision 3).
9. Same id twice among our games: first kept, one warning; the later copy is checked in full first.

### Truncation
| Samples | Form | Cuts | Result |
|---|---|---|---|
| Live game data, finished game data | game data | 16 | all changed-format error |
| 2 day lists, 2 finished stats, 1 live stats, suggestions, bets teaser | games list | 56 | all changed-format error |

72 cuts. Every sample is one JSON object, so no proper prefix is valid; no plausibility guard. A complete answer that lists fewer games cannot be detected.

### Contract kit
9 real samples x 5 rules = 45 checks, all pass. None is not applicable: the empty body case passes because of rule 1. This differs from the step 1 note, which expected an exception; an earlier A17a test requires the error for an empty 200 body.

### Measurements
Largest sample (`live_list_na_20261129-092659.json`, 215,977 B): median 4.3 ms over 20 runs (4.2 to 4.7), 0.92 MB peak (`tracemalloc`), 0.018 MB held. Test limits: 5 s, 50 MB.

### Mutations
72 cuts; 18 missing fields (9 x 2 forms); 1 duplicate; 207 garbage bodies; 6 made-up bad or empty answers (5 raise, 204 is empty); 1 zero-games case; 7 sanity cases (1 control); 2 sanity errors.

### Real output of checks
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages
uv run ruff check .              All checks passed!
uv run ruff format --check .     349 files already formatted
uv run mypy .                    Success: no issues found in 331 source files
uv run pytest                    5131 passed, 88 skipped, 39 errors
uv run python -m fanfeed.tools.samples check   No rule violations.
GET /health on port 18080        200 {"status":"ok", ...}
```
The 39 errors are the known missing `HANDMADE_small.har`; 0 failures. So the parts were run one by one, not as one chain. 88 skipped: integration tests.

Sample SHA-256 before:
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  tests/fixtures/scores365/_notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  tests/fixtures/scores365/fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  tests/fixtures/scores365/fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  tests/fixtures/scores365/lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  tests/fixtures/scores365/live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  tests/fixtures/scores365/match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  tests/fixtures/scores365/match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  tests/fixtures/scores365/match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  tests/fixtures/scores365/match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  tests/fixtures/scores365/match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  tests/fixtures/scores365/match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  tests/fixtures/scores365/match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  tests/fixtures/scores365/match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  tests/fixtures/scores365/match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  tests/fixtures/scores365/unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  tests/fixtures/scores365/unlabeled_unlabeled_20261129-092718.json
```
Sample SHA-256 after (identical):
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  tests/fixtures/scores365/_notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  tests/fixtures/scores365/fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  tests/fixtures/scores365/fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  tests/fixtures/scores365/lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  tests/fixtures/scores365/live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  tests/fixtures/scores365/match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  tests/fixtures/scores365/match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  tests/fixtures/scores365/match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  tests/fixtures/scores365/match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  tests/fixtures/scores365/match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  tests/fixtures/scores365/match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  tests/fixtures/scores365/match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  tests/fixtures/scores365/match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  tests/fixtures/scores365/match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  tests/fixtures/scores365/unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  tests/fixtures/scores365/unlabeled_unlabeled_20261129-092718.json
```

### Not verified
Live site; what it sends for errors, updates, added time, extra time or a day without games; the 512 MB host; database tests; the 39 HAR tests here.

### Decisions and assumptions
Bounds 130 and 25 as for Flashscore. HTTP 204 now gives an empty result (before: error), per the A06b table. An empty 200 body still raises.

### Open problems
The statistics, suggestions and bets teaser answers also parse as games lists (unchanged); A17d must request only the intended URLs.

## A17c step 3: events parser hardening

**Environment.** I could NOT run the project: no internet, no Python 3.13, no pytest, pydantic, ruff or mypy. **ruff format, ruff check, mypy, pytest, `uv sync`, `samples check` and `/health` are NOT run.** A logic smoke check ran on Python 3.12 with throwaway stand-ins for pydantic, pytest and structlog (outside the project). It proves nothing about the real libraries.

### What changed
- `events_parser.py`: the hardening below. A17b mapping unchanged. Uses `open_answer`; the shared pieces are unchanged.
- New: `tests/unit/test_scores365_events_hardening.py` (40 cases). No earlier test, sample, dependency or setting changed.

### Rules (also in the parser docstring)
1. `open_answer` first (MATCH_DETAIL). HTTP 204 and an empty or whitespace body: valid empty result. Wrong content type, not one JSON object, update answer, no `game` object: `SourceFormatError`.
2. `"events": []`: valid empty result (MADE UP test; no sample shows it). A missing `events` key still raises.
3. An event object with `competitorId`, `playerId` or `gameTime` but no whole-number `eventType.id` raises with its position (before: counted as a non-event item).
4. Missing minute, side, player, or player off: typed error with the position (A17b, unchanged).
5. Substitution with the same player on and off: raises (the record model's rule, unchanged).
6. Minute above 130: kept, one warning. Evidence: event minutes reach 90 (added time 5 and 9 is kept apart); no sample shows extra time; same bound as Flashscore and live state.
7. More than 25 goals for one side: kept, one warning. Evidence: at most 6 in the samples; same number as Flashscore. Flashscore RAISES here; this parser warns, as the step 3 prompt says "flagged" and as the step 2 score rule does.
8. Unknown kinds: skipped and counted. No assist from the source: assist stays empty.

A missing `eventType.subTypeId` is still an unrecognised kind (skipped with a warning, A17b). A missing `gameTimeDisplay` is accepted (cross-check only).

### Duplicates: NOT implemented, needs an owner answer
No event in any sample has an id (`source_event_id` is always None, A17b). The rule "same id: keep the first" has nothing to work on, and no field was invented. `duplicate_warning` is therefore not called by this parser. Events without an id are never merged: a repeated event stays twice.

### Truncation
Events parser samples: finished game data (134,727 B) and live game data (87,945 B). 2 x 8 = 16 cuts. Each file is one JSON object, so no proper prefix is valid JSON. No plausibility guard. A complete answer that lists fewer events cannot be detected.

### Contract kit
2 real samples x 5 rules = 10 checks. One documented exception: rule 3's "empty body" sub-case expects an error, but A06b makes it a valid empty result for match detail (as in A13c). The test replaces only that sub-case; `tests/contract_kit/` is unchanged. Note: the step 2 live state parser raises on an empty 200 body because of an older test.

### Measurements
NOT measured in this step. Last measured (A17b step 2, before hardening): median 1.82 ms, peak 623 KiB on the finished sample. The hardening decodes the body once more, so expect somewhat more. The existing test `test_size_time_and_memory_of_the_largest_game_detail_sample` (under 5 s, under 32 MiB) covers it and was not duplicated.

### Mutations tested (written as tests)
16 cuts; 19 missing fields; 2 duplicate cases; 207 garbage bodies; 4 bad bodies, 2 empty answers, 1 zero-events case (MADE UP); 6 sanity cases.

### Checks
Full check line: NOT run. Stand-in smoke check only: the new file 40 of 40 and the old events parser tests 58 of 58 passed, as did the consistency, sweep, all-samples and answer-check files. Expected on a real run: 5131 + 40 = 5171 passed, 88 skipped, plus the 39 known `HANDMADE_small.har` errors where that file is absent (not verified).

SHA-256 of `tests/fixtures/scores365/` before:
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```
After (identical, compared with `diff`):
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```

### Not verified
All checks above; the live site; an event id in any real answer; a game without events; the 512 MB host.

### Decisions and assumptions
Both bounds warn and keep. Empty body is an empty result. Rule 3 (lost kind) is an addition in the spirit of the lost-id rule of steps 1 and 2.

### Open problems
A malformed `extraPlayers` (wrong type) on a goal reads as "no assist" (A17b reader behavior).

## A17c step 4: lineups parser hardening and roadmap

**Environment.** I could run code and ruff 0.17.6 (Python 3.13). `uv sync --locked` worked (package registry reachable). No live 365Scores request was made: only the real samples were read. This is the first build since step 2 that ran the whole check line, so it also verified the step 3 work, which step 3 could not run (see "Step 3 follow-up").

### What changed
- `src/fanfeed/sources/scores365/lineups_parser.py`: the hardening below. The A17b mapping (roles, marker, position vocabulary, empty lineup) is unchanged. It uses `open_answer` and `duplicate_warning` from step 1; the shared pieces are unchanged.
- New: `tests/unit/test_scores365_lineups_hardening.py` (59 tests).
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: edits below. This file.
- Not changed: the readers (`lineup_reader.py`, `game_detail_reader.py`), the shared pieces, `tests/contract_kit/`, records, any earlier test, any sample, `pyproject.toml`, dependencies, CLAUDE.md.

### Lineups parser rules (also in the parser docstring)
Evidence for the samples: the finished game 4750769 and the live game 4741992 are the only two samples with lineups (`game.<side>Competitor.lineups.members`, A17b step 3). `lineups_live_20261129-164927.json` is season availability data, not a lineup, and is not read.
1. `open_answer` first (`Capability.LINEUPS`). HTTP 204 and an empty or whitespace body: valid empty result. A content type that is not JSON, a body that is not one JSON object (every cut), an update answer, no `game` object: `SourceFormatError`.
2. Empty or unpublished lineup: no `lineups` object, `{}`, no `members` or `"members": []` gives a valid empty result (A06b and A17b). No sample shows it: the tests are MADE UP. One published and one unpublished side gives the published players only.
3. Lost marker or id (new): a lineup item that is not an object (step `fields`), has no whole-number `status` (step `marker`), or has a status other than 4 but no whole-number `id` (step `fields`) raises `Scores365LineupError`, named by its position (the reader's entry index), never by a value. Before this step the reader counted such an item as a coach. This closes open problem 1 of A17b step 3 without changing the reader: it is a local check in the parser, like the lost-id checks of steps 1 to 3. A coach (status 4) is still only counted, with or without an `id`.
4. No player name: raises (step `fields`, A17b, unchanged). A side that is not home or away, or does not match the team id: raises (step `side`, A17b). A competitor block without an `id` raises `Scores365SideError` (A17b).
5. Duplicates (new): the same lineup member `id` twice for the SAME side: the first is kept, the later copy is dropped, one warning (`duplicate home player id '<id>': kept the entry at position N, dropped the entry at position M`). The same id on the other side is another entry. The later copy is checked in full before it is dropped. Dropped duplicates are not added to `skipped`, as in the live state parser. There is no "same name and shirt number" fallback: a lineup item without an `id` is never a player (rule 3), and two players with the same name and shirt number but different ids are NOT merged (tested, MADE UP).
6. More than 11 starters for one side (`MAX_STARTERS_PER_TEAM`): kept, one warning, not an error. Evidence: exactly 11 in all four lineups (A17b step 3).
7. More than 25 on the bench for one side (`MAX_BENCH_PER_TEAM`): kept, one warning. Evidence: 12 and 12 (finished), 9 and 9 (live). 25 is generous (about twice the largest observed bench); no source states a limit. The warning text holds the side and the bound, never a name.
8. An unrecognised status: skipped and counted, one warning (A17b, unchanged). "Missing" (3) and the coach (4): unchanged.
The first failing entry stops the parse: never a partial result. The order inside the parser: answer check, reader, lost-marker check, then per entry side, status, text, team, record, duplicate; the size warnings come last.

### Truncation finding
| Sample kind | Cuts | Result |
|---|---|---|
| Finished game data (134,727 B) and live game data (87,945 B), the two lineup samples | 2 x 8 = 16 (1 byte, 10, 25, 50, 75, 90, 99%, length - 1) | all raise the changed-format error, `__context__` is None |
Each sample is one JSON object that ends with its closing brace, so no proper prefix is valid JSON. No plausibility guard was added. NOT detectable: a complete, well-formed answer with fewer players (the answer holds no player count). A lineup whose `members` key is removed is the same as an unpublished lineup (rule 2) and cannot be told apart.

### Mutations tested (written as tests)
- 16 cuts.
- 26 raising missing-field cases: `status` and `id` removed from 5 players (starters and bench, both samples; 10), the name key removed and the member object removed for the same 5 players (10), 2 lineup items replaced by a non-object, 4 competitor blocks without an `id`. Each checks the position and that no name is in the message. Controls that must NOT raise: 2 coaches without an id, 1 missing shirt number (the record allows it).
- 5 duplicate cases (2 repeated real players, the same id on the other side, two players with the same name and number, two players without an id).
- 208 garbage bodies (200 seeded random, `null`, `[]`, non-UTF-8 twice, two 100,000-deep nestings, empty objects).
- 4 bad made-up bodies, 3 empty answers, 4 unpublished or empty lineup shapes plus 1 half-published case, 4 sanity cases (12 starters, bench at 25 and at 26, an unknown status).
- Four deliberate code breakages (made, then restored byte for byte): lost-marker check off (13 tests failed), duplicate drop off (2), `open_answer` off (7), bench bound 99 (1).

### Contract kit
`parse_scores365_lineups` on both lineup samples: 5 rules x 2 samples = 10 checks, all pass. One documented exception, as for events: rule 3's "empty body" sub-case expects an error, but A06b makes it a valid empty result for lineups. The test replaces only that sub-case; `tests/contract_kit/` is unchanged. No other check is not applicable.

### Measurements (this host, Linux, Python 3.13; `parse_scores365_lineups` on the finished sample, the largest it reads)
Standalone run, 20 runs: min 3.96, median 5.56, max 7.40 ms; `tracemalloc` peak 1,163 KiB, 23 KiB held. Inside the test run: median 4.46 ms, peak 1,190,819 B. The body is decoded three times (`open_answer`, the reader, the game detail reader). Before the hardening (A17b step 3): median 3.67 ms, peak 672 KiB. The test asserts only 5 s per run and 64 MiB, far below the 512 MB host and not flaky. The real host was not measured.

### Real output of checks
```
uv sync --locked                 Resolved 39 packages / Checked 37 packages -> OK
uv run ruff check .              All checks passed!
uv run ruff format --check .     351 files already formatted
uv run mypy .                    Success: no issues found in 333 source files
uv run pytest                    5230 passed, 88 skipped, 39 errors in 71.53s
uv run python -m fanfeed.tools.samples check   No rule violations. (exit 0)
GET /health on PORT=18080        200 {"status":"ok", ... "database":{"status":"not_configured"}}
```
- `ruff format .` was run after every code change. No ruff setting was changed.
- The 39 errors are the KNOWN `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` (all 39 `E` lines name it; none other), left out of the zip by the zip rule. Not new failures. Because of them pytest exits 1 here, so the parts were run one by one.
- The 88 skips are `tests/integration` (database and opt-in smoke tests).
- 5230 passed = 5171 expected after step 3 + 59 new. No test was weakened or deleted.

SHA-256 of `tests/fixtures/scores365/` before (computed first, and again after, identical by `diff`):
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```
After:
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```

### Step 3 follow-up
Step 3 could not run any check. This build ran them: the 40 events hardening tests pass, the whole suite passes, mypy and ruff are clean, the events contract kit passes (10 checks). The events measurement that step 3 did not make is below (A17c summary).

### Docs edits (docs/07 and this file only)
1. docs/07 intro line and the Part A heading: A17d added to the list of inserted steps.
2. docs/07 row A17c rewritten to "365Scores adapter part 4: hardening of the four parsers and the contract kit", needs A17b, done when error, truncation and sanity tests and the contract kit pass for all four parsers.
3. docs/07 new row A17d: "365Scores adapter part 5: adapters for fixtures, live state, events and lineups, registry entry, smoke test", needs A17c, done when adapter tests pass and the smoke test returns data.
4. docs/07 row A18 now needs A17d (was A17c).
5. docs/07 "Sample needs" row: A17d added to its list of steps (consistency only, no text about samples changed).
6. This section, "A17c summary" and the new owner steps.

### What was NOT verified
Anything on the live site; what the site sends for an unpublished, probable or abandoned lineup, an error, a challenge or an update; that member `id` is stable between polls; the real host's time and memory; the 39 HAR tests here; the database tests.

### Decisions and assumptions
- A lineup item with no `status` raises, even if it was a coach. Assumption: a coach always has status 4 (true in all samples).
- A lineup item with a status other than 4 and no `id` raises instead of being counted as a coach.
- Bench bound 25, starter bound 11: flagged only.
- Duplicates are dropped but not counted in `skipped` (as the live state parser).
- A lineups object without a `members` list is an empty lineup (cannot be told from unpublished).

### Open problems
1. `read_game_detail` still raises for a game with no `events` list (A17b). If the site leaves `events` out for a game not started, an unpublished lineup of such a game would raise instead of being an empty result. UNVERIFIED either way: no sample.
2. Each parse decodes the body three times (about 5 ms and 1.2 MB peak on the largest sample). Fine for the host; a shared decode could be done in A17d if needed.

## A17c summary

### What A17c built (steps 1 to 4)
1. Step 1: the shared pieces (`answer_checks.py`: `open_answer`, `check_content_type`, `duplicate_warning`) and the fixtures parser hardening.
2. Step 2: the live state parser hardening.
3. Step 3: the events parser hardening.
4. Step 4: the lineups parser hardening, the roadmap edits and this summary.
No adapter, no request code, no registry entry (A17d). A17b mappings unchanged in all four parsers.

### Shared pieces and where they live
`src/fanfeed/sources/scores365/answer_checks.py`: `open_answer(raw, capability, required)` (204 and empty body per A06b, content type, one JSON object, update answer, `games` list or `game` object), `duplicate_warning(first_seen, kind, item_id, position)`. `games_reader.games_of` (step 1) decodes once. Warnings use `ParseResult.warnings` (A07b). Lost-item checks are local to each parser (fixtures, live state, events, lineups) because they raise that parser's own error type.

### Rules per parser, one line each
- Fixtures: `open_answer`; empty 200 body and 204 per fixtures rules; lost game id, missing field, duplicate game id (first kept), kickoff over 365 days away and not-started oddities flagged; finished game without a score is an error.
- Live state: `open_answer`; a game of ours without id or a required field raises with position; minute over 130, score over 25 and not-started oddities flagged; duplicate game id: first kept; live without a readable minute raises.
- Events: `open_answer`; `"events": []` is empty; an event that lost its kind raises; minute over 130 and over 25 goals per side flagged; same player on and off raises; no event ids exist, so no merging (repeats stay).
- Lineups: `open_answer`; unpublished or empty lineup is empty; a lost marker, id or name raises with position; same player id twice on one side: first kept, warning; over 11 starters or 25 bench flagged; unknown status skipped and counted.

### Truncation finding per sample kind and parser
Every `webws` sample is one JSON object ending with `}`, so every proper prefix is invalid JSON and `open_answer` raises. No plausibility guard in any parser.
| Parser | Samples | Cuts |
|---|---|---|
| Fixtures | 2 day lists | 16 (plus a one-off `json.loads` check of 8 cuts for each other JSON sample) |
| Live state | 2 game data, 2 day lists, 2 finished stats, 1 live stats, suggestions, bets teaser | 72 |
| Events | finished and live game data | 16 |
| Lineups | finished and live game data | 16 |
Not detectable by any parser: a complete answer that simply lists fewer games, events or players.

### Delta finding
No real sample is an update (delta) answer: every sample with `requestedUpdateId` holds -1. A `requestedUpdateId` other than -1 raises in all four parsers, tested on MADE UP bodies only. What the site really sends for an update is UNVERIFIED.

### Bounds chosen, with evidence
| Bound | Value | Parsers | Evidence |
|---|---|---|---|
| Minute | 130, flagged | live state, events | live minutes up to 71, finished after penalties 128, event minutes up to 90; no extra time seen; same as Flashscore |
| Score per side | 25, flagged | live state | samples up to 6; as Flashscore |
| Goals per side | 25, flagged | events | at most 6 in samples |
| Kickoff distance | 365 days, flagged | fixtures | A07b |
| Starters per team | 11, flagged | lineups | exactly 11 in all four lineups |
| Bench per team | 25, flagged | lineups | 12 and 12 (finished), 9 and 9 (live) |
Flagged means kept with one warning, never an error.

### Cuts and mutations per parser
| Parser | Cuts | Other mutations (tests) |
|---|---|---|
| Fixtures | 16 | 26 missing-field removals plus 2 lost-id cases, 4 duplicates, 215 garbage bodies, 13 made-up bad bodies, 12 kickoff and not-started cases |
| Live state | 72 | 18 missing fields, 1 duplicate, 207 garbage, 6 made-up bad or empty answers, 1 zero-games case, 9 sanity cases |
| Events | 16 | 19 missing fields, 2 duplicate cases, 207 garbage, 4 bad bodies, 2 empty answers, 1 zero-events case, 6 sanity cases |
| Lineups | 16 | 26 raising missing-field cases (3 controls), 5 duplicates, 208 garbage, 4 bad bodies, 3 empty answers, 5 empty or unpublished shapes, 4 sanity cases |

### Contract kit result per parser
| Parser | Checks run | Not applicable |
|---|---|---|
| Fixtures | 10 (5 rules x 2 day lists) | none |
| Live state | 45 (5 rules x 9 samples) | none (empty 200 body raises, per an A17a test) |
| Events | 10 (5 rules x 2) | none; rule 3's empty-body sub-case is replaced by "valid empty result" (A06b) |
| Lineups | 10 (5 rules x 2) | none; same documented replacement |
All pass. `tests/contract_kit/` is unchanged.

### Measured time and peak memory of the largest sample per parser
| Parser | Largest sample | Median | Peak (`tracemalloc`) |
|---|---|---|---|
| Fixtures | `live_list_na_20261129-092659.json`, 215,977 B | 2.6 ms | 0.92 MB |
| Live state | same | 4.3 ms | 0.92 MB |
| Events | finished game data, 134,727 B | 4.24 ms (standalone run in step 4; step 3 had not measured) | 1,129 KiB |
| Lineups | same | 5.56 ms (standalone run; 4.46 ms inside the tests) | 1,163 KiB |
Test limits are generous (5 s, 32 to 64 MiB). The 512 MB host was not measured.

### Everything still UNVERIFIED
The live site and every request detail; what it sends for errors, challenges, unknown games, updates, days without games, games not started (no `events`, `lineups`), unpublished or probable lineups and extra time; event ids and whether `order` is stable between polls; member id stability; whether any real answer has a duplicate; the real host's time and memory; the database tests and the 39 HAR tests in this environment.

### Open questions for A17d
1. The fixtures parser also accepts other answers that hold a `games` list (statistics, suggestions, bets teaser): A17d must request only the day list URL, or add a layout check. Confirm that A17d may add one.
2. A game with no `events` list makes the events and lineups parsers raise. Should A17d treat a game not started specially (for example by checking `statusGroup`), or wait for a real sample?
3. Each of the three game data parsers decodes the body separately. Should A17d share one decode through a small wrapper, or leave it (about 5 ms each)?
4. One 365Scores request per game feeds events and lineups. Should the adapters share one fetch, or make two requests?
5. Which games and how often feed the fallback (A19): only games that Flashscore failed on, or all live games?

## A17d step 1: fixtures and live state adapters (build 35)

**Environment.** Code and ruff could be run in the locked environment (`uv sync --locked`, Python 3.13.14, ruff 0.17.6). Packages could be downloaded; no live site was requested.

### What changed
- New `src/fanfeed/sources/scores365/adapter_shared.py`, `fixtures_adapter.py`, `live_state_adapter.py`.
- New tests: `test_scores365_adapter_shared.py`, `test_scores365_fixtures_adapter.py`, `test_scores365_live_state_adapter.py`, and the shared made-up fetchers and helpers in `tests/fakes/scores365_adapter.py` (54 tests).
- Edited: this file. No earlier code, test, configuration, dependency, ruff setting or sample changed.

### Shared pieces (step 2 reuses them)
- `check_game_id(game_id)`: a whole number or ASCII digit text, returned as text; anything else raises `InvalidGameIdError` before a request. The digit rule is the one of `build_game_url`. No length rule (not proven).
- `fetch_scores365(fetcher, url, config, parse)`: one `FetchRequest` (source 365Scores, configured headers passed through the A06 cleaning, `expect="json"`), then `fetch_and_parse`.

### The requests
| Adapter | URL | Where it came from in `_notes.md` |
|---|---|---|
| Fixtures | `/web/games/allscores/?...&sports=1&startDate={day}&endDate={day}&showOdds=true&onlyMajorGames=true&withTop=true` | entry `fixtures_na_20261211-103835.json` (identical for 07/12/2026) |
| Live state | `/web/game/?...&gameId={id}` (no `lastUpdateId`) | entries `match_detail_finished_20261211-103835.json` and `match_detail_live_20261129-164915.json` (identical) |

Host `https://webws.365scores.com`; the common query and the six headers are those of "A17 step 2: request configuration". No parameter is dropped. No cookie or authorization header.

### Sample that serves each end-to-end test
| Test | Sample | Result |
|---|---|---|
| Fixtures, both leagues | `fixtures_na_20261211-103835.json` | LaLiga 1 record, Premier League 0 (a valid empty result) |
| Fixtures, both leagues | `live_list_na_20261129-092659.json` (a day list, captured with `langId=9`) | Premier League 6, LaLiga 4 |
| Live state, finished | `match_detail_finished_20261211-103835.json` | finished, 5-6 (agrees with the external hint; hint only) |
| Live state, live | `match_detail_live_20261129-164915.json` | live, minute 19, 0-0 |

### Decisions and assumptions
1. **The prompt asked for a "competition games request" in the A17 configuration. There is none** (A17 step 2: no sample shows one). Nothing was invented: the fixtures adapter uses the DAY LIST, the only fixtures request configured, as A17c said A17d must. The owner should confirm this.
2. So `fetch_fixtures(league_key, day)` needs a day (`date` or `YYYY-MM-DD`; a `datetime` is refused), because an adapter has no clock.
3. Only the league asked for is returned: the parser is given a configuration holding that league only, so the other configured league is counted in `skipped` like any other competition. The parser is unchanged. A lost-id game of the OTHER league is therefore not an error in that call.
4. Method names and arguments follow the A07c pattern: `fetch_fixtures(...)` and `fetch_live_state(game_id)` take defaults so they fit the A06b protocols, and raise a clear error without them.
5. The protocol text describes live state as the list of live or changed matches. This adapter reads ONE game per call, as the prompt asked. A19 and the scheduler must call it per game.
6. The parsers are named `parse_scores365_fixtures` and `parse_scores365_live_state` (the prompt's `parse_fixtures`, `parse_live_state`).
7. A possible later optimization, not built: one game data response could serve live state, events and lineups, so the scheduler could share one fetch.

### Real output of checks
```
uv sync --locked               ok
uv run ruff format .           358 files left unchanged
uv run ruff check .            All checks passed!
uv run ruff format --check .   358 files already formatted
uv run mypy .                  Success: no issues found in 340 source files
uv run pytest                  5284 passed, 88 skipped, 39 errors
samples check                  exit 0, no rule violations
/health (local start)          200, database not_configured
```
The 39 errors are the known missing `HANDMADE_small.har` (left out of the zip). Build 34 before the change gave 5230 passed, 88 skipped, 39 errors. `samples check` was run by itself, because the errors stop an `&&` chain here. All 16 files in `tests/fixtures/scores365/` have the same SHA-256 before and after.

### What was NOT verified
- That either URL or the headers work on the live site, and the real curl client with these adapters.
- Windows; the 39 HAR tests; the skipped tests; time and memory on the Render host.
- That `onlyMajorGames=true` never hides a league game.

### Open problems
- No season check: the A17 season and stage numbers are still not compared with any answer.
- The adapter does not compare the game id in the answer with the id asked for.
- A game of a competition that is not configured gives an empty live state result, not an error.
- Fixtures cover one day per call; two leagues on one day cost two identical requests.

## A17d step 2: events and lineups adapters (build 35)

**Environment.** Code and ruff ran in the locked environment (`uv sync --locked`, Python 3.13.14, ruff 0.17.6). Packages were available; no live site was requested.

### What changed
- New `src/fanfeed/sources/scores365/events_adapter.py` (`Scores365EventsAdapter.fetch_events(match)`) and `lineups_adapter.py` (`Scores365LineupsAdapter.fetch_lineups(match)`).
- New `tests/unit/test_scores365_events_adapter.py` and `test_scores365_lineups_adapter.py` (37 tests). They reuse `tests/fakes/scores365_adapter.py` unchanged.
- Edited: this file. No earlier code, test, configuration, dependency, ruff setting or sample changed. The step 1 shared pieces are reused as they are.

### The requests
| Adapter | URL | Where it came from in `_notes.md` |
|---|---|---|
| Events | `https://webws.365scores.com/web/game/?appTypeId=5&langId=1&timezoneName=Asia%2FCalcutta&userCountryId=80&gameId={id}` | entries `match_detail_finished_20261211-103835.json` and `match_detail_live_20261129-164915.json` |
| Lineups | the same URL | the same two entries |

- Both are `GET`, expect JSON, without `lastUpdateId`, with the six headers of "A17 step 2: request configuration". No parameter is dropped. No cookie or authorization header.
- The lineups use the SAME request form as the events (and the live state): they sit in the game data (A17 part 2a). `lineups_live_20261129-164927.json` is lineup insights, not a lineup, and is not used. Each adapter still makes its own request.

### Sample that serves each end-to-end test (`ReplayFetcher`)
| Adapter | Sample | Result |
|---|---|---|
| Events, finished | `match_detail_finished_20261211-103835.json` | 22 records, 0 skipped; goals Atletico Madrid 5, Real Betis 6 (agrees with the external hint; hint only) |
| Events, live | `match_detail_live_20261129-164915.json` | 2 records (cards), 2 skipped (coach card, disallowed goal) |
| Lineups, finished | `match_detail_finished_20261211-103835.json` | 46 records: 11 starters and 12 bench per team; 6 skipped |
| Lineups, live | `match_detail_live_20261129-164915.json` | 40 records: 11 starters and 9 bench per team; 7 skipped |

Each result equals the parser called directly on the same saved sample.

### Real output of checks
```
uv sync --locked               ok
uv run ruff format .           run after the code change (1 file reformatted), then clean
uv run ruff check .            All checks passed!
uv run ruff format --check .   362 files already formatted
uv run mypy .                  Success: no issues found in 344 source files
uv run pytest                  5321 passed, 88 skipped, 39 errors
samples check (run by itself)  exit 0, "No rule violations."
/health (local start)          200, database not_configured
```
The rule 4 line run as one chain stops at pytest here (exit 1) because of the 39 known errors (`HANDMADE_small.har` is left out of the zip), so `samples check` was run by itself. Before this step: 5284 passed, 88 skipped, 39 errors; 5284 + 37 = 5321. All 16 files in `tests/fixtures/scores365/` have the same SHA-256 before and after.

### What was NOT verified
- That the URL or headers work on the live site, and the real curl client with these adapters.
- Windows; the 39 HAR tests; the 88 skipped tests; time and memory on the Render host.
- Game data of a game not started, at half time or with unpublished lineups (no sample).

### Decisions and assumptions
1. No team name parameters: the parsers accept them only as an optional cross-check, and the payload holds the names (A17b team side form). So the prompt's missing-name and swapped-name tests do not apply.
2. The input is a `SourceMatchRef`, as the A06b protocols and the Flashscore events adapter define. Its `match_id` is the 365Scores game id. A blank id is refused by `SourceMatchRef` itself.
3. The parsers are named `parse_scores365_match_events` and `parse_scores365_lineups` (the prompt's `parse_match_events`, `parse_lineups`).

### Open problems
- The adapters do not compare the game id in the answer with the id asked for. The records carry the id from the answer. Proposal: decide before A14a saves anything.
- A game data answer with no `events` list raises in both parsers (A17c open question 2), so lineups published before kickoff might raise. UNVERIFIED: no sample of a game not started.
- Events, lineups and live state each request the same URL (three requests per game). Sharing one fetch is possible later, not built.

## A17d step 3: registry entries and capability query (build 35)

**Environment.** Code and ruff ran in the locked environment (`uv sync --locked`, ruff 0.17.6). Packages were available; no live site was requested.

### What changed
- `src/fanfeed/sources/default_adapters.py`: `register_default_adapters` now also registers the four 365Scores adapters, each for its own capability only, on the ONE 365Scores `ResilientFetcher` the registry already holds (made by the existing factory with the 365Scores settings). The Flashscore and Rubiscore lines are untouched. Only the module text was updated (the old note "the 365Scores source has no adapter yet").
- New `tests/unit/test_scores365_registration.py` (30 tests, offline).
- Three earlier registration test files had their EXPECTED registry contents updated, because they asserted the state "365Scores has nothing registered" (see "Earlier tests edited"). No test was deleted or weakened.
- Edited: this file. No dependency, ruff setting, sample, `CLAUDE.md` or other doc changed.

### Registered for 365Scores
| Capability | Adapter | Registered |
|---|---|---|
| Fixtures | `Scores365FixturesAdapter` | yes |
| Live state | `Scores365LiveStateAdapter` | yes |
| Match detail (events) | `Scores365EventsAdapter` | yes |
| Lineups | `Scores365LineupsAdapter` | yes |
| Ratings | none (365Scores has no ratings) | no: asking gives `AdapterNotRegisteredError` |

### What the capability query answers
The registry already had the query: `AdapterRegistry.sources_with(capability)` (sources in `Source` order) and `has` / `capabilities`. Answers after this step:
| Capability | `sources_with` |
|---|---|
| Fixtures | Flashscore, 365Scores |
| Live state | 365Scores only (Flashscore has no live state adapter yet) |
| Match detail | Flashscore, 365Scores |
| Lineups | 365Scores only (Flashscore has no lineups adapter yet) |
| Ratings | Rubiscore only |

### Was the registry extended? No.
The registry answers "which sources provide a capability" already, so NOTHING was added. It does NOT answer "which of them is the fallback": the registry has no priority or role (its own text says it "never guesses a fallback source"), and neither `Settings` nor `Source` holds one. The only statement of roles is the table "Source roles" in docs/04_ARCHITECTURE.md (Flashscore primary, 365Scores fallback; ratings: Rubiscore, no fallback). No rule was invented. See the question below.

### Earlier tests edited (needed by this step, listed as the prompt asks)
The new registrations change what the build registers, so the expected values of nine tests changed. Each still checks what it checked before (the Flashscore and Rubiscore entries are exactly as before); only the "who else is registered" part moved:
- `test_flashscore_registration.py`: `sources_with(FIXTURES)` is now Flashscore, 365Scores; `sources_with` of live state and lineups is now 365Scores (was empty); the full entry list has the four new entries (3 tests).
- `test_flashscore_events_registration.py`: `sources_with(MATCH_DETAIL)` and `sources_with(FIXTURES)` now include 365Scores; the "nothing else" test lists the four new entries (3 tests).
- `test_rubiscore_ratings_registration.py`: the same kind of change; the "again" test counts 7 entries, not 3 (3 tests).

### Decisions and assumptions
1. The four adapters are registered in `register_default_adapters`, the one place that says which adapters the service registers (A07c), so `build_registry` gives them to everything that uses it.
2. The adapters are built with the default `SCORES365_REQUEST_CONFIG`, as in the steps 1 and 2 tests; the settings only configure the fetcher.
3. The registry's method names are those of the A06b protocols: events are `MATCH_DETAIL`.
4. Registered adapters keep their step 1 and 2 signatures: `fetch_fixtures(league_key, day)`, `fetch_live_state(game_id)`, `fetch_events(match)`, `fetch_lineups(match)`. Called through the protocol without arguments, fixtures and live state raise their clear errors (they need a league and day, or a game id).
5. Fixtures: this adapter needs a league key and a day; the protocol method takes none. A19 and the scheduler must pass them.

### Real output of checks
```
uv sync --locked               ok
uv run ruff check .            All checks passed!
uv run ruff format --check .   363 files already formatted
uv run mypy .                  Success: no issues found in 345 source files
uv run pytest                  5351 passed, 88 skipped, 39 errors
samples check (run by itself)  exit 0, "No rule violations."
/health (local start)          200, database not_configured
```
Before this step: 5321 passed, 88 skipped, 39 errors; 5321 + 30 = 5351. The 39 errors are the known missing `HANDMADE_small.har` (FileNotFoundError on `tests/fixtures/tool_tests/HANDMADE_small.har`, left out of the zip), not new failures. The rule 4 line run as one chain stops at pytest here because of them, so `samples check` was run by itself. All 15 files in `tests/fixtures/scores365/` plus `_notes.md` have the same SHA-256 before and after (checked with `sha256sum`, no difference).

### What was NOT verified
- That the 365Scores URLs or headers work on the live site, or the real curl client through the registry.
- Windows; the 39 HAR tests; the 88 skipped tests; time and memory on the Render host.
- Any fallback behavior (not built; A19).

### Open problems
- Flashscore has no live state and no lineups adapter, so for those two capabilities 365Scores is the ONLY registered source. A19 has no primary to prefer for them.
- Fixtures through the registry need a league and a day, and live state a game id, which the protocols do not carry.
- Each 365Scores adapter still makes its own request for the same game URL (three per game).

### Question that blocks A19 (how the fallback role is expressed)
The registry has no notion of "primary" or "fallback". Options, for the owner to choose (nothing was built): (a) a small read-only role table in the registry module (for example Flashscore primary and 365Scores fallback for fixtures and match detail), copied from docs/04; (b) a setting per source in `Settings`; (c) leave it to A19 itself. Also: for live state and lineups, should A19 treat 365Scores as the only source until Flashscore adapters exist?

## A17d step 4: smoke test and docs (build 35)

**Environment.** Code and ruff ran in the locked environment (`uv sync --locked`, Python 3.13.14, ruff 0.17.6). The sandbox reached the package hosts only (`uv sync` worked), so there was NO internet in the sense of the live sites: no 365Scores request was made, and the new smoke test was NOT run. It is the owner's to run.

### What changed
- New `tests/integration/test_scores365_smoke.py`: the opt-in smoke test `test_scores365_real_world_smoke`, skipped unless `FANFEED_SMOKE_SCORES365=1`.
- New `tests/unit/test_scores365_smoke_guard.py` (59 tests, offline): the switch, the import and collection safety, the defaults and overrides, the whole path on the real saved samples, and the checks.
- `tests/integration/conftest.py`: the file name was added to `SMOKE_TEST_FILES`, so that the database skip does not hide the smoke test behind the wrong reason (the same entry every earlier smoke test has).
- Docs: `docs/08_DECISIONS_LOG.md` (D46 to D48 added), `docs/09_OPEN_ITEMS.md` (1 removed, 7 added), this file. `docs/07_ROADMAP_AND_BUILD_PLAN.md`: no change needed (see below).
- No adapter, parser, registry, configuration, dependency, ruff setting, sample, `CLAUDE.md` or other foundation file changed. All 16 files in `tests/fixtures/scores365/` have the same SHA-256 before and after (list below).

### The smoke test
- **Stack.** `build_registry` (the registry's normal build path, `smoke_registry`): one real `CurlFetcher` per source, each inside a `ResilientFetcher`, with `scores365_max_attempts=1` set on a COPY of the default settings (the same way `load_fixtures_command` sets the Flashscore attempts). The four registered 365Scores adapters are used through the registry: `adapter(SCORES365, FIXTURES)`, `match_detail(SCORES365)` and `lineups(SCORES365)`. Live state is not asked: the prompt names only fixtures, events and lineups.
- **Requests: at most FOUR, in this order, never a retry, stop at the first error.** (1) fixtures Premier League (a day list), (2) fixtures LaLiga (the same URL: the day list holds all competitions and the adapter picks one league, so two leagues cost two requests), (3) events of the reference game, (4) lineups of the reference game. The 365Scores minimum interval between requests (2 s by default) applies, so a run takes at least 6 seconds.
- **Which game.** The default id is read from the `_notes.md` entry of `match_detail_finished_20261211-103835.json` (`4750769`, Atletico Madrid v Real Betis, finished) and checked against `build_game_url`; no URL is written in the test. Override: `FANFEED_SMOKE_SCORES365_GAME_ID` (empty means the default).
- **Which day (decision, see below).** The fixtures adapter needs a day. Default: the next Saturday AFTER today (UTC date), so it is never over. Override: `FANFEED_SMOKE_SCORES365_DAY` (YYYY-MM-DD). This is a third variable that the prompt did not name; it is needed because a day list holds one day.
- **Checks.** Fixtures: more than zero per league, every kickoff in UTC, and when the day is after today more than half of the kickoffs in the future (for today or a past day the future check is not asserted). Events: more than zero, and the goal events per team equal what the events adapter gives on the saved finished sample, replayed offline (only for the default game); the failure text says that 365Scores changed its data or a season-bound parameter went stale. Lineups: exactly two teams, and the goal-scoring teams are among them.
- **Output.** Only counts and the first three items of each list (team names with kickoff, or minute, kind and player, or team, player and role), as plain ASCII. No body, header or address. A typed error is shown as its class name and short message and fails the test.
- **Skipped without the switch.** Verified here: `uv run pytest tests\integration -k scores365 -rs` gives `1 skipped` with the reason `FANFEED_SMOKE_SCORES365 is not set to 1`. The unit tests prove it also in a child pytest process (values unset, `0`, `true`), that importing starts nothing, and that collecting with the switch at `1` and every outside connection refused makes no attempt.

### Offline dry run on the real saved samples (NOT live data)
The whole path (registry, four requests, report, checks) was run with a replay of the saved day list `live_list_na_20261129-092659.json` and the saved finished game data. It made exactly 4 requests (two day list URLs, two game data URLs). The printed report was:
```
fixtures premier-league on 2026-11-29: 6, 52 skipped
  Everton v Liverpool 2026-11-29 12:00 UTC
  Sunderland v Tottenham 2026-11-29 14:05 UTC
  Fulham v Bournemouth 2026-11-29 14:05 UTC
fixtures la-liga on 2026-11-29: 4, 54 skipped
  Real Madrid v Alaves 2026-11-28 20:00 UTC
  Valencia v Osasuna 2026-11-29 13:00 UTC
  Deportivo A Coruna v FC Barcelona 2026-11-29 15:15 UTC
events: 22, 0 skipped
goal events: Atletico Madrid 5, Real Betis 6
saved sample goal events: Atletico Madrid 5, Real Betis 6
  6' goal Marc Pubill
  31' goal Giuliano Simeone
  39' goal Isco
lineups: 46, 6 skipped, teams: 2
  Atletico Madrid: Jan Oblak (starter)
  Atletico Madrid: Dani Martinez (starter)
  Atletico Madrid: David Hancko (starter)
```
5 and 6 agree with the external hint (it ended Atletico Madrid 5, Real Betis 6; hint only). This shows the test code works; it proves nothing about the live site.

### Sample checksums (SHA-256), before and after
All 16 files of `tests/fixtures/scores365/` (15 samples and `_notes.md`) were hashed before the first change and after the last one with `sha256sum`; `diff` of the two lists is empty. The list (identical both times):
```
59dc0d1d937b8f27060c7fa74949db92c0b64b3383c9abe249930407708cd8c5  _notes.md
23aab7dc03151050bce6a7499014626f7157508ae06b74fdcfe1fec8f58eef89  fixtures_na_20261211-103835.json
556a30c2812b8183de44913a799bdb6ea4a3917f03d6c270333fbaaa0336c517  fixtures_na_20261211-104139.json
3d768d3970308254e00bed63d54b34f34ba51a6996c85fc349bd9f677bfb924b  lineups_live_20261129-164927.json
3cfc3ec5f0eb1aebec3556d2237d1b2d0488fdc369a88d7690a75e688c4ecb65  live_list_na_20261129-092659.json
aa71763bac78dceeb79dc5c503cce7de40ae674fe83cc2b00b235ccfd8532c87  match_detail_finished_20261211-103835-2.json
0ac271619edc02579ccc8f054e9be894390610e2368baca90b08a774b80f1d4d  match_detail_finished_20261211-103835.json
07f4ad0474d285c64802c23e858aeda842f3af89623c2756a00a6cc23c80dd0c  match_detail_finished_20261211-103836-2.json
33bba5bd1793d9f2d9f8de1fb9f5aa5e7157c811d4ee181d62ccea3c947f36c5  match_detail_finished_20261211-103836.json
e3d8da508be81f7ca655fbb4551b44a301a1e7758a124a4c0b5be6f5ba69b3e3  match_detail_finished_20261211-104008.json
cbed3f2ef0e00742c22495c050b47056947eb9a3665c860ae4f5b7e06e7a2031  match_detail_finished_20261211-104132.json
475b0148dd5e9948c3936597ba83cd458e132586ffc6ec0551fd23917f07f407  match_detail_live_20261129-164915-2.json
93c9966bfe9b16135f47d9e1f2b0e88fd45cbac0a615841f6b3c3f4930f7661b  match_detail_live_20261129-164915.json
b5a199720792d893c6db92c68f176d82e653e51aae9101635a2d788045ba46dc  match_detail_live_20261129-164952.json
06f8947f729c784f921646379710cb5416276f088d7d5c4969d5d57e82b97b85  unlabeled_unlabeled_20261129-092715.json
6d86a31180dec7f09e48fbbbebd626bb7d67ae77d0c82c067d2dc29011c2e8b3  unlabeled_unlabeled_20261129-092718.json
```
The task text spoke of "polling files" in this folder: there are none for 365Scores (`samples check` says 15 real samples, 0 polled); the polling files belong to Rubiscore.

### Docs edits (each one)
- `docs/08_DECISIONS_LOG.md`: added D46 (365Scores is the fallback for fixtures, live state, events and lineups, not ratings; the roles are not in the code; the samples show assists, so D3 does not match them and was not changed), D47 (the request forms and why; none fetched live), D48 (season-bound parameters in ONE place; the typed-error rule; the check is NOT built). No earlier row changed.
- `docs/09_OPEN_ITEMS.md`. Removed 1 item: "Is Account 3 (the builder) Claude Code or normal chat? Does it have internet and can it run code?" Answered by the Environment line of every build from 31 to 35 (code and ruff run in the locked environment; packages can be downloaded; no live site is reachable from the build environment). Added 7 items: the unbuilt season and stage check; all 365Scores request details unverified live (and no list of one competition's games); the unexplained `startTime` offset of the statistics answers; the states no sample shows (postponed, abandoned, extra time, a shoot-out, and so on); how the fallback role is expressed; the game id not compared with the answer; fixtures need a league and a day and live state a game id (the protocols carry none); and the shared game data fetch as a possible later optimization.
- `docs/07_ROADMAP_AND_BUILD_PLAN.md`: **no change needed.** The A17 to A17d rows and the A18 row still describe what was built (A17d: adapters, registry entry, smoke test; A17d ends with "the smoke test returns data", which only the owner's run can show). The A19 row still says "assists empty"; the 365Scores samples show assists. A19 is outside the rows this step may change, so it is an open item (docs/09) and a question below.

### Real output of checks
```
uv sync --locked               ok (Checked 37 packages)
uv run ruff format .           365 files left unchanged (run after every code change; the last change was formatted by it)
uv run ruff check .            All checks passed!
uv run ruff format --check .   365 files already formatted
uv run mypy .                  Success: no issues found in 347 source files
uv run pytest                  5410 passed, 89 skipped, 39 errors in 75.79s
samples check (run by itself)  exit 0, "No rule violations."
/health (local start)          200, {"status":"ok", ... "database":{"status":"not_configured"}}
```
Before this step: 5351 passed, 88 skipped, 39 errors. 5351 + 59 new tests = 5410. The one new skip is the smoke test itself. The 39 errors are the known missing `HANDMADE_small.har` (all 39 are `FileNotFoundError ... tests/fixtures/tool_tests/HANDMADE_small.har`, left out of the zip by the zip rule; they pass on the owner's machine), not new failures. The rule 4 line run as one chain stops at pytest here because of them (exit 1), so `samples check` was run by itself, as in steps 1 to 3. The 89 skipped tests are 84 that need `TEST_DATABASE_URL` and 5 opt-in smoke tests.

### What was NOT verified
- The smoke test itself against the live site. No 365Scores request was made. The owner runs it (steps below).
- That the day list URL, the game data URL, the six headers and the real curl client work on the live site (docs/09).
- That a Saturday day list holds a game of BOTH leagues (the default day is a guess).
- Windows; the 39 HAR tests; the 84 database tests; time and memory on the Render host.

### Decisions and assumptions
1. **The season and stage check is not built, although the task text called it known.** The prompt listed as a known fact that a stale season-bound value "must end in a typed error, never a half result". BUILD_LOG (A17 step 2, the A17 summary, A17d step 1) says it is planned and not built, and a search of `src/` confirms that no code outside the readers uses `season_num` or `stage_num`. D48 records the rule AND that it is not built. I changed no adapter or parser (not part of this step). The smoke test's goal count comparison is the only early warning today.
2. **The fixtures request is a day list, not a league request.** The prompt asked for "the fixtures of BOTH leagues (one request each)". That is what it does (two requests), but both are the same day list URL, for ONE day. So the test needs a day: default the next Saturday after today, override `FANFEED_SMOKE_SCORES365_DAY`. If that Saturday has no game of one league (a break, or `onlyMajorGames=true` hides it), the check "more than zero fixtures" fails with a text that says so and names the override. That is a false alarm, not a source change.
3. The smoke test calls the fixtures adapter with its own arguments through `registry.adapter(...)` and a type check, because the A06b protocol method takes none.
4. "Kickoffs valid" is: a UTC time (offset 0). The kickoff type is already validated by the record model.
5. Lineups "both teams present" is: exactly two team names, and the teams of the goal events are among them.
6. Live state is not asked in the smoke test (the prompt lists fixtures, events and lineups; at most four requests).
7. The smoke test uses default settings (`Settings()`), not the environment, so the owner's other variables cannot change it; only the 365Scores attempts are changed, on a copy.
8. D46 to D48 are builder choices or records of a status, not yet confirmed by the owner.

### Open problems
- The season and stage check (D48, docs/09).
- The A19 row of the roadmap says "assists empty", the samples show assists.
- The smoke test was never run live: every statement about the live site stays UNVERIFIED.

## A17d summary

### What A17d built (steps 1 to 4)
1. Step 1: the shared pieces (`check_game_id`, `fetch_scores365`), the fixtures adapter and the live state adapter.
2. Step 2: the events adapter and the lineups adapter.
3. Step 3: the registry entries for all four adapters and the capability query answers (no registry change).
4. Step 4: the opt-in smoke test (at most four requests), the decisions D46 to D48, the open items, the roadmap check (no change) and this summary.
No linking to our games, teams or players (A18), no saving, no scheduling, no fallback switch (A19).

### The four adapters and their requests
| Adapter | Method | Request, in one line |
|---|---|---|
| Fixtures | `fetch_fixtures(league_key, day)` | `GET` the day list `/web/games/allscores/` for ONE day (all competitions), the league picked out by competition id (7, 11) |
| Live state | `fetch_live_state(game_id)` | `GET` the game data `/web/game/?gameId={id}`, full form, one game |
| Events | `fetch_events(match)` | the same game data URL, parsed for goals, cards and substitutions |
| Lineups | `fetch_lineups(match)` | the same game data URL, parsed for starters and bench |
Host `webws.365scores.com`, query start `appTypeId=5&langId=1&timezoneName=Asia%2FCalcutta&userCountryId=80`, six headers, no cookie, no authorization, no `lastUpdateId`. All from `request_config.py` and `_notes.md`.

### The registry result and the capability query
`register_default_adapters` registers the four adapters, each for its own capability only, on the one 365Scores `ResilientFetcher`. 365Scores has no ratings adapter (asking gives `AdapterNotRegisteredError`). `sources_with`: fixtures Flashscore and 365Scores; live state 365Scores only; match detail Flashscore and 365Scores; lineups 365Scores only; ratings Rubiscore only. The registry has no primary or fallback notion (open question).

### Everything still UNVERIFIED
That any 365Scores URL, header or request choice works on the live site (the smoke test is the first real answer); `onlyMajorGames=true` hiding a game; whether a day list holds both leagues on the default smoke day; the meaning of the status codes and of every state no sample shows (postponed, abandoned, extra time, a shoot-out, a game not started in the game data, an unpublished lineup); that `extraPlayers[0]` is always the assist; that event `order` and ids are stable between polls; the `startTime` offset of the statistics answers; the season and stage numbers (not even compared with an answer); the real host's time and memory; Windows; the 39 HAR tests in this environment.

### Open questions for A18
1. Linking needs the 365Scores team ids and names. The records carry `home_source_team_id` and the payload team names: may A18 add them as aliases (D28) only through seed migrations?
2. The adapters do not compare the game id in the answer with the id asked for: raise or warn, before anything is saved (docs/09)?
3. Should the season and stage check (D48) be built before A18, or in A19?
4. How is the fallback role expressed, and does 365Scores serve live state and lineups alone until Flashscore has such adapters (docs/09, A17d step 3 question)?
5. Which games and how often feed the fallback (A19): only games Flashscore failed on, or all live games? (A17c question 5, still unanswered.)
6. The owner's smoke test result: which day and game were used, and did both leagues have fixtures?

## What the Flashscore live samples show

Every Flashscore sample except `fixtures_na_*` league pages; there are no Flashscore polling files. Each row is "observed in samples" (by content). Capture times are in the file names (UTC). No file was renamed.

| file | bytes | request | holds | match or date | useful for live status |
|---|---|---|---|---|---|
| `fixtures_finished_20261213-205659.html` | 156902 | `https://www.flashscore.in/football/finished/yesterday/` | all-football "yesterday" page (no feed text inside) | captured 2026-12-13 | no |
| `fixtures_finished_20261213-205701.txt` | 517817 | `https://global.flashscore.ninja/26/x/feed/f_1_-1_5_en-india_1` | DAY FEED (all football, not league fixtures) | day set of 2026-12-12 18:00 to 12-13 19:45 UTC | yes |
| `lineups_finished_20261207-105333.json` | 68182 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dlie2&eventId=tUkaf7Sj&projectId=26` | lineups (also has `eventStage`) | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no (step 2 may look) |
| `live_list_live_20261213-153822.html` | 160030 | not in `_notes.md`: UNVERIFIED | live page (no feed text inside) | captured 2026-12-13 | no |
| `live_list_live_20261213-153824.txt` | 600120 | `.../x/feed/f_1_0_5_en-india_1` (task text; no `_notes.md` entry) | DAY FEED (all statuses, not only live) | same day set | yes |
| `match_detail_finished_20261207-105303.html` | 228380 | `https://www.flashscore.in/match/football/atl-madrid-jaarqpLQ/betis-vJbTeCGP/?mid=tUkaf7Sj` | match page (holds `eventStageTranslations`, `eventStageStartTime`) | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | yes: status names |
| `match_detail_finished_20261207-105305.json` | 240 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dco&eventId=tUkaf7Sj&projectId=26` | page display settings (NOT a status query) | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_finished_20261207-105306-2.json` | 16466 | `https://26.ds.lsapp.eu/pq_graphql?_hash=mmte&eventId=tUkaf7Sj&projectId=26` | match momentum: incidents | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_finished_20261207-105306-3.json` | 26379 | `https://26.ds.lsapp.eu/pq_graphql?_hash=mmts&eventId=tUkaf7Sj&providerId=7` | match momentum statistics | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_finished_20261207-105306.json` | 1964 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dsos2&eventId=tUkaf7Sj&projectId=26` | incident / participant statistics | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_finished_20261207-105333.json` | 4861 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dmpe2&eventId=tUkaf7Sj&projectId=26` | event data with `eventStage` and lineups or participants | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | candidate, study in step 2 |
| `match_detail_finished_20261207-105335-2.json` | 1117020 | `https://26.ds.lsapp.eu/pq_graphql?_hash=epmsd&eventId=tUkaf7Sj&providerId=7` | player statistics | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_finished_20261207-105335.json` | 72741 | `https://26.ds.lsapp.eu/pq_graphql?_hash=epmsse&eventId=tUkaf7Sj&projectId=26` | player statistics | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_finished_20261207-105337-2.json` | 38554 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dts&eventId=tUkaf7Sj&providerId=101` | team statistics | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_finished_20261207-105337.json` | 12845 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dtsse&eventId=tUkaf7Sj&projectId=26` | team statistics | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_finished_20261207-105339.json` | 240 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dco&eventId=tUkaf7Sj&projectId=26` | page display settings (NOT a status query) | Atl. Madrid v Betis `tUkaf7Sj`, 2026-12-06 | no |
| `match_detail_live_20261129-164504.json` | 51531 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dlie2&eventId=Y1N6nuy1&projectId=26` | event data with `eventStage` and lineups or participants | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | candidate, study in step 2 |
| `match_detail_live_20261129-164505-2.json` | 3379 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dlieu&eventId=Y1N6nuy1&projectId=26&providerId=7` | lineup update | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | no |
| `match_detail_live_20261129-164505-3.json` | 337 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dmpeu&eventId=Y1N6nuy1&providerId=7` | missing players update | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | no |
| `match_detail_live_20261129-164505.json` | 3563 | `https://26.ds.lsapp.eu/pq_graphql?_hash=dmpe2&eventId=Y1N6nuy1&projectId=26` | event data with `eventStage` and lineups or participants | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | candidate, study in step 2 |
| `match_detail_live_20261129-164508.json` | 37320 | `https://26.ds.lsapp.eu/pq_graphql?_hash=epmsspe&eventId=Y1N6nuy1&projectId=26&playerId=ID32TGhp` | player statistics | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | no |
| `match_detail_live_20261129-164509-2.json` | 113986 | `https://26.ds.lsapp.eu/pq_graphql?_hash=epmsu&eventId=Y1N6nuy1&providerId=7` | player statistics update | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | no |
| `match_detail_live_20261129-164509.json` | 23653 | `https://26.ds.lsapp.eu/pq_graphql?_hash=epmsdp&eventId=Y1N6nuy1&playerId=ID32TGhp&providerId=7` | player statistics | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | no |
| `match_detail_live_20261129-164515.txt` | 305 | `https://global.flashscore.ninja/26/x/feed/g_1_Y1N6nuy1` | manifest of hashes | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | no (step 2) |
| `match_detail_live_20261129-164521.txt` | 540 | `https://global.flashscore.ninja/26/x/feed/df_lcpo_1_Y1N6nuy1` | commentary | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | minute evidence only |
| `match_detail_live_20261129-164557.txt` | 606 | `https://global.flashscore.ninja/26/x/feed/df_lcpo_1_Y1N6nuy1` | commentary | Arsenal v Manchester City `Y1N6nuy1`, 2026-11-29 | minute evidence only |
| `match_detail_live_20261213-153220.txt` | 4247 | not in `_notes.md`: UNVERIFIED | match summary feed (period scores, incidents) | Arsenal v Bournemouth `Op5wFtYI`, 2026-12-13 (by content) | evidence only |
| `match_detail_live_20261213-153224.txt` | 4305 | not in `_notes.md`: UNVERIFIED | match summary feed (period scores, incidents) | Arsenal v Bournemouth `Op5wFtYI`, 2026-12-13 (by content) | evidence only |
| `match_detail_live_20261213-153229.html` | 227661 | not in `_notes.md`: UNVERIFIED | match page (holds `eventStageTranslations`, `eventStageStartTime`) | Arsenal v Bournemouth `Op5wFtYI`, 2026-12-13 | yes: status names |
| `match_detail_live_20261213-153230.txt` | 4462 | not in `_notes.md`: UNVERIFIED | match summary feed (period scores, incidents) | Arsenal v Bournemouth `Op5wFtYI`, 2026-12-13 (by content) | evidence only |
| `match_detail_live_20261213-153231.txt` | 500 | not in `_notes.md`: UNVERIFIED | commentary (match clock `MK`) | Arsenal v Bournemouth `Op5wFtYI`, 2026-12-13 (by content) | minute evidence only |
| `match_detail_live_20261213-153323-2.txt` | 649 | not in `_notes.md`: UNVERIFIED | commentary (match clock `MK`) | Arsenal v Bournemouth `Op5wFtYI`, 2026-12-13 (by content) | minute evidence only |
| `match_detail_live_20261213-153323.txt` | 4462 | not in `_notes.md`: UNVERIFIED | match summary feed (period scores, incidents) | Arsenal v Bournemouth `Op5wFtYI`, 2026-12-13 (by content) | evidence only |
| `match_detail_live_20261213-153409.txt` | 704 | not in `_notes.md`: UNVERIFIED | commentary (match clock `MK`) | Arsenal v Bournemouth `Op5wFtYI`, 2026-12-13 (by content) | minute evidence only |

Corrections to earlier labels: the two 240-byte files (`dco`) are `getDetailConfig` display settings, not a status query. `fixtures_finished_*` is the all-football day feed, not a league fixtures sample, and does not hold 2026-12-12 results.

`_notes.md`: the new zip's copy differs from the project's (two entries appended: `fixtures_finished_20261213-205701.txt` and `-205659.html`). It was NOT copied over: the task allows overwriting identical files only, and four earlier tests pin its hash. The new live samples have no entry in either copy.

## Flashscore day feed: where the fields sit

All "observed in samples". L = live-tab feed (15:38:24 UTC), F = "finished yesterday" feed (20:57:01 UTC).

**Format.** `~` starts a record, `¬` ends a field, `÷` splits key and value. Order: `SA÷1`; then per tournament a header record starting `ZA÷` followed by its match records starting `AA÷`; then a `QA` block of `QB` id / `QC` time pairs (meaning UNVERIFIED), a closing `A1÷<hash>` record.

**Tournament header.** `ZA` name ("ENGLAND: EPL", "SPAIN: LaLiga"), `ZEE` and `ZE` ids, `ZC` stage id, `ZY` country, `ZL` path. Our leagues: `ZE` = A07 `tournament_id` AND `ZC` = A07 `stage_id` (EPL `SY30SsKF`/`CfoA8Dmm`, LaLiga `QeI1Oeyi`/`dWdJXP6U`). Do not match on the name.

**Counts** (parsed records, confirmed by counting `~ZA÷` and `~AA÷` in the raw text): each feed has 252 sections and 953 matches; EPL 5, LaLiga 4. No duplicate id, so no match is in two sections.

**Match fields.** `AA` match id; `AE` home, `AF` away; `AD` kickoff as Unix seconds (UTC epoch; `ADE` equals it in all entries); `AB` class (1 not started, 2 in play, 3 ended or called off; `CR` equals it); `AC` detailed status; `AI=y` present exactly when `AB=2`; `AO` current stage start (Unix seconds); `AM` free text (postponement, neutral venue, first leg).

**Id proof.** `Op5wFtYI` (Arsenal v Bournemouth, `AD` 1797170400) is the `AA` in `fixtures_na_20261129-091451.html` and in both day feeds. All 5 EPL ids and all 4 LaLiga ids of the day feeds occur in the A07 league pages. So the day feed id is the A07 source match id.

**Status codes.** Names come from `eventStageTranslations` in the saved match pages; matching `AC` to `eventStageId` is supported by Arsenal (`AC=13`, page `eventStageId` 13, `eventStageStartTime` = `AO`).

| AC | name in page | entries in L | entries in F |
|---|---|---|---|
| 1 | (blank; `AB=1`, not started) | 267 | 7 |
| 12 | 1st Half | 91 | 0 |
| 38 | Half Time | 7 | 0 |
| 13 | 2nd Half | 56 | 5 |
| 6 | Extra Time | 1 | 0 |
| 46 | Break Time | 1 | 0 |
| 3 | Finished | 497 | 897 |
| 10 | After Extra Time | 3 | 10 |
| 11 | After Penalties | 8 | 10 |
| 4 | Postponed | 21 | 23 |
| 37 | Abandoned | 1 | 1 |

Named in the page but in no feed: 2 Live, 5 Cancelled, 7 Penalties (shootout running), 9 Walkover, 36 Interrupted, 42 Awaiting updates, 43 Delayed, 45 To finish, 54 Awarded.

**Scores.** `AG` home, `AH` away: the current or final score, absent when not started or postponed. `AT`, `AU` equal them except in some `AC` 6, 10, 11 entries (they look like the score without extra time or shootout: UNVERIFIED). `BC`, `BD` are the SECOND-half goals: the Arsenal summary feed gives 1st half 1-1 and 2nd half 3-0, and the day feed gives `AG/AH` 4-1 with `BC/BD` 3-0; absent in 1st half and half time; in all 56 second-half matches of L, `BC/BD` changed by F exactly when `AG/AH` changed. No first-half key was found. Meaning in extra-time matches UNVERIFIED. `AS`/`AZ` look like a winner flag (`AS`: 1 home, 2 away, 0 draw in all 897 F entries with `AC=3` that have it); not a score.

**Minute.** No minute field was found. `AO` is the start of the current stage (Arsenal: 1797174169 = 15:02:49 UTC, 62:49 after kickoff, equal to the page's `eventStageStartTime`). Test of `45:00 + (capture time - AO)` against the latest commentary clock:

| commentary file (15:MM:SS) | computed clock | latest `MK` |
|---|---|---|
| 32:31 | 74:42 | 74:35 |
| 33:23 (`-2`) | 75:34 | 74:35 |
| 34:09 | 76:20 | 76:06 |

This SUPPORTS the rule for the second half. It does NOT establish: the first-half, extra-time or break offsets; how the site rounds to a shown minute; stoppage time display; behaviour after an interruption. **This part is STOPPED** pending the owner's observations (questions below). No formula may be coded from this yet.

**Cross-check with external hints** (at capture 15:38:24):

| match | hint | feed | computed minute (floor + 1, assumption) |
|---|---|---|---|
| Arsenal v Bournemouth | 4-1, about 79' | 4-1 | 81 |
| Brighton v Everton | 2-1, about 78' | 2-1 | 79 |
| Sunderland v Nottingham | 2-2, about 77' | 2-2 | 79 |

Scores match; minutes differ by 1 to 2. Coventry v Aston Villa is `AC=1` in L, as expected. The hinted 2026-12-12 finals (Fulham, Ipswich, Liverpool) CANNOT be checked: neither feed holds them. F holds the same 953 ids as L. A likely reason is that 20:57 UTC is already 2026-12-14 in India, so "yesterday" was the 13th (UNVERIFIED).

**Snapshot or delta.** Both are full lists in one format: F holds every id of L, including unchanged ones. No empty or delta answer and no update request for the day feed is in the samples; whether one exists is UNVERIFIED. The `A1` hash differs between the two. `f_1_0` (live tab) is NOT live-only: 267 not started, 156 in play, 530 ended or called off.

**Odd.** Window starts 2026-12-12 18:00 UTC (78 entries dated the 12th). Postponed entries have `AB=3`, so `AB=3` does not mean played. F, taken after midnight India time, still has 5 matches in play and 7 not started.

## A10 step 1: sample classification and day feed study

**Changed:** this file; `tests/unit/conftest.py` (guard `other_flashscore_sample_guard` for files the two older Flashscore guards leave out); `tests/unit/test_real_samples_unchanged.py` (two tests); `tests/unit/test_flashscore_fixtures_reader.py` (the all-football "yesterday" page is listed by name as not a league page; other new pages still fail the test); 13 sample files added. No code under `src/`.

**Checks** (Linux; details of counts in the report): `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy`, `pytest`, `samples check`: all passed. `/health` answered 200.

**Samples:** `tests/fixtures/` had 270 files before and 283 after; no existing file changed. `HANDMADE_small.har` was among the added files; it is left out of the delivered zip by the no-`*.har` rule.

SHA-256 of the new Flashscore files:
```
083c6868a922094517e8d0c24da0117b7b29071002845b971940f749746b5bf3  fixtures_finished_20261213-205659.html
ae964a0f32b593d2e155a20b7f9371363bf2af2124822ace6dba88ce0d7dbfb7  fixtures_finished_20261213-205701.txt
0e65ef7dd91a115e774c06e8cdb430ee7d121413df018c6a23d24d363805dd2a  live_list_live_20261213-153822.html
9dd77c704ab913eaa224402cbebec1163631c9a6141b38f12121d35fee916140  live_list_live_20261213-153824.txt
031ff6b8863e8f2695f74e470d2790f7b5aef637e0ac2b3c5c073cb9cf5e028a  match_detail_live_20261213-153220.txt
0786ffad36ac5ff8fe8832ef63318da8e53c3566c28f7c22a203579f73e197b9  match_detail_live_20261213-153224.txt
1fe471cf3d2dcd22c2adc22f32e6040618cb0edfbe172d09aa97acd7db85bb3c  match_detail_live_20261213-153229.html
d156b535fb9ce57800fbbeb00e0020c7815387a66199c69b91dfa9f807d24ebf  match_detail_live_20261213-153230.txt
0f42968f53a047897062c7030b2e2368ed1716a71b363367c2bce6d672194dd9  match_detail_live_20261213-153231.txt
fd2e5c24b5b828ef66ff2be2ec62ce192f172ff768283d1b3a820c71dbfcd7a1  match_detail_live_20261213-153323-2.txt
585a685a312aa94217303f9772f2f86bc61ee70d486ea789335ff70aaab9eaee  match_detail_live_20261213-153323.txt
f8123bc21f90442010d89c34d6c6e45cf48526b77c9c8da7a4b55328d1f2b9c6  match_detail_live_20261213-153409.txt
```

**NOT verified:** anything live; Windows run; request URLs and headers of the new live samples; the minute rule beyond the second half; unobserved statuses; `AT/AU`, `BC/BD` after extra time; `QB/QC`; integration tests that need a database (skipped).

**Decisions and assumptions:** classification by content; capture time taken from the file name; `_notes.md` kept unchanged.

**Open problems:** no `_notes.md` entries for `live_list_*` and `match_detail_*_20261213*`; `samples check` lists them (a report, not a rule violation).

**Questions for step 2:** (1) Please add the `_notes.md` entries (URL, method, headers) for the 2026-12-13 live samples. (2) For the minute: save the live day feed while matches are in first half, second half, stoppage time and, if possible, extra time, and note for each the minute on screen and the exact clock time. (3) If you need the 2026-12-12 check, save a day feed that holds that day. (4) Does the live tab make any repeat request for the day feed while open? Save a HAR of a few minutes.

## Flashscore per-match requests: what they hold

All "observed in samples". Sizes are file sizes in BYTES (`ls`, decoded body as saved; the wire size with gzip was never observed). Capture time and URL come from `_notes.md` where it has an entry; the 2026-12-13 per-match files have NO entry (UNVERIFIED URL, headers and method). Nothing is mapped or converted here.

| sample | URL pattern and parameters (`_notes.md`) | bytes | what it holds | match | captured (UTC) |
|---|---|---|---|---|---|
| `match_detail_finished_20261207-105305.json` | `26.ds.lsapp.eu/pq_graphql?_hash=dco&eventId=<id>&projectId=26` | 240 | `getDetailConfig`: 6 page display flags (`topScorers`, `showForm`, ...) and `firstLegEventId` null. No status, score or minute. | `tUkaf7Sj` Atl. Madrid v Betis | 2026-12-07 10:53:05 |
| `match_detail_finished_20261207-105339.json` | same URL (`_hash=dco`) | 240 | byte-identical content to the file above (same sha256 prefix `4abcd030`) | same | 2026-12-07 10:53:39 |
| `match_detail_finished_20261207-105333.json` | `_hash=dmpe2&eventId=<id>&projectId=26` | 4861 | `findEventById`: `eventStage` = `{eventStageType: 3}` (status CLASS only, no stage id), `shouldUpdate: false`, participants with lineup, `tournamentStage`. No score, no minute. | `tUkaf7Sj` | 2026-12-07 10:53:33 |
| `match_detail_live_20261129-164505.json` | `_hash=dmpe2&eventId=<id>&projectId=26` | 3563 | same shape: `eventStage` = `{eventStageType: 2}` (in play), `shouldUpdate: true`. No stage id, no score, no minute. | `Y1N6nuy1` Arsenal v Man City, live | 2026-11-29 16:45:05 |
| `match_detail_live_20261129-164504.json` | `_hash=dlie2&eventId=<id>&projectId=26` | 51531 | same `findEventById` object plus lineups and incidents: `eventStage` = `{eventStage: 12, eventStageType: 2}` (12 = 1st Half by the step 1 table). Only minutes in it are incident minutes (`"12'"`). No score field. | `Y1N6nuy1`, live | 2026-11-29 16:45:04 |
| `lineups_finished_20261207-105333.json` | `_hash=dlie2&eventId=<id>&projectId=26` | 68182 | same shape, finished: `eventStage` = `{eventStage: 3, eventStageType: 3}`, goal incidents, lineups | `tUkaf7Sj` | 2026-12-07 10:53:33 |
| `match_detail_live_20261129-164515.txt` | `global.flashscore.ninja/26/x/feed/g_1_<id>` | 305 | MANIFEST: 8 hash fields (`CA CD CE CF CV CZ CL`, `A1`), no match data | `Y1N6nuy1` | 2026-11-29 16:45:15 |
| `match_detail_live_20261129-164521.txt` | `.../feed/df_lcpo_1_<id>` | 540 | COMMENTARY: 3 comments, each with minute text `MB` ("15'"), clock `MK` ("14:21") and text. Request had `if-none-match`. | `Y1N6nuy1`, live | 2026-11-29 16:45:21 |
| `match_detail_live_20261129-164557.txt` | `.../feed/df_lcpo_1_<id>` | 606 | COMMENTARY, same shape, newest `MK` 15:09 | `Y1N6nuy1`, live | 2026-11-29 16:45:57 |
| `match_detail_live_20261213-153231.txt`, `-153323-2.txt`, `-153409.txt` | no entry: UNVERIFIED | 500, 649, 704 | COMMENTARY, newest `MK` 74:35, 74:35, 76:06 | `Op5wFtYI` Arsenal v Bournemouth (by content) | 15:32:31, 15:33:23, 15:34:09 (names) |
| `match_detail_live_20261213-153220.txt`, `-153224.txt`, `-153230.txt`, `-153323.txt` | no entry: UNVERIFIED | 4247, 4305, 4462, 4462 | MATCH SUMMARY feed: period rows `AC÷1st Half¬IG÷1¬IH÷1` and `AC÷2nd Half¬IG÷3¬IH÷0` (period scores), 11 incident rows with `IB` minutes, TV rows. No status code, no running minute. | `Op5wFtYI` | 15:32:20 to 15:33:23 (names) |

How counted: sizes from `ls -l`; the 8 manifest fields, the 3 comments and the period rows by a plain text scan on `¬` and `~` (a count, not a reader); "byte-identical" by sha256.

**Cross-check of the two 240-byte files.** Both are `getDetailConfig` (`dco`). Neither carries the status, score or minute of a match. Their content is the same for the same match, so they hold nothing that changes during play. The minute is NOT in them, as a field or otherwise.

**Does any sample carry status, score and minute of one match, for a LIVE match?** No. For a live match (Arsenal v Man City, 2026-11-29) the requests carry: status stage `eventStage: 12` in `dlie2` (51531 bytes), the status class only in `dmpe2` (3563 bytes), commentary clocks `MK` that lag the real minute (step 1: latest `MK` 74:35 when the computed clock was 74:42 and 75:34), and period scores in the summary feed (all four summary files are 2026-12-13, URL UNVERIFIED). A live SCORE appears in no per-match sample (the summary feed's period rows would have to be added up, and its URL is not in the notes). The minute is not a field in any per-match sample: it must be derived (step 1: second half only is supported). So: score and minute "not observed in samples" in a live per-match request.

## Live poll request recommendation

Numbers marked (obs) are "observed in samples" (sizes in bytes as saved). Marked (assumption): 10 matches in progress, a busy matchday of 6 hours of live play, the A09 interval of 15 or 20 seconds (docs/04). One request per interval for A; 10 requests per interval for B. 1 MB = 1,000,000 bytes. Sizes are decoded bodies: the compressed size on the wire was not observed.

| option | size per request (obs) | interval | requests/hour (assumption x 3600/interval) | data/hour | requests/6 h | data/6 h |
|---|---|---|---|---|---|---|
| A day feed, live tab form | 600,120 | 15 s | 240 | 144.0 MB | 1,440 | 864.2 MB |
| A day feed, live tab form | 600,120 | 20 s | 180 | 108.0 MB | 1,080 | 648.1 MB |
| B1 per match `dmpe2` (status class only) | 3,563 | 15 s | 2,400 | 8.6 MB | 14,400 | 51.3 MB |
| B1 per match `dmpe2` | 3,563 | 20 s | 1,800 | 6.4 MB | 10,800 | 38.5 MB |
| B2 per match `dlie2` (stage id, lineups, incidents) | 51,531 | 15 s | 2,400 | 123.7 MB | 14,400 | 742.0 MB |
| B2 per match `dlie2` | 51,531 | 20 s | 1,800 | 92.8 MB | 10,800 | 556.5 MB |

The finished form of the day feed is 517,817 bytes (obs): 124.3 MB per hour at 15 s, 93.2 MB at 20 s. It is not a poll target.

**Cheaper update mechanism for the day feed:** not observed in samples. Both day feeds are full lists in the same format (step 1); no delta, no update id, no empty answer. The `A1÷<hash>` closing record differs between the two day feeds, and in the commentary feed (`df_lcpo`) the second request's `if-none-match` header `"f-e0c9ac05d33d7f451d2acfb7a86680a4"` equals `f-` plus the md5 of the first answer's saved body (md5 computed by me; observed in samples). So a conditional request (ETag) exists for the COMMENTARY feed. Whether the day feed supports it is not observed in samples: its request headers are not in `_notes.md`, and no repeat request of it was saved.

**Option B is not provable.** No sample proves a per-match request that carries status, score AND minute for a live match (see above). `dmpe2` is cheap but holds only the status class (`eventStageType` 2 in the live sample, 3 in the finished one), so half time or second half cannot be told from it. `dlie2` holds the stage id but is 51,531 bytes (8.6% of the day feed) times 10 matches, which is about as big per hour as the day feed itself, and still has no score or minute. Missing sample, exactly: a per-match request (any kind) saved DURING a live match that holds the current score, and a source for the running minute; with its `_notes.md` entry. A per-match poll also needs the day feed (or the A07 fixtures) to know which matches are live.

**Recommendation: option A, the day feed, one request per interval.** Reasons: it is the only request proven to hold status stage (`AC`), score (`AG`/`AH`) and the stage start time (`AO`, the basis of the minute rule) for all matches (step 1); one request gives 240 or 180 requests per hour instead of 2,400 or 1,800; B1/B2 prove less. Its cost is volume: 108 to 144 MB per hour uncompressed (obs x assumption), 0.65 to 0.86 GB per 6-hour day. UNVERIFIED: the compressed size, and whether the host of the app or the site accepts 15 s polling of a 600 KB answer for hours (D12: never bypass blocks; back off on 403/429).

**What the owner must decide at A12:** (1) the interval (15 s or 20 s, or longer when nothing is in play); (2) whether to poll the day feed all day or only from the first kickoff of the day to the last expected end (A07 kickoff times) to cut idle volume; (3) whether to accept about 100 MB per hour of traffic on the free host, or to ask for the missing per-match sample first; (4) how to react to a block (back off, 365Scores fallback). No code for these decisions here.

## A10 step 2: request configuration

**Changed:** this file; new `src/fanfeed/sources/flashscore/live_status_config.py`; new `tests/unit/test_flashscore_live_status_config.py`. No other file. No new dependency. No change to earlier behavior. No sample added or changed.

**What was built:** one immutable `FlashscoreDayFeedConfig`, the object `FLASHSCORE_DAY_FEED_CONFIG`, and pure functions `build_day_feed_url(sport, day_offset)`, `build_live_tab_day_feed_url()`, `build_finished_tab_day_feed_url()`. Typed errors `InvalidSportError` and `InvalidDayOffsetError`. No I/O. NO per-match request: no sample proves one that carries status, score and minute (study above); `build_incidents_url` of A13 already exists for the status stage in `dlie2` and was not touched. No adapter, reader or registry entry. The A07 league identifiers are not needed: the day feed URL has no league parameter (it is all football); matching to leagues is by `ZE`/`ZC` in the reader (step 3).

**URL form:** `https://global.flashscore.ninja/26/x/feed/f_<sport>_<day offset>_5_en-india_1`

| value | configured | where from | status |
|---|---|---|---|
| host `global.flashscore.ninja` | constant | all `/x/feed/` URLs in `_notes.md`; the finished day feed URL in step 1 | observed in samples (for the day feed: the live URL's host is not recorded, UNVERIFIED) |
| `26` project id | `FEED_PROJECT_ID` | same URLs; also `projectId=26` | observed; version-bound; meaning UNVERIFIED |
| `x` | `FEED_VERSION_SEGMENT` | same | observed; version-bound; meaning UNVERIFIED |
| `f_` and the field order | pattern | step 1 URLs | observed |
| sport `1` | `SPORT_IDS` football | both URLs; both answers all football | observed; "1 = football" only SUPPORTED |
| day offset `0` / `-1` | `LIVE_TAB_DAY_OFFSET`, `FINISHED_TAB_DAY_OFFSET` | the two URLs differ ONLY here | observed; two values of one parameter; "today"/"yesterday" meaning SUPPORTED by the page name only; other offsets UNVERIFIED and refused |
| `5` | `FEED_TIMEZONE_LIKE_SEGMENT` | same in both URLs | observed; what it changes UNVERIFIED (no sample has another value) |
| `en-india` | `FEED_LOCALE_SEGMENT` | same in both | observed; what it changes UNVERIFIED |
| last `1` | `FEED_LAST_SEGMENT` | same in both | observed; meaning UNVERIFIED |

The live tab form and the finished tab form are two values of the same parameter: the two URLs differ in that segment only. Stability of EVERY parameter is UNVERIFIED (each has a code comment).

**Headers:** the day feed samples have no `_notes.md` entry, so their headers are NOT known. Six headers (`accept`, `cache-control`, `origin`, `pragma`, `priority`, `referer`) are copied from the three text feed requests of the same host on 2026-11-29 (same value in all three), after A06's cleaning; whether the day feed needs them is UNVERIFIED. Not copied: `x-fsign` (`SW9D1eZo`, same in all three feed requests) and `x-signature` (32 hex characters, one request): they look like a token or session value; `if-none-match` (a cache value); `accept-language` (owner's browser setting). No cookie, set-cookie or authorization anywhere.

**When version-bound values go stale:** the values live in ONE place (the block "THE ONE PLACE" at the top of `live_status_config.py`: project id, version segment, timezone-like, locale, last segment). The adapter (A10b) must answer a stale value with a typed changed-format or empty-result error (a 404, an empty body, or a body without `SA÷1`, never guessed data); the fix is changing one value. Whether the site answers a stale value with 404, an empty body or a different format is UNVERIFIED.

**Tests:** 37 in the new file (35 run, 2 skip). The two skips are the notes-based URL tests: `_notes.md` has no entry for either day feed sample, so they skip with a reason, and the same equality is checked against the step 1 table of this file (finished form in full; live form after the host, because the table records only `.../x/feed/f_1_0_5_en-india_1`). They will run on their own once the notes entries exist. Nothing touches the network.

**Real output of checks** (Linux, final run; the host cannot reach flashscore.in, no internet to the site):
- `uv sync --locked`: passed (37 packages checked).
- `ruff check .`: All checks passed.
- `ruff format --check .`: 367 files already formatted.
- `mypy .`: Success, no issues in 349 source files.
- `pytest`: 5447 passed, 91 skipped, 39 errors. The 39 errors are the known `HANDMADE_small.har` errors only (`FileNotFoundError: tests/fixtures/tool_tests/HANDMADE_small.har`, in `test_samples_save` 22, `test_samples_inspect` 8, `test_samples_request_and_check` 8, `test_samples_poll` 1): the zip leaves `*.har` out by the owner's rule. The 91 skips: integration tests without `TEST_DATABASE_URL`, two smoke tests without their switch, and the 2 notes-based URL tests of this step.
- `samples check`: "No rule violations".
- Service: started, `/health` answered 200.
- Sample checksums: SHA-256 of every file in `tests/fixtures/flashscore/` (including `_notes.md`) computed before and after; the two lists are identical (`diff` empty). The list (before = after):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  tests/fixtures/flashscore/.gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  tests/fixtures/flashscore/_notes.md
083c6868a922094517e8d0c24da0117b7b29071002845b971940f749746b5bf3  tests/fixtures/flashscore/fixtures_finished_20261213-205659.html
ae964a0f32b593d2e155a20b7f9371363bf2af2124822ace6dba88ce0d7dbfb7  tests/fixtures/flashscore/fixtures_finished_20261213-205701.txt
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  tests/fixtures/flashscore/fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  tests/fixtures/flashscore/fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  tests/fixtures/flashscore/fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  tests/fixtures/flashscore/fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  tests/fixtures/flashscore/lineups_finished_20261207-105333.json
0e65ef7dd91a115e774c06e8cdb430ee7d121413df018c6a23d24d363805dd2a  tests/fixtures/flashscore/live_list_live_20261213-153822.html
9dd77c704ab913eaa224402cbebec1163631c9a6141b38f12121d35fee916140  tests/fixtures/flashscore/live_list_live_20261213-153824.txt
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  tests/fixtures/flashscore/match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  tests/fixtures/flashscore/match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  tests/fixtures/flashscore/match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  tests/fixtures/flashscore/match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  tests/fixtures/flashscore/match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  tests/fixtures/flashscore/match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  tests/fixtures/flashscore/match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  tests/fixtures/flashscore/match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  tests/fixtures/flashscore/match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  tests/fixtures/flashscore/match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  tests/fixtures/flashscore/match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  tests/fixtures/flashscore/match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  tests/fixtures/flashscore/match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  tests/fixtures/flashscore/match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  tests/fixtures/flashscore/match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  tests/fixtures/flashscore/match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  tests/fixtures/flashscore/match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  tests/fixtures/flashscore/match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  tests/fixtures/flashscore/match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  tests/fixtures/flashscore/match_detail_live_20261129-164557.txt
031ff6b8863e8f2695f74e470d2790f7b5aef637e0ac2b3c5c073cb9cf5e028a  tests/fixtures/flashscore/match_detail_live_20261213-153220.txt
0786ffad36ac5ff8fe8832ef63318da8e53c3566c28f7c22a203579f73e197b9  tests/fixtures/flashscore/match_detail_live_20261213-153224.txt
1fe471cf3d2dcd22c2adc22f32e6040618cb0edfbe172d09aa97acd7db85bb3c  tests/fixtures/flashscore/match_detail_live_20261213-153229.html
d156b535fb9ce57800fbbeb00e0020c7815387a66199c69b91dfa9f807d24ebf  tests/fixtures/flashscore/match_detail_live_20261213-153230.txt
0f42968f53a047897062c7030b2e2368ed1716a71b363367c2bce6d672194dd9  tests/fixtures/flashscore/match_detail_live_20261213-153231.txt
fd2e5c24b5b828ef66ff2be2ec62ce192f172ff768283d1b3a820c71dbfcd7a1  tests/fixtures/flashscore/match_detail_live_20261213-153323-2.txt
585a685a312aa94217303f9772f2f86bc61ee70d486ea789335ff70aaab9eaee  tests/fixtures/flashscore/match_detail_live_20261213-153323.txt
f8123bc21f90442010d89c34d6c6e45cf48526b77c9c8da7a4b55328d1f2b9c6  tests/fixtures/flashscore/match_detail_live_20261213-153409.txt
```

**NOT verified:** anything live; the live URL's host; the headers the site needs for the day feed; the meaning of the `5`, `en-india` and last `1` segments; other day offsets and sports; the compressed size of the answer; Windows run; the stale-value behavior of the site.

**Decisions and assumptions:** no per-match request built (no live sample with score and minute; `dmpe2` is status class only, `dlie2` already configured in A13); only offsets 0 and -1 allowed because only they are observed; `x-fsign` NOT copied because a constant and a session value cannot be told apart from the samples; byte sizes taken from the saved files; 10 matches and 6 hours are assumptions.

**Open problems:** `_notes.md` has no entries for the 2026-12-13 samples (it is pinned by four tests and may not be edited here); the two notes-based URL tests therefore skip.

**Questions for step 3:** (1) Please add the `_notes.md` entries (URL, method, headers) of `live_list_live_20261213-153824.txt` and `fixtures_finished_20261213-205701.txt`, and of the 2026-12-13 summary and commentary files: how should that be done given that four tests pin the file's hash (replace the pinned hash with the new file's, as a separate owner-approved change)? (2) In the day feed request headers in your browser: is `x-fsign` present, and is the value the same in a new browser session or on another day? (3) The questions of step 1 about the minute remain open and block the minute rule only, not the reader.

## A10 step 3: raw day-feed reader

**What changed.**
- `src/fanfeed/sources/flashscore/text_feed.py` (new): the format helpers, reusable by later readers: `decode_feed_text` (bytes to text, typed error if not UTF-8), `iter_records` (records one at a time with `str.find`, no regex, no list of all records), `field_pairs` (all `KEY÷value` fields of a record in order, repeats kept). The separators are imported from the A07 reader, not copied.
- `src/fanfeed/sources/flashscore/day_feed_reader.py` (new): `read_raw_day_feed(raw) -> RawDayFeed` (pure) and `select_matches_for_league(matches, league)` (pure; uses the A07 `FlashscoreLeague.tournament_id` and `stage_id`).
- `tests/unit/test_flashscore_day_feed_reader.py` (new, 47 tests).
- `tests/unit/test_flashscore_fields.py` and `tests/unit/test_flashscore_kickoff_invariants.py`: ONE allow-list entry each (see Decisions). No assertion was removed or loosened beyond that.
- `docs/07_ROADMAP_AND_BUILD_PLAN.md` and this file. No other foundation file, no CLAUDE.md, no sample, no `pyproject.toml`, no dependency.

**Docs edits (docs/07).** A10 row rewritten to "Flashscore live status part 1: sample study, request configuration, raw day-feed reader" (its "done when" now names the day feed tests). Rows A10a and A10b added after it as specified. A10a and A10b added to the Part A list of inserted steps (both places: the Method paragraph and the Part A heading). A11 now needs A10b. The "Sample needs" row for A10, A10a, A10b, A11, A12 now says which states real samples cover (not started, first half, second half, finished for our leagues; half time, extra time, break time, after extra time, after penalties, postponed, abandoned only in other leagues) and which no sample shows (penalty shoot-out running, interrupted, delayed, cancelled, walkover, awarded, awaiting updates, to finish, live), and which build needs them (A10a, A10b).

**The reader.** Input: an A06b `RawResponse`. Output `RawDayFeed(matches, tournaments, skipped_markers)`, all tuples, all frozen dataclasses with slots.
- A record starting `ZA÷` opens a section (`RawDayFeedTournament`), `AA÷` is a match (`RawDayFeedMatch`) in the latest section, any other non-empty record is a skipped marker; empty records are nothing. Result for both samples: 953 matches, 252 sections, 3 skipped markers (`SA÷1` first, `QA÷...`, `A1÷...` last).
- Matches of one section share ONE section object (no copies).
- Raises `SourceFormatError` (through `changed_format`) only if the body is not UTF-8 text or there is no section and no match at all. The body is never in the message, and the decode error is not chained to ours.
- Raw fields and where each sits (all "observed in samples", in the match record as `KEY÷value`; None = key absent; all text):

| attribute | key | what the study says | present in L / F (of 953) |
|---|---|---|---|
| `aa` | AA | match id, first field | 953 / 953 |
| `ae`, `af` | AE, AF | home, away name (home/away reading SUPPORTED, not proven) | 953 / 953 |
| `ad`, `ade` | AD, ADE | kickoff Unix seconds, not converted | 953 / 953 |
| `ab`, `cr`, `ac` | AB, CR, AC | status class, same class, detailed status code | 953 / 953 |
| `ai` | AI | `y` when `AB` is 2 | 156 / 5 |
| `ao` | AO | start of the current stage, Unix seconds | 611 / 753 |
| `am` | AM | free text | 22 / 23 |
| `ag`, `ah` | AG, AH | home, away score | 665 / 923 |
| `at`, `au` | AT, AU | like AG, AH except some extra time or penalty entries | 665 / 923 |
| `bc`, `bd` | BC, BD | second-half goals | 557 / 896 |
| `as_values`, `az_values` | AS, AZ | EVERY value, in order (see odd) | 1 or 2 values in 509 / 917 (`AS`) |

Section fields (header record, 252 of 252 in both feeds): `za` (`ZA` name, never matched on), `zee`, `ze`, `zc`, `zy`, `zl`. `position` is the index in source order for matches and sections.
- What was NOT added: no minute field (none exists in the feed), no first-half score key (none found), no time conversion, no status text. Nothing is invented.

**Odd things found in the feeds (new, observed in samples).**
1. `AS` and `AZ` appear up to TWICE in one match record (once per team group; counts L: 117 records with two `AS`, 124 with two `AZ`; F: 225 and 240). The step 1 study treated them as one winner flag. In the samples: a home win has `AS÷1` once in the home group, an away win has `AS÷2` once in the away group, a draw has `AS÷0` in both. That is a reading, UNVERIFIED. The reader keeps all values so that A10a can decide.
2. The order of the fields in a record is NOT fixed: in `hKo3V1Ia` (Crystal Palace v Manchester Utd, finished feed) the away group (`AF`, `AH`, `AU`, `BD`) comes BEFORE the home group (`AE`, `AG`, `AT`, `BC`). So "first group is home" would be wrong; the reader goes by the key (`AE` home, `AF` away: SUPPORTED by the Arsenal 4 Bournemouth 1 hint, which has `AG÷4` next to `AE÷Arsenal`).
3. The two day feeds are one line with no line break and no backtick. `Nottingham` is written without "Forest".
4. Liverpool v Leeds and Fulham v Brentford (2026-12-12) are in NEITHER feed (the only Liverpool, Fulham, Brentford and Ipswich entries are women's teams, "... W"), as step 1 already found. They could not be hand-checked. Instead six other matches were hand-checked (below). A test pins their absence.

**Hand-checked matches** (read from the raw text with a separate script that uses `split("~")`, not from the reader's output; record number = index in that split; the tests carry the same comments). L = `live_list_live_20261213-153824.txt`, F = `fixtures_finished_20261213-205701.txt`.

| match | file, record, position | raw values read |
|---|---|---|
| Arsenal v Bournemouth `Op5wFtYI` | L rec 187, pos 134 | AB 2, AC 13, AI y, AD 1797170400, AO 1797174169, AG 4, AH 1, BC 3, BD 0 |
| Brighton v Everton `lOdPxpQP` | L rec 188, pos 135 | AB 2, AC 13, AO 1797174273, AG 2, AH 1, BC 1, BD 1 |
| Sunderland v Nottingham `jHSjtJWH` | L rec 189, pos 136 | AB 2, AC 13, AO 1797174296, AG 2, AH 2, BC 1, BD 1 |
| Coventry v Aston Villa `pfreXNmm` (not started) | L rec 190, pos 137 | AB 1, AC 1, AD 1797179400, no AO, no AG/AH, no AI |
| Dep. A Coruna v Ath Bilbao `SOQJJNe2` (La Liga) | L rec 855, pos 664 | AB 2, AC 12, AI y, AO 1797175031, AG 0, AH 1, no BC/BD |
| CR Belouizdad v Red Arrows `juRdztr4` (first) | L and F rec 2, pos 0 | AB 3, AC 3, AG 4, AH 0, BC 2, BD 0, AS 1, AZ 1 |
| Green Buffaloes v Mutondo Stars `noXOS5yK` (last) | L and F rec 1205, pos 952 | AB 3, AC 3, AG 2, AH 1, BC 1, BD 1 |
| Arsenal v Bournemouth (finished) | F rec 187 | AC 3, AO 1797177180, 4-1, no AI |
| Sunderland v Nottingham (finished) | F rec 189 | 2-2, `AS÷0` and `AZ÷0` twice |
| Coventry v Aston Villa (finished) | F rec 190 | 0-6, BC 0, BD 4 |
| Crystal Palace v Manchester Utd | F rec 191, pos 138 | 2-1, key order odd (AF before AE) |
| Betis v Racing Santander (La Liga) | F rec 853, pos 662 | 1-1, AS and AZ twice |

Section checks: EPL section = record 186 (section 51): `ZA÷ENGLAND: EPL`, `ZE÷SY30SsKF`, `ZC÷CfoA8Dmm`, `ZEE÷dYlOSQOD`; La Liga = record 852 (section 189): `ZE÷QeI1Oeyi`, `ZC÷dWdJXP6U`. League selection: EPL 5 and La Liga 4 in each feed, equal to an independent count by cutting the raw text at `~ZA÷`. Id cross-check: `Op5wFtYI` is `AA÷Op5wFtYI¬AD÷1797170400` in `fixtures_na_20261129-091451.html` (A07 reader: Arsenal v Bournemouth) and in the live day feed: the same id, names and kickoff (test).

**Memory and time** (Linux, Python 3.13, `tracemalloc` and `time.perf_counter`, reader only, body already in memory):

| sample | bytes | time (best of 5) | peak memory | kept after reading |
|---|---|---|---|---|
| `live_list_live_20261213-153824.txt` | 600120 | 15.9 ms | 1.80 MB | 0.61 MB |
| `fixtures_finished_20261213-205701.txt` | 517817 | 15.7 ms | 1.55 MB | 0.61 MB |

Both are far under the 512 MB host. The tests assert only 100 MB and 10 s. A real host is slower and the numbers there are NOT measured.

**Checks** (Linux, Python 3.13, run in this session after the last code change; the docs were edited after and a second run is in the report):
```
== uv sync --locked
Resolved 39 packages in 1ms
Checked 37 packages in 0.32ms
== ruff check
All checks passed!
== ruff format --check
370 files already formatted
== mypy
Success: no issues found in 352 source files
== pytest
5494 passed, 91 skipped, 39 errors in 92.00s (0:01:31)
== samples check
  polled samples (apart, not in the checklist):
    none
  secret-like text in _notes.md  (RULE VIOLATION):
    none

No rule violations. Missing items are only a report, not an error.
```
The 39 pytest ERRORS are the known `HANDMADE_small.har` ones (the file is left out of the zip by the no-`*.har` rule; `tests/fixtures/tool_tests/HANDMADE_small.har` is missing, `FileNotFoundError` at setup in `test_samples_save`, `test_samples_inspect`, `test_samples_poll`, `test_samples_request_and_check`). They are not new. 2 failures appeared while building and were fixed (see Decisions). `/health` answered 200 (service started with `python -m fanfeed`, port 8000).

**Samples unchanged.** SHA-256 of every file in `tests/fixtures/flashscore/` (39 files) taken before and after the work: identical (`diff` empty). The list before the work:
```
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  _notes.md
083c6868a922094517e8d0c24da0117b7b29071002845b971940f749746b5bf3  fixtures_finished_20261213-205659.html
ae964a0f32b593d2e155a20b7f9371363bf2af2124822ace6dba88ce0d7dbfb7  fixtures_finished_20261213-205701.txt
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  lineups_finished_20261207-105333.json
0e65ef7dd91a115e774c06e8cdb430ee7d121413df018c6a23d24d363805dd2a  live_list_live_20261213-153822.html
9dd77c704ab913eaa224402cbebec1163631c9a6141b38f12121d35fee916140  live_list_live_20261213-153824.txt
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  match_detail_live_20261129-164557.txt
031ff6b8863e8f2695f74e470d2790f7b5aef637e0ac2b3c5c073cb9cf5e028a  match_detail_live_20261213-153220.txt
0786ffad36ac5ff8fe8832ef63318da8e53c3566c28f7c22a203579f73e197b9  match_detail_live_20261213-153224.txt
1fe471cf3d2dcd22c2adc22f32e6040618cb0edfbe172d09aa97acd7db85bb3c  match_detail_live_20261213-153229.html
d156b535fb9ce57800fbbeb00e0020c7815387a66199c69b91dfa9f807d24ebf  match_detail_live_20261213-153230.txt
0f42968f53a047897062c7030b2e2368ed1716a71b363367c2bce6d672194dd9  match_detail_live_20261213-153231.txt
fd2e5c24b5b828ef66ff2be2ec62ce192f172ff768283d1b3a820c71dbfcd7a1  match_detail_live_20261213-153323-2.txt
585a685a312aa94217303f9772f2f86bc61ee70d486ea789335ff70aaab9eaee  match_detail_live_20261213-153323.txt
f8123bc21f90442010d89c34d6c6e45cf48526b77c9c8da7a4b55328d1f2b9c6  match_detail_live_20261213-153409.txt
```
The list after is byte-for-byte the same text.

**NOT verified:** anything live; the day feed request itself (headers, whether the site answers it plainly: step 2 items stay open); Windows run; the meaning of `AS`/`AZ`, `AT`/`AU`, `BC`/`BD` after extra time, `QA`/`QB`/`QC`; that `AE` is home and `AF` away for every league (supported by 4 external-hint scores only); memory and time on the 512 MB host; any state no sample shows; Premier League or La Liga entries in half time, extra time, penalties or postponed (none in any sample).

**Decisions and assumptions.**
- The two older guard tests (`test_nothing_else_in_src_reads_these_raw_fields_or_keys` in `test_flashscore_fields.py`, `test_nothing_else_reads_the_raw_kickoff_field` in `test_flashscore_kickoff_invariants.py`) failed because the new reader holds the key names `AA`, `AE`, `AF`, `AD`, `ADE` of ITS feed. I added `day_feed_reader.py` as the one other allowed holder, with a comment, and changed nothing else: every other module is still refused. This is a deliberate change to two earlier tests, so the owner should confirm it. The other way would be to hide the key names in the reader, which I did not do.
- Fields kept = those the step 1 study names (plus `AM`, `AI`, `AT`, `AU`). Fields the study did not name (`FH`, `FK`, `CX`, `PX`, `WM`, team ids, `AX`, `RW`, ...) are not read.
- A match before any section gets `tournament=None` (not seen in the samples; handled without error because broken entries are A10b).
- A record that is neither `AA÷` nor `ZA÷` is a skipped marker, so the section headers are NOT counted as skipped (3 skipped per feed, not 255).
- A key that repeats keeps the first value, except `AS` and `AZ` (all values kept). No other repeat exists in the samples.
- The league helper compares `ZE` and `ZC` with the A07 `tournament_id` and `stage_id`, never the name.

**Open problems.** `_notes.md` still has no entries for the 2026-12-13 samples (pinned by tests). The minute rule is still open (step 1).

## A10 summary

**What A10 built (steps 1 to 3).** Step 1: classified every Flashscore sample, studied the day feed (format, keys, status codes, counts, id proof, minute test). Step 2: day feed request configuration (`live_status_config.py`: URL builder for offsets 0 and -1, six headers, the version-bound values in one place). Step 3: the pure raw day-feed reader, the shared text format helpers, the league selection helper, 47 offline tests on both real feeds and hand-made input, and the roadmap rows A10a and A10b. No adapter, no mapping, no registry entry yet (A10a, A10b).

**What the samples showed (five lines).**
1. Feed format: one-line text, records split by `~`, fields by `¬`, `KEY÷value`; per tournament one `ZA` header then its `AA` matches; 252 sections and 953 matches in each of the two day feeds (EPL 5, La Liga 4).
2. Status values seen: class `AB` 1, 2, 3; detail `AC` 1, 12, 38, 13, 6, 46, 3, 10, 11, 4, 37. For EPL and La Liga only 1, 12, 13 and 3 occur. No sample shows (all unseen): 2 Live, 5 Cancelled, 7 Penalties (shoot-out running), 9 Walkover, 36 Interrupted, 42 Awaiting updates, 43 Delayed, 45 To finish, 54 Awarded; and no half time, extra time or postponed match of our two leagues.
3. Minute: there is NO minute field. `AO` (start of the current stage) plus a rule gives it; `45:00 + (now - AO)` is supported for the second half only (74:42 against a clock of 74:35); first half, extra time, break and stoppage display are STOPPED, awaiting the owner's observations.
4. Match id: the day feed `AA` equals the A07 fixtures source match id (`Op5wFtYI` in both; all 5 EPL and 4 La Liga ids of the feeds occur in the A07 league pages).
5. Request recommendation (step 1, "Live poll request recommendation"): option A, the day feed, ONE request per interval (live tab form, 600,120 bytes decoded; the finished form is 517,817): 240 requests and 144.0 MB per hour at 15 s, 180 requests and 108.0 MB per hour at 20 s (assumptions: 15 or 20 s interval; sizes uncompressed, the wire size was never observed). Per-match requests (`dmpe2` 3,563 bytes status class only; `dlie2` 51,531 bytes) were not built because no sample carries status, score and minute together. The interval and the poll window are decided at A12.

**Everything still UNVERIFIED.** Live behavior of the day feed request and its headers (`x-fsign`, `x-signature`); the meaning of the `5`, `en-india` and last `1` URL segments; other day offsets and sports; compressed size; whether the feed is a snapshot or has an update request; the minute rule outside the second half and its rounding; the meaning of `AS`/`AZ` (found to repeat), `AT`/`AU`, `BC`/`BD` in extra time, `QB`/`QC`; every status in the unseen list; half time, extra time, penalties, postponed matches of our leagues; home/away reading of `AE`/`AF`; the 512 MB host numbers; Windows run.

**Open questions for A10a.**
1. Minute: the owner's observations (step 1 question 2) for first half, stoppage time, half time and extra time; until then A10a can return the minute only as "unknown" outside the second half, or the owner accepts a rule. How is the shown minute rounded (the hint cross-check gave a difference of 1 to 2 minutes)?
2. `AS`/`AZ`: may A10a ignore them (the score is in `AG`/`AH`), or is a winner flag needed?
3. Status table: which internal state for each seen `AC` (and for the unseen ones: fail safe to "unknown"?). Does `AB=3` with `AC=4` (postponed) map to a postponed state, not finished?
4. After extra time or penalties (`AC` 10, 11): is the score `AG`/`AH` or `AT`/`AU`? No sample of our leagues shows it.
5. Home and away: confirm `AE` home and `AF` away for another match with a known result.
6. Please add the `_notes.md` entries for the 2026-12-13 samples (URL, method, headers), and say how the four hash-pinning tests should be updated.

## A10a step 1: status table, scores, minute, kickoff

**Changed (build 37).** New: `src/fanfeed/sources/flashscore/live_status_mapping.py`, `live_scores.py`, `live_kickoff.py`; `tests/unit/day_feed_raw_helpers.py` (plain-text sample reader for the tests, no use of the A10 reader), `test_flashscore_live_status_mapping.py` (45 tests), `test_flashscore_live_scores.py` (43), `test_flashscore_live_kickoff.py` (31). This file. No other file, no earlier test touched, no `pyproject.toml`, no dependency, no sample added or changed, no change to A02 to A10 behavior. No code reads or builds a record (that is step 2).

**THE MINUTE PART IS STOPPED (no code, no test).** The A10 sections of this file say that the way the minute is obtained could NOT be established: there is no minute field; `AO` plus a rule is only SUPPORTED for the second half (`45:00 + (capture time - AO)`, 74:42 against a commentary clock of 74:35; the external hints differ by 1 to 2 minutes); first half, half time, extra time, break and stoppage display are open; "No formula may be coded from this yet"; the owner's observations asked for in A10 step 1 are not in this task. So nothing was coded or guessed; no `Minute` result type was made. Question for the owner in the report.

What the samples show per state (observed in samples: live tab feed `L`, captured 2026-12-13 15:38:24 UTC = 1797176304; "since AO" = capture time minus `AO`, computed by me with a plain script; no screen minute exists for any of these):

| state | `AC` | entries in L | `AO` present | minutes since `AO` (min to max) | what this does NOT show |
|---|---|---|---|---|---|
| first half | 12 | 91 | 91 of 91 | 4.1 to 49.9 | the minute shown on screen; whether the first-half minute is `since AO`, or `since AO + 0`; stoppage display (49.9 shows a half runs past 45 minutes of clock, nothing says how that is shown) |
| half time | 38 | 7 | 7 of 7 | 6.8 to 20.3 | any minute at all (not even whether the site shows "HT" instead) |
| second half | 13 | 56 | 56 of 56 | 3.6 to 61.9 | rounding; stoppage display; why 61.9 minutes after the start of a second half is still `AC=13` (a delayed update? UNVERIFIED) |
| extra time | 6 | 1 | 1 of 1 | 33.9 | the offsets of extra time (no sample says how long a period lasts or where it starts) |
| break time | 46 | 1 | 1 of 1 | 6.5 | everything |
| not started | 1 | 267 | 9 of 267 | n/a | `AO` exists for 9 of them: meaning UNVERIFIED |
| finished | 3 | 497 | 419 of 497 | n/a | after full time there is no running minute in the feed (no field) |

Not observed at all: any minute value (field) of any state, in or after stoppage time, after an interruption. The A06b record rule stays: `minute` is None when the source gives none; a minute is never invented.

**Status table** (`LIVE_STATUS_TABLE`, key = detailed status code `AC` as text; typed immutable rows `LiveStatusRow(code, name, status)`; lookup `map_live_status(raw_code)`, result = the A07 `MappedStatus(status, raw_status)`, raw code kept next to the mapped status). Counts: every `AC` value of the two feeds found with a regular expression over the raw text (`¬AC÷<value>`), NOT with the reader; both feeds sum to 953 and equal the A10 table. Names come from the saved match pages (UNVERIFIED for every row except the Arsenal match, see A10); meanings for us are inferred from names and class `AB`: UNVERIFIED.

| `AC` | name (match page) | maps to | L | F | sample evidence (match id in L) |
|---|---|---|---|---|---|
| 1 | (blank) | NOT_STARTED, taken from the A07 `FIXTURE_STATUS_TABLE` (same code, same meaning: reuse, no second table) | 267 | 7 | `pfreXNmm` Coventry v Aston Villa, `AB` 1, no score |
| 12 | 1st Half | LIVE | 91 | 0 | `SOQJJNe2` Dep. A Coruna v Ath Bilbao, `AB` 2 |
| 38 | Half Time | HALF_TIME | 7 | 0 | `fwJAMbbq` Sabah FC v Safa Baku, `AB` 2 (not our leagues) |
| 13 | 2nd Half | LIVE | 56 | 5 | `Op5wFtYI` Arsenal v Bournemouth, `AB` 2 |
| 6 | Extra Time | LIVE | 1 | 0 | `GMpEEoJj`, `AB` 2 (not our leagues); in F the same id is `AC` 10 |
| 3 | Finished | FINISHED | 497 | 897 | `juRdztr4` CR Belouizdad v Red Arrows, `AB` 3 |
| 10 | After Extra Time | FINISHED | 3 | 10 | `4p2DefR6`, `AB` 3 (not our leagues) |
| 11 | After Penalties | FINISHED | 8 | 10 | `zwUtdXmo`, `AB` 3 (not our leagues) |
| 4 | Postponed | POSTPONED | 21 | 23 | `W0ZYZAwh` Jablonec v Bohemians, `AB` 3, no score |
| 37 | Abandoned | ABANDONED | 1 | 1 | `tKzK1KJ0` Odishi 1919 v Gonio, `AB` 3, score 0-0 |
| 46 | Break Time | NOT MAPPED (seen, `SEEN_BUT_UNMAPPED_LIVE_CODES`) | 1 | 0 | `zy9l3Cw8`, `AB` 2; in F the same id is `AC` 11. No `MatchStatus` member fits and a guess is refused |

Extra Time (6) is mapped to LIVE from its name and class 2 (one entry): a weak row, UNVERIFIED. `AB=3` is NOT "played": postponed (4) and abandoned (37) also have class 3; the key is `AC`. Check made by the tests over all 1,906 entries: class 1 maps only to NOT_STARTED, class 2 only to LIVE, HALF_TIME or unmapped, class 3 only to FINISHED, POSTPONED or ABANDONED.

**States no sample shows.** (a) No feed holds a value of: 2 Live, 5 Cancelled, 7 Penalties (shoot-out running), 9 Walkover, 36 Interrupted, 42 Awaiting updates, 43 Delayed, 45 To finish, 54 Awarded (`UNOBSERVED_LIVE_CODES`; they get no row, so `MatchStatus.CANCELLED` has none either; a test checks they occur in neither feed). (b) Of the states the task lists: interrupted and cancelled are in no sample; half time, extra time, penalties (after), postponed and abandoned exist only in OTHER leagues; for our two leagues (EPL 5, La Liga 4 per feed) only 1, 12, 13 and 3 occur.

**Unknown status in the record.** `LiveStateRecord.status` is a required `MatchStatus` and the enum has no "unknown" member, so the record CANNOT say "unknown" (same finding as A07a and A17a). `map_live_status` returns `status=None` and keeps the raw code (not kept when it is None, empty or spaces, because `raw_status` cannot be empty). It never raises and never guesses. What step 2 does with `None` (skip the entry with a counted reason, or ask for a new enum member) is for the owner: see the questions.

**Scores** (`goals_from_raw_scores(raw_home, raw_away, position) -> Goals(home, away)`). Input = `AG` (home), `AH` (away) as the reader gives them. Evidence (observed in samples, plain-text count over both feeds): the values seen are 0 to 14, all plain digits, no sign, space or leading zero; `AG` and `AH` are always together: absent in 267 + 21 (L) and 7 + 23 (F) entries (the not started and the postponed ones), present in all others. Rules: both None gives `Goals(None, None)` (no invented 0: the record keeps an absent score absent); finished keeps its final score; one None and one text, text that is not `0` or digits without a leading zero (sign, space, point, comma, other digits, empty), a value that is not text, a digit string too long to convert: raises `SourceFormatError` through `changed_format`, naming the side and the position, never the value; a negative number has its own wording. The strict "no leading zero" form is an ASSUMPTION (no sample shows one). A finished match has no minute (nothing to return; the minute part is stopped).

Period and extra-time scores in the samples (observed in samples; only the totals the record asks for are read): `BC`/`BD` are second-half goals (Arsenal: `AG/AH` 4-1, `BC/BD` 3-0; first half 1-1 per the summary feed); `AT`/`AU` equal `AG`/`AH` in every entry except the entries with `AC` 6, 10 or 11, where they differ in ALL of them (12 of 12 in L, 20 of 20 in F; counted by a plain script). Examples: `4EJ3kWOp` (`AC` 11) `AG/AH` 1-1, `AT/AU` 0-1; `zy9l3Cw8` is `AC` 46 with `AG/AH` 0-1, `AT/AU` 0-1 in L and `AC` 11 with `AG/AH` 0-2, `AT/AU` 0-1 in F. What `AG/AH` and `AT/AU` mean after extra time or penalties (total with or without extra time or the shoot-out) is UNVERIFIED: the samples do not agree with one simple reading. This build passes `AG/AH` through as the day feed's current or final score (the A10 reading) and does NOT decide it for `AC` 10 and 11: question 3 below.

**Kickoff** (`day_feed_kickoff_to_utc(raw_kickoff, position)`). The day feed `AD` is Unix seconds, exactly 10 digits, UTC (observed in samples: all 953 values of both feeds; the same match has the same value in the fixtures feed and in both day feeds, and the A10 study ties `Op5wFtYI` across files). This is the same conversion as the A07 `kickoff_to_utc`, so it is IMPORTED (a test checks it is the same object and gives equal results), not copied. The wrapper only changes the error: it raises `SourceFormatError` through `changed_format`, names the position and the short reason word (`missing`, `empty`, `wrong_type`, `negative`, `not_10_digits`, `out_of_range`), and does not chain the A07 error (whose message shows the value). Hand-worked real values (`date -u -d @...`): 1797170400 = 2026-12-13 14:00:00 (Arsenal v Bournemouth), 1797179400 = 16:30:00 (Coventry v Aston Villa, as the A10 study says), 1797174900 = 15:15:00 (Dep. A Coruna), 1797102000 = 2026-12-12 19:00:00 (CR Belouizdad); all 953 values of both feeds convert, window 2026-12-12 18:00 to 2026-12-13 19:45 UTC as A10 documented. Made-up: midnight, the UK clock changes (2026-10-25, 2027-03-28) and the US ones (2027-03-14, 2027-11-07): the source is UTC, so nothing moves. **The A06b `LiveStateRecord` has NO kickoff field** (fields: source, fetched_at, match_id, status, raw_status, minute, added_time, home_score, away_score), so the record is NOT extended and this function exists only for the cross-check of step 3. (`FixtureRecord` has `kickoff`; a live record with room for it would be an owner decision.)

**Tests.** 119 new, all offline (a test patches `socket.socket` to fail). Real values are copied from the samples and each is looked up again in the sample by plain string methods; made-up values are labeled; every distinct `AC` value of the two feeds must be in the table or in the unmapped list (a new value fails the test); the two day feeds are hash-checked in each file.

**Samples unchanged.** SHA-256 of every file in `tests/fixtures/flashscore/` (40 files, including `_notes.md` and `.gitkeep`) before and after: identical (`diff` empty). The list (before = after):
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  _notes.md
083c6868a922094517e8d0c24da0117b7b29071002845b971940f749746b5bf3  fixtures_finished_20261213-205659.html
ae964a0f32b593d2e155a20b7f9371363bf2af2124822ace6dba88ce0d7dbfb7  fixtures_finished_20261213-205701.txt
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  lineups_finished_20261207-105333.json
0e65ef7dd91a115e774c06e8cdb430ee7d121413df018c6a23d24d363805dd2a  live_list_live_20261213-153822.html
9dd77c704ab913eaa224402cbebec1163631c9a6141b38f12121d35fee916140  live_list_live_20261213-153824.txt
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  match_detail_live_20261129-164557.txt
031ff6b8863e8f2695f74e470d2790f7b5aef637e0ac2b3c5c073cb9cf5e028a  match_detail_live_20261213-153220.txt
0786ffad36ac5ff8fe8832ef63318da8e53c3566c28f7c22a203579f73e197b9  match_detail_live_20261213-153224.txt
1fe471cf3d2dcd22c2adc22f32e6040618cb0edfbe172d09aa97acd7db85bb3c  match_detail_live_20261213-153229.html
d156b535fb9ce57800fbbeb00e0020c7815387a66199c69b91dfa9f807d24ebf  match_detail_live_20261213-153230.txt
0f42968f53a047897062c7030b2e2368ed1716a71b363367c2bce6d672194dd9  match_detail_live_20261213-153231.txt
fd2e5c24b5b828ef66ff2be2ec62ce192f172ff768283d1b3a820c71dbfcd7a1  match_detail_live_20261213-153323-2.txt
585a685a312aa94217303f9772f2f86bc61ee70d486ea789335ff70aaab9eaee  match_detail_live_20261213-153323.txt
f8123bc21f90442010d89c34d6c6e45cf48526b77c9c8da7a4b55328d1f2b9c6  match_detail_live_20261213-153409.txt
```

**Real output of checks** (Linux, Python 3.13 via uv, final run after the last code change; internet reached only PyPI, never the sites):
```
== uv sync --locked
Resolved 39 packages in 1ms
Checked 37 packages in 0.25ms
== ruff check
All checks passed!
== ruff format --check
377 files already formatted
== mypy
Success: no issues found in 359 source files
== pytest
5613 passed, 91 skipped, 39 errors
== samples check
No rule violations. Missing items are only a report, not an error.
```
The 39 pytest errors are the KNOWN `HANDMADE_small.har` errors only (`FileNotFoundError: tests/fixtures/tool_tests/HANDMADE_small.har`; the zip leaves `*.har` out). Not new: all 39 show that one message. The 91 skips are the same as in build 36 (integration tests without `TEST_DATABASE_URL`, two smoke tests without their switch, the 2 notes-based URL tests). The service started and `/health` answered 200.

**NOT verified.** Anything live; the minute (all of it, see above); that the names of the codes belong to the codes (only Arsenal `AC` 13 is tied to a page); the meaning of `Extra Time` (6) as LIVE; `AG/AH` after extra time and penalties; `AO` on not started entries; whether `AE` is home for every league; Windows run; every state in "States no sample shows".

**Decisions and assumptions.** Key = `AC`, not `AB`. Row `1` reuses the A07 status (import) and the A07 `MappedStatus` type. `46` is left unmapped on purpose. Unknown = `status=None` (no enum member invented). Scores: strict digit form, one-sided absence refused. Kickoff: A07 conversion reused, wrapper only for the error. No minute code. No raw `AB`/`AC` pair key (kept simple: `AC` alone is 1 to 1 with the observed names). The new modules hold no feed key name (`AA`, `AD`...), so the two earlier key guard tests needed no change.

**Open problems.** Minute rule (see questions). `_notes.md` still has no entry for the 2026-12-13 samples. The 39 `.har` errors are the zip rule.

**Questions for step 2 (`parse_live_states`).** (1) Minute: please send the observations asked for in A10 step 1 (day feed saved in first half, second half, stoppage time, extra time; the minute on screen and the exact clock time of each), or accept a rule: until then step 2 can build records with `minute=None` for every state, or only for the second half under the "supported" rule? (2) Unknown or unmapped status (including `46`): skip the entry with a counted warning, or add a `MatchStatus` member? (3) For `AC` 10 and 11, should the record score be `AG/AH` or `AT/AU`? (4) May records for `AC` 4 (postponed) be built with no score, as the feed gives none?

## A10a step 2: parse_live_states and real-sample checks

**Changed (build 37).** New: `src/fanfeed/sources/flashscore/live_state_parser.py` (`parse_live_states`, `FlashscoreLiveStateError`), `tests/unit/test_flashscore_live_state_parser.py` (83 cases: 79 run, 4 skip). Edited: this file and ONE assertion in the earlier test `tests/unit/test_flashscore_fields.py` (see Decisions). No step 1 module, no other source file, no other doc, no sample, no `pyproject.toml`, no dependency changed.

**The function.** `parse_live_states(raw, league_keys=("premier-league", "la-liga"), config=FLASHSCORE_FIXTURES_CONFIG) -> ParseResult[LiveStateRecord]`. Pure. It uses `read_raw_day_feed`, `select_matches_for_league`, `map_live_status` and `goals_from_raw_scores`. It does not use the kickoff function (the record has no kickoff field) and there is no minute function (step 1 stopped it).

**THE MINUTE IS NOT BUILT.** `minute` and `added_time` are None in EVERY record, live matches included. `AO` is not read. So two things the step 2 task listed could NOT be done: "every live match has a minute" (the tests assert None instead) and "an unreadable minute for a live match raises" (nothing reads a minute, so there is nothing to be unreadable; a test shows that a missing or garbage `AO` changes nothing).

**Field mapping** (sample evidence: the hand-checked table below).

| record field | from | rule |
|---|---|---|
| `match_id` | `AA` | exact text; blank or padded raises (the model would trim it) |
| `status`, `raw_status` | `AC` through the step 1 table | not in the table raises |
| `home_score`, `away_score` | `AG`, `AH` through the step 1 function | none for not started; required for live, half time, finished; other states keep what the feed gives |
| `minute`, `added_time` | nothing | always None |
| `source`, `fetched_at` | the raw response | never the clock |

**Unknown status.** `LiveStateRecord.status` is a required `MatchStatus` with no "unknown" member, so the record cannot express it. A match of an asked league with an unknown, missing or unmapped code (including `46`) raises `FlashscoreLiveStateError` (position, step `status`), as the fixtures parser does. ONE such match fails the whole feed, both leagues. Other leagues are skipped before their status is read.

**Skipped counts.** Live tab feed: 9 records, 944 skipped. Finished tab feed: 9 records, 944 skipped. 9 + 944 = 953 = the reader's match count = an independent `~AA` count. Per league in each feed: Premier League 5, La Liga 4, counted by cutting the raw text at `~ZA÷` and matching `ZE` and `ZC`. The reader's 3 non-match markers are not counted in `skipped`. No warnings in either feed.

**Hand-checked records.** Read from the raw text with `split("~")`, not from the parser. rec = index of the piece in that split, pos = index among match entries. L = `live_list_live_20261213-153824.txt`, F = `fixtures_finished_20261213-205701.txt`. Minute and added time: None in all (no rule).

| file, rec, pos | match | id | `AC` -> status | score |
|---|---|---|---|---|
| L 187, 134 | Arsenal v Bournemouth | `Op5wFtYI` | 13 live | 4-1 |
| L 188, 135 | Brighton v Everton | `lOdPxpQP` | 13 live | 2-1 |
| L 189, 136 | Sunderland v Nottingham | `jHSjtJWH` | 13 live | 2-2 |
| L 190, 137 | Coventry v Aston Villa | `pfreXNmm` | 1 not started | none |
| L 853, 662 | Betis v Racing Santander (La Liga) | `fBSBLqRk` | 3 finished | 1-1 |
| L 855, 664 | Dep. A Coruna v Ath Bilbao (La Liga) | `SOQJJNe2` | 12 live | 0-1 |
| L 856, 665 | Real Sociedad v Getafe (La Liga) | `nVrqvDbE` | 1 not started | none |
| F 190, 137 | Coventry v Aston Villa | `pfreXNmm` | 3 finished | 0-6 |
| F 191, 138 | Crystal Palace v Manchester Utd | `hKo3V1Ia` | 3 finished | 2-1 |
| F 856, 665 | Real Sociedad v Getafe | `nVrqvDbE` | 3 finished | 2-0 |
| L and F 2, 0 (first of feed) | CR Belouizdad v Red Arrows | `juRdztr4` | 3 finished | 4-0 |
| L and F 1205, 952 (last of feed) | Green Buffaloes v Mutondo Stars | `noXOS5yK` | 3 finished | 2-1 |

The last two are not our leagues: they are read through a test-only configuration that selects the first and last sections. Liverpool v Leeds, Fulham v Brentford and Ipswich v Newcastle are in NEITHER feed (only women's or U21 sides carry those names), so they could not be hand-checked. F is not a feed of 2026-12-12 as the task text says: it was captured 2026-12-13 20:57 UTC and holds the same 953 ids as L.

**External hints** (not from the samples).

| hint | record | result |
|---|---|---|
| Arsenal 4-1, about 79' | 4-1, minute None | score equal; minute NOT checked |
| Brighton 2-1, about 78' | 2-1, minute None | score equal; minute NOT checked |
| Sunderland 2-2, about 77' | 2-2, minute None | score equal; minute NOT checked |
| Fulham 0-2 Brentford | not in either feed | NOT checked (test skips) |
| Ipswich 0-3 Newcastle | not in either feed | NOT checked (test skips) |
| Liverpool 0-0 Leeds | not in either feed | NOT checked (test skips) |

**Time and memory** (Linux container, Python 3.13.14, body already in memory, best of 5 and `tracemalloc`): largest feed `live_list_live` (600,120 bytes) 14.2 ms, peak 1.80 MB, about 0.01 MB kept; `fixtures_finished` (517,817 bytes) 14.3 ms, peak 1.55 MB. Not measured on the 512 MB host.

**Real output of checks** (this container; internet reached the package registry only, never the live sites):
```
uv sync --locked            Resolved 39 packages / Checked 37 packages
uv run ruff check .         All checks passed!
uv run ruff format --check .  379 files already formatted
uv run mypy .               Success: no issues found in 361 source files
uv run pytest               5692 passed, 95 skipped, 39 errors   (exit 1)
samples check               No rule violations.
GET /health                 HTTP 200, status ok, database not_configured
```
The 39 errors are all `FileNotFoundError` for `tests/fixtures/tool_tests/HANDMADE_small.har` (known: the zip leaves `*.har` out). Because pytest exits 1 here, the chained rule 4 line stops there; `samples check` was run on its own. The 95 skips are the 91 of step 1 plus 4 new ones (the minute hint and the three finals). `uv run ruff format .` was run after every code change.

**Samples unchanged.** SHA-256 of all 282 files under `tests/fixtures/` before and after: identical. `tests/fixtures/flashscore/` (40 files), before = after:
```
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  _notes.md
083c6868a922094517e8d0c24da0117b7b29071002845b971940f749746b5bf3  fixtures_finished_20261213-205659.html
ae964a0f32b593d2e155a20b7f9371363bf2af2124822ace6dba88ce0d7dbfb7  fixtures_finished_20261213-205701.txt
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  lineups_finished_20261207-105333.json
0e65ef7dd91a115e774c06e8cdb430ee7d121413df018c6a23d24d363805dd2a  live_list_live_20261213-153822.html
9dd77c704ab913eaa224402cbebec1163631c9a6141b38f12121d35fee916140  live_list_live_20261213-153824.txt
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  match_detail_live_20261129-164557.txt
031ff6b8863e8f2695f74e470d2790f7b5aef637e0ac2b3c5c073cb9cf5e028a  match_detail_live_20261213-153220.txt
0786ffad36ac5ff8fe8832ef63318da8e53c3566c28f7c22a203579f73e197b9  match_detail_live_20261213-153224.txt
1fe471cf3d2dcd22c2adc22f32e6040618cb0edfbe172d09aa97acd7db85bb3c  match_detail_live_20261213-153229.html
d156b535fb9ce57800fbbeb00e0020c7815387a66199c69b91dfa9f807d24ebf  match_detail_live_20261213-153230.txt
0f42968f53a047897062c7030b2e2368ed1716a71b363367c2bce6d672194dd9  match_detail_live_20261213-153231.txt
fd2e5c24b5b828ef66ff2be2ec62ce192f172ff768283d1b3a820c71dbfcd7a1  match_detail_live_20261213-153323-2.txt
585a685a312aa94217303f9772f2f86bc61ee70d486ea789335ff70aaab9eaee  match_detail_live_20261213-153323.txt
f8123bc21f90442010d89c34d6c6e45cf48526b77c9c8da7a4b55328d1f2b9c6  match_detail_live_20261213-153409.txt
```

**NOT verified.** Anything live; the Windows run; the minute in any state; the three finals; half time, postponed, abandoned, extra time or penalty matches of our two leagues (made-up input only); what `AG`/`AH` hold after extra time or penalties; the step 1 status meanings.

**Decisions and assumptions.**
- The earlier guard `test_nothing_else_in_src_reads_these_raw_fields_or_keys` forbade any module reading `.aa`. The parser must read the match id, so the assertion now allows exactly (`live_state_parser.py`, `aa`) and nothing else. This changes an earlier test: owner please confirm.
- A not-started match that carries a score: the score is left out and a warning is added (no sample shows this). Raising would fail the whole feed.
- `skipped` counts only matches of other sections, so records + skipped = matches.
- HTTP 204 gives an empty result (A06b live state); any other body that is not a feed raises, including an empty one, as the 365Scores live parser does.
- An empty list of league keys raises `ValueError`; a repeated key gives no repeated record.

**Open problems.** (1) Minute rule. (2) For A10b: a section header that lost `ZE`/`ZC` makes our matches count as "skipped"; a match record that lost its leading `AA` is only a skipped marker to the reader; duplicates are not removed. (3) The finals of 2026-12-12 need a feed that holds that day. (4) `_notes.md` still has no entry for the 2026-12-13 samples.

## A10a step 3: cross-checks and summary

**Changed.** New: `tests/unit/test_flashscore_live_state_crosschecks.py` (11 cases). Edited: `docs/07_ROADMAP_AND_BUILD_PLAN.md` (A10a row only: "UTC times" is now "UTC kickoff; minute NOT built") and this file (two new sections, owner steps). "Sample needs" table: no change needed. A10b row: no change needed. No `src/` change (no bug found), no dependency, no sample change.

**Kickoff cross-check.** 9 matches (Premier League 5, La Liga 4), each against both day feeds (18 comparisons). Match ids equal, kickoff UTC equal to the A07 record, 0 disagreements. League pages captured 2026-11-29 and 11-30.

**Invariants.** Our leagues and every other section (test-only configuration): records validate, UTC `fetched_at`, mapped status, no score for not started, score for live, half time and finished, scores not negative, ids non-empty and unique, `minute` and `added_time` None. One section of the live tab is expected to raise (Break Time, `46`). **"Every live match has a minute" does NOT hold and no minute bound exists: no minute is built, so there is no largest minute.**

**Status coverage.** Every `AC` value is in the table or unmapped (`46`). In no sample: cancelled (5), penalties running (7), interrupted (36). Our two leagues show only 1, 3, 12, 13; half time, extra time, after penalties, postponed and abandoned occur only in other leagues.

**Same-game agreement.** Both feeds hold the same 953 ids (captured 2026-12-13 15:38 and 20:57; the finished tab is not a 12-12 feed). Kickoffs all equal. Class 3 entries keep their status; live entries stay live or finish. Two scores went DOWN, neither in our leagues: `xGahHGCc` 1-0 -> 0-0 (both finished), `OIvFqSEr` 2-3 -> 1-4 (live, then finished). Cause UNVERIFIED (a correction is likely); A10b and A11 must expect it.

**Time and memory** (Linux, Python 3.13.14, bodies in memory): both feeds 25.7 ms, traced peak 1.80 MB. Largest feed `live_list_live` 600,120 bytes. Test limits: 10 s and 64 MB. Not measured on the host.

**Sample coverage**

| sample | read | records | skipped | reason if not read |
|---|---|---|---|---|
| `fixtures_finished_20261213-205701.txt` | yes | 9 | 944 | |
| `live_list_live_20261213-153824.txt` | yes | 9 | 944 | |
| `.gitkeep` | no | | | empty placeholder |
| `_notes.md` | no | | | notes |
| `fixtures_finished_20261213-205659.html` | no | | | web page of a day feed capture, not a feed |
| `fixtures_na_20261129-091451.html` | no | | | league page (A07 parser) |
| `fixtures_na_20261129-091452.json` | no | | | league page paging data |
| `fixtures_na_20261130-202219.html` | no | | | league page (A07 parser) |
| `fixtures_na_20261130-202221.json` | no | | | league page paging data |
| `lineups_finished_20261207-105333.json` | no | | | lineups |
| `live_list_live_20261213-153822.html` | no | | | web page of the live tab, not a feed |
| `match_detail_finished_20261207-105303.html` | no | | | match detail page |
| `match_detail_finished_20261207-105305.json` | no | | | match detail data |
| `match_detail_finished_20261207-105306-2.json` | no | | | match detail data |
| `match_detail_finished_20261207-105306-3.json` | no | | | match detail data |
| `match_detail_finished_20261207-105306.json` | no | | | match detail data |
| `match_detail_finished_20261207-105333.json` | no | | | match detail data |
| `match_detail_finished_20261207-105335-2.json` | no | | | match detail data |
| `match_detail_finished_20261207-105335.json` | no | | | match detail data |
| `match_detail_finished_20261207-105337-2.json` | no | | | match detail data |
| `match_detail_finished_20261207-105337.json` | no | | | match detail data |
| `match_detail_finished_20261207-105339.json` | no | | | match detail data |
| `match_detail_live_20261129-164504.json` | no | | | match detail data |
| `match_detail_live_20261129-164505-2.json` | no | | | match detail data |
| `match_detail_live_20261129-164505-3.json` | no | | | match detail data |
| `match_detail_live_20261129-164505.json` | no | | | match detail data |
| `match_detail_live_20261129-164508.json` | no | | | match detail data |
| `match_detail_live_20261129-164509-2.json` | no | | | match detail data |
| `match_detail_live_20261129-164509.json` | no | | | match detail data |
| `match_detail_live_20261129-164515.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261129-164521.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261129-164557.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261213-153220.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261213-153224.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261213-153229.html` | no | | | match detail page |
| `match_detail_live_20261213-153230.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261213-153231.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261213-153323-2.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261213-153323.txt` | no | | | match detail, commentary or polling data |
| `match_detail_live_20261213-153409.txt` | no | | | match detail, commentary or polling data |

**Real output of checks**
```
uv sync --locked            Resolved 39 / Checked 37 packages
ruff check                  All checks passed!
ruff format --check         380 files already formatted
mypy                        Success: no issues found in 362 source files
pytest                      5703 passed, 95 skipped, 39 errors (exit 1)
samples check               No rule violations (run separately)
GET /health                 200, status ok, database not_configured
```
The 39 errors are the known missing `HANDMADE_small.har`.

**Samples unchanged.** SHA-256 lists of `tests/fixtures/flashscore/`, identical (`diff` empty).

Before:
```
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  _notes.md
083c6868a922094517e8d0c24da0117b7b29071002845b971940f749746b5bf3  fixtures_finished_20261213-205659.html
ae964a0f32b593d2e155a20b7f9371363bf2af2124822ace6dba88ce0d7dbfb7  fixtures_finished_20261213-205701.txt
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  lineups_finished_20261207-105333.json
0e65ef7dd91a115e774c06e8cdb430ee7d121413df018c6a23d24d363805dd2a  live_list_live_20261213-153822.html
9dd77c704ab913eaa224402cbebec1163631c9a6141b38f12121d35fee916140  live_list_live_20261213-153824.txt
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  match_detail_live_20261129-164557.txt
031ff6b8863e8f2695f74e470d2790f7b5aef637e0ac2b3c5c073cb9cf5e028a  match_detail_live_20261213-153220.txt
0786ffad36ac5ff8fe8832ef63318da8e53c3566c28f7c22a203579f73e197b9  match_detail_live_20261213-153224.txt
1fe471cf3d2dcd22c2adc22f32e6040618cb0edfbe172d09aa97acd7db85bb3c  match_detail_live_20261213-153229.html
d156b535fb9ce57800fbbeb00e0020c7815387a66199c69b91dfa9f807d24ebf  match_detail_live_20261213-153230.txt
0f42968f53a047897062c7030b2e2368ed1716a71b363367c2bce6d672194dd9  match_detail_live_20261213-153231.txt
fd2e5c24b5b828ef66ff2be2ec62ce192f172ff768283d1b3a820c71dbfcd7a1  match_detail_live_20261213-153323-2.txt
585a685a312aa94217303f9772f2f86bc61ee70d486ea789335ff70aaab9eaee  match_detail_live_20261213-153323.txt
f8123bc21f90442010d89c34d6c6e45cf48526b77c9c8da7a4b55328d1f2b9c6  match_detail_live_20261213-153409.txt
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
```
After:
```
18e8744b8ddc1c952db7fa940523f3c09aaae2ffbf405b901726090751e9a992  _notes.md
083c6868a922094517e8d0c24da0117b7b29071002845b971940f749746b5bf3  fixtures_finished_20261213-205659.html
ae964a0f32b593d2e155a20b7f9371363bf2af2124822ace6dba88ce0d7dbfb7  fixtures_finished_20261213-205701.txt
4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076  fixtures_na_20261129-091451.html
08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae  fixtures_na_20261129-091452.json
a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74  fixtures_na_20261130-202219.html
c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0  fixtures_na_20261130-202221.json
86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850  lineups_finished_20261207-105333.json
0e65ef7dd91a115e774c06e8cdb430ee7d121413df018c6a23d24d363805dd2a  live_list_live_20261213-153822.html
9dd77c704ab913eaa224402cbebec1163631c9a6141b38f12121d35fee916140  live_list_live_20261213-153824.txt
f374656c534a7c1b4b37aee8a2973462e575d00fb2aac32ffac242e833123a2e  match_detail_finished_20261207-105303.html
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105305.json
d7152e96e932e2c0db47e1f51b8c77d3d9f662df26998cd3a7c190b7f1f16adb  match_detail_finished_20261207-105306-2.json
59611b3b070fe454c506f942b33e8e720344e15f7d3e32200c3c9755f349d8d7  match_detail_finished_20261207-105306-3.json
50e88c3e65d5dde508ab3e6cdf733ada3ec9dc910436abc43617d9a242fdfc61  match_detail_finished_20261207-105306.json
0ea6b588371de167c5793c527abf7cfaa1ae28eb607faea383c2d9c6d106d57e  match_detail_finished_20261207-105333.json
6404dc673b1373a73b7a02c13fe6b9d71ad5babacb78803975f5e604b2aa0a89  match_detail_finished_20261207-105335-2.json
13f24f148988aed5e55fc6e01c68b3db5a3e762d151e16ddb26b5e9ab3bb6af8  match_detail_finished_20261207-105335.json
394f50c6d93556d9cd5a5e726710813791f9f4d13daa9524eb030ee85b2a65ab  match_detail_finished_20261207-105337-2.json
3c6ae51af6dfbdb9f018802a822d840eeae648e08ba00e47b32450b5eae96341  match_detail_finished_20261207-105337.json
4abcd0300816a136f109d98e6d15bd18312836e7579582a69c54d9689d1da41b  match_detail_finished_20261207-105339.json
f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11  match_detail_live_20261129-164504.json
fd77c059a25ed3e78a76c41cf75c5fa288a8929ce43190d0428864d28e98e50c  match_detail_live_20261129-164505-2.json
a6997f65de373c2caf092ebf1ff6d807ae8c8434a41622ba9e8b6613b10ee3c8  match_detail_live_20261129-164505-3.json
144c34cdb08816cd88a253b635f069572b042c849859759b0cd139bb8156c437  match_detail_live_20261129-164505.json
3fb06197c853fa2cb4f255a6330fbf8d4c6970b6d31f1efa4c5fd3adbc3f21bf  match_detail_live_20261129-164508.json
f7b7ea49461d0e2bc513eccba55c1f7aac62c0c78b70f5db4d1b96dc5fa550c7  match_detail_live_20261129-164509-2.json
4a6e55b34535707bbafe394b060b5a8ab0d6046db954e79345a48ab0a082aa5f  match_detail_live_20261129-164509.json
7a631bd9d8cccb1950d0e9ea1ccd2b77e42f024871f86df35c6d908633c90778  match_detail_live_20261129-164515.txt
93a18b909ba21b0dc12d1e7c266df1b65cf3cae947fef1f390ab07bfb746e840  match_detail_live_20261129-164521.txt
7fb126af690c66d75983ac6161e6198ec9fa95f15e0ded9709f05423b6cd9147  match_detail_live_20261129-164557.txt
031ff6b8863e8f2695f74e470d2790f7b5aef637e0ac2b3c5c073cb9cf5e028a  match_detail_live_20261213-153220.txt
0786ffad36ac5ff8fe8832ef63318da8e53c3566c28f7c22a203579f73e197b9  match_detail_live_20261213-153224.txt
1fe471cf3d2dcd22c2adc22f32e6040618cb0edfbe172d09aa97acd7db85bb3c  match_detail_live_20261213-153229.html
d156b535fb9ce57800fbbeb00e0020c7815387a66199c69b91dfa9f807d24ebf  match_detail_live_20261213-153230.txt
0f42968f53a047897062c7030b2e2368ed1716a71b363367c2bce6d672194dd9  match_detail_live_20261213-153231.txt
fd2e5c24b5b828ef66ff2be2ec62ce192f172ff768283d1b3a820c71dbfcd7a1  match_detail_live_20261213-153323-2.txt
585a685a312aa94217303f9772f2f86bc61ee70d486ea789335ff70aaab9eaee  match_detail_live_20261213-153323.txt
f8123bc21f90442010d89c34d6c6e45cf48526b77c9c8da7a4b55328d1f2b9c6  match_detail_live_20261213-153409.txt
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  .gitkeep
```

**NOT verified.** Anything live, the Windows run, the minute, unseen states, scores after extra time or penalties.

**Decisions and assumptions.** A new file in the sample folder fails the coverage test on purpose. Score decreases are listed by id in the test, not hidden. Other sections are parsed only through a test configuration.

**Open problems.** Those of steps 1 and 2 (minute, duplicates, damaged headers) and the score decreases.

## A10a summary

- **Built.** Step 1: status table, scores, UTC kickoff. Step 2: `parse_live_states`. Step 3: cross-checks.
- **Status table.** 1 not started; 12, 13, 6 live; 38 half time; 3, 10, 11 finished; 4 postponed; 37 abandoned; 46 unmapped.
- **Minute.** Not obtained: the feed has no minute field and no rule is established. `minute=None` in every state.
- **Kickoff.** `AD`, Unix seconds, UTC; equals the A07 kickoff for all 9 shared matches.
- **External hints.** Arsenal 4-1, Brighton 2-1, Sunderland 2-2 scores agree; their minutes not checked; the three other hinted matches are in neither feed.
- **Not started** has no score; **finished** keeps `AG/AH`; neither has a minute.
- **Unknown status** in an asked league raises and fails the whole feed.
- **States no sample shows.** 2, 5, 7, 9, 36, 42, 43, 45, 54.
- **Largest minute seen.** None.
- **UNVERIFIED.** Status names and meanings (except Arsenal `AC` 13), extra time as live, `AG/AH` after extra time or penalties, `AO`, home/away reading for every league, everything live.
- **Questions for A10b.** Minute observations or rule; skip or raise on unknown status; `AG/AH` or `AT/AU` for `AC` 10 and 11; confirm the step 2 edit of the earlier guard test.

## A10b step 1: parser hardening and contract kit (build 38)

**Changed.** New `sources/flashscore/live_state_checks.py`; `live_state_parser.py` (calls the checks, duplicate rule, docstring); new `tests/unit/test_flashscore_live_state_hardening.py`; three earlier test files edited (below); this file. No new dependency. The A10a status, score and minute mapping is unchanged. No new result field: A06b `warnings` is enough.

**Parser rules.** See the `parse_live_states` docstring. In short: 204 is empty; an empty 200 body, a content type other than `text/plain` (a missing one is accepted), a first record other than `SA÷1`, a missing end marker, a record that is not a match, header, `SA`, `QA` or `A1` (so a lost `AA` or `ZA` is caught), glued records, or a header without `ZE`/`ZC` raise `SourceFormatError`. A web page is a changed format here; "blocked" is the fetch layer's verdict (D12). Duplicate match id: first kept, warning. Unknown status: raises (A10a). A complete feed without our matches is empty, also sections with no match; no section and no match raises. No sample shows an empty day (UNVERIFIED).

**Bounds (warnings, entry kept).**
- Score above 25 per side: the real feeds hold 0 to 14; same bound as the other parsers.
- Not-started more than 3 hours after kickoff: task rule; a match lasts about two hours.
- Kickoff more than 365 days from `fetched_at`: same as the fixtures parser.
- Home equal to away (ignoring case and outer spaces): warning.
- Missing `AD`: not flagged (the record has no kickoff). Unreadable `AD`: warning.
- **Minute bounds and minute rules: NOT APPLICABLE.** A10a builds no minute (the feed has no minute field), so a live match without a minute is normal and is NOT an error. The task text that says A10a raises for it does not match the code.
- A finished match without a score raises (A10a). A not-started match with a score: score left out, warning (A10a).

**Truncation.** Both real day feeds end `...¬~~A1÷<32 characters>¬~` (A10: the closing record). The body must end `¬~` and the last record must start `A1÷`. All 16 cuts (1 byte, 10, 25, 50, 75, 90, 99%, length minus 1, both feeds) and 2 cuts exactly between records raise. No count guard. A removal of whole records from the middle of a feed cannot be detected.

**Made up, UNVERIFIED as what the site returns:** error object, `{}`, HTML page, other sport (`SA÷2`), a feed with no section, wrong content types.

**Tests edited (owner accepted).**
1. `test_flashscore_live_state_parser.py`: the made-up feed helper now appends an end record, as real feeds have. No assertion changed.
2. `test_flashscore_fields.py`, guard of raw attribute reads: allows exactly `(live_state_checks.py, ae)` and `(live_state_checks.py, af)`, for the "home equal to away" warning, plus the earlier `(live_state_parser.py, aa)`. Nothing else: not `px`/`py`, no other module; the raw keys `AE`/`AF` stay reserved to the two readers.
3. `test_flashscore_kickoff_invariants.py`, guard of the raw kickoff field: allows exactly `(live_state_checks.py, ad)` (besides the earlier `fixtures_parser.py`), only to pass it to `day_feed_kickoff_to_utc` for the two kickoff warnings. `ade` and the raw keys `AD`/`ADE` stay reserved to the two readers.

**Content type (owner decision).** `_notes.md` and the samples hold NO content type for the day feed (no entry for `f_1_0_...` or `f_1_-1_...`). It records `text/plain` only for the other text feeds of the same host (`g_1_*`, `df_lcpo_1_*`). So the rule stays: `text/plain` accepted, a missing header accepted, anything else refused. The accepted types are ONE value, `DAY_FEED_ACCEPTED_CONTENT_TYPES` in `live_status_config.py` (UNVERIFIED); a wrong guess is a one-line fix. Step 3's smoke test prints the real content type (that one value only) for the owner to confirm. A test changes the value and checks that the parser follows it.

**Measurements** (this Linux container, not Render). One parse: live tab (600120 bytes) 16.4 ms CPU, peak 1.72 MiB; finished tab 15.5 ms, 1.48 MiB (memory excludes the body itself). 100 parses of the live tab: 1.63 s. Arithmetic: 0.0163 s / 15 s = 0.11% of one CPU, which is 0.72% of a 0.15 CPU share. Even five times slower would be about 3.5%: acceptable. Render speed is UNVERIFIED.

**Contract kit.** 10 checks (5 rules, 2 day feeds), all passed. The "truncated JSON" sub-case of rule 3 does not apply (text feed); the cut tests cover it.

**Counts.** Cuts 18; missing required field 4, plus 5 other structural damage; duplicates 2; garbage 7; made-up site bodies 10; sanity 9.

**Checks** (Linux): `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy` (364 files) passed. `pytest`: 5762 passed, 95 skipped, 39 errors (the errors are the known missing `HANDMADE_small.har`). `samples check`: no rule violations (run on its own). `/health` 200. Sample checksums equal before and after (40 files).

**NOT verified.** Anything live; the real content type of the day feed (if it is not `text/plain`, every parse will raise); an empty day; other sports; Windows; database tests (skipped); the `&&` chain past `pytest`.

**Open problems.** The minute (next section); Break Time (`46`) in one of our matches would fail the whole feed.

### OPEN QUESTION: the minute (decided: NOT built in A10b)

`parse_live_states` still gives `minute=None` and `added_time=None` for every record, live ones included. Nothing about it changed in A10b.

**What the A10 study established** (section "Flashscore day feed: where the fields sit"):
- The day feed has no minute field.
- `AO` is the start of the current stage (Unix seconds). For Arsenal v Bournemouth it equals the match page's `eventStageStartTime`.
- For the second half only, `45:00 + (capture time - AO)` was tested against the latest commentary clock in three files: computed 74:42, 75:34, 76:20 against 74:35, 74:35, 76:06. This SUPPORTS the rule for the second half; it is not proof.
- Against external hints (about 79', 78', 77') the computed minutes (floor + 1) were 81, 79, 79: 1 to 2 minutes off.

**What it did NOT establish:** the first-half, extra-time and break offsets; how the site rounds to a shown minute; how stoppage time is shown; behaviour after an interruption. The study was STOPPED here pending the owner's observations (questions 2 and 4 of "A10 step 1": save the live day feed in first half, second half, stoppage time and extra time with the minute on screen and the exact clock time).

**What A11 needs:** a decision between (a) a minute rule for Flashscore from those observations, (b) taking the minute from another source (365Scores gives a game clock in its live state parser), or (c) records with no minute for Flashscore live matches. Until then, no consumer may assume a Flashscore live record has a minute.

## A10b step 2: live state adapter and registry entry (build 38)

**Changed.**
- New `src/fanfeed/sources/flashscore/live_state_adapter.py`: `FlashscoreLiveStateAdapter`.
- `default_adapters.py`: `register_default_adapters` registers it for live state only, on the one Flashscore `ResilientFetcher` the registry already holds (no second fetcher). Nothing else registered there changed.
- A10 configuration (needed by this step): `FlashscoreDayFeedConfig` got ONE new field, `accepted_content_types`, with the default `DAY_FEED_ACCEPTED_CONTENT_TYPES` (added in step 1). Every existing field and call is unchanged.
- Step 1 code (needed by this step): `check_day_feed` and `parse_live_states` got an optional last argument `accepted_content_types` (None means the configured default, read at call time). With no argument they behave as in step 1.
- New tests: `test_flashscore_live_state_adapter.py` (41: 40 run, 1 skips) and `test_flashscore_live_state_registration.py` (10).
- Earlier tests with EXPECTED registry contents edited (Flashscore now has live state): `test_flashscore_registration.py` (3 tests), `test_flashscore_events_registration.py` (2), `test_rubiscore_ratings_registration.py` (3), `test_scores365_registration.py` (3, including the live state row of the capability table). Each still checks what it checked; only the list of entries grew. Nothing deleted or weakened.
- Edited: this file. No dependency, ruff setting, sample, other doc or `CLAUDE.md` changed.

**The adapter.** `fetch_live_state(day_offset=0, league_keys=(premier-league, la-liga))`. One request per call, stateless, no I/O of its own. The defaults make it fit the A06b `LiveStateProvider` protocol (`fetch_live_state()` with no arguments). One request returns all matches of both leagues. An unknown league key (`UnknownLeagueError`), an empty list (`ValueError`) and a day offset other than 0 or -1 (`InvalidDayOffsetError`) raise before any fetch. Fetch and parse errors pass through unchanged. No per-match request was built: no live sample proves one that carries status, score and minute (A10, "Option B"); it stays a later option, needing a per-match request saved during a live match.

**The request, and where each part comes from.**
| Part | Value | Source |
|---|---|---|
| URL | `https://global.flashscore.ninja/26/x/feed/f_1_0_5_en-india_1` (offset 0) or `..._f_1_-1_...` (offset -1) | A10 step 2 table: host from the other text feeds in `_notes.md`; the segments from the two day feed URLs of the A10 study. `_notes.md` has NO entry for the day feed samples. |
| Headers | `accept`, `cache-control`, `origin`, `pragma`, `priority`, `referer` | copied in A10 step 2 from the three text feed requests of 2026-11-29 in `_notes.md`; whether the day feed needs them is UNVERIFIED |
| Cookie, authorization | never sent | cleaned by A06; a test checks it |
| Expectation | `text` | the sample kind is a text feed |
| Content type | `text/plain` accepted, none accepted, anything else refused | see below |

The URL test against `_notes.md` SKIPS (no entry for the live tab sample). The study-based test runs instead: it compares the built URL with the A10 step 1 table row for the live tab sample (`.../x/feed/f_1_0_5_en-india_1`, after the host) and names any differing parameter. Result: no parameter differs. The host of the live URL is UNVERIFIED.

**Content type.** No sample or note records the content type of the day feed. `_notes.md` records `text/plain` for the other text feeds of the same host. So the value is `DAY_FEED_ACCEPTED_CONTENT_TYPES = ("text/plain",)` in `live_status_config.py`, UNVERIFIED. The adapter takes it from its configuration object and hands it to the parser (`fetch_and_parse` has no content type argument, so the parser makes the check). A test builds a copy of the configuration with another value and sees the adapter follow it. A one-line fix if the real value differs; step 3's smoke test prints the real one.

**What the capability query answers** (`AdapterRegistry.sources_with`, in `Source` order, unchanged code):
| Capability | Sources |
|---|---|
| Fixtures | Flashscore, 365Scores |
| Live state | Flashscore, 365Scores |
| Match detail | Flashscore, 365Scores |
| Lineups | 365Scores |
| Ratings | Rubiscore |

**Primary and fallback: NOT expressed.** The registry has no notion of a primary or a fallback source, nor do `Settings` or `Source`; the order above is only the order of `Source`. Docs/04 names Flashscore primary and 365Scores fallback. Nothing was invented; see the question in the report (open since A17d step 3).

**End to end (real samples, `ReplayFetcher` with the exact built URL as route).** Day offset 0 is served by `live_list_live_20261213-153824.txt`; offset -1 by `fixtures_finished_20261213-205701.txt`. Both give the same result as `parse_live_states` on the saved sample (9 records each). Live tab: Arsenal, Brighton and Sunderland live; Coventry v Aston Villa not started. Finished tab: all 9 finished (Coventry v Aston Villa 0-6). The task also names Liverpool v Leeds, Fulham v Brentford and Ipswich v Newcastle as finished in that feed: they are in NEITHER real feed (A10 study, A10a), so they are not asserted. One league key returns 5 (Premier League) or 4 (La Liga) records. The registered adapter, taken from the registry, returns the same result as the adapter built directly on the live tab sample.

**The minute: OPEN QUESTION for A11 (not built).** A10 found no minute field in the day feed. `AO` is the start of the current stage; the second-half formula `45:00 + (capture time - AO)` matched the commentary clock within 7 to 14 seconds in three files, and was 1 to 2 minutes off against external hints; the first-half, extra-time and break offsets, rounding and stoppage display are not established. A10a builds no minute, so every record has `minute=None`, live ones included. A11 must decide: a Flashscore minute rule from owner observations, a minute from 365Scores, or no minute for Flashscore live matches. No consumer may assume a Flashscore live record has a minute.

**Real output of checks** (Linux container; no live site was reached):
```
uv sync --locked               ok
uv run ruff check .            All checks passed!
uv run ruff format --check .   385 files already formatted
uv run mypy .                  Success: no issues found in 367 source files
uv run pytest                  5812 passed, 96 skipped, 39 errors
samples check (run by itself)  No rule violations.
/health (local start)          200
```
Before this step: 5762 passed, 95 skipped; 5762 + 50 = 5812 (50 new tests run), 96 = 95 + the notes-based URL test that skips. The 39 errors are the known missing `HANDMADE_small.har` (`test_samples_save` 22, `test_samples_inspect` 8, `test_samples_request_and_check` 8, `test_samples_poll` 1); they stop the single `&&` chain here, so `samples check` was run alone. SHA-256 of all 40 files in `tests/fixtures/flashscore/` (including `_notes.md`) is identical before (taken from `build_38.zip` of step 1) and after (`diff` empty).

**NOT verified.** Anything live; the real URL host, headers and content type of the day feed; stale-value behavior of the site; the real `ResilientFetcher` with the real client (only the replay inner fetcher ran); Windows; the 39 HAR tests; database tests; time and memory on Render.

**Decisions and assumptions.** The adapter takes two configuration objects (the day feed request configuration and the league configuration) with the project defaults. `league_keys` is passed to the parser as a list. The `text` expectation makes the fetch layer call an HTML page a suspected block (D12: no workaround). The accepted content types are part of `FlashscoreDayFeedConfig` so that a copy of the configuration can carry another value.

**Open problems.** No primary or fallback role in the registry. The minute (above). `_notes.md` still has no entry for the day feed samples. Break Time (`46`) in one of our matches would fail the whole feed (A10a).

## Owner steps for next build
One step, in cmd: extract `build_38.zip` over the project folder, run the full check, then push.
```
uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest && uv run python -m fanfeed.tools.samples check && git add -A && git commit -m "A10b step 2, live state adapter and registry entry" && git push
```
