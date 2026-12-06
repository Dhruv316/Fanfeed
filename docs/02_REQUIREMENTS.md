# Requirements
Items marked (proposed) are not confirmed by the owner. Ask before relying on them.

## Data fields
Stated by the owner [OWNER]:
- Live score and match status
- Match time (minute)
- Goals (scorer, minute)
- Assists
- Cards (yellow, red)
- Player ratings
- Substitutions [OWNER]
- Lineups: starting 11 and bench per team [OWNER]

Proposed:
- Fixtures list for each league (needed to know when to scrape)

Out of scope for now [OWNER]: standings and match statistics. They can be added later as new steps.

## Pipeline
- R1 Get fixtures for both leagues, so we know which matches to watch.
- R2 Scrape live data only around live matches (from shortly before kickoff to shortly after full time).
- R3 One separate adapter per source site. Adapters fetch and parse only.
- R4 Convert all sources into one format with stable internal team, match and player identities.
- R5 Validate everything. Invalid data never overwrites good data.
- R6 Handle corrections (example: a goal is disallowed and the score goes back down).
- R7 Switch to the backup source when the main one fails. Fields the backup does not have (assists) are left empty, not guessed. [OWNER]
- R8 Store live data and history.
- R9 Running the same scrape twice must not create duplicate matches or events.
- R10 Know the difference between "the match has no news" and "the scraper stopped working".

## API and delivery
- R11 A REST API for snapshots (current state of a match, fixtures).
- R12 Live updates pushed to the app. The app must get a change within seconds.
- R13 Swagger/OpenAPI docs (built into the API framework).
- R14 A short written contract for the app developer: which endpoints, which realtime tables, in what order to use them.

## Operations
- R15 Structured logs, a health endpoint, stale-data detection, email alerts through a free uptime monitor.
- R16 Support 50 active users.
- R17 Survive a restart at any time without losing state. The host can restart the service. State lives in the database, not in memory or on local disk.

## Targets (proposed, measure before fixing)
- Live data delay: under about 30 s from the source's own update.
- Live poll interval: about 15 to 20 s per live match.
- Ratings poll interval: about 5 minutes [OWNER] (changed from the proposed 60 s).
- API response time: under about 500 ms for a snapshot.

## Hard limits (from the free hosting, see 03_TECH_STACK.md)
- 512 MB RAM and a very small CPU share on the host. Keep the program light.
- One host process only.
- No local disk persistence.
