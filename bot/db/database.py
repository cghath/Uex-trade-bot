"""SQLite persistence: price alerts and cached trade-log entries.

Uses aiosqlite so DB calls don't block the Discord event loop. Schema is created/
migrated idempotently on startup via CREATE TABLE IF NOT EXISTS.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, AsyncIterator

import aiosqlite
from cryptography.fernet import Fernet, InvalidToken

from bot.uex.server_analytics import DEFAULT_INVITE_LABELS
from bot.uex.trading_preferences import DEFAULT_TRADING_PREFERENCES, UNSET

logger = logging.getLogger("uexbot.database")

from bot.uex.marketplace import compute_liquidity_score, sell_count_unknown
from bot.uex.route_confidence import coalesce_report_count
from bot.uex.blueprint_materials import BlueprintRecipe, MaterialUse
from bot.uex.blueprints import BlueprintMission, BlueprintRef, SnapshotState

# How long hourly liquidity snapshots are kept on the bot's own disk: twice the longest
# window any command reads (/liquidity-trends' 7 days). See update_liquidity_scores.
LIQUIDITY_SNAPSHOT_RETENTION_DAYS = 14
# Pruning batch size and per-call cap - see Database.prune_liquidity_snapshots.
LIQUIDITY_PRUNE_BATCH_ROWS = 5000
LIQUIDITY_PRUNE_MAX_BATCHES = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS price_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER,
    channel_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    commodity_name TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('sell_at_least', 'buy_at_most')),
    target_price REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    triggered_at TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    -- Where it arrives: 'personal' = DM, 'global' = channel_id with a ping. Same values on
    -- all three alert tables. The default is for rows from before the option existed (all
    -- channel alerts); new alerts are written with an explicit scope, DM by default.
    scope TEXT NOT NULL DEFAULT 'global' CHECK (scope IN ('personal', 'global'))
);

CREATE INDEX IF NOT EXISTS idx_price_alerts_active ON price_alerts (active);

CREATE TABLE IF NOT EXISTS trade_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    commodity_name TEXT NOT NULL,
    terminal_name TEXT,
    quantity_scu REAL,
    unit_price REAL,
    operation TEXT NOT NULL CHECK (operation IN ('buy', 'sell')),
    logged_at TEXT NOT NULL DEFAULT (datetime('now')),
    note TEXT
);

CREATE INDEX IF NOT EXISTS idx_trade_log_user ON trade_log (user_id);

CREATE TABLE IF NOT EXISTS user_credentials (
    user_id INTEGER PRIMARY KEY,
    encrypted_secret_key TEXT NOT NULL,
    linked_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS user_ship_preference (
    user_id INTEGER PRIMARY KEY,
    ship_name TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Saved route-filtering defaults, applied whenever a route command's matching option is
-- left unset so a user doesn't have to repeat the same options every call. risk_tolerance
-- is no longer read or written: the setting was removed on 2026-09-30 (PROJECT_CONTEXT.md
-- entry 114), and the column stays only because this schema is additive-only; any value in
-- it is ignored. preferred_system/ship_name NULL means "no preference
-- set", not "explicitly disabled". ship_name supersedes the older user_ship_preference
-- table (kept, but no longer written to, purely as the one-time migration source run in
-- Database.init() - see _migrate_ship_preference_into_trading_preferences) - the user's
-- ship shapes route recommendations the same way the other fields here do, so it now
-- lives in the same per-user row instead of a separate table.
CREATE TABLE IF NOT EXISTS user_trading_preferences (
    user_id INTEGER PRIMARY KEY,
    space_only INTEGER NOT NULL DEFAULT 0,
    capital_ship_access INTEGER NOT NULL DEFAULT 0,
    auto_load_only INTEGER NOT NULL DEFAULT 0,
    preferred_system TEXT,
    risk_tolerance TEXT,
    ship_name TEXT,
    budget REAL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Tracks which users have already had their legacy user_ship_preference row folded into
-- user_trading_preferences.ship_name, independent of whether user_trading_preferences
-- still has a row for them or a non-NULL ship. Migrating a user is a one-time event -
-- without this, clearing the ship (clear_default_ship) or all preferences
-- (clear_trading_preferences) looked identical to "never migrated yet" to the migration
-- itself, so the legacy ship reappeared on the very next restart. Never written to by
-- anything except the migration; never read by anything else.
CREATE TABLE IF NOT EXISTS ship_preference_migrated (
    user_id INTEGER PRIMARY KEY,
    migrated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS marketplace_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    keyword TEXT NOT NULL,
    operation TEXT NOT NULL CHECK (operation IN ('buy', 'sell')),
    target_price REAL,
    min_quality REAL,
    max_quality REAL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    active INTEGER NOT NULL DEFAULT 1,
    -- Where it arrives, as on price_alerts. Rows from before the option existed were DMs.
    scope TEXT NOT NULL DEFAULT 'personal' CHECK (scope IN ('personal', 'global')),
    guild_id INTEGER,
    channel_id INTEGER,
    -- 0 until the poller first records what's already listed, without announcing it
    -- (audit UX-2). Alerts from before the column existed had already been polling: 1.
    baseline_done INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_marketplace_alerts_active ON marketplace_alerts (active);

-- Per-alert dedup so a persistent watch (unlike one-shot price alerts) doesn't re-DM the
-- same listing every poll - only genuinely new matching listings notify.
CREATE TABLE IF NOT EXISTS marketplace_alert_seen_listings (
    alert_id INTEGER NOT NULL,
    listing_id INTEGER NOT NULL,
    seen_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (alert_id, listing_id)
);

-- Opt-in per-user toggle: DM me when someone else sends a new message in one of my UEX
-- negotiations (any listing, not just ones this bot posted). Enabling seeds a baseline
-- (negotiation_last_seen + negotiation_message_seen) from current state so existing
-- history never floods as if it were new.
CREATE TABLE IF NOT EXISTS negotiation_alert_settings (
    user_id INTEGER PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_negotiation_alert_settings_enabled
    ON negotiation_alert_settings (enabled);

-- Per (user, negotiation) high-water mark, purely an optimization: skip re-fetching a
-- negotiation's messages when UEX's own date_modified hasn't advanced since last checked.
CREATE TABLE IF NOT EXISTS negotiation_last_seen (
    user_id INTEGER NOT NULL,
    id_negotiation INTEGER NOT NULL,
    last_date_modified INTEGER NOT NULL,
    PRIMARY KEY (user_id, id_negotiation)
);

-- The actual notify-dedup source of truth. Scoped per (user, message): a negotiation can
-- have two different Discord users each independently watching it (each as the opposite
-- party, or even the same listing watched by two different accounts), and one user's
-- baseline-seed or delivered notification for a message must never suppress the OTHER
-- user's still-pending notification for that same message - a bare message_id primary key
-- collapsed both into one shared row (see the negotiation_message_seen_scope migration).
CREATE TABLE IF NOT EXISTS negotiation_message_seen (
    user_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    seen_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, message_id)
);

CREATE TABLE IF NOT EXISTS guild_digest_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    hour_utc INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_posted_date TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS liquidity_scores (
    item_name TEXT PRIMARY KEY,
    id_item INTEGER,
    score REAL NOT NULL,
    negotiations_success INTEGER NOT NULL DEFAULT 0,
    negotiations_open INTEGER NOT NULL DEFAULT 0,
    listings_count INTEGER NOT NULL DEFAULT 0,
    listings_count_sell INTEGER NOT NULL DEFAULT 0,
    listings_count_buy INTEGER NOT NULL DEFAULT 0,
    last_updated TEXT NOT NULL DEFAULT (datetime('now'))
);

-- One current score is useful for /liquidity-rank; hourly snapshots make the change over
-- time visible to /liquidity-trends. The hour bucket also prevents bot restarts from
-- creating duplicate points for the same item in one refresh window.
CREATE TABLE IF NOT EXISTS liquidity_score_snapshots (
    id_item INTEGER NOT NULL,
    item_name TEXT NOT NULL,
    score REAL NOT NULL,
    negotiations_success INTEGER NOT NULL,
    negotiations_open INTEGER NOT NULL,
    listings_count INTEGER NOT NULL,
    listings_count_sell INTEGER NOT NULL,
    listings_count_buy INTEGER NOT NULL,
    recorded_hour TEXT NOT NULL,
    PRIMARY KEY (id_item, recorded_hour)
);
-- This duplicated the primary key's own index exactly, doubling its size for nothing.
DROP INDEX IF EXISTS idx_liquidity_snapshots_item_time;
-- The two readers: get_liquidity_movers filters by time window alone, and
-- get_liquidity_history by name (case-insensitively, hence the COLLATE) plus window.
-- Without these both scanned the whole table (~445k rows on the Pi by 2026-09-29).
CREATE INDEX IF NOT EXISTS idx_liquidity_snapshots_hour
    ON liquidity_score_snapshots (recorded_hour);
CREATE INDEX IF NOT EXISTS idx_liquidity_snapshots_name_hour
    ON liquidity_score_snapshots (item_name COLLATE NOCASE, recorded_hour);

-- Accumulating index of Marketplace items the bot has actually observed being traded, built
-- by periodically snapshotting /marketplace_trends (which only ever exposes ~100 items live
-- at once) and merging in whatever's new. Grows past that ~100 ceiling over time as UEX's own
-- top-100 window rotates through different items across polls. Powers autocomplete on the
-- Marketplace commands so suggestions are scoped to things people actually trade, not the
-- full multi-thousand-item catalog. (Whether an item is quality-bearing, and at which
-- tiers, lives in marketplace_item_tier_stats below - a tier >= 1 row there is the signal.)
CREATE TABLE IF NOT EXISTS marketplace_item_activity (
    id_item INTEGER PRIMARY KEY,
    item_name TEXT NOT NULL,
    negotiations_count INTEGER NOT NULL DEFAULT 0,
    listings_count INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Per-tier "sub-item" stats for Marketplace items, accumulated from the hourly
-- /marketplace_prices_averages_all snapshot (bot/cogs/marketplace.py). UEX documents
-- that dump as one row per unique id_item x quality_tier x operation x currency x unit
-- combination, and that combination is this table's primary key - so each quality tier of
-- an item is effectively its own row ("Laranite Raw Q6 sell in UEC per scu"), with its own
-- listing count and price averages. Tier 0 (Q0 / no quality set) is a real tier and is
-- stored too - quality-less items live entirely at tier 0. Like marketplace_item_activity,
-- rows accumulate: the dump only covers combos with activity in UEX's rolling window, so a
-- combo absent from the current snapshot keeps its last-known values instead of being
-- deleted; first_seen/last_seen bracket when it was actually observed.
CREATE TABLE IF NOT EXISTS marketplace_item_tier_stats (
    id_item INTEGER NOT NULL,
    item_name TEXT NOT NULL,
    quality_tier INTEGER NOT NULL,
    operation TEXT NOT NULL,
    currency TEXT NOT NULL,
    unit TEXT NOT NULL,
    listings_count INTEGER NOT NULL DEFAULT 0,
    price_avg REAL,
    price_avg_week REAL,
    price_avg_month REAL,
    first_seen TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (id_item, quality_tier, operation, currency, unit)
);

-- Commodity restock watches: unlike price_alerts (one-shot), these are persistent - a
-- background poller checks /commodities_prices across every terminal and notifies whenever
-- one flips from no-stock to has-stock. ship_query is optional (falls back to the watcher's
-- saved default ship at notify time if unset) and is only used to describe how much of a
-- restock would fill that ship's hold, not to filter/gate the alert itself. `scope` picks the
-- delivery: 'global' posts in the channel the alert was created in and pings the creator
-- (visible to everyone else there too); 'personal' DMs only the creator, nobody else sees it.
-- Two people watching the same commodity in the same channel stay fully independent alerts,
-- even both on 'global' - no merging/deduping of the underlying watch.
CREATE TABLE IF NOT EXISTS stock_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER,
    channel_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    commodity_name TEXT NOT NULL,
    ship_query TEXT,
    scope TEXT NOT NULL DEFAULT 'global' CHECK (scope IN ('personal', 'global')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    active INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_stock_alerts_active ON stock_alerts (active);

-- Per-alert, per-terminal last-known availability, so the poller can tell a genuine
-- empty->available transition (worth notifying) from "still in stock since last poll"
-- (not worth re-notifying every 30 minutes while it just sits there).
CREATE TABLE IF NOT EXISTS stock_alert_terminal_state (
    alert_id INTEGER NOT NULL,
    id_terminal INTEGER NOT NULL,
    was_available INTEGER NOT NULL DEFAULT 0,
    last_seen_scu REAL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (alert_id, id_terminal)
);

-- Raw Materials Deal Scanner: one implicit watch per user (not multiple named alerts like
-- marketplace_alerts) - the single channel where that user wants proactive "steal"
-- notifications posted. Setting a new channel just replaces the old one.
CREATE TABLE IF NOT EXISTS user_scanner_channel (
    user_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Per-user dedup for scanner notifications, so a listing that's still a qualifying deal on the
-- next poll doesn't notify the same user again. Keyed on user_id directly (not an
-- alert_id like marketplace_alert_seen_listings) since there's only one watch per user.
CREATE TABLE IF NOT EXISTS scanner_seen_listings (
    user_id INTEGER NOT NULL,
    listing_id INTEGER NOT NULL,
    seen_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, listing_id)
);

-- UEX data-intelligence foundation. These tables deliberately keep one current state plus an
-- append-only record only when a value changes. That gives future restock/route-confidence
-- features real history without writing a complete copy of every terminal every hour.
CREATE TABLE IF NOT EXISTS terminal_market_state (
    id_commodity INTEGER NOT NULL,
    id_terminal INTEGER NOT NULL,
    commodity_name TEXT NOT NULL,
    terminal_name TEXT NOT NULL,
    price_buy REAL,
    price_sell REAL,
    scu_buy REAL,
    scu_sell REAL,
    status_buy INTEGER,
    status_sell INTEGER,
    quality INTEGER,
    volatility_buy REAL,
    volatility_sell REAL,
    buy_report_count INTEGER,
    sell_report_count INTEGER,
    last_seen TEXT NOT NULL DEFAULT (datetime('now')),
    source TEXT NOT NULL DEFAULT 'uex' CHECK (source IN ('uex', 'player_report')),
    -- Suppression window: set when a player report confirms a side is genuinely empty
    -- (Recommendation Outcome Tracking's 'missing'/drained-'more' outcomes - see
    -- bot/uex/route_progression.py's update_confirms_depletion), so route recommendations
    -- stop suggesting that exact (commodity, terminal, side) until it's had a real chance
    -- to refresh. NULL or in the past means "not currently suppressed" - no separate flag
    -- needed, and nothing proactively clears it early on a later UEX poll; it just expires.
    buy_suppressed_until TEXT,
    sell_suppressed_until TEXT,
    PRIMARY KEY (id_commodity, id_terminal)
);

CREATE TABLE IF NOT EXISTS terminal_market_observations (
    id_commodity INTEGER NOT NULL,
    id_terminal INTEGER NOT NULL,
    observed_at TEXT NOT NULL DEFAULT (datetime('now')),
    commodity_name TEXT NOT NULL,
    terminal_name TEXT NOT NULL,
    price_buy REAL,
    price_sell REAL,
    scu_buy REAL,
    scu_sell REAL,
    status_buy INTEGER,
    status_sell INTEGER,
    quality INTEGER,
    volatility_buy REAL,
    volatility_sell REAL,
    buy_report_count INTEGER,
    sell_report_count INTEGER,
    source TEXT NOT NULL DEFAULT 'uex' CHECK (source IN ('uex', 'player_report'))
);
CREATE INDEX IF NOT EXISTS idx_terminal_market_observations_lookup
    ON terminal_market_observations (id_commodity, id_terminal, observed_at);

CREATE TABLE IF NOT EXISTS terminal_data_health_state (
    id_terminal INTEGER NOT NULL,
    data_type TEXT NOT NULL,
    terminal_name TEXT NOT NULL,
    prices_total INTEGER,
    prices_updated INTEGER,
    prices_updated_percentage INTEGER,
    last_update_days_limit INTEGER,
    last_update_days REAL,
    last_update_days_percentage INTEGER,
    has_recent_reports INTEGER,
    last_seen TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (id_terminal, data_type)
);

CREATE TABLE IF NOT EXISTS terminal_data_health_observations (
    id_terminal INTEGER NOT NULL,
    data_type TEXT NOT NULL,
    observed_at TEXT NOT NULL DEFAULT (datetime('now')),
    terminal_name TEXT NOT NULL,
    prices_total INTEGER,
    prices_updated INTEGER,
    prices_updated_percentage INTEGER,
    last_update_days_limit INTEGER,
    last_update_days REAL,
    last_update_days_percentage INTEGER,
    has_recent_reports INTEGER
);
CREATE INDEX IF NOT EXISTS idx_terminal_data_health_observations_lookup
    ON terminal_data_health_observations (id_terminal, data_type, observed_at);

CREATE TABLE IF NOT EXISTS fuel_price_state (
    id_commodity INTEGER NOT NULL,
    id_terminal INTEGER NOT NULL,
    commodity_name TEXT NOT NULL,
    terminal_name TEXT NOT NULL,
    price_buy REAL,
    price_sell REAL,
    last_seen TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (id_commodity, id_terminal)
);

CREATE TABLE IF NOT EXISTS fuel_price_observations (
    id_commodity INTEGER NOT NULL,
    id_terminal INTEGER NOT NULL,
    observed_at TEXT NOT NULL DEFAULT (datetime('now')),
    commodity_name TEXT NOT NULL,
    terminal_name TEXT NOT NULL,
    price_buy REAL,
    price_sell REAL
);
CREATE INDEX IF NOT EXISTS idx_fuel_price_observations_lookup
    ON fuel_price_observations (id_terminal, id_commodity, observed_at);

CREATE TABLE IF NOT EXISTS terminal_reference (
    id_terminal INTEGER PRIMARY KEY,
    terminal_name TEXT NOT NULL,
    terminal_type TEXT,
    id_space_station INTEGER,
    space_station_name TEXT,
    id_outpost INTEGER,
    outpost_name TEXT,
    id_city INTEGER,
    star_system_name TEXT,
    planet_name TEXT,
    moon_name TEXT,
    city_name TEXT,
    max_container_size INTEGER,
    has_loading_dock INTEGER,
    is_auto_load INTEGER,
    has_freight_elevator INTEGER,
    is_cargo_center INTEGER,
    is_refuel INTEGER,
    is_repair INTEGER,
    is_player_owned INTEGER,
    last_seen TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS commodity_reference (
    id_commodity INTEGER PRIMARY KEY,
    commodity_name TEXT NOT NULL,
    is_illegal INTEGER,
    is_volatile_qt INTEGER,
    is_volatile_time INTEGER,
    is_explosive INTEGER,
    is_buggy INTEGER,
    is_raw INTEGER,
    is_refined INTEGER,
    is_mineral INTEGER,
    is_harvestable INTEGER,
    last_seen TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS refinery_yield_observations (
    id_commodity INTEGER NOT NULL,
    id_terminal INTEGER NOT NULL,
    recorded_day TEXT NOT NULL,
    commodity_name TEXT NOT NULL,
    terminal_name TEXT NOT NULL,
    star_system_name TEXT,
    yield_bonus INTEGER,
    yield_bonus_week INTEGER,
    yield_bonus_month INTEGER,
    PRIMARY KEY (id_commodity, id_terminal, recorded_day)
);

-- Audit finding: /refineries_yields is documented as capped at 500 rows with no
-- pagination offered, and intelligence.py's refresh_reference_data only ever logged a
-- transient warning when a fetch reached that cap - nothing was actually persisted, so
-- there was no way to look back and tell whether a past fetch was already truncated, or
-- how the response size has trended over time. One row per refresh (~1/day at the current
-- 24h collection interval), so this stays tiny indefinitely - no pruning needed.
CREATE TABLE IF NOT EXISTS refinery_yield_fetch_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
    response_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplace_tier_observations (
    id_item INTEGER NOT NULL,
    quality_tier INTEGER NOT NULL,
    operation TEXT NOT NULL,
    currency TEXT NOT NULL,
    unit TEXT NOT NULL,
    observed_at TEXT NOT NULL DEFAULT (datetime('now')),
    item_name TEXT NOT NULL,
    listings_count INTEGER NOT NULL,
    price_avg REAL,
    price_avg_week REAL,
    price_avg_month REAL
);
CREATE INDEX IF NOT EXISTS idx_marketplace_tier_observations_lookup
    ON marketplace_tier_observations (id_item, quality_tier, operation, currency, unit, observed_at);

-- Personal, game-earned Marketplace inventory. Acquisition cost is intentionally absent:
-- the only price protection for automatic posting is the player's explicit minimum.
CREATE TABLE IF NOT EXISTS personal_inventory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    id_item INTEGER NOT NULL,
    id_category INTEGER NOT NULL,
    item_name TEXT NOT NULL,
    item_slug TEXT,
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    reserved_quantity INTEGER NOT NULL DEFAULT 0 CHECK (reserved_quantity >= 0),
    quality INTEGER NOT NULL DEFAULT 0 CHECK (quality >= 0 AND quality <= 1000),
    location TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT 'unit',
    minimum_price INTEGER CHECK (minimum_price IS NULL OR minimum_price > 0),
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_personal_inventory_user
    ON personal_inventory (user_id, id);

-- One row is one deliberate posting authorization. The scheduler atomically claims a due
-- row by moving pending -> posting before calling UEX, so a restart cannot double-submit it.
-- A network-ambiguous POST is never retried: it becomes needs_confirmation instead.
CREATE TABLE IF NOT EXISTS marketplace_post_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    minimum_price INTEGER NOT NULL CHECK (minimum_price > 0),
    pricing_strategy TEXT NOT NULL DEFAULT 'balanced' CHECK (
        pricing_strategy IN ('balanced', 'undercut', 'premium', 'custom')
    ),
    custom_price INTEGER,
    scheduled_for TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'posting', 'listed', 'expired', 'sold',
                   'cancelled', 'failed', 'needs_confirmation')
    ),
    listing_id INTEGER,
    listing_url TEXT,
    posted_price INTEGER,
    last_known_stock INTEGER,
    sold_quantity INTEGER NOT NULL DEFAULT 0,
    deal_value REAL,
    deal_value_currency TEXT,
    date_closed INTEGER,
    date_expiration INTEGER,
    auto_relist INTEGER NOT NULL DEFAULT 1,
    relist_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_marketplace_post_jobs_due
    ON marketplace_post_jobs (status, scheduled_for);
CREATE INDEX IF NOT EXISTS idx_marketplace_post_jobs_listing
    ON marketplace_post_jobs (listing_id);

-- Recommendation Outcome Tracking (Phase 1, local-only): a user selects a suggested
-- route, tracks it leg-by-leg in a private Discord thread, and reports whether each leg
-- matched what was quoted. route_snapshot is the full route as shown at selection time,
-- kept for display/audit only - the per-leg quoted_* columns below are the queryable
-- subset used for confidence-calibration aggregation without parsing JSON.
CREATE TABLE IF NOT EXISTS route_progression_threads (
    thread_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    route_kind TEXT NOT NULL CHECK (
        route_kind IN ('best_route', 'top_routes', 'mixed_routes', 'multi_stop_route')
    ),
    route_snapshot TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'in_progress' CHECK (
        status IN ('in_progress', 'completed', 'abandoned')
    ),
    total_legs INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at TEXT,
    -- The leg_index of the most recent "advance" step (a leg prompt posted, or the
    -- route's completion message) this thread has actually claimed - -1 means nothing
    -- posted yet. claim_route_progression_advance's conditional UPDATE (only advance if
    -- the new value is higher) is what makes _post_leg_prompt/completion idempotent
    -- across a retried handle_leg_outcome or a genuinely duplicate leg-outcome report -
    -- see PROJECT_CONTEXT.md's writeup of the post-ack-retry durability fix.
    advanced_to_index INTEGER NOT NULL DEFAULT -1
);
CREATE INDEX IF NOT EXISTS idx_route_progression_threads_user_status
    ON route_progression_threads (user_id, status);

-- outcome is only set once a leg is reported; precision only applies to outcome='more'
-- ('exact' when the terminal was confirmed drained, 'floor' when the player's own cargo
-- hold or the terminal's demand capped them before the true stock/demand was known - a
-- floor must never be written back to terminal_market_state as if it were an exact figure).
CREATE TABLE IF NOT EXISTS route_progression_legs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id INTEGER NOT NULL,
    leg_index INTEGER NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    id_terminal INTEGER NOT NULL,
    id_commodity INTEGER NOT NULL,
    quoted_price REAL,
    quoted_scu REAL,
    quoted_status INTEGER,
    outcome TEXT CHECK (outcome IN ('matched', 'less', 'more', 'missing')),
    actual_price REAL,
    actual_scu REAL,
    precision TEXT CHECK (precision IN ('exact', 'floor')),
    reported_at TEXT,
    market_update_applied_at TEXT,
    suppression_applied_at TEXT,
    UNIQUE (thread_id, leg_index)
);
CREATE INDEX IF NOT EXISTS idx_route_progression_legs_thread
    ON route_progression_legs (thread_id, leg_index);

-- A hedge suggested reactively in a tracking thread (bot.uex.mixed_routes.find_hedge_cargo,
-- triggered by a buy-side shortfall - see RouteProgression._suggest_shortfall_hedge)
-- lives HERE, deliberately separate from route_progression_legs: it was never part of the
-- route the player asked to track, has no claimed leg_index of its own, and must never
-- interact with claim_route_progression_advance/total_legs - those exist to make the
-- tracked route's OWN sequence idempotent across retries, a guarantee a hedge has no need
-- of and no business risking. destination_leg_index is the anchor route's own paired sell
-- leg (matched on id_commodity in route_progression_legs at suggestion time) - purely a
-- lookup key for "when that leg's prompt posts, also ask about this hedge's sale," not a
-- real position in the tracked sequence.
CREATE TABLE IF NOT EXISTS route_progression_hedges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id INTEGER NOT NULL,
    origin_leg_index INTEGER NOT NULL,
    destination_leg_index INTEGER NOT NULL,
    id_commodity INTEGER NOT NULL,
    commodity_name TEXT NOT NULL,
    id_terminal_origin INTEGER NOT NULL,
    terminal_name_origin TEXT NOT NULL,
    id_terminal_destination INTEGER NOT NULL,
    terminal_name_destination TEXT NOT NULL,
    quoted_price_buy REAL,
    quoted_scu REAL,
    quoted_price_sell REAL,
    -- The terminal's REAL quoted stock/demand at suggestion time (MixedCargoItem.source/
    -- .destination's own scu_buy/scu_sell) - kept separate from quoted_scu (the PLANNED
    -- allocation find_hedge_cargo capped to the shortfall), matching
    -- terminal_state_update_for_outcome's own market_scu parameter and its documented
    -- reasoning (see that function's docstring in bot/uex/route_progression.py).
    market_scu_buy REAL,
    market_scu_sell REAL,
    status_buy INTEGER,
    status_sell INTEGER,
    buy_outcome TEXT CHECK (buy_outcome IN ('matched', 'less', 'more', 'missing')),
    buy_actual_price REAL,
    buy_actual_scu REAL,
    buy_reported_at TEXT,
    sell_outcome TEXT CHECK (sell_outcome IN ('matched', 'less', 'more', 'missing')),
    sell_actual_price REAL,
    sell_actual_scu REAL,
    sell_reported_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_route_progression_hedges_thread
    ON route_progression_hedges (thread_id, destination_leg_index);

-- Durable recovery queue for a post-ack action (a leg outcome or an abandon) whose
-- retry attempts (POST_ACK_RETRY_ATTEMPTS in bot/cogs/route_progression.py) were all
-- exhausted - fully self-contained (carries every field handle_leg_outcome/abandon_thread
-- need), never dependent on RouteProgression._active_legs, so a retry_pending_route_
-- progression_actions poll tick can complete the action even after a bot restart wiped
-- that in-memory cache. Rows are deleted on success; a failed retry just bumps
-- attempts/last_attempt_at and is picked up again next poll - the existing 48h
-- abandonment poller remains the last-resort backstop if this queue itself can never
-- succeed (e.g. the thread/channel is gone).
CREATE TABLE IF NOT EXISTS route_progression_pending_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id INTEGER NOT NULL,
    action_kind TEXT NOT NULL CHECK (action_kind IN ('leg_outcome', 'abandon')),
    leg_index INTEGER,
    side TEXT,
    id_terminal INTEGER,
    id_commodity INTEGER,
    terminal_name TEXT,
    commodity_name TEXT,
    display_label TEXT,
    quoted_price REAL,
    quoted_scu REAL,
    quoted_status INTEGER,
    market_scu REAL,
    outcome TEXT,
    actual_price REAL,
    actual_scu REAL,
    precision TEXT,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_route_progression_pending_actions_thread
    ON route_progression_pending_actions (thread_id);
-- Defense-in-depth, not a confirmed-reachable-bug fix: no path was found by which the
-- current code could actually queue two rows for the same leg/thread (LegOutcomeView's
-- claim() is a synchronous check-then-set with no await inside it, so two racing
-- callbacks can't interleave between the check and the set; these Views also aren't
-- Discord-persistent, so a bot restart kills the buttons outright rather than enabling an
-- automatic re-trigger) - kept cheap and additive against whatever a FUTURE change might
-- introduce. Two separate partial indexes, not one combined UNIQUE(thread_id, action_kind,
-- leg_index): 'leg_outcome' rows key on (thread_id, leg_index), but 'abandon' rows always
-- have leg_index NULL, and SQLite treats every NULL as distinct for uniqueness purposes -
-- a single combined index would never catch two abandon rows for the same thread. Not
-- created here - see _migrate_dedupe_route_progression_pending_actions's docstring for
-- why these two statements are issued explicitly in init(), after migrations, instead of
-- living in this executescript'd SCHEMA like every other index in this file.
CREATE TABLE IF NOT EXISTS blueprint_shopping_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    UNIQUE(user_id, guild_id, request_id)
);
CREATE INDEX IF NOT EXISTS idx_blueprint_shopping_owner
    ON blueprint_shopping_entries (user_id, guild_id, id);
CREATE TABLE IF NOT EXISTS blueprint_shopping_threads (
    user_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    thread_id INTEGER NOT NULL UNIQUE,
    message_id INTEGER,
    PRIMARY KEY(user_id, guild_id)
);

-- Blueprint search: one snapshot of the Star Citizen Wiki API's blueprint-bearing contracts,
-- replaced wholesale (never patched in place) by replace_blueprint_snapshot in one transaction,
-- so a failed or partial sync can never leave a half-old, half-new mix. blueprint_snapshot_state
-- is a single row (id = 1) recording which game version the rows came from and when.
CREATE TABLE IF NOT EXISTS blueprint_snapshot_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    game_version TEXT NOT NULL,
    synced_at TEXT NOT NULL,
    mission_count INTEGER NOT NULL,
    blueprint_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS blueprint_missions (
    mission_uuid TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    giver TEXT NOT NULL,
    debug_name TEXT,
    rank_name TEXT,
    rank_index INTEGER,
    reputation INTEGER,
    star_systems TEXT NOT NULL DEFAULT '[]',
    illegal INTEGER NOT NULL DEFAULT 0,
    reward_scope TEXT,
    game_version TEXT
);

CREATE TABLE IF NOT EXISTS blueprint_pool_entries (
    mission_uuid TEXT NOT NULL,
    blueprint_uuid TEXT NOT NULL,
    blueprint_name TEXT NOT NULL,
    PRIMARY KEY (mission_uuid, blueprint_uuid)
);

CREATE INDEX IF NOT EXISTS idx_blueprint_pool_by_blueprint ON blueprint_pool_entries (blueprint_uuid);

-- What every blueprint makes and the materials it takes, from the wiki API's blueprint listing - what
-- /blueprint-search material: reads. Its own snapshot (replace_blueprint_recipes, one transaction,
-- never patched in place) with its own state row, synced beside the contracts but apart from them, so
-- a failure in one can't hold back or mix with the other. Every blueprint is kept; which ones a
-- player can get is decided at read time against the contract snapshot (get_material_uses).
CREATE TABLE IF NOT EXISTS blueprint_recipe_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    game_version TEXT NOT NULL,
    synced_at TEXT NOT NULL,
    blueprint_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS blueprint_outputs (
    blueprint_uuid TEXT PRIMARY KEY,
    output_name TEXT NOT NULL,
    output_type TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS blueprint_materials (
    blueprint_uuid TEXT NOT NULL,
    material TEXT NOT NULL,
    PRIMARY KEY (blueprint_uuid, material)
);

CREATE INDEX IF NOT EXISTS idx_blueprint_materials_by_material ON blueprint_materials (material);

-- Server anniversaries (bot/cogs/anniversaries.py): one row per member per anniversary, claimed
-- before anything is sent so a restart or an overlapping check can never send one twice. The DM
-- and the channel post are tracked apart: 'pending' is tried again on the next check (a temporary
-- failure), 'sent' and 'skipped' (Discord refused it for good, e.g. DMs closed) are final.
CREATE TABLE IF NOT EXISTS member_anniversaries (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    anniversary_year INTEGER NOT NULL,
    years INTEGER NOT NULL,
    dm_status TEXT NOT NULL DEFAULT 'pending' CHECK (dm_status IN ('pending', 'sent', 'skipped')),
    post_status TEXT NOT NULL DEFAULT 'pending' CHECK (post_status IN ('pending', 'sent', 'skipped')),
    claimed_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, user_id, anniversary_year)
);

-- Voice ranks (bot/cogs/voice_ranks.py; rules in bot/uex/voice_ranks.py). Only minutes in voice
-- are stored, never audio. voice_members: lifetime totals and the highest rank already announced
-- (claimed before the announcement, so it's never made twice). voice_daily: one row per person per
-- UTC day, for the daily cap and the weekly/seasonal leaderboards.
CREATE TABLE IF NOT EXISTS voice_members (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0,
    minutes INTEGER NOT NULL DEFAULT 0,
    rank_index INTEGER NOT NULL DEFAULT -1,
    ops INTEGER NOT NULL DEFAULT 0,
    op_rank_index INTEGER NOT NULL DEFAULT -1,
    op_minutes INTEGER NOT NULL DEFAULT 0,   -- time at ops: the Ops ladder (entry 167)
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS voice_daily (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    minutes INTEGER NOT NULL DEFAULT 0,
    xp INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, day)
);
CREATE INDEX IF NOT EXISTS idx_voice_daily_day ON voice_daily (guild_id, day);

-- The op in progress in the Ops channels, saved every minute so a restart carries on with it.
CREATE TABLE IF NOT EXISTS voice_op_session (
    guild_id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    minutes INTEGER NOT NULL,
    quiet INTEGER NOT NULL,
    present TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Every op that ended (30+ minutes with 3+ people) and who attended it.
CREATE TABLE IF NOT EXISTS voice_ops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    minutes INTEGER NOT NULL,
    card_id INTEGER,         -- an op counted from an event card's attendance; NULL: 3+ in Ops
    sign_ups_only INTEGER NOT NULL DEFAULT 0  -- only those on the card were credited (entry 169)
);

CREATE TABLE IF NOT EXISTS voice_op_attendance (
    op_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    minutes INTEGER NOT NULL,        -- op time credited for this op
    counted INTEGER NOT NULL DEFAULT 1,  -- also counted as an op attended
    PRIMARY KEY (op_id, user_id)
);

-- The Org Bank (bot/cogs/bank.py, entry 170). bank_settings: its channel and the pinned board's
-- message. bank_entries: the ledger, never deleted - a mistake is voided. amount is aUEC, or for
-- items (a deposit or hand-out with `items`) the value given them. bank_crew: who flew a run that
-- paid in, and who led it. bank_access: whether each member had Bank Access at the last check, so
-- losing it is told once.
CREATE TABLE IF NOT EXISTS bank_settings (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER,
    board_message_id INTEGER,
    weekly_key TEXT
);
CREATE TABLE IF NOT EXISTS bank_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('deposit', 'run', 'spend', 'handout', 'adjust')),
    at TEXT NOT NULL,
    logged_by INTEGER NOT NULL,
    member_id INTEGER,
    amount INTEGER NOT NULL DEFAULT 0,
    items TEXT,
    run_kind TEXT,
    note TEXT,
    voided_at TEXT,
    voided_by INTEGER,
    void_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_bank_entries_guild ON bank_entries (guild_id, at);
CREATE TABLE IF NOT EXISTS bank_crew (
    entry_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    lead INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (entry_id, user_id)
);
-- The highest bank rank announced for each member (entry 174), so a rank-up is told once.
CREATE TABLE IF NOT EXISTS bank_ranks (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    rank_index INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS bank_access (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    access INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

-- Welcome back (bot/cogs/welcome_back.py): when each member was last seen posting or joining
-- voice - only the time, never what they said. activity_seed_state marks the one-time read of
-- the last 30 days of chat as done; until then a member with no row isn't known to be away.
CREATE TABLE IF NOT EXISTS member_activity (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    last_active TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS activity_seed_state (
    guild_id INTEGER PRIMARY KEY,
    seeded_at TEXT NOT NULL
);

-- The welcome DM (bot/cogs/welcome.py): one row per member, ever - claimed before sending so a
-- rejoin or a restart never sends it twice. 'pending' is retried for a day; 'sent' and 'skipped'
-- (Discord refused it, e.g. DMs closed) are final.
CREATE TABLE IF NOT EXISTS member_welcomes (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'skipped')),
    claimed_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, user_id)
);

-- The role picker (bot/cogs/role_picker.py): which role is which, by id, once /rolesetup has
-- matched or created it - so a role renamed later still works. `name` is the picker's own
-- name for it (bot/uex/role_picker.py: ALL_ROLES), not necessarily the role's name now.
CREATE TABLE IF NOT EXISTS role_picker_roles (
    guild_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    role_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, name)
);

-- #👋welcome intros (bot/cogs/role_picker.py): who has posted there, so Mentor is pinged for each
-- member's first post only. welcome_intro_seed marks the one-time read of the channel's history;
-- until it's done no post counts as a first.
CREATE TABLE IF NOT EXISTS new_pilot_pings (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    pinged_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS welcome_intros (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    first_seen TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS welcome_intro_seed (
    guild_id INTEGER PRIMARY KEY,
    seeded_at TEXT NOT NULL
);

-- Event cards (bot/cogs/event_cards.py): one card per occurrence of a Discord scheduled event,
-- posted in #events. The event's name, picture and so on are copied here so a card can still
-- be drawn once the event itself is gone (cancelled). A repeating event keeps its event_id from
-- week to week; each week is a new card.
CREATE TABLE IF NOT EXISTS event_cards (
    card_id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    event_id INTEGER NOT NULL,
    starts_at INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    cover_url TEXT,
    creator_id INTEGER,
    voice_channel_id INTEGER,
    repeats TEXT,
    channel_id INTEGER NOT NULL,
    message_id INTEGER,
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'started', 'ended', 'cancelled')),
    ops_credited INTEGER NOT NULL DEFAULT 0,  -- its attendees' Ops ranks credited (entry 162)
    reminded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    over_at INTEGER,     -- when it was ended or cancelled (Unix seconds)
    cleaned_at INTEGER,  -- when its messages were cleared out of #events (entry 164)
    xp_recapped INTEGER NOT NULL DEFAULT 0  -- its XP recap was posted (entry 168)
);

-- Every message the bot posted for a card in #events (the card, each repost of it, and its
-- reminder, start and end replies), so they can all be cleared once the op is over.
CREATE TABLE IF NOT EXISTS event_card_posts (
    message_id INTEGER PRIMARY KEY,
    card_id INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_event_cards_event ON event_cards (event_id, starts_at);

-- An event's roles and spots (/event-roles), by its Discord event id, so they carry over to every
-- week of a repeating event. No rows: everyone just joins.
CREATE TABLE IF NOT EXISTS event_roles (
    event_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    capacity INTEGER NOT NULL,
    PRIMARY KEY (event_id, position)
);

-- Who's on a card. `queued` (unix time) orders a role's wait list: it's reset whenever the
-- member's role or status changes, so switching roles puts you at the back of the new one's line.
CREATE TABLE IF NOT EXISTS event_signups (
    card_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('going', 'maybe', 'waiting')),
    role TEXT,
    ship TEXT,
    queued REAL NOT NULL,
    PRIMARY KEY (card_id, user_id)
);

-- Regulars ("Sign me up every time"): put on each new card of the event in this role and ship.
CREATE TABLE IF NOT EXISTS event_regulars (
    event_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    role TEXT,
    ship TEXT,
    PRIMARY KEY (event_id, user_id)
);

-- Ships each member has said they're bringing, newest first in the card's ship menu.
CREATE TABLE IF NOT EXISTS event_ship_history (
    user_id INTEGER NOT NULL,
    ship TEXT NOT NULL,
    last_used TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, ship)
);

-- Members who pressed "Stop anniversary messages" under the DM: no DM and no post for them.
CREATE TABLE IF NOT EXISTS anniversary_opt_outs (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    opted_out_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, user_id)
);

-- Members who pressed "Stop welcome-back messages" under that DM (bot/cogs/welcome_back.py).
CREATE TABLE IF NOT EXISTS welcome_back_opt_outs (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    opted_out_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, user_id)
);

-- Roles the bot creates and hands out by itself - voice ranks and veteran roles
-- (bot/managed_roles.py) - by id once found or created, so a renamed role still works and a
-- look-alike made later is never handed out. `name` is the bot's own name for the role.
CREATE TABLE IF NOT EXISTS managed_roles (
    guild_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    role_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, name)
);

-- One row per (command, user), aggregated rather than one row per invocation - matches this
-- project's standing preference for keeping the Pi's own storage footprint lean (see
-- CLAUDE.local.md) over a raw per-event log nobody needs the individual rows of; still
-- bounded by unique command x user pairs, not unbounded like a per-invocation log would be.
-- Per-user counts are the source of truth - excluding the bot owner's own constant testing
-- from a "real usage" report is a read-time GROUP BY (get_command_usage_stats), not a
-- write-time decision, so the raw data stays usable for anything else later (e.g. which
-- users use a given command) without a schema change. username is refreshed on every write
-- (not set-once) so it reflects the user's current display name as of their last use of
-- THIS specific command, not whatever it was the first time - added specifically so the
-- owner can recognize who to reach out to for feedback, not just a count.
CREATE TABLE IF NOT EXISTS command_usage_by_user (
    command_name TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    use_count INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT NOT NULL,
    PRIMARY KEY (command_name, user_id)
);

-- Ship Parts Finder (/ship-parts-finder, registered and deployed to production, still being
-- refined): one row per (ship, hardpoint) - daily-refreshed reference data bridging a
-- ship's real component slots (sourced from the Star Citizen Wiki API - UEX has no
-- equivalent) to UEX's own item catalog by category (fit checked against the wiki's own size). Replaced wholesale per ship on
-- each collector run, same "never patch reference data in place" convention as
-- terminal_reference/commodity_reference above.
CREATE TABLE IF NOT EXISTS ship_parts_reference (
    id_vehicle INTEGER NOT NULL,
    vehicle_name TEXT NOT NULL,
    port_name TEXT NOT NULL,
    port_type TEXT NOT NULL,
    size_min INTEGER NOT NULL,
    size_max INTEGER NOT NULL,
    accepts_guns INTEGER NOT NULL DEFAULT 0,
    -- Space-separated ship + port tags a ship-specific part's required_tags must match.
    port_tags TEXT NOT NULL DEFAULT '',
    -- The wiki's own "can the player swap this" flag, the port's own required tags (the
    -- part must carry them), and the stock item's uuid (where a turret's gun slots are).
    editable INTEGER NOT NULL DEFAULT 1,
    required_tags TEXT NOT NULL DEFAULT '',
    equipped_uuid TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (id_vehicle, port_name)
);
CREATE INDEX IF NOT EXISTS idx_ship_parts_reference_vehicle_name ON ship_parts_reference (vehicle_name);

-- When the wiki was last asked about each ship, including ships it returned no slots for
-- (which have no ship_parts_reference rows to date them), so the hourly refresh only asks
-- about ships not checked in the last day - a restart no longer re-crawls every ship.
CREATE TABLE IF NOT EXISTS ship_parts_reference_status (
    id_vehicle INTEGER PRIMARY KEY,
    refreshed_at TEXT NOT NULL,
    port_count INTEGER NOT NULL
);

-- One locked-in part per (user, guild, ship, slot category, physical port) - re-locking the
-- same port replaces its row rather than accumulating duplicates, unlike
-- blueprint_shopping_entries (which combines many distinct plans, not one slot per category).
-- Keyed on port_name, not just category, because a ship can have multiple physical slots in
-- the same category (e.g. two independently-sized turrets) that need independent choices -
-- an earlier version keyed on category alone and silently collapsed them to one.
CREATE TABLE IF NOT EXISTS ship_parts_shopping_entries (
    user_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    id_vehicle INTEGER NOT NULL,
    vehicle_name TEXT NOT NULL,
    category TEXT NOT NULL,
    port_name TEXT NOT NULL,
    id_item INTEGER NOT NULL,
    item_name TEXT NOT NULL,
    id_terminal INTEGER,
    terminal_name TEXT,
    price_buy REAL,
    locked_at TEXT NOT NULL,
    PRIMARY KEY (user_id, guild_id, id_vehicle, category, port_name)
);
CREATE TABLE IF NOT EXISTS ship_parts_shopping_threads (
    user_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    thread_id INTEGER NOT NULL UNIQUE,
    message_id INTEGER,
    PRIMARY KEY(user_id, guild_id)
);

-- Server analytics (bot/cogs/server_analytics.py, rules in bot/uex/server_analytics.py): counts
-- and "active that day" only, never what anyone wrote. analytics_state.tracking_since is when
-- live counting began; history_read_at marks the one-time read of the 30 days of chat before it
-- (authors, times and channels only). member_active_days: one row per member per UTC day they
-- posted or joined voice. activity_hours / channel_days: server totals per UTC hour and per
-- channel per day, never per person. member_movements: joins (with the invite matched, if any)
-- and leaves, from tracking_since on. invite_labels: what each recruiting invite is called.
-- event_attendance: minutes each member was in an event's voice channel or Ops while it ran;
-- event_interest: the most "Interested" Discord showed for it. moderation_actions: bans, kicks,
-- timeouts, deletes by others and AutoMod actions from the audit log, one row per entry (so a
-- re-read never counts one twice); analytics_state.audit_read_from is how far back that reaches.
CREATE TABLE IF NOT EXISTS analytics_state (
    guild_id INTEGER PRIMARY KEY,
    tracking_since TEXT NOT NULL,
    history_read_at TEXT,
    last_report_month TEXT,
    audit_read_from TEXT,
    audit_checked_at TEXT,
    system_cleaned_at TEXT,
    join_cards_channel_id INTEGER
);
CREATE TABLE IF NOT EXISTS member_active_days (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id, day)
);
CREATE INDEX IF NOT EXISTS idx_member_active_days_day ON member_active_days (guild_id, day);
CREATE TABLE IF NOT EXISTS activity_hours (
    guild_id INTEGER NOT NULL,
    hour TEXT NOT NULL,
    messages INTEGER NOT NULL DEFAULT 0,
    voice_minutes INTEGER NOT NULL DEFAULT 0,
    new_messages INTEGER NOT NULL DEFAULT 0,
    new_voice_minutes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, hour)
);
CREATE TABLE IF NOT EXISTS channel_days (
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    messages INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, channel_id, day)
);
CREATE TABLE IF NOT EXISTS member_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('join', 'leave')),
    at TEXT NOT NULL,
    invite_code TEXT,
    inviter_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_member_movements_at ON member_movements (guild_id, at);
CREATE TABLE IF NOT EXISTS invite_labels (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event_attendance (
    card_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    minutes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (card_id, user_id)
);
-- The voice XP each member earned in a running event's channels, for its recap (entry 168).
CREATE TABLE IF NOT EXISTS event_xp (
    card_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (card_id, user_id)
);
CREATE TABLE IF NOT EXISTS event_interest (
    card_id INTEGER PRIMARY KEY,
    interested INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS moderation_actions (
    entry_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    at TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 1,
    moderator_id INTEGER,
    by_bot INTEGER NOT NULL DEFAULT 0,
    target_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_moderation_actions_at ON moderation_actions (guild_id, at);

-- New members (bot/cogs/new_members.py): who reached out to a new member, and when (the latest,
-- so the owner and moderators don't all DM the same person), and the week the owner's weekly
-- note last went. The temporary role itself needs no table: Discord's join date says when it's due.
CREATE TABLE IF NOT EXISTS new_member_contacts (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    by_id INTEGER NOT NULL,
    at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS new_member_state (
    guild_id INTEGER PRIMARY KEY,
    last_weekly TEXT
);
"""


class Database:
    def __init__(self, path: Path, fernet: Fernet) -> None:
        self._path = path
        self._fernet = fernet
        self._path.parent.mkdir(parents=True, exist_ok=True)

    async def init(self) -> None:
        async with aiosqlite.connect(self._path) as db:
            await self._configure_connection(db)
            await db.executescript(SCHEMA)
            await self._run_migrations(db)
            # Must run after _run_migrations: on a database old enough to still need the
            # id_item backfill above, the column (and therefore this index) doesn't exist
            # until that migration adds it.
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_liquidity_scores_id_item ON liquidity_scores (id_item)"
            )
            await self._migrate_pricing_strategy_check(db)
            await self._migrate_bank_entries_adjust(db)
            await self._migrate_negotiation_message_seen_scope(db)
            await self._migrate_ship_parts_entries_port_name(db)
            await self._migrate_ship_preference_into_trading_preferences(db)
            await self._repair_unknown_sell_count_scores(db)
            # Must run before the two CREATE UNIQUE INDEX statements below - see
            # _migrate_dedupe_route_progression_pending_actions's own docstring.
            await self._migrate_dedupe_route_progression_pending_actions(db)
            await db.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS idx_route_progression_pending_actions_leg_unique
                   ON route_progression_pending_actions (thread_id, leg_index)
                   WHERE action_kind = 'leg_outcome'"""
            )
            await db.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS idx_route_progression_pending_actions_abandon_unique
                   ON route_progression_pending_actions (thread_id)
                   WHERE action_kind = 'abandon'"""
            )
            await db.commit()

    async def _migrate_bank_entries_adjust(self, db: aiosqlite.Connection) -> None:
        """bank_entries.kind gained 'adjust' (entry 173). SQLite can't change a CHECK, so a table
        made before is rebuilt with its rows - once: the stored CREATE TABLE says whether it's due."""
        row = await (await db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'bank_entries'")).fetchone()
        if row is None or "'adjust'" in row[0]:
            return
        await db.execute("ALTER TABLE bank_entries RENAME TO bank_entries_pre_adjust")
        await db.execute(
            """CREATE TABLE bank_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('deposit', 'run', 'spend', 'handout', 'adjust')),
                at TEXT NOT NULL,
                logged_by INTEGER NOT NULL,
                member_id INTEGER,
                amount INTEGER NOT NULL DEFAULT 0,
                items TEXT,
                run_kind TEXT,
                note TEXT,
                voided_at TEXT,
                voided_by INTEGER,
                void_reason TEXT
            )""")
        await db.execute(
            """INSERT INTO bank_entries (id, guild_id, kind, at, logged_by, member_id, amount, items, run_kind, note,
                                       voided_at, voided_by, void_reason)
               SELECT id, guild_id, kind, at, logged_by, member_id, amount, items, run_kind, note,
                      voided_at, voided_by, void_reason FROM bank_entries_pre_adjust""")
        await db.execute("DROP TABLE bank_entries_pre_adjust")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_bank_entries_guild ON bank_entries (guild_id, at)")
        await db.commit()

    async def _migrate_pricing_strategy_check(self, db: aiosqlite.Connection) -> None:
        """SQLite has no ALTER TABLE for CHECK constraints - adding 'custom' to
        pricing_strategy's allowed values on a table that already exists (created before
        this diff) needs a full rebuild, not an ADD COLUMN. Detected via the stored CREATE
        TABLE text so this only ever runs once per database, never on a fresh one (which
        already has 'custom' from SCHEMA) and never twice on an already-migrated one.
        """
        cursor = await db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'marketplace_post_jobs'"
        )
        row = await cursor.fetchone()
        if row is None or "'custom'" in row[0]:
            return
        await db.execute("PRAGMA foreign_keys=off")
        await db.execute("ALTER TABLE marketplace_post_jobs RENAME TO marketplace_post_jobs_pre_custom")
        await db.execute(
            """CREATE TABLE marketplace_post_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                inventory_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                minimum_price INTEGER NOT NULL CHECK (minimum_price > 0),
                pricing_strategy TEXT NOT NULL DEFAULT 'balanced' CHECK (
                    pricing_strategy IN ('balanced', 'undercut', 'premium', 'custom')
                ),
                custom_price INTEGER,
                scheduled_for TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending' CHECK (
                    status IN ('pending', 'posting', 'listed', 'expired', 'sold',
                               'cancelled', 'failed', 'needs_confirmation')
                ),
                listing_id INTEGER,
                listing_url TEXT,
                posted_price INTEGER,
                last_known_stock INTEGER,
                sold_quantity INTEGER NOT NULL DEFAULT 0,
                deal_value REAL,
                deal_value_currency TEXT,
                date_closed INTEGER,
                date_expiration INTEGER,
                auto_relist INTEGER NOT NULL DEFAULT 1,
                relist_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )"""
        )
        await db.execute(
            """INSERT INTO marketplace_post_jobs
               (id, inventory_id, user_id, quantity, minimum_price, pricing_strategy,
                custom_price, scheduled_for, status, listing_id, listing_url, posted_price,
                last_known_stock, sold_quantity, deal_value, deal_value_currency,
                date_closed, date_expiration, auto_relist, relist_count, last_error,
                created_at, updated_at)
               SELECT id, inventory_id, user_id, quantity, minimum_price, pricing_strategy,
                      custom_price, scheduled_for, status, listing_id, listing_url, posted_price,
                      last_known_stock, sold_quantity, deal_value, deal_value_currency,
                      date_closed, date_expiration, auto_relist, relist_count, last_error,
                      created_at, updated_at
               FROM marketplace_post_jobs_pre_custom"""
        )
        await db.execute("DROP TABLE marketplace_post_jobs_pre_custom")
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_marketplace_post_jobs_due ON marketplace_post_jobs (status, scheduled_for)"
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_marketplace_post_jobs_listing ON marketplace_post_jobs (listing_id)"
        )
        await db.execute("PRAGMA foreign_keys=on")
        logger.info("Migrated marketplace_post_jobs to allow pricing_strategy='custom'")

    async def _migrate_negotiation_message_seen_scope(self, db: aiosqlite.Connection) -> None:
        """SQLite has no ALTER TABLE for a primary key - moving negotiation_message_seen
        from a bare `message_id PRIMARY KEY` to `(user_id, message_id)` needs a full
        rebuild. Detected via the stored CREATE TABLE text, same as
        _migrate_pricing_strategy_check, so this only runs once.

        A pre-migration row only ever recorded a bare message_id, with no record of which
        user's poll actually marked it - but the only way a message ever got marked seen at
        all was via a poll or baseline-seed for some user who had alerts enabled at the
        time, so scoping each old row to every CURRENTLY enabled user is the closest safe
        approximation: it preserves the "don't re-flood existing history" guarantee those
        users already had, without guessing at attribution. A user who enables alerts after
        this migration is unaffected either way, since enabling always re-seeds that user's
        own baseline from scratch (_seed_baseline) regardless of this table's contents.
        """
        cursor = await db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'negotiation_message_seen'"
        )
        row = await cursor.fetchone()
        if row is None or "user_id" in row[0]:
            return
        cursor = await db.execute("SELECT message_id FROM negotiation_message_seen")
        old_message_ids = [r[0] for r in await cursor.fetchall()]
        cursor = await db.execute("SELECT user_id FROM negotiation_alert_settings WHERE enabled = 1")
        enabled_user_ids = [r[0] for r in await cursor.fetchall()]

        await db.execute("ALTER TABLE negotiation_message_seen RENAME TO negotiation_message_seen_pre_scope")
        await db.execute(
            """CREATE TABLE negotiation_message_seen (
                user_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                seen_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (user_id, message_id)
            )"""
        )
        if old_message_ids and enabled_user_ids:
            await db.executemany(
                "INSERT OR IGNORE INTO negotiation_message_seen (user_id, message_id) VALUES (?, ?)",
                [(user_id, message_id) for user_id in enabled_user_ids for message_id in old_message_ids],
            )
        await db.execute("DROP TABLE negotiation_message_seen_pre_scope")
        logger.info("Migrated negotiation_message_seen to scope seen-state per user")

    async def _migrate_ship_parts_entries_port_name(self, db: aiosqlite.Connection) -> None:
        """The first /ship-parts-finder commit (370e232) keyed ship_parts_shopping_entries on
        (user, guild, ship, category) with no port_name column; the next one added port_name
        to the key so two slots in one category can hold different parts. CREATE TABLE IF NOT
        EXISTS never upgrades an existing table, so a database created by that first commit
        failed every lock-in with "no column named port_name". Rebuild once, detected by the
        missing column. An old row has no record of which physical slot it was for, so it
        keeps its part under the placeholder slot 'unknown_slot' (shown as "Unknown Slot")
        rather than being dropped or guessed onto a real port; re-locking that category's
        real slot adds a correct row, and "Remove a part" clears the placeholder."""
        cursor = await db.execute("PRAGMA table_info(ship_parts_shopping_entries)")
        columns = {r[1] for r in await cursor.fetchall()}
        if not columns or "port_name" in columns:
            return
        await db.execute("ALTER TABLE ship_parts_shopping_entries RENAME TO ship_parts_shopping_entries_pre_port")
        await db.execute(
            """CREATE TABLE ship_parts_shopping_entries (
                user_id INTEGER NOT NULL,
                guild_id INTEGER NOT NULL,
                id_vehicle INTEGER NOT NULL,
                vehicle_name TEXT NOT NULL,
                category TEXT NOT NULL,
                port_name TEXT NOT NULL,
                id_item INTEGER NOT NULL,
                item_name TEXT NOT NULL,
                id_terminal INTEGER,
                terminal_name TEXT,
                price_buy REAL,
                locked_at TEXT NOT NULL,
                PRIMARY KEY (user_id, guild_id, id_vehicle, category, port_name)
            )"""
        )
        await db.execute(
            """INSERT INTO ship_parts_shopping_entries
               (user_id, guild_id, id_vehicle, vehicle_name, category, port_name, id_item,
                item_name, id_terminal, terminal_name, price_buy, locked_at)
               SELECT user_id, guild_id, id_vehicle, vehicle_name, category, 'unknown_slot', id_item,
                      item_name, id_terminal, terminal_name, price_buy, locked_at
               FROM ship_parts_shopping_entries_pre_port"""
        )
        await db.execute("DROP TABLE ship_parts_shopping_entries_pre_port")
        logger.info("Migrated ship_parts_shopping_entries to key on port_name")

    async def _migrate_ship_preference_into_trading_preferences(self, db: aiosqlite.Connection) -> None:
        """One-time-per-user backfill: user_ship_preference predates user_trading_preferences,
        and real users already have rows there - folding ship selection into the same
        per-user preferences row (per user direction) means those existing saved ships need
        copying over, not just newly-set ones. Runs every startup, but each user is only
        ever actually migrated once - see below for why that had to be per-user state, not
        just "is ship_name NULL". user_ship_preference itself is intentionally left in
        place, unwritten - this codebase's tables are additive-only, never dropped once
        real data has lived there.

        Guarded by ship_preference_migrated, not just "ship_name IS NULL on the
        preferences row": a follow-up review found that guard couldn't distinguish "never
        migrated yet" from "migrated, then the user deliberately cleared it" -
        clearing the ship (/clear-default-ship then, the 'No default ship' choice of
        /set-trading-preferences now) sets ship_name back to NULL, and
        /clear-trading-preferences deletes the whole preferences row outright, and either
        one looked identical to "not migrated" to the old NULL-based check, so the legacy
        ship reappeared on the very next restart regardless of what the user had just
        asked to clear. ship_preference_migrated survives both of those operations (it's
        a separate table neither one touches), so once a user is marked, this function
        never looks at their row again - their ship_name is then entirely under their own
        control.

        Two plain statements per step, not one INSERT...SELECT...ON CONFLICT DO UPDATE:
        this SQLite build rejects that combination outright ("near \"DO\": syntax error")
        even for SQLite's own documented upsert-from-SELECT example - INSERT...VALUES...
        ON CONFLICT works fine (used everywhere else in this file), only pairing ON
        CONFLICT with an INSERT whose source is a SELECT does not. Confirmed via a
        standalone repro before writing this workaround, not assumed.
        """
        not_yet_migrated = "s.user_id NOT IN (SELECT user_id FROM ship_preference_migrated)"
        await db.execute(
            f"""INSERT INTO user_trading_preferences (user_id, ship_name, updated_at)
                SELECT s.user_id, s.ship_name, datetime('now') FROM user_ship_preference AS s
                WHERE s.user_id NOT IN (SELECT user_id FROM user_trading_preferences)
                  AND {not_yet_migrated}"""
        )
        await db.execute(
            f"""UPDATE user_trading_preferences
                SET ship_name = (
                        SELECT ship_name FROM user_ship_preference AS s
                        WHERE s.user_id = user_trading_preferences.user_id
                    ),
                    updated_at = datetime('now')
                WHERE ship_name IS NULL
                  AND user_id IN (
                      SELECT s.user_id FROM user_ship_preference AS s WHERE {not_yet_migrated}
                  )"""
        )
        await db.execute(
            """INSERT INTO ship_preference_migrated (user_id, migrated_at)
               SELECT user_id, datetime('now') FROM user_ship_preference AS s
               WHERE s.user_id NOT IN (SELECT user_id FROM ship_preference_migrated)"""
        )

    async def _repair_unknown_sell_count_scores(self, db: aiosqlite.Connection) -> None:
        """Undo the false 0/100 sellability ratings a missing UEX sell count used to produce
        (bot/uex/marketplace.py: sell_count_unknown). UEX never sends a sell count of 0, only a
        number or null, and null used to be stored as 0 sellers with a 0 score - so a liquidity
        row with no sell listings and a 0 score is always one of those. On the Pi on
        2026-10-17: 2,004 hourly snapshots over 25 items from 2026-10-03 on, and 30 items rated
        0 (Ouratite's real 67.41 among them).

        Each such current rating goes back to the item's last real snapshot (its counts too,
        and that snapshot's hour as last_updated); one with no real snapshot left in the 7 days
        kept is removed, as unrated, rather than left at a false 0; the false snapshots are
        deleted, so the digest and /liquidity-trends stop showing a crash that never happened.
        Idempotent and a no-op from then on: update_liquidity_scores no longer writes rows
        without a sell count."""
        real = """FROM liquidity_score_snapshots AS x
                  WHERE x.id_item = liquidity_scores.id_item AND x.listings_count_sell > 0
                  ORDER BY x.recorded_hour DESC LIMIT 1"""
        false_zero = "listings_count_sell = 0 AND score = 0"
        restored = await db.execute(
            f"""UPDATE liquidity_scores
                SET (score, negotiations_success, negotiations_open, listings_count, listings_count_sell,
                     listings_count_buy, last_updated) = (
                    SELECT x.score, x.negotiations_success, x.negotiations_open, x.listings_count,
                           x.listings_count_sell, x.listings_count_buy, x.recorded_hour {real})
                WHERE {false_zero} AND EXISTS (SELECT 1 {real})"""
        )
        unrated = await db.execute(f"DELETE FROM liquidity_scores WHERE {false_zero}")
        snapshots = await db.execute(f"DELETE FROM liquidity_score_snapshots WHERE {false_zero}")
        if restored.rowcount or unrated.rowcount or snapshots.rowcount:
            logger.info("Liquidity repair: %d rating(s) restored to their last real score, %d with none left "
                        "removed, %d false-zero snapshot(s) deleted",
                        restored.rowcount, unrated.rowcount, snapshots.rowcount)

    async def _migrate_dedupe_route_progression_pending_actions(self, db: aiosqlite.Connection) -> None:
        """Audit-confirmed defect #4 (2026-09-15 follow-up audit): the two partial UNIQUE
        indexes on route_progression_pending_actions (idx_..._leg_unique, idx_...
        _abandon_unique - added as defense-in-depth, see SCHEMA's own comment above them)
        used to be created directly in SCHEMA, which executescript runs BEFORE
        _run_migrations ever gets a chance to run. A database old enough to have queued a
        genuine duplicate before this uniqueness guard existed would fail CREATE UNIQUE
        INDEX outright with sqlite3.IntegrityError, crashing init() before startup even
        completes - confirmed via a standalone repro (a temp DB shaped like the
        pre-index schema, two abandon rows inserted for one thread, init() raised). Not
        evidence the live Pi currently has duplicates (it doesn't, checked directly) - a
        conditional upgrade risk for any database that does.

        Must run after every other migration above and before the two CREATE UNIQUE INDEX
        statements issued explicitly in init() (not left in SCHEMA - see its own comment).
        For 'abandon', keeps only the highest `id` (the freshest queued attempt -
        AUTOINCREMENT id is a strict, gap-free ordering, unlike created_at's one-second
        text resolution) and deletes the rest - there's no conflicting-payload concept
        for an abandon action (it either applies or it doesn't; two duplicate rows can't
        disagree about anything the way two different leg-outcome reports can), so which
        one survives never matters. Idempotent and cheap: a no-op once no duplicates
        remain, which is every ordinary startup from here on.

        'leg_outcome' needs its own, more careful reconciliation - see
        _dedupe_leg_outcome_pending_actions below for why a blind highest-id pick isn't
        safe for it the way it is for 'abandon' (follow-up audit finding #5, 2026-09-15).
        """
        cursor = await db.execute(
            """DELETE FROM route_progression_pending_actions
                WHERE action_kind = 'abandon' AND id NOT IN (
                    SELECT MAX(id) FROM route_progression_pending_actions
                    WHERE action_kind = 'abandon' GROUP BY thread_id
                )"""
        )
        if cursor.rowcount > 0:
            logger.warning(
                "Removed %d duplicate 'abandon' row(s) from route_progression_pending_actions "
                "before creating its uniqueness index - each duplicate is already safely "
                "covered by whichever row remains", cursor.rowcount,
            )
        await self._dedupe_leg_outcome_pending_actions(db)

    async def _dedupe_leg_outcome_pending_actions(self, db: aiosqlite.Connection) -> None:
        """The 'leg_outcome' half of _migrate_dedupe_route_progression_pending_actions.

        Follow-up audit finding #5 (2026-09-15): unlike 'abandon', a blind highest-id
        pick here can discard the one duplicate that actually MATCHES an outcome already
        committed to route_progression_legs, in favor of a conflicting one that
        handle_leg_outcome's own conflicting-report guard will just reject (harmlessly,
        but uselessly) the next time the recovery poller replays it - silently losing the
        only payload able to resume that leg's unfinished downstream work. A matching
        replay isn't just "also valid" the way two genuinely-interchangeable duplicates
        would be: handle_leg_outcome's own is_same_report fall-through specifically exists
        so a replay of the SAME already-saved report skips the redundant write and
        proceeds straight to whatever didn't finish last time (the next-leg prompt, or
        completion) - a non-matching replay can never do that, it can only ever produce a
        "this leg was already reported" message and get discarded. Confirmed via the
        audit's own reproduction: a 'matched' outcome saved without ever advancing, plus
        legacy duplicate rows ('matched', then a higher-id 'missing') - the old rule kept
        'missing' and the route never advanced, since the one payload that could have
        resumed it was gone.

        Reconciled in Python, not one clean DELETE, since "prefer the row that matches
        the committed outcome, else fall back to highest-id" isn't expressible as a
        single set-based SQL statement the way the abandon case is - but this only ever
        runs once per group of real duplicates (rare, legacy-only), so the extra
        round trips per group cost nothing that matters.
        """
        # init()'s own connection has no row_factory set (unlike self.connect()'s), so
        # every row read here is a plain positional tuple - matching this file's existing
        # precedent for other init()-time migrations (e.g. _migrate_pricing_strategy_check's
        # own row[0] access), not the column-name access self.connect()-based methods use.
        cursor = await db.execute(
            "SELECT DISTINCT thread_id, leg_index FROM route_progression_pending_actions "
            "WHERE action_kind = 'leg_outcome'"
        )
        groups = await cursor.fetchall()
        removed = 0
        for thread_id, leg_index in groups:
            cursor = await db.execute(
                """SELECT id, outcome, actual_price, actual_scu, precision
                   FROM route_progression_pending_actions
                   WHERE action_kind = 'leg_outcome' AND thread_id = ? AND leg_index = ?
                   ORDER BY id""",
                (thread_id, leg_index),
            )
            candidates = await cursor.fetchall()
            if len(candidates) <= 1:
                continue
            stored_cursor = await db.execute(
                """SELECT outcome, actual_price, actual_scu, precision FROM route_progression_legs
                   WHERE thread_id = ? AND leg_index = ?""",
                (thread_id, leg_index),
            )
            stored = await stored_cursor.fetchone()
            keep_id = None
            if stored is not None and stored[0] is not None:
                stored_outcome, stored_price, stored_scu, stored_precision = stored
                for candidate_id, outcome, actual_price, actual_scu, precision in candidates:
                    if (
                        outcome == stored_outcome
                        and actual_price == stored_price
                        and actual_scu == stored_scu
                        and precision == stored_precision
                    ):
                        keep_id = candidate_id
                        break
            if keep_id is None:
                # No committed outcome to reconcile against yet, or none of the
                # candidates match it (every one is equally useless to keep) - the
                # highest-id (freshest attempt) fallback matches the pre-existing,
                # still-correct behavior for that case. candidates is ORDER BY id, so
                # the last row is the highest id.
                keep_id = candidates[-1][0]
            ids_to_remove = [candidate_id for candidate_id, *_ in candidates if candidate_id != keep_id]
            await db.executemany(
                "DELETE FROM route_progression_pending_actions WHERE id = ?",
                [(row_id,) for row_id in ids_to_remove],
            )
            removed += len(ids_to_remove)
        if removed > 0:
            logger.warning(
                "Removed %d duplicate 'leg_outcome' row(s) from route_progression_pending_actions "
                "before creating its uniqueness index - preferred a payload matching an "
                "already-committed outcome where one exists, so its own unfinished "
                "downstream work can still be resumed", removed,
            )

    async def _run_migrations(self, db: aiosqlite.Connection) -> None:
        """Additive-only migrations for columns added to a table after it may have already
        been created (via CREATE TABLE IF NOT EXISTS above, which only creates - it never
        alters an existing table). SQLite has no "ADD COLUMN IF NOT EXISTS", so each ALTER is
        just attempted and a "duplicate column" failure (already-migrated or freshly-created
        with the column already in SCHEMA) is treated as success, not an error.
        """
        migrations = [
            "ALTER TABLE marketplace_alerts ADD COLUMN min_quality REAL",
            "ALTER TABLE marketplace_alerts ADD COLUMN max_quality REAL",
            # A DB created before the personal/global scope option existed has stock_alerts
            # rows with no `scope` column at all - this backfills them as 'global', matching
            # their actual existing behavior (channel post, ping the creator) exactly, so
            # nothing changes for anyone's already-running watches.
            "ALTER TABLE stock_alerts ADD COLUMN scope TEXT NOT NULL DEFAULT 'global'",
            # The same delivery choice on price and marketplace alerts (audit UX-12). Each
            # default matches how that table's existing alerts were already delivered.
            "ALTER TABLE price_alerts ADD COLUMN scope TEXT NOT NULL DEFAULT 'global'",
            "ALTER TABLE marketplace_alerts ADD COLUMN scope TEXT NOT NULL DEFAULT 'personal'",
            "ALTER TABLE marketplace_alerts ADD COLUMN guild_id INTEGER",
            "ALTER TABLE marketplace_alerts ADD COLUMN channel_id INTEGER",
            "ALTER TABLE liquidity_scores ADD COLUMN id_item INTEGER",
            "ALTER TABLE liquidity_scores ADD COLUMN negotiations_success INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE liquidity_scores ADD COLUMN negotiations_open INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE liquidity_scores ADD COLUMN listings_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE liquidity_scores ADD COLUMN listings_count_sell INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE liquidity_scores ADD COLUMN listings_count_buy INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE liquidity_score_snapshots ADD COLUMN listings_count_sell INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE liquidity_score_snapshots ADD COLUMN listings_count_buy INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE terminal_reference ADD COLUMN id_space_station INTEGER",
            "ALTER TABLE terminal_reference ADD COLUMN space_station_name TEXT",
            "ALTER TABLE terminal_reference ADD COLUMN id_outpost INTEGER",
            "ALTER TABLE terminal_reference ADD COLUMN outpost_name TEXT",
            "ALTER TABLE terminal_reference ADD COLUMN id_city INTEGER",
            "ALTER TABLE terminal_reference ADD COLUMN is_auto_load INTEGER",
            "ALTER TABLE terminal_data_health_state ADD COLUMN last_update_days_limit INTEGER",
            "ALTER TABLE terminal_data_health_state ADD COLUMN last_update_days_percentage INTEGER",
            "ALTER TABLE terminal_data_health_observations ADD COLUMN last_update_days_limit INTEGER",
            "ALTER TABLE terminal_data_health_observations ADD COLUMN last_update_days_percentage INTEGER",
            "ALTER TABLE marketplace_post_jobs ADD COLUMN custom_price INTEGER",
            "ALTER TABLE user_trading_preferences ADD COLUMN ship_name TEXT",
            "ALTER TABLE user_trading_preferences ADD COLUMN budget REAL",
            # Recommendation Outcome Tracking (Phase 1): distinguishes a player-confirmed
            # leg report from the UEX collector's own snapshot, so evidence classification
            # never silently blends an unverified player tap with UEX's own vetted figure.
            "ALTER TABLE terminal_market_state ADD COLUMN source TEXT NOT NULL DEFAULT 'uex' CHECK (source IN ('uex', 'player_report'))",
            "ALTER TABLE terminal_market_observations ADD COLUMN source TEXT NOT NULL DEFAULT 'uex' CHECK (source IN ('uex', 'player_report'))",
            "ALTER TABLE terminal_market_state ADD COLUMN buy_suppressed_until TEXT",
            "ALTER TABLE terminal_market_state ADD COLUMN sell_suppressed_until TEXT",
            "ALTER TABLE route_progression_threads ADD COLUMN advanced_to_index INTEGER NOT NULL DEFAULT -1",
            # Consistent Refinery System Names: /refineries_yields' own terminal_name only
            # embeds a system suffix for some terminals (gateway terminals disambiguating
            # same-named gateways in different systems), never for others - stored
            # separately so display logic can show the system consistently for every
            # terminal instead of relying on whichever ones UEX's raw text happens to name.
            "ALTER TABLE refinery_yield_observations ADD COLUMN star_system_name TEXT",
            # UEX's own per-row date_added/date_modified timestamps (int, per the
            # /refineries_yields docs) - distinct from recorded_day above, which is this
            # bot's OWN collection day, not UEX's. Lets a future look-back tell "this row
            # is old on UEX's own side too" apart from "we just haven't re-collected it."
            "ALTER TABLE refinery_yield_observations ADD COLUMN date_added INTEGER",
            "ALTER TABLE refinery_yield_observations ADD COLUMN date_modified INTEGER",
            # Audit-confirmed carry-forward defect: a retried/replayed leg report (after a
            # delivery failure, or via the durable recovery queue) always re-applied its
            # terminal_market_state update unconditionally - if anything else (a fresh UEX
            # collector snapshot, a different leg touching the same commodity/terminal)
            # wrote a newer value in the meantime, the replay silently overwrote it with
            # this report's own stale one. Marks whether THIS leg's update has already been
            # successfully applied, so a same-report replay can skip re-applying it once it
            # has - see record_player_report_market_update's own docstring for why this is
            # set atomically alongside the write itself, not as a separate step.
            "ALTER TABLE route_progression_legs ADD COLUMN market_update_applied_at TEXT",
            # Follow-up audit finding #2 (2026-09-15): market_update_applied_at above
            # used to gate BOTH the market-state write and the separate suppression
            # write - if suppression alone failed after the marker committed, no replay
            # ever retried it again. Tracked independently, set atomically inside
            # suppress_terminal_market_side's own transaction the same way
            # market_update_applied_at is - see that method's docstring.
            "ALTER TABLE route_progression_legs ADD COLUMN suppression_applied_at TEXT",
            # command_usage_by_user shipped without this column - added so the owner can
            # recognize who to reach out to for feedback, not just see a use count.
            "ALTER TABLE command_usage_by_user ADD COLUMN username TEXT NOT NULL DEFAULT ''",
            # Whether a ship_parts_reference port also takes a gun directly (the wiki lists
            # WeaponGun in a gun hardpoint's compatible_types), so /ship-parts-finder can
            # offer Weapons as well as Gun mounts for it. 0 on old rows until the daily
            # reference refresh (which also runs at startup) rewrites every ship.
            "ALTER TABLE ship_parts_reference ADD COLUMN accepts_guns INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE ship_parts_reference ADD COLUMN port_tags TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE ship_parts_reference ADD COLUMN editable INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE ship_parts_reference ADD COLUMN required_tags TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE ship_parts_reference ADD COLUMN equipped_uuid TEXT NOT NULL DEFAULT ''",
            # A new marketplace alert's first poll records what's already listed rather than
            # announcing it (audit UX-2); existing alerts had already been polling, hence 1.
            "ALTER TABLE marketplace_alerts ADD COLUMN baseline_done INTEGER NOT NULL DEFAULT 1",
            # Server analytics' moderation counts (PROJECT_CONTEXT.md entry 155).
            "ALTER TABLE analytics_state ADD COLUMN audit_read_from TEXT",
            # Member referrals: who made the invite a join came through (entry 156).
            "ALTER TABLE member_movements ADD COLUMN inviter_id INTEGER",
            # The same hourly totals for members in their first 3 weeks (entry 158).
            "ALTER TABLE activity_hours ADD COLUMN new_messages INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE activity_hours ADD COLUMN new_voice_minutes INTEGER NOT NULL DEFAULT 0",
            # The 2026-11-04 audit: when the audit log was last read back, and the one-time removal
            # of system messages ("X joined") that had been counted as posts.
            "ALTER TABLE analytics_state ADD COLUMN audit_checked_at TEXT",
            "ALTER TABLE analytics_state ADD COLUMN system_cleaned_at TEXT",
            # Join and leave cards for staff (entry 161): NULL #staff, 0 off, else that channel.
            "ALTER TABLE analytics_state ADD COLUMN join_cards_channel_id INTEGER",
            # Ops ranks count event attendance too (entry 162): which op came from which card,
            # and the cards already credited.
            "ALTER TABLE voice_ops ADD COLUMN card_id INTEGER",
            "ALTER TABLE event_cards ADD COLUMN ops_credited INTEGER NOT NULL DEFAULT 0",
            # A tidy #events (entry 164): when a card's op was over, and when it was cleared away.
            "ALTER TABLE event_cards ADD COLUMN over_at INTEGER",
            "ALTER TABLE event_cards ADD COLUMN cleaned_at INTEGER",
            # An op whose Discord event was cancelled after it had started (entry 166) was ended,
            # not called off: its attendance counts for Ops ranks. Nothing matches once fixed.
            """UPDATE event_cards SET state = 'ended'
               WHERE state = 'cancelled' AND over_at IS NOT NULL AND over_at >= starts_at""",
            # Ops ranks by time at ops (entry 167). Ops already credited get everyone's minutes,
            # not only the 30+ minute attendees', and op_minutes is always the sum of a member's
            # op time - so each start-up agrees with what record_op adds.
            "ALTER TABLE voice_members ADD COLUMN op_minutes INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE voice_op_attendance ADD COLUMN counted INTEGER NOT NULL DEFAULT 1",
            # Each event's XP recap (entry 168), posted once.
            "ALTER TABLE event_cards ADD COLUMN xp_recapped INTEGER NOT NULL DEFAULT 0",
            # Event ops credit only those on the card from entry 169 on: the fill-in is for the
            # ops before, which credited everyone there.
            "ALTER TABLE voice_ops ADD COLUMN sign_ups_only INTEGER NOT NULL DEFAULT 0",
            """INSERT OR IGNORE INTO voice_op_attendance (op_id, user_id, minutes, counted)
               SELECT o.id, e.user_id, e.minutes, 0 FROM voice_ops o JOIN event_attendance e ON e.card_id = o.card_id
               WHERE e.minutes > 0 AND o.sign_ups_only = 0""",
            """INSERT OR IGNORE INTO voice_members (guild_id, user_id)
               SELECT DISTINCT o.guild_id, a.user_id FROM voice_op_attendance a JOIN voice_ops o ON o.id = a.op_id""",
            """UPDATE voice_members SET op_minutes = COALESCE((
                   SELECT SUM(a.minutes) FROM voice_op_attendance a JOIN voice_ops o ON o.id = a.op_id
                   WHERE o.guild_id = voice_members.guild_id AND a.user_id = voice_members.user_id), 0)""",
        ]
        for statement in migrations:
            try:
                await db.execute(statement)
            except aiosqlite.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise

    @staticmethod
    async def _configure_connection(db: aiosqlite.Connection) -> None:
        """WAL persists in the database file itself once set, but busy_timeout is a
        per-connection runtime setting that resets on every new connection - both are
        set here so every caller gets them, not just this method's own direct callers.

        Without an explicit busy_timeout, aiosqlite/sqlite3's own default (5s) is what
        was in effect - confirmed live: with ~8 independent background pollers each
        opening their own connection to write, two whose loops happen to coincide (e.g.
        intelligence.py's 1h and 2h collectors, which coincide every 2h since both start
        from the same bot-startup reference point) can occasionally still exceed 5s,
        surfacing as 'sqlite3.OperationalError: database is locked' and silently
        dropping that write cycle (caught and logged, not fatal, but still a real gap in
        data freshness). WAL mode also makes each commit itself faster/cheaper, shrinking
        the window during which a lock is even held.
        """
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA busy_timeout=30000")

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[aiosqlite.Connection]:
        db = await aiosqlite.connect(self._path)
        db.row_factory = aiosqlite.Row
        await self._configure_connection(db)
        try:
            yield db
        finally:
            await db.close()

    # -- UEX data-intelligence snapshots -------------------------------------

    @staticmethod
    def _number(value: Any) -> float | None:
        if value is None or value == "":
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _integer(cls, value: Any) -> int | None:
        number = cls._number(value)
        return int(number) if number is not None else None

    @classmethod
    def _flag(cls, value: Any) -> int:
        """Normalize UEX's mixed 0/1, strings, and booleans without treating '0' as true."""
        if isinstance(value, str) and value.strip().lower() in {"true", "yes"}:
            return 1
        return 1 if (cls._integer(value) or 0) != 0 else 0

    async def record_terminal_market_snapshot(
        self, rows: list[dict[str, Any]], *, source: str = "uex"
    ) -> tuple[int, int]:
        """Store all currently known terminal commodity states, appending history only for
        changed values. Returns ``(changed_rows, valid_rows)`` for concise collector logs.

        ``source`` tags who reported these figures ('uex', the default, for the intelligence
        collector; 'player_report' for a confirmed Recommendation Outcome Tracking leg) so
        evidence classification never silently blends an unverified player tap with UEX's
        own vetted figure. It always overwrites the stored value on conflict - a later 'uex'
        write correctly reverts a prior 'player_report' tag, matching the documented design
        that a local correction is temporary, not permanent, until the next real UEX poll.
        Excluded from the changed-detection comparison: a re-confirmation that happens to
        match already-stored values (a 'matched' leg outcome, most commonly) shouldn't create
        a spurious observation-history row just because its source tag differs.
        """
        normalized: list[tuple[Any, ...]] = []
        for row in rows:
            id_commodity = self._integer(row.get("id_commodity"))
            id_terminal = self._integer(row.get("id_terminal"))
            commodity_name = row.get("commodity_name")
            terminal_name = row.get("terminal_name")
            if id_commodity is None or id_terminal is None or not commodity_name or not terminal_name:
                continue
            normalized.append(
                (
                    id_commodity, id_terminal, str(commodity_name), str(terminal_name),
                    self._number(row.get("price_buy")), self._number(row.get("price_sell")),
                    self._number(row.get("scu_buy")), self._number(row.get("scu_sell")),
                    self._integer(row.get("status_buy")), self._integer(row.get("status_sell")),
                    self._integer(row.get("quality")),
                    self._number(row.get("volatility_price_buy")), self._number(row.get("volatility_price_sell")),
                    self._integer(coalesce_report_count(
                        row.get("price_buy_users_rows"), row.get("scu_buy_users_rows")
                    )),
                    self._integer(coalesce_report_count(
                        row.get("price_sell_users_rows"), row.get("scu_sell_users_rows")
                    )),
                    source,
                )
            )
        if not normalized:
            return (0, 0)

        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT id_commodity, id_terminal, commodity_name, terminal_name, price_buy,
                          price_sell, scu_buy, scu_sell, status_buy, status_sell, quality,
                          volatility_buy, volatility_sell, buy_report_count, sell_report_count
                   FROM terminal_market_state"""
            )
            existing = {
                (row["id_commodity"], row["id_terminal"]): tuple(row)[2:]
                for row in await cursor.fetchall()
            }
            changed = [row for row in normalized if existing.get((row[0], row[1])) != row[2:-1]]
            await db.executemany(
                """INSERT INTO terminal_market_state
                   (id_commodity, id_terminal, commodity_name, terminal_name, price_buy, price_sell,
                    scu_buy, scu_sell, status_buy, status_sell, quality, volatility_buy,
                    volatility_sell, buy_report_count, sell_report_count, last_seen, source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), ?)
                   ON CONFLICT(id_commodity, id_terminal) DO UPDATE SET
                       commodity_name=excluded.commodity_name, terminal_name=excluded.terminal_name,
                       price_buy=excluded.price_buy, price_sell=excluded.price_sell, scu_buy=excluded.scu_buy,
                       scu_sell=excluded.scu_sell, status_buy=excluded.status_buy, status_sell=excluded.status_sell,
                       quality=excluded.quality, volatility_buy=excluded.volatility_buy,
                       volatility_sell=excluded.volatility_sell,
                       buy_report_count=excluded.buy_report_count, sell_report_count=excluded.sell_report_count,
                       last_seen=datetime('now'), source=excluded.source""",
                normalized,
            )
            if changed:
                await db.executemany(
                    """INSERT INTO terminal_market_observations
                       (id_commodity, id_terminal, commodity_name, terminal_name, price_buy, price_sell,
                        scu_buy, scu_sell, status_buy, status_sell, quality, volatility_buy,
                        volatility_sell, buy_report_count, sell_report_count, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    changed,
                )
            await db.commit()
        return (len(changed), len(normalized))

    # A player-reported leg outcome only ever carries ONE side's fields (see
    # bot.uex.route_progression.terminal_state_update_for_outcome) - these are the only
    # columns record_player_report_market_update ever touches; commodity_name/terminal_name
    # are handled separately (always written) and quality/volatility_*/*_report_count are
    # never touched by a player report at all, since it was never given a value for them.
    _PLAYER_REPORT_OPTIONAL_COLUMNS = (
        "price_buy", "price_sell", "scu_buy", "scu_sell", "status_buy", "status_sell",
    )

    async def record_player_report_market_update(
        self, row: dict[str, Any], *, thread_id: int, leg_index: int
    ) -> None:
        """Merge ONE confirmed player-reported leg outcome into terminal_market_state,
        touching only the side's fields the outcome actually carries - unlike
        record_terminal_market_snapshot's full-row UEX-collector semantics (a complete
        snapshot that legitimately replaces every field), a partial player report must
        never blank out the other side's price/stock/status, or quality/volatility/report
        counts, which it was never given in the first place. A buy-side 'matched' report
        must not erase the sell side's price/demand/status just because this row's dict
        doesn't mention them.

        A column's mere PRESENCE as a key in ``row`` - even mapped to None (e.g. a
        'missing' outcome's confirmed-unknown price) - marks it as an intentional value to
        write; an ABSENT key is left completely untouched. This is what distinguishes "the
        player confirmed this is now unknown" from "the player's report never covered this
        at all."

        Appends a terminal_market_observations row (tagged source='player_report') only
        when the merge actually changes on-disk state, matching
        record_terminal_market_snapshot's own change-only history semantics - a 'matched'
        re-confirmation that happens to match what's already stored doesn't create a
        spurious observation.

        Also marks route_progression_legs.market_update_applied_at for (thread_id,
        leg_index) in this SAME transaction (one connection, one commit) - audit-confirmed
        carry-forward defect: the caller (handle_leg_outcome) must never call this again
        for a leg once it's applied, since terminal_market_state may have moved on to
        something newer by the time a replay reaches here, and reapplying this report's
        own values would silently clobber it. The marker has to land in the SAME commit as
        the write it's guarding - marking it in a separate call, before this one, would
        mean a failure in the write below leaves it falsely marked "applied" with nothing
        actually written; marking it after, in a separate call, would mean a crash between
        the two leaves it un-marked, which is safe (a retry just re-applies once more) but
        only if callers can't observe a nonatomic half-state in between, which a single
        transaction guarantees and two separate calls would not.
        """
        id_commodity = self._integer(row.get("id_commodity"))
        id_terminal = self._integer(row.get("id_terminal"))
        commodity_name = row.get("commodity_name")
        terminal_name = row.get("terminal_name")
        if id_commodity is None or id_terminal is None or not commodity_name or not terminal_name:
            return

        present_columns = [c for c in self._PLAYER_REPORT_OPTIONAL_COLUMNS if c in row]
        if not present_columns:
            return

        def _normalize(column: str, value: Any) -> Any:
            return self._integer(value) if column in ("status_buy", "status_sell") else self._number(value)

        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM terminal_market_state WHERE id_commodity = ? AND id_terminal = ?",
                (id_commodity, id_terminal),
            )
            existing_row = await cursor.fetchone()
            existing = dict(existing_row) if existing_row is not None else None

            merged = {column: (existing.get(column) if existing else None) for column in self._PLAYER_REPORT_OPTIONAL_COLUMNS}
            for column in present_columns:
                merged[column] = _normalize(column, row[column])

            changed = existing is None or any(
                merged[column] != existing.get(column) for column in self._PLAYER_REPORT_OPTIONAL_COLUMNS
            )

            set_clause = ", ".join(f"{column}=excluded.{column}" for column in present_columns)
            await db.execute(
                f"""INSERT INTO terminal_market_state
                    (id_commodity, id_terminal, commodity_name, terminal_name,
                     price_buy, price_sell, scu_buy, scu_sell, status_buy, status_sell,
                     last_seen, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), 'player_report')
                    ON CONFLICT(id_commodity, id_terminal) DO UPDATE SET
                        commodity_name=excluded.commodity_name, terminal_name=excluded.terminal_name,
                        {set_clause}, last_seen=datetime('now'), source='player_report'""",
                (
                    id_commodity, id_terminal, str(commodity_name), str(terminal_name),
                    merged["price_buy"], merged["price_sell"], merged["scu_buy"], merged["scu_sell"],
                    merged["status_buy"], merged["status_sell"],
                ),
            )
            if changed:
                await db.execute(
                    """INSERT INTO terminal_market_observations
                       (id_commodity, id_terminal, commodity_name, terminal_name, price_buy, price_sell,
                        scu_buy, scu_sell, status_buy, status_sell, quality, volatility_buy,
                        volatility_sell, buy_report_count, sell_report_count, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'player_report')""",
                    (
                        id_commodity, id_terminal, str(commodity_name), str(terminal_name),
                        merged["price_buy"], merged["price_sell"], merged["scu_buy"], merged["scu_sell"],
                        merged["status_buy"], merged["status_sell"],
                        existing.get("quality") if existing else None,
                        existing.get("volatility_buy") if existing else None,
                        existing.get("volatility_sell") if existing else None,
                        existing.get("buy_report_count") if existing else None,
                        existing.get("sell_report_count") if existing else None,
                    ),
                )
            await db.execute(
                """UPDATE route_progression_legs SET market_update_applied_at = datetime('now')
                   WHERE thread_id = ? AND leg_index = ? AND market_update_applied_at IS NULL""",
                (thread_id, leg_index),
            )
            await db.commit()

    async def suppress_terminal_market_side(
        self, *, id_commodity: int, id_terminal: int, side: str, until: str,
        thread_id: int, leg_index: int,
    ) -> None:
        """Mark one (commodity, terminal) pair's buy or sell side suppressed from route
        recommendations until `until` (a naive UTC string matching SQLite's own
        datetime('now') format) - called after a player report confirms that side is
        genuinely empty (see bot/uex/route_progression.py's update_confirms_depletion).
        A no-op (on the suppression write itself) if the pair has no terminal_market_state
        row yet (nothing to suppress a recommendation FROM in that case).

        Also marks route_progression_legs.suppression_applied_at for (thread_id,
        leg_index) in this SAME transaction - follow-up audit finding #2 (2026-09-15):
        this used to share market_update_applied_at with record_player_report_market_
        update's own write, so a suppression failure occurring AFTER that marker had
        already committed was never retried again on any later replay (the caller
        skipped this whole call once market_update_already_applied was true). Tracked
        with its own independent marker instead, set atomically alongside this write for
        the exact same reason record_player_report_market_update's own marker is: a
        failure here must leave it unmarked (so a retry tries again), and success must
        never be observably separate from the marker being set."""
        column = "buy_suppressed_until" if side == "buy" else "sell_suppressed_until"
        async with self.connect() as db:
            await db.execute(
                f"UPDATE terminal_market_state SET {column} = ? WHERE id_commodity = ? AND id_terminal = ?",
                (until, id_commodity, id_terminal),
            )
            await db.execute(
                """UPDATE route_progression_legs SET suppression_applied_at = datetime('now')
                   WHERE thread_id = ? AND leg_index = ? AND suppression_applied_at IS NULL""",
                (thread_id, leg_index),
            )
            await db.commit()

    async def record_hedge_report_market_update(self, row: dict[str, Any]) -> None:
        """The hedge-report counterpart to record_player_report_market_update, for a
        route_progression_hedges row instead of a route_progression_legs one - a
        suggested hedge was never part of the route the player asked to track, so there
        is no real (thread_id, leg_index) to mark, and this deliberately never touches
        route_progression_legs at all (unlike the sibling method, which always does).
        Kept as its own copy of the merge/write logic rather than sharing code with that
        method, specifically so a change to the tracked-route path can never accidentally
        alter hedge-report behavior (or vice versa) as a side effect - if the two ever
        need to diverge (e.g. a different idempotency rule for hedges), that already
        matches the intent, not an oversight. Any change to the SQL/merge semantics here
        should be checked against record_player_report_market_update's own docstring for
        whether the same reasoning applies there too, and vice versa.
        """
        id_commodity = self._integer(row.get("id_commodity"))
        id_terminal = self._integer(row.get("id_terminal"))
        commodity_name = row.get("commodity_name")
        terminal_name = row.get("terminal_name")
        if id_commodity is None or id_terminal is None or not commodity_name or not terminal_name:
            return

        present_columns = [c for c in self._PLAYER_REPORT_OPTIONAL_COLUMNS if c in row]
        if not present_columns:
            return

        def _normalize(column: str, value: Any) -> Any:
            return self._integer(value) if column in ("status_buy", "status_sell") else self._number(value)

        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM terminal_market_state WHERE id_commodity = ? AND id_terminal = ?",
                (id_commodity, id_terminal),
            )
            existing_row = await cursor.fetchone()
            existing = dict(existing_row) if existing_row is not None else None

            merged = {column: (existing.get(column) if existing else None) for column in self._PLAYER_REPORT_OPTIONAL_COLUMNS}
            for column in present_columns:
                merged[column] = _normalize(column, row[column])

            changed = existing is None or any(
                merged[column] != existing.get(column) for column in self._PLAYER_REPORT_OPTIONAL_COLUMNS
            )

            set_clause = ", ".join(f"{column}=excluded.{column}" for column in present_columns)
            await db.execute(
                f"""INSERT INTO terminal_market_state
                    (id_commodity, id_terminal, commodity_name, terminal_name,
                     price_buy, price_sell, scu_buy, scu_sell, status_buy, status_sell,
                     last_seen, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), 'player_report')
                    ON CONFLICT(id_commodity, id_terminal) DO UPDATE SET
                        commodity_name=excluded.commodity_name, terminal_name=excluded.terminal_name,
                        {set_clause}, last_seen=datetime('now'), source='player_report'""",
                (
                    id_commodity, id_terminal, str(commodity_name), str(terminal_name),
                    merged["price_buy"], merged["price_sell"], merged["scu_buy"], merged["scu_sell"],
                    merged["status_buy"], merged["status_sell"],
                ),
            )
            if changed:
                await db.execute(
                    """INSERT INTO terminal_market_observations
                       (id_commodity, id_terminal, commodity_name, terminal_name, price_buy, price_sell,
                        scu_buy, scu_sell, status_buy, status_sell, quality, volatility_buy,
                        volatility_sell, buy_report_count, sell_report_count, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'player_report')""",
                    (
                        id_commodity, id_terminal, str(commodity_name), str(terminal_name),
                        merged["price_buy"], merged["price_sell"], merged["scu_buy"], merged["scu_sell"],
                        merged["status_buy"], merged["status_sell"],
                        existing.get("quality") if existing else None,
                        existing.get("volatility_buy") if existing else None,
                        existing.get("volatility_sell") if existing else None,
                        existing.get("buy_report_count") if existing else None,
                        existing.get("sell_report_count") if existing else None,
                    ),
                )
            await db.commit()

    async def create_route_progression_hedge(
        self, *,
        thread_id: int, origin_leg_index: int, destination_leg_index: int,
        id_commodity: int, commodity_name: str,
        id_terminal_origin: int, terminal_name_origin: str,
        id_terminal_destination: int, terminal_name_destination: str,
        quoted_price_buy: float | None, quoted_scu: float | None, quoted_price_sell: float | None,
        market_scu_buy: float | None, market_scu_sell: float | None,
        status_buy: int | None, status_sell: int | None,
    ) -> int:
        """Records a hedge suggestion (bot.uex.mixed_routes.find_hedge_cargo) so its
        buy/sell confirmations can be collected later - see route_progression_hedges'
        own schema comment for why this is a separate table, not a route_progression_legs
        row. Returns the new hedge's id."""
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO route_progression_hedges
                   (thread_id, origin_leg_index, destination_leg_index, id_commodity, commodity_name,
                    id_terminal_origin, terminal_name_origin, id_terminal_destination, terminal_name_destination,
                    quoted_price_buy, quoted_scu, quoted_price_sell, market_scu_buy, market_scu_sell,
                    status_buy, status_sell)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    thread_id, origin_leg_index, destination_leg_index, id_commodity, commodity_name,
                    id_terminal_origin, terminal_name_origin, id_terminal_destination, terminal_name_destination,
                    quoted_price_buy, quoted_scu, quoted_price_sell, market_scu_buy, market_scu_sell,
                    status_buy, status_sell,
                ),
            )
            await db.commit()
            return cursor.lastrowid

    async def get_route_progression_hedge(self, hedge_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM route_progression_hedges WHERE id = ?", (hedge_id,))
            row = await cursor.fetchone()
        return dict(row) if row is not None else None

    async def get_pending_hedge_sell_for_leg(
        self, thread_id: int, destination_leg_index: int
    ) -> dict[str, Any] | None:
        """The hedge (if any) whose buy side is already confirmed and whose sell side
        isn't yet, for the anchor leg about to be prompted - used to piggyback a hedge
        sale confirmation onto that leg's own prompt. A hedge whose buy side was never
        confirmed has nothing to ask about yet (the player may never have gone through
        with it), so it's deliberately excluded here, not just left for later."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT * FROM route_progression_hedges
                   WHERE thread_id = ? AND destination_leg_index = ?
                     AND buy_outcome IS NOT NULL AND sell_outcome IS NULL
                   ORDER BY id LIMIT 1""",
                (thread_id, destination_leg_index),
            )
            row = await cursor.fetchone()
        return dict(row) if row is not None else None

    async def record_hedge_side_outcome(
        self, hedge_id: int, side: str, *,
        outcome: str, actual_price: float | None, actual_scu: float | None,
    ) -> bool:
        """Idempotent, matching record_route_progression_leg_outcome's own WHERE-guarded
        UPDATE - only the first report for a given side actually commits; a retry or a
        second click sees 0 rows affected and returns False."""
        if side not in ("buy", "sell"):
            raise ValueError(f"side must be 'buy' or 'sell', got {side!r}")
        outcome_column = f"{side}_outcome"
        price_column = f"{side}_actual_price"
        scu_column = f"{side}_actual_scu"
        reported_column = f"{side}_reported_at"
        async with self.connect() as db:
            cursor = await db.execute(
                f"""UPDATE route_progression_hedges
                    SET {outcome_column} = ?, {price_column} = ?, {scu_column} = ?,
                        {reported_column} = datetime('now')
                    WHERE id = ? AND {outcome_column} IS NULL""",
                (outcome, actual_price, actual_scu, hedge_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def suppress_hedge_market_side(
        self, *, id_commodity: int, id_terminal: int, side: str, until: str
    ) -> None:
        """The hedge-report counterpart to suppress_terminal_market_side, for the same
        reason record_hedge_report_market_update exists separately from
        record_player_report_market_update: a hedge has no real route_progression_legs
        row of its own. Critically, this must NEVER reuse the sibling method by passing
        the anchor route's own destination_leg_index - that would mark the ANCHOR leg's
        suppression_applied_at for a suppression that's actually about the hedge's
        commodity/terminal, silently causing a later, genuine suppression need for that
        anchor leg to be skipped as 'already applied' when it never was."""
        column = "buy_suppressed_until" if side == "buy" else "sell_suppressed_until"
        async with self.connect() as db:
            await db.execute(
                f"UPDATE terminal_market_state SET {column} = ? WHERE id_commodity = ? AND id_terminal = ?",
                (until, id_commodity, id_terminal),
            )
            await db.commit()

    async def get_suppressed_sides_by_ids(
        self, commodity_terminal_ids: list[tuple[int, int]], *, now: str
    ) -> dict[tuple[int, int], dict[str, bool]]:
        """Bulk lookup of which side(s) are CURRENTLY suppressed (until is set and still
        in the future relative to `now`, a naive UTC string) for each requested pair -
        same bulk-then-filter shape as get_route_market_signals_by_ids. Only pairs with at
        least one active suppression are included in the result; a pair absent from the
        result has neither side suppressed."""
        keys: set[tuple[int, int]] = set()
        for commodity_id, terminal_id in commodity_terminal_ids:
            parsed_commodity = self._integer(commodity_id)
            parsed_terminal = self._integer(terminal_id)
            if (
                parsed_commodity is not None and parsed_commodity > 0
                and parsed_terminal is not None and parsed_terminal > 0
            ):
                keys.add((parsed_commodity, parsed_terminal))
        if not keys:
            return {}
        commodity_ids = sorted({key[0] for key in keys})
        terminal_ids = sorted({key[1] for key in keys})
        commodity_marks = ",".join("?" for _ in commodity_ids)
        terminal_marks = ",".join("?" for _ in terminal_ids)
        async with self.connect() as db:
            cursor = await db.execute(
                f"""SELECT id_commodity, id_terminal, buy_suppressed_until, sell_suppressed_until
                    FROM terminal_market_state
                    WHERE id_commodity IN ({commodity_marks}) AND id_terminal IN ({terminal_marks})
                      AND (
                          (buy_suppressed_until IS NOT NULL AND buy_suppressed_until > ?)
                          OR (sell_suppressed_until IS NOT NULL AND sell_suppressed_until > ?)
                      )""",
                [*commodity_ids, *terminal_ids, now, now],
            )
            rows = await cursor.fetchall()
        result: dict[tuple[int, int], dict[str, bool]] = {}
        for row in rows:
            key = (int(row["id_commodity"]), int(row["id_terminal"]))
            if key not in keys:
                continue
            result[key] = {
                "buy": row["buy_suppressed_until"] is not None and row["buy_suppressed_until"] > now,
                "sell": row["sell_suppressed_until"] is not None and row["sell_suppressed_until"] > now,
            }
        return result

    # -- Recommendation Outcome Tracking (Phase 1) ---------------------------------------

    async def create_route_progression_thread(
        self,
        *,
        thread_id: int,
        user_id: int,
        guild_id: int,
        route_kind: str,
        route_snapshot: dict[str, Any],
        legs: list[dict[str, Any]],
    ) -> None:
        """Create a tracked route's thread row and its per-leg rows together. Each entry in
        ``legs`` needs side/id_terminal/id_commodity, plus optional quoted_price/quoted_scu/
        quoted_status - leg_index is assigned from list order."""
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO route_progression_threads
                   (thread_id, user_id, guild_id, route_kind, route_snapshot, total_legs)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (thread_id, user_id, guild_id, route_kind, json.dumps(route_snapshot), len(legs)),
            )
            await db.executemany(
                """INSERT INTO route_progression_legs
                   (thread_id, leg_index, side, id_terminal, id_commodity,
                    quoted_price, quoted_scu, quoted_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        thread_id, index, leg["side"], leg["id_terminal"], leg["id_commodity"],
                        leg.get("quoted_price"), leg.get("quoted_scu"), leg.get("quoted_status"),
                    )
                    for index, leg in enumerate(legs)
                ],
            )
            await db.commit()

    async def delete_route_progression_thread(self, thread_id: int) -> None:
        """Removes a route-progression thread and its legs entirely - not part of the
        normal lifecycle (abandon/complete via set_route_progression_thread_status are the
        correct terminal states for a route that ever became genuinely trackable). Used
        only by start_tracking's own rollback when a step AFTER this row was created
        (an intro message, the first leg prompt) fails partway through - audit-confirmed
        defect #4. No FOREIGN KEY/cascade exists on route_progression_legs, so both tables
        need an explicit delete."""
        async with self.connect() as db:
            await db.execute("DELETE FROM route_progression_legs WHERE thread_id = ?", (thread_id,))
            await db.execute("DELETE FROM route_progression_threads WHERE thread_id = ?", (thread_id,))
            await db.commit()

    async def get_route_progression_thread(self, thread_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM route_progression_threads WHERE thread_id = ?", (thread_id,)
            )
            row = await cursor.fetchone()
        return dict(row) if row is not None else None

    async def get_route_progression_legs(self, thread_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM route_progression_legs WHERE thread_id = ? ORDER BY leg_index",
                (thread_id,),
            )
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_route_progression_leg(self, thread_id: int, leg_index: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM route_progression_legs WHERE thread_id = ? AND leg_index = ?",
                (thread_id, leg_index),
            )
            row = await cursor.fetchone()
        return dict(row) if row is not None else None

    async def record_route_progression_leg_outcome(
        self,
        *,
        thread_id: int,
        leg_index: int,
        outcome: str,
        actual_price: float | None = None,
        actual_scu: float | None = None,
        precision: str | None = None,
    ) -> bool:
        """Records a leg's outcome - but only the FIRST time; the WHERE clause's own
        `outcome IS NULL` guard makes this a no-op (0 rows affected) for any second call
        against the same leg, however it was reached (a genuinely duplicate leg-outcome
        report from two live prompts for the same leg, or a retried handle_leg_outcome
        whose earlier attempt already got this far). Returns whether THIS call actually
        wrote the row - callers must not treat their own outcome as authoritative unless
        this is True, since a duplicate/losing report must never be allowed to overwrite
        (or drive downstream side effects for) whichever report won the race.

        Also refuses (0 rows affected) once the thread's own status has left 'in_progress'
        - audit-confirmed defect #3: without this, a leg-outcome report racing a concurrent
        abandonment could still record an outcome and drive its market-state side effects
        for a route nobody is tracking anymore. Callers must tell this reason apart from
        "a different report already won" (see handle_leg_outcome) - both return False here,
        but only one means "check what's already stored," the other means "the thread is
        gone, don't act on this report at all"."""
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE route_progression_legs
                   SET outcome = ?, actual_price = ?, actual_scu = ?, precision = ?,
                       reported_at = datetime('now')
                   WHERE thread_id = ? AND leg_index = ? AND outcome IS NULL
                     AND (SELECT status FROM route_progression_threads WHERE thread_id = ?) = 'in_progress'""",
                (outcome, actual_price, actual_scu, precision, thread_id, leg_index, thread_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def claim_route_progression_advance(self, thread_id: int, *, to_index: int) -> bool:
        """Atomically claims the right to perform the "advance" step for `to_index` (post
        that leg's prompt, or - when to_index == total_legs - send the completion message)
        - the conditional UPDATE only succeeds when nothing has already claimed this index
        or a later one, so calling this twice for the same to_index (a retried
        handle_leg_outcome, or the recovery poller redoing a step that already happened)
        only actually performs the send once. Returns whether THIS call won the claim.

        Also refuses once the thread's status has left 'in_progress' - audit-confirmed
        defect #3: without this, a leg-outcome report racing a concurrent abandonment could
        still claim the right to post a next-leg prompt (or the completion message) into an
        already-abandoned thread. Both existing callers (_post_leg_prompt,
        handle_leg_outcome's completion branch) already treat a lost claim as "nothing to
        do here, return quietly" - exactly the right behavior for this new reason too."""
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE route_progression_threads SET advanced_to_index = ?
                   WHERE thread_id = ? AND advanced_to_index < ? AND status = 'in_progress'""",
                (to_index, thread_id, to_index),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def release_route_progression_advance_claim(
        self, thread_id: int, *, claimed_index: int, revert_to: int
    ) -> bool:
        """Undoes a claim_route_progression_advance call whose guarded action (the
        Discord send, or the completion status write) definitely failed - a committed
        claim is not proof the thing it guards actually happened, so a definite failure
        must give a retry's own claim attempt the chance to win again rather than seeing
        the index as already (falsely) advanced. Only releases if the row still shows
        exactly `claimed_index` - if something else has since moved it further (which
        shouldn't happen for a single in-flight action, but costs nothing to guard),
        this is a stale release and must not stomp on that newer progress."""
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE route_progression_threads SET advanced_to_index = ?
                   WHERE thread_id = ? AND advanced_to_index = ?""",
                (revert_to, thread_id, claimed_index),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def set_route_progression_thread_status(self, thread_id: int, status: str) -> bool:
        """status: 'completed' or 'abandoned'. completed_at's name predates 'abandoned'
        being added - read it as "when this thread stopped being in_progress," not
        literally "when it succeeded".

        Only writes while the thread is still 'in_progress' - audit-confirmed defect #3:
        the previous unconditional UPDATE let a completion write silently overwrite a
        concurrent abandonment (or vice versa), whichever call happened to run second,
        even though the two are mutually exclusive real-world outcomes. Returns whether
        THIS call actually changed the status - callers (handle_leg_outcome's completion
        branch, abandon_thread) must skip their own success messaging/archiving when this
        is False, since some other action already decided this thread's fate first."""
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE route_progression_threads
                   SET status = ?, completed_at = datetime('now')
                   WHERE thread_id = ? AND status = 'in_progress'""",
                (status, thread_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_stale_route_progression_threads(self, *, older_than_hours: float) -> list[dict[str, Any]]:
        """in_progress threads with no recent activity - used by the abandonment poller to
        auto-close threads nobody came back to. Activity is the thread's most recently
        reported leg, or its own created_at if no leg has been reported yet."""
        threshold_modifier = f"-{abs(older_than_hours)} hours"
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT t.* FROM route_progression_threads AS t
                   WHERE t.status = 'in_progress'
                     AND COALESCE(
                           (SELECT MAX(l.reported_at) FROM route_progression_legs AS l
                            WHERE l.thread_id = t.thread_id),
                           t.created_at
                         ) <= datetime('now', ?)""",
                (threshold_modifier,),
            )
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def queue_route_progression_leg_recovery(
        self,
        *,
        thread_id: int,
        leg_index: int,
        side: str,
        id_terminal: int,
        id_commodity: int,
        terminal_name: str,
        commodity_name: str,
        display_label: str,
        quoted_price: float | None,
        quoted_scu: float | None,
        quoted_status: int | None,
        market_scu: float | None,
        outcome: str,
        actual_price: float | None,
        actual_scu: float | None,
        precision: str | None,
    ) -> None:
        """Durably queues a leg-outcome action whose post-ack retries were all exhausted -
        carries every field needed to reconstruct the leg and re-run handle_leg_outcome
        later with no dependency on RouteProgression._active_legs (see the table's own
        comment in SCHEMA for why). Picked up by retry_pending_route_progression_actions.

        INSERT OR IGNORE against idx_route_progression_pending_actions_leg_unique - see
        that index's own schema comment for why this is defense-in-depth rather than a
        confirmed-reachable case. A silently-ignored duplicate is still correctly reported
        as "recovery scheduled" by the caller either way, since the original row is still
        there and still valid."""
        async with self.connect() as db:
            await db.execute(
                """INSERT OR IGNORE INTO route_progression_pending_actions
                   (thread_id, action_kind, leg_index, side, id_terminal, id_commodity,
                    terminal_name, commodity_name, display_label, quoted_price, quoted_scu,
                    quoted_status, market_scu, outcome, actual_price, actual_scu, precision)
                   VALUES (?, 'leg_outcome', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    thread_id, leg_index, side, id_terminal, id_commodity, terminal_name,
                    commodity_name, display_label, quoted_price, quoted_scu, quoted_status,
                    market_scu, outcome, actual_price, actual_scu, precision,
                ),
            )
            await db.commit()

    async def queue_route_progression_abandon_recovery(self, *, thread_id: int, reason: str) -> None:
        """Durably queues an abandon action whose post-ack retries were all exhausted.
        INSERT OR IGNORE against idx_route_progression_pending_actions_abandon_unique -
        same defense-in-depth reasoning as queue_route_progression_leg_recovery."""
        async with self.connect() as db:
            await db.execute(
                """INSERT OR IGNORE INTO route_progression_pending_actions (thread_id, action_kind, reason)
                   VALUES (?, 'abandon', ?)""",
                (thread_id, reason),
            )
            await db.commit()

    async def get_pending_route_progression_actions(self) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM route_progression_pending_actions ORDER BY id")
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def delete_route_progression_pending_action(self, action_id: int) -> None:
        async with self.connect() as db:
            await db.execute("DELETE FROM route_progression_pending_actions WHERE id = ?", (action_id,))
            await db.commit()

    async def mark_route_progression_pending_action_attempted(self, action_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                """UPDATE route_progression_pending_actions
                   SET attempts = attempts + 1, last_attempt_at = datetime('now') WHERE id = ?""",
                (action_id,),
            )
            await db.commit()

    async def get_route_progression_track_record(
        self, pairs: list[tuple[int, int, str]]
    ) -> dict[tuple[int, int, str], tuple[int, int]]:
        """(matched_count, total_reported_count) per (id_commodity, id_terminal, side) -
        the real-world track record behind route_confidence.py's track_record_modifier.
        Bulk-fetches by the id sets involved, then filters to the exact requested pairs in
        Python, matching get_terminal_market_observations_by_ids' established shape."""
        id_commodities = {pair[0] for pair in pairs}
        id_terminals = {pair[1] for pair in pairs}
        if not id_commodities or not id_terminals:
            return {}
        wanted = set(pairs)
        placeholders_c = ",".join("?" for _ in id_commodities)
        placeholders_t = ",".join("?" for _ in id_terminals)
        async with self.connect() as db:
            cursor = await db.execute(
                f"""SELECT id_commodity, id_terminal, side, outcome FROM route_progression_legs
                    WHERE outcome IS NOT NULL
                      AND id_commodity IN ({placeholders_c}) AND id_terminal IN ({placeholders_t})""",
                (*id_commodities, *id_terminals),
            )
            rows = await cursor.fetchall()
        counts: dict[tuple[int, int, str], list[int]] = {}
        for row in rows:
            key = (row["id_commodity"], row["id_terminal"], row["side"])
            if key not in wanted:
                continue
            bucket = counts.setdefault(key, [0, 0])
            bucket[1] += 1
            if row["outcome"] == "matched":
                bucket[0] += 1
        return {key: (matched, total) for key, (matched, total) in counts.items()}

    async def record_terminal_data_health_snapshot(self, rows: list[dict[str, Any]]) -> tuple[int, int]:
        normalized = []
        for row in rows:
            id_terminal = self._integer(row.get("id_terminal"))
            data_type = row.get("type")
            terminal_name = row.get("terminal_name")
            if id_terminal is None or not data_type or not terminal_name:
                continue
            normalized.append(
                (
                    id_terminal, str(data_type), str(terminal_name), self._integer(row.get("prices_total")),
                    self._integer(row.get("prices_updated")), self._integer(row.get("prices_updated_percentage")),
                    self._integer(row.get("last_update_days_limit")),
                    self._number(row.get("last_update_days")),
                    self._integer(row.get("last_update_days_percentage")),
                    self._flag(row.get("has_recent_reports")),
                )
            )
        if not normalized:
            return (0, 0)
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT id_terminal, data_type, terminal_name, prices_total, prices_updated,
                          prices_updated_percentage, last_update_days_limit, last_update_days,
                          last_update_days_percentage, has_recent_reports
                   FROM terminal_data_health_state"""
            )
            existing = {(row["id_terminal"], row["data_type"]): tuple(row)[2:] for row in await cursor.fetchall()}
            changed = [row for row in normalized if existing.get((row[0], row[1])) != row[2:]]
            await db.executemany(
                """INSERT INTO terminal_data_health_state
                   (id_terminal, data_type, terminal_name, prices_total, prices_updated,
                    prices_updated_percentage, last_update_days_limit, last_update_days,
                    last_update_days_percentage, has_recent_reports, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(id_terminal, data_type) DO UPDATE SET
                       terminal_name=excluded.terminal_name, prices_total=excluded.prices_total,
                       prices_updated=excluded.prices_updated,
                       prices_updated_percentage=excluded.prices_updated_percentage,
                       last_update_days_limit=excluded.last_update_days_limit,
                       last_update_days=excluded.last_update_days,
                       last_update_days_percentage=excluded.last_update_days_percentage,
                       has_recent_reports=excluded.has_recent_reports, last_seen=datetime('now')""",
                normalized,
            )
            if changed:
                await db.executemany(
                    """INSERT INTO terminal_data_health_observations
                       (id_terminal, data_type, terminal_name, prices_total, prices_updated,
                        prices_updated_percentage, last_update_days_limit, last_update_days,
                        last_update_days_percentage, has_recent_reports)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    changed,
                )
            await db.commit()
        return (len(changed), len(normalized))

    async def get_terminal_data_health_by_ids(
        self, terminal_ids: list[int], data_type: str = "commodity"
    ) -> dict[int, dict[str, Any]]:
        """Return current data-monitor rows keyed by stable UEX terminal id."""
        ids = sorted({
            parsed for value in terminal_ids
            if (parsed := self._integer(value)) is not None and parsed > 0
        })
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        async with self.connect() as db:
            cursor = await db.execute(
                f"""SELECT * FROM terminal_data_health_state
                    WHERE data_type = ? AND id_terminal IN ({placeholders})""",
                [data_type, *ids],
            )
            rows = await cursor.fetchall()
            return {int(row["id_terminal"]): dict(row) for row in rows}

    async def get_route_market_signals_by_ids(
        self, commodity_terminal_ids: list[tuple[int, int]]
    ) -> dict[tuple[int, int], dict[str, Any]]:
        """Return confidence signals keyed by stable commodity and terminal ids."""
        keys: set[tuple[int, int]] = set()
        for commodity_id, terminal_id in commodity_terminal_ids:
            parsed_commodity = self._integer(commodity_id)
            parsed_terminal = self._integer(terminal_id)
            if (
                parsed_commodity is not None and parsed_commodity > 0
                and parsed_terminal is not None and parsed_terminal > 0
            ):
                keys.add((parsed_commodity, parsed_terminal))
        if not keys:
            return {}
        commodity_ids = sorted({key[0] for key in keys})
        terminal_ids = sorted({key[1] for key in keys})
        commodity_marks = ",".join("?" for _ in commodity_ids)
        terminal_marks = ",".join("?" for _ in terminal_ids)
        async with self.connect() as db:
            cursor = await db.execute(
                f"""SELECT * FROM terminal_market_state
                    WHERE id_commodity IN ({commodity_marks})
                      AND id_terminal IN ({terminal_marks})""",
                [*commodity_ids, *terminal_ids],
            )
            rows = await cursor.fetchall()
            return {
                (int(row["id_commodity"]), int(row["id_terminal"])): dict(row)
                for row in rows
                if (int(row["id_commodity"]), int(row["id_terminal"])) in keys
            }

    async def get_terminal_market_observations_by_ids(
        self, commodity_terminal_ids: list[tuple[int, int]]
    ) -> dict[tuple[int, int], list[dict[str, Any]]]:
        """Bulk counterpart to get_terminal_market_history's single-pair, name-based
        observation lookup - for route commands that already have stable ids and need
        change-only history for many (commodity, terminal) pairs at once (the inferred-
        trend evidence-level fallback used when a route has no live stock/demand figure).
        Same id-validation/bulk-then-filter shape as get_route_market_signals_by_ids."""
        keys: set[tuple[int, int]] = set()
        for commodity_id, terminal_id in commodity_terminal_ids:
            parsed_commodity = self._integer(commodity_id)
            parsed_terminal = self._integer(terminal_id)
            if (
                parsed_commodity is not None and parsed_commodity > 0
                and parsed_terminal is not None and parsed_terminal > 0
            ):
                keys.add((parsed_commodity, parsed_terminal))
        if not keys:
            return {}
        commodity_ids = sorted({key[0] for key in keys})
        terminal_ids = sorted({key[1] for key in keys})
        commodity_marks = ",".join("?" for _ in commodity_ids)
        terminal_marks = ",".join("?" for _ in terminal_ids)
        async with self.connect() as db:
            cursor = await db.execute(
                f"""SELECT * FROM terminal_market_observations
                    WHERE id_commodity IN ({commodity_marks})
                      AND id_terminal IN ({terminal_marks})
                    ORDER BY observed_at""",
                [*commodity_ids, *terminal_ids],
            )
            rows = await cursor.fetchall()
            grouped: dict[tuple[int, int], list[dict[str, Any]]] = {}
            for row in rows:
                key = (int(row["id_commodity"]), int(row["id_terminal"]))
                if key in keys:
                    grouped.setdefault(key, []).append(dict(row))
            return grouped

    async def get_mixed_route_market_rows(self) -> list[dict[str, Any]]:
        """Current market snapshot enriched with terminal and commodity warning metadata.

        scu_buy/scu_sell read as 0 for any side currently suppressed (see
        suppress_terminal_market_side) - the allocator this feeds (allocate_pair_cargo)
        already treats zero stock/demand as "skip this side," the exact same behavior a
        genuinely empty terminal produces, so no separate suppression-aware code is
        needed anywhere downstream. The real, unsuppressed values are still readable via
        buy_suppressed_until/sell_suppressed_until and the row's own real scu figures are
        never overwritten in storage - only this read is masked.
        """
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT m.id_commodity, m.id_terminal, m.commodity_name, m.terminal_name,
                          m.price_buy, m.price_sell,
                          CASE WHEN m.buy_suppressed_until IS NOT NULL AND m.buy_suppressed_until > ?
                               THEN 0 ELSE m.scu_buy END AS scu_buy,
                          CASE WHEN m.sell_suppressed_until IS NOT NULL AND m.sell_suppressed_until > ?
                               THEN 0 ELSE m.scu_sell END AS scu_sell,
                          m.status_buy, m.status_sell, m.quality, m.volatility_buy, m.volatility_sell,
                          m.buy_report_count, m.sell_report_count, m.last_seen, m.source,
                          m.buy_suppressed_until, m.sell_suppressed_until,
                          t.terminal_type, t.id_space_station, t.space_station_name,
                          t.id_outpost, t.outpost_name, t.id_city,
                          t.star_system_name, t.planet_name, t.moon_name,
                          t.city_name, t.max_container_size, t.has_loading_dock,
                          t.has_freight_elevator, t.is_cargo_center, t.is_refuel,
                          t.is_repair, t.is_player_owned, t.is_auto_load,
                          c.is_illegal, c.is_volatile_qt, c.is_volatile_time,
                          c.is_explosive, c.is_buggy
                   FROM terminal_market_state AS m
                   LEFT JOIN terminal_reference AS t ON t.id_terminal = m.id_terminal
                   LEFT JOIN commodity_reference AS c ON c.id_commodity = m.id_commodity""",
                (now, now),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def get_terminal_references_by_ids(
        self, terminal_ids: list[int]
    ) -> dict[int, dict[str, Any]]:
        """Return collected terminal metadata keyed by stable UEX terminal id."""
        ids = sorted({
            parsed for value in terminal_ids
            if (parsed := self._integer(value)) is not None and parsed > 0
        })
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        async with self.connect() as db:
            cursor = await db.execute(
                f"SELECT * FROM terminal_reference WHERE id_terminal IN ({placeholders})",
                ids,
            )
            rows = await cursor.fetchall()
            return {int(row["id_terminal"]): dict(row) for row in rows}

    async def get_commodity_references(self, commodity_ids: list[int]) -> dict[int, dict[str, Any]]:
        """Return collected operational flags for the requested commodities."""
        ids = sorted(set(commodity_ids))
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        async with self.connect() as db:
            cursor = await db.execute(
                f"SELECT * FROM commodity_reference WHERE id_commodity IN ({placeholders})",
                ids,
            )
            rows = await cursor.fetchall()
            return {row["id_commodity"]: dict(row) for row in rows}

    async def get_terminal_market_history(
        self, commodity_name: str, terminal_name: str
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """Return current state plus change-only history for one commodity/terminal pair."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT * FROM terminal_market_state
                   WHERE lower(commodity_name) = lower(?) AND lower(terminal_name) = lower(?)""",
                (commodity_name.strip(), terminal_name.strip()),
            )
            state_row = await cursor.fetchone()
            if not state_row:
                return None, []
            cursor = await db.execute(
                """SELECT * FROM terminal_market_observations
                   WHERE id_commodity = ? AND id_terminal = ? ORDER BY observed_at""",
                (state_row["id_commodity"], state_row["id_terminal"]),
            )
            observations = await cursor.fetchall()
            return dict(state_row), [dict(row) for row in observations]

    async def search_terminals_by_name(self, query: str, limit: int = 25) -> list[dict[str, Any]]:
        """Suggest terminals by name substring for autocomplete - the local 24h-cached
        terminal_reference table, not a live UEX call."""
        stripped = query.strip()
        if not stripped:
            return []
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT id_terminal, terminal_name FROM terminal_reference
                   WHERE lower(terminal_name) LIKE lower(?)
                   ORDER BY terminal_name LIMIT ?""",
                (f"%{stripped}%", limit),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def resolve_terminal_id_by_name(self, name: str) -> tuple[int, str] | None:
        """Exact (case-insensitive) match first; falls back to a substring match only if
        it resolves to exactly one terminal - same tiered/gated pattern as
        find_item_id_by_name (bot/uex/marketplace.py), never guessing between candidates."""
        stripped = name.strip()
        if not stripped:
            return None
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT id_terminal, terminal_name FROM terminal_reference WHERE lower(terminal_name) = lower(?)",
                (stripped,),
            )
            exact = await cursor.fetchall()
            if len(exact) == 1:
                return exact[0]["id_terminal"], exact[0]["terminal_name"]
            if len(exact) > 1:
                return None
            cursor = await db.execute(
                "SELECT id_terminal, terminal_name FROM terminal_reference WHERE lower(terminal_name) LIKE lower(?)",
                (f"%{stripped}%",),
            )
            candidates = await cursor.fetchall()
            if len(candidates) == 1:
                return candidates[0]["id_terminal"], candidates[0]["terminal_name"]
        return None

    async def get_terminal_star_system(self, id_terminal: int) -> str | None:
        """The star system a terminal belongs to, from the cached terminal_reference table.
        Used by /ingame-item-finder as a same-system fallback signal when a live
        /terminals_distances lookup returns no usable distance for a specific pair - a real,
        observed UEX data gap for some pairs (not just a network hiccup): e.g. Admin -
        Seraphim -> Skutters - GrimHEX, both in Crusader orbit and effectively neighbors,
        returns a bare `false`. Without this, that neighbor sorts dead last behind every
        successfully-measured but genuinely cross-system option and can fall off the
        display entirely on a widely-stocked item."""
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT star_system_name FROM terminal_reference WHERE id_terminal = ?", (id_terminal,)
            )
            row = await cursor.fetchone()
            return row["star_system_name"] if row else None

    async def find_terminal_market_names(self, commodity_name: str, query: str, limit: int = 10) -> list[str]:
        """Suggest known terminal names when an exact /terminal-history lookup misses."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT terminal_name FROM terminal_market_state
                   WHERE lower(commodity_name) = lower(?) AND lower(terminal_name) LIKE lower(?)
                   ORDER BY terminal_name LIMIT ?""",
                (commodity_name.strip(), f"%{query.strip()}%", limit),
            )
            return [row["terminal_name"] for row in await cursor.fetchall()]

    async def record_fuel_price_snapshot(self, rows: list[dict[str, Any]]) -> tuple[int, int]:
        normalized = []
        for row in rows:
            id_commodity = self._integer(row.get("id_commodity"))
            id_terminal = self._integer(row.get("id_terminal"))
            commodity_name = row.get("commodity_name")
            terminal_name = row.get("terminal_name")
            if id_commodity is None or id_terminal is None or not commodity_name or not terminal_name:
                continue
            normalized.append(
                (id_commodity, id_terminal, str(commodity_name), str(terminal_name),
                 self._number(row.get("price_buy")), self._number(row.get("price_sell")))
            )
        if not normalized:
            return (0, 0)
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT id_commodity, id_terminal, commodity_name, terminal_name, price_buy, price_sell FROM fuel_price_state"
            )
            existing = {(row["id_commodity"], row["id_terminal"]): tuple(row)[2:] for row in await cursor.fetchall()}
            changed = [row for row in normalized if existing.get((row[0], row[1])) != row[2:]]
            await db.executemany(
                """INSERT INTO fuel_price_state
                   (id_commodity, id_terminal, commodity_name, terminal_name, price_buy, price_sell, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(id_commodity, id_terminal) DO UPDATE SET
                       commodity_name=excluded.commodity_name, terminal_name=excluded.terminal_name,
                       price_buy=excluded.price_buy, price_sell=excluded.price_sell, last_seen=datetime('now')""",
                normalized,
            )
            if changed:
                await db.executemany(
                    """INSERT INTO fuel_price_observations
                       (id_commodity, id_terminal, commodity_name, terminal_name, price_buy, price_sell)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    changed,
                )
            await db.commit()
        return (len(changed), len(normalized))

    async def upsert_terminal_reference(self, rows: list[dict[str, Any]]) -> int:
        params = []
        for row in rows:
            id_terminal = self._integer(row.get("id"))
            name = row.get("name") or row.get("terminal_name")
            if id_terminal is None or not name:
                continue
            params.append(
                (id_terminal, str(name), row.get("type"), self._integer(row.get("id_space_station")),
                 row.get("space_station_name"), self._integer(row.get("id_outpost")), row.get("outpost_name"),
                 self._integer(row.get("id_city")), row.get("star_system_name"), row.get("planet_name"),
                 row.get("moon_name"), row.get("city_name"), self._integer(row.get("max_container_size")),
                 self._flag(row.get("has_loading_dock")), self._flag(row.get("is_auto_load")),
                 self._flag(row.get("has_freight_elevator")),
                 self._flag(row.get("is_cargo_center")), self._flag(row.get("is_refuel")), self._flag(row.get("is_repair")),
                 self._flag(row.get("is_player_owned")))
            )
        if not params:
            return 0
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO terminal_reference
                   (id_terminal, terminal_name, terminal_type, id_space_station, space_station_name,
                    id_outpost, outpost_name, id_city, star_system_name, planet_name, moon_name, city_name,
                    max_container_size, has_loading_dock, is_auto_load, has_freight_elevator, is_cargo_center, is_refuel,
                    is_repair, is_player_owned, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(id_terminal) DO UPDATE SET
                       terminal_name=excluded.terminal_name, terminal_type=excluded.terminal_type,
                       id_space_station=excluded.id_space_station, space_station_name=excluded.space_station_name,
                       id_outpost=excluded.id_outpost, outpost_name=excluded.outpost_name, id_city=excluded.id_city,
                       star_system_name=excluded.star_system_name, planet_name=excluded.planet_name,
                       moon_name=excluded.moon_name, city_name=excluded.city_name,
                       max_container_size=excluded.max_container_size,
                       has_loading_dock=excluded.has_loading_dock,
                       is_auto_load=excluded.is_auto_load,
                       has_freight_elevator=excluded.has_freight_elevator,
                       is_cargo_center=excluded.is_cargo_center, is_refuel=excluded.is_refuel,
                       is_repair=excluded.is_repair, is_player_owned=excluded.is_player_owned,
                       last_seen=datetime('now')""",
                params,
            )
            await db.commit()
        return len(params)

    async def upsert_commodity_reference(self, rows: list[dict[str, Any]]) -> int:
        params = []
        for row in rows:
            id_commodity = self._integer(row.get("id"))
            name = row.get("name")
            if id_commodity is None or not name:
                continue
            params.append(
                (id_commodity, str(name), self._flag(row.get("is_illegal")), self._flag(row.get("is_volatile_qt")),
                 self._flag(row.get("is_volatile_time")), self._flag(row.get("is_explosive")),
                 self._flag(row.get("is_buggy")), self._flag(row.get("is_raw")), self._flag(row.get("is_refined")),
                 self._flag(row.get("is_mineral")), self._flag(row.get("is_harvestable"))))
        if not params:
            return 0
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO commodity_reference
                   (id_commodity, commodity_name, is_illegal, is_volatile_qt, is_volatile_time, is_explosive,
                    is_buggy, is_raw, is_refined, is_mineral, is_harvestable, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(id_commodity) DO UPDATE SET
                       commodity_name=excluded.commodity_name, is_illegal=excluded.is_illegal,
                       is_volatile_qt=excluded.is_volatile_qt, is_volatile_time=excluded.is_volatile_time,
                       is_explosive=excluded.is_explosive, is_buggy=excluded.is_buggy,
                       is_raw=excluded.is_raw, is_refined=excluded.is_refined,
                       is_mineral=excluded.is_mineral, is_harvestable=excluded.is_harvestable,
                       last_seen=datetime('now')""",
                params,
            )
            await db.commit()
        return len(params)

    async def record_refinery_yield_snapshot(self, rows: list[dict[str, Any]]) -> int:
        params = []
        for row in rows:
            id_commodity = self._integer(row.get("id_commodity"))
            id_terminal = self._integer(row.get("id_terminal"))
            name, terminal = row.get("commodity_name"), row.get("terminal_name")
            if id_commodity is None or id_terminal is None or not name or not terminal:
                continue
            star_system = row.get("star_system_name")
            params.append(
                (id_commodity, id_terminal, str(name), str(terminal),
                 str(star_system) if star_system else None, self._integer(row.get("value")),
                 self._integer(row.get("value_week")), self._integer(row.get("value_month")),
                 self._integer(row.get("date_added")), self._integer(row.get("date_modified")))
            )
        if not params:
            return 0
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO refinery_yield_observations
                   (id_commodity, id_terminal, recorded_day, commodity_name, terminal_name,
                    star_system_name, yield_bonus, yield_bonus_week, yield_bonus_month,
                    date_added, date_modified)
                   VALUES (?, ?, date('now'), ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id_commodity, id_terminal, recorded_day) DO UPDATE SET
                       commodity_name=excluded.commodity_name, terminal_name=excluded.terminal_name,
                       star_system_name=excluded.star_system_name,
                       yield_bonus=excluded.yield_bonus, yield_bonus_week=excluded.yield_bonus_week,
                       yield_bonus_month=excluded.yield_bonus_month,
                       date_added=excluded.date_added, date_modified=excluded.date_modified""",
                params,
            )
            await db.commit()
        return len(params)

    async def record_refinery_yield_fetch(self, response_count: int) -> None:
        """Logs one /refineries_yields fetch's raw response row count - see
        refinery_yield_fetch_log's own schema comment for why this is worth keeping a
        history of, not just a transient warning at the moment a fetch happens to hit the
        documented 500-row cap."""
        async with self.connect() as db:
            await db.execute(
                "INSERT INTO refinery_yield_fetch_log (response_count) VALUES (?)",
                (response_count,),
            )
            await db.commit()

    async def get_latest_refinery_yields_for_commodity(self, id_commodity: int) -> list[dict[str, Any]]:
        """The most recently recorded day's refinery-yield-bonus rows for one raw commodity,
        across every terminal that's been reported - used by /refinery-advisor to rank
        terminals. Empty if this commodity has never appeared in a /refineries_yields
        snapshot (record_refinery_yield_snapshot, run by intelligence.py's reference
        refresh)."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT * FROM refinery_yield_observations
                   WHERE id_commodity = ? AND recorded_day = (
                       SELECT MAX(recorded_day) FROM refinery_yield_observations WHERE id_commodity = ?
                   )
                   ORDER BY yield_bonus DESC""",
                (id_commodity, id_commodity),
            )
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    # -- price alerts ---------------------------------------------------

    async def add_price_alert(
        self,
        *,
        guild_id: int | None,
        channel_id: int,
        user_id: int,
        commodity_name: str,
        direction: str,
        target_price: float,
        scope: str = "personal",
    ) -> int:
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO price_alerts
                   (guild_id, channel_id, user_id, commodity_name, direction, target_price, scope)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (guild_id, channel_id, user_id, commodity_name, direction, target_price, scope),
            )
            await db.commit()
            return cursor.lastrowid

    async def list_active_alerts(self) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM price_alerts WHERE active = 1")
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def list_user_alerts(self, user_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM price_alerts WHERE user_id = ? AND active = 1", (user_id,)
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def deactivate_alert(self, alert_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                "UPDATE price_alerts SET active = 0, triggered_at = datetime('now') WHERE id = ?",
                (alert_id,),
            )
            await db.commit()

    async def remove_alert(self, alert_id: int, user_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "DELETE FROM price_alerts WHERE id = ? AND user_id = ?", (alert_id, user_id)
            )
            await db.commit()
            return cursor.rowcount > 0

    # -- trade log --------------------------------------------------------

    async def log_trade(
        self,
        *,
        user_id: int,
        commodity_name: str,
        operation: str,
        terminal_name: str | None = None,
        quantity_scu: float | None = None,
        unit_price: float | None = None,
        note: str | None = None,
    ) -> int:
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO trade_log
                   (user_id, commodity_name, terminal_name, quantity_scu, unit_price, operation, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, commodity_name, terminal_name, quantity_scu, unit_price, operation, note),
            )
            await db.commit()
            return cursor.lastrowid

    async def delete_trade_log_entry(self, user_id: int, entry_id: int) -> bool:
        """Removes one of the user's own logged trades (the /trade-log menu, audit UX-16).
        Keyed on user_id as well as id, so an id alone can't remove someone else's entry."""
        async with self.connect() as db:
            cursor = await db.execute("DELETE FROM trade_log WHERE id = ? AND user_id = ?", (entry_id, user_id))
            await db.commit()
            return cursor.rowcount > 0

    async def get_trade_log(self, user_id: int, limit: int = 20) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM trade_log WHERE user_id = ? ORDER BY logged_at DESC LIMIT ?",
                (user_id, limit),
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    # -- per-user UEX credentials ------------------------------------------
    # Each Discord user can link their own UEX secret_key so /uex-trades (and any
    # future user-scoped endpoint) reads *their* account, not a single shared one.
    # Keys are encrypted at rest with the Fernet key in data/credentials.key.

    async def set_user_secret_key(self, user_id: int, secret_key: str) -> None:
        encrypted = self._fernet.encrypt(secret_key.encode()).decode()
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO user_credentials (user_id, encrypted_secret_key, linked_at)
                   VALUES (?, ?, datetime('now'))
                   ON CONFLICT(user_id) DO UPDATE SET
                       encrypted_secret_key = excluded.encrypted_secret_key,
                       linked_at = datetime('now')""",
                (user_id, encrypted),
            )
            await db.commit()

    async def get_user_secret_key(self, user_id: int) -> str | None:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT encrypted_secret_key FROM user_credentials WHERE user_id = ?",
                (user_id,),
            )
            row = await cursor.fetchone()
            if not row:
                return None
            try:
                return self._fernet.decrypt(row["encrypted_secret_key"].encode()).decode()
            except InvalidToken:
                # Key file changed/lost since this was stored; treat as unlinked.
                return None

    async def has_linked_uex_account(self, user_id: int) -> bool:
        return await self.get_user_secret_key(user_id) is not None

    async def remove_user_secret_key(self, user_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "DELETE FROM user_credentials WHERE user_id = ?", (user_id,)
            )
            await db.commit()
            return cursor.rowcount > 0

    # -- per-user default ship (for cargo/SCU math on /best-route) ------------
    # Just the ship name is stored - it's re-resolved against UEX's /vehicles list
    # (cached client-side) at use time, so a ship rename on UEX's end doesn't leave
    # a stale id pointing at the wrong thing.

    async def set_default_ship(self, user_id: int, ship_name: str) -> None:
        """Thin wrapper over set_trading_preferences - ship_name now lives in
        user_trading_preferences alongside the other route-shaping preferences, not its own
        table (user_ship_preference predates this and is now migration-source-only, see
        _migrate_ship_preference_into_trading_preferences)."""
        await self.set_trading_preferences(user_id, ship_name=ship_name)

    async def get_default_ship(self, user_id: int) -> str | None:
        prefs = await self.get_trading_preferences(user_id)
        return prefs["ship_name"]

    async def clear_default_ship(self, user_id: int) -> bool:
        """Only clears the ship, not the other 5 trading preferences - distinct from
        clear_trading_preferences, which resets the whole row including the ship."""
        current = await self.get_trading_preferences(user_id)
        if current["ship_name"] is None:
            return False
        await self.set_trading_preferences(user_id, ship_name=None)
        return True

    # -- saved trading preferences (route-filter defaults + default ship) ----

    async def get_trading_preferences(self, user_id: int) -> dict[str, Any]:
        """Always returns all 6 fields, defaulted, so callers never null-check a missing row.
        Selects only those columns: the retired risk_tolerance column is never read (entry 114)."""
        async with self.connect() as db:
            cursor = await db.execute(
                f"SELECT {', '.join(DEFAULT_TRADING_PREFERENCES)} FROM user_trading_preferences WHERE user_id = ?",
                (user_id,),
            )
            row = await cursor.fetchone()
        if row is None:
            return dict(DEFAULT_TRADING_PREFERENCES)
        return {
            "space_only": bool(row["space_only"]),
            "capital_ship_access": bool(row["capital_ship_access"]),
            "auto_load_only": bool(row["auto_load_only"]),
            "preferred_system": row["preferred_system"],
            "ship_name": row["ship_name"],
            "budget": row["budget"],
        }

    # Column -> coercion applied before storage, for the fields set_trading_preferences
    # actually persists (used by both the INSERT-defaults fallback and any provided value).
    _TRADING_PREFERENCE_BOOL_COLUMNS = ("space_only", "capital_ship_access", "auto_load_only")

    async def set_trading_preferences(
        self,
        user_id: int,
        *,
        space_only: bool | object = UNSET,
        capital_ship_access: bool | object = UNSET,
        auto_load_only: bool | object = UNSET,
        preferred_system: str | None | object = UNSET,
        ship_name: str | None | object = UNSET,
        budget: float | None | object = UNSET,
    ) -> dict[str, Any]:
        """Partial update: a field left at UNSET (the default) keeps its current value -
        only fields the caller explicitly passes are changed, so a single-option
        /set-trading-preferences call never resets the other 5. The retired risk_tolerance
        column (entry 114) is never named, so a new row leaves it NULL and an old row's
        value is left alone, unread.

        Built as ONE atomic INSERT ... ON CONFLICT DO UPDATE whose DO UPDATE SET clause
        names ONLY the columns the caller actually passed - not a Python-side
        read-then-merge-then-write. A follow-up review found the earlier read-modify-write
        version was a real lost-update race: two concurrent calls (e.g. one setting
        space_only, the other auto_load_only) could both read the same pre-change row,
        each apply their own field on top of that same stale copy, and whichever wrote
        last would silently discard the other's change - reproduced with a synchronized
        interleaving that lost auto_load_only entirely. Naming only the touched columns in
        DO UPDATE SET means two concurrent calls touching different fields can never
        clobber each other, regardless of interleaving - each writes only what it means to
        change. UNSET fields still need a value for the INSERT branch (a brand-new row has
        no prior state to fall back on); DEFAULT_TRADING_PREFERENCES supplies that, but
        they're never named in DO UPDATE SET, so an existing row's value for an untouched
        field is left completely alone.
        """
        provided: dict[str, Any] = {}
        for column, value in (
            ("space_only", space_only),
            ("capital_ship_access", capital_ship_access),
            ("auto_load_only", auto_load_only),
            ("preferred_system", preferred_system),
            ("ship_name", ship_name),
            ("budget", budget),
        ):
            if value is not UNSET:
                provided[column] = value
        if not provided:
            return await self.get_trading_preferences(user_id)

        def _coerce(column: str, value: Any) -> Any:
            return int(value) if column in self._TRADING_PREFERENCE_BOOL_COLUMNS else value

        all_columns = list(DEFAULT_TRADING_PREFERENCES.keys())
        insert_values = [
            _coerce(column, provided.get(column, DEFAULT_TRADING_PREFERENCES[column]))
            for column in all_columns
        ]
        set_clause = ", ".join(f"{column} = excluded.{column}" for column in provided)
        async with self.connect() as db:
            await db.execute(
                f"""INSERT INTO user_trading_preferences
                    (user_id, {", ".join(all_columns)}, updated_at)
                    VALUES (?, {", ".join("?" for _ in all_columns)}, datetime('now'))
                    ON CONFLICT(user_id) DO UPDATE SET
                        {set_clause}, updated_at = excluded.updated_at""",
                (user_id, *insert_values),
            )
            await db.commit()
        return await self.get_trading_preferences(user_id)

    async def clear_trading_preferences(self, user_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "DELETE FROM user_trading_preferences WHERE user_id = ?", (user_id,)
            )
            await db.commit()
            return cursor.rowcount > 0

    async def list_linked_user_ids(self) -> list[int]:
        """All Discord user ids with a linked UEX account - used by /leaderboard to know
        who to pull verified /user_trades for."""
        async with self.connect() as db:
            cursor = await db.execute("SELECT user_id FROM user_credentials")
            rows = await cursor.fetchall()
            return [row["user_id"] for row in rows]

    # -- marketplace listing alerts -----------------------------------------
    # Unlike price_alerts (one-shot: fire once, deactivate), these are persistent watches -
    # new matching listings keep appearing over time, so each alert stays active and instead
    # dedups per listing id (marketplace_alert_seen_listings) so the same listing never
    # notifies twice.

    async def add_marketplace_alert(
        self,
        *,
        user_id: int,
        keyword: str,
        operation: str,
        target_price: float | None = None,
        min_quality: float | None = None,
        max_quality: float | None = None,
        scope: str = "personal",
        guild_id: int | None = None,
        channel_id: int | None = None,
    ) -> int:
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO marketplace_alerts
                   (user_id, keyword, operation, target_price, min_quality, max_quality, scope, guild_id, channel_id,
                    baseline_done)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
                (user_id, keyword, operation, target_price, min_quality, max_quality, scope, guild_id, channel_id),
            )
            await db.commit()
            return cursor.lastrowid

    async def list_active_marketplace_alerts(self) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM marketplace_alerts WHERE active = 1")
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def list_user_marketplace_alerts(self, user_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM marketplace_alerts WHERE user_id = ? AND active = 1", (user_id,)
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def remove_marketplace_alert(self, alert_id: int, user_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "DELETE FROM marketplace_alerts WHERE id = ? AND user_id = ?", (alert_id, user_id)
            )
            await db.execute(
                "DELETE FROM marketplace_alert_seen_listings WHERE alert_id = ?", (alert_id,)
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_seen_marketplace_listing_ids(self, alert_id: int) -> set[int]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT listing_id FROM marketplace_alert_seen_listings WHERE alert_id = ?", (alert_id,)
            )
            rows = await cursor.fetchall()
            return {row["listing_id"] for row in rows}

    async def mark_marketplace_alert_baseline(self, alert_id: int, listing_ids: list[int]) -> None:
        """A new alert's first look: every listing already up is seen, so only listings posted
        after it notify (audit UX-2). One transaction, so a crash can't leave it half-done."""
        async with self.connect() as db:
            await db.executemany(
                "INSERT OR IGNORE INTO marketplace_alert_seen_listings (alert_id, listing_id) VALUES (?, ?)",
                [(alert_id, listing_id) for listing_id in listing_ids],
            )
            await db.execute("UPDATE marketplace_alerts SET baseline_done = 1 WHERE id = ?", (alert_id,))
            await db.commit()

    async def mark_marketplace_listing_seen(self, alert_id: int, listing_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT OR IGNORE INTO marketplace_alert_seen_listings (alert_id, listing_id)
                   VALUES (?, ?)""",
                (alert_id, listing_id),
            )
            await db.commit()

    # -- opt-in negotiation-message DM alerts --------------------------------

    async def set_negotiation_alerts_enabled(self, user_id: int, enabled: bool) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO negotiation_alert_settings (user_id, enabled, updated_at)
                   VALUES (?, ?, datetime('now'))
                   ON CONFLICT(user_id) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at""",
                (user_id, 1 if enabled else 0),
            )
            await db.commit()

    async def list_negotiation_alert_user_ids(self) -> list[int]:
        async with self.connect() as db:
            cursor = await db.execute("SELECT user_id FROM negotiation_alert_settings WHERE enabled = 1")
            rows = await cursor.fetchall()
            return [int(row["user_id"]) for row in rows]

    async def get_negotiation_last_modified(self, user_id: int) -> dict[int, int]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT id_negotiation, last_date_modified FROM negotiation_last_seen WHERE user_id = ?",
                (user_id,),
            )
            rows = await cursor.fetchall()
            return {int(row["id_negotiation"]): int(row["last_date_modified"]) for row in rows}

    async def set_negotiation_last_modified(self, user_id: int, id_negotiation: int, date_modified: int) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO negotiation_last_seen (user_id, id_negotiation, last_date_modified)
                   VALUES (?, ?, ?)
                   ON CONFLICT(user_id, id_negotiation) DO UPDATE SET last_date_modified = excluded.last_date_modified""",
                (user_id, id_negotiation, date_modified),
            )
            await db.commit()

    async def is_negotiation_message_seen(self, user_id: int, message_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT 1 FROM negotiation_message_seen WHERE user_id = ? AND message_id = ?",
                (user_id, message_id),
            )
            return await cursor.fetchone() is not None

    async def mark_negotiation_message_seen(self, user_id: int, message_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                "INSERT OR IGNORE INTO negotiation_message_seen (user_id, message_id) VALUES (?, ?)",
                (user_id, message_id),
            )
            await db.commit()

    # -- per-guild daily digest config ---------------------------------------

    async def set_guild_digest_config(self, *, guild_id: int, channel_id: int, hour_utc: int) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO guild_digest_config (guild_id, channel_id, hour_utc, enabled, updated_at)
                   VALUES (?, ?, ?, 1, datetime('now'))
                   ON CONFLICT(guild_id) DO UPDATE SET
                       channel_id = excluded.channel_id,
                       hour_utc = excluded.hour_utc,
                       enabled = 1,
                       updated_at = datetime('now')""",
                (guild_id, channel_id, hour_utc),
            )
            await db.commit()

    async def disable_guild_digest(self, guild_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "UPDATE guild_digest_config SET enabled = 0, updated_at = datetime('now') WHERE guild_id = ? AND enabled = 1",
                (guild_id,),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_guild_digest_config(self, guild_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM guild_digest_config WHERE guild_id = ?", (guild_id,)
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def list_enabled_guild_digest_configs(self) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM guild_digest_config WHERE enabled = 1")
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def mark_guild_digest_posted(self, guild_id: int, date_str: str) -> None:
        async with self.connect() as db:
            await db.execute(
                "UPDATE guild_digest_config SET last_posted_date = ? WHERE guild_id = ?",
                (date_str, guild_id),
            )
            await db.commit()

    async def get_digest_data_freshness(self) -> dict[str, str | None]:
        """Latest successful timestamps for the collectors summarized by the daily digest."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT
                       (SELECT MAX(last_seen) FROM terminal_market_state) AS terminal_market,
                       (SELECT MAX(recorded_hour) FROM liquidity_score_snapshots) AS liquidity,
                       (SELECT MAX(last_seen) FROM marketplace_item_activity) AS marketplace"""
            )
            row = await cursor.fetchone()
            return dict(row) if row else {
                "terminal_market": None, "liquidity": None, "marketplace": None
            }

    async def get_terminal_market_shifts(self, hours: int = 24) -> list[dict[str, Any]]:
        """Supply and demand changes between each market's most recent observation and the
        best available baseline before it.

        Requiring 2+ observations strictly inside the window (the original approach) missed
        a long-stable market that then had exactly one recent change: with only one
        in-window row, there was nothing to diff against even though a real, large shift
        just happened. The fix compares the latest observation against a baseline chosen in
        priority order: (1) the most recent observation at or before the window start (a
        true "state ~`hours` ago" reference, however old it actually is), falling back to
        (2) the EARLIEST observation still inside the window, for a commodity/terminal only
        ever observed recently (nothing predates the window at all, e.g. newly tracked) -
        this fallback is what the original approach got right and a naive "require a
        pre-window baseline" rewrite would have broken.

        These two candidates need OPPOSITE orderings (most-recent-first for the pre-window
        baseline; earliest-first for the in-window fallback), so they're two separate
        ranked CTEs, not one shared ORDER BY - an earlier version tried to rank both cases
        in a single CTE ordered `... DESC` throughout, which is correct for the pre-window
        tier but silently picks the MOST recent in-window observation as the "fallback"
        instead of the earliest, understating (or reversing the sign of) the reported
        change for a newly tracked pair with 3+ in-window observations (confirmed: 100 @
        -3h, 600 @ -2h, 200 @ -1h(latest) reported -400 instead of the correct +100 against
        the true earliest baseline). The window boundary is treated consistently as
        belonging to the baseline side ("at or before") - `windowed` uses a strict `>` and
        the pre-window CTE uses `<=` - so a hypothetical observation landing exactly on the
        boundary is never double-counted as its own baseline. A pair with no observation
        earlier than its own latest one (a single ever-recorded data point) has no baseline
        candidate at all (both CTEs empty for it) and is correctly excluded, same as before.

        The chosen baseline's scu_buy and scu_sell are read from the SAME row, not
        independently COALESCEd column-by-column - an earlier version did
        `COALESCE(pwb.scu_buy, iwe.scu_buy)` and separately `COALESCE(pwb.scu_sell,
        iwe.scu_sell)`, which silently mixes two different observations' timestamps
        whenever the pre-window row exists but has just ONE of its two measurements NULL:
        confirmed with a 48h-old baseline (supply unknown, demand 500) plus in-window rows
        at -3h (600, 400) and -1h/latest (200, 300) - the old query reported previous
        supply 600 from three hours ago (borrowed from the in-window fallback) alongside
        previous demand 500 from 48 hours ago (correctly from the real baseline), presenting
        a single "since-baseline" comparison built from two different points in time. The
        `baseline` CTE below picks the row ONCE (`pwb` if it exists at all, else `iwe`) and
        takes both measurements from that one row - a genuinely NULL measurement on the
        chosen row stays NULL (not silently replaced by a different row's value).

        Both sides of each *_change get the same NULL-preserving treatment, not just the
        baseline side: an earlier version still wrapped the CURRENT (`latest`) measurement
        in `COALESCE(latest.scu_buy, 0)`, so a known baseline (e.g. 500) paired with a
        genuinely unknown current value (`latest.scu_buy IS NULL` - UEX simply didn't
        report it this cycle) computed `0 - 500 = -500`, inventing a complete-depletion
        shift `current_supply` itself reports as unknown, not zero. A real numeric zero
        (an actual observed depletion) is a perfectly valid change and is not the case being
        guarded against here - only a missing measurement is. Each *_change is NULL exactly
        when EITHER side is NULL, on both sides symmetrically. A NULL *_change is naturally
        excluded by intelligence_brief.py's `if r["supply_change"]` ranking filter, since
        None is falsy - no separate handling needed downstream.
        """
        async with self.connect() as db:
            cursor = await db.execute(
                """WITH windowed AS (
                       SELECT * FROM terminal_market_observations
                       WHERE observed_at > datetime('now', ?)
                   ), latest AS (
                       SELECT *, ROW_NUMBER() OVER (
                           PARTITION BY id_commodity, id_terminal ORDER BY observed_at DESC
                       ) AS rn
                       FROM windowed
                   ), pre_window_baseline AS (
                       SELECT *, ROW_NUMBER() OVER (
                           PARTITION BY id_commodity, id_terminal ORDER BY observed_at DESC
                       ) AS rn
                       FROM terminal_market_observations
                       WHERE observed_at <= datetime('now', ?)
                   ), in_window_earliest AS (
                       SELECT *, ROW_NUMBER() OVER (
                           PARTITION BY id_commodity, id_terminal ORDER BY observed_at ASC
                       ) AS rn
                       FROM windowed
                   ), baseline AS (
                       SELECT latest.id_commodity, latest.id_terminal,
                              CASE WHEN pwb.id_commodity IS NOT NULL THEN pwb.scu_buy ELSE iwe.scu_buy END AS scu_buy,
                              CASE WHEN pwb.id_commodity IS NOT NULL THEN pwb.scu_sell ELSE iwe.scu_sell END AS scu_sell
                       FROM latest
                       LEFT JOIN pre_window_baseline pwb
                         ON pwb.id_commodity = latest.id_commodity AND pwb.id_terminal = latest.id_terminal
                        AND pwb.rn = 1
                       LEFT JOIN in_window_earliest iwe
                         ON iwe.id_commodity = latest.id_commodity AND iwe.id_terminal = latest.id_terminal
                        AND iwe.rn = 1 AND iwe.observed_at < latest.observed_at
                       WHERE latest.rn = 1 AND (pwb.id_commodity IS NOT NULL OR iwe.id_commodity IS NOT NULL)
                   )
                   SELECT latest.commodity_name, latest.terminal_name,
                          baseline.scu_buy AS previous_supply, latest.scu_buy AS current_supply,
                          baseline.scu_sell AS previous_demand, latest.scu_sell AS current_demand,
                          CASE WHEN baseline.scu_buy IS NULL OR latest.scu_buy IS NULL THEN NULL
                               ELSE latest.scu_buy - baseline.scu_buy END AS supply_change,
                          CASE WHEN baseline.scu_sell IS NULL OR latest.scu_sell IS NULL THEN NULL
                               ELSE latest.scu_sell - baseline.scu_sell END AS demand_change
                   FROM latest
                   JOIN baseline
                     ON baseline.id_commodity = latest.id_commodity AND baseline.id_terminal = latest.id_terminal
                   WHERE latest.rn = 1""",
                (f"-{hours} hours", f"-{hours} hours"),
            )
            return [dict(row) for row in await cursor.fetchall()]

    # -- liquidity scores -------------------------------------------------------

    async def update_liquidity_scores(self, activity_rows: list[dict[str, Any]]) -> int:
        """Store liquidity scores from one already-fetched Marketplace trends snapshot.

        Fetching belongs to the Marketplace cog so the activity index and leaderboard use
        the same hourly UEX response instead of making a second API call.
        """
        if not activity_rows:
            return 0

        count = 0
        unknown = []
        async with self.connect() as db:
            for row in activity_rows:
                item_name = row.get("item_name")
                id_item = row.get("id_item")
                if not item_name or id_item is None:
                    continue
                if sell_count_unknown(row):
                    # Not rescored: its last real score and snapshots stand (sell_count_unknown).
                    unknown.append(item_name)
                    continue

                score = compute_liquidity_score(row)
                successful = int(float(row.get("negotiations_success") or 0))
                open_negotiations = int(float(row.get("negotiations_open") or 0))
                listings_count = int(float(row.get("listings_count") or 0))
                sell_listings = int(float(row.get("listings_count_sell") or 0))
                buy_listings = int(float(row.get("listings_count_buy") or 0))
                
                await db.execute(
                    """INSERT INTO liquidity_scores
                       (item_name, id_item, score, negotiations_success, negotiations_open, listings_count, listings_count_sell, listings_count_buy, last_updated)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                       ON CONFLICT(item_name) DO UPDATE SET
                           id_item = excluded.id_item,
                           score = excluded.score,
                           negotiations_success = excluded.negotiations_success,
                           negotiations_open = excluded.negotiations_open,
                           listings_count = excluded.listings_count,
                           listings_count_sell = excluded.listings_count_sell,
                           listings_count_buy = excluded.listings_count_buy,
                           last_updated = datetime('now')""",
                    (item_name, id_item, score, successful, open_negotiations, listings_count, sell_listings, buy_listings),
                )
                await db.execute(
                    """INSERT INTO liquidity_score_snapshots
                       (id_item, item_name, score, negotiations_success, negotiations_open, listings_count, listings_count_sell, listings_count_buy, recorded_hour)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%d %H:00:00', 'now'))
                       ON CONFLICT(id_item, recorded_hour) DO UPDATE SET
                           item_name = excluded.item_name,
                           score = excluded.score,
                           negotiations_success = excluded.negotiations_success,
                           negotiations_open = excluded.negotiations_open,
                           listings_count = excluded.listings_count,
                           listings_count_sell = excluded.listings_count_sell,
                           listings_count_buy = excluded.listings_count_buy""",
                    (id_item, item_name, score, successful, open_negotiations, listings_count, sell_listings, buy_listings),
                )
                count += 1
            await db.commit()
        if unknown:
            logger.info("Liquidity: no sell-listing count from UEX for %d item(s), kept their last score: %s",
                        len(unknown), ", ".join(sorted(unknown)[:20]))
        await self.prune_liquidity_snapshots()
        return count

    async def prune_liquidity_snapshots(self) -> int:
        """Drop liquidity snapshots older than LIQUIDITY_SNAPSHOT_RETENTION_DAYS. Hourly
        snapshots of ~500 items grew this table by ~12k rows a day with no end (445k rows
        after 37 days on the Pi), and nothing reads further back than 7 days. The full
        history still lives in the PC's archived deploy backups (scripts/sync_pi_backups.sh).

        Deleted in small batches, each its own transaction: the first run on the Pi's
        backlog removes ~278k rows, which as one DELETE held the write lock for 8s on a PC -
        several times that on the Pi, long enough for other writers to hit the 30s busy
        timeout. At most LIQUIDITY_PRUNE_MAX_BATCHES per call, so a backlog drains over a
        few hourly runs instead of one long stall. Returns the number of rows deleted."""
        deleted = 0
        async with self.connect() as db:
            for _ in range(LIQUIDITY_PRUNE_MAX_BATCHES):
                cursor = await db.execute(
                    """DELETE FROM liquidity_score_snapshots WHERE rowid IN (
                           SELECT rowid FROM liquidity_score_snapshots
                           WHERE recorded_hour < datetime('now', ?) LIMIT ?)""",
                    (f"-{LIQUIDITY_SNAPSHOT_RETENTION_DAYS} days", LIQUIDITY_PRUNE_BATCH_ROWS),
                )
                await db.commit()
                deleted += cursor.rowcount
                if cursor.rowcount < LIQUIDITY_PRUNE_BATCH_ROWS:
                    break
        return deleted

    async def get_top_liquidity_items(self, limit: int = 10) -> list[dict[str, Any]]:
        """Returns the top N items with the highest liquidity scores."""
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM liquidity_scores ORDER BY score DESC LIMIT ?",
                (limit,)
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_liquidity_history(self, item_name: str, hours: int = 24 * 7) -> list[dict[str, Any]]:
        """Return one tracked item's hourly liquidity snapshots, oldest first."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT * FROM liquidity_score_snapshots
                   WHERE item_name = ? COLLATE NOCASE AND recorded_hour >= datetime('now', ?)
                   ORDER BY recorded_hour ASC""",
                (item_name, f"-{hours} hours"),
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def find_liquidity_items(self, query: str, limit: int = 25) -> list[dict[str, Any]]:
        """Autocomplete-ready current liquidity items, ordered by score."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT item_name, id_item FROM liquidity_scores
                   WHERE item_name LIKE ? COLLATE NOCASE
                   ORDER BY score DESC LIMIT ?""",
                (f"%{query}%", limit),
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_liquidity_movers(
        self, hours: int = 24, limit: int = 10, direction: str | None = None
    ) -> list[dict[str, Any]]:
        """Largest score changes over the requested window, optionally split by direction."""
        if direction not in (None, "up", "down"):
            raise ValueError("direction must be 'up', 'down', or None")
        direction_sql = {
            "up": "WHERE score_change > 0",
            "down": "WHERE score_change < 0",
            None: "",
        }[direction]
        async with self.connect() as db:
            cursor = await db.execute(
                f"""WITH windowed AS (
                       SELECT * FROM liquidity_score_snapshots
                       WHERE recorded_hour >= datetime('now', ?)
                   ), bounds AS (
                       SELECT id_item, MIN(recorded_hour) AS first_hour, MAX(recorded_hour) AS last_hour
                       FROM windowed GROUP BY id_item HAVING COUNT(*) >= 2
                   ), movements AS (
                       SELECT latest.item_name, latest.id_item, earliest.score AS previous_score,
                              latest.score AS current_score, latest.score - earliest.score AS score_change,
                              earliest.recorded_hour AS first_hour, latest.recorded_hour AS last_hour
                       FROM bounds
                       JOIN windowed AS earliest
                         ON earliest.id_item = bounds.id_item AND earliest.recorded_hour = bounds.first_hour
                       JOIN windowed AS latest
                         ON latest.id_item = bounds.id_item AND latest.recorded_hour = bounds.last_hour
                   )
                   SELECT * FROM movements
                   {direction_sql}
                   ORDER BY ABS(score_change) DESC LIMIT ?""",
                (f"-{hours} hours", limit),
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    # -- accumulating Marketplace traded-items index --------------------------

    async def upsert_marketplace_item_activity(self, rows: list[dict[str, Any]]) -> None:
        """Merge a fresh /marketplace_trends snapshot into the accumulating index. Each row's
        negotiations_count/listings_count is UEX's own point-in-time stat, not a per-poll
        delta, so a re-observed item is overwritten with the latest values, never summed
        across polls - only first_seen is preserved across updates, tracking how long the
        bot has known about the item."""
        params = [
            (r["id_item"], r["item_name"], r.get("negotiations_count") or 0, r.get("listings_count") or 0)
            for r in rows
            if r.get("id_item") is not None and r.get("item_name")
        ]
        if not params:
            return
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO marketplace_item_activity (id_item, item_name, negotiations_count, listings_count, last_seen)
                   VALUES (?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(id_item) DO UPDATE SET
                       item_name = excluded.item_name,
                       negotiations_count = excluded.negotiations_count,
                       listings_count = excluded.listings_count,
                       last_seen = datetime('now')""",
                params,
            )
            await db.commit()

    async def list_marketplace_item_activity(self) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM marketplace_item_activity")
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    # -- per-tier Marketplace item stats ("sub-items") ------------------------

    async def upsert_marketplace_tier_stats(self, rows: list[dict[str, Any]]) -> None:
        """Merge a fresh /marketplace_prices_averages_all snapshot into the per-tier stats
        table. Same merge semantics as upsert_marketplace_item_activity: each row's stats
        are UEX's own point-in-time averages, so a re-observed (item, tier, operation,
        currency, unit) combo is overwritten with the latest values - only first_seen
        survives updates. Rows are pre-coerced by extract_tier_stats (bot/uex/marketplace.py),
        which guarantees id_item/quality_tier are ints and prices are floats or None."""
        if not rows:
            return
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT id_item, quality_tier, operation, currency, unit, item_name,
                          listings_count, price_avg, price_avg_week, price_avg_month
                   FROM marketplace_item_tier_stats"""
            )
            existing = {
                (row["id_item"], row["quality_tier"], row["operation"], row["currency"], row["unit"]): tuple(row)[5:]
                for row in await cursor.fetchall()
            }
            history_cursor = await db.execute(
                """SELECT DISTINCT id_item, quality_tier, operation, currency, unit
                   FROM marketplace_tier_observations"""
            )
            history_keys = {
                (row["id_item"], row["quality_tier"], row["operation"], row["currency"], row["unit"])
                for row in await history_cursor.fetchall()
            }
            changed = [
                r for r in rows
                if (
                    (key := (r["id_item"], r["quality_tier"], r["operation"], r["currency"], r["unit"]))
                    not in history_keys
                    or existing.get(key)
                    != (r["item_name"], r["listings_count"], r.get("price_avg"), r.get("price_avg_week"), r.get("price_avg_month"))
                )
            ]
            await db.executemany(
                """INSERT INTO marketplace_item_tier_stats
                   (id_item, item_name, quality_tier, operation, currency, unit,
                    listings_count, price_avg, price_avg_week, price_avg_month, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(id_item, quality_tier, operation, currency, unit) DO UPDATE SET
                       item_name = excluded.item_name,
                       listings_count = excluded.listings_count,
                       price_avg = excluded.price_avg,
                       price_avg_week = excluded.price_avg_week,
                       price_avg_month = excluded.price_avg_month,
                       last_seen = datetime('now')""",
                [
                    (
                        r["id_item"], r["item_name"], r["quality_tier"], r["operation"],
                        r["currency"], r["unit"], r["listings_count"],
                        r.get("price_avg"), r.get("price_avg_week"), r.get("price_avg_month"),
                    )
                    for r in rows
                ],
            )
            if changed:
                await db.executemany(
                    """INSERT INTO marketplace_tier_observations
                       (id_item, quality_tier, operation, currency, unit, item_name, listings_count,
                        price_avg, price_avg_week, price_avg_month)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [
                        (
                            r["id_item"], r["quality_tier"], r["operation"], r["currency"], r["unit"],
                            r["item_name"], r["listings_count"], r.get("price_avg"),
                            r.get("price_avg_week"), r.get("price_avg_month"),
                        )
                        for r in changed
                    ],
                )
            await db.commit()

    async def get_item_tier_stats(self, id_item: int) -> list[dict[str, Any]]:
        """Every accumulated per-tier row for one item - each row is one of the item's
        "sub-items" (a tier x operation x currency x unit combo), ordered sell before buy
        then tier ascending to match how the averages command displays live data."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT * FROM marketplace_item_tier_stats WHERE id_item = ?
                   ORDER BY CASE operation WHEN 'sell' THEN 0 WHEN 'buy' THEN 1 ELSE 2 END,
                            quality_tier, currency, unit""",
                (id_item,),
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_known_quality_tiers(self, id_items: list[int]) -> dict[int, set[int]]:
        """{id_item: {tiers}} of the *real* quality tiers (>= 1, so excluding Q0/no-quality)
        each of these items has ever been observed trading at - i.e. which of the 8 possible
        tier sub-items actually exist in the wild for the item. An id with no tier >= 1 rows
        is simply absent from the result - "no real tiers" and "unknown item" read the same,
        both meaning the item isn't known to be quality-bearing."""
        ids = [id_item for id_item in id_items if id_item is not None]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        async with self.connect() as db:
            cursor = await db.execute(
                f"""SELECT DISTINCT id_item, quality_tier FROM marketplace_item_tier_stats
                    WHERE quality_tier >= 1 AND id_item IN ({placeholders})""",
                ids,
            )
            rows = await cursor.fetchall()
            result: dict[int, set[int]] = {}
            for row in rows:
                result.setdefault(row["id_item"], set()).add(row["quality_tier"])
            return result

    async def count_marketplace_tier_stats(self) -> tuple[int, int]:
        """(total accumulated tier-combo rows, distinct items with at least one real tier
        >= 1) - the second number is how many items the index knows as quality-bearing via
        actual per-tier data, for the /marketplace-index-status readout."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT COUNT(*) AS combos,
                          COUNT(DISTINCT CASE WHEN quality_tier >= 1 THEN id_item END) AS quality_items
                   FROM marketplace_item_tier_stats"""
            )
            row = await cursor.fetchone()
            return (row["combos"], row["quality_items"]) if row else (0, 0)

    async def count_marketplace_item_activity(self) -> int:
        async with self.connect() as db:
            cursor = await db.execute("SELECT COUNT(*) AS c FROM marketplace_item_activity")
            row = await cursor.fetchone()
            return row["c"] if row else 0

    # -- personal Marketplace inventory and guarded posting ------------------

    async def add_inventory_item(
        self,
        *,
        user_id: int,
        id_item: int,
        id_category: int,
        item_name: str,
        item_slug: str | None,
        quantity: int,
        quality: int,
        location: str,
        unit: str = "unit",
        minimum_price: int | None = None,
        notes: str | None = None,
    ) -> int:
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        if not 0 <= quality <= 1000:
            raise ValueError("quality must be between 0 and 1000")
        if minimum_price is not None and minimum_price <= 0:
            raise ValueError("minimum price must be positive")
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO personal_inventory
                   (user_id, id_item, id_category, item_name, item_slug, quantity, quality,
                    location, unit, minimum_price, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    user_id, id_item, id_category, item_name, item_slug, quantity, quality,
                    location.strip(), unit.strip().lower(), minimum_price, notes,
                ),
            )
            await db.commit()
            return cursor.lastrowid

    async def list_inventory(self, user_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT inventory.*, liquidity.score AS sellability_score,
                          liquidity.last_updated AS sellability_updated
                   FROM personal_inventory inventory
                   LEFT JOIN liquidity_scores liquidity
                       ON liquidity.id_item = inventory.id_item
                       AND liquidity.last_updated = (
                           SELECT MAX(l2.last_updated) FROM liquidity_scores l2
                           WHERE l2.id_item = inventory.id_item
                       )
                   WHERE inventory.user_id = ?
                   ORDER BY inventory.item_name COLLATE NOCASE, inventory.quality DESC,
                            inventory.location COLLATE NOCASE, inventory.id""",
                (user_id,),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def list_active_inventory_jobs(self, user_id: int) -> list[dict[str, Any]]:
        """Every job still in play for a user's inventory (not just 'listed'), so /inventory
        can show real status/timing per stack instead of a bare count."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT jobs.* FROM marketplace_post_jobs jobs
                   JOIN personal_inventory inventory ON inventory.id = jobs.inventory_id
                   WHERE inventory.user_id = ?
                     AND jobs.status IN ('pending', 'posting', 'listed', 'needs_confirmation')
                   ORDER BY jobs.inventory_id, jobs.created_at""",
                (user_id,),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def get_inventory_item(self, user_id: int, inventory_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT inventory.*, liquidity.score AS sellability_score
                   FROM personal_inventory inventory
                   LEFT JOIN liquidity_scores liquidity
                       ON liquidity.id_item = inventory.id_item
                       AND liquidity.last_updated = (
                           SELECT MAX(l2.last_updated) FROM liquidity_scores l2
                           WHERE l2.id_item = inventory.id_item
                       )
                   WHERE inventory.user_id = ? AND inventory.id = ?""",
                (user_id, inventory_id),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def set_inventory_minimum_price(
        self, user_id: int, inventory_id: int, minimum_price: int
    ) -> bool:
        if minimum_price <= 0:
            raise ValueError("minimum price must be positive")
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE personal_inventory
                   SET minimum_price = ?, updated_at = datetime('now')
                   WHERE user_id = ? AND id = ?""",
                (minimum_price, user_id, inventory_id),
            )
            if cursor.rowcount > 0:
                # Pending posts and future relists follow the newest floor. A currently
                # public listing cannot be edited through UEX, so its present price remains
                # until the user cancels it or the guarded 48-hour relist occurs.
                await db.execute(
                    """UPDATE marketplace_post_jobs
                       SET minimum_price = ?, updated_at = datetime('now')
                       WHERE user_id = ? AND inventory_id = ?
                         AND status IN ('pending', 'listed', 'needs_confirmation')""",
                    (minimum_price, user_id, inventory_id),
                )
            await db.commit()
            return cursor.rowcount > 0

    async def remove_inventory_quantity(
        self, user_id: int, inventory_id: int, quantity: int
    ) -> int | None:
        """Remove only unreserved inventory and return the new total quantity."""
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT quantity, reserved_quantity FROM personal_inventory WHERE user_id = ? AND id = ?",
                (user_id, inventory_id),
            )
            row = await cursor.fetchone()
            if not row:
                await db.rollback()
                return None
            available = row["quantity"] - row["reserved_quantity"]
            if quantity > available:
                await db.rollback()
                raise ValueError(f"only {available} unreserved items are available")
            new_quantity = row["quantity"] - quantity
            await db.execute(
                """UPDATE personal_inventory SET quantity = ?, updated_at = datetime('now')
                   WHERE user_id = ? AND id = ?""",
                (new_quantity, user_id, inventory_id),
            )
            await db.commit()
            return new_quantity

    async def get_inventory_completed_unit_prices(
        self, *, user_id: int, id_item: int, quality: int, unit: str, limit: int = 20
    ) -> list[float]:
        """Known own-deal prices only where quantity=1, so deal_value is a unit price."""
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT jobs.deal_value
                   FROM marketplace_post_jobs jobs
                   JOIN personal_inventory inventory ON inventory.id = jobs.inventory_id
                   WHERE jobs.user_id = ? AND inventory.id_item = ? AND inventory.quality = ?
                     AND inventory.unit = ? COLLATE NOCASE
                     AND jobs.quantity = 1 AND jobs.deal_value > 0
                     AND COALESCE(jobs.deal_value_currency, 'UEC') = 'UEC'
                     AND jobs.date_closed >= CAST(strftime('%s', 'now', '-30 days') AS INTEGER)
                   ORDER BY COALESCE(jobs.date_closed, 0) DESC, jobs.updated_at DESC
                   LIMIT ?""",
                (user_id, id_item, quality, unit, limit),
            )
            return [float(row["deal_value"]) for row in await cursor.fetchall()]

    async def create_inventory_post_jobs(
        self, user_id: int, jobs: list[dict[str, Any]]
    ) -> list[int]:
        """Atomically reserve inventory and create one explicit authorization per entry."""
        if not jobs:
            return []
        created: list[int] = []
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            try:
                for job in jobs:
                    inventory_id = int(job["inventory_id"])
                    cursor = await db.execute(
                        """SELECT quantity, reserved_quantity, minimum_price
                           FROM personal_inventory WHERE user_id = ? AND id = ?""",
                        (user_id, inventory_id),
                    )
                    entry = await cursor.fetchone()
                    if not entry:
                        raise ValueError(f"inventory entry #{inventory_id} no longer exists")
                    quantity = int(job["quantity"])
                    available = entry["quantity"] - entry["reserved_quantity"]
                    if quantity <= 0 or quantity > available:
                        raise ValueError(
                            f"inventory entry #{inventory_id} has only {available} available"
                        )
                    minimum_price = entry["minimum_price"]
                    if minimum_price is None or minimum_price <= 0:
                        raise ValueError(
                            f"inventory entry #{inventory_id} needs a minimum price first"
                        )
                    scheduled_for = self._utc_text(job["scheduled_for"])
                    pricing_strategy = job.get("pricing_strategy") or "balanced"
                    if pricing_strategy not in ("balanced", "undercut", "premium", "custom"):
                        raise ValueError(f"invalid pricing_strategy '{pricing_strategy}'")
                    custom_price = None
                    if pricing_strategy == "custom":
                        custom_price = int(job.get("custom_price") or 0)
                        if custom_price < minimum_price:
                            raise ValueError(
                                f"custom price {custom_price:,} is below inventory entry #{inventory_id}'s "
                                f"minimum of {minimum_price:,}"
                            )
                    cursor = await db.execute(
                        """INSERT INTO marketplace_post_jobs
                           (inventory_id, user_id, quantity, minimum_price, pricing_strategy,
                            custom_price, scheduled_for, auto_relist, relist_count)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            inventory_id, user_id, quantity, minimum_price, pricing_strategy,
                            custom_price, scheduled_for,
                            1 if job.get("auto_relist", True) else 0,
                            int(job.get("relist_count") or 0),
                        ),
                    )
                    created.append(cursor.lastrowid)
                    await db.execute(
                        """UPDATE personal_inventory
                           SET reserved_quantity = reserved_quantity + ?, updated_at = datetime('now')
                           WHERE id = ?""",
                        (quantity, inventory_id),
                    )
                await db.commit()
            except Exception:
                await db.rollback()
                raise
        return created

    async def list_due_inventory_post_jobs(self, limit: int = 10) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT jobs.*, inventory.id_item, inventory.id_category,
                          inventory.item_name, inventory.item_slug, inventory.quality,
                          inventory.location, inventory.unit, inventory.notes
                   FROM marketplace_post_jobs jobs
                   JOIN personal_inventory inventory ON inventory.id = jobs.inventory_id
                   WHERE jobs.status = 'pending' AND jobs.scheduled_for <= datetime('now')
                   ORDER BY jobs.scheduled_for, jobs.id LIMIT ?""",
                (limit,),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def claim_inventory_post_job(self, job_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE marketplace_post_jobs
                   SET status = 'posting', updated_at = datetime('now')
                   WHERE id = ? AND status = 'pending'""",
                (job_id,),
            )
            await db.commit()
            return cursor.rowcount == 1

    async def flag_stale_inventory_post_jobs(self, minutes: int = 15) -> list[dict[str, Any]]:
        """Quarantine interrupted POSTs instead of retrying and risking duplicates."""
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT jobs.id, jobs.user_id, inventory.item_name, inventory.id_item
                   FROM marketplace_post_jobs jobs
                   JOIN personal_inventory inventory ON inventory.id = jobs.inventory_id
                   WHERE jobs.status = 'posting' AND jobs.updated_at <= datetime('now', ?)""",
                (f"-{minutes} minutes",),
            )
            rows = [dict(row) for row in await cursor.fetchall()]
            if rows:
                await db.executemany(
                    """UPDATE marketplace_post_jobs
                       SET status = 'needs_confirmation',
                           last_error = 'Bot stopped while UEX POST result was unknown; no retry was attempted',
                           updated_at = datetime('now')
                       WHERE id = ? AND status = 'posting'""",
                    [(row["id"],) for row in rows],
                )
            await db.commit()
            return rows

    async def mark_inventory_post_listed(
        self,
        job_id: int,
        *,
        listing_id: int,
        listing_url: str | None,
        posted_price: int,
        date_expiration: int | None,
    ) -> None:
        async with self.connect() as db:
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET status = 'listed', listing_id = ?, listing_url = ?, posted_price = ?,
                       last_known_stock = quantity, date_expiration = ?, last_error = NULL,
                       updated_at = datetime('now')
                   WHERE id = ? AND status = 'posting'""",
                (listing_id, listing_url, posted_price, date_expiration, job_id),
            )
            await db.commit()

    async def mark_inventory_post_failed(
        self, job_id: int, error: str, *, ambiguous: bool = False
    ) -> None:
        status = "needs_confirmation" if ambiguous else "failed"
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT inventory_id, quantity, sold_quantity, status
                   FROM marketplace_post_jobs WHERE id = ?""",
                (job_id,),
            )
            job = await cursor.fetchone()
            if not job:
                await db.rollback()
                return
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET status = ?, last_error = ?, updated_at = datetime('now') WHERE id = ?""",
                (status, error[:1000], job_id),
            )
            if not ambiguous and job["status"] in {"pending", "posting"}:
                remaining = max(job["quantity"] - job["sold_quantity"], 0)
                await db.execute(
                    """UPDATE personal_inventory
                       SET reserved_quantity = MAX(reserved_quantity - ?, 0), updated_at = datetime('now')
                       WHERE id = ?""",
                    (remaining, job["inventory_id"]),
                )
            await db.commit()

    async def list_tracked_inventory_posts(self, limit: int = 100) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT jobs.*, inventory.id_item, inventory.id_category,
                          inventory.item_name, inventory.item_slug, inventory.quality,
                          inventory.location, inventory.unit, inventory.notes
                   FROM marketplace_post_jobs jobs
                   JOIN personal_inventory inventory ON inventory.id = jobs.inventory_id
                   WHERE jobs.status = 'listed'
                      OR (jobs.status = 'sold' AND jobs.quantity = 1 AND jobs.deal_value IS NULL
                          AND jobs.updated_at >= datetime('now', '-30 days'))
                   ORDER BY CASE jobs.status WHEN 'listed' THEN 0 ELSE 1 END,
                            jobs.updated_at LIMIT ?""",
                (limit,),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def record_inventory_listing_stock(
        self, job_id: int, *, in_stock: int, sold_out: bool
    ) -> dict[str, Any] | None:
        """Apply only an explicit UEX remaining-stock decrease to local inventory."""
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT * FROM marketplace_post_jobs
                   WHERE id = ? AND status IN ('listed', 'needs_confirmation')""",
                (job_id,),
            )
            job = await cursor.fetchone()
            if not job:
                await db.rollback()
                return None
            previous_stock = job["last_known_stock"]
            if previous_stock is None:
                previous_stock = max(job["quantity"] - job["sold_quantity"], 0)
            current_stock = max(0, min(int(in_stock), int(previous_stock)))
            if sold_out:
                current_stock = 0
            sold_delta = max(int(previous_stock) - current_stock, 0)
            if sold_delta:
                await db.execute(
                    """UPDATE personal_inventory
                       SET quantity = MAX(quantity - ?, 0),
                           reserved_quantity = MAX(reserved_quantity - ?, 0),
                           updated_at = datetime('now')
                       WHERE id = ?""",
                    (sold_delta, sold_delta, job["inventory_id"]),
                )
            new_sold = job["sold_quantity"] + sold_delta
            new_status = "sold" if current_stock == 0 else "listed"
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET last_known_stock = ?, sold_quantity = ?, status = ?,
                       updated_at = datetime('now') WHERE id = ?""",
                (current_stock, new_sold, new_status, job_id),
            )
            await db.commit()
            return {
                "sold_delta": sold_delta,
                "remaining": current_stock,
                "status": new_status,
                "inventory_id": job["inventory_id"],
                "user_id": job["user_id"],
            }

    async def mark_inventory_post_needs_confirmation(self, job_id: int, reason: str) -> None:
        async with self.connect() as db:
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET status = 'needs_confirmation', last_error = ?, updated_at = datetime('now')
                   WHERE id = ? AND status IN ('listed', 'needs_confirmation')""",
                (reason[:1000], job_id),
            )
            await db.commit()

    async def record_inventory_deal_value(
        self,
        listing_id: int,
        *,
        deal_value: float,
        currency: str | None,
        date_closed: int | None,
    ) -> None:
        async with self.connect() as db:
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET deal_value = ?, deal_value_currency = ?, date_closed = ?,
                       updated_at = datetime('now')
                   WHERE listing_id = ?""",
                (deal_value, currency, date_closed, listing_id),
            )
            await db.commit()

    async def expire_and_relist_inventory_post(
        self, job_id: int, scheduled_for: datetime, *, price_override: int | None = None
    ) -> int | None:
        """Replace an expired job only when UEX most recently gave explicit stock.

        By default the replacement keeps the old job's pricing_strategy/custom_price
        unchanged. Passing price_override (used by the 48h no-interest discount cycle in
        PersonalInventory._reconcile_listed_jobs) instead pins the replacement to that exact
        price via pricing_strategy='custom', regardless of what strategy produced the
        original price - there's no "recommended price" for "5% off what didn't sell."
        """
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT * FROM marketplace_post_jobs
                   WHERE id = ? AND status = 'listed' AND auto_relist = 1""",
                (job_id,),
            )
            job = await cursor.fetchone()
            if not job or job["last_known_stock"] is None or job["last_known_stock"] <= 0:
                await db.rollback()
                return None
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET status = 'expired', updated_at = datetime('now') WHERE id = ?""",
                (job_id,),
            )
            pricing_strategy = "custom" if price_override is not None else job["pricing_strategy"]
            custom_price = price_override if price_override is not None else job["custom_price"]
            cursor = await db.execute(
                """INSERT INTO marketplace_post_jobs
                   (inventory_id, user_id, quantity, minimum_price, pricing_strategy, custom_price,
                    scheduled_for, auto_relist, relist_count)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                (
                    job["inventory_id"], job["user_id"], job["last_known_stock"],
                    job["minimum_price"], pricing_strategy, custom_price,
                    self._utc_text(scheduled_for), job["relist_count"] + 1,
                ),
            )
            new_id = cursor.lastrowid
            # The stock was already reserved by the old listing; ownership transfers to
            # the replacement job without changing reserved_quantity.
            await db.commit()
            return new_id

    async def disable_auto_relist(self, job_id: int) -> None:
        """Pause the automatic relist/discount cycle for one job - used once it either hits
        an open negotiation or its own minimum_price with still no interest, both of which
        hand the decision back to the user rather than the bot continuing to act on its own."""
        async with self.connect() as db:
            await db.execute(
                "UPDATE marketplace_post_jobs SET auto_relist = 0, updated_at = datetime('now') WHERE id = ?",
                (job_id,),
            )
            await db.commit()

    async def resume_auto_relist_with_new_floor(
        self, job_id: int, user_id: int, new_minimum_price: int
    ) -> bool:
        """User-authorized response to a floor-reached prompt: lower the floor and let the
        48h discount cycle continue from here."""
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE marketplace_post_jobs
                   SET minimum_price = ?, auto_relist = 1, updated_at = datetime('now')
                   WHERE id = ? AND user_id = ? AND status = 'listed'""",
                (new_minimum_price, job_id, user_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def cancel_tracked_inventory_listing(self, user_id: int, listing_id: int) -> bool:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT inventory_id, last_known_stock, quantity, sold_quantity
                   FROM marketplace_post_jobs
                   WHERE user_id = ? AND listing_id = ?
                     AND status IN ('listed', 'needs_confirmation')""",
                (user_id, listing_id),
            )
            job = await cursor.fetchone()
            if not job:
                await db.rollback()
                return False
            remaining = job["last_known_stock"]
            if remaining is None:
                remaining = max(job["quantity"] - job["sold_quantity"], 0)
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET status = 'cancelled', updated_at = datetime('now')
                   WHERE user_id = ? AND listing_id = ?""",
                (user_id, listing_id),
            )
            await db.execute(
                """UPDATE personal_inventory
                   SET reserved_quantity = MAX(reserved_quantity - ?, 0), updated_at = datetime('now')
                   WHERE id = ?""",
                (remaining, job["inventory_id"]),
            )
            await db.commit()
            return True

    async def get_inventory_post_job(self, user_id: int, job_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT jobs.*, inventory.id_item, inventory.id_category,
                          inventory.item_name, inventory.item_slug, inventory.quality,
                          inventory.location, inventory.unit, inventory.notes
                   FROM marketplace_post_jobs jobs
                   JOIN personal_inventory inventory ON inventory.id = jobs.inventory_id
                   WHERE jobs.user_id = ? AND jobs.id = ?""",
                (user_id, job_id),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_inventory_post_job_by_listing(
        self, user_id: int, listing_id: int
    ) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT jobs.*, inventory.item_name, inventory.id_item, inventory.unit
                   FROM marketplace_post_jobs jobs
                   JOIN personal_inventory inventory ON inventory.id = jobs.inventory_id
                   WHERE jobs.user_id = ? AND jobs.listing_id = ?
                     AND jobs.status IN ('listed', 'needs_confirmation')""",
                (user_id, listing_id),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def cancel_pending_inventory_post(self, user_id: int, job_id: int) -> bool:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT inventory_id, quantity FROM marketplace_post_jobs
                   WHERE user_id = ? AND id = ? AND status = 'pending'""",
                (user_id, job_id),
            )
            job = await cursor.fetchone()
            if not job:
                await db.rollback()
                return False
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET status = 'cancelled', updated_at = datetime('now') WHERE id = ?""",
                (job_id,),
            )
            await db.execute(
                """UPDATE personal_inventory
                   SET reserved_quantity = MAX(reserved_quantity - ?, 0), updated_at = datetime('now')
                   WHERE id = ?""",
                (job["quantity"], job["inventory_id"]),
            )
            await db.commit()
            return True

    async def confirm_ambiguous_inventory_sale(
        self, user_id: int, job_id: int, quantity_sold: int
    ) -> dict[str, Any] | None:
        """Resolve an ambiguous disappearance and release any unsold remainder."""
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT * FROM marketplace_post_jobs
                   WHERE id = ? AND user_id = ? AND status = 'needs_confirmation'""",
                (job_id, user_id),
            )
            job = await cursor.fetchone()
            if not job:
                await db.rollback()
                return None
            remaining_before = job["last_known_stock"]
            if remaining_before is None:
                remaining_before = max(job["quantity"] - job["sold_quantity"], 0)
            if quantity_sold < 0 or quantity_sold > remaining_before:
                await db.rollback()
                raise ValueError(f"sold quantity must be between 0 and {remaining_before}")
            unsold = remaining_before - quantity_sold
            if quantity_sold:
                await db.execute(
                    """UPDATE personal_inventory
                       SET quantity = MAX(quantity - ?, 0), updated_at = datetime('now')
                       WHERE id = ?""",
                    (quantity_sold, job["inventory_id"]),
                )
            await db.execute(
                """UPDATE personal_inventory
                   SET reserved_quantity = MAX(reserved_quantity - ?, 0), updated_at = datetime('now')
                   WHERE id = ?""",
                (remaining_before, job["inventory_id"]),
            )
            status = "sold" if unsold == 0 else "expired"
            await db.execute(
                """UPDATE marketplace_post_jobs
                   SET status = ?, sold_quantity = sold_quantity + ?, last_known_stock = ?,
                       updated_at = datetime('now') WHERE id = ?""",
                (status, quantity_sold, unsold, job_id),
            )
            await db.commit()
            # A job only ever reaches needs_confirmation with listing_id still NULL via an
            # ambiguous POST (mark_inventory_post_failed(ambiguous=True) - a network error or
            # missing id_listing after the POST itself) or an interrupted-while-posting flag
            # (flag_stale_inventory_post_jobs) - in both cases UEX's own acceptance of that
            # POST was never confirmed one way or the other, so a still-live, un-tracked
            # listing may already exist. Every other needs_confirmation path (both call sites
            # of mark_inventory_post_needs_confirmation) only fires after independently
            # observing GET /marketplace_listings return empty for that listing_id - i.e. the
            # listing is confirmed gone - so relisting there is safe. Releasing the local
            # reservation above is always safe (it never touches UEX); only *automatically
            # queuing a new POST* risks a real duplicate, so only that is gated here.
            original_listing_unresolved = job["listing_id"] is None
            return {
                "inventory_id": job["inventory_id"],
                "unsold": unsold,
                "sold": quantity_sold,
                "auto_relist": bool(job["auto_relist"]) and not original_listing_unresolved,
                "relist_count": job["relist_count"] + 1,
                "pricing_strategy": job["pricing_strategy"],
                "custom_price": job["custom_price"],
                "original_listing_unresolved": original_listing_unresolved,
            }

    @staticmethod
    def _utc_text(value: Any) -> str:
        if isinstance(value, datetime):
            parsed = value
        else:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    # -- commodity restock (stock) alerts ------------------------------------
    # Persistent watches, like marketplace alerts - see stock_alert_terminal_state above for
    # how repeat-notification is avoided while a terminal just stays in stock.

    async def add_stock_alert(
        self,
        *,
        guild_id: int | None,
        channel_id: int,
        user_id: int,
        commodity_name: str,
        ship_query: str | None = None,
        scope: str = "personal",
    ) -> int:
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO stock_alerts (guild_id, channel_id, user_id, commodity_name, ship_query, scope)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (guild_id, channel_id, user_id, commodity_name, ship_query, scope),
            )
            await db.commit()
            return cursor.lastrowid

    async def list_active_stock_alerts(self) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM stock_alerts WHERE active = 1")
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def list_user_stock_alerts(self, user_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM stock_alerts WHERE user_id = ? AND active = 1", (user_id,)
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def remove_stock_alert(self, alert_id: int, user_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "DELETE FROM stock_alerts WHERE id = ? AND user_id = ?", (alert_id, user_id)
            )
            await db.execute(
                "DELETE FROM stock_alert_terminal_state WHERE alert_id = ?", (alert_id,)
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_stock_alert_terminal_state(self, alert_id: int) -> dict[int, dict[str, Any]]:
        """Returns {id_terminal: {"was_available": bool, "last_seen_scu": float|None}}."""
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM stock_alert_terminal_state WHERE alert_id = ?", (alert_id,)
            )
            rows = await cursor.fetchall()
            return {
                row["id_terminal"]: {"was_available": bool(row["was_available"]), "last_seen_scu": row["last_seen_scu"]}
                for row in rows
            }

    async def upsert_stock_alert_terminal_state(
        self, alert_id: int, id_terminal: int, was_available: bool, last_seen_scu: float | None
    ) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO stock_alert_terminal_state (alert_id, id_terminal, was_available, last_seen_scu, updated_at)
                   VALUES (?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(alert_id, id_terminal) DO UPDATE SET
                       was_available = excluded.was_available,
                       last_seen_scu = excluded.last_seen_scu,
                       updated_at = datetime('now')""",
                (alert_id, id_terminal, int(was_available), last_seen_scu),
            )
            await db.commit()

    # -- undervalued scanner ---------------------------------------------------

    async def set_scanner_channel(self, user_id: int, channel_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO user_scanner_channel (user_id, channel_id, updated_at)
                   VALUES (?, ?, datetime('now'))
                   ON CONFLICT(user_id) DO UPDATE SET
                       channel_id = excluded.channel_id,
                       updated_at = datetime('now')""",
                (user_id, channel_id),
            )
            await db.commit()

    async def get_scanner_channel(self, user_id: int) -> int | None:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT channel_id FROM user_scanner_channel WHERE user_id = ?", (user_id,)
            )
            row = await cursor.fetchone()
            return row["channel_id"] if row else None

    async def clear_scanner_channel(self, user_id: int) -> bool:
        """Turn a user's deal scanner off. True if it was on. Their seen-deal rows are kept,
        so turning it back on doesn't re-send deals they were already shown."""
        async with self.connect() as db:
            cursor = await db.execute("DELETE FROM user_scanner_channel WHERE user_id = ?", (user_id,))
            await db.commit()
            return cursor.rowcount > 0

    async def list_scanner_watchers(self) -> list[dict[str, Any]]:
        """Every user with a scanner channel configured - polled by the background loop."""
        async with self.connect() as db:
            cursor = await db.execute("SELECT user_id, channel_id FROM user_scanner_channel")
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def get_seen_scanner_listing_ids(self, user_id: int) -> set[int]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT listing_id FROM scanner_seen_listings WHERE user_id = ?", (user_id,)
            )
            rows = await cursor.fetchall()
            return {row["listing_id"] for row in rows}

    async def mark_scanner_listing_seen(self, user_id: int, listing_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                "INSERT OR IGNORE INTO scanner_seen_listings (user_id, listing_id) VALUES (?, ?)",
                (user_id, listing_id),
            )
            await db.commit()

    # -- Blueprint search snapshot ------------------------------------------------------------

    async def replace_blueprint_snapshot(
        self, missions: list[BlueprintMission], *, game_version: str, synced_at: datetime | None = None,
    ) -> tuple[int, int]:
        """Replace the whole blueprint snapshot with `missions` in ONE transaction: a failure at any
        point (a bad row, a full disk, a lock timeout) rolls everything back, leaving the previous
        snapshot fully intact - never a half-old, half-new mix, never an empty table. Returns
        ``(mission_count, distinct_blueprint_count)``. An empty list is refused outright: replacing a
        good snapshot with nothing is a wipe, whatever the caller thought it fetched."""
        if not missions:
            raise ValueError("refusing to replace the blueprint snapshot with zero missions")
        stamp = (synced_at or datetime.now(timezone.utc)).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
        blueprint_ids = {ref.uuid for mission in missions for ref in mission.pool}
        async with self.connect() as db:
            try:
                await db.execute("DELETE FROM blueprint_pool_entries")
                await db.execute("DELETE FROM blueprint_missions")
                await db.executemany(
                    """INSERT INTO blueprint_missions
                       (mission_uuid, title, giver, debug_name, rank_name, rank_index, reputation,
                        star_systems, illegal, reward_scope, game_version)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [
                        (m.uuid, m.title, m.giver, m.debug_name, m.rank_name, m.rank_index, m.reputation,
                         json.dumps(list(m.star_systems)), 1 if m.illegal else 0, m.reward_scope, m.game_version)
                        for m in missions
                    ],
                )
                await db.executemany(
                    "INSERT INTO blueprint_pool_entries (mission_uuid, blueprint_uuid, blueprint_name) VALUES (?, ?, ?)",
                    [(m.uuid, ref.uuid, ref.name) for m in missions for ref in m.pool],
                )
                await db.execute(
                    """INSERT INTO blueprint_snapshot_state (id, game_version, synced_at, mission_count, blueprint_count)
                       VALUES (1, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET game_version = excluded.game_version,
                           synced_at = excluded.synced_at, mission_count = excluded.mission_count,
                           blueprint_count = excluded.blueprint_count""",
                    (game_version, stamp, len(missions), len(blueprint_ids)),
                )
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        return len(missions), len(blueprint_ids)

    async def get_blueprint_snapshot_state(self) -> SnapshotState | None:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT game_version, synced_at, mission_count, blueprint_count FROM blueprint_snapshot_state WHERE id = 1"
            )
            row = await cursor.fetchone()
        if row is None:
            return None
        return SnapshotState(
            game_version=row["game_version"],
            synced_at=datetime.strptime(row["synced_at"], "%Y-%m-%d %H:%M:%S"),
            mission_count=row["mission_count"],
            blueprint_count=row["blueprint_count"],
        )

    async def replace_blueprint_recipes(
        self, recipes: list[BlueprintRecipe], *, game_version: str, synced_at: datetime | None = None,
    ) -> int:
        """Replace every stored recipe with `recipes` in ONE transaction, as
        replace_blueprint_snapshot does for contracts: a failure anywhere leaves the previous
        recipes intact, and an empty list is refused outright. Returns how many were stored."""
        if not recipes:
            raise ValueError("refusing to replace the blueprint recipes with zero blueprints")
        stamp = (synced_at or datetime.now(timezone.utc)).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
        async with self.connect() as db:
            try:
                await db.execute("DELETE FROM blueprint_materials")
                await db.execute("DELETE FROM blueprint_outputs")
                await db.executemany(
                    "INSERT INTO blueprint_outputs (blueprint_uuid, output_name, output_type, is_default) VALUES (?, ?, ?, ?)",
                    [(r.uuid, r.name, r.output_type, 1 if r.is_default else 0) for r in recipes],
                )
                await db.executemany(
                    "INSERT INTO blueprint_materials (blueprint_uuid, material) VALUES (?, ?)",
                    [(r.uuid, material) for r in recipes for material in r.materials],
                )
                await db.execute(
                    """INSERT INTO blueprint_recipe_state (id, game_version, synced_at, blueprint_count)
                       VALUES (1, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET game_version = excluded.game_version,
                           synced_at = excluded.synced_at, blueprint_count = excluded.blueprint_count""",
                    (game_version, stamp, len(recipes)),
                )
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        return len(recipes)

    async def get_blueprint_recipe_state(self) -> tuple[str, datetime, int] | None:
        """(game version, synced at, blueprint count) of the stored recipes, or None."""
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT game_version, synced_at, blueprint_count FROM blueprint_recipe_state WHERE id = 1")).fetchone()
        if row is None:
            return None
        return row["game_version"], datetime.strptime(row["synced_at"], "%Y-%m-%d %H:%M:%S"), row["blueprint_count"]

    # A blueprint a player can get: one a stored contract awards, or one unlocked by default.
    _OBTAINABLE = ("(o.is_default = 1 OR o.blueprint_uuid IN (SELECT blueprint_uuid FROM blueprint_pool_entries))")

    async def get_material_names(self) -> list[tuple[str, int]]:
        """Every material used in a blueprint a player can get, with how many such blueprints
        use it, most-used first - the material option's autocomplete."""
        async with self.connect() as db:
            rows = await (await db.execute(
                f"""SELECT m.material, COUNT(*) AS uses FROM blueprint_materials m
                    JOIN blueprint_outputs o ON o.blueprint_uuid = m.blueprint_uuid
                    WHERE {self._OBTAINABLE}
                    GROUP BY m.material COLLATE NOCASE ORDER BY uses DESC, m.material""")).fetchall()
        return [(row["material"], row["uses"]) for row in rows]

    async def get_material_uses(self, material: str) -> list[MaterialUse]:
        """The blueprints a player can get that use `material` (matched ignoring case), by name."""
        async with self.connect() as db:
            rows = await (await db.execute(
                f"""SELECT o.blueprint_uuid, o.output_name, o.output_type, o.is_default FROM blueprint_materials m
                    JOIN blueprint_outputs o ON o.blueprint_uuid = m.blueprint_uuid
                    WHERE m.material = ? COLLATE NOCASE AND {self._OBTAINABLE}
                    ORDER BY o.output_name, o.blueprint_uuid""", (material,))).fetchall()
        return [MaterialUse(row["blueprint_uuid"], row["output_name"], row["output_type"], bool(row["is_default"]))
                for row in rows]

    # -- server anniversaries -----------------------------------------------------------------

    async def claim_anniversary(self, guild_id: int, user_id: int, anniversary_year: int, years: int) -> dict[str, str]:
        """This member's anniversary row for that year, created (both parts pending) if it
        isn't there yet: {"dm": status, "post": status}."""
        async with self.connect() as db:
            await db.execute(
                """INSERT OR IGNORE INTO member_anniversaries (guild_id, user_id, anniversary_year, years)
                   VALUES (?, ?, ?, ?)""", (guild_id, user_id, anniversary_year, years))
            await db.commit()
            row = await (await db.execute(
                """SELECT dm_status, post_status FROM member_anniversaries
                   WHERE guild_id = ? AND user_id = ? AND anniversary_year = ?""",
                (guild_id, user_id, anniversary_year))).fetchone()
        return {"dm": row["dm_status"], "post": row["post_status"]}

    async def set_anniversary_status(self, guild_id: int, user_id: int, anniversary_year: int, *,
                                     part: str, status: str) -> None:
        """Record how one part ("dm" or "post") went: 'sent', 'skipped' or still 'pending'."""
        column = {"dm": "dm_status", "post": "post_status"}[part]
        async with self.connect() as db:
            await db.execute(
                f"UPDATE member_anniversaries SET {column} = ? WHERE guild_id = ? AND user_id = ? AND anniversary_year = ?",
                (status, guild_id, user_id, anniversary_year))
            await db.commit()

    async def set_anniversary_opt_out(self, guild_id: int, user_id: int, opted_out: bool) -> None:
        async with self.connect() as db:
            if opted_out:
                await db.execute("INSERT OR IGNORE INTO anniversary_opt_outs (guild_id, user_id) VALUES (?, ?)",
                                 (guild_id, user_id))
            else:
                await db.execute("DELETE FROM anniversary_opt_outs WHERE guild_id = ? AND user_id = ?",
                                 (guild_id, user_id))
            await db.commit()

    async def claim_welcome(self, guild_id: int, user_id: int) -> str:
        """This member's welcome status, created as 'pending' if they've never had one."""
        async with self.connect() as db:
            await db.execute("INSERT OR IGNORE INTO member_welcomes (guild_id, user_id) VALUES (?, ?)",
                             (guild_id, user_id))
            await db.commit()
            row = await (await db.execute(
                "SELECT status FROM member_welcomes WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))).fetchone()
        return row["status"]

    async def set_welcome_status(self, guild_id: int, user_id: int, status: str) -> None:
        async with self.connect() as db:
            await db.execute("UPDATE member_welcomes SET status = ? WHERE guild_id = ? AND user_id = ?",
                             (status, guild_id, user_id))
            await db.commit()

    async def get_pending_welcomes(self, guild_id: int) -> list[int]:
        """Members whose welcome failed only for now, claimed within the last day."""
        async with self.connect() as db:
            rows = await (await db.execute(
                """SELECT user_id FROM member_welcomes WHERE guild_id = ? AND status = 'pending'
                   AND claimed_at >= datetime('now', '-1 day')""", (guild_id,))).fetchall()
        return [row["user_id"] for row in rows]

    # -- welcome back ----------------------------------------------------------

    async def touch_member_activity(self, guild_id: int, user_id: int, now: str) -> str | None:
        """Record `now` as this member's last activity; returns the one it replaces (None if
        they had none). One transaction, so two events at once can't both see the old time."""
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await (await db.execute(
                "SELECT last_active FROM member_activity WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id))).fetchone()
            await db.execute(
                """INSERT INTO member_activity (guild_id, user_id, last_active) VALUES (?, ?, ?)
                   ON CONFLICT(guild_id, user_id) DO UPDATE SET last_active = MAX(last_active, excluded.last_active)""",
                (guild_id, user_id, now))
            await db.commit()
        return row["last_active"] if row else None

    async def seed_member_activity(self, guild_id: int, seen: dict[int, str]) -> None:
        """Record what the one-time history read found (user_id -> last seen), keeping whichever
        time is later, and mark the read done."""
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO member_activity (guild_id, user_id, last_active) VALUES (?, ?, ?)
                   ON CONFLICT(guild_id, user_id) DO UPDATE SET last_active = MAX(last_active, excluded.last_active)""",
                [(guild_id, uid, when) for uid, when in seen.items()])
            await db.execute(
                "INSERT OR REPLACE INTO activity_seed_state (guild_id, seeded_at) VALUES (?, datetime('now'))",
                (guild_id,))
            await db.commit()

    async def member_activity_seeded(self, guild_id: int) -> bool:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT 1 FROM activity_seed_state WHERE guild_id = ?", (guild_id,))).fetchone()
        return row is not None

    async def voice_last_days(self, guild_id: int) -> dict[int, str]:
        """Each member's last day with voice time (voice ranks' voice_daily), as 'YYYY-MM-DD'."""
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT user_id, MAX(day) AS day FROM voice_daily WHERE guild_id = ? GROUP BY user_id",
                (guild_id,))).fetchall()
        return {row["user_id"]: row["day"] for row in rows}

    # -- role picker -----------------------------------------------------------

    async def get_role_picker_roles(self, guild_id: int) -> dict[str, int]:
        """The picker's role ids for this server, by the picker's name for each."""
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT name, role_id FROM role_picker_roles WHERE guild_id = ?", (guild_id,))).fetchall()
        return {row["name"]: row["role_id"] for row in rows}

    async def save_role_picker_roles(self, guild_id: int, roles: dict[str, int]) -> None:
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO role_picker_roles (guild_id, name, role_id) VALUES (?, ?, ?)
                   ON CONFLICT(guild_id, name) DO UPDATE SET role_id = excluded.role_id""",
                [(guild_id, name, role_id) for name, role_id in roles.items()])
            await db.commit()

    async def claim_new_pilot_ping(self, guild_id: int, user_id: int) -> bool:
        """True the first time Mentor is to be pinged about this member picking New Pilot (from a
        panel or Onboarding); never again, however often they pick it."""
        async with self.connect() as db:
            cursor = await db.execute(
                "INSERT OR IGNORE INTO new_pilot_pings (guild_id, user_id) VALUES (?, ?)", (guild_id, user_id))
            claimed = cursor.rowcount == 1
            await db.commit()
        return claimed

    async def release_new_pilot_ping(self, guild_id: int, user_id: int) -> None:
        """Undo a claim whose ping didn't arrive, so the member's next New Pilot pick tries again."""
        async with self.connect() as db:
            await db.execute("DELETE FROM new_pilot_pings WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
            await db.commit()

    async def claim_welcome_intro(self, guild_id: int, user_id: int) -> bool:
        """True the first time this member is seen posting in #welcome."""
        async with self.connect() as db:
            cursor = await db.execute(
                "INSERT OR IGNORE INTO welcome_intros (guild_id, user_id) VALUES (?, ?)", (guild_id, user_id))
            claimed = cursor.rowcount == 1
            await db.commit()
        return claimed

    async def seed_welcome_intros(self, guild_id: int, user_ids: set[int]) -> None:
        """Record who had already posted in #welcome and mark the one-time read done."""
        async with self.connect() as db:
            await db.executemany("INSERT OR IGNORE INTO welcome_intros (guild_id, user_id) VALUES (?, ?)",
                                 [(guild_id, user_id) for user_id in user_ids])
            await db.execute(
                "INSERT OR REPLACE INTO welcome_intro_seed (guild_id, seeded_at) VALUES (?, datetime('now'))",
                (guild_id,))
            await db.commit()

    async def welcome_intros_seeded(self, guild_id: int) -> bool:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT 1 FROM welcome_intro_seed WHERE guild_id = ?", (guild_id,))).fetchone()
        return row is not None

    # -- event cards -----------------------------------------------------------

    _EVENT_CARD_FIELDS = ("name", "description", "cover_url", "creator_id", "voice_channel_id")

    async def create_event_card(self, *, guild_id: int, event_id: int, starts_at: int, channel_id: int,
                                repeats: str | None, **fields: Any) -> int:
        """A new card for one occurrence; `fields` are the event's name, description, cover_url,
        creator_id and voice_channel_id."""
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO event_cards (guild_id, event_id, starts_at, channel_id, repeats, name, description,
                                            cover_url, creator_id, voice_channel_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (guild_id, event_id, starts_at, channel_id, repeats,
                 *(fields.get(name) for name in self._EVENT_CARD_FIELDS)))
            await db.commit()
        return cursor.lastrowid

    async def update_event_card(self, card_id: int, **fields: Any) -> None:
        """Refresh a card's copy of the event (any of name, description, cover_url, creator_id,
        voice_channel_id, message_id, repeats)."""
        allowed = (*self._EVENT_CARD_FIELDS, "message_id", "repeats")
        names = [name for name in allowed if name in fields]
        if not names:
            return
        async with self.connect() as db:
            await db.execute(f"UPDATE event_cards SET {', '.join(f'{n} = ?' for n in names)} WHERE card_id = ?",
                             (*(fields[n] for n in names), card_id))
            await db.commit()

    async def get_event_card(self, card_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            row = await (await db.execute("SELECT * FROM event_cards WHERE card_id = ?", (card_id,))).fetchone()
        return dict(row) if row else None

    async def current_event_card(self, event_id: int) -> dict[str, Any] | None:
        """The event's card still open or under way, if any."""
        async with self.connect() as db:
            row = await (await db.execute(
                """SELECT * FROM event_cards WHERE event_id = ? AND state IN ('open', 'started')
                   ORDER BY card_id DESC LIMIT 1""", (event_id,))).fetchone()
        return dict(row) if row else None

    async def event_card_exists(self, event_id: int, starts_at: int) -> bool:
        """Whether this occurrence ever had a card, in any state - so a closed one isn't posted again."""
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT 1 FROM event_cards WHERE event_id = ? AND starts_at = ?", (event_id, starts_at))).fetchone()
        return row is not None

    async def move_event_card(self, card_id: int, starts_at: int) -> None:
        """The event's time changed: the card follows it and is reminded afresh."""
        async with self.connect() as db:
            await db.execute("UPDATE event_cards SET starts_at = ?, reminded = 0 WHERE card_id = ?", (starts_at, card_id))
            await db.commit()

    async def set_event_card_state(self, card_id: int, state: str, *, only_from: tuple[str, ...],
                                   at: int | None = None) -> bool:
        """Move a card to `state` if it's in one of `only_from`; False when it wasn't (someone
        else already did), so only one caller ever announces a change. Ended or cancelled, `at`
        (Unix seconds, default now) is kept as when the op was over."""
        over = state in ("ended", "cancelled")
        async with self.connect() as db:
            cursor = await db.execute(
                f"""UPDATE event_cards SET state = ?,
                       over_at = CASE WHEN ? THEN COALESCE(?, CAST(strftime('%s', 'now') AS INTEGER)) ELSE over_at END
                   WHERE card_id = ? AND state IN ({','.join('?' * len(only_from))})""",
                (state, over, at, card_id, *only_from))
            changed = cursor.rowcount == 1
            await db.commit()
        return changed

    async def claim_event_reminder(self, card_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "UPDATE event_cards SET reminded = 1 WHERE card_id = ? AND reminded = 0", (card_id,))
            claimed = cursor.rowcount == 1
            await db.commit()
        return claimed

    async def release_event_reminder(self, card_id: int, starts_at: int) -> None:
        """A claimed reminder that didn't go out: the next check sends it. Only the claim made for
        `starts_at`: a time change since then made (and maybe already sent) its own."""
        async with self.connect() as db:
            await db.execute(
                "UPDATE event_cards SET reminded = 0 WHERE card_id = ? AND starts_at = ? AND reminded = 1",
                (card_id, starts_at))
            await db.commit()

    async def event_cards_due_reminder(self, now: int, before: int) -> list[dict[str, Any]]:
        """Open cards starting within `before` seconds that haven't been reminded."""
        async with self.connect() as db:
            rows = await (await db.execute(
                """SELECT * FROM event_cards WHERE state = 'open' AND reminded = 0 AND starts_at > ?
                   AND starts_at <= ?""", (now, now + before))).fetchall()
        return [dict(row) for row in rows]

    async def open_event_cards(self, guild_id: int) -> list[dict[str, Any]]:
        """The guild's cards still open or under way."""
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT * FROM event_cards WHERE guild_id = ? AND state IN ('open', 'started')",
                (guild_id,))).fetchall()
        return [dict(row) for row in rows]

    async def record_event_card_post(self, card_id: int, message_id: int) -> None:
        async with self.connect() as db:
            await db.execute("INSERT OR IGNORE INTO event_card_posts (message_id, card_id) VALUES (?, ?)",
                             (message_id, card_id))
            await db.commit()

    async def event_card_posts(self, card_id: int) -> list[int]:
        async with self.connect() as db:
            rows = await (await db.execute("SELECT message_id FROM event_card_posts WHERE card_id = ?",
                                           (card_id,))).fetchall()
        return [row["message_id"] for row in rows]

    async def channel_event_cards(self, channel_id: int) -> list[dict[str, Any]]:
        """Every card posted in a channel, open or long over, oldest first."""
        async with self.connect() as db:
            rows = await (await db.execute("SELECT * FROM event_cards WHERE channel_id = ? ORDER BY card_id",
                                           (channel_id,))).fetchall()
        return [dict(row) for row in rows]

    async def mark_event_card_cleaned(self, card_id: int, at: int) -> None:
        """Its messages are gone from the channel: no message to redraw any more."""
        async with self.connect() as db:
            await db.execute("UPDATE event_cards SET cleaned_at = ?, message_id = NULL WHERE card_id = ?",
                             (at, card_id))
            await db.commit()

    async def stale_event_cards(self, started_before: int) -> list[dict[str, Any]]:
        """Cards still open or under way for an occurrence that started before `started_before`."""
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT * FROM event_cards WHERE state IN ('open', 'started') AND starts_at < ?",
                (started_before,))).fetchall()
        return [dict(row) for row in rows]

    async def get_event_roles(self, event_id: int) -> list[tuple[str, int]]:
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT name, capacity FROM event_roles WHERE event_id = ? ORDER BY position", (event_id,))).fetchall()
        return [(row["name"], row["capacity"]) for row in rows]

    async def set_event_roles(self, event_id: int, roles: list[tuple[str, int]]) -> None:
        async with self.connect() as db:
            await db.execute("DELETE FROM event_roles WHERE event_id = ?", (event_id,))
            await db.executemany("INSERT INTO event_roles (event_id, position, name, capacity) VALUES (?, ?, ?, ?)",
                                 [(event_id, i, name, capacity) for i, (name, capacity) in enumerate(roles)])
            await db.commit()

    async def get_event_signups(self, card_id: int) -> list[dict[str, Any]]:
        """Everyone on a card, in the order they took their place."""
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT user_id, status, role, ship FROM event_signups WHERE card_id = ? ORDER BY queued, user_id",
                (card_id,))).fetchall()
        return [dict(row) for row in rows]

    async def save_event_signup(self, card_id: int, user_id: int, *, status: str, role: str | None,
                                queued: float, ship: Any = UNSET) -> None:
        """Put a member on a card with this status and role (their ship is kept unless given)."""
        async with self.connect() as db:
            if ship is UNSET:
                await db.execute(
                    """INSERT INTO event_signups (card_id, user_id, status, role, queued) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(card_id, user_id) DO UPDATE SET status = excluded.status, role = excluded.role,
                       queued = excluded.queued""", (card_id, user_id, status, role, queued))
            else:
                await db.execute(
                    """INSERT INTO event_signups (card_id, user_id, status, role, ship, queued) VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(card_id, user_id) DO UPDATE SET status = excluded.status, role = excluded.role,
                       ship = excluded.ship, queued = excluded.queued""", (card_id, user_id, status, role, ship, queued))
            await db.commit()

    async def set_event_signup_ship(self, card_id: int, user_id: int, ship: str | None) -> bool:
        async with self.connect() as db:
            cursor = await db.execute("UPDATE event_signups SET ship = ? WHERE card_id = ? AND user_id = ?",
                                      (ship, card_id, user_id))
            changed = cursor.rowcount == 1
            await db.commit()
        return changed

    async def set_event_signup_status(self, card_id: int, user_id: int, status: str, role: str | None) -> None:
        """Change status and role without losing the member's place in line (a move up from the wait
        list, a role the organizer took away)."""
        async with self.connect() as db:
            await db.execute("UPDATE event_signups SET status = ?, role = ? WHERE card_id = ? AND user_id = ?",
                             (status, role, card_id, user_id))
            await db.commit()

    async def delete_event_signup(self, card_id: int, user_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute("DELETE FROM event_signups WHERE card_id = ? AND user_id = ?", (card_id, user_id))
            removed = cursor.rowcount == 1
            await db.commit()
        return removed

    async def get_event_regulars(self, event_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT user_id, role, ship FROM event_regulars WHERE event_id = ? ORDER BY rowid", (event_id,))).fetchall()
        return [dict(row) for row in rows]

    async def set_event_regular(self, event_id: int, user_id: int, role: str | None, ship: str | None) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO event_regulars (event_id, user_id, role, ship) VALUES (?, ?, ?, ?)
                   ON CONFLICT(event_id, user_id) DO UPDATE SET role = excluded.role, ship = excluded.ship""",
                (event_id, user_id, role, ship))
            await db.commit()

    async def delete_event_regular(self, event_id: int, user_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute("DELETE FROM event_regulars WHERE event_id = ? AND user_id = ?", (event_id, user_id))
            removed = cursor.rowcount == 1
            await db.commit()
        return removed

    async def record_event_ship(self, user_id: int, ship: str) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO event_ship_history (user_id, ship, last_used) VALUES (?, ?, strftime('%Y-%m-%d %H:%M:%f'))
                   ON CONFLICT(user_id, ship) DO UPDATE SET last_used = excluded.last_used""", (user_id, ship))
            await db.commit()

    async def event_ship_history(self, user_id: int, limit: int = 20) -> list[str]:
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT ship FROM event_ship_history WHERE user_id = ? ORDER BY last_used DESC LIMIT ?",
                (user_id, limit))).fetchall()
        return [row["ship"] for row in rows]

    # -- voice ranks -----------------------------------------------------------

    async def credit_voice_minute(self, guild_id: int, day: str, credits: list[tuple[int, int]],
                                  cap_minutes: int) -> list[tuple[int, int, int]]:
        """One minute of voice for each (user_id, xp for the minute), in one transaction. A person
        already at `cap_minutes` for `day` gets nothing. Returns (user_id, xp before, xp after) for
        everyone credited."""
        if not credits:
            return []
        credited = []
        async with self.connect() as db:
            for user_id, xp in credits:
                row = await (await db.execute(
                    "SELECT minutes FROM voice_daily WHERE guild_id = ? AND user_id = ? AND day = ?",
                    (guild_id, user_id, day))).fetchone()
                if row is not None and row["minutes"] >= cap_minutes:
                    continue
                await db.execute(
                    """INSERT INTO voice_daily (guild_id, user_id, day, minutes, xp) VALUES (?, ?, ?, 1, ?)
                       ON CONFLICT(guild_id, user_id, day) DO UPDATE SET minutes = minutes + 1, xp = xp + excluded.xp""",
                    (guild_id, user_id, day, xp))
                await db.execute(
                    """INSERT INTO voice_members (guild_id, user_id, xp, minutes) VALUES (?, ?, ?, 1)
                       ON CONFLICT(guild_id, user_id) DO UPDATE SET xp = xp + excluded.xp, minutes = minutes + 1""",
                    (guild_id, user_id, xp))
                total = await (await db.execute(
                    "SELECT xp FROM voice_members WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))).fetchone()
                credited.append((user_id, total["xp"] - xp, total["xp"]))
            await db.commit()
        return credited

    # -- the Org Bank -------------------------------------------------------------

    async def get_bank_settings(self, guild_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            row = await (await db.execute("SELECT * FROM bank_settings WHERE guild_id = ?", (guild_id,))).fetchone()
        return dict(row) if row else None

    async def bank_guilds(self) -> list[dict[str, Any]]:
        """Every server whose Org Bank has a channel."""
        async with self.connect() as db:
            rows = await (await db.execute("SELECT * FROM bank_settings WHERE channel_id IS NOT NULL")).fetchall()
        return [dict(row) for row in rows]

    async def set_bank_channel(self, guild_id: int, channel_id: int) -> None:
        """A new channel forgets the old board (it's posted again there)."""
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO bank_settings (guild_id, channel_id) VALUES (?, ?)
                   ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id, board_message_id = NULL""",
                (guild_id, channel_id))
            await db.commit()

    async def set_bank_board(self, guild_id: int, message_id: int | None) -> None:
        async with self.connect() as db:
            await db.execute("UPDATE bank_settings SET board_message_id = ? WHERE guild_id = ?", (message_id, guild_id))
            await db.commit()

    async def claim_bank_weekly(self, guild_id: int, key: str) -> bool:
        """True once per `key` (the week): the caller posts that week's ledger."""
        async with self.connect() as db:
            cursor = await db.execute(
                "UPDATE bank_settings SET weekly_key = ? WHERE guild_id = ? AND (weekly_key IS NULL OR weekly_key != ?)",
                (key, guild_id, key))
            await db.commit()
        return cursor.rowcount > 0

    async def add_bank_entry(self, guild_id: int, kind: str, *, at: str, logged_by: int, amount: int,
                             member_id: int | None = None, items: str | None = None, run_kind: str | None = None,
                             note: str | None = None, crew: dict[int, bool] | None = None) -> int:
        """One ledger entry (and a run's crew: user_id -> led it), in one transaction. Its id."""
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO bank_entries (guild_id, kind, at, logged_by, member_id, amount, items, run_kind, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (guild_id, kind, at, logged_by, member_id, amount, items, run_kind, note))
            entry_id = cursor.lastrowid
            await db.executemany("INSERT INTO bank_crew (entry_id, user_id, lead) VALUES (?, ?, ?)",
                                 [(entry_id, uid, int(lead)) for uid, lead in (crew or {}).items()])
            await db.commit()
        return entry_id

    async def bank_entries(self, guild_id: int) -> list[dict[str, Any]]:
        """The whole ledger, oldest first; each entry's `crew` is user_id -> led it."""
        async with self.connect() as db:
            rows = [dict(r) for r in await (await db.execute(
                "SELECT * FROM bank_entries WHERE guild_id = ? ORDER BY at, id", (guild_id,))).fetchall()]
            crew = await (await db.execute(
                """SELECT c.entry_id, c.user_id, c.lead FROM bank_crew c JOIN bank_entries e ON e.id = c.entry_id
                   WHERE e.guild_id = ? ORDER BY c.lead DESC, c.rowid""", (guild_id,))).fetchall()
        by_entry: dict[int, dict[int, bool]] = {}
        for row in crew:
            by_entry.setdefault(row["entry_id"], {})[row["user_id"]] = bool(row["lead"])
        for row in rows:
            row["crew"] = by_entry.get(row["id"], {})
        return rows

    async def void_bank_entry(self, guild_id: int, entry_id: int, *, at: str, by: int, reason: str) -> bool:
        """Void an entry once; False when there's no such entry or it's already void."""
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE bank_entries SET voided_at = ?, voided_by = ?, void_reason = ?
                   WHERE guild_id = ? AND id = ? AND voided_at IS NULL""", (at, by, reason, guild_id, entry_id))
            await db.commit()
        return cursor.rowcount > 0

    async def claim_bank_rank(self, guild_id: int, user_id: int, index: int) -> bool:
        """Record `index` as the bank rank announced for this member if it's higher than the one
        recorded. True when this call raised it - only then is the rank-up announced."""
        async with self.connect() as db:
            cursor = await db.execute(
                """INSERT INTO bank_ranks (guild_id, user_id, rank_index) VALUES (?, ?, ?)
                   ON CONFLICT(guild_id, user_id) DO UPDATE SET rank_index = excluded.rank_index
                   WHERE bank_ranks.rank_index < excluded.rank_index""", (guild_id, user_id, index))
            await db.commit()
        return cursor.rowcount > 0

    async def bank_access_states(self, guild_id: int) -> dict[int, bool]:
        async with self.connect() as db:
            rows = await (await db.execute("SELECT user_id, access FROM bank_access WHERE guild_id = ?",
                                           (guild_id,))).fetchall()
        return {row["user_id"]: bool(row["access"]) for row in rows}

    async def set_bank_access_states(self, guild_id: int, states: dict[int, bool]) -> None:
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO bank_access (guild_id, user_id, access) VALUES (?, ?, ?)
                   ON CONFLICT(guild_id, user_id) DO UPDATE SET access = excluded.access""",
                [(guild_id, uid, int(access)) for uid, access in states.items()])
            await db.commit()

    async def recent_activity_minutes(self, guild_id: int, since_day: str, since_time: str) -> dict[int, int]:
        """Each member's minutes since then: voice with others (from `since_day`, 'YYYY-MM-DD') plus
        op time at ops that ended from `since_time` on."""
        totals: dict[int, int] = {}
        async with self.connect() as db:
            for row in await (await db.execute(
                    """SELECT user_id, SUM(minutes) AS minutes FROM voice_daily WHERE guild_id = ? AND day >= ?
                       GROUP BY user_id""", (guild_id, since_day))).fetchall():
                totals[row["user_id"]] = totals.get(row["user_id"], 0) + row["minutes"]
            for row in await (await db.execute(
                    """SELECT a.user_id, SUM(a.minutes) AS minutes FROM voice_op_attendance a
                       JOIN voice_ops o ON o.id = a.op_id WHERE o.guild_id = ? AND o.ended_at >= ?
                       GROUP BY a.user_id""", (guild_id, since_time))).fetchall():
                totals[row["user_id"]] = totals.get(row["user_id"], 0) + row["minutes"]
        return totals

    async def claim_voice_rank(self, guild_id: int, user_id: int, index: int, *, ops: bool = False) -> bool:
        """Record `index` as this person's announced rank (or op rank) if it's higher than the one
        recorded. True when this call raised it - only then is the rank-up announced."""
        column = "op_rank_index" if ops else "rank_index"
        async with self.connect() as db:
            cursor = await db.execute(
                f"UPDATE voice_members SET {column} = ? WHERE guild_id = ? AND user_id = ? AND {column} < ?",
                (index, guild_id, user_id, index))
            await db.commit()
        return cursor.rowcount > 0

    async def get_voice_member(self, guild_id: int, user_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT * FROM voice_members WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))).fetchone()
        return dict(row) if row else None

    async def get_voice_members(self, guild_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            rows = await (await db.execute("SELECT * FROM voice_members WHERE guild_id = ?", (guild_id,))).fetchall()
        return [dict(row) for row in rows]

    async def voice_totals_since(self, guild_id: int, since: str | None) -> list[dict[str, Any]]:
        """Everyone's XP and minutes from `since` (a UTC day, inclusive; None for all time), most
        XP first."""
        async with self.connect() as db:
            rows = await (await db.execute(
                """SELECT user_id, SUM(xp) AS xp, SUM(minutes) AS minutes FROM voice_daily
                   WHERE guild_id = ? AND day >= ? GROUP BY user_id HAVING SUM(xp) > 0
                   ORDER BY SUM(xp) DESC, user_id""", (guild_id, since or ""))).fetchall()
        return [dict(row) for row in rows]

    async def load_op_session(self, guild_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            row = await (await db.execute("SELECT * FROM voice_op_session WHERE guild_id = ?", (guild_id,))).fetchone()
        return dict(row) if row else None

    async def save_op_session(self, guild_id: int, session: dict[str, Any] | None) -> None:
        """The op in progress (started_at, minutes, quiet, present as JSON, updated_at - the minute
        it was saved, by the cog's clock), or None once over."""
        async with self.connect() as db:
            if session is None:
                await db.execute("DELETE FROM voice_op_session WHERE guild_id = ?", (guild_id,))
            else:
                await db.execute(
                    """INSERT INTO voice_op_session (guild_id, started_at, minutes, quiet, present, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(guild_id) DO UPDATE SET started_at = excluded.started_at,
                           minutes = excluded.minutes, quiet = excluded.quiet, present = excluded.present,
                           updated_at = excluded.updated_at""",
                    (guild_id, session["started_at"], session["minutes"], session["quiet"], session["present"],
                     session["updated_at"]))
            await db.commit()

    async def record_op(self, guild_id: int, started_at: str, ended_at: str, minutes: int,
                        attendees: dict[int, int], *, card_id: int | None = None,
                        present: dict[int, int] | None = None) -> list[tuple[int, int]]:
        """Log an op that ended, in one transaction with clearing the saved session - or, with
        `card_id`, with marking that event card credited. Everyone `present` (user_id -> minutes
        there; default the attendees) gets those minutes of op time; each of `attendees` also
        gets an op attended. An op that overlaps one already logged is often the same op (an op in
        Ops is often an event card's op too): its time counts only past what they were credited
        there, and it isn't counted as a second op. Returns (user_id, op minutes now) for everyone
        credited anything."""
        present = dict(attendees) if present is None else present
        counted = []
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            if card_id is not None:
                row = await (await db.execute("SELECT ops_credited FROM event_cards WHERE card_id = ?",
                                              (card_id,))).fetchone()
                if row is None or row["ops_credited"]:
                    await db.rollback()
                    return []
                await db.execute("UPDATE event_cards SET ops_credited = 1 WHERE card_id = ?", (card_id,))
            already = {row["user_id"]: (row["minutes"], row["counted"]) for row in await (await db.execute(
                """SELECT a.user_id, SUM(a.minutes) AS minutes, MAX(a.counted) AS counted
                   FROM voice_op_attendance a JOIN voice_ops o ON o.id = a.op_id
                   WHERE o.guild_id = ? AND o.started_at < ? AND o.ended_at > ? GROUP BY a.user_id""",
                (guild_id, ended_at, started_at))).fetchall()}
            cursor = await db.execute(
                "INSERT INTO voice_ops (guild_id, started_at, ended_at, minutes, card_id, sign_ups_only) "
                "VALUES (?, ?, ?, ?, ?, ?)", (guild_id, started_at, ended_at, minutes, card_id, int(card_id is not None)))
            for user_id, there in sorted(present.items()):
                had_minutes, had_op = already.get(user_id, (0, 0))
                gained = max(0, there - had_minutes)
                op = int(user_id in attendees and not had_op)
                if not gained and not op:
                    continue
                await db.execute(
                    "INSERT INTO voice_op_attendance (op_id, user_id, minutes, counted) VALUES (?, ?, ?, ?)",
                    (cursor.lastrowid, user_id, gained, op))
                await db.execute(
                    """INSERT INTO voice_members (guild_id, user_id, ops, op_minutes) VALUES (?, ?, ?, ?)
                       ON CONFLICT(guild_id, user_id) DO UPDATE SET ops = ops + excluded.ops,
                           op_minutes = op_minutes + excluded.op_minutes""", (guild_id, user_id, op, gained))
                row = await (await db.execute(
                    "SELECT op_minutes FROM voice_members WHERE guild_id = ? AND user_id = ?",
                    (guild_id, user_id))).fetchone()
                counted.append((user_id, row["op_minutes"]))
            if card_id is None:
                await db.execute("DELETE FROM voice_op_session WHERE guild_id = ?", (guild_id,))
            await db.commit()
        return counted

    async def event_cards_to_credit(self, guild_id: int, now_ts: int) -> list[dict[str, Any]]:
        """Event cards whose op has begun and whose attendees' Ops ranks aren't credited yet
        (cancelled ones never are); the caller keeps those no longer running."""
        async with self.connect() as db:
            rows = await (await db.execute(
                """SELECT * FROM event_cards WHERE guild_id = ? AND ops_credited = 0 AND state != 'cancelled'
                   AND starts_at <= ? ORDER BY starts_at""", (guild_id, now_ts))).fetchall()
        return [dict(row) for row in rows]

    async def event_attendees(self, card_id: int, min_minutes: int) -> dict[int, int]:
        """Who came to an event card's op: user_id -> minutes, for those there at least `min_minutes`."""
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT user_id, minutes FROM event_attendance WHERE card_id = ? AND minutes >= ?",
                (card_id, min_minutes))).fetchall()
        return {row["user_id"]: row["minutes"] for row in rows}

    async def get_anniversary_opt_outs(self, guild_id: int) -> set[int]:
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT user_id FROM anniversary_opt_outs WHERE guild_id = ?", (guild_id,))).fetchall()
        return {row["user_id"] for row in rows}

    async def set_welcome_back_opt_out(self, guild_id: int, user_id: int, opted_out: bool) -> None:
        async with self.connect() as db:
            if opted_out:
                await db.execute("INSERT OR IGNORE INTO welcome_back_opt_outs (guild_id, user_id) VALUES (?, ?)",
                                 (guild_id, user_id))
            else:
                await db.execute("DELETE FROM welcome_back_opt_outs WHERE guild_id = ? AND user_id = ?",
                                 (guild_id, user_id))
            await db.commit()

    async def welcome_back_opted_out(self, guild_id: int, user_id: int) -> bool:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT 1 FROM welcome_back_opt_outs WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id))).fetchone()
        return row is not None

    async def voice_history_start(self, guild_id: int) -> str | None:
        """The first day voice ranks recorded anyone's voice time ('YYYY-MM-DD'), None before any."""
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT MIN(day) AS day FROM voice_daily WHERE guild_id = ?", (guild_id,))).fetchone()
        return row["day"] if row else None

    async def get_managed_roles(self, guild_id: int) -> dict[str, int]:
        """The role ids the bot remembers for its own roles, by its name for each."""
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT name, role_id FROM managed_roles WHERE guild_id = ?", (guild_id,))).fetchall()
        return {row["name"]: row["role_id"] for row in rows}

    async def save_managed_role(self, guild_id: int, name: str, role_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO managed_roles (guild_id, name, role_id) VALUES (?, ?, ?)
                   ON CONFLICT(guild_id, name) DO UPDATE SET role_id = excluded.role_id""",
                (guild_id, name, role_id))
            await db.commit()

    async def get_blueprint_refs(self) -> list[BlueprintRef]:
        """Every distinct blueprint any stored mission can award - the autocomplete/matching universe."""
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT DISTINCT blueprint_uuid, blueprint_name FROM blueprint_pool_entries ORDER BY blueprint_name, blueprint_uuid"
            )
            return [BlueprintRef(row["blueprint_uuid"], row["blueprint_name"]) for row in await cursor.fetchall()]

    async def get_blueprint_missions(self, blueprint_uuids: list[str]) -> list[BlueprintMission]:
        """Every stored mission whose pool contains any of `blueprint_uuids`, each with its FULL pool
        (pool size and composition matter for telling look-alike contracts apart)."""
        if not blueprint_uuids:
            return []
        marks = ",".join("?" for _ in blueprint_uuids)
        async with self.connect() as db:
            cursor = await db.execute(
                f"SELECT DISTINCT mission_uuid FROM blueprint_pool_entries WHERE blueprint_uuid IN ({marks})",
                blueprint_uuids,
            )
            mission_ids = [row["mission_uuid"] for row in await cursor.fetchall()]
            missions: list[BlueprintMission] = []
            # SQLite's default variable cap is 999; chunk so a very common blueprint can't exceed it.
            for start in range(0, len(mission_ids), 500):
                chunk = mission_ids[start:start + 500]
                chunk_marks = ",".join("?" for _ in chunk)
                pool_rows = await (await db.execute(
                    f"""SELECT mission_uuid, blueprint_uuid, blueprint_name FROM blueprint_pool_entries
                        WHERE mission_uuid IN ({chunk_marks}) ORDER BY blueprint_name, blueprint_uuid""",
                    chunk,
                )).fetchall()
                pools: dict[str, list[BlueprintRef]] = {}
                for row in pool_rows:
                    pools.setdefault(row["mission_uuid"], []).append(BlueprintRef(row["blueprint_uuid"], row["blueprint_name"]))
                mission_rows = await (await db.execute(
                    f"SELECT * FROM blueprint_missions WHERE mission_uuid IN ({chunk_marks})", chunk,
                )).fetchall()
                for row in mission_rows:
                    missions.append(BlueprintMission(
                        uuid=row["mission_uuid"], title=row["title"], giver=row["giver"],
                        debug_name=row["debug_name"], rank_name=row["rank_name"], rank_index=row["rank_index"],
                        reputation=row["reputation"], star_systems=tuple(json.loads(row["star_systems"] or "[]")),
                        illegal=bool(row["illegal"]), reward_scope=row["reward_scope"],
                        game_version=row["game_version"], pool=tuple(pools.get(row["mission_uuid"], ())),
                    ))
        return sorted(missions, key=lambda m: (m.giver.lower(), m.title.lower(), m.uuid))

    # -- Blueprint shopping plans: immutable per-add snapshots, owner/guild scoped --

    async def add_blueprint_plan(self, user_id: int, guild_id: int, request_id: str, plan: dict) -> None:
        payload = json.dumps(plan, allow_nan=False, sort_keys=True)
        async with self.connect() as db:
            await db.execute(
                "INSERT OR IGNORE INTO blueprint_shopping_entries (user_id, guild_id, request_id, plan_json) VALUES (?, ?, ?, ?)",
                (user_id, guild_id, request_id, payload),
            )
            await db.commit()

    async def get_blueprint_plans(self, user_id: int, guild_id: int) -> list[dict]:
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT id, plan_json FROM blueprint_shopping_entries WHERE user_id=? AND guild_id=? ORDER BY id",
                (user_id, guild_id),
            )).fetchall()
        return [{"id": row["id"], "plan": json.loads(row["plan_json"])} for row in rows]

    async def remove_blueprint_plan(self, user_id: int, guild_id: int, entry_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "DELETE FROM blueprint_shopping_entries WHERE user_id=? AND guild_id=? AND id=?",
                (user_id, guild_id, entry_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def clear_blueprint_plans(self, user_id: int, guild_id: int) -> None:
        async with self.connect() as db:
            await db.execute("DELETE FROM blueprint_shopping_entries WHERE user_id=? AND guild_id=?", (user_id, guild_id))
            await db.commit()

    async def get_blueprint_thread(self, user_id: int, guild_id: int) -> dict | None:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT * FROM blueprint_shopping_threads WHERE user_id=? AND guild_id=?", (user_id, guild_id),
            )).fetchone()
            return dict(row) if row else None

    async def get_blueprint_thread_owner(self, thread_id: int) -> dict | None:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT * FROM blueprint_shopping_threads WHERE thread_id=?", (thread_id,),
            )).fetchone()
            return dict(row) if row else None

    async def set_blueprint_thread(self, user_id: int, guild_id: int, thread_id: int, message_id: int | None) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO blueprint_shopping_threads (user_id, guild_id, thread_id, message_id) VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id, guild_id) DO UPDATE SET thread_id=excluded.thread_id, message_id=excluded.message_id""",
                (user_id, guild_id, thread_id, message_id),
            )
            await db.commit()

    async def delete_blueprint_thread(self, user_id: int, guild_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                "DELETE FROM blueprint_shopping_threads WHERE user_id=? AND guild_id=?", (user_id, guild_id),
            )
            await db.commit()

    async def replace_ship_parts_reference(self, id_vehicle: int, vehicle_name: str, ports: list[dict]) -> None:
        """Wholesale replace one ship's port rows in one transaction - never a patch-in-place,
        so a failed or partial collector run for this ship can't leave a half-old, half-new
        mix. Each port dict needs name/port_type/size_min/size_max and optionally
        accepts_guns, port_tags and required_tags (lists), editable, and equipped_uuid
        (matches bot.uex.ship_parts.ShipPort's fields)."""
        async with self.connect() as db:
            await db.execute("DELETE FROM ship_parts_reference WHERE id_vehicle=?", (id_vehicle,))
            await db.executemany(
                """INSERT INTO ship_parts_reference
                   (id_vehicle, vehicle_name, port_name, port_type, size_min, size_max, accepts_guns, port_tags,
                    editable, required_tags, equipped_uuid)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (id_vehicle, vehicle_name, port["name"], port["port_type"], port["size_min"], port["size_max"],
                     1 if port.get("accepts_guns") else 0, " ".join(port.get("port_tags") or []),
                     0 if port.get("editable") is False else 1, " ".join(port.get("required_tags") or []),
                     port.get("equipped_uuid") or "")
                    for port in ports
                ],
            )
            await db.commit()

    async def mark_ship_parts_refreshed(self, id_vehicle: int, port_count: int) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO ship_parts_reference_status (id_vehicle, refreshed_at, port_count)
                   VALUES (?, datetime('now'), ?)
                   ON CONFLICT(id_vehicle) DO UPDATE SET refreshed_at=excluded.refreshed_at,
                                                         port_count=excluded.port_count""",
                (id_vehicle, port_count),
            )
            await db.commit()

    async def get_fresh_ship_parts_vehicles(self, max_age_hours: float) -> set[int]:
        """Ships whose slots the wiki was asked about within the last max_age_hours."""
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT id_vehicle FROM ship_parts_reference_status WHERE refreshed_at > datetime('now', ?)",
                (f"-{max_age_hours} hours",),
            )).fetchall()
            return {row[0] for row in rows}

    async def get_ship_parts_reference(self, id_vehicle: int) -> list[dict]:
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT * FROM ship_parts_reference WHERE id_vehicle=? ORDER BY port_name", (id_vehicle,),
            )).fetchall()
            return [dict(row) for row in rows]

    async def set_ship_parts_entry(
        self, user_id: int, guild_id: int, id_vehicle: int, vehicle_name: str, category: str,
        port_name: str, id_item: int, item_name: str, id_terminal: int | None, terminal_name: str | None,
        price_buy: float | None, locked_at: str,
    ) -> None:
        """Locks in one physical slot's part for (user, guild, ship, category, port_name) -
        replaces any previously locked part for that same slot rather than accumulating
        duplicates. Keyed on port_name (not just category) since a ship can have multiple
        independent slots in the same category, e.g. two differently-sized turrets."""
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO ship_parts_shopping_entries
                   (user_id, guild_id, id_vehicle, vehicle_name, category, port_name, id_item,
                    item_name, id_terminal, terminal_name, price_buy, locked_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(user_id, guild_id, id_vehicle, category, port_name) DO UPDATE SET
                       id_item=excluded.id_item, item_name=excluded.item_name,
                       id_terminal=excluded.id_terminal, terminal_name=excluded.terminal_name,
                       price_buy=excluded.price_buy, locked_at=excluded.locked_at""",
                (user_id, guild_id, id_vehicle, vehicle_name, category, port_name, id_item, item_name,
                 id_terminal, terminal_name, price_buy, locked_at),
            )
            await db.commit()

    async def get_ship_parts_entries(self, user_id: int, guild_id: int) -> list[dict]:
        async with self.connect() as db:
            rows = await (await db.execute(
                """SELECT * FROM ship_parts_shopping_entries WHERE user_id=? AND guild_id=?
                   ORDER BY vehicle_name, category, port_name""",
                (user_id, guild_id),
            )).fetchall()
            return [dict(row) for row in rows]

    async def clear_ship_parts_entries(self, user_id: int, guild_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                "DELETE FROM ship_parts_shopping_entries WHERE user_id=? AND guild_id=?", (user_id, guild_id),
            )
            await db.commit()

    async def remove_ship_parts_entry(
        self, user_id: int, guild_id: int, id_vehicle: int, category: str, port_name: str,
    ) -> None:
        """Removes one locked-in slot without touching the rest of the list - the same
        composite primary key set_ship_parts_entry keys its own upsert on."""
        async with self.connect() as db:
            await db.execute(
                """DELETE FROM ship_parts_shopping_entries
                   WHERE user_id=? AND guild_id=? AND id_vehicle=? AND category=? AND port_name=?""",
                (user_id, guild_id, id_vehicle, category, port_name),
            )
            await db.commit()

    async def get_ship_parts_thread(self, user_id: int, guild_id: int) -> dict | None:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT * FROM ship_parts_shopping_threads WHERE user_id=? AND guild_id=?", (user_id, guild_id),
            )).fetchone()
            return dict(row) if row else None

    async def get_ship_parts_thread_owner(self, thread_id: int) -> dict | None:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT * FROM ship_parts_shopping_threads WHERE thread_id=?", (thread_id,),
            )).fetchone()
            return dict(row) if row else None

    async def set_ship_parts_thread(self, user_id: int, guild_id: int, thread_id: int, message_id: int | None) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO ship_parts_shopping_threads (user_id, guild_id, thread_id, message_id) VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id, guild_id) DO UPDATE SET thread_id=excluded.thread_id, message_id=excluded.message_id""",
                (user_id, guild_id, thread_id, message_id),
            )
            await db.commit()

    async def delete_ship_parts_thread(self, user_id: int, guild_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                "DELETE FROM ship_parts_shopping_threads WHERE user_id=? AND guild_id=?", (user_id, guild_id),
            )
            await db.commit()

    async def record_command_usage(self, command_name: str, user_id: int, username: str) -> None:
        """Best-effort usage counter for /command-usage - see command_usage_by_user's own
        schema comment for why this is one aggregated row per (command, user), not a
        per-invocation log. Deliberately records the raw user_id and nothing about
        "ownership" - excluding the bot owner's own testing from a real-usage report is
        get_command_usage_stats' job at read time, not this method's. username is
        overwritten on every call (not set-once), so it always reflects the user's current
        display name as of their last use of THIS command."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO command_usage_by_user (command_name, user_id, username, use_count, last_used_at)
                   VALUES (?, ?, ?, 1, ?)
                   ON CONFLICT(command_name, user_id) DO UPDATE SET
                       username = excluded.username,
                       use_count = use_count + 1,
                       last_used_at = excluded.last_used_at""",
                (command_name, user_id, username, now),
            )
            await db.commit()

    async def get_command_users(self, command_name: str, owner_ids: set[int]) -> list[dict[str, Any]]:
        """Who has actually run this specific command (owner_ids excluded), ranked by use
        count - the per-command drill-down /command-usage's command option shows, meant for
        picking real users to reach out to for feedback, not just seeing a count."""
        owner_ids = owner_ids or set()
        # Built conditionally, never as a NULL placeholder - audit-confirmed defect.
        # SQLite evaluates `x NOT IN (NULL)` as NULL for every row (never true), so
        # `placeholders = ... or "NULL"` used to silently turn an empty owner_ids (reachable
        # via this command's own autocomplete callback before bot.is_owner() has ever run
        # and populated owner_id/owner_ids) into "match nobody" instead of "nobody to
        # exclude, everyone is real."
        if owner_ids:
            placeholders = ",".join("?" for _ in owner_ids)
            exclude_clause = f"AND user_id NOT IN ({placeholders})"
            params: tuple = (command_name, *owner_ids)
        else:
            exclude_clause = ""
            params = (command_name,)
        async with self.connect() as db:
            rows = await (await db.execute(
                f"""SELECT user_id, username, use_count, last_used_at
                    FROM command_usage_by_user
                    WHERE command_name = ? {exclude_clause}
                    ORDER BY use_count DESC, last_used_at DESC""",
                params,
            )).fetchall()
            return [dict(row) for row in rows]

    async def get_real_command_usage(self, owner_ids: set[int]) -> list[dict[str, Any]]:
        """Every (command, user) row except owner_ids' - other players' usage, which is all
        /command-usage's report shows (the owner asked for that alone, 2026-10-06). One
        query rather than get_command_users per command: a row written before usernames were
        tracked borrows the same player's name from another command's row."""
        owner_ids = owner_ids or set()
        # Built conditionally, never as a NULL placeholder - see get_command_users.
        if owner_ids:
            exclude_clause = f"WHERE user_id NOT IN ({','.join('?' for _ in owner_ids)})"
            params: tuple = tuple(owner_ids)
        else:
            exclude_clause, params = "", ()
        async with self.connect() as db:
            rows = await (await db.execute(
                f"""SELECT command_name, user_id, username, use_count, last_used_at
                    FROM command_usage_by_user {exclude_clause}""",
                params,
            )).fetchall()
            return [dict(row) for row in rows]

    async def get_command_usage_stats(self, owner_ids: set[int]) -> list[dict[str, Any]]:
        """One row per command: total_count/owner_count/last_used_at across every user, plus
        the same three figures with owner_ids excluded (real_count/last_used_excluding_owner_at)
        and distinct_real_users - how many non-owner users have ever run it at all, the
        clearest single "is anyone actually using this" signal for trimming. owner_ids is a
        set (not a single id) to cover a team-owned Discord application, where discord.py
        populates bot.owner_ids instead of a single bot.owner_id - see UexBot.is_owner."""
        owner_ids = owner_ids or set()
        async with self.connect() as db:
            if owner_ids:
                # Built conditionally, never as a NULL placeholder - see get_command_users'
                # own comment for why `placeholders = ... or "NULL"` was a real bug
                # (`x NOT IN (NULL)` is NULL, never true, for every row in SQLite).
                placeholders = ",".join("?" for _ in owner_ids)
                cursor = await db.execute(
                    f"""SELECT command_name,
                               SUM(use_count) AS total_count,
                               SUM(CASE WHEN user_id IN ({placeholders}) THEN use_count ELSE 0 END) AS owner_count,
                               MAX(last_used_at) AS last_used_at,
                               MAX(CASE WHEN user_id NOT IN ({placeholders}) THEN last_used_at END)
                                   AS last_used_excluding_owner_at,
                               COUNT(DISTINCT CASE WHEN user_id NOT IN ({placeholders}) THEN user_id END)
                                   AS distinct_real_users
                        FROM command_usage_by_user
                        GROUP BY command_name
                        ORDER BY (SUM(use_count) - SUM(CASE WHEN user_id IN ({placeholders}) THEN use_count ELSE 0 END)) DESC,
                                 command_name""",
                    (*owner_ids, *owner_ids, *owner_ids, *owner_ids),
                )
            else:
                # No owner id known yet (reachable via this command's own autocomplete
                # callback before bot.is_owner() has ever run and populated owner_id/
                # owner_ids) - nobody to exclude, so every user counts as real.
                cursor = await db.execute(
                    """SELECT command_name,
                              SUM(use_count) AS total_count,
                              0 AS owner_count,
                              MAX(last_used_at) AS last_used_at,
                              MAX(last_used_at) AS last_used_excluding_owner_at,
                              COUNT(DISTINCT user_id) AS distinct_real_users
                       FROM command_usage_by_user
                       GROUP BY command_name
                       ORDER BY SUM(use_count) DESC, command_name"""
                )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    # -- server analytics ------------------------------------------------------

    async def analytics_start(self, guild_id: int, now: str) -> dict[str, Any]:
        """The guild's analytics state, starting it (tracking from `now`) the first time, and
        naming the recruiting invites the first time too (an existing name is never replaced)."""
        async with self.connect() as db:
            await db.execute("INSERT OR IGNORE INTO analytics_state (guild_id, tracking_since) VALUES (?, ?)",
                             (guild_id, now))
            await db.executemany("INSERT OR IGNORE INTO invite_labels (code, label) VALUES (?, ?)",
                                 list(DEFAULT_INVITE_LABELS.items()))
            await db.commit()
            row = await (await db.execute("SELECT * FROM analytics_state WHERE guild_id = ?", (guild_id,))).fetchone()
        return dict(row)

    async def mark_active_day(self, guild_id: int, user_id: int, day: str) -> None:
        async with self.connect() as db:
            await db.execute("INSERT OR IGNORE INTO member_active_days (guild_id, user_id, day) VALUES (?, ?, ?)",
                             (guild_id, user_id, day))
            await db.commit()

    async def add_activity_counts(self, guild_id: int, hours: dict[str, tuple[int, ...]],
                                  channels: dict[tuple[int, str], int]) -> None:
        """Add to the server totals: hour -> (posts, voice minutes[, new members' posts, their voice
        minutes]); (channel_id, day) -> posts."""
        rows = []
        for hour, counts in hours.items():
            messages, minutes, new_messages, new_minutes = (*counts, 0, 0)[:4]
            rows.append((guild_id, hour, messages, minutes, new_messages, new_minutes))
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO activity_hours (guild_id, hour, messages, voice_minutes, new_messages, new_voice_minutes)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(guild_id, hour) DO UPDATE SET messages = messages + excluded.messages,
                       voice_minutes = voice_minutes + excluded.voice_minutes,
                       new_messages = new_messages + excluded.new_messages,
                       new_voice_minutes = new_voice_minutes + excluded.new_voice_minutes""", rows)
            await db.executemany(
                """INSERT INTO channel_days (guild_id, channel_id, day, messages) VALUES (?, ?, ?, ?)
                   ON CONFLICT(guild_id, channel_id, day) DO UPDATE SET messages = messages + excluded.messages""",
                [(guild_id, cid, day, count) for (cid, day), count in channels.items()])
            await db.commit()

    async def seed_analytics_history(self, guild_id: int, days: set[tuple[int, str]], hours: dict[str, int],
                                     channels: dict[tuple[int, str], int]) -> bool:
        """What the one-time read of chat before tracking began found, in one transaction with
        marking it read - so a read cut short by a restart writes nothing and runs again. False if
        it had already been recorded."""
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await (await db.execute("SELECT history_read_at FROM analytics_state WHERE guild_id = ?",
                                          (guild_id,))).fetchone()
            if row is None or row["history_read_at"] is not None:
                await db.rollback()
                return False
            await db.executemany("INSERT OR IGNORE INTO member_active_days (guild_id, user_id, day) VALUES (?, ?, ?)",
                                 [(guild_id, uid, day) for uid, day in days])
            await db.executemany(
                """INSERT INTO activity_hours (guild_id, hour, messages) VALUES (?, ?, ?)
                   ON CONFLICT(guild_id, hour) DO UPDATE SET messages = messages + excluded.messages""",
                [(guild_id, hour, count) for hour, count in hours.items()])
            await db.executemany(
                """INSERT INTO channel_days (guild_id, channel_id, day, messages) VALUES (?, ?, ?, ?)
                   ON CONFLICT(guild_id, channel_id, day) DO UPDATE SET messages = messages + excluded.messages""",
                [(guild_id, cid, day, count) for (cid, day), count in channels.items()])
            await db.execute("UPDATE analytics_state SET history_read_at = datetime('now') WHERE guild_id = ?",
                             (guild_id,))
            await db.commit()
        return True

    async def record_member_movement(self, guild_id: int, user_id: int, kind: str, at: str,
                                     invite_code: str | None = None, inviter_id: int | None = None) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO member_movements (guild_id, user_id, kind, at, invite_code, inviter_id)
                   VALUES (?, ?, ?, ?, ?, ?)""", (guild_id, user_id, kind, at, invite_code, inviter_id))
            await db.commit()

    async def last_join(self, guild_id: int, user_id: int) -> dict[str, Any] | None:
        """A member's latest recorded join (when, the invite, who made it), or None."""
        async with self.connect() as db:
            row = await (await db.execute(
                """SELECT at, invite_code, inviter_id FROM member_movements
                   WHERE guild_id = ? AND user_id = ? AND kind = 'join' ORDER BY at DESC, id DESC LIMIT 1""",
                (guild_id, user_id))).fetchone()
        return dict(row) if row else None

    async def get_join_cards_channel(self, guild_id: int) -> int | None:
        """Where join and leave cards go: None for the default (#staff), 0 for off."""
        async with self.connect() as db:
            row = await (await db.execute("SELECT join_cards_channel_id FROM analytics_state WHERE guild_id = ?",
                                          (guild_id,))).fetchone()
        return row["join_cards_channel_id"] if row else None

    async def set_join_cards_channel(self, guild_id: int, channel_id: int | None) -> None:
        async with self.connect() as db:
            await db.execute("UPDATE analytics_state SET join_cards_channel_id = ? WHERE guild_id = ?",
                             (channel_id, guild_id))
            await db.commit()

    async def get_invite_labels(self) -> dict[str, str]:
        async with self.connect() as db:
            rows = await (await db.execute("SELECT code, label FROM invite_labels")).fetchall()
        return {row["code"]: row["label"] for row in rows}

    async def set_invite_label(self, code: str, label: str) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO invite_labels (code, label) VALUES (?, ?)
                   ON CONFLICT(code) DO UPDATE SET label = excluded.label""", (code, label))
            await db.commit()

    async def credit_event_minute(self, card_id: int, user_ids: list[int]) -> None:
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO event_attendance (card_id, user_id, minutes) VALUES (?, ?, 1)
                   ON CONFLICT(card_id, user_id) DO UPDATE SET minutes = minutes + 1""",
                [(card_id, uid) for uid in user_ids])
            await db.commit()

    async def add_event_xp(self, card_id: int, earned: list[tuple[int, int]]) -> None:
        """Add each (user_id, xp) earned this minute at an event to its recap's totals."""
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO event_xp (card_id, user_id, xp) VALUES (?, ?, ?)
                   ON CONFLICT(card_id, user_id) DO UPDATE SET xp = xp + excluded.xp""",
                [(card_id, uid, xp) for uid, xp in earned])
            await db.commit()

    async def event_xp(self, card_id: int) -> dict[int, int]:
        async with self.connect() as db:
            rows = await (await db.execute("SELECT user_id, xp FROM event_xp WHERE card_id = ?",
                                           (card_id,))).fetchall()
        return {row["user_id"]: row["xp"] for row in rows}

    async def claim_event_recap(self, card_id: int) -> bool:
        """True once per card: the caller posts its XP recap."""
        async with self.connect() as db:
            cursor = await db.execute("UPDATE event_cards SET xp_recapped = 1 WHERE card_id = ? AND xp_recapped = 0",
                                      (card_id,))
            await db.commit()
        return cursor.rowcount > 0

    async def record_event_interest(self, card_id: int, interested: int) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO event_interest (card_id, interested) VALUES (?, ?)
                   ON CONFLICT(card_id) DO UPDATE SET interested = MAX(interested, excluded.interested)""",
                (card_id, interested))
            await db.commit()

    async def claim_analytics_report(self, guild_id: int, month: str) -> bool:
        """Claim the monthly report for `month` ('YYYY-MM'), once: False if it's already been."""
        async with self.connect() as db:
            cursor = await db.execute(
                """UPDATE analytics_state SET last_report_month = ?
                   WHERE guild_id = ? AND (last_report_month IS NULL OR last_report_month < ?)""",
                (month, guild_id, month))
            await db.commit()
        return cursor.rowcount == 1

    async def record_moderation_actions(self, guild_id: int, actions: list[tuple], *,
                                        read_from: str | None = None, checked_at: str | None = None) -> None:
        """Audit log entries as (entry_id, kind, at, count, moderator_id, by_bot, target_id). An entry
        seen again keeps the higher count (Discord adds quick deletes to one entry). `read_from`
        records how far back the first read of the audit log went."""
        async with self.connect() as db:
            await db.executemany(
                """INSERT INTO moderation_actions (entry_id, guild_id, kind, at, count, moderator_id, by_bot, target_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(entry_id) DO UPDATE SET count = MAX(count, excluded.count)""",
                [(entry_id, guild_id, kind, at, count, moderator, int(bot), target)
                 for entry_id, kind, at, count, moderator, bot, target in actions])
            if read_from is not None:
                await db.execute(
                    "UPDATE analytics_state SET audit_read_from = ? WHERE guild_id = ? AND audit_read_from IS NULL",
                    (read_from, guild_id))
            if checked_at is not None:
                await db.execute("UPDATE analytics_state SET audit_checked_at = ? WHERE guild_id = ?",
                                 (checked_at, guild_id))
            await db.commit()

    async def voice_day_pairs(self, guild_id: int, since_day: str) -> set[tuple[int, str]]:
        async with self.connect() as db:
            rows = await (await db.execute(
                "SELECT user_id, day FROM voice_daily WHERE guild_id = ? AND day >= ?", (guild_id, since_day))).fetchall()
        return {(row["user_id"], row["day"]) for row in rows}

    async def remove_system_posts(self, guild_id: int, days: set[tuple[int, str]], hours: dict[str, int],
                                  new_hours: dict[str, int], channels: dict[tuple[int, str], int]) -> bool:
        """Take system messages back out of the counts, once (with the done mark, in one
        transaction): member-days that were only that, and their hour and channel totals."""
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await (await db.execute("SELECT system_cleaned_at FROM analytics_state WHERE guild_id = ?",
                                          (guild_id,))).fetchone()
            if row is None or row["system_cleaned_at"] is not None:
                await db.rollback()
                return False
            await db.executemany("DELETE FROM member_active_days WHERE guild_id = ? AND user_id = ? AND day = ?",
                                 [(guild_id, uid, day) for uid, day in days])
            await db.executemany(
                """UPDATE activity_hours SET messages = MAX(0, messages - ?), new_messages = MAX(0, new_messages - ?)
                   WHERE guild_id = ? AND hour = ?""",
                [(hours.get(hour, 0), new_hours.get(hour, 0), guild_id, hour) for hour in set(hours) | set(new_hours)])
            await db.executemany(
                "UPDATE channel_days SET messages = MAX(0, messages - ?) WHERE guild_id = ? AND channel_id = ? AND day = ?",
                [(count, guild_id, cid, day) for (cid, day), count in channels.items()])
            await db.execute("UPDATE analytics_state SET system_cleaned_at = datetime('now') WHERE guild_id = ?",
                             (guild_id,))
            await db.commit()
        return True

    async def mark_new_member_contacted(self, guild_id: int, user_id: int, by_id: int, at: str) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO new_member_contacts (guild_id, user_id, by_id, at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(guild_id, user_id) DO UPDATE SET by_id = excluded.by_id, at = excluded.at""",
                (guild_id, user_id, by_id, at))
            await db.commit()

    async def new_member_week(self, guild_id: int) -> str | None:
        """The week the weekly new-member note last went (claimed), or None."""
        async with self.connect() as db:
            row = await (await db.execute("SELECT last_weekly FROM new_member_state WHERE guild_id = ?",
                                          (guild_id,))).fetchone()
        return row["last_weekly"] if row else None

    async def release_new_member_week(self, guild_id: int, week: str, previous: str | None) -> None:
        """Undo a claim whose DM didn't go, so the next hourly check tries again."""
        async with self.connect() as db:
            await db.execute("UPDATE new_member_state SET last_weekly = ? WHERE guild_id = ? AND last_weekly = ?",
                             (previous, guild_id, week))
            await db.commit()

    async def claim_new_member_week(self, guild_id: int, week: str) -> bool:
        """Claim the weekly note for `week`, once: False if it's already gone."""
        async with self.connect() as db:
            await db.execute("INSERT OR IGNORE INTO new_member_state (guild_id) VALUES (?)", (guild_id,))
            cursor = await db.execute(
                """UPDATE new_member_state SET last_weekly = ?
                   WHERE guild_id = ? AND (last_weekly IS NULL OR last_weekly < ?)""", (week, guild_id, week))
            await db.commit()
        return cursor.rowcount == 1

    async def new_member_data(self, guild_id: int, since: str) -> dict[str, Any]:
        """For members who joined since `since` (UTC): their joins (invite, inviter), leaves, kicks
        and bans, the days they were active (posts or voice), who reached out to them, and the
        invite labels."""
        async with self.connect() as db:
            async def rows(sql: str, params: tuple) -> list[dict[str, Any]]:
                return [dict(r) for r in await (await db.execute(sql, params)).fetchall()]

            return {
                "joins": await rows(
                    """SELECT user_id, at, invite_code, inviter_id FROM member_movements
                       WHERE guild_id = ? AND kind = 'join' AND at >= ? ORDER BY at, id""", (guild_id, since)),
                "leaves": await rows(
                    """SELECT user_id, at FROM member_movements
                       WHERE guild_id = ? AND kind = 'leave' AND at >= ? ORDER BY at, id""", (guild_id, since)),
                "removals": await rows(  # kicks and bans, to tell them from leaving
                    """SELECT target_id AS user_id, kind, at FROM moderation_actions
                       WHERE guild_id = ? AND kind IN ('kick', 'ban') AND target_id IS NOT NULL AND at >= ?
                       ORDER BY at""", (guild_id, since)),
                "active": await rows(
                    """SELECT user_id, day FROM member_active_days WHERE guild_id = ? AND day >= ?
                       UNION SELECT user_id, day FROM voice_daily WHERE guild_id = ? AND day >= ?""",
                    (guild_id, since[:10], guild_id, since[:10])),
                "contacts": await rows("SELECT user_id, by_id, at FROM new_member_contacts WHERE guild_id = ?",
                                       (guild_id,)),
                "voice": await rows("SELECT user_id, day, minutes FROM voice_daily WHERE guild_id = ? AND day >= ?",
                                    (guild_id, since[:10])),
                "last_active": await rows("SELECT user_id, last_active FROM member_activity WHERE guild_id = ?",
                                          (guild_id,)),
                "labels": {r["code"]: r["label"] for r in await rows("SELECT code, label FROM invite_labels", ())},
            }

    async def latest_moderation_action(self, guild_id: int) -> str | None:
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT MAX(at) AS at FROM moderation_actions WHERE guild_id = ?", (guild_id,))).fetchone()
        return row["at"] if row else None

    async def analytics_data(self, guild_id: int, start: str, end: str, since: str, start_ts: int, end_ts: int,
                             attended_minutes: int, mod_since: str | None = None, first_day: str | None = None,
                             last_day: str | None = None) -> dict[str, Any]:
        """Everything the report needs for `start` to `end` (UTC times; *_ts the same as Unix
        seconds), raw. Joins, leaves and active days go back to `since`, for retention; moderation
        to `mod_since`, for the period before."""
        async with self.connect() as db:
            async def rows(sql: str, params: tuple) -> list[dict[str, Any]]:
                return [dict(r) for r in await (await db.execute(sql, params)).fetchall()]

            state = await rows("SELECT * FROM analytics_state WHERE guild_id = ?", (guild_id,))
            seeded = await rows("SELECT seeded_at FROM activity_seed_state WHERE guild_id = ?", (guild_id,))
            return {
                "state": state[0] if state else None,
                "activity_seeded_at": seeded[0]["seeded_at"] if seeded else None,
                "movements": await rows(
                    """SELECT user_id, kind, at, invite_code, inviter_id FROM member_movements
                       WHERE guild_id = ? AND at >= ? AND at < ? ORDER BY at, id""", (guild_id, since, end)),
                "active": await rows(
                    """SELECT user_id, day FROM member_active_days WHERE guild_id = ? AND day >= ? AND day <= ?
                       UNION SELECT user_id, day FROM voice_daily WHERE guild_id = ? AND day >= ? AND day <= ?""",
                    (guild_id, since[:10], last_day or end[:10], guild_id, since[:10], last_day or end[:10])),
                "voice_history_start": (await rows("SELECT MIN(day) AS day FROM voice_daily WHERE guild_id = ?",
                                                   (guild_id,)))[0]["day"],
                "last_active": await rows("SELECT user_id, last_active FROM member_activity WHERE guild_id = ?",
                                          (guild_id,)),
                "hours": await rows(
                    """SELECT hour, messages, voice_minutes, new_messages, new_voice_minutes FROM activity_hours
                       WHERE guild_id = ? AND hour >= ? AND hour < ?""", (guild_id, start[:13], end[:13])),
                "newcomer_since": (await rows(
                    """SELECT MIN(hour) AS hour FROM activity_hours
                       WHERE guild_id = ? AND (new_messages > 0 OR new_voice_minutes > 0)""", (guild_id,)))[0]["hour"],
                "channels": await rows(
                    """SELECT channel_id, SUM(messages) AS messages FROM channel_days
                       WHERE guild_id = ? AND day >= ? AND day <= ? GROUP BY channel_id""",
                    (guild_id, first_day or start[:10], last_day or end[:10])),
                "ops": [r["people"] for r in await rows(
                    """SELECT COUNT(a.user_id) AS people FROM voice_ops o
                       LEFT JOIN voice_op_attendance a ON a.op_id = o.id
                       WHERE o.guild_id = ? AND o.started_at >= ? AND o.started_at < ? GROUP BY o.id""",
                    (guild_id, start, end))],
                "events": await rows(
                    """SELECT c.card_id, c.name, c.starts_at,
                              (SELECT COUNT(*) FROM event_signups s WHERE s.card_id = c.card_id
                                 AND s.status = 'going') AS going,
                              (SELECT interested FROM event_interest i WHERE i.card_id = c.card_id) AS interested,
                              (SELECT COUNT(*) FROM event_attendance a WHERE a.card_id = c.card_id
                                 AND a.minutes >= ?) AS attended,
                              (SELECT COUNT(*) FROM event_signups s JOIN event_attendance a
                                 ON a.card_id = s.card_id AND a.user_id = s.user_id
                                 WHERE s.card_id = c.card_id AND s.status = 'going' AND a.minutes >= ?) AS going_came
                       FROM event_cards c
                       WHERE c.guild_id = ? AND c.starts_at >= ? AND c.starts_at < ? AND c.state != 'cancelled'
                       ORDER BY c.starts_at""",
                    (attended_minutes, attended_minutes, guild_id, start_ts, end_ts)),
                "labels": {r["code"]: r["label"] for r in await rows("SELECT code, label FROM invite_labels", ())},
                "moderation": await rows(
                    """SELECT kind, at, count, moderator_id, by_bot FROM moderation_actions
                       WHERE guild_id = ? AND at >= ? AND at < ?""", (guild_id, mod_since or start, end)),
            }
