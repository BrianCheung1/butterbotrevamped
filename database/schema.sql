CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    balance INTEGER DEFAULT 0,
    daily_streak INTEGER DEFAULT 0,
    last_daily_at TIMESTAMP DEFAULT NULL,
    daily_reminder_sent_date DATE DEFAULT NULL,
    best_daily_streak INTEGER NOT NULL DEFAULT 0
);

-- Every wallet and bank change and why (economy/ledger.py has the reasons).
-- Work clicks close together share one row (count). Kept for 90 days.
CREATE TABLE IF NOT EXISTS money_ledger (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    at TEXT NOT NULL,
    account TEXT NOT NULL DEFAULT 'wallet',  -- 'wallet' or 'bank'
    change INTEGER NOT NULL,
    balance INTEGER NOT NULL,  -- the account's balance after
    reason TEXT NOT NULL,
    other_id INTEGER,  -- the other player in a gift or steal; who set an admin change
    note TEXT,  -- the game, tool, title...
    count INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_money_ledger_user ON money_ledger(user_id, id);

-- The economy's totals, taken each night after interest. Kept for good.
CREATE TABLE IF NOT EXISTS economy_snapshots (
    day TEXT PRIMARY KEY,
    players INTEGER NOT NULL,
    wallets INTEGER NOT NULL,
    banks INTEGER NOT NULL,
    active INTEGER NOT NULL,  -- players whose money moved that day
    richest_id INTEGER,
    richest_total INTEGER NOT NULL,
    taken_at TEXT NOT NULL
);

-- Wins, losses and totals per game (roll, blackjack, slots).
CREATE TABLE IF NOT EXISTS user_game_stats (
    user_id INTEGER PRIMARY KEY,
    rolls_won INTEGER DEFAULT 0,
    rolls_lost INTEGER DEFAULT 0,
    rolls_played INTEGER DEFAULT 0,
    rolls_total_won INTEGER DEFAULT 0,
    rolls_total_lost INTEGER DEFAULT 0,
    blackjacks_won INTEGER DEFAULT 0,
    blackjacks_lost INTEGER DEFAULT 0,
    blackjacks_played INTEGER DEFAULT 0,
    blackjacks_total_won INTEGER DEFAULT 0,
    blackjacks_total_lost INTEGER DEFAULT 0,
    slots_won INTEGER DEFAULT 0,
    slots_lost INTEGER DEFAULT 0,
    slots_played INTEGER DEFAULT 0,
    slots_total_won INTEGER DEFAULT 0,
    slots_total_lost INTEGER DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS roll_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    user_roll INTEGER NOT NULL,
    dealer_roll INTEGER NOT NULL,
    result TEXT NOT NULL,
    amount INTEGER NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- Each player's last bet on each game: the default when they leave the amount out.
CREATE TABLE IF NOT EXISTS last_bets (
    user_id INTEGER NOT NULL,
    game TEXT NOT NULL,
    amount INTEGER NOT NULL,
    PRIMARY KEY (user_id, game)
);

CREATE TABLE IF NOT EXISTS user_heist_stats (
    user_id INTEGER PRIMARY KEY,
    heists_joined INTEGER DEFAULT 0,
    heists_won INTEGER DEFAULT 0,
    heists_lost INTEGER DEFAULT 0,
    total_loot_gained INTEGER DEFAULT 0,
    total_loot_lost INTEGER DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_steal_stats (
    user_id INTEGER PRIMARY KEY,
    steals_attempted INTEGER DEFAULT 0,
    steals_successful INTEGER DEFAULT 0,
    steals_failed INTEGER DEFAULT 0,
    total_amount_stolen INTEGER DEFAULT 0,
    amount_lost_to_failed_steals INTEGER DEFAULT 0,
    amount_stolen_by_others INTEGER DEFAULT 0,
    times_stolen_from INTEGER DEFAULT 0,
    amount_gained_from_failed_steals INTEGER DEFAULT 0,
    last_stolen_from_at TIMESTAMP DEFAULT NULL,
    last_stole_from_other_at TIMESTAMP DEFAULT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- Items bought in the shop (tools); titles are in user_titles.
CREATE TABLE IF NOT EXISTS user_inventory (
    user_id INTEGER,
    item_name TEXT,
    quantity INTEGER DEFAULT 1,
    PRIMARY KEY(user_id, item_name),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- The tool each player works with.
CREATE TABLE IF NOT EXISTS user_equipped_tools (
    user_id INTEGER PRIMARY KEY,
    pickaxe TEXT,
    fishingrod TEXT,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_bank_stats (
    user_id INTEGER PRIMARY KEY,
    bank_balance INTEGER DEFAULT 0,
    bank_cap INTEGER DEFAULT 1000000,
    bank_level INTEGER DEFAULT 1,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_work_stats (
    user_id INTEGER PRIMARY KEY,
    total_mining INTEGER DEFAULT 0,
    total_mining_value INTEGER DEFAULT 0,
    mining_level INTEGER DEFAULT 1,
    mining_xp INTEGER DEFAULT 0,
    total_fishing INTEGER DEFAULT 0,
    total_fishing_value INTEGER DEFAULT 0,
    fishing_level INTEGER DEFAULT 1,
    fishing_xp INTEGER DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- Valorant players the bot tracks, for the leaderboard. Valorant tables keep the
-- times the Henrik API gives (ISO 8601), not clock.to_db_time.
-- (Called "players" until it was renamed; see migrations.RENAMED_TABLES.)
CREATE TABLE IF NOT EXISTS valorant_players (
    name TEXT NOT NULL,
    tag TEXT NOT NULL,
    rank TEXT,
    elo INTEGER,
    last_updated TIMESTAMP,
    puuid TEXT,
    shown_name TEXT, -- as Riot writes it; name and tag are lower-case keys
    shown_tag TEXT,
    PRIMARY KEY (name, tag)
);

-- TFT players looked up (names and tags lower-case; shown_* as Riot writes them),
-- for autocomplete and the leaderboard. Times are clock.to_db_time.
CREATE TABLE IF NOT EXISTS tft_players (
    name TEXT NOT NULL,
    tag TEXT NOT NULL,
    region TEXT NOT NULL,
    puuid TEXT NOT NULL,
    rank TEXT,
    lp INTEGER,
    updated_at TEXT NOT NULL,
    shown_name TEXT,
    shown_tag TEXT,
    PRIMARY KEY (name, tag)
);

-- TFT games, saved once each with all 8 players (compact JSON); started_at is
-- clock.to_db_time.
CREATE TABLE IF NOT EXISTS tft_games (
    match_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    queue INTEGER,
    data TEXT NOT NULL
);

-- TFT unit, item, trait and augment names by their Riot id, from Community Dragon.
CREATE TABLE IF NOT EXISTS tft_names (
    api_name TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

-- Live Valorant games, saved once each with all 10 players (compact JSON).
-- Riot accounts people linked with /link (decision 0010): one per Discord user,
-- used when they leave the name out of /valorant and /tft commands. name and
-- tag as Riot writes them; each game's own puuid (they differ) and region.
CREATE TABLE IF NOT EXISTS riot_links (
    user_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    tag TEXT NOT NULL,
    valorant_puuid TEXT,
    valorant_region TEXT,
    tft_puuid TEXT,
    tft_region TEXT,
    linked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS valorant_games (
    match_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    season TEXT,
    data TEXT NOT NULL
);
-- The newest game (the act running now) without reading every saved game.
CREATE INDEX IF NOT EXISTS idx_valorant_games_started_at ON valorant_games(started_at);

-- Each saved game's round log (rounds.round_log): every round's winner, plant,
-- defuse, each player's economy and the kills, for stats built on rounds.
CREATE TABLE IF NOT EXISTS valorant_rounds (
    match_id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);

-- Each looked-up player's Competitive match list from Riot, newest first.
CREATE TABLE IF NOT EXISTS valorant_history (
    puuid TEXT NOT NULL,
    match_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    PRIMARY KEY (puuid, match_id)
);

-- Every match from complete_from to the newest is in valorant_history.
-- list_end: Riot's list goes no further back; deep_end: neither does HenrikDev's.
CREATE TABLE IF NOT EXISTS valorant_history_sync (
    puuid TEXT PRIMARY KEY,
    complete_from TEXT NOT NULL,
    list_end INTEGER NOT NULL DEFAULT 0,
    deep_end INTEGER NOT NULL DEFAULT 0
);

-- /valorant stats messages still loading, so a restart can pick them up again.
-- token: the interaction's reply token (Discord accepts it for 15 minutes).
CREATE TABLE IF NOT EXISTS valorant_loading (
    message_id INTEGER PRIMARY KEY,
    channel_id INTEGER,
    token TEXT NOT NULL,
    owner_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    tag TEXT NOT NULL,
    region TEXT NOT NULL,
    period TEXT NOT NULL,
    started_at TEXT NOT NULL
);

-- All-time command use, for /bot-stats.
CREATE TABLE IF NOT EXISTS command_usage (
    name TEXT PRIMARY KEY,
    uses INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    last_used TEXT
);

-- Tables no feature uses any more. Unused columns are dropped in
-- butterbot/core/migrations.py (SQLite can't drop a column "if exists").
DROP TABLE IF EXISTS steam_games;
DROP TABLE IF EXISTS reminders;
DROP TABLE IF EXISTS interactions;
DROP TABLE IF EXISTS user_player_stats;
DROP TABLE IF EXISTS user_buffs;  -- shop buffs, removed
-- Patch notes drafted from PRs, replaced by CHANGELOG.md (patch_releases).
DROP TABLE IF EXISTS patch_notes;
DROP TABLE IF EXISTS patch_drafts;
DROP TABLE IF EXISTS announced_prs;

-- Tables from an unreleased draft of the above.
DROP TABLE IF EXISTS valorant_matches;
DROP TABLE IF EXISTS valorant_sync;

CREATE TABLE IF NOT EXISTS movies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    imdb_id TEXT NOT NULL,
    imdb_link TEXT,
    added_by_id INTEGER NOT NULL,
    added_by_name TEXT NOT NULL,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    -- OMDb's details, saved when the movie is added (decision 0012)
    year TEXT,
    runtime TEXT,
    genre TEXT,
    director TEXT,
    actors TEXT,
    plot TEXT,
    poster TEXT,
    imdb_rating TEXT,
    watched_at TIMESTAMP,
    watched_by_id INTEGER,
    watched_by_name TEXT,
    added_note TEXT,  -- what the adder wrote about it (optional)
    watching_at TIMESTAMP,  -- when someone pressed Now watching (cleared once watched)
    watching_by_name TEXT,
    UNIQUE (guild_id, imdb_id)
);

-- Each posted movie board (/movies): everyone who posts one has their own and
-- turns its pages; owner_id 0 is the board from before (decision 0018).
CREATE TABLE IF NOT EXISTS movie_boards (
    message_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    page_watching INTEGER NOT NULL DEFAULT 0,
    page_to_watch INTEGER NOT NULL DEFAULT 0,
    page_watched INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS movie_boards_guild ON movie_boards (guild_id);

-- Each person's score for a movie on their server's list, 1 to 10.
CREATE TABLE IF NOT EXISTS movie_ratings (
    guild_id INTEGER NOT NULL,
    imdb_id TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10),
    comment TEXT,  -- what they wrote with their score (optional)
    rated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, imdb_id, user_id)
);

CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER PRIMARY KEY,
    interest_channel_id INTEGER,
    patchnotes_channel_id INTEGER,
    leaderboard_announcements_channel_id INTEGER,
    mod_log_channel_id INTEGER,
    error_log_channel_id INTEGER,
    crash_log_channel_id INTEGER,
    backups_channel_id INTEGER,
    servers_channel_id INTEGER,  -- the owner's: the bot joined or left a server
    mod_log_events TEXT,  -- comma-separated event keys; NULL: every event
    leaderboard_events TEXT,  -- the same, for the Daily leaderboards posts
    movie_board_channel_id INTEGER,  -- the board from before movie_boards,
    -- kept until a mod's /movies replaces it (decision 0018)
    movie_board_message_id INTEGER
);

-- Messages with attachments or stickers, so delete and edit logs can show
-- them. Kept 30 days (features/logs).
CREATE TABLE IF NOT EXISTS message_logs (
    message_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    author_id INTEGER NOT NULL,
    content TEXT,
    attachments TEXT,
    created_at TIMESTAMP NOT NULL,
    deleted_at TIMESTAMP DEFAULT NULL,
    edited_before TEXT DEFAULT NULL,
    edited_after TEXT DEFAULT NULL,
    edited_at TIMESTAMP DEFAULT NULL
);

-- Indexes that only repeated a table's primary key (it's already indexed).
DROP INDEX IF EXISTS idx_users_user_id;
DROP INDEX IF EXISTS idx_game_stats_user_id;
DROP INDEX IF EXISTS idx_players_name_tag;
DROP INDEX IF EXISTS idx_bank_stats_user_id;
DROP INDEX IF EXISTS idx_work_stats_user_id;
DROP INDEX IF EXISTS idx_steal_stats_user_id;
DROP INDEX IF EXISTS idx_inventory_user_id;
DROP INDEX IF EXISTS idx_guild_settings_guild_id;

CREATE INDEX IF NOT EXISTS idx_roll_history_user_id_timestamp ON roll_history(user_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_message_logs_created_at ON message_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_valorant_history_time ON valorant_history(puuid, started_at);
CREATE INDEX IF NOT EXISTS idx_bank_stats_balance ON user_bank_stats(bank_balance DESC);
CREATE INDEX IF NOT EXISTS idx_work_mining_level ON user_work_stats(mining_level DESC);
CREATE INDEX IF NOT EXISTS idx_work_fishing_level ON user_work_stats(fishing_level DESC);
CREATE INDEX IF NOT EXISTS idx_steal_last_stolen ON user_steal_stats(last_stolen_from_at);
CREATE INDEX IF NOT EXISTS idx_users_balance ON users(balance DESC);
-- Bot uptime: the last heartbeat, and periods the bot was offline.
-- Timers such as daily streaks leave offline time out.
CREATE TABLE IF NOT EXISTS bot_heartbeat (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_seen TIMESTAMP NOT NULL
);

-- Titles a player bought; at most one is shown next to their name.
CREATE TABLE IF NOT EXISTS user_titles (
    user_id INTEGER NOT NULL,
    title_key TEXT NOT NULL,
    shown INTEGER NOT NULL DEFAULT 0,
    bought_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, title_key)
);

-- The daily lottery: tickets for each draw date (UTC), and each draw's result.
CREATE TABLE IF NOT EXISTS lottery_tickets (
    draw_date TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    tickets INTEGER NOT NULL,  -- bought
    free_tickets INTEGER NOT NULL DEFAULT 0,  -- saved /daily tickets used
    PRIMARY KEY (draw_date, user_id)
);

CREATE TABLE IF NOT EXISTS lottery_draws (
    draw_date TEXT PRIMARY KEY,
    winner_id INTEGER NOT NULL,  -- the biggest winner, 0 if nobody hit
    pot INTEGER NOT NULL,  -- the jackpot at the draw
    tickets INTEGER NOT NULL,
    players INTEGER NOT NULL,
    drawn_at TIMESTAMP NOT NULL,
    jackpot INTEGER NOT NULL DEFAULT 0  -- paid out, 0 if nobody hit
);

-- Who won each draw's jackpot, and how much (it's split if several hit).
CREATE TABLE IF NOT EXISTS lottery_winners (
    draw_date TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    PRIMARY KEY (draw_date, user_id)
);

-- Each purchase or use of free tickets, for the public panel's activity list.
-- Kept for the last 7 draws.
CREATE TABLE IF NOT EXISTS lottery_activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draw_date TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    paid INTEGER NOT NULL,  -- tickets bought
    free INTEGER NOT NULL,  -- saved free tickets used
    at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS lottery_activity_by_draw
    ON lottery_activity (draw_date, id);

-- Free tickets from /daily, saved until the player uses them in /lottery.
-- last_given is the UTC date of the last one, so it's one a day.
CREATE TABLE IF NOT EXISTS lottery_saved_tickets (
    user_id INTEGER PRIMARY KEY,
    saved INTEGER NOT NULL DEFAULT 0,
    last_given TEXT
);

-- The lottery jackpot, carried from draw to draw until someone wins it.
CREATE TABLE IF NOT EXISTS lottery_jackpot (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    amount INTEGER NOT NULL
);

-- A row here means the bot shut down cleanly last time. Removed on startup,
-- so a missing row at startup means it crashed or was killed.
CREATE TABLE IF NOT EXISTS bot_clean_stop (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    stopped_at TIMESTAMP NOT NULL
);

-- The commit the bot last started on, to list what changed at the next start.
CREATE TABLE IF NOT EXISTS bot_version (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    commit_sha TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bot_downtime (
    started_at TIMESTAMP NOT NULL,
    ended_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bot_downtime_ended ON bot_downtime(ended_at);

-- Bets taken from a wallet but not yet paid out. Refunded on startup, so a
-- restart mid-game doesn't lose anyone's stake.
CREATE TABLE IF NOT EXISTS open_bets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    game TEXT NOT NULL,
    amount INTEGER NOT NULL,
    placed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- CHANGELOG.md versions already posted to the patch notes channels.
CREATE TABLE IF NOT EXISTS patch_releases (
    version TEXT PRIMARY KEY,
    announced_at TEXT NOT NULL
);

-- The shape of the slash commands last sent to Discord, per scope, so startup
-- syncs only when they changed.
CREATE TABLE IF NOT EXISTS command_sync (
    scope TEXT PRIMARY KEY,
    hash TEXT NOT NULL
);

-- Every finished roll, slots, blackjack and heist game for the last 30 days,
-- for sessions and the 7-day trend in /stats.
CREATE TABLE IF NOT EXISTS game_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    game TEXT NOT NULL,
    bet INTEGER NOT NULL,
    net INTEGER NOT NULL,
    played_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS game_log_by_user ON game_log (user_id, played_at);

-- Each player's gambling records since `since` (when tracking began for them).
-- streak: +n for n wins in a row, -n for n losses in a row.
CREATE TABLE IF NOT EXISTS game_records (
    user_id INTEGER PRIMARY KEY,
    since TIMESTAMP NOT NULL,
    games INTEGER DEFAULT 0,
    wagered INTEGER DEFAULT 0,
    streak INTEGER DEFAULT 0,
    best_win_streak INTEGER DEFAULT 0,
    worst_loss_streak INTEGER DEFAULT 0,
    biggest_win INTEGER DEFAULT 0,
    biggest_win_game TEXT,
    biggest_win_at TIMESTAMP,
    biggest_loss INTEGER DEFAULT 0,
    biggest_loss_game TEXT,
    biggest_loss_at TIMESTAMP
);

-- Emoji requests waiting for a moderator (decision 0016), so Approve and Deny work
-- after a restart and an unanswered one still expires. The image is the request
-- message's own attachment; a row goes once the request is answered or expires.
CREATE TABLE IF NOT EXISTS emote_requests (
    message_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    requester_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

-- Pool bets (decision 0017): someone's own question and 2-5 answers. A stake leaves the wallet when
-- placed (Reason.BET) and comes back as winnings or a refund when the bet is
-- settled. Times are clock.to_db_time.
CREATE TABLE IF NOT EXISTS bets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER,
    created_by INTEGER NOT NULL,
    question TEXT, -- always set (added as a column to the first test table)
    answers TEXT, -- JSON {key: answer}, keys "0" to "4"
    opened_at TEXT NOT NULL,
    closes_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', -- open, settled, refunded
    winner TEXT, -- the right answer's key
    note TEXT, -- why it was refunded, or who settled it by hand
    settled_at TEXT,
    reposted INTEGER NOT NULL DEFAULT 0 -- 1 once the card was sent again when betting closed
);
CREATE INDEX IF NOT EXISTS idx_bets_status ON bets(status);

CREATE TABLE IF NOT EXISTS bet_stakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bet_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    side TEXT NOT NULL,
    amount INTEGER NOT NULL,
    placed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bet_stakes_bet ON bet_stakes(bet_id);

-- The Activity's daily games (decision 0020): one row per game, day and player.
-- A run's moves are kept in `detail`; `score` is set once it's finished.
CREATE TABLE IF NOT EXISTS activity_scores (
    game TEXT NOT NULL, -- 'blackjack'
    day TEXT NOT NULL, -- the UTC day the run started: 2027-01-02
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL, -- their Discord name when they played
    detail TEXT NOT NULL, -- JSON: the run's moves
    score INTEGER, -- NULL until finished
    started_at TEXT NOT NULL,
    finished_at TEXT,
    PRIMARY KEY (game, day, user_id)
);
CREATE INDEX IF NOT EXISTS idx_activity_scores_day ON activity_scores(game, day);
