# Open Items (unknown: do not guess)
Ask the owner before writing any prompt that depends on one of these. P0 = the owner saving real samples. A/B = prompt IDs in 07.

| Item | Blocks |
|---|---|
| Real samples from all three sources (P0, owner). See the "Sample needs" table in 07 | A07 to A18 |
| Is Account 3 (the builder) Claude Code or normal chat? Does it have internet and can it run code? | The VERIFY section of every prompt |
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
