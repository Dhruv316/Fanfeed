# Roadmap and Build Plan

## Method [OWNER]
The project has two parts, built one after the other:
- **Part A: data source and pipeline.** Setup, first deployment, database, scrapers, matching, validation, scheduling, fallback.
- **Part B: API infrastructure.** REST API, access rules, Realtime, load testing, app contract, hand-off.

Part A is A01 to A20 plus the inserted steps A02a, A05a, A06a, A06b, A07a to A07c, A08a, A08b, A09a, A10a, A10b, A12a, A13a, A13b, A13c, A13d, A13e, A14a, A14b, A14c, A14d, A15a, A15b, A15c, A17a, A17b, A17c, A17d, A18, A18a, A18b, A19a, A19b and A19c. Part B is B01 to B20 plus B06a. The count is a plan, not a cap. Inserted steps use letter suffixes and existing IDs never change.

Why two parts and not "all parts growing together": the builder does one kind of work at a time, which keeps quality high. The owner decided this and it replaced the earlier vertical-slice idea.

Rules for the planned prompts:
- Every prompt is one small step at FINAL quality. Small means small in scope, never a degraded or throwaway version. No stubs, no TODO placeholders.
- Part B starts only when Part A is finished and proven.
- The foundation and the first deployment come at the very start of Part A (A01 to A04), so the biggest unknowns are tested before anything else is built: can Render reach Supabase, does the keep-alive work, is Render's small CPU enough.
- Fix prompts (when a build comes back broken or incomplete) are EXTRA. They do not count in the 40. Name them like `A07-fix1`. Each fix gets its own new build number.
- Build numbers (`build_N.zip`) count every build including fixes, so they will go past 40. Prompt IDs (A01 to A20, B01 to B20) are different from build numbers. Account 2 keeps a running table: build number, prompt ID, status.

P0 is the owner saving real samples (06_SAMPLE_COLLECTION_GUIDE.md). It runs in parallel with A01 to A06. The helper tool built in A05 makes P0 small for the owner.

## Part A: Data source and pipeline (A01 to A20 plus A02a, A05a, A06a, A06b, A07a, A07b, A07c, A08a, A08b, A09a, A10a, A10b, A12a, A13a, A13b, A13c, A13d, A13e, A14a, A14b, A14c, A14d, A15a, A15b, A15c, A17a, A17b, A17c, A17d, A18, A18a, A18b, A19a, A19b, A19c)
| ID | Step | Needs | Done when |
|---|---|---|---|
| A01 | Project skeleton and tooling: pyproject, lockfile, ruff, mypy, pytest, folder structure, settings loader, logging | none | Install, lint, typecheck and tests pass, with real output |
| A02 | Domain models: enums (match status), Pydantic models for matches, events, ratings, error types | A01 | Schema tests and typecheck pass |
| A02a | Sync foundation docs with the lineups and plan decisions | A02 | The checks in the A02a prompt's VERIFY pass |
| A03 | Dockerfile, minimal service with `/health` only, Render deployment config. FIRST DEPLOYMENT | A02, owner accounts (guided by the setup chat) | Image builds. `/health` answers on Render. The pinger keeps it awake. RAM and CPU recorded |
| A04 | Supabase connection, database access layer, first migration (leagues, teams, team_aliases, matches). `/health` reports database status. SECOND DEPLOYMENT | A03, Supabase project | Migration applies. Render reaches Supabase. Duplicates are rejected. Connection result recorded |
| A05 | Sample helper tools part 1: HAR to organized sample files plus `_notes.md` skeleton, request files for the sampler, sample check, repo safety | A01 | Tool tested on a small sample HAR. Owner can use it |
| A05a | Sampler: polls one known request about once a minute and saves every response | A05 | Tested against a local test server for success, blocks, failures and gaps. A request file from `make-request` works |
| A06 | Shared fetch client core: curl_cffi wrapper, timeouts, typed errors, status mapping, header cleaning, impersonation selection | A02 | Offline tests pass for success, 204, timeout, block, bad status and oversized body |
| A06a | Resilience, split into TWO builds. A06a-1: per-source settings, rate limiter, retry with backoff and jitter. A06a-2: block detection, cool-down, health snapshot, `ResilientFetcher` | A06 | Tests pass for spacing, retries, blocks and cool-down. Build 16: code and tests written and passing in the builder's limited run; the builder could NOT run uv, ruff, mypy or the full pytest. Mark DONE after the owner's check run is green |
| A06b | Adapter contract, source records and replay test double. Split into TWO builds. A06b-1: samples skim, source records, parser contract, adapter capabilities, `fetch_and_parse`. A06b-2 is split again into A06b-2a (source registry, replay fetcher, sample listing) and A06b-2b (contract test kit, adapter-contract docs) | A06a | The contract test kit passes on a made-up parser and the replay fetcher serves saved samples unchanged. A06b-1 and A06b-2a are accepted. A06b-2b (parts 1 to 3: the contract kit with five rules, the "Adapter contract" docs) is built in build 17 (three prompts); the builder could NOT run uv, ruff, mypy or the full pytest. Mark DONE after the owner's check run is green |
| A07 | Flashscore fixtures part 1: sample study, league configuration, raw entry reader | A06, A06b, P0 (fixtures samples) | Offline tests pass on every saved fixtures sample; the entry count matches an independent count |
| A07a | Flashscore fixtures part 2: raw entries to fixture records (status mapping, UTC kickoff) | A07 | Offline tests pass on every saved fixtures sample with hand-checked records |
| A07b | Flashscore fixtures part 3: parser hardening and contract kit | A07a | Error cases, truncation tests and the contract kit pass |
| A07c | Flashscore fixtures part 4: adapter, registry, smoke test | A07b | Adapter tests pass and the smoke test returns fixtures for both leagues |
| A08 | Teams: team study, name keys, seed data and migration, alias matcher | A04, A07c | Offline tests pass on every real fixture team and the migration seeds teams and aliases |
| A08a | Fixtures normalize and validate: records to internal matches, source mappings for matches, validation flags | A08 | Real fixtures normalize with unknown teams flagged and a kickoff change keeps the same internal match |
| A08b | Fixtures save: idempotent write to `matches`, first real load | A08a | Real fixtures of both leagues land in the database and repeat runs create no duplicates |
| A09 | Scheduler part 1: settings, watch windows from database state, due-job planning, read-only plan command | A08b | Tests pass for window rules, jitter, no catch-up bursts and a simulated restart |
| A09a | Scheduler part 2: runner loop, no overlapping polls, fixtures refresh job, restart-safe startup, clean shutdown | A09 | Tests pass for overlap prevention, a job failure not stopping the loop, startup from database state and shutdown |
| A10 | Flashscore live status part 1: sample study, request configuration, raw day-feed reader | A06, A06b, P0 (live samples in every state) | Offline tests pass on the real day feed samples: the raw match entries equal an independent count and hand-checked matches match the sample |
| A10a | Flashscore live status part 2: raw entries to live state records (status table, scores, UTC kickoff; minute NOT built, no rule established) | A10 | Offline tests pass on the real samples with hand-checked records for each seen state |
| A10b | Flashscore live status part 3: parser hardening, contract kit, adapter, registry, smoke test | A10a | Error and truncation tests and the contract kit pass and the smoke test returns live state |
| A11 | Live normalize and validate: status and score rules, flags, hold then confirm by the next poll or the other source, absence and empty feed rules, change detection. PURE: no database, no scheduler. DONE in two steps (build 39). The live minute is NOT built [OWNER]: minute rules run only when a record carries a minute | A10b; the live minute was not settled (owner decision: none for now), see the A12 row | Edge-case tests pass (score down, status backwards, impossible minute, empty result), a property test and the real day feeds |
| A12 | Live save pipeline part 1: source-level live job, safe save step, live handler (no deployment) | A09a, A10b, A11 | Handler tests pass on the real LIVE-tab feed against a real PostgreSQL, a second run writes nothing, and the fixtures refresh cannot undo live data. The live minute is NOT stored: it stays an open item (docs/09) |
| A12a | Live save pipeline part 2: scheduler wired into the service, health report, Render config, THIRD DEPLOYMENT, resource measurements | A12 | A replayed or real match updates the database on Render and resource use is recorded |
| A13 | Flashscore match detail part 1: sample study, request configuration, raw incident reader | A06, A06b, P0 (match detail samples) | Offline tests pass on the real samples: the raw incident entries equal an independent count and hand-checked incidents match the sample |
| A13b | Flashscore match detail part 2: raw incidents to event records (goal, assist, card, substitution; minute with added time; team side; players) | A13 | Offline tests pass on the real samples with hand-checked events and the goal counts match the score |
| A13c | Flashscore match detail part 3: parser hardening, contract kit, adapter, registry, smoke test | A13b | Error and truncation tests and the contract kit pass and the smoke test returns events |
| A13a | Flashscore lineups part 1: sample study, request configuration, raw lineup reader | A06, A06b, A13, P0 (lineup samples) | Offline tests pass on every saved lineup sample, the request configuration and the raw reader are tested, and the lineup study is in docs/BUILD_LOG.md |
| A13d | Flashscore lineups part 2: raw entries to lineup records (starter or bench, shirt number, position, predicted versus official versus absent) | A13a | Offline tests pass on every saved lineup sample with hand-checked records including the unpublished case |
| A13e | Flashscore lineups part 3: hardening, contract kit, adapter, registry, smoke test | A13d | Error and truncation tests and the contract kit pass and the smoke test returns lineups |
| A14 | Events pipeline part 1: event identity (dedupe keys), update rules with voiding and confirmation, consistency flags (pure logic) | A12a, A13c | Tests pass for the real events, a vanished goal, a glitch, an empty list and the property test |
| A14a | Lineups storage: `match_lineups` migration, repository, update rules for late changes, save step | A13e, A14 | Integration tests pass on a real PostgreSQL, the second run writes nothing, predicted lineups write nothing and a confirmed pre-kickoff removal works |
| A14b | Lineup polling window in the scheduler, wired to the pipeline | A12, A12a, A13e, A14a | Tests pass for the window, no overlapping polls and a simulated restart |
| A14c | Events pipeline part 2: `match_events` migration, repository, save step, read function, and the VAR and update flows on a real PostgreSQL (idempotent, write only on change) | A14 | Integration tests pass on a real PostgreSQL and a second run writes nothing |
| A14d | Events pipeline part 3: events poll job and handler, scheduler wiring, health | A14c, A12a | A replayed real match fills the events table correctly, a made-up disallowed goal is voided and a second run writes nothing |
| A15 | Rubiscore ratings part 1: sample study, request configuration, raw ratings reader | A06, A06b, P0 (Rubiscore samples, live and full time) | Offline tests pass on the real samples: the raw rating entries equal an independent count and hand-checked players match the sample |
| A15a | Rubiscore ratings part 2: raw entries to rating records (rating scale check, team side, players) | A15 | Offline tests pass on the real samples with hand-checked ratings and the observed range is recorded |
| A15b | Rubiscore ratings part 3: parser hardening, contract kit, adapter, registry, smoke test | A15a | Error and truncation tests and the contract kit pass and the smoke test returns ratings |
| A15c | Rubiscore match list parser and adapter (fixtures and on-air list: Rubiscore match ids, team names, kickoff) | A15b | Offline tests pass on the real Rubiscore list samples |
| A16 | Player matching and ratings pipeline: `player_ratings`, save; uses lineup shirt numbers if the samples show them | A14d, A14a, A15b, A15c, A18a | Real samples link to the right players. Unmatched players flagged, never guessed |
| A17 | 365Scores adapter part 1: sample study, request configuration, raw readers | A06, A06b, P0 (365Scores samples) | Offline tests pass on real samples |
| A17a | 365Scores adapter part 2: fixtures and live state records (status mapping, UTC kickoff, scores, minute) | A17 | Offline tests pass on the real samples with hand-checked records |
| A17b | 365Scores adapter part 3: events and lineups records (goal, card, substitution, assists empty if absent; lineups starter and bench) | A17a | Offline tests pass with hand-checked records and goal counts matching the score |
| A17c | 365Scores adapter part 4: hardening of the four parsers and the contract kit | A17b | Error, truncation and sanity tests and the contract kit pass for all four parsers |
| A17d | 365Scores adapter part 5: adapters for fixtures, live state, events and lineups, registry entry, smoke test | A17c | Adapter tests pass and the smoke test returns data |
| A18 | Cross-source linking part 1: 365Scores team aliases (curated seed, migration, matcher) | A08b, A17d | The real 365Scores teams of both leagues match through the alias table, a kickoff cross-check agrees with Flashscore and unknown teams are flagged |
| A18a | Cross-source linking part 2: match linking (league + team pair + kickoff window), `source_mappings` for 365Scores, link command | A18, A17d | Real 365Scores games link to our matches, the same match is linked once, unknowns are flagged and a repeat run writes nothing |
| A18b | Cross-source linking part 3: link job in the scheduler, health | A18a, A12a | Tests pass for the job, its cadence, error isolation and a repeat run writing nothing |
| A19 | Source health and fallback part 1: health inputs and mode decision rules (pure logic) | A14d, A18a, A18b | Timeline tests and the property test pass |
| A19a | Source health and fallback part 2: fallback live state job, planner changes, health | A19, A18b | A simulated Flashscore outage makes the 365Scores live job update the same match rows through the live rules and `/health` shows the mode |
| A19b | Source health and fallback part 3: fallback events and lineups, `superseded` status | A19a | Integration tests pass on a real PostgreSQL for the relaxed key rule, the superseding and the lineups rule |
| A19c | Source health and fallback part 4: switching back, end-to-end simulated outage, documentation | A19b | A simulated outage and recovery run end to end on a real PostgreSQL and a second run writes nothing |
| A20 | Pipeline hardening: stale-data and zero-result detection, `scrape_runs`, structured logs, restart recovery, full pipeline run on a real match, lineups included in the real-match comparison | A14b, A16, A19c | Real match compared with reality. Restart recovery and stale-data alert proven |

## Part B: API infrastructure (B01 to B20 plus B06a)
Starts when A20 is done.

| ID | Step | Done when |
|---|---|---|
| B01 | API foundation: app structure, versioned routes, response schemas, error handling, settings | Tests and typecheck pass |
| B02 | `GET /fixtures` with league and date filters | API tests pass on real stored data |
| B03 | `GET /matches/{id}` match snapshot | API tests pass |
| B04 | `GET /matches/live` | API tests pass |
| B05 | `GET /matches/{id}/events` | API tests pass |
| B06 | `GET /matches/{id}/ratings` | API tests pass |
| B06a | `GET /matches/{id}/lineups` | API tests pass |
| B07 | One-call full snapshot (match, events, ratings, lineups) for app open and reconnect | API tests pass |
| B08 | Caching headers and ETag, light in-process caching, pagination | Tests pass. Repeat calls are cheap |
| B09 | Row Level Security: anonymous read-only on public tables (including `match_lineups`), writes blocked | Tests prove anonymous writes are blocked and reads work |
| B10 | Realtime setup: enable on `matches`, `match_events`, `player_ratings`, `match_lineups` | A database change reaches a test client |
| B11 | Realtime test client script and a written description of the change payloads (including `match_lineups`) | Script shows live changes. Payload doc matches real output |
| B12 | CORS, request rate limiting, abuse protection (light, free) | Tests pass |
| B13 | Light access control, such as an app key header (proposed, the owner decides) | Tests pass, or the owner chooses to skip and the prompt is replaced |
| B14 | OpenAPI and Swagger polish: examples, error docs | Docs load and match real behaviour |
| B15 | Ops endpoints: detailed health, status per source, data-freshness fields for the app | Tests pass. Stale data is visible |
| B16 | Alerting: pinger monitors, stale-data alert hooks, setup written for the owner | Simulated failure and stale data raise alerts |
| B17 | 50-client Realtime load test tool, run on the deployment | 50 clients receive updates. Message quota use measured |
| B18 | App contract v1: endpoints, realtime tables (including `match_lineups`), snapshot-then-subscribe flow, reconnect handling, React Native sample from the official docs | Written document matches real behaviour |
| B19 | Live test: end-to-end checklist and comparison report for one real match | Owner runs it. Report compares with reality |
| B20 | Final hand-off guide and runbook: restarts, keys, quotas, what breaks and how to fix it | The app developer can connect using only the guides |

## Sample needs
| Prompt | Needs these real samples (P0) |
|---|---|
| A07, A08 | Flashscore fixtures list for both leagues |
| A10, A10a, A10b, A11, A12 | Flashscore live data in every match state. COVERED by the real day feeds of 2026-12-13 (A10 step 3, all as raw `AC` codes): not started (`AC` 1), live in the first half (12) and the second half (13), finished (3); and, only in leagues other than ours, half time (38), extra time (6), break time (46), after extra time (10), after penalties (11), postponed (4), abandoned (37). NOT covered by any sample: penalty shoot-out running (7), interrupted (36), delayed (43), cancelled (5), walkover (9), awarded (54), awaiting updates (42), to finish (45), live (2). Needed by A10a (to test each status row on a real record) and A10b (error cases); the minute rule is open for every state except the second half (A10a). A half time, extra time, penalties or postponed match of Premier League or La Liga is not in any sample |
| A13, A14 | Flashscore match detail, ideally with a correction; also a finished match with a red card, an own goal and a missed penalty (their incident names are not in any sample) |
| A13a, A13d, A13e, A14a | Flashscore lineup samples. COVERED (A13a): unpublished or predicted (Liverpool v Tottenham, 2026-12-19, the predicted-lineup answer), published before kickoff (Arsenal v Manchester Utd, 2026-12-20), live (Arsenal v Manchester City, 2026-11-29, 15 minutes in) and finished (Atletico Madrid v Betis, 2026-12-07). NOT covered: the `dlie2` answer when no lineup exists, the request (URL and hash) of the predicted-lineup answer, a lineup with a postponed or abandoned match |
| A15, A15a, A16 | Rubiscore match data (the JSON of `/api/match/{id}`): live, at full time (a substitute with a rating), and before kickoff. The polling files `match_detail_poll_*` must be in the project |
| A17, A17a, A17b, A17c, A17d, A18 | 365Scores fixtures and live data; 365Scores lineup samples if they exist. Missing so far: full game data of a game not started, at half time, in the 2nd half, in added time and of a postponed game; a probable or unpublished lineup; a list of one competition's games. Added by the A17a sweep (no sample shows them; A17a tests them only on labeled copies): a live, half-time or cancelled game of Premier League or LaLiga in a day list; a finished Premier League game; a game clock in added time; extra time and a penalty shoot-out in progress; abandoned, suspended, delayed or interrupted games (needed by A17c, A19). Added by the A17b sweep (no sample shows them; A17b tests none of them on real data): a goal event that is an own goal, a red card, a second yellow, a missed penalty, a VAR-confirmed goal, an event in extra time or a shoot-out (all needed by A17c, which hardens the event mapping), the lineup of an abandoned game, and a second poll of one live game to see whether event `order` stays stable (needed by A14) |

## Build rules (apply to every build)
- Every build returns the WHOLE project as `build_N.zip`.
- Files start at the zip root, with no wrapper folder.
- Paths and names of existing files stay stable. Never create copies like `file_v2`.
- Any rename, move or delete is listed with old and new paths in `docs/BUILD_LOG.md` and in the reply. The owner extracts each zip over the same folder, and extraction does not delete old files.
- Never include a real `.env`, `.venv`, caches, or secrets. `.env.example` is fine.
- Always include the lockfile.
- Every zip carries `CLAUDE.md` in the root and the foundation files 00 to 10 in `docs/`, unchanged unless the owner approved a change. The owner attaches the foundation files only for A01. After that, only the latest build zip is attached (see 00_PROMPT_GENERATOR_INSTRUCTIONS.md).
- Every zip includes `docs/BUILD_LOG.md`.
- The log says, for each build: what changed, the real output of the checks that were run, what was NOT verified, open problems, files renamed or deleted, and "Owner steps for next build".
- If the builder has no internet or cannot run code, it says so, marks every check as not run, and gives the owner the exact commands to run. The owner brings the real output back.

## Quality gates
- A prompt is done only when its "done when" check has real output as proof.
- Parser tests run offline from real saved samples.
- Tests are never weakened or deleted to get a pass.
- Hand-made fixtures are labelled and do not count as proof.
- No prompt leaves stubs, TODO placeholders or degraded versions behind.
