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

## Source roles (from 05_DATA_SOURCES.md)
| Field group | Primary | Fallback |
|---|---|---|
| Fixtures, score, status, minute, goals, assists, cards | Flashscore | 365Scores (no assists) |
| Player ratings | Rubiscore | none (ratings stay empty or last known) |

When the primary is down, the fallback fills what it can. Missing fields (assists) are left empty, never guessed. Every stored value remembers which source it came from and when. [OWNER]

## Data model (starting point, not final)
- `leagues`, `teams`, `team_aliases` (source name -> internal team)
- `matches` (internal id, league, kickoff UTC, home/away team, status, minute, scores, source of last update, updated_at; `updated_at` means "last content change", not "last seen")
- `match_events` (match, type: goal/card/substitution, minute, team, player, assist player, status: valid or voided, source, deterministic dedupe key)
- `player_ratings` (match, team, player, rating, source, updated_at)
- `match_lineups` (match, team, player, role starter or bench, shirt number, position, source, updated_at)
- `source_mappings` (source, source id -> internal id, for teams and matches)
- `scrape_runs` (source, started, finished, ok, error)
- `source_health` (source, state, last success, last failure)

A substitution event carries the player coming on and the player going off.

Public read-only tables for the app: `matches`, `match_events`, `player_ratings`, `match_lineups`. Row Level Security lets the app's anonymous role only read. Only the Render service writes.

## Matching across sources (the hard part)
The same match and the same player have different ids and spellings on each site.
- Teams: an explicit alias table. An unknown team is flagged, never silently guessed.
- Matches: link by league + team pair + kickoff time within a window. Save the link once in `source_mappings`.
- Players: names differ between Flashscore and Rubiscore. Join by team + normalized name, and by shirt number if samples show both have it. Decide in A16 using real samples. Unmatched players are flagged, not guessed.

## Match status and corrections
- Statuses (proposed; final set comes from real samples): not_started, live, half_time, finished, postponed, cancelled, abandoned.
- A status must not move backwards. A score must not go down. Impossible minutes are flagged.
- A flagged change is held and accepted only after a second poll (or the other source) confirms it, so real corrections still go through.
- A disallowed goal marks its event as `voided`. Events are never deleted.
- A repeated scrape of the same data changes nothing (idempotent upserts with deterministic keys).

## Polling design (proposed, tune after measuring)
- Fixtures refresh a few times a day. The scheduler then opens a watch window per match: from about 10 minutes before kickoff to about 15 minutes after the final whistle.
- Lineups are fetched in a window that opens well before kickoff (the exact start is proposed and confirmed from samples in A14b).
- Live score/events: every 15 to 20 s per live match, with random jitter. Ratings: about every 60 s.
- Fallback source is polled only while the primary is unhealthy.
- Never two overlapping polls for the same match and source.
- Per-source rate limit and small concurrency. On 403, 429 or a CAPTCHA page: back off, log, alert, switch to the fallback.
- Zero parsed results while a live match is expected counts as a failure.
- Stale data: a live match with no successful update for a set time (proposed 2 minutes) raises an alert.

## Startup behaviour
On start, the process loads today's fixtures and any live matches from the database and resumes. It never assumes memory from before.
