-- FanFeed migration 4 (build A14c step 1): match_events.
--
-- One row per goal, card or substitution of a match, as the A02 `MatchEvent` models and the A14
-- event rules describe it. The save step and the repository come in later steps of A14c: this
-- file only creates the table and the rules the database itself enforces.
--
-- EVENTS ARE NEVER DELETED. A disallowed goal is marked `voided` (with `voided_at`); a reinstated
-- one is `valid` again. The code has no delete path, and this file has no delete or truncate.
--
-- Plain PostgreSQL only: no Supabase-only roles or functions, so it also runs on a local
-- PostgreSQL. Safe to run twice (IF NOT EXISTS). `gen_random_uuid()` is built in from PostgreSQL 13.
-- The migration runner wraps the file in a transaction: do not add BEGIN or COMMIT here.
--
-- COLUMNS follow the A02 fields (`type`, `minute`, `added_time`, `team_id`, the players, `colour`,
-- `status`, `source`, `dedupe_key`, `updated_at`) plus three that the A14 rules need:
-- `voided_at` (when the event was voided), `source_event_id` (the source's own incident id) and
-- `raw_kind` (the source's own kind text, for audit). Nothing else.
--
-- PER-KIND RULES of A02 are CHECK constraints, so the database rejects what the models reject:
-- a goal has a scorer and may have an assist; a card has a player and a colour; a substitution
-- has a player on and a player off. Text is stored exactly as the source writes it, without
-- spaces at the ends (as the models strip it).
--
-- `updated_at` means "last content change". It has no default: the application sets it, and only
-- when the content changes (every write may become a Realtime message). `source` is the source of
-- the last content change.
--
-- TYPE, STATUS, COLOUR and SOURCE are text with a CHECK, not Postgres enums, so a later migration
-- can extend them (drop the constraint, add it again) inside a transaction.
--
-- ROW LEVEL SECURITY is enabled and NO policy is created, as on every other table. Read-only
-- policies for the app come in B09 and Realtime in B10. The service connects as the table owner.

create table if not exists public.match_events (
    id text primary key default gen_random_uuid()::text,
    match_id text not null references public.matches (id),
    type text not null,
    minute integer not null,
    added_time integer,
    team_id text not null references public.teams (id),
    player_name text,
    assist_player_name text,
    colour text,
    player_on_name text,
    player_off_name text,
    status text not null default 'valid',
    voided_at timestamptz,
    source text not null,
    dedupe_key text not null,
    source_event_id text,
    raw_kind text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null,
    constraint match_events_id_not_blank check (btrim(id) <> ''),
    -- The same event cannot be stored twice in a match (R9). The dedupe key already holds the
    -- source, so two sources never share a key.
    constraint match_events_match_key_unique unique (match_id, dedupe_key),
    constraint match_events_type_valid check (type in ('goal', 'card', 'substitution')),
    constraint match_events_status_valid check (status in ('valid', 'voided')),
    constraint match_events_source_valid check (source in ('flashscore', 'rubiscore', 'scores365')),
    constraint match_events_colour_valid check (colour is null or colour in ('yellow', 'red')),
    constraint match_events_minute_not_negative check (minute >= 0),
    constraint match_events_added_time_positive check (added_time is null or added_time >= 1),
    -- A02 rule: a voided event has `voided_at`, a valid one has none.
    constraint match_events_voided_at_matches_status check (
        (status = 'voided') = (voided_at is not null)
    ),
    -- A02 field rule of the key: not empty after trimming, and stored trimmed.
    constraint match_events_dedupe_key_clean check (
        btrim(dedupe_key) <> '' and dedupe_key = btrim(dedupe_key)
    ),
    constraint match_events_text_clean check (
        (player_name is null or (btrim(player_name) <> '' and player_name = btrim(player_name)))
        and (
            assist_player_name is null
            or (btrim(assist_player_name) <> '' and assist_player_name = btrim(assist_player_name))
        )
        and (
            player_on_name is null
            or (btrim(player_on_name) <> '' and player_on_name = btrim(player_on_name))
        )
        and (
            player_off_name is null
            or (btrim(player_off_name) <> '' and player_off_name = btrim(player_off_name))
        )
        and (
            source_event_id is null
            or (btrim(source_event_id) <> '' and source_event_id = btrim(source_event_id))
        )
        and (raw_kind is null or (btrim(raw_kind) <> '' and raw_kind = btrim(raw_kind)))
    ),
    -- A02 per-kind rules. The player is a scorer or a carded player: not for a substitution.
    constraint match_events_player_by_type check ((type = 'substitution') = (player_name is null)),
    constraint match_events_assist_only_goal check (
        assist_player_name is null or type = 'goal'
    ),
    constraint match_events_colour_by_type check ((type = 'card') = (colour is not null)),
    constraint match_events_player_on_by_type check (
        (type = 'substitution') = (player_on_name is not null)
    ),
    constraint match_events_player_off_by_type check (
        (type = 'substitution') = (player_off_name is not null)
    ),
    -- A02 rules: a player cannot assist their own goal; a substitution has two different players.
    -- Compared with lower(): PostgreSQL has no casefold, the application checks the rest.
    constraint match_events_assist_not_scorer check (
        assist_player_name is null or lower(assist_player_name) <> lower(player_name)
    ),
    constraint match_events_players_differ check (
        player_on_name is null or lower(player_on_name) <> lower(player_off_name)
    )
);

-- The app's read: the events of a match in order. A missing added time sorts before 1 (45' before
-- 45+1'). The id makes the order stable.
create index if not exists match_events_match_order_idx
    on public.match_events (match_id, minute, added_time nulls first, id);
-- The save step's batch read: the stored events of one match and one source.
create index if not exists match_events_match_source_idx on public.match_events (match_id, source);

alter table public.match_events enable row level security;
