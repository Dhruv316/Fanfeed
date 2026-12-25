-- FanFeed migration 7 (build A18a step 3): one link per match, source and kind.
--
-- The primary key of public.source_mappings, (source, kind, source_id), already links one source
-- id only once. Nothing stopped TWO source ids of one source from pointing at the same match
-- (source_mappings_match_id_idx is not unique). This index does.
--
-- The internal id of a `match` mapping is match_id (see migration 3). A `team` mapping has a
-- NULL match_id, and NULLs never collide in a unique index, so team rows are not restricted.
--
-- THIS FILE FAILS, and changes nothing, if the table already holds two rows with the same
-- source, kind and match_id. Check first (read only, no row is the good answer):
--   select source, kind, match_id, count(*) from public.source_mappings
--   where match_id is not null group by source, kind, match_id having count(*) > 1;
--
-- Plain PostgreSQL only. Safe to run twice (IF NOT EXISTS). No column, constraint, other index
-- or policy is changed. The migration runner wraps the file in a transaction: no BEGIN or COMMIT.

create unique index if not exists source_mappings_one_link_per_match
    on public.source_mappings (source, kind, match_id);
