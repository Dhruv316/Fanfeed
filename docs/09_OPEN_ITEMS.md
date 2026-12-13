# Open Items (unknown: do not guess)
Ask the owner before writing any prompt that depends on one of these. P0 = the owner saving real samples. A/B = prompt IDs in 07.

| Item | Blocks |
|---|---|
| Real samples from all three sources (P0, owner). See the "Sample needs" table in 07 | A07 to A18 |
| Are the leagues still Premier League and La Liga only? | A04, A08 |
| Does the owner have Docker Desktop on Windows to test the image locally? | A03 |
| Can Render reach Supabase (pooled connection string)? Check Supabase docs | A04 |
| Does constant scraper activity count against Supabase's one-week inactivity pause? | A04, A20 |
| Is Render's small CPU share enough for `curl_cffi` plus FastAPI? | A03, A12, A20 |
| Do player names in Flashscore and Rubiscore match, and is there a shirt number to join on? | A16 |
| Terms and robots rules of the three sources (owner reads them before launch) | Launch only |
| Domain or HTTPS needs (Render gives an `onrender.com` HTTPS URL by default, to confirm) | A03 |
| Does the owner want light access control (an app key) on the API? | B13 |
| Existing React Native app details and how it will subscribe (Supabase client in React Native) | B18 |
| Where Supabase backups live, and whether the free plan includes any | B20 |
| UNVERIFIED: how long the Flashscore query hash `dlie2` stays valid, and whether the request works with the six configured headers and no cookie (nothing was ever fetched live). The owner's smoke test run (`-k detail`) is the first real answer | A14, A12 (live polling), A20 |
| UNVERIFIED: the `Content-Type` Flashscore really sends for `pq_graphql`. If it is not `application/json` or `*+json`, every live answer raises `SourceFormatError` (A13c step 2 rule). The smoke test shows it | A14 |
| Incident kinds never seen in a sample: own goal, red card, second yellow, missed penalty, VAR or cancelled goal, extra time, first-half added time. They are skipped and counted, so a goal count can be lower than the score. Needs a finished match with those events captured by the owner (Sample needs table in 07) | A14 (voided goals and corrections), A13b follow-up |
| UNVERIFIED: what the answer looks like when a lineup is not published yet. The parser raises when a participant has no `lineup.players` list, so polling before the lineups exist would raise until they do. Needs a sample taken before kickoff | A13a, A14 |
| Empty body: the contract kit rule 3 wants a typed error, the A06b table makes it a valid empty result for match detail (and for live state, lineups, ratings). A13c follows A06b; every later parser meets the same conflict. Owner decision wanted | A10, A13a, A15 |
| The two sanity limits of the events parser (minute above 130 is a warning, more than 25 goals for one side is an error) and the `errors` key rule are builder guesses, not from a sample | A14 |
| The A06b event records have no field for the raw incident kind or the penalty reason, so a penalty goal looks like any goal. Add a field only if the app or A14 needs it | A14 |
| Which team names A14 passes to the events adapter: it needs the two names as Flashscore writes them in the incidents answer (the finished sample: `Atl. Madrid`, `Betis`), and the parser checks them exactly | A14 |
| UNVERIFIED: the 365Scores season and stage numbers (Premier League 132/1, LaLiga 99/1, in `SEASON_BOUND_PARAMETERS`) are compared with no answer, so a stale value is not caught by the adapters. D48 says it must end in a typed error. Owner decision: build the check (in a fix step before A19), or accept the smoke test as the only warning. Also unknown: when the numbers change, and whether the stage number changes inside a season | A19, A20 |
| UNVERIFIED: every 365Scores request detail (the day list URL, the game data URL, the six headers without cookies, `langId=1`, the time zone, `appTypeId`, `userCountryId`, `onlyMajorGames=true`). Nothing was ever fetched live. The owner's smoke test run (`-k scores365`) is the first real answer. No sample shows a list of one competition's games, so the fixtures request is the day list, one day per call | A18, A19 |
| The 365Scores statistics answers (`/web/game/stats/`) say 5 h 30 min earlier for the `startTime` of the same game than the game data and the day lists. The cause is unexplained. Those answers are never parsed, so nothing is affected today | A18 |
| States that no 365Scores sample shows: postponed, abandoned, suspended, delayed, interrupted, extra time, a shoot-out in progress, added time, a live, half-time or cancelled game of our leagues in a day list, a finished Premier League game in a day list, a game not started in the game data (no `events` or `lineups`: both parsers raise today), a probable or unpublished lineup. An unknown status of a game of our leagues raises a typed error. Needs real captures (Sample needs table in 07) | A14a, A19, A20 |
| How the fallback role is expressed (docs/BUILD_LOG.md, A17d step 3 question). The registry has no primary or fallback and no priority. Options: a small read-only role table in the registry module, a setting per source, or leave it to A19. Also: for live state and lineups 365Scores is the only registered source until Flashscore adapters exist, and the A19 roadmap row says "assists empty" although the 365Scores samples show assists (see D46). Owner decision wanted | A19 |
| The 365Scores adapters do not compare the game id in the answer with the id asked for, so a record carries the id from the answer. Decide before A14a saves anything: raise, or warn | A14a, A18 |
| The 365Scores fixtures adapter needs a league key and a day, and live state needs a game id; the A06b protocols carry none of them. One day per call, so two leagues on one day cost two identical requests. The scheduler and A19 must pass the arguments, and may share one day list for both leagues | A12, A19 |
| Possible later optimization, not built: live state, events and lineups of one 365Scores game request the same game data URL, so one fetch could feed all three (three requests per game today). Matters for the load on the source and the 512 MB host | A12, A19, A20 |
