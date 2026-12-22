-- FanFeed migration 5 (build A14a): match_lineups.
--
-- One row per player of the CURRENT OFFICIAL lineup of a team in a match, from one source: a
-- starter or a bench player. A lineup is a SNAPSHOT (decision D-A14a), not a history: the rows
-- of one (match, source, team) are replaced as the source changes its lineup. Rows of different
-- sources coexist; how the fallback combines them is decided in A19. A PREDICTED lineup is never
-- stored (the rules never insert it), and the app shows a lineup only when it is official.
--
-- THE ONLY REMOVAL. Rows are removed in exactly one place of the code: the confirmed removal of a
-- stored player from a NEW OFFICIAL lineup, applied only while the match has not started (the A14a
-- rules and repository). This file has no removal statement and no truncate.
--
-- Plain PostgreSQL only: no Supabase-only roles or functions, so it also runs on a local
-- PostgreSQL. Safe to run twice (IF NOT EXISTS). `gen_random_uuid()` is built in from PostgreSQL 13.
-- The migration runner wraps the file in a transaction: do not add BEGIN or COMMIT here.
--
-- COLUMNS follow the A02 `LineupEntry` model and the A13d lineup record: the player name exactly
-- as the source writes it, the role, the optional shirt number and position (the source's own
-- word, for example "Goalkeeper"), the source and the source's own player id. `lineup_key` is the
-- identity of the entry inside (match, source, team): the source player id when there is one,
-- otherwise the normalized name plus the shirt number (`validate/lineup_identity.py`). Nothing else.
--
-- `updated_at` means "last content change". It has no default: the application sets it, and only
-- when the content changes (every write may become a Realtime message). `source` is the source of
-- the row. TEXT with a CHECK, not a Postgres enum, so a later migration can extend the values.
--
-- THE DATABASE REJECTS BAD DATA ITSELF: a duplicate key, a second row with the same shirt number in
-- one team and source, an unknown role or source, a shirt number outside 0 to 99, a row for a
-- match or team that does not exist.
--
-- ROW LEVEL SECURITY is enabled and NO policy is created, as on every other table. Read-only
-- policies for the app come in B09 and Realtime in B10. The service connects as the table owner.

create table if not exists public.match_lineups (
    id text primary key default gen_random_uuid()::text,
    match_id text not null references public.matches (id),
    team_id text not null references public.teams (id),
    player_name text not null,
    lineup_key text not null,
    source_player_id text,
    role text not null,
    shirt_number smallint,
    position text,
    source text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null,
    constraint match_lineups_id_not_blank check (btrim(id) <> ''),
    -- The same entry cannot be stored twice for a match, source and team.
    constraint match_lineups_entry_unique unique (match_id, source, team_id, lineup_key),
    constraint match_lineups_role_valid check (role in ('starter', 'bench')),
    constraint match_lineups_source_valid check (
        source in ('flashscore', 'rubiscore', 'scores365')
    ),
    constraint match_lineups_shirt_number_range check (
        shirt_number is null or shirt_number between 0 and 99
    ),
    -- Text is stored exactly as the source writes it, without spaces at the ends (as the models
    -- strip it), and never empty.
    constraint match_lineups_player_name_clean check (
        btrim(player_name) <> '' and player_name = btrim(player_name)
    ),
    constraint match_lineups_lineup_key_clean check (
        btrim(lineup_key) <> '' and lineup_key = btrim(lineup_key)
    ),
    constraint match_lineups_source_player_id_clean check (
        source_player_id is null
        or (btrim(source_player_id) <> '' and source_player_id = btrim(source_player_id))
    ),
    constraint match_lineups_position_clean check (
        position is null or (btrim(position) <> '' and position = btrim(position))
    )
);

-- At most one row per shirt number in a team of a match and source, when there is a number.
create unique index if not exists match_lineups_shirt_number_unique
    on public.match_lineups (match_id, source, team_id, shirt_number)
    where shirt_number is not null;
-- The app's read: the lineup of a match, team by team, starters first (a role of 'bench' sorts
-- before 'starter', so the order is descending), then by shirt number. The id makes it stable.
create index if not exists match_lineups_match_order_idx
    on public.match_lineups (match_id, team_id, role desc, shirt_number nulls last, id);
-- The save step's batch read: the stored entries of one match and one source.
create index if not exists match_lineups_match_source_idx on public.match_lineups (match_id, source);

alter table public.match_lineups enable row level security;
