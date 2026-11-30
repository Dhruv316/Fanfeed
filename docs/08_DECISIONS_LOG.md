# Decisions Log
Decisions already made. Reopen one only with concrete evidence, for example a real sample that proves a source does not work.

| # | Decision | Why | Revisit if |
|---|---|---|---|
| D1 | Build our own scraping pipeline, not a paid or free-tier data API | The owner wants a custom system. Free API tiers were a problem for the friend [OWNER] | never, it is the project goal |
| D2 | Flashscore = primary, Rubiscore = ratings, 365Scores = backup | Easiest to scrape among the options researched, and together they cover every field the owner wants. Chosen by the owner [OWNER] | A real sample proves a source cannot provide what we think it can |
| D3 | The backup has no assists. If the primary is down, assists are shown empty | The owner accepted this [OWNER] | The owner wants assists during outages |
| D4 | The stack follows the data sources, not the other way round | Sources are hard, the stack is easy [OWNER] | never |
| D5 | Python, not Node | Needs `curl_cffi` for browser-like TLS, which native Node fetch cannot do | A source works fine without TLS impersonation and the owner prefers Node |
| D6 | Host on Render free, with a keep-alive pinger | No card needed. Oracle needs a card. The owner has no spare home machine [OWNER] | Render free changes, or CPU turns out too small (measured in A03, A04, A12, A20) |
| D7 | Database and live push on Supabase free, not Render Postgres | Render's free Postgres expires. The friend's app is moving to Supabase anyway | Supabase free limits or pausing cause trouble |
| D8 | Realtime updates through Supabase Realtime, not our own websocket server | Saves CPU and connections on the tiny host | Message quota is exceeded |
| D9 | Plain `asyncio` scheduling, plain SQL with `psycopg` | Fewer dependencies for a small host | Complexity grows |
| D10 | One process, one Render service | The 750 free hours allow only one always-awake service | Hosting changes |
| D11 | SofaScore not used | Blocks plain requests and datacenter IPs. Would need a browser plus residential proxies | A free, card-free way appears |
| D12 | Never bypass CAPTCHAs, logins or bans. Back off, alert, fall back | Keeps the project simple and safe | never |
| D13 | The old project files and old Node/TypeScript plan are discarded [OWNER] | The sources changed the stack | never |
| D14 | Fresh start, with the three-account workflow: foundation, prompt generator, builder [OWNER] | Owner's working method | never |
| D15 | Build in two parts, one after the other: Part A data pipeline (20 prompts), then Part B API infrastructure (20 prompts). 40 prompts in total. Fix prompts are extra [OWNER] | The builder works on one kind of thing at a time, which keeps quality high. This replaced the earlier idea of growing all parts together in slices | never |
| D16 | The foundation and first deployment come at the very start of Part A | Tests Render, Supabase, the keep-alive and the CPU before anything else is built | never |
| D17 | The setup chat (the conversation that created these files) guides the owner through GitHub, Supabase, Render and the pinger. The builder only writes code and config [OWNER] | Keeps the builder focused on code | never |
| D18 | Data fields: substitutions and lineups (starting 11 and bench per team) are included. Standings and match statistics are left out for now [OWNER] | The owner decided what the app needs. Standings and match statistics can be added later as new steps | The owner asks for standings or match statistics |
| D19 | The 40 prompts are a plan, not a cap. Insert or split steps when it makes the project better. Name inserted steps with letter suffixes (for example A13a). Keep existing IDs stable. Part A comes before Part B. Fix prompts stay extra [OWNER] | A fixed count would force worse steps. Stable IDs keep the build table and earlier references valid | never |
| D20 | The shared fetch client is async and GET-only for now. 204 (no body) is a normal answer, not an error. Redirects are followed only to the same host (3 at most by default). Cookies stay in memory only, never logged or saved. Response size is capped (8 MB by default) | Flashscore's live feed answers 204 when nothing changed. Redirects to another host or unbounded bodies are a risk on a 512 MB host. Cookies and credentials must never be stored | A source needs POST or a login-free cookie flow, or real samples show a larger normal response |
