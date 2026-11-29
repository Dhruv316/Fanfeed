# Sample notes: rubiscore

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
- [ ] 5. Ratings during the match
- [ ] 5. Ratings after full time
- [ ] 6. A correction (disallowed goal or VAR), if lucky (optional)
- [ ] 8. Lineups (only if Rubiscore pages show them) (optional)
- [ ] 7. Live match sampled about every minute (sampler, A05a)

Samples (one entry per file, newest last):

## unlabeled_unlabeled_20261129-092138.json
- URL: https://rubiscore.com/api/onair?locale=en-US&tz=Asia%2FCalcutta
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:21:38 UTC
- What: TODO (not given)
- Match state: TODO (not given)
- Found via: HAR export (rubiscore.har, entry 3)
- Request headers kept (14):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://rubiscore.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-origin
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.
- TODO: label this sample. Run `save` again for this entry with --what and --state, then delete the unlabeled file and this entry by hand.

## unlabeled_unlabeled_20261129-092200.html
- URL: https://rubiscore.com/
- Method: GET
- Status: 200
- Content type: text/html
- Captured (UTC): 2026-11-29 09:22:00 UTC
- What: TODO (not given)
- Match state: TODO (not given)
- Found via: HAR export (rubiscore.har, entry 13)
- Request headers kept (15):
  - accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=0, i
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: document
  - sec-fetch-mode: navigate
  - sec-fetch-site: same-origin
  - sec-fetch-user: ?1
  - upgrade-insecure-requests: 1
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.
- TODO: label this sample. Run `save` again for this entry with --what and --state, then delete the unlabeled file and this entry by hand.

## unlabeled_unlabeled_20261129-092201.json
- URL: https://rubiscore.com/api/scheduled-events?date=2026-11-29&locale=en-US&page=1&limit=40&tz=Asia%2FCalcutta&_geo=IN&tzOffset=19800
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:22:01 UTC
- What: TODO (not given)
- Match state: TODO (not given)
- Found via: HAR export (rubiscore.har, entry 109)
- Request headers kept (14):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://rubiscore.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-origin
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.
- TODO: label this sample. Run `save` again for this entry with --what and --state, then delete the unlabeled file and this entry by hand.

## live_list_na_20261129-092138.json
- URL: https://rubiscore.com/api/onair?locale=en-US&tz=Asia%2FCalcutta
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:21:38 UTC
- What: live_list
- Match state: na
- Found via: HAR export (rubiscore.har, entry 3)
- Request headers kept (14):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://rubiscore.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-origin
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

## live_list_na_20261129-092200.html
- URL: https://rubiscore.com/
- Method: GET
- Status: 200
- Content type: text/html
- Captured (UTC): 2026-11-29 09:22:00 UTC
- What: live_list
- Match state: na
- Found via: HAR export (rubiscore.har, entry 13)
- Request headers kept (15):
  - accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=0, i
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: document
  - sec-fetch-mode: navigate
  - sec-fetch-site: same-origin
  - sec-fetch-user: ?1
  - upgrade-insecure-requests: 1
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

## fixtures_na_20261129-092201.json
- URL: https://rubiscore.com/api/scheduled-events?date=2026-11-29&locale=en-US&page=1&limit=40&tz=Asia%2FCalcutta&_geo=IN&tzOffset=19800
- Method: GET
- Status: 200
- Content type: application/json
- Captured (UTC): 2026-11-29 09:22:01 UTC
- What: fixtures
- Match state: na
- Found via: HAR export (rubiscore.har, entry 109)
- Request headers kept (14):
  - accept: */*
  - accept-encoding: gzip, deflate, br, zstd
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://rubiscore.com/
  - sec-ch-ua: "Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"
  - sec-ch-ua-mobile: ?0
  - sec-ch-ua-platform: "Windows"
  - sec-fetch-dest: empty
  - sec-fetch-mode: cors
  - sec-fetch-site: same-origin
  - user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36
- Request headers removed (4): :authority, :method, :path, :scheme
- Headers that were needed (owner or setup chat):
- How it was found (tab, filter):
- Anything strange:
- Terms and robots notes:
- Body note: A HAR may already have decoded the body (for example gzip or the text encoding), so a sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. DevTools "Copy response" is the byte-exact fallback.

## Poll run 20261129-141710 (live_list)
- Sampler run, started (UTC): 2026-11-29T14:17:10.372Z
- Ended (UTC): 2026-11-29T14:17:38.025Z
- Stopped because: stopped with Ctrl+C
- Request URL: https://rubiscore.com/api/onair?locale=en-US&tz=Asia%2FCalcutta
- Method: GET
- Request headers used (6):
  - accept: */*
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://rubiscore.com/
- Request headers removed (0): none
- Impersonation target: chrome152 (chosen automatically: the newest chrome target of the installed curl_cffi)
- Interval: 60 s (never below 30). Planned duration: 2 min (maximum 240)
- First file: live_list_poll_20261129-141710.json
- Last file: live_list_poll_20261129-141710.json
- Polls: 1. ok: 1, blocked: 0, failed: 0. Files not written: 0
- Gaps (more than twice the planned wait): 0: none
- Manifest: _poll_live_list_20261129-141710.jsonl
- Match note: test run before Everton v Liverpool
- Body note: Each file is the response body exactly as received, after curl_cffi's normal decoding of the transfer encoding (gzip, brotli, zstd). Nothing else was changed.
- Real minutes of goals, cards, substitutions, half time, full time (owner):

## Poll run 20261129-141739 (live_list)
- Sampler run, started (UTC): 2026-11-29T14:17:39.899Z
- Ended (UTC): 2026-11-29T14:18:40.392Z
- Stopped because: the planned duration is over
- Request URL: https://rubiscore.com/api/onair?locale=en-US&tz=Asia%2FCalcutta
- Method: GET
- Request headers used (6):
  - accept: */*
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://rubiscore.com/
- Request headers removed (0): none
- Impersonation target: chrome152 (chosen automatically: the newest chrome target of the installed curl_cffi)
- Interval: 60 s (never below 30). Planned duration: 2 min (maximum 240)
- First file: live_list_poll_20261129-141740.json
- Last file: live_list_poll_20261129-141840.json
- Polls: 2. ok: 2, blocked: 0, failed: 0. Files not written: 0
- Gaps (more than twice the planned wait): 0: none
- Manifest: _poll_live_list_20261129-141739.jsonl
- Match note: test run before Everton v Liverpool
- Body note: Each file is the response body exactly as received, after curl_cffi's normal decoding of the transfer encoding (gzip, brotli, zstd). Nothing else was changed.
- Real minutes of goals, cards, substitutions, half time, full time (owner):

## Poll run 20261129-142214 (live_list)
- Sampler run, started (UTC): 2026-11-29T14:22:14.471Z
- Ended (UTC): 2026-11-29T16:21:14.932Z
- Stopped because: the planned duration is over
- Request URL: https://rubiscore.com/api/onair?locale=en-US&tz=Asia%2FCalcutta
- Method: GET
- Request headers used (6):
  - accept: */*
  - accept-language: en-US,en;q=0.9
  - cache-control: no-cache
  - pragma: no-cache
  - priority: u=1, i
  - referer: https://rubiscore.com/
- Request headers removed (0): none
- Impersonation target: chrome152 (chosen automatically: the newest chrome target of the installed curl_cffi)
- Interval: 60 s (never below 30). Planned duration: 120 min (maximum 240)
- First file: live_list_poll_20261129-142214.json
- Last file: live_list_poll_20261129-162114.json
- Polls: 120. ok: 120, blocked: 0, failed: 0. Files not written: 0
- Gaps (more than twice the planned wait): 0: none
- Manifest: _poll_live_list_20261129-142214.jsonl
- Match note: EPL 14:05 UTC block: BRI-NEW, CRY-HUL, FUL-BOU, SUN-TOT
- Body note: Each file is the response body exactly as received, after curl_cffi's normal decoding of the transfer encoding (gzip, brotli, zstd). Nothing else was changed.
- Real minutes of goals, cards, substitutions, half time, full time (owner):

