# Architecture

## Flow
```
Free host: ONE Render service (one Python process)
  scheduler -> source adapters -> normalizer -> validator/reconciler -> Supabase Postgres
  FastAPI (REST snapshots, /health)

Supabase Postgres -> Supabase Realtime -> React Native app (live changes)
App -> FastAPI REST (snapshot when opening or reconnecting)
UptimeRobot -> /health every 5 min (keeps the host awake and emails us on failure)
```
The scheduler runs inside the web service process and event loop, started only by the `FANFEED_SCHEDULER_ENABLED` setting (default false), supervised with restarts, and shut down cleanly on SIGTERM before the database pool closes (A12a). `/health` reports its state.

App flow: fetch a snapshot over REST first, then subscribe to Realtime for changes. Mobile connections drop, and Realtime only delivers changes after the subscription starts.

## Folder structure (proposed, in the project root)
```
CLAUDE.md
pyproject.toml, uv.lock, Dockerfile, .env.example, README.md
docs/                 the foundation files and BUILD_LOG.md
src/fanfeed/
  config/             settings from environment variables, validated
  domain/             Pydantic models, enums, errors, adapter interface
  sources/
    flashscore/       fetch + parse only
    rubiscore/        fetch + parse only
    scores365/        fetch + parse only
  matching/           team aliases, cross-source match linking, player matching
  normalize/          source models -> internal models
  validate/           rules, flags, reconciliation, corrections
  pipeline/           orchestration, source priority, fallback, change detection
  scheduler/          polling windows, per-source rate limits, no overlapping polls
  db/                 psycopg access, SQL queries
  api/                FastAPI routes
  monitoring/         health, stale-data check, source health
  shared/             logging, utilities
supabase/migrations/  SQL migrations
tests/
  fixtures/<source>/  REAL saved responses (see 06_SAMPLE_COLLECTION_GUIDE.md)
  unit/ and integration/
```

## Boundaries (rules between parts)
- Adapters only fetch and parse. They never write to the database and never talk to each other.
- A parser is a pure function: input is raw text, output is a typed object or a typed error. This makes offline tests from saved samples possible.
- Only validated, normalized data reaches the database.
- Time is stored in UTC.
- Secrets only come from environment variables. The database service credentials never go to the app.

### Adapter contract
What exists and is real after A06b-2b part 3 (the end of A06b). No real adapter or parser exists yet (A07 and later). Code is under `src/fanfeed/sources/`; the contract kit is test code under `tests/contract_kit/`.
- **Records** (`records.py`): what a parser returns, in the source's own words and ids, before any matching or normalizing. Every record is a `SourceRecord` (`source`, `fetched_at`). Types: `FixtureRecord`, `LiveStateRecord`, the events `GoalRecord`, `CardRecord` and `SubstitutionRecord` (`EventRecord`), `LineupEntryRecord`, `PlayerRatingRecord`. `SourceMatchRef` is a source's own match id. Datetimes are timezone-aware UTC; an unknown value stays `None`.
- **Parse rule** (`parsing.py`, `fetch_and_parse.py`): a parser is a pure function `Parser`, `parse(raw: RawResponse) -> ParseResult[R]`, of ONE saved response: no I/O, no clock, no randomness, no global state. It returns all records (`build_result`, `empty_result`) or raises `SourceFormatError` (`changed_format`); it never returns half a response. `parse_response` enforces this for every adapter and the contract kit, and `fetch_and_parse` is `fetch` plus `parse_response`.
- **Capabilities** (`parsing.Capability`, `capabilities.py`): `FIXTURES`, `LIVE_STATE`, `MATCH_DETAIL`, `LINEUPS`, `RATINGS`. A source implements only the ones it has, through the async protocols `FixturesProvider`, `LiveStateProvider`, `MatchDetailProvider`, `LineupsProvider` and `RatingsProvider` (all are a `SourceAdapter`).
- **Replay fetcher** (`replay.py`, `sample_listing.py`): `ReplayFetcher` serves the real saved samples in `tests/fixtures/<source>/` as `RawResponse` objects, bytes unchanged, chosen by `ReplaySelection`; `list_samples` lists them. It is a test double and is never used by the running service. Samples are only read.
- **Registry** (`registry.py`): `AdapterRegistry` maps source and capability to ONE adapter (`register`, `adapter`, `fixtures`, ...). A second adapter for the same source and capability raises `DuplicateAdapterError`; asking for one that is not registered raises `AdapterNotRegisteredError`.
- **Contract kit** (`tests/contract_kit/`, finished in A06b-2b part 3): ONE entry point, `check_parser_contract(parser, capability, samples)`, with the keyword-only extras `rules` (default `RULES`, for the kit's own tests) and `url`. It replays every real sample unchanged through `ReplayFetcher`, runs every rule of `RULES` on every sample (each on a fresh replay, with the network blocked), and collects ALL failures. It returns a `ContractReport` when everything passes and raises `ContractViolation` (an `AssertionError`) otherwise; the message is `rule N (<what the rule demands>) failed on <source>/<sample file>: <one line>` for each failure, with field names, counts and error types only, never a data value. No samples is a setup error, not a pass. The five rules:
  1. `same-input-same-output`: the same response parsed twice gives equal output.
  2. `no-network`: the parser never touches the network or a fetcher.
  3. `malformed-input-is-changed-format`: an empty body, truncated JSON (JSON samples only) and a wrong content type each raise `SourceFormatError`.
  4. `no-naive-datetimes`: no naive datetime anywhere in the result, nested records included.
  5. `records-validate`: every record in the result is a record model and validates again against its own class when read back, so a record that skipped validation (or hides a bad nested value) fails. A parse that ends in an error has no result and passes rules 4 and 5.
- **How a new adapter (A07 and later) uses all of this, in 3 steps:**
  1. Write the pure parser `parse(raw: RawResponse) -> ParseResult[R]` with `build_result`, the record models of `records.py` and `changed_format` for anything it does not understand (check the content type; datetimes timezone-aware). Write the adapter class that implements the capability's provider protocol (for example `FixturesProvider.fetch_fixtures`): it builds the `FetchRequest` and returns `fetch_and_parse(self._fetcher, request, parse)`. It does no matching, normalizing or validating.
  2. Register it: `AdapterRegistry.register(adapter)` (or with a `capabilities` list). One adapter per source and capability; the pipeline asks the registry, never the adapter class.
  3. Test it offline on the real samples: `samples = list_samples(FIXTURES, Source.X, what="fixtures")`, `pytest.skip` when there are none, then `check_parser_contract(parse, Capability.FIXTURES, samples)`. Add tests of the exact records for known samples; the adapter's own fetch is tested with `ReplayFetcher`.
## Source roles (from 05_DATA_SOURCES.md)
| Field group | Primary | Fallback |
|---|---|---|
| Fixtures, score, status, minute, goals, assists, cards | Flashscore | 365Scores (no assists) |
| Player ratings | Rubiscore | none (ratings stay empty or last known) |

When the primary is down, the fallback fills what it can. Missing fields (assists) are left empty, never guessed. Every stored value remembers which source it came from and when. [OWNER]

Fallback policy (A19, PROPOSED, awaiting the owner's approval):
- Live state: the fallback writes into the SAME match row through the same live rules.
- Events: fallback events are separate `scores365` rows, only when no valid primary event has the same relaxed key (kind, team, minute, added time). When the primary has a complete list again they are marked `superseded`, never deleted.
- Lineups: the fallback is used only for a match with no official primary lineup stored.
- Ratings and fixtures: no fallback; the mode is always `primary_only`.

Mode rules (A19, thresholds are settings): switch on an open breaker, repeated failures, staleness or changed format twice, only while work is open and after the least time in primary mode.
Switch back only after consecutive successful probes of the primary and the least time. Both sources failing is `both_down` (no data changes). A flap guard freezes the mode after too many switches. The mode is in memory; a restart starts in primary.

## Data model (starting point, not final)
- `leagues`, `teams`, `team_aliases` (source name -> internal team)
- `matches` (internal id, league, kickoff UTC, home/away team, status, minute, scores, source of last update, updated_at; `updated_at` means "last content change", not "last seen")
- `match_events` (id, match, type: goal/card/substitution, minute, added time, team, player, assist player, card colour, player on, player off, status: valid or voided, `voided_at`, source, deterministic dedupe key, the source's own incident id, the raw kind text as the source wrote it, `created_at`, `updated_at`; unique on match and dedupe key)
- Events are never deleted: a goal the source stops listing is marked `voided` (with `voided_at`) only after a confirming poll, and comes back to `valid` only after a confirming poll.
- `player_ratings` (match, team, player, rating, source, updated_at)
- `match_lineups` (id, match, team, `player_name`, `lineup_key`, `source_player_id` (nullable), role starter or bench, `shirt_number` (nullable, 0 to 99), `position` (nullable), source, `created_at`, `updated_at`; unique on match, source, team and `lineup_key`; unique on match, source, team and shirt number where the number is not null). A lineup is a CURRENT SNAPSHOT per match, source and team; sources coexist.
- Lineup rules (A14a): a predicted or absent lineup is NEVER stored and never touches stored rows. Additions and updates apply at once. A stored player missing from a new official lineup is HELD, applied only after the confirming polls, and only while the match is not started and kickoff has not passed. That confirmed pre-kickoff removal is the ONLY DELETE path of the project; after kickoff nothing is ever removed.
- A lineup key is the source's own player id; only a record without an id gets the name form `name:` + normalized name + `#` + shirt number (both real sources give ids).
- `source_mappings` (source, source id -> internal id, for teams and matches)
- `scrape_runs` (source, started, finished, ok, error)
- `source_health` (source, state, last success, last failure)

A substitution event carries the player coming on and the player going off.

`source_mappings` now exists (migration `20261205150000_create_source_mappings.sql`, A08a). A match from a source is resolved in this order: first its mapping (source, kind `match`, the source's own id), then the exact natural key (league, home team, away team, kickoff), otherwise it is new. A fixture that is held (for example an unknown team) is not saved; it is reported with its flags.

Public read-only tables for the app: `matches`, `match_events`, `player_ratings`, `match_lineups`. Row Level Security lets the app's anonymous role only read. Only the Render service writes.

## Matching across sources (the hard part)
The same match and the same player have different ids and spellings on each site.
- Teams: an explicit alias table. An unknown team is flagged, never silently guessed.
- Matches: link by league + team pair + kickoff time within a window. Save the link once in `source_mappings`.
  - Final rules (A18a): same league and the same ORDERED pair (home, away) through the team aliases.
  - Kickoffs differ by at most the window (`FANFEED_LINK_KICKOFF_WINDOW_MINUTES`, 90 by default, a proposal).
  - One link per source and match, and one match per source game id.
  - A stored link is never overwritten. A conflict or a disagreeing link is flagged for a person.
  - A kickoff outside the window is flagged, not linked.
- Players: names differ between Flashscore and Rubiscore. Join by team + normalized name, and by shirt number if samples show both have it. Decide in A16 using real samples. Unmatched players are flagged, not guessed.

## Match status and corrections
- Statuses (proposed; final set comes from real samples): not_started, live, half_time, finished, postponed, cancelled, abandoned.
- A status must not move backwards. A score must not go down. Impossible minutes are flagged.
- A flagged change is held and accepted only after a second poll (or the other source) confirms it, so real corrections still go through.
- Confirm = the next poll of the same source carries the same new values, or one record of the other source does. A score decrease is held, then confirmed (that is how a VAR correction goes through); a status the table does not know, or an impossible minute, is never written.
- The pending value lives in memory only (the caller passes it in and gets it back). If the service restarts it is lost, and that is safe: the next polls hold and confirm again, so a restart only delays and nothing is written wrongly.
- Absence from a feed is never evidence: a live match missing from a poll gets no decision about its state, only a count and, after a few polls in a row, a report. An empty feed changes nothing.
- A disallowed goal marks its event as `voided`. Events are never deleted.
- Event rules (A14): an event's identity includes the source (the same real event seen by two sources has two keys; events of different sources are not merged in this phase, A19 decides). An event that vanishes from a complete list is voided only after confirmation by a second poll, and is never deleted. An empty list never voids anything. A voided event that reappears is reinstated only after confirmation.
- Goal events are counted per team against the match score as information only (`goals_vs_score_mismatch`, `score_unknown`); a mismatch for a few polls is normal while a match is live, because the score and the events come from different requests.
- A repeated scrape of the same data changes nothing (idempotent upserts with deterministic keys).

## Polling design (proposed, tune after measuring)
- Fixtures refresh a few times a day. The scheduler then opens a watch window per match: from about 10 minutes before kickoff to about 15 minutes after the final whistle.
- Lineups are polled by ONE source-level job inside a window that opens 90 minutes before kickoff (chosen from the samples: an official lineup was there 54 minutes before; the publication time itself is not known), searching every two minutes until an official lineup is stored and then watching every ten minutes until kickoff.
- The live poll is ONE source-level job per source (not one per match): one day feed request serves every match, every 15 to 20 s with jitter, while at least one watch window is open. The fixtures refresh no longer changes the status or scores of a match that has started; only the live pipeline does.
- Live score/events: every 15 to 20 s per live match, with random jitter. Ratings: about every 5 minutes [OWNER] (changed from the proposed 60 s).
- Events are polled by ONE source-level job per source (not one per match): the live matches, and the finished matches inside the grace time, are polled in turn, one request at a time, within a time budget per run, and a finished match is polled on a slower interval than a live one. A goals-versus-score mismatch is reported only when it lasts the configured number of polls, and it never blocks or changes a decision.
- The window end after full time is measured from the last content change of the finished match (`matches.updated_at`).
- Links to the fallback source are created by ONE slow source-level job (a first run shortly after the scheduler starts, then every few hours); one run makes at most one request per league, and the coverage of links is reported in `/health`.
- Fallback source is polled only while the primary is unhealthy.
- Never two overlapping polls for the same match and source.
- Per-source rate limit and small concurrency. On 403, 429 or a CAPTCHA page: back off, log, alert, switch to the fallback.
- Zero parsed results while a live match is expected counts as a failure.
- Stale data: a live match with no successful update for a set time (proposed 2 minutes) raises an alert.

## Startup behaviour
On start, the process loads today's fixtures and any live matches from the database and resumes. It never assumes memory from before.
