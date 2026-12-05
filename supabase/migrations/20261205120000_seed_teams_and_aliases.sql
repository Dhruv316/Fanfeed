-- FanFeed migration 2 (build A08 part 3.2): seed the teams and their Flashscore aliases.
--
-- GENERATED from src/fanfeed/matching/data/team_seed.json. Do not edit by hand.
-- To regenerate, run this in the project folder:
--   uv run python -m fanfeed.matching.regenerate_team_seed_sql
--
-- Plain PostgreSQL only. Safe to run twice: every insert ends with on conflict do nothing.
-- The migration runner wraps the file in a transaction: there is no BEGIN or COMMIT here.
-- teams.id is the Flashscore team id and teams.name the official name, both as in the seed
-- file. Texts are standard SQL literals in single quotes; a single quote inside a text is
-- doubled. The teams table has no league column, so the league only groups the rows below.

insert into public.teams (id, name)
values
    -- la-liga
    ('hxt57t2q', 'Alaves'),
    ('IP5zl0cJ', 'Ath Bilbao'),
    ('jaarqpLQ', 'Atl. Madrid'),
    ('SKbpVP5K', 'Barcelona'),
    ('vJbTeCGP', 'Betis'),
    ('8pvUZFhf', 'Celta Vigo'),
    ('Q51ZzMS6', 'Dep. A Coruna'),
    ('4jl02tPF', 'Elche'),
    ('QFfPdh1J', 'Espanyol'),
    ('dboeiWOt', 'Getafe'),
    ('G8FL0ShI', 'Levante'),
    ('25tIqYiJ', 'Malaga'),
    ('ETdxjU8a', 'Osasuna'),
    ('nVpEwOrl', 'Racing Santander'),
    ('8bcjFy6O', 'Rayo Vallecano'),
    ('W8mj7MDD', 'Real Madrid'),
    ('jNvak2f3', 'Real Sociedad'),
    ('h8oAv4Ts', 'Sevilla'),
    ('CQeaytrD', 'Valencia'),
    ('lUatW5jE', 'Villarreal'),
    -- premier-league
    ('hA1Zm19f', 'Arsenal'),
    ('W00wmLO0', 'Aston Villa'),
    ('OtpNdwrc', 'Bournemouth'),
    ('xYe7DwID', 'Brentford'),
    ('2XrRecc3', 'Brighton'),
    ('4fGZN2oK', 'Chelsea'),
    ('GOvB22xg', 'Coventry'),
    ('AovF1Mia', 'Crystal Palace'),
    ('KluSTr9s', 'Everton'),
    ('69ZiU2Om', 'Fulham'),
    ('S66R0t75', 'Hull'),
    ('thqhB2MB', 'Ipswich'),
    ('tUxUbLR2', 'Leeds'),
    ('lId4TMwf', 'Liverpool'),
    ('Wtn9Stg0', 'Manchester City'),
    ('ppjDR086', 'Manchester Utd'),
    ('p6ahwuwJ', 'Newcastle'),
    ('UsushcZr', 'Nottingham'),
    ('WSzc94ws', 'Sunderland'),
    ('UDg08Ohm', 'Tottenham')
on conflict do nothing;

insert into public.team_aliases (source, alias, team_id)
values
    -- la-liga
    ('flashscore', 'Alaves', 'hxt57t2q'),
    ('flashscore', 'Ath Bilbao', 'IP5zl0cJ'),
    ('flashscore', 'Atl. Madrid', 'jaarqpLQ'),
    ('flashscore', 'Barcelona', 'SKbpVP5K'),
    ('flashscore', 'Betis', 'vJbTeCGP'),
    ('flashscore', 'Celta Vigo', '8pvUZFhf'),
    ('flashscore', 'Dep. A Coruna', 'Q51ZzMS6'),
    ('flashscore', 'Elche', '4jl02tPF'),
    ('flashscore', 'Espanyol', 'QFfPdh1J'),
    ('flashscore', 'Getafe', 'dboeiWOt'),
    ('flashscore', 'Levante', 'G8FL0ShI'),
    ('flashscore', 'Malaga', '25tIqYiJ'),
    ('flashscore', 'Osasuna', 'ETdxjU8a'),
    ('flashscore', 'Racing Santander', 'nVpEwOrl'),
    ('flashscore', 'Rayo Vallecano', '8bcjFy6O'),
    ('flashscore', 'Real Madrid', 'W8mj7MDD'),
    ('flashscore', 'Real Sociedad', 'jNvak2f3'),
    ('flashscore', 'Sevilla', 'h8oAv4Ts'),
    ('flashscore', 'Valencia', 'CQeaytrD'),
    ('flashscore', 'Villarreal', 'lUatW5jE'),
    -- premier-league
    ('flashscore', 'Arsenal', 'hA1Zm19f'),
    ('flashscore', 'Aston Villa', 'W00wmLO0'),
    ('flashscore', 'Bournemouth', 'OtpNdwrc'),
    ('flashscore', 'Brentford', 'xYe7DwID'),
    ('flashscore', 'Brighton', '2XrRecc3'),
    ('flashscore', 'Chelsea', '4fGZN2oK'),
    ('flashscore', 'Coventry', 'GOvB22xg'),
    ('flashscore', 'Crystal Palace', 'AovF1Mia'),
    ('flashscore', 'Everton', 'KluSTr9s'),
    ('flashscore', 'Fulham', '69ZiU2Om'),
    ('flashscore', 'Hull', 'S66R0t75'),
    ('flashscore', 'Ipswich', 'thqhB2MB'),
    ('flashscore', 'Leeds', 'tUxUbLR2'),
    ('flashscore', 'Liverpool', 'lId4TMwf'),
    ('flashscore', 'Manchester City', 'Wtn9Stg0'),
    ('flashscore', 'Manchester Utd', 'ppjDR086'),
    ('flashscore', 'Newcastle', 'p6ahwuwJ'),
    ('flashscore', 'Nottingham', 'UsushcZr'),
    ('flashscore', 'Sunderland', 'WSzc94ws'),
    ('flashscore', 'Tottenham', 'UDg08Ohm')
on conflict do nothing;
