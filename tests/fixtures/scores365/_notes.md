# Sample notes: scores365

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

## unlabeled_unlabeled_20261129-092659.json
- URL: https://webws.365scores.com/web/games/allscores/?appTypeId=5&langId=9&timezoneName=Asia%2FCalcutta&userCountryId=80&sports=1&startDate=29/11/2026&endDate=29/11/2026&showOdds=true&onlyMajorGames=true&withTop=true
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:26:59 UTC
- What: TODO (not given)
- Match state: TODO (not given)
- Found via: HAR export (scores365.har, entry 33)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - origin: https://www.365scores.com
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.365scores.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.
- TODO: label this sample. Run `save` again for this entry with --what and --state, then delete the unlabeled file and this entry by hand.

## unlabeled_unlabeled_20261129-092715.json
- URL: https://webws.365scores.com/web/competitors/top/?appTypeId=5&langId=9&timezoneName=Asia%2FCalcutta&userCountryId=80&limit=100&withSeasons=true&isDashboard=true
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:27:15 UTC
- What: TODO (not given)
- Match state: TODO (not given)
- Found via: HAR export (scores365.har, entry 456)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - origin: https://www.365scores.com
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.365scores.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.
- TODO: label this sample. Run `save` again for this entry with --what and --state, then delete the unlabeled file and this entry by hand.

## unlabeled_unlabeled_20261129-092718.json
- URL: https://webws.365scores.com/web/standings/?appTypeId=5&langId=9&timezoneName=Asia%2FCalcutta&userCountryId=80&competitions=7&live=false&isPreview=true&stageNum=1&seasonNum=132
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:27:18 UTC
- What: TODO (not given)
- Match state: TODO (not given)
- Found via: HAR export (scores365.har, entry 595)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - origin: https://www.365scores.com
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.365scores.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.
- TODO: label this sample. Run `save` again for this entry with --what and --state, then delete the unlabeled file and this entry by hand.

## live_list_na_20261129-092659.json
- URL: https://webws.365scores.com/web/games/allscores/?appTypeId=5&langId=9&timezoneName=Asia%2FCalcutta&userCountryId=80&sports=1&startDate=29/11/2026&endDate=29/11/2026&showOdds=true&onlyMajorGames=true&withTop=true
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:26:59 UTC
- What: live_list
- Match state: na
- Found via: HAR export (scores365.har, entry 33)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - origin: https://www.365scores.com
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.365scores.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

## match_detail_live_20261129-164915.json
- URL: https://webws.365scores.com/web/game/?appTypeId=5&langId=1&timezoneName=Asia%2FCalcutta&userCountryId=80&gameId=4741992
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 16:49:15 UTC
- What: match_detail
- Match state: live
- Found via: HAR export (scores365_match_live.har, entry 63)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-GB,en-US;q=0.9,en;q=0.8,hi;q=0.7
  - cache-control: no-cache
  - origin: https://www.365scores.com
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.365scores.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

## match_detail_live_20261129-164915-2.json
- URL: https://webws.365scores.com/web/game/stats/?appTypeId=5&langId=1&timezoneName=Asia%2FCalcutta&userCountryId=80&games=4741992
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 16:49:15 UTC
- What: match_detail
- Match state: live
- Found via: HAR export (scores365_match_live.har, entry 74)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-GB,en-US;q=0.9,en;q=0.8,hi;q=0.7
  - cache-control: no-cache
  - origin: https://www.365scores.com
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.365scores.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

## match_detail_live_20261129-164952.json
- URL: https://webws.365scores.com/web/news/?appTypeId=5&langId=1&timezoneName=Asia%2FCalcutta&userCountryId=80&games=4741992&isPreview=false
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 16:49:52 UTC
- What: match_detail
- Match state: live
- Found via: HAR export (scores365_match_live.har, entry 693)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-GB,en-US;q=0.9,en;q=0.8,hi;q=0.7
  - cache-control: no-cache
  - origin: https://www.365scores.com
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.365scores.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

## lineups_live_20261129-164927.json
- URL: https://lineup-insights-api.365scores.com/api/insights?GameId=4741992&CompetitionId=7&CompetitorId=104&UserLang=1&Formula=Availability&GamesRange=EntireSeason&LineupKey=fd17266f8ae703ac0abfbb5a186b365ca375399301b192fdafcaa99a5381dd2b
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 16:49:27 UTC
- What: lineups
- Match state: live
- Found via: HAR export (scores365_match_live.har, entry 231)
- Request headers kept (15):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-GB,en-US;q=0.9,en;q=0.8,hi;q=0.7
  - cache-control: no-cache
  - origin: https://www.365scores.com
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://www.365scores.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-site
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

