-- FanFeed migration 5 (build A14a step 1): match_lineups.
--
-- One row per player of the OFFICIAL lineup of a team in a match, per source. It is a CURRENT
-- SNAPSHOT, not a history: rows are added and updated as the official lineup changes, and a
-- player removed before kickoff (confirmed by a second poll) is deleted by the one removal path
-- of a later step. A predicted lineup is never stored. Rows of different sources sit side by
-- side. The repository and the save step come in later steps of A14a: this file only creates the
-- table and the rules the database itself enforces.
--
-- ROW LEVEL SECURITY is enabled and NO policy is created, as on every other table: nothing but
-- the service (the table owner) may read or write yet. Read-only policies for the app come in B09
-- and Realtime in B10.
--
-- Plain PostgreSQL only: no Supabase-only roles or functions, so it also runs on a local
-- PostgreSQL. Safe to run twice (IF NOT EXISTS). `gen_random_uuid()` is built in from PostgreSQL 13.
-- The migration runner wraps the file in a transaction: do not add BEGIN or COMMIT here.
--
-- `lineup_key` identifies the player inside (match, source, team): see
-- src/fanfeed/validate/lineup_identity.py. `player_name` and `position` are the source's own words,
-- without spaces at the ends (as the record models strip them). `updated_at` means "last content
-- change": it has no default, the application sets it only when the content changes.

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
    -- One player once per match, source and team.
    constraint match_lineups_player_unique unique (match_id, source, team_id, lineup_key),
    constraint match_lineups_role_valid check (role in ('starter', 'bench')),
    constraint match_lineups_source_valid check (source in ('flashscore', 'rubiscore', 'scores365')),
    constraint match_lineups_shirt_number_range check (
        shirt_number is null or shirt_number between 0 and 99
    ),
    constraint match_lineups_lineup_key_clean check (
        btrim(lineup_key) <> '' and lineup_key = btrim(lineup_key)
    ),
    constraint match_lineups_text_clean check (
        btrim(player_name) <> ''
        and player_name = btrim(player_name)
        and (
            source_player_id is null
            or (btrim(source_player_id) <> '' and source_player_id = btrim(source_player_id))
        )
        and (position is null or (btrim(position) <> '' and position = btrim(position)))
    )
);

-- A shirt number is worn by one player per match, source and team. Rows without one are free.
create unique index if not exists match_lineups_shirt_number_unique
    on public.match_lineups (match_id, source, team_id, shirt_number)
    where shirt_number is not null;

-- The app's read: the lineups of a match.
create index if not exists match_lineups_match_idx on public.match_lineups (match_id);
-- The save step's batch read: the stored rows of one match and one source.
create index if not exists match_lineups_match_source_idx
    on public.match_lineups (match_id, source);

alter table public.match_lineups enable row level security;
