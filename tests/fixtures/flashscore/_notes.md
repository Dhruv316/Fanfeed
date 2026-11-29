# Sample notes: flashscore

Made by `uv run python -m fanfeed.tools.samples save`. The files next to this one are
real responses, saved exactly as received. Never edit a sample. The tool only appends
to this file; the owner fills in the empty fields.

Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

Terms and robots notes (read the site's terms and robots rules before launch):
- 

Checklist from docs/06_SAMPLE_COLLECTION_GUIDE.md. Tick by hand; `check` prints the
coverage from the file names:
- [ ] 1. Fixtures list
- [ ] 2. Live matches list
- [ ] 3. A match: not started
- [ ] 3. A match: live
- [ ] 3. A match: half time
- [ ] 3. A match: finished
- [ ] 3. A match: postponed (if one exists) (optional)
- [ ] 4. Match detail, live
- [ ] 6. A correction (disallowed goal or VAR), if lucky (optional)
- [ ] 8. Lineup not yet published
- [ ] 8. Lineup published before kickoff
- [ ] 8. Live lineup
- [ ] 8. Finished lineup
- [ ] 7. Live match sampled about every minute (sampler, A05a)

Samples (one entry per file, newest last):

## fixtures_na_20261129-091451.html
- URL: https://www.flashscore.in/football/england/epl/fixtures/
- Method: GET
- Status: 200
- Content type: text/html
- Captured (UTC): 2026-11-29 09:14:51 UTC
- What: fixtures
- Match state: na
- Found via: HAR export (flashscore.har, entry 536)
- Request headers kept (15):
  - accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=0, i
  - referer: https://www.flashscore.in/football/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: navigate
  - sec-fetch-site: same-origin
  - upgrade-insecure-requests: 1
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

## fixtures_na_20261129-091452.json
- URL: https://26.ds.lsapp.eu/pq_graphql?_hash=lph&tournamentId=SY30SsKF&tournamentStageId=CfoA8Dmm&projectId=26
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:14:52 UTC
- What: fixtures
- Match state: na
- Found via: HAR export (flashscore.har, entry 906)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - origin: https://www.flashscore.in
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.flashscore.in/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: cross-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

