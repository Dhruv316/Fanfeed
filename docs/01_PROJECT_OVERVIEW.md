# Project Overview

## Product
FanFeed is a React Native Android app. Tagline: "Never watch a match alone again." It is a social home for live football: follow live scores, react to goals, and chat with fans watching the same match. [OWNER]

## What this project builds
Only the data side: our own scraping pipeline and API that collect live football data and serve it to the app. The app itself, chat, reactions and login are NOT part of this project. [OWNER]

## Why
The friend who owns the app used paid-style data APIs and hit their free-tier limits. He has no money for providers. The owner wants a self-built ("jugaad") data source that scrapes websites instead. [OWNER]

## Who
- The owner of this conversation is helping the friend who owns the app.
- Users: about 20 active now, design target 50. [OWNER]

## Scope
- Sport: football only. [OWNER]
- Leagues: Premier League and La Liga to start. (proposed: carried over from earlier project talks, confirm in 09_OPEN_ITEMS.md)
- Not in scope: cricket, other sports, the app's chat/reactions/auth, moving the app off its old backend.

## Priorities
1. Free. No credit card anywhere. [OWNER]
2. The highest quality that free allows. [OWNER]
3. A "jugaad" approach is accepted: occasional unreliability is fine, and we keep improving. [OWNER]
4. Data we need most: live score, match time, goals, assists, cards, player ratings. [OWNER]

## Success looks like
A live match plays out and the app shows the right score, minute, goals (with assists), cards and player ratings within seconds to a minute of reality, for 50 users, at zero cost, and keeps working when the main source breaks.
