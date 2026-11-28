# Open Items (unknown: do not guess)
Ask the owner before writing any prompt that depends on one of these. P0 = the owner saving real samples. A/B = prompt IDs in 07.

| Item | Blocks |
|---|---|
| Real samples from all three sources (P0, owner). See the "Sample needs" table in 07 | A07 to A18 |
| Is Account 3 (the builder) Claude Code or normal chat? Does it have internet and can it run code? | The VERIFY section of every prompt |
| Required fields beyond the stated ones: substitutions, lineups, standings, match stats? | A02, A07, A13 |
| Are the leagues still Premier League and La Liga only? | A04, A08 |
| Which source provides fixtures? (Flashscore proposed) | A07 |
| Acceptable live delay, and the final poll intervals (proposed numbers in 02 and 04) | A09, A12 |
| Does the owner have Docker Desktop on Windows to test the image locally? | A03 |
| Python version and `uv` working on the owner's Windows machine | A01 |
| Can Render reach Supabase (pooled connection string)? Check Supabase docs | A04 |
| Does constant scraper activity count against Supabase's one-week inactivity pause? | A04, A20 |
| Is Render's small CPU share enough for `curl_cffi` plus FastAPI? | A03, A12, A20 |
| Do player names in Flashscore and Rubiscore match, and is there a shirt number to join on? | A16 |
| Terms and robots rules of the three sources (owner reads them before launch) | Launch only |
| Domain or HTTPS needs (Render gives an `onrender.com` HTTPS URL by default, to confirm) | A03 |
| Does the owner want light access control (an app key) on the API? | B13 |
| Existing React Native app details and how it will subscribe (Supabase client in React Native) | B18 |
| Where Supabase backups live, and whether the free plan includes any | B20 |
