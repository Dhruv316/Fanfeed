# Owner-Only Steps
The owner wants Claude to do everything Claude can, and to touch nothing until Claude cannot. This file lists the ONLY things the owner has to do. Everything else belongs to the builder.

## What Claude cannot do (the owner does these)
| Step | Why Claude cannot | When (prompt ID) |
|---|---|---|
| Create free accounts: GitHub, Supabase, Render, UptimeRobot (or cron-job.org) | Needs the owner's identity and email | A03 (GitHub, Render, UptimeRobot), A04 (Supabase) |
| Create the Render service from the GitHub repo and paste secrets into Render's environment variables | Secrets must never pass through chat or git | A03, A04 |
| Run commands on the owner's Windows machine and paste back the real output, if the builder cannot run code | The builder's sandbox is not the owner's machine | Every build, if the builder is chat-only |
| Capture real data from the live sites while matches are on (step P0) | The builder cannot see the live websites, and live matches happen in real time | Before A07 |
| Be present for one real live match test | Needs a real match and a human to compare with reality | B19 |
| Read the terms and robots rules of the three sources | Owner decision, planned for before launch | Before launch |
| Answer open questions in 09_OPEN_ITEMS.md | Only the owner knows | When asked |
| Give the app contract to the friend and decide on app-side work | The app is out of scope | B20 |

## Who guides the owner
The setup chat (the conversation that created these files) walks the owner through every owner-only step: accounts, Render service, Supabase project, environment variables, the pinger, and the live match test. The builder does NOT guide the owner through Render or Supabase screens. Screens change, so the setup chat checks the current official docs first.

## Rules for the builder and the prompt generator
1. Automate everything else. If a step is repetitive, build a script or tool for it instead of asking the owner to do it by hand.
2. When a build needs an owner step, the builder says in BUILD_LOG.md ("Owner steps for next build") exactly what the owner will need, and gives exact commands to run. The owner then takes that to the setup chat.
3. Reduce the owner's sampling work with tools the builder can build (prompt A05). They do not need source knowledge:
   - A helper that turns a Chrome HAR export into organized sample files plus a `_notes.md` skeleton, following 06_SAMPLE_COLLECTION_GUIDE.md. The owner saves one HAR file per source; the tool does the sorting.
   - Once a source's real request is known from its samples, a small sampler script that polls it about once a minute during a live match and saves every response, so the owner only starts it and leaves it running.
4. Ask the owner for as little as possible per prompt: at most one owner step per build where possible.
5. Never ask the owner to edit code by hand. If a change is needed, it goes in the next prompt.
6. Every BUILD_LOG.md ends with a section "Owner steps for next build" (can be "none").
