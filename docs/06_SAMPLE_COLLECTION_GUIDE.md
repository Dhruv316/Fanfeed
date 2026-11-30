# Sample Collection Guide (step P0, done by the owner)
Nobody can write a correct adapter without real responses. The builder cannot see the live websites, so the owner saves real samples and attaches them to the prompts. This is the most important input of the project.

## What to save, per source
Do this for Flashscore, Rubiscore and 365Scores.

1. Fixtures: the page or request that lists upcoming matches for the Premier League and La Liga.
2. A live-matches list: whatever lists the matches being played right now.
3. One match in each state: not started, live, half time, finished, postponed (if one exists).
4. For one live match, the detail data: score, minute, goals, assists, cards, substitutions.
5. Rubiscore only: the match page with player ratings, both during the match and after full time.
6. If you are lucky: a match with a disallowed goal or VAR change, to capture a correction.
7. A live match saved about every minute for one whole half or match, so we see real transitions (goal, card, half time, full time).
8. Lineups, for Flashscore, 365Scores and (only if its pages show them) Rubiscore: a lineup not yet published, a lineup published before kickoff, a live lineup (ideally after a substitution), and a finished-match lineup. In `_notes.md`, note whether the bench is marked and whether shirt numbers and positions appear. Substitutions are covered by the match detail sample (item 4).

## How to save (browser)
1. Open the site in Chrome. Press F12, open the Network tab, filter by Fetch/XHR (also check "Doc" for server-rendered pages).
2. Reload the page. Find the request that carries the data (look at the Response tab).
3. Right-click the request: Copy, then Copy response (or Save all as HAR for a full record). Save it as a file.
4. For server-rendered pages (likely Rubiscore), save the page source (Ctrl+U, copy) as .html.
5. Also copy the request URL and the request headers that matter (for Flashscore, the signing-style header). Headers are NOT secrets here, but never save cookies tied to your login.

## File naming and place
```
tests/fixtures/<source>/<what>_<state>_<YYYYMMDD-HHMMSS-UTC>.<json|html>
example: tests/fixtures/flashscore/match_detail_live_20261128-153000.json
```
Next to each source's samples, add `_notes.md` with:
- The URL and method for every sample
- The request headers that were needed
- The date and time (UTC) it was saved
- What state the match was in
- How you found it (which tab, which filter)
- Anything strange you noticed

## Rules
- Never edit a sample. Save it exactly as received.
- If you must hand-make a sample for a test, name it `HANDMADE_...`. It does not prove a real parser works.
- Do not save personal data, cookies or login tokens.
- The owner reads the site's terms and robots rules before launch. Note anything relevant in `_notes.md`.

## Tools (built in A05 and A05a; they do the sorting and the polling for you)
The tools turn a Chrome HAR export into correctly named sample files plus a `_notes.md`, and the sampler (`poll`) saves a live match about every minute. The manual method above stays as the fallback. Windows PowerShell, in the project folder (details in README.md, "Sample tools"):
```powershell
# 1. Save the HAR from Chrome into samples_inbox\ (git ignores that folder)
uv run python -m fanfeed.tools.samples inspect samples_inbox\flashscore.har --out samples_inbox\flashscore_listing.txt
uv run python -m fanfeed.tools.samples inspect samples_inbox\flashscore.har --contains "a team name on screen"
uv run python -m fanfeed.tools.samples save samples_inbox\flashscore.har --source flashscore --pick 3,5 --what fixtures --state na
uv run python -m fanfeed.tools.samples make-request samples_inbox\flashscore.har --pick 3 --source flashscore --what live_list --out samples_inbox\flashscore_live.request.json
uv run python -m fanfeed.tools.samples check
```
- Labels come from a fixed list (`--what`, `--state`; see `--help`). Not given means `unlabeled` and a TODO in the notes. Two different bodies saved in the same second get `-2`, `-3` after the time.
- The sampler (`poll`, item 7 above) reads the request file from `make-request`. See "The sampler" below.
- A HAR may already have decoded a body, so DevTools "Copy response" stays the byte-exact fallback.

### The sampler (`poll`), for item 7
It polls ONE request about once a minute and saves every response, so you only start it and leave it running. Your own use only, never part of the live service. Windows PowerShell, in the project folder:
```powershell
# 1. Before the match: make the request file from the HAR entry that carries the live data (one-time).
uv run python -m fanfeed.tools.samples make-request samples_inbox\flashscore.har --pick 3 --source flashscore --what match_detail --out samples_inbox\flashscore_match.request.json
# 2. About 10 minutes before kickoff: keep the PC awake (plugged in, sleep off), then start it.
#    --duration-min is optional (default: the request file, maximum 240). --match-note goes into the notes.
uv run python -m fanfeed.tools.samples poll samples_inbox\flashscore_match.request.json --duration-min 150 --match-note "Team A v Team B, kickoff 15:00 UK"
# 3. Stop early with Ctrl+C in that window. The summary and the notes block are written either way.
# 4. Afterwards: the polled files are listed apart.
uv run python -m fanfeed.tools.samples check
```
- While it runs, write down the REAL minute of every goal, card, substitution, half time and full time (paper or a text file). The adapters are written from the transitions, so these minutes are what the samples are checked against. After the run, add them to the last line of the block in `_notes.md`.
- Files are `<what>_poll_<YYYYMMDD-HHMMSS>.<json|html|txt>` in `tests/fixtures/<source>/` (the time is UTC, when the answer arrived; `-2`, `-3` is added if that name is taken). Next to them: `_poll_<what>_<start time>.jsonl` (one line per poll: time, status, bytes, file or error, gap markers) and one appended block in `_notes.md` per run.
- Never faster than once per 30 seconds. On 403, 429 or a CAPTCHA page the answer is saved, the sampler waits longer and stops after 3 in a row. After 10 failed polls in a row it stops too. It never tries to get around a block. If that happens, tell the setup chat.
- A gap warning (more than twice the planned wait since the previous poll) means the PC slept or the network was down. Note it; it is also in the manifest.
- Redirects are not followed. A redirect answer is saved and counted as a failed poll.
- The bytes are written exactly as received, after curl_cffi's normal decoding of the transfer encoding.

## When P0 is "done"
Each source has the samples above in the right folder with a `_notes.md`, and the owner has told the prompt generator which items could not be found.
