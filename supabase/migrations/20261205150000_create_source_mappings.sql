-- FanFeed migration 3 (build A08a part 2): source_mappings.
--
-- A source's own id is linked to our internal id ONCE, here (docs/04, "Matching across sources").
-- Only the `match` kind is used by the code that exists today. `team` is reserved for A18.
--
-- Plain PostgreSQL only: no Supabase-only roles or functions, so it also runs on a local
-- PostgreSQL. Safe to run twice (IF NOT EXISTS). No rows are seeded.
-- The migration runner wraps the file in a transaction: do not add BEGIN or COMMIT here.
--
-- ONE INTERNAL-ID COLUMN PER KIND. A single "internal id" text column could not carry a foreign
-- key, because a match id and a team id live in different tables. So there are two nullable
-- columns, `match_id` (references matches) and `team_id` (references teams), and a CHECK that
-- exactly the one that belongs to `kind` is set. This keeps the foreign keys real: a mapping can
-- never point at a match or team that does not exist.
--
-- The foreign keys use the default NO ACTION: a match or a team that has a mapping cannot be
-- deleted by accident. FanFeed never deletes matches or teams.
--
-- The source's own id is stored exactly as given (no trimming, no case change); it only must not
-- be empty. ROW LEVEL SECURITY is enabled and NO policy is created, as on every other table.

create table if not exists public.source_mappings (
    source text not null,
    kind text not null,
    source_id text not null,
    match_id text references public.matches (id),
    team_id text references public.teams (id),
    created_at timestamptz not null default now(),
    -- The primary key is the unique constraint: one source id is linked once per source and kind.
    constraint source_mappings_pkey primary key (source, kind, source_id),
    constraint source_mappings_source_valid check (
        source in ('flashscore', 'rubiscore', 'scores365')
    ),
    constraint source_mappings_kind_valid check (kind in ('match', 'team')),
    constraint source_mappings_source_id_not_blank check (btrim(source_id) <> ''),
    constraint source_mappings_one_target check (
        (kind = 'match' and match_id is not null and team_id is null)
        or (kind = 'team' and team_id is not null and match_id is null)
    )
);

create index if not exists source_mappings_match_id_idx on public.source_mappings (match_id);
create index if not exists source_mappings_team_id_idx on public.source_mappings (team_id);

alter table public.source_mappings enable row level security;
