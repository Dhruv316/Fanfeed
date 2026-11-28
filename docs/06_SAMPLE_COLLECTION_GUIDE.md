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

## When P0 is "done"
Each source has the samples above in the right folder with a `_notes.md`, and the owner has told the prompt generator which items could not be found.
