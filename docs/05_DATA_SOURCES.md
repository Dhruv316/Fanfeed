# Data Sources
Read the trust tags in 00_PROMPT_GENERATOR_INSTRUCTIONS.md. Nothing below has been checked by us against a real live match response unless marked [OWNER-CONFIRMED]. No adapter is written before real samples are saved (06_SAMPLE_COLLECTION_GUIDE.md).

The owner chose these sources and will read each site's terms and robots rules before launch. [OWNER] See 09_OPEN_ITEMS.md.

## Chosen sources
### 1. Flashscore (primary)
- URL the owner gave: https://www.flashscore.in/football/ [OWNER]
- Role: fixtures, live score, status, minute, goals, assists, cards (substitutions if available).
- Reported: its internal data feed works over plain HTTP, including from datacenter IPs, using a signing-style header (named `X-Fsign`) and a Chrome-like TLS fingerprint. Match detail reportedly includes goal scorers with assists, cards and substitutions. [REPORTED]
- Not found: player ratings. [REPORTED]
- Unknown: exact URLs, header values, response format, how fixtures are listed, how live updates are delivered. [UNVERIFIED] The owner records these in the samples.

### 2. Rubiscore (ratings)
- URL: https://rubiscore.com/ [OWNER]
- Role: player ratings only (plus anything else useful the owner finds).
- The owner confirmed that it carries player ratings and does NOT list assists. [OWNER-CONFIRMED]
- A plain fetch of its homepage returned the live list as server-rendered HTML. Match pages were not tested by us. [OBSERVED on homepage only]
- Unknown: match page structure, how ratings are shown live vs after full time, how players are identified. [UNVERIFIED]

### 3. 365Scores (backup)
- URL the owner gave: https://www.365scores.com/en-us [OWNER]
- Role: fallback for score, status, minute, goals, cards.
- The owner confirmed it has cards and no assists. [OWNER-CONFIRMED]
- Reported: it has a public JSON API that needs no key. [REPORTED]
- Unknown: endpoints, parameters, response shape. [UNVERIFIED]

## What each source is trusted for
| Field | Flashscore | Rubiscore | 365Scores |
|---|---|---|---|
| Fixtures | primary (to confirm) | no | possible (to confirm) |
| Score, status, minute | primary | - | fallback |
| Goals | primary | - | fallback |
| Assists | primary | no | no |
| Cards | primary | - | fallback |
| Substitutions | to confirm | - | to confirm |
| Player ratings | no | primary | - |

## Considered and not chosen (do not reopen without real evidence)
- SofaScore: best data, but blocks plain requests and datacenter IPs, so it needs a browser plus residential proxies. Not compatible with a small free host.
- WhoScored: protected by anti-bot systems and blocks datacenter IPs.
- ESPN hidden API: easy JSON, but whether it carries assists was never confirmed. Kept as a possible spare backup.
- LiveScore, FotMob, Sporting Life, Scoremer, Goal.com: less detail, or harder, or not verified.

## Rules for working with these sources
- Prefer plain HTTP. Playwright only if a source forces it, because the host is small.
- Per-source rate limit, timeouts, limited retries with backoff.
- On 403, 429 or a CAPTCHA page: back off, log, alert, and switch to the fallback. Do not build CAPTCHA solving, login bypassing or ban-evasion proxy rotation.
- Browser-like TLS fingerprinting through `curl_cffi` is the accepted way to fetch. The owner decided this.
- A source change is expected. Parsers must fail loudly (typed error plus alert) when the format changes, and never write half-parsed data.
