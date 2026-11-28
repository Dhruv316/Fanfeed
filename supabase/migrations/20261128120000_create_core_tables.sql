-- FanFeed migration 1 (build A04): leagues, teams, team_aliases, matches.
--
-- Plain PostgreSQL only: no Supabase-only roles or functions, so it also runs on a local
-- PostgreSQL. It is written to be harmless if run twice (IF NOT EXISTS, ON CONFLICT DO NOTHING).
-- The migration runner wraps it in a transaction: do not add BEGIN or COMMIT here.
--
-- Tables mirror the domain models in src/fanfeed/domain/models.py. Beyond the model fields there
-- are only keys, created_at timestamps and constraints. Times are timestamptz (UTC).
--
-- STATUS AND SOURCE are text with a CHECK constraint, not Postgres enums. A later migration
-- (A10 will settle the final status set) can extend a CHECK with two statements (drop the
-- constraint, add it again) inside a transaction. A Postgres enum can only gain values with
-- ALTER TYPE ... ADD VALUE (limited inside a transaction on older versions) and can never lose one.
--
-- IDS are opaque text, because the domain models use opaque string ids. Teams and matches get
-- their ids from the application (A08). Leagues use readable slugs.
--
-- ROW LEVEL SECURITY is enabled on every table and NO policy is created. With RLS on and no
-- policy, a role that does not own the table and has no BYPASSRLS sees no rows and can write
-- none. Read-only policies for the app come in B09. The service connects as the table owner.

create table if not exists public.leagues (
    id text primary key,
    name text not null,
    created_at timestamptz not null default now(),
    constraint leagues_id_not_blank check (btrim(id) <> ''),
    constraint leagues_name_not_blank check (btrim(name) <> ''),
    constraint leagues_name_key unique (name)
);

create table if not exists public.teams (
    id text primary key,
    name text not null,
    created_at timestamptz not null default now(),
    constraint teams_id_not_blank check (btrim(id) <> ''),
    constraint teams_name_not_blank check (btrim(name) <> '')
);

-- Source spelling of a team name -> internal team. One alias is valid once per source.
create table if not exists public.team_aliases (
    source text not null,
    alias text not null,
    team_id text not null references public.teams (id),
    created_at timestamptz not null default now(),
    constraint team_aliases_pkey primary key (source, alias),
    constraint team_aliases_source_valid check (source in ('flashscore', 'rubiscore', 'scores365')),
    constraint team_aliases_alias_not_blank check (btrim(alias) <> '')
);

create index if not exists team_aliases_team_id_idx on public.team_aliases (team_id);

create table if not exists public.matches (
    id text primary key,
    league_id text not null references public.leagues (id),
    kickoff timestamptz not null,
    home_team_id text not null references public.teams (id),
    away_team_id text not null references public.teams (id),
    status text not null,
    minute integer,
    added_time integer,
    home_score integer,
    away_score integer,
    source text not null,
    updated_at timestamptz not null,
    created_at timestamptz not null default now(),
    constraint matches_id_not_blank check (btrim(id) <> ''),
    -- The same match cannot be stored twice. A rescheduled match keeps its id and changes
    -- kickoff (A08 finds it through source mappings), so kickoff is part of the key.
    constraint matches_natural_key unique (league_id, home_team_id, away_team_id, kickoff),
    constraint matches_teams_differ check (home_team_id <> away_team_id),
    constraint matches_status_valid check (
        status in (
            'not_started', 'live', 'half_time', 'finished', 'postponed', 'cancelled', 'abandoned'
        )
    ),
    constraint matches_source_valid check (source in ('flashscore', 'rubiscore', 'scores365')),
    constraint matches_minute_not_negative check (minute is null or minute >= 0),
    constraint matches_added_time_positive check (added_time is null or added_time >= 1),
    constraint matches_added_time_needs_minute check (added_time is null or minute is not null),
    constraint matches_home_score_not_negative check (home_score is null or home_score >= 0),
    constraint matches_away_score_not_negative check (away_score is null or away_score >= 0),
    constraint matches_scores_both_or_none check ((home_score is null) = (away_score is null))
);

create index if not exists matches_kickoff_idx on public.matches (kickoff);

alter table public.leagues enable row level security;
alter table public.teams enable row level security;
alter table public.team_aliases enable row level security;
alter table public.matches enable row level security;

-- Seed: exactly the two leagues. No teams (A08 builds them from real fixtures).
-- The League model has no country field, so no country is stored.
insert into public.leagues (id, name)
values
    ('premier-league', 'Premier League'),
    ('la-liga', 'La Liga')
on conflict do nothing;
