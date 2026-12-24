-- FanFeed migration 6 (build A18 step 3): the scores365 team aliases.
--
-- Adds how the source scores365 writes the teams of both leagues to public.team_aliases.
-- Rows in this file: 40.
--
-- GENERATED from the reviewed seed data file
-- src/fanfeed/matching/data/scores365_alias_seed.json. Do not edit by hand: when that file
-- changes, regenerate. To regenerate, run this in the project folder:
--   uv run python -m fanfeed.matching.regenerate_scores365_alias_sql
-- Once this file has been applied to a database it must never change (the migration runner
-- refuses an edited file): put a later change of the data into a NEW migration.
--
-- Plain PostgreSQL only. Safe to run twice: on conflict do nothing, which relies on
-- team_aliases_pkey, the primary key (source, alias). No table, column, constraint or policy
-- is changed. The migration runner wraps the file in a transaction: no BEGIN or COMMIT here.
-- team_id is teams.id, the Flashscore team id of the A08 seed migration. A team that does not
-- exist breaks the foreign key of team_aliases.team_id: the migration fails, nothing is kept.

insert into public.team_aliases (source, alias, team_id)
values
    -- premier-league
    ('scores365', 'Arsenal', 'hA1Zm19f'),
    ('scores365', 'Aston Villa', 'W00wmLO0'),
    ('scores365', 'Bournemouth', 'OtpNdwrc'),
    ('scores365', 'Brentford', 'xYe7DwID'),
    ('scores365', 'Brighton', '2XrRecc3'),
    ('scores365', 'Chelsea', '4fGZN2oK'),
    ('scores365', 'Coventry', 'GOvB22xg'),
    ('scores365', 'Crystal Palace', 'AovF1Mia'),
    ('scores365', 'Everton', 'KluSTr9s'),
    ('scores365', 'Fulham', '69ZiU2Om'),
    ('scores365', 'Hull City', 'S66R0t75'),
    ('scores365', 'Ipswich', 'thqhB2MB'),
    ('scores365', 'Leeds United', 'tUxUbLR2'),
    ('scores365', 'Liverpool', 'lId4TMwf'),
    ('scores365', 'Manchester City', 'Wtn9Stg0'),
    ('scores365', 'Manchester United', 'ppjDR086'),
    ('scores365', 'Newcastle United', 'p6ahwuwJ'),
    ('scores365', 'Nottingham Forest', 'UsushcZr'),
    ('scores365', 'Sunderland', 'WSzc94ws'),
    ('scores365', 'Tottenham', 'UDg08Ohm'),
    -- la-liga
    ('scores365', 'Alaves', 'hxt57t2q'),
    ('scores365', 'Athletic Bilbao', 'IP5zl0cJ'),
    ('scores365', 'Atletico Madrid', 'jaarqpLQ'),
    ('scores365', 'Celta Vigo', '8pvUZFhf'),
    ('scores365', 'Deportivo A Coruña', 'Q51ZzMS6'),
    ('scores365', 'Elche', '4jl02tPF'),
    ('scores365', 'Espanyol', 'QFfPdh1J'),
    ('scores365', 'FC Barcelona', 'SKbpVP5K'),
    ('scores365', 'Getafe', 'dboeiWOt'),
    ('scores365', 'Levante', 'G8FL0ShI'),
    ('scores365', 'Malaga', '25tIqYiJ'),
    ('scores365', 'Osasuna', 'ETdxjU8a'),
    ('scores365', 'Racing Santander', 'nVpEwOrl'),
    ('scores365', 'Rayo Vallecano', '8bcjFy6O'),
    ('scores365', 'Real Betis', 'vJbTeCGP'),
    ('scores365', 'Real Madrid', 'W8mj7MDD'),
    ('scores365', 'Real Sociedad', 'jNvak2f3'),
    ('scores365', 'Sevilla', 'h8oAv4Ts'),
    ('scores365', 'Valencia', 'CQeaytrD'),
    ('scores365', 'Villarreal', 'lUatW5jE')
on conflict do nothing;
