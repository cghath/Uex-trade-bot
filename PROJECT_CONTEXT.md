# Project context

A running account of where this project stands and how it got here. `CONTRIBUTING.md`
covers *how* to work on this codebase (patterns, pitfalls); this doc covers *what's
happened* and *why things are the way they are*, so nobody has to re-derive it from
scratch or re-litigate a decision that already got made for a reason.

## What this is

A Discord bot for Star Citizen trading, built on the UEX Corp API 2.0
(https://uexcorp.space/api/documentation/). See `README.md` for the full feature list.

## Branch workflow (important - read this before opening a PR)

- **`main`** — production. Only things verified to actually work land here.
- **`TestBranch`** — staging. All new work targets this branch first, so it can be pulled
  down and run against a real Discord server / live UEX data before touching `main`. The
  user merges `TestBranch` → `main` manually once satisfied.
- **`Local-model-handoff`** — retained as a historical backup of the earlier local-model work.
  New work happens directly on `TestBranch`; it is not an active development target.

This split exists because early work (see below) went straight to `main`, and the user
wanted a safer place to land less-proven changes - notably the Undervalued Scanner, which
went through several real correctness bugs found only by testing against live data.

Don't assume from this doc whether a given feature has reached `main` yet - that changes
often. Check with `git log --oneline origin/main..origin/TestBranch` (empty output means
they're in sync).

## Timeline so far

1. **Housekeeping** (merged to `main`): secrets (`.env`, `data/`) and `__pycache__` were
   committed to git with no `.gitignore` - untracked them (files stayed on disk), added a
   real `.gitignore`, fixed a stale README section, moved a one-off diagnostic script into
   `scripts/`, added 24 unit tests for previously-untested route/trend math. The tokens
   committed in old history are still technically recoverable from git log; low urgency
   since the repo is private, but worth rotating (Discord bot token, UEX app token) when
   convenient - not done yet.
2. **`TestBranch` workflow set up**: user asked for untested work to stop landing directly
   on `main`. `TestBranch` was fast-forwarded to match `main` and adopted as the new PR
   target for everything since.
3. **Undervalued Scanner built from scratch**: a local AI model's earlier attempt at this
   same feature was reviewed and found completely non-functional (cog never wired into
   `INITIAL_COGS`, invalid discord.py API usage). Rebuilt from scratch following this
   codebase's existing `marketplace_alerts.py`/`stock_alerts.py` pattern - see
   `CONTRIBUTING.md` for the specifics of what went wrong and how to avoid repeating it.
4. **Four real correctness bugs found via live testing**, each traced to actual UEX data
   pulled by the user and fixed in its own PR - see "How the scanner's matching logic
   evolved" below for the detail. This is the part worth reading closely before touching
   `bot/uex/scanner.py` again.
5. **`SCANNER_STEAL_THRESHOLD` default raised 20% → 65%**, once the matching logic was
   fully validated against UEX's own API docs and the remaining "implausible" results
   turned out to be a threshold-calibration issue, not a bug.
6. **`CONTRIBUTING.md` / `CLAUDE.md` added**, distilling the local model's mistakes into a
   checklist so the next offloaded task doesn't repeat them.
7. **Marketplace liquidity tools completed** and merged into **`TestBranch`**: the Marketplace
   trends refresh now saves the same live activity snapshot for a leaderboard instead of
   making another UEX request. `/liquidity-rank` presents a seller-focused **Sellability
   Rating (0-100)** with a direct UEX Marketplace link for every item. It uses completed
   deals, open negotiations at half weight, active sell listings as competing supply, and
   a modest active-buy-posting bonus. A three-listing supply cushion prevents one-listing
   items from dominating the rank. `/liquidity-trends [item]` charts an item's hourly
   rating history; without an item it will show the biggest 24-hour movers once enough
   snapshots have accumulated. The implementation was live-tested in Discord.
8. **Command and scanner polish**: `/top-scored-routes` and `/top-in-stock-routes` became one
   `/top-routes` command with an optional strict live-availability filter. `/intro` is now a
   compact categorized guide with emoji headings rather than a wall of repeated descriptions.
   Marketplace Intelligence distinguishes all-item sellability from the Raw Materials Deal
   Scanner, which is explicitly limited to quality-matched Commodities and Harvestables.
9. **UEX data collection foundation** (`bot/cogs/intelligence.py`): four background collectors
   that periodically snapshot terminal market state, terminal data freshness, fuel prices, and
   reference metadata into 10 new tables, so the forward-looking features in `ROADMAP.md` have
   real accumulated history to work from rather than only whatever a single live API call
   returns. Refinery yields are gathered too, but by the daily reference refresh rather than a
   collector of their own. See "Data collection architecture" below for the storage patterns
   these tables use and when to use which.
10. **Liquidity buy-posting weight corrected** (`ff997e0`): `compute_liquidity_score` weighted
    an active buy posting at `2.0` - twice a completed sale - so an item nobody had actually
    bought could outrank one with five real completed transactions. Backwards for a rating whose
    whole question is "will this sell?". Now `0.25`, behind named constants ordered
    `COMPLETED (1.0) > OPEN (0.5) > BUY_POSTING (0.25)` in `bot/uex/marketplace.py`, with a
    regression test pinning that ordering. Scores for items with no buy postings are unchanged.
    Worth noting *how* this surfaced: item 7 above already described the feature as "a modest
    active-buy-posting bonus" while the code made it the strongest signal in the formula. The
    doc recorded the intent correctly and the code contradicted it - that gap **was** the bug.
    Two lessons: writing intent down pays off, and a prose/code mismatch is a defect report,
    not a stale comment.
11. **Route intelligence completed**: terminal-data health, route-confidence scoring,
    time-weighted supply/demand history, terminal infrastructure checks, and commodity-risk
    labels now feed the existing route commands without mixing safety/confidence into the
    profit score. `/terminal-history` exposes the collected history directly.
12. **Mixed-cargo routing added on `TestBranch`**: `/mixed-routes` combines two or three
    commodities from one origin to one destination and returns the five best ship- and
    budget-adjusted loads. Allocation is bounded by origin stock, destination demand, cargo
    capacity, and investment capital. `space-only:true` fails closed unless both terminals
    have an explicit UEX space-station relationship. XL/loading-dock ships such as the
    Polaris automatically require confirmed external loading docks or XL station access at
    both ends; missing access metadata excludes the route rather than presenting it as safe.
13. **Digest and intelligence brief expanded on `TestBranch`**: the daily digest now keeps
    four upward and four downward Sellability Rating shifts in separate Discord-safe fields,
    includes collector freshness, and correctly commits its once-per-day posting marker.
    `/intelligence-brief` is the deeper on-demand view: executive signals, personalized mixed
    routes, 24-hour supply/demand changes, rating direction, risk notes, and data health.
14. **Route-intelligence audit hardened on `TestBranch`**: freshness now follows UEX's explicit
    TTL age/limit fields instead of the pending-report queue flag; mixed routes reject full or
    unknown sell-side demand; every route view uses consistent confidence inputs and stable
    terminal ids; oversized Discord fields are split without dropping warnings; missing cargo
    risk metadata is disclosed instead of looking safe; and incomplete system names no longer
    render as literal `None` values.
15. **Personal inventory and best-time Marketplace posting built for local validation**:
    `/inventory-add` stores catalogued game-earned stacks by quality and location without an
    acquisition-cost field; `/inventory` shows the existing Sellability Rating and links item
    names to UEX postings; `/best-posting-time` ranks four-hour Eastern windows from positive
    hourly negotiation/listing changes; and `/inventory-sell` provides a paged checklist plus
    a deliberate authorization gate. Automatic UEC sell posts recalculate a balanced price at
    execution time, enforce the user's manual per-unit floor, expire after 48 hours, and relist
    only from explicit remaining-stock evidence. Network-ambiguous or interrupted POSTs are
    quarantined, never blindly retried. Private notes stay private. The implementation also
    corrected the older manual-post confirmation to read UEX's documented `id_listing` result.
16. **Negotiation-message DM alerts, custom pricing, and a listing-lookup command added on
    `TestBranch`**: `/negotiation-alerts` opt-in DMs a user when anyone sends a new message in
    any of their UEX negotiations (not just bot-posted ones), seeding a baseline on enable so
    existing history never floods in as new. `/inventory-post-now` gained a live-data
    "Recommended price" preview (sourced from the same function the real post uses, so preview
    and post can't diverge) plus a custom-price option, which required a SQLite CHECK-constraint
    migration (`marketplace_post_jobs.pricing_strategy`) done as a detect-and-rebuild since
    SQLite can't ALTER a CHECK in place. Added `/marketplace-listing` to look up a listing's
    details by id. Local and the Pi's live data were fully merged after both had run
    independently for stretches - not a simple one-way copy, since both sides had accumulated
    genuinely unique history in places.
17. **Review-fix pass and a 48-hour no-interest relist-discount cycle added on `TestBranch`**:
    seven bugs found by review and confirmed against the live code before fixing (worst: a
    relisted custom-priced job would crash the background poster with `int(None)`, since
    `custom_price` wasn't carried into `expire_and_relist_inventory_post`'s INSERT). Also added:
    an unsold listing with no open negotiation now relists 5% below its previous price every 48
    hours (compounding, never below the manual minimum) instead of sitting at the same
    unsuccessful price; an open negotiation pauses the cycle entirely; hitting the floor with no
    interest pauses it and sends an interactive DM (keep / lower the floor & resume / cancel),
    with `/inventory-resolve-floor` as a fallback since that DM's buttons can't survive a bot
    restart. `/inventory` now shows each active job's real status/timing instead of a bare
    count. Finally, `/best-posting-time` and `/inventory-sell`'s "recommended window" scheduling
    were removed entirely: UEX listings require staff approval before going live on an
    unpredictable timeline, so precisely timing *submission* never actually controlled when a
    listing became visible - the premise the feature was built on didn't hold. Posting is now
    immediate (queued for the next few-minutes cycle) rather than deferred to a computed window.
    Every inventory interaction response is explicitly ephemeral; background worker updates use
    private DMs because Discord cannot make a non-interaction channel post ephemeral.

18. **Cleanup/trim pass on `TestBranch`**: no new features - a user request to reduce bulk for
    first-time users. Dead-code sweep removed two never-called `UexClient` methods
    (`get_items_prices`, `get_companies`), their orphaned cache-TTL entry, and a dead
    `datetime`/`timezone` import in `bot/uex/inventory.py` left over from entry 17's
    best-posting-time removal. Fixed stale text that removal left behind: `/inventory-sell`'s
    own description still promised "best-time automatic UEX posting"; README/ROADMAP/
    `CLAUDE.local.md` still described Eastern-time posting windows and the old two-command
    `/top-scored-routes` + `/top-in-stock-routes` naming (that merge into one `/top-routes` with
    a `strict` flag happened before this session but was never written down - see entry 8).
    Merged the 9-command alerts trio down to 5: `/alert-add`, `/stock-alert-add`, and
    `/marketplace-alert-add` stay separate (their inputs genuinely differ), but the three
    `*-list` and three `*-remove` commands became one shared `/alert-list` and `/alert-remove`,
    living in `bot/cogs/alerts.py` and reaching into all three alert tables via `self.bot.db`.
    `/alert-remove`'s picker needed a composite `"price:<id>"`/`"stock:<id>"`/`"marketplace:<id>"`
    key since the three tables auto-increment independently and could collide on a bare int id -
    `discord_ui.py`'s `AlertRemovePickerView` already treated the id as an opaque value, so it
    needed no changes. Added `tests/test_alerts.py`, the first test coverage any of the three
    alert cogs have had. Separately, kept `/liquidity-rank`/`/liquidity-trends` and
    `/marketplace-trending`/`/marketplace-movers` as four distinct commands (they measure
    genuinely different things - a bot-computed sellability score vs. UEX's raw negotiation/
    price-swing activity) but reworded all four descriptions plus the `/intro` category
    (renamed "Marketplace Intelligence" -> "Sellability Ratings") to say so explicitly, since
    the similar naming read as duplication. Command count: 59 -> 55. Test count: 160 -> 165.

19. **Custom-price parity for `/inventory-sell`'s batch flow**: found by the user testing the
    live bot right after entry 18 - `/inventory-post-now` (single item) already had a "custom"
    pricing option added in entry 16, but `AuthorizeScheduleView` (the multi-stack checklist
    behind `/inventory-sell`) only ever offered balanced/undercut/premium, with no way to enter
    an exact price. `create_inventory_post_jobs` already supported a per-job `custom_price`
    (it re-validates against that inventory entry's own minimum_price from the DB, not
    whatever the caller passes), so this was purely a missing UI path, not a DB gap.
    `CustomPriceModal` was generalized to take `minimum_price` explicitly instead of reading
    `view.entry["minimum_price"]`, so the same modal now works for both `PostNowView` and
    `AuthorizeScheduleView`. An absolute custom price only makes sense for one stack at a time
    (unlike the percentage strategies, which scale per-item automatically), so choosing
    "custom" with more than one stack selected explains that and reverts instead of silently
    misapplying one price across different items. Added direct test coverage for
    `AuthorizeScheduleView` for the first time (previously only `PostNowView` had any).

20. **`/inventory-add` resolves variant/skin-qualified item names**: also found by the user
    testing live - typing a real item they own (e.g. "Arlington Rifle Widowmaker") failed to
    resolve, with the bot suggesting only an exact autocomplete pick would work. Checked UEX's
    live catalog and marketplace listings directly rather than guessing (`id=8069` is the only
    "Arlington"-matching catalog entry; 11 of 12 live "arlington"-titled sell listings post
    against that same id, confirming "Widowmaker"/"Watchpoint"/"Gamekeeper" are seller-chosen
    listing titles for one base item, not separate catalog entries - this was the "genuinely
    uncatalogued item" question from earlier in the session, and the answer turned out to be
    no, so the schema-migration path was never needed). Real listing titles interleave the
    variant word in the middle sometimes ("Arlington \"Watchpoint\" Rifle") rather than only
    appending it, so `find_item_id_by_name` (`bot/uex/marketplace.py`, shared by all of
    inventory/marketplace/marketplace-alerts) gained a third, last-resort tier: word-subset
    match (every word in a catalog name present in the query, not required contiguous),
    still gated to a unique result so it never guesses across two plausible candidates.
    `/inventory-add` also now keeps what was actually typed as the stored/displayed item name
    instead of collapsing it to the catalog's bare name once resolved, so the variant survives
    into `/inventory`, the eventual Marketplace listing title, and the confirmation message.

21. **Auto-load route filter added on `TestBranch`**: `/best-route` and `/top-routes` gained
    an `auto-load-only` option that filters to routes whose origin terminal supports UEX's
    `is_auto_load` - the purchase-time "buy cargo, have it loaded onto my stored ship
    automatically" feature, which UEX exposes as a field distinct from
    `has_loading_dock`/`has_freight_elevator` (physical external cargo infrastructure,
    already used by practical-route notes and mixed-route capital-ship gating) - the bot
    wasn't capturing `is_auto_load` at all before this. `terminal_reference` gained an
    `is_auto_load` column, filled from the same `/terminals` rows the 24h reference refresh
    already fetches - no new API call. Checked at the origin only, not the destination:
    auto-load is about loading purchased cargo onto a stored ship, not the sell side. Not
    yet verified live in Discord - see "Current state" below.

22. **Marketplace item links made consistent on `TestBranch`**: an audit found
    `marketplace_item_url` (the UEX Marketplace page link) applied inconsistently - present
    in `liquidity.py`/`digest.py`/most of `personal_inventory.py`, missing everywhere else
    that displays an item name. Added a shared `marketplace_item_link(name, id_item)`
    helper (falls back to plain text when `id_item` is unavailable) and applied it to
    `scanner.py` (both `/scan-now` and the channel alert - `StealEntry` gained `id_item`,
    already resolved during matching but not stored), `marketplace_alerts.py`'s DM,
    `intelligence_brief.py`'s executive-signals lines, and `marketplace.py`'s
    `/marketplace-trending`/`/marketplace-movers` (`MarketplaceMoverEntry` gained
    `id_item`). All used data already on hand - no new API calls. Deliberately left
    unfixed: `negotiation_alerts.py` and `marketplace.py`'s `/my-negotiations`/
    `/my-favorites` - UEX's `/marketplace_negotiations` and `/marketplace_favorites`
    don't return `id_item` at all, so linking those needs an extra
    `get_marketplace_listings` lookup per row (a real added-cost decision, a recurring
    background poller in negotiation_alerts.py's case, not a free fix). See entry 23 -
    this was worked through and closed the same session.

23. **The three deferred Marketplace links from entry 22 added, after a cost check**:
    worked out the actual burst math for negotiation_alerts.py's 5-min poller (bounded to
    once per negotiation with a genuinely new message, not once per poll or per message,
    and `marketplace_listings` has a 60s cache so multiple new messages on one negotiation
    in the same cycle resolve `id_item` once) - concluded it stays well inside the
    120 req/min headroom at any realistic scale for a single-server bot, so implemented
    all three rather than leaving them deferred. `negotiation_alerts.py` resolves lazily
    inside `_check_negotiation`; `/my-negotiations` and `/my-favorites` are on-demand and
    already capped at 15 rows, so they resolve concurrently via `asyncio.gather` through a
    new shared `_resolve_id_item` helper. Every lookup falls back to a plain, unlinked name
    on failure rather than ever blocking the notification/response. Added direct test
    coverage for both new code paths, since neither existing negotiation_alerts fixture
    happened to set `id_listing` and so never actually reached this code before.

24. **CI added on `TestBranch`**: `.github/workflows/tests.yml` runs `pytest -q` on every
    push to `main`/`TestBranch` and every pull request - previously tests only ran when
    someone remembered to run them locally. A second job runs `ruff check --select F`
    (undefined names, unused imports) - deliberately scoped narrower than ruff's own
    unscoped default, which a dry run showed surfaces 45 findings (import sorting,
    quoted-annotation style, etc.) against 2 real ones on this codebase. `--select F` is
    exactly the category that would have caught a real bug from this same session: a
    `replace_all` edit in `digest.py` left one differently-indented call site referencing
    a now-removed import, surfacing only as a runtime `NameError`. Fixing the two
    pre-existing `F401` hits to get CI green on the first run caught a live false positive
    of ruff's own `--fix`: it deleted `trends.py`'s `SELL_SIDE_NO_DEMAND_CODE` import
    because nothing inside that file uses it, not noticing `tests/test_trends.py` imports
    it *from* `trends.py` as a re-export - restored via the `import X as X` explicit
    re-export idiom, which both ruff and mypy recognize as intentional.
    `.github/workflows/dependency-audit.yml` runs `pip-audit` against both requirements
    files weekly plus on any `requirements*.txt` change - a pure vulnerability check, no
    auto-PRs (native Dependabot security-update PRs are a repo Settings toggle, outside
    what a committed file can control).

25. **Discord UX audit on `TestBranch`**: a dedicated pass over the Discord-facing
    behavior (not architecture) across ~13 of 18 cogs found and fixed five things.
    `ships.py`'s `/set-default-ship` and `/my-ship` called the UEX API before
    responding/deferring - on a slow request Discord would show "This interaction
    failed" even though the command actually succeeded; both now defer first.
    `trades.py`'s `/trade-log-add`/`/trade-log` posted personal trade financials publicly
    while `/uex-trades` in the same cog was ephemeral - made consistent. Fixing that
    surfaced a real bug while already in the file: `/uex-trades` deferred
    `ephemeral=True` but its `followup.send()` calls never passed `ephemeral=True`
    themselves - discord.py does not inherit the flag from `defer()`, so trade history
    was actually posting publicly despite the apparent intent, unlike the
    already-correct pattern in `personal_inventory.py` (every `followup.send()` there
    passes `ephemeral=True` explicitly). Added `tests/test_trades.py` to lock in the
    fix. `account.py`'s post-link confirmation now points to `/intro`, since opt-in
    features (negotiation alerts, digest, stock/marketplace alerts, auto-posting) were
    otherwise undiscoverable. Added `describe_uex_api_error()` to
    `bot/uex/exceptions.py`, which gives rate-limit (transient, wait) and auth
    (actionable, relink) failures distinct text instead of the same raw
    `f"UEX API error: {exc}"` string every failure class previously got - applied
    across 17 call sites in `marketplace.py`, `prices.py`, `trends.py`, `scanner.py`,
    `ships.py`.

26. **`/marketplace-delete-listing` gained a Confirm/Cancel gate**: previously a single
    command permanently deleted a real, public UEX listing with no recovery - a
    mistyped `listing_id` (a bare int, easy to confuse with someone else's or an old
    one) had no undo. Now shows a preview embed (title + price, from the same
    `get_marketplace_listings` lookup already used to verify tracked-inventory stock)
    with Delete/Cancel buttons before touching anything, via a new
    `ConfirmDeleteListingView` matching the `ConfirmListingView` pattern
    `/marketplace-post` already used. All the original correctness-critical logic
    (tracked-job stock verification, delete-before-touching-local-state ordering) moved
    into the confirm button unchanged - only the timing shifted, from immediate to
    gated behind an explicit click.

27. **Pi deploy/revert scripts added, replacing the manual-merge fallback for a bad
    upgrade**: `scripts/deploy_and_backup.sh` stops `uex-trade-bot.service`, snapshots
    the current DB (+ `-wal`/`-shm` sidecars if present) and records the current commit
    to `backups/pi/<timestamp>_<commit>/meta.txt`, fast-forwards to the target branch
    (`TestBranch` by default), reinstalls dependencies only if `requirements*.txt`
    actually changed between the old and new commit, then restarts. `scripts/
    revert_last_deploy.sh` undoes it: restores the snapshotted DB, `git checkout`s the
    recorded commit, and restarts - and snapshots the state it's discarding first (a
    `..._pre-revert` backup), so the revert itself is undoable. This is narrower than
    the existing PC<->Pi database-*merge* practice documented below (that's for two
    sides that both accumulated genuinely independent user data over time) - this tool
    is specifically for "about to upgrade the Pi's code, want an easy way back if the
    new commit is bad," which needs a point-in-time snapshot, not a merge. Verified
    end-to-end in an isolated fake git repo with stubbed `sudo`/`systemctl` (backup,
    fast-forward, dependency-change detection, revert, and the pre-revert safety net
    all exercised) - not yet run against the real Pi's systemd unit or its actual
    `data/uexbot.sqlite3`, since this sandbox has no path to `arkwatcher`.
28. **Five high-priority review findings fixed in the 48h relist-discount cycle and the
    two deploy scripts, plus four smaller hardening items**, each verified against the
    live code (not the finding text) before changing anything:
    - A failed negotiation fetch used to return an empty list indistinguishable from
      "verified: no negotiations" - `_fetch_negotiations` now returns `None` on
      `UexApiError`, and the reprice decision `continue`s (retries next cycle) rather
      than proceeding as if confirmed-clear.
    - Picking one "best" negotiation per listing by `(closed, date_modified)` always
      ranked ANY closed negotiation above ANY open one in tuple comparison, regardless
      of recency - an older closed negotiation could hide a genuinely newer open one for
      the same listing. Open-negotiation detection is now a separate per-listing set,
      independent of the "best" pick (which still exists, unchanged, for its own job:
      surfacing `deal_value` on a completed sale).
    - The old listing is deleted before the discounted replacement is posted, so a failed
      replacement post left the item with zero active listings - but `_post_one_job`'s
      return value was never checked, so the bot told the user "relisted as job #N"
      regardless. Now checked; failure gets an honest "no active listing, check
      `/inventory-post-now`" message instead.
    - `deploy_and_backup.sh` had no failure recovery: `set -e` meant any error between
      stop and start (bad fetch, non-fast-forwardable merge, broken pip install) left the
      bot down with no automatic restart. Added a `trap ... ERR` that checks out the old
      commit and restarts, guarded by flags so it only fires once the service has
      actually been stopped and only if the deploy hasn't already succeeded.
    - `revert_last_deploy.sh` validated that `meta.txt` parsed, but never that the backup
      DB file it named actually existed or that its recorded commit still exists in the
      repo - either gap would only surface after the service was already stopped. Both
      are now checked first.
    - Smaller items: `revert_last_deploy.sh` never reinstalled dependencies (unlike the
      forward deploy script), so reverting past a requirements change would run old code
      against mismatched packages - fixed with the same conditional reinstall.
      `/alert-list` could exceed Discord's 2000-char message cap with enough alerts across
      all three types - now truncates at a line boundary with a count-and-hint note.
      The exact 50% terminal-freshness boundary turned out to already be correct (verified
      by hand-checking the math and confirmed with a new test) - the real gap was that no
      test had ever exercised the age/age_limit fallback branch at all, only the
      `last_update_days_percentage` branch; added coverage rather than changing behavior
      that was already right. Checked whether the new auto-load-only filtering added any
      per-route UEX API calls (rate-limiting concern) - it reads terminal data via one
      batched local DB call, not per-route, so no new exposure there.
    - The two script fixes were verified against real failure simulations, not just read
      through: a scratch sandbox (fake git repo, stubbed `sudo`/`systemctl`) confirmed the
      deploy script's rollback trap actually restarts the service and returns to the old
      commit on a forced `git fetch` failure, and confirmed the revert script's new checks
      reject both a missing backup DB file and a bogus commit reference before ever
      touching the service.
    - 186 tests passing (10 new).
    - **Found deploying this very commit**: the sandbox test above used a plain local
      "origin" with no fetch restrictions, so it never caught that `deploy_and_backup.sh`'s
      `git fetch origin "$BRANCH"` silently does nothing on the Pi's actual clone - its
      `remote.origin.fetch` only auto-updates `origin/main` (see the git quirk noted
      elsewhere in this doc), so `origin/TestBranch` never moved and `git merge --ff-only`
      reported "Already up to date" against a stale ref, with exit code 0. The real first
      run of the real script deployed nothing while claiming success. Fixed with an
      explicit destination refspec (`git fetch origin "$BRANCH:refs/remotes/origin/$BRANCH"`)
      and verified in a new sandbox that specifically reproduces the restrictive refspec
      (a bare "remote" repo + a clone configured with the same single-branch fetch rule as
      the Pi), confirming the fix actually advances to the real branch tip rather than
      silently no-oping.
29. **`/inventory-sell` sets a missing minimum price inline instead of dead-ending**:
    selecting a stack with no `minimum_price` used to just bounce you out with "run
    `/inventory-set-minimum` and try again," losing the selection. Now shows a
    "Set minimum: <item>" button per stack that needs one (`SetMinimumPricesView` +
    `SetMinimumModal`); setting the last missing floor turns the same message straight
    into the authorize screen. Required pulling the authorize-embed construction out of
    `InventorySelectionView.review_selected` into `PersonalInventory._build_authorize_screen`
    so both the no-floor-missing path and the just-finished-setting-floors path share it,
    rather than duplicating it. 189 tests passing (3 new).
30. **`/mixed-routes` gained the same `auto-load-only` filter as `/best-route` and
    `/top-routes`**: noticed missing by comparing `/mixed-routes`' options against the
    other two in Discord. The data was already one `SELECT` away -
    `get_mixed_route_market_rows()`'s existing join against `terminal_reference` (the
    same one that already supplies `has_loading_dock` etc. for the capital-ship checks)
    just didn't include `is_auto_load`, so this needed a one-line query change plus a new
    `auto_load_only` parameter on `build_mixed_routes` (filtering only the *origins* list,
    never destinations - auto-load is purchase-time only) and the matching command option.
    191 tests passing (2 new).
31. **Audited the other two route commands for the same kind of gap, on request** - not
    everything that looked asymmetric between `/best-route`, `/top-routes`, and
    `/mixed-routes` turned out to be a real one:
    - `/mixed-routes`' `space-only` filter and its auto-derived capital-ship-access check
      are genuinely mixed-routes-specific by design (entry 12), not an omission elsewhere -
      a hard filter fits a single one-terminal-visit recommendation; `/best-route` and
      `/top-routes` return a ranked list across many terminals instead, where an empty
      result from over-filtering is a worse experience than an informational note.
    - Suspected `/top-routes` was missing the real `distance`/`score` fields `/best-route`
      shows - false alarm, caught on a fuller read of `_build_route_field`: it already
      shows both, identically.
    - Real finding: `/best-route`'s fallback path (no UEX `/commodities_routes` data for
      that commodity - a real, documented, non-rare branch) never disclosed that distance/
      travel-time isn't factored into that ranking, unlike `/mixed-routes`, which is
      *always* in that same situation and always says so. Added the identical
      cross-system-aware disclaimer `/mixed-routes` already uses, reusing
      `fallback_references`' existing `star_system_name` data - no new lookups needed.
      No new cog-level test added (no existing harness tests `/best-route`'s Discord
      rendering at all, and building one from scratch for a one-line text addition would
      cost more than the fix itself); verified by tracing the logic by hand and confirming
      the module still imports cleanly with the full suite green.
32. **`/mixed-routes`' per-commodity cargo line had an unlabeled number**: a user testing
    the bot flagged confusion over a real, arithmetically-correct example (verified against
    live UEX prices down to the exact aUEC - nothing was actually wrong) - the last bolded
    figure on each cargo line is that commodity's *profit* (`item.profit`, i.e. quantity ×
    profit-per-SCU), but the line never said so, so it read as ambiguous next to the
    aggregate Investment/Revenue line further down. Added the word "profit" next to it.
    A reminder that correct math doesn't excuse an unlabeled number in a financial embed.
33. **`system` filter added to all three route commands**: `/best-route`, `/top-routes`,
    and `/mixed-routes` all gained an optional `system` choice (Stanton/Pyro/Nyx - the
    exact three values confirmed live via UEX `/terminals`, so a fixed dropdown rather than
    free text/autocomplete). A system filter requires *both* ends of a route to be confirmed
    in the requested system - a route that crosses systems doesn't satisfy "stay in Pyro"
    just because one end happens to be there (see entry 34: `auto-load-only` was origin-only
    at the time this entry was written, but was changed to the same both-ends requirement
    shortly after).
    New shared helpers in `bot/uex/practical_routes.py`: `terminal_in_system` (one terminal)
    and `route_in_system` (both ends, fails closed on an unknown terminal, always true when
    no system is requested). `/mixed-routes` applies it to the shared row pool *before*
    origins/destinations are split out, so a filtered pairing can never mix an in-system
    origin with an out-of-system destination without a separate post-pairing check the way
    `/best-route`/`/top-routes` need (both branches of `/best-route`, and `/top-routes`'
    shared `_send_ranked_routes` helper, filter the already-paired route list directly).
    `SYSTEM_CHOICES` lives once in `bot/cogs/prices.py` and is imported into `trends.py`,
    which already imported other things from `prices.py` - not duplicated per file.
    194 tests passing (3 new): direct coverage for the two new pure helpers and for
    `build_mixed_routes`' new parameter; `/best-route`'s and `/top-routes`' cog-level
    wiring is verified the same way `auto-load-only` was (real command-tree inspection
    proving Discord actually receives the option and its three choices), not a full
    Discord-render test, since no such harness exists for either command yet.
34. **`auto-load-only` changed to require both ends, not just the origin** - explicit user
    correction of the origin-only design from entry 21 ("loading a purchase onto a stored
    ship is a buy-side concept"). This is NOT an independent re-verification against UEX's
    own docs the way the buy/sell status-code asymmetry or the quality-scale mismatch
    elsewhere in this doc were - `is_auto_load` is a plain terminal-level flag with no
    documented buy/sell scoping either way, so record this as user-directed product
    behavior, not a confirmed fact about what the field "really" means. New
    `route_supports_auto_load(origin, destination)` in `bot/uex/practical_routes.py`
    replaces the origin-only `terminal_supports_auto_load` at all three call sites
    (both `/best-route` branches, `/top-routes`' shared `_send_ranked_routes`, and
    `/mixed-routes`, which now folds it into the shared `eligible_rows` pool alongside
    `system` and `space_only` instead of `origins` alone). The one existing test that
    asserted the old origin-only behavior (`test_auto_load_only_checks_the_origin_not_the_
    destination`) was rewritten, not just supplemented, since its premise was no longer
    true. 195 tests passing.
35. **Added `/multi-stop-route`**: chains 2-3 profitable legs (origin -> stop -> ... ->
    destination) instead of the single-hop model every other route command uses. Two
    design questions were confirmed with the user before building: a one-way chain, not
    a loop back to the start, and real distance shown for context only - ranking stays
    profit-first, same as every other route command.
    While scoping this, found UEX exposes `GET /terminals_distances` (real gigameter
    distance between any two terminals, 12h cache/hourly update) that was completely
    unused anywhere in this bot - `/commodities_routes` carries its own `distance` field
    too, but only for its own precomputed single-commodity routes, which doesn't help an
    arbitrary multi-commodity, multi-leg chain the way a terminal-pair-only endpoint
    does. New `UexClient.get_terminal_distance` wraps it, cached the same way every
    other endpoint is (`_ENDPOINT_CACHE_TTL["terminals_distances"] = 12h`).
    Extracted `allocate_pair_cargo` (the greedy profit/SCU loader) and
    `build_pair_opportunities` (the filtered origin/destination pairing map) out of
    `build_mixed_routes` in `bot/uex/mixed_routes.py` into standalone, exported
    functions - pure reorganization, `build_mixed_routes`'s own behavior and its full
    existing test suite are unchanged, but the new `bot/uex/multi_stop_routes.py` reuses
    both instead of duplicating the allocation math.
    The chain search bounds itself to the ~20 most profitable single legs' endpoint
    terminals as a candidate set (no scan of every terminal in the snapshot, no extra API
    calls for the search itself), then does a bounded DFS over that small graph for
    2-3-leg simple paths (no repeated terminal - a naive search over a profitable-both-
    ways pair would otherwise happily produce A->B->A). Ship capacity resets every leg
    (cargo is fully sold before the next leg's purchase) but budget compounds forward: a
    profitable leg's revenue becomes the next leg's available capital, so a budget that
    only covers leg 1 alone can still fund leg 2 once leg 1 sells. A 1-leg result is
    excluded - that's `/mixed-routes`' job, not this command's.
    Distance is fetched live, per leg, only for the up-to-5 final routes returned (at
    most 15 calls, never for the search itself) - a missing/failed lookup never blocks
    the route from displaying, same "never let a lookup's own failure block the result"
    convention already used for marketplace item-name resolution; the route's total
    distance is marked partial instead of silently understated.
    201 tests passing (6 new, in `tests/test_multi_stop_routes.py`): a 3-terminal chain
    outranking any single hop, budget compounding across legs, no terminal ever revisited
    within one chain, a plain 2-terminal hop never appearing as a result, and a system
    filter excluding a chain whose *middle* terminal (not just an endpoint) fails it.
36. **`/multi-stop-route` silently "stuck thinking" - Discord's combined embed limit, not
    a hang**: bundling up to 5 multi-leg routes into one message (the same pattern
    `/mixed-routes` uses) hit Discord's documented combined 6,000-character limit across
    all embeds in one message, since each multi-stop route's per-leg fields carry 2-3x
    the content of a single hop. Confirmed via the live Pi's journalctl traceback, not
    guessed - `discord.HTTPException: 400 ... Embed size exceeds maximum size of 6000`,
    uncaught, so no followup ever reached Discord and the interaction just looked
    permanently "thinking." Fixed by sending one embed per route as its own followup
    message instead of batching, with a try/except `HTTPException` fallback to a short
    plain-text summary if a single route's embed is still too large on its own. No new
    tests (a Discord-send-path fix with no existing harness for it, same gap noted for
    `/mixed-routes` in entry 31); verified against the real traceback and the full suite
    staying green.
37. **Route-features audit: 4 more confirmed defects fixed, all independently
    re-verified against the code before touching anything** (a pasted external review
    flagged 6 issues total; the embed-size one was entry 36, already fixed by the time
    the review arrived):
    - `/best-route` (both branches) and `/top-routes` filtered `auto-load-only`/`system`
      *after* already ranking-and-truncating to the display size (`MAX_FIELD_ROWS`=5, or
      `TOP_SCORED_ROUTES_KEEP`=10) - a route that would pass the filter but wasn't in
      that top N was silently unreachable. `/top-routes`' version was one layer deeper
      and more serious: the 45-minute `refresh_trending()` background loop itself
      discarded ~67 of ~77 candidates by score alone, for every user, before any filter
      could ever run - no reordering inside the command could recover what the loop had
      already thrown away. Fixed by filtering the FULL candidate list first in both
      `/best-route` branches (widening the fallback branch's ranked pool via a new
      `ROUTE_FILTER_CANDIDATE_POOL`=25 constant before slicing to `MAX_FIELD_ROWS`), and
      by having `refresh_trending()` store every candidate it computes instead of
      pre-truncating, moving `TOP_SCORED_ROUTES_KEEP`/`TOP_IN_STOCK_ROUTES_KEEP` to a
      *display* cap applied in `_send_ranked_routes` after filtering (new
      `display_limit` parameter, threaded from `/top-routes`' `strict` branch).
    - `allocate_pair_cargo` (shared by `/mixed-routes` and `/multi-stop-route`, extracted
      in entry 35) picks by highest profit-*per-unit* first, which under a binding
      budget can pick substantially worse cargo than the same budget could otherwise
      earn - concrete counterexample used to build the regression test: buy 90/sell 140
      vs buy 10/sell 19, budget 100, capacity 10; profit-per-unit-first nets 59, buying
      only the cheaper commodity nets 90 with the same inputs. This is pre-existing
      `/mixed-routes` behavior, not something entry 35 introduced - multi-stop just
      calls the same allocator many more times per query, making the ceiling more
      consequential. Fixed (not a full knapsack solver over commodity subsets - a bigger
      change to a function both commands depend on) by also trying profit-*per-aUEC-
      invested* order and keeping whichever ordering earns more; ties keep the original
      per-unit-first result.
    - `build_multi_stop_routes`'s candidate-terminal ranking pass used the caller's
      *original* budget, so an edge unaffordable at the start but reachable once an
      earlier leg's profit compounds the budget could never enter the candidate graph at
      all, regardless of leg order. Fixed by ranking candidates assuming unlimited
      capital (`budget=math.inf`) - the DFS search itself already threads the real,
      path-dependent `remaining_budget` through every allocation and did not need to
      change; only which terminals are *eligible* to be searched did.
    - `MultiStopRoute.investment`/`.revenue`/`.roi_pct` summed each leg's own
      investment/revenue independently, double-counting money recycled through the
      chain - worked example: start with 1000, leg 1 nets 500 profit (1500 on hand), leg
      2 invests 1400 of that for 700 more profit; shown before: investment 2400, ROI
      50%. Real numbers: 1000 needed up front, ends at 2200, true ROI 120%. Fixed with a
      running-balance simulation over the legs (deepest cash deficit before enough
      revenue has come back to cover it = real starting capital required); `profit` and
      the `roi_pct` formula itself were already correct and needed no change.
    205 tests passing (4 new): a concrete `allocate_pair_cargo` counterexample; a
    multi-stop chain unreachable under the old original-budget-only candidate ranking,
    reachable once ranking assumes unlimited capital; and two new end-to-end cog tests
    (`tests/test_route_filter_ordering.py`, following the existing `httpx.MockTransport`
    + hand-built fake `Interaction` pattern from `tests/test_trades.py`) proving a
    lower-ranked/lower-scored but filter-passing route is still returned for
    `/best-route` and `/top-routes`. The `/top-routes` one injects the full candidate
    pool directly rather than running the real `refresh_trending()` loop (impractical
    here - needs live UEX calls across every tradeable commodity), so it proves
    `_send_ranked_routes` filters before its display cap, not that `refresh_trending`'s
    own one-line storage-limit change behaves correctly - that change is simple enough
    to be verified by reading it. The existing
    `test_builds_a_multi_leg_chain_and_sums_profit_across_legs` test's investment/
    revenue assertions were also corrected (1000/1900, not 1500/2400) since it had been
    asserting the bug.
38. **An edit tool's anchor text matched the wrong command - undetected by the full test
    suite and a live deploy, caught only when the user re-checked the deployed code.**
    Fixing `/multi-stop-route`'s embed-size bug (entry 36) used a Python-level find/
    replace anchored on the tail end of its embed-building loop plus the next
    `@app_commands.command` decorator for uniqueness. `/mixed-routes` (defined
    immediately before `/multi-stop-route` in `bot/cogs/prices.py`) ends with
    structurally identical boilerplate - `route_embed.set_footer(...)` /
    `embeds.append(route_embed)` / `await interaction.followup.send(embeds=embeds)` -
    immediately followed by that same next-command decorator, so the anchor matched
    *there* instead. Net effect: `/mixed-routes` gained dead code in an unreachable
    `except` branch referencing `path_label`/`summary_lines` - variables that only exist
    in `/multi-stop-route`'s scope, so hitting that branch would have raised `NameError`
    instead of being handled - while `/multi-stop-route` kept its original `embeds =
    []` line removed (from a separate, correctly-targeted edit in the same session) but
    never gained a replacement, so `embeds.append(route_embed)` referenced a name that
    no longer existed anywhere in the function: guaranteed `NameError` on every call
    with at least one result. Entry 36's own commit, the entry 37 audit round on top of
    it, the full 205-test suite, and a live Pi deploy all passed clean, because nothing
    exercises either command's actual Discord-send call shape - every test up to this
    point checked route-*building* logic, never what gets passed to
    `interaction.followup.send`. Fixed by moving the try/except block to
    `/multi-stop-route`'s actual ending and restoring `/mixed-routes`' original batched
    send verbatim. Added `tests/test_route_send_shape.py` - two end-to-end cog tests
    (same `httpx.MockTransport` + fake `Interaction` pattern) asserting `/multi-stop-
    route` sends one `embed=` followup per route (never a batched `embeds=` list) and
    `/mixed-routes` still sends exactly one batched `embeds=` followup. Confirmed these
    actually catch the regression, not just coincidentally pass, by temporarily
    reintroducing the broken batched code and watching the multi-stop test fail with the
    exact `NameError` this incident produced, before restoring the fix. 207 tests
    passing (2 new). Lesson: when an Edit tool's match could plausibly land in more than
    one structurally-similar location, verify the actual line numbers/surrounding
    content after the edit lands, every time - don't trust "the tool reported success"
    as proof it edited the intended target.
39. **Two of entry 37's own fixes were themselves incomplete - both confirmed by
    reproducing them directly, not by trusting the report that found them:**
    - `allocate_pair_cargo`'s two-ordering fix picks whichever ordering earns more total
      profit, but never checked how many commodities that ordering actually loads. For
      the exact A/B counterexample from entry 37 (buy 90/sell 140 vs buy 10/sell 19,
      budget 100, capacity 10), the higher-profit efficiency ordering loads only B (1
      item, profit 90) - which beats margin-first's A+B (2 items, profit 59) on raw
      profit, but `build_mixed_routes` requires 2 commodities, so the *whole route*
      silently vanished (`build_mixed_routes(...) == []`) even though a valid 2-commodity
      load genuinely existed. A single commodity that fills the ship is `/best-route`'s
      job, not a mixed load's, so preferring pure profit here was wrong. Fixed by adding
      `min_commodities` (default 1): an ordering that doesn't reach it is never preferred
      over one that does, regardless of profit; `build_mixed_routes` now passes
      `min_commodities=2`, `build_multi_stop_routes`'s per-leg calls keep the default (a
      1-commodity leg is fine there).
    - `/best-route`'s fallback fix (entry 37) widened the pre-filter candidate pool from
      `MAX_FIELD_ROWS` (5) to a fixed `ROUTE_FILTER_CANDIDATE_POOL` (25) - real progress,
      but still a cap, and `best_routes`' own `limit` parameter caps which buy/sell-side
      *terminals* get cross-joined at all, not just how many final routes come back. A
      commodity traded at more than 25 terminals on either side could still have its only
      filter-passing pair excluded before any filter ran - confirmed on the live
      collected database for 21 Stanton, 23 Pyro, and 9 Nyx commodities. Fixed by passing
      `max(len(rows), 1) ** 2` instead of a fixed constant - a genuine upper bound on
      possible profitable pairs (each row can be at most one buy AND one sell candidate),
      so it can never truncate anything, removing the now-unused
      `ROUTE_FILTER_CANDIDATE_POOL` constant entirely.
    Both fixes were reproduced directly before being trusted (a `build_mixed_routes` call
    returning `[]` for data that should produce a route; a 30-decoy-buy-terminal scenario
    where the auto-load pair ranks below any fixed cap), and both new tests were
    confirmed to actually catch their bug - not just pass - by temporarily reverting each
    fix and watching the corresponding test fail before restoring it, same discipline as
    entry 38. 209 tests passing (2 new, in `tests/test_mixed_routes.py` and
    `tests/test_route_filter_ordering.py`).
40. **4 more confirmed defects from continued review of entries 37-39, all reproduced
    directly (not assumed) before touching code, and every new test verified to actually
    catch its bug by reverting the fix first:**
    - `/top-routes`' background loop kept only the single highest-scored route *per
      commodity* (`select_best_available_route`/`select_best_in_stock_route`, both
      `max(candidates, key=score)`) - entry 37's fix (keep every commodity, not just the
      top 10 overall) never addressed this: if a commodity's one kept route failed
      `auto-load-only`/`system`, there was no second-best for that same commodity to
      fall back to, since nothing else was ever kept anywhere. Renamed to
      `select_available_routes`/`select_in_stock_routes`, now returning every qualifying
      route per commodity sorted by score. `_send_ranked_routes` dedupes back to one
      route per commodity *after* filtering (entries are already score-sorted, so
      keeping the first occurrence per commodity keeps the highest-scoring survivor) -
      preserves the "one route per commodity" display property while letting a
      same-commodity alternative surface when the top choice is filtered out.
    - `build_multi_stop_routes`'s candidate-terminal ranking (entry 37: rank assuming
      unlimited capital, so budget-compounded-but-later-affordable edges stay reachable)
      could itself be crowded out: 21 decoy edges needing far more capital than any
      realistic chain would ever compound to (individually unaffordable at the real
      budget) scored enormous at unlimited budget and pushed a genuinely
      immediately-affordable 2-leg chain out of the bounded top-20 candidate window
      entirely - `build_multi_stop_routes(...)` returned `[]` for data that should
      produce a route. Fixed by ranking candidates *twice* - once at unlimited budget,
      once at the real starting budget - and taking the union of both top-20 lists (only
      when a real budget was given; with none, the second ranking would be an identical,
      wasted recomputation).
    - `allocate_pair_cargo`'s two-greedy-orderings approach (entry 37) is meaningfully
      non-optimal, not just in the one counterexample it was built to fix - a random
      search over 20,000 small 2-commodity scenarios (capacity 9, budget 51) found cases
      over 2x off optimal (57 vs 157 profit). Added `_exact_allocate`: for a small enough
      candidate set and capacity (`EXACT_SEARCH_MAX_CANDIDATES`=8,
      `EXACT_SEARCH_MAX_CAPACITY`=25 - measured ~65-85ms at those thresholds, climbing
      sharply past them), brute-force every subset of size min_commodities..max_commodities
      and every quantity split of all-but-one item in the subset (bounded by capacity,
      since a unit of any commodity always costs exactly 1 SCU), choosing the last item's
      quantity greedily from whatever remains - provably optimal for a fixed subset, and
      exhausting every subset finds the true global optimum. Larger cases keep the
      existing two-ordering approximation - `build_multi_stop_routes`' search can call
      this thousands of times per command, so unbounded exactness isn't affordable there;
      this is a deliberate, documented speed/optimality trade-off, not a claim of
      universal optimality. One existing test's premise (`budget=400` finds no route) no
      longer held once the exact solver could find a real, valid, better one the old
      greedy-only code missed entirely - updated to a budget genuinely below the cheapest
      possible 2-item combination instead.
    - `/multi-stop-route`'s embed-too-large fallback (entry 38) carried
      `summary_lines` (investment/revenue/profit/ROI/distance/confidence) into the
      plain-text fallback but silently dropped `warnings` (risk flags, stock/demand
      limits, practical notes, health) - confirmed by reading the fallback's own variable
      references, then reproducing with a stock-limited leg whose warning never made it
      into the fallback text. Fixed by running the fallback's lines through the same
      `_chunk_lines` helper the embed fields already use (capped at 1900, under
      Discord's separate 2,000-character plain-message limit, not the embed limit this
      fallback exists to route around), sending as many messages as it takes rather than
      dropping anything.
    215 tests passing (6 new): the 21-decoy multi-stop crowding case; the exact-solver's
    171-vs-76-profit case plus one confirming graceful fallback past the exact-search
    thresholds; two `/top-routes` cog-level cases (a same-commodity fallback, and a
    dedupe case proving two passing routes for one commodity still collapse to just the
    higher-scored one); and the multi-stop fallback-preserves-warnings case.
41. **2 more confirmed defects, this time reproduced directly against the real
    collected `data/uexbot.sqlite3` snapshot (2593 rows), not just synthetic data -
    entry 40's own fixes had real-world edges that synthetic test cases hadn't
    surfaced:**
    - `build_multi_stop_routes`' shared `MAX_CHAINS_EXPLORED` budget (2000) was consumed
      in whatever order the `opportunities` dict happened to iterate in, not by how
      promising each branch actually was. On the real snapshot, a 24-SCU ship with a
      100,000-aUEC budget found only a 323,124-profit chain while a genuinely valid
      426,056-profit chain existed - increasing only the search allowance (with nothing
      else changed) found it, confirming the cutoff itself, not a missing route, was the
      cause. The real candidate graph for that data (~30 terminals, ~150 edges) needed
      on the order of 20,000 edge-considerations to exhaust itself, with measured search
      time staying *flat* (~0.3s) even at 100x that - the graph's own size bounds the
      real work regardless of the ceiling. Fixed two ways together: raised
      `MAX_CHAINS_EXPLORED` to 50,000 (comfortable headroom above the measured real
      need), and made exploration order itself profit-prioritized - both each node's
      outgoing edges and which terminal to start from are sorted by profit potential
      (from the existing unlimited-budget ranking pass) descending, so a bounded budget
      is spent on the most promising branches first regardless of dict/set iteration
      order, and a truncated search finds a near-best result even in some future case
      this measurement didn't cover.
    - `allocate_pair_cargo`'s exact solve (entry 39) stops above
      `EXACT_SEARCH_MAX_CAPACITY` (25 SCU) and falls straight to the two-ordering
      heuristic - meaning a *bigger* ship could silently score worse than a smaller one
      on identical data, confirmed on the real snapshot: 25 SCU returned 59,404 profit,
      26 SCU returned 49,360, even though the better 25-SCU load still physically fits
      in 26 SCU of capacity. Fixed by always trying a capped exact solve (as if capacity
      were the threshold) as one candidate even above the threshold, comparing it
      against the heuristic's full-capacity result and keeping whichever earns more -
      the capped solution is always a valid allocation for the larger ship too (it just
      doesn't try to use the extra capacity), so this can only help, never hurt. Also
      added `allocation_is_exact()` and a footer disclosure on `/mixed-routes` and
      `/multi-stop-route` ("cargo allocation above 25 SCU is approximate, not
      proven-optimal") for the cases where even the capped-plus-heuristic result still
      isn't a proven optimum - the review's second point, that the approximation went
      undisclosed in the commands' own wording, was also valid on its own.
    Both were reproduced against the real data first (patching a stale local snapshot's
    schema to add a since-added column rather than trusting a synthetic guess), and both
    new tests were confirmed to actually catch their bug - not just pass - by temporarily
    reverting each fix and watching the test fail before restoring it, same discipline as
    entries 38-40. Constructing a *synthetic* regression test for the traversal-order bug
    took real care: Python's set iteration order for small ints turned out not to follow
    insertion order or numeric order in any way that was easy to predict or lean on, so
    the working version instead controls order directly through a dict-insertion-order
    trick (decoy edges inserted before the real one, all from a shared origin) rather
    than relying on set/hash behavior at all. 218 tests passing (3 new).
42. **3 more confirmed defects, again independently reproduced (two directly against real
    numbers/behavior, not just synthetic data):**
    - `_exact_allocate` (entry 39) computed each candidate's `available` (stock/demand
      limit) as `min(scu_buy, scu_sell, capacity)` - folding the solver's own search
      capacity into a value that also became the reported `available_scu`, so a
      "stock/demand limits this load to N SCU" warning showed the solver's cap, not the
      real market figure. Confirmed against the real snapshot: Astatine (1,570 SCU real
      demand) and Quartz (55 SCU real stock) both reported as capped to 25 SCU. Fixed by
      splitting the single value into `market_available` (real stock/demand, used for the
      returned `MixedCargoItem.available_scu` and never touched by capacity) and
      `search_bound = min(market_available, capacity)` (used only to bound the
      combinatorial search's ranges) - the search space explored is identical to before,
      only the reported number changed.
    - Cargo allocation (`allocate_pair_cargo`, in particular entry 40's "always try a
      capped exact solve" fix) runs a real combinatorial search per candidate route and
      can take meaningful wall-clock time on dense-enough data - reproduced at ~15s for a
      fully-connected 8-terminal/8-commodity synthetic snapshot via `/mixed-routes`
      end-to-end (a single `_exact_allocate` call at 8 candidates/capacity 25 alone
      measured ~0.12s, and `build_mixed_routes` calls it once per origin/destination
      pair - 56 pairs for that snapshot). Both `build_mixed_routes` and
      `build_multi_stop_routes` were called directly on the coroutine handling the
      interaction, so that cost ran synchronously on the bot's one asyncio event loop,
      freezing every other interaction and background poller for the whole duration -
      confirmed experimentally with a concurrent heartbeat coroutine that ticked zero
      times during an equivalent direct synchronous call but kept ticking once offloaded.
      Fixed by wrapping both calls in `await asyncio.to_thread(...)` in `bot/cogs/prices.py` -
      moves the CPU-bound work off the event loop without touching the algorithm itself
      or its optimality guarantees. The regression test checks this directly (the actual
      thread `build_mixed_routes`/`build_multi_stop_routes` runs on must not be
      `threading.main_thread()`) rather than via timing, since a timing/heartbeat-based
      version passed even without the fix - ticks accumulated from unrelated awaits
      earlier in the same command (fetching vehicles, market rows) gave a false pass
      before the blocking call was ever reached.
    - The "cargo allocation is approximate" disclosure (entry 41) checked only
      `ship_vehicle["scu"] > EXACT_SEARCH_MAX_CAPACITY`, so a small ship choosing among
      more than `EXACT_SEARCH_MAX_CANDIDATES` (8) commodities at one stop - which also
      forces the pure two-ordering heuristic, no exact solve at all - got no disclosure.
      It also lived only in the embed footer, so a route needing the plain-text fallback
      (embed too large) silently lost it. Fixed by giving `MixedRoute` and
      `MultiStopLeg`/`MultiStopRoute` their own `is_exact` (from the already-existing but
      previously-uncalled `allocation_is_exact(num_pairs, capacity)`, computed once per
      edge/leg at build time; a chain's `is_exact` is `all(leg.is_exact for leg in legs)`
      - only as exact as its least-exact leg) and switching both the cog's footer checks
      and the multi-stop fallback's line-list to `if not route.is_exact`.
    Building the dense-mixed-route test fixture required a real fix mid-session: an
    initial version used two separate rows per (terminal, commodity) - one buy-only, one
    sell-only - which looked fine passed directly to `build_mixed_routes`, but collapsed
    to just the second row once round-tripped through
    `record_terminal_market_snapshot`/`get_mixed_route_market_rows`, since the DB's
    upsert key is `(id_commodity, id_terminal)` and the real schema expects one row per
    pair carrying both buy and sell fields together - caught because the cog-level test
    returned "no routes found" in under a millisecond instead of taking real time.
    All three fixes were confirmed to actually catch their bug - not just pass - by
    temporarily reverting each one and watching the corresponding test fail before
    restoring it, same discipline as entries 38-41. 224 tests passing (6 new).
43. **Entry 42's two `build_mixed_routes`-caller fixes were incomplete - a third caller,
    `/intelligence-brief`, was missed entirely.** `bot/cogs/intelligence_brief.py`'s
    `_routes_embed` calls the same `build_mixed_routes` as `/mixed-routes` and
    `/multi-stop-route` but wasn't touched in entry 42: it still called it directly
    (not offloaded, so a dense snapshot could stall the bot exactly like the fixed
    commands used to), and never checked `route.is_exact` at all, so a recommendation
    could be an unproven approximation - a controlled example matching an earlier
    allocator counterexample (75 vs a feasible 189 profit) - with no warning, unlike
    `/mixed-routes`' footer for the same case. Both fixed the same way as entry 42:
    `await asyncio.to_thread(build_mixed_routes, ...)`, and an
    `if not route.is_exact: notes.append(...)` alongside this function's other
    per-route conditional warnings (risk labels, unknown risk metadata, cross-system).
    New test file `tests/test_intelligence_brief_routes.py` (this cog had no
    request-level test harness before) - a thread-identity check for the offload (same
    approach as entry 42, not timing-based) and a disclosure check reusing the existing
    `/mixed-routes` 30-SCU-ship fixture shape. Both confirmed to actually catch their bug
    by reverting and restoring each fix. The lesson generalizes: when a shared helper
    gets a caller-side fix (offloading, a new disclosure field), grep for *every* caller
    before considering it done, not just the one(s) the original report named. 226 tests
    passing (2 new).
44. **Live incident: the daily digest showed terminal-market data as "overdue" (3h15m
    since the last snapshot) even though `intelligence.py`'s collector runs every 2h.**
    Diagnosed from `journalctl` on the Pi: at 17:54:41, the terminal-market snapshot
    failed with `sqlite3.OperationalError: database is locked` (caught and logged, not
    fatal - see `bot/cogs/intelligence.py`'s existing try/except - but it silently
    dropped that collection cycle). Root cause: `intelligence.py`'s 1h (data-health) and
    2h (terminal-market) loops both start counting from the same bot-startup moment, so
    they coincide every 2 hours - confirmed directly in the logs (both fire within ~1
    second of each other at 01:54, 03:54, 05:54, ... every odd hour). Each opens its own
    `aiosqlite` connection via `Database.connect()`/`init()`, which never set
    `PRAGMA journal_mode` or `PRAGMA busy_timeout` - meaning every connection ran on
    aiosqlite/sqlite3's own implicit default (rollback-journal mode, 5s busy timeout).
    Reproduced standalone: two connections to the same file, one holding a write
    transaction open, the second's write fails at ~5.5s with the exact same error. Most
    2h coincidences (8 of 9 that day) resolved fine within that 5s window; this one
    didn't, most likely because terminal-market's own write (up to 2,593 rows via
    `executemany`) is the single largest write in the whole app and can occasionally run
    long enough to blow past 5s when it overlaps another writer. Fixed in
    `bot/db/database.py` with a new `_configure_connection()` (called from both `init()`
    and `connect()`, since WAL persists in the file itself but `busy_timeout` is a
    per-connection runtime setting that resets on every new connection): enables
    `PRAGMA journal_mode=WAL` (also makes each commit itself faster/cheaper, shrinking
    the window a lock is held at all) and raises `busy_timeout` to 30s. New
    `tests/test_database_concurrency.py`: a fast deterministic PRAGMA-value check, plus
    a real concurrency test holding a write lock for 6s (deliberately past the old 5s
    default, to prove the fix covers contention the old implicit default wouldn't have,
    not just contention either default would tolerate) - both confirmed to fail with the
    exact production error when the fix is temporarily reverted. Side benefit: the full
    test suite got noticeably faster (roughly halved) purely from WAL's cheaper commits.
    228 tests passing (2 new).
45. **A full project audit (`data/full-audit-20260905/AUDIT_REPORT.md`, 15 findings: 4 P1,
    11 P2) landed 2026-09-05 - all 4 P1s fixed and independently verified same day**,
    each confirmed against real code first, then reproduced failing before the fix and
    passing after (fix temporarily reverted, test re-run, restored):
    - **A01 - a rejected listing deletion was reported as successful.** `client.py`'s
      `_request` only ever raised for `_AUTH_ERROR_STATUSES` or a literal `"error"`
      status; any other status (built for GET's soft "nothing matched" cases like
      `no_trades_found`) fell through to "log and return data" - so DELETE
      `/marketplace_listings` rejecting with a real documented status like
      `user_not_verified` (confirmed against `docs/UEX_API_2.0_reference.md`'s own DELETE
      status list) returned normally with `data: null`, and `_cancel_listed_job` reported
      the listing deleted and released the reservation even though nothing was actually
      deleted on UEX. Fixed by making `_request` require an explicit `"ok"` status for
      POST/DELETE specifically (both of this client's only two write endpoints document
      exclusively real rejection reasons alongside `"ok"` - no soft-empty-result case
      exists for either) while leaving GET's existing soft-status handling untouched.
      `tests/test_client_write_status.py` (new) plus
      `tests/test_personal_inventory.py::test_rejected_delete_must_not_release_inventory`.
    - **A02 - a double-click could post the same listing twice.**
      `ConfirmListingView.confirm` (`bot/cogs/marketplace.py`) set `self.resolved = True`
      but never checked it - two already-dispatched callbacks could both get past that
      line before either's `edit_message` round-trip disabled the button on Discord's
      side, so both reached the real POST. Fixed with a check-before-set guard on both
      `confirm` and `cancel`: safe because asyncio is single-threaded and nothing awaits
      between the check and the set, so the second callback to actually run always
      observes the first one's write. `tests/test_marketplace.py::
      test_confirm_listing_view_only_posts_once_on_concurrent_double_click` reproduced
      `await_count == 2` before the fix.
    - **A03 - confirming an uncertain POST's sale could queue a live duplicate.**
      `inventory_confirm_sale` auto-relisted a job's unsold remainder whenever
      `auto_relist` was set, with no check on whether the *original* POST's outcome was
      ever actually confirmed. A job only reaches `needs_confirmation` with `listing_id`
      still NULL via `mark_inventory_post_failed(ambiguous=True)` (a network error or
      missing `id_listing` right after the POST) or `flag_stale_inventory_post_jobs` - in
      both cases UEX's own acceptance of that POST was never verified, so a live,
      untracked listing may already exist. Every *other* `needs_confirmation` path (both
      call sites of `mark_inventory_post_needs_confirmation`) only fires after
      independently observing an empty `GET /marketplace_listings` for that `listing_id` -
      i.e. already confirmed gone - so relisting there was always safe and had to stay
      allowed. Fixed in `confirm_ambiguous_inventory_sale` (`bot/db/database.py`): compute
      `original_listing_unresolved = job["listing_id"] is None` and AND it into the
      returned `auto_relist` flag; the cog surfaces a distinct message telling the user to
      manually check UEX for a stray duplicate before using `/inventory-sell` themselves
      in that case. Releasing the local reservation stays unconditional either way (it
      never touches UEX, so it's always safe) - only the automatic *new POST* is gated.
      `tests/test_personal_inventory.py`:
      `test_uncertain_post_cannot_relist_without_resolving_live_listing`,
      `test_uncertain_post_message_tells_the_user_to_check_uex_manually`, and
      `test_resolved_ambiguous_listing_can_still_auto_relist` (the contrast case, proving
      the fix doesn't over-block the safe path).
    - **A04 - a floor raised during posting could be silently ignored.**
      `set_inventory_minimum_price` deliberately excludes jobs in `'posting'` status from
      its `UPDATE` (a currently-posting job's in-flight write shouldn't be edited out from
      under it) - but `_post_one_job` then used that same frozen `job["minimum_price"]`
      snapshot (read before `claim_inventory_post_job` even ran) for both the custom-price
      floor check and the live-pricing floor, so a floor raised anywhere during the
      pricing fetch's real network round trips (`_fetch_live_price`) was never honored by
      the actual write. Fixed by re-reading the item's live `minimum_price` from
      `get_inventory_item` right before building the POST payload (after pricing
      completes, not before) and re-flooring the recommendation against that live value
      via `dataclasses.replace` (`PriceRecommendation` is frozen) - applies to both the
      custom and computed pricing paths, closing the window regardless of which one hit
      it. `tests/test_personal_inventory.py::test_floor_increase_during_pricing_is_respected`
      and `test_custom_price_still_checked_against_a_floor_raised_during_posting`.

    The remaining 11 P2 findings (recovery fidelity, negotiation-alert scoping, embed
    total-size budgeting, scanner sold-out filtering, data-health staleness, a transient
    DB error killing a collector task, and three deploy/revert-script gaps) are not yet
    fixed - see the audit report for full detail and suggested repair order. 238 tests
    passing (10 new).
46. **All 11 P2 findings from the same audit (entry 45) fixed and independently verified
    the same session** - each confirmed against real code, reproduced failing before its
    fix and passing after (temporarily reverted, test re-run, restored):
    - **A05 - a custom relist price silently became 0.** `confirm_ambiguous_inventory_sale`
      retained `pricing_strategy: custom` into its returned dict but dropped
      `custom_price` entirely; `inventory_confirm_sale`'s replacement-job spec then never
      included it, so `create_inventory_post_jobs` defaulted it to 0 and rejected the
      replacement as below the floor - the user's stack fell out of the automatic system
      with no explanation beyond "could not be rescheduled." Fixed by carrying
      `custom_price` through both the DB method's return value and the cog's spec dict.
      `tests/test_personal_inventory.py::test_custom_price_survives_relist_after_ambiguous_sale_resolution`.
    - **A06 - one user's seen-state suppressed a different user's pending notification.**
      `negotiation_message_seen` was keyed on a bare `message_id PRIMARY KEY` - genuinely
      global, not per-recipient, confirmed straight from the schema. Two different Discord
      users each independently watching the same negotiation (opposite sides, or even both
      watching the same listing) shared one row per message, so whichever user's baseline
      seed or delivered DM reached it first silently marked it seen for the other too.
      Fixed with a `(user_id, message_id)` composite primary key, via the same
      detect-and-rebuild pattern as `_migrate_pricing_strategy_check`
      (`_migrate_negotiation_message_seen_scope`, `bot/db/database.py`) - pre-migration
      rows carried no per-user attribution at all, so each old message_id is copied to
      every user who had alerts enabled *at migration time* (the closest safe
      approximation: it can't under-notify anyone who already saw it via a real poll, and
      a user enabling alerts afterward always re-seeds from scratch regardless of this
      table's contents anyway). `is_negotiation_message_seen`/`mark_negotiation_message_seen`
      now take `user_id`; both call sites in `bot/cogs/negotiation_alerts.py` updated.
      `tests/test_negotiation_alerts.py::test_negotiation_message_seen_is_scoped_per_user`.
    - **A07 - a failed DM was recorded as delivered.** `_notify_user` swallowed
      `discord.HTTPException` (DMs closed, a transient outage) and returned nothing, but
      its caller (`_check_negotiation`) still called `mark_negotiation_message_seen`
      unconditionally right after - a permanently-discarded notification the instant
      `send()` raised, with no path back. Fixed by making `_notify_user` return whether
      delivery actually succeeded, and only marking the message seen when it did; an
      unseen message naturally gets retried on the next 5-minute poll cycle - a real,
      bounded retry, not a special-cased mechanism.
      `tests/test_negotiation_alerts.py::test_failed_dm_delivery_is_retried_not_permanently_discarded`.
    - **A08 - per-field/name limits (1024/256 chars) don't protect Discord's separate
      6000-char TOTAL embed limit.** Confirmed on both cited surfaces: ten valid inventory
      entries reached 7,642 characters, and ten warning-rich routes reached 10,078 -
      neither had any single field anywhere near its own 1024-char cap, so nothing existing
      would have caught it, and Discord rejects the entire send in that case (losing every
      field, not just the overflow). Fixed differently per surface, matching each one's
      existing UX rather than forcing a shared shape: `/inventory` already has real
      page/page_count navigation, so `_paginate_inventory_fields`
      (`bot/cogs/personal_inventory.py`) now splits pages on the total-char budget *in
      addition to* the existing 10-row cap - nothing is dropped, a page that would overflow
      just becomes two pages. `/top-routes` (`_send_ranked_routes`, `bot/cogs/trends.py`)
      has no such paging concept and sends one embed per call, so the shared
      `_add_chunked_fields` helper (`bot/cogs/prices.py`, used by several route commands)
      now returns `False` the moment adding a chunk would push the embed's total past
      budget (measured via discord.py's own `len(embed)`, the same total Discord enforces);
      `_send_ranked_routes` stops adding further routes at that point and appends
      "N more route(s) omitted - message size limit" to the footer, so a truncation is
      visible rather than a silent gap. Routes are already score-sorted, so what's kept is
      always the best-ranked subset. New `tests/test_trends_embed_budget.py` and
      `tests/test_personal_inventory.py::test_inventory_page_fits_the_total_embed_limit_even_with_long_fields`.
    - **A09 - a sold-out listing could be flagged as a live steal.** `find_steals`
      (`bot/uex/scanner.py`) compared price against the fair-price index with no
      availability check at all - a listing marked sold out with zero remaining stock
      still qualified as a 90%-below-average deal, even though nothing is actually
      purchasable at that price. Fixed with an `is_sold_out`/`in_stock<=0` exclusion,
      reusing `_flag` from `bot/uex/inventory.py` rather than duplicating the same
      string/bool/int parsing a second time. An unreported (missing) stock value is *not*
      treated as zero - only a confirmed unavailability excludes a listing.
      `tests/test_scanner.py` gained 4 new cases (sold-out, zero-stock-not-flagged,
      still-flags-in-stock, unreported-stock-not-excluded).
    - **A10 - stored terminal health never aged between collections.**
      `classify_terminal_health` (`bot/uex/data_health.py`) classified purely from UEX's
      own age/TTL fields, captured once at collection time - if the hourly data-health
      collector stops running (a crash, a bug, an outage), the last successfully stored
      row keeps whatever numbers UEX reported back then forever, so a terminal not
      actually re-checked in days could still read "fresh." Fixed by comparing the row's
      own `last_seen` (this bot's local collection timestamp, always present on
      `terminal_data_health_state`) against a new `now` parameter (defaults to real time,
      injectable for tests): past `LOCAL_COLLECTION_STALE_HOURS` (6h - several missed
      cycles' worth of slack above the collector's own 1h interval, not a tight cutoff), a
      "fresh"/"recent" classification downgrades to "unknown" - not "stale", since this is
      doubt about the bot's own data, not a claim that UEX's underlying prices expired; an
      already-stale/limited classification is left alone, since it carries more specific
      information than a generic "unknown" would. `tests/test_intelligence.py` gained 4
      cases (old collection → unknown, recent collection unaffected, missing `last_seen`
      unaffected, staleness never overrides an existing stale/limited status).
    - **A11 - a single recent supply/demand change could disappear entirely.**
      `get_terminal_market_shifts` (`bot/db/database.py`) first restricted to the 24h
      window, then required 2+ observations *inside* it - since this table records changes
      rather than periodic samples, a long-stable market with exactly one recent change
      has only one in-window row and was silently dropped, however large that change was.
      The first fix attempt (compare against the closest baseline strictly *before* the
      window) broke an existing, equally valid case: a commodity/terminal pair only ever
      observed recently, with no earlier baseline at all (nothing predates the window,
      e.g. newly tracked) - `test_terminal_market_shifts_compare_oldest_and_newest_observation`
      caught this immediately (both its observations sit inside a 2-hour span). The actual
      fix ranks candidate baselines in priority order per pair - prefer the most recent
      observation at or before the window start, however old; fall back to the earliest
      observation still inside the window otherwise - via one combined ranked CTE rather
      than two separately-joined ones, so both cases resolve correctly in a single query. A
      pair with no observation earlier than its own latest one (a single-ever data point)
      still has no baseline candidate and is correctly excluded, same as before. Two new
      tests in `tests/test_intelligence.py` (single-change-against-an-old-baseline,
      single-observation-pair-excluded) alongside the pre-existing multi-observation test,
      all three now passing together.
    - **A12 - a transient DB error could permanently stop marketplace collection.**
      `snapshot_item_activity` (`bot/cogs/marketplace.py`) only wrapped its UEX fetch in
      try/except; the DB write (`upsert_marketplace_item_activity`) and two further steps
      (`upsert_marketplace_tier_stats`, the summary-logging queries) sat unguarded -
      `discord.ext.tasks`' own auto-reconnect only covers a specific set of network
      exceptions, not arbitrary ones, so an uncaught `sqlite3.OperationalError` (e.g. a
      lock collision with another collector writing at the same moment) permanently killed
      this hourly loop until the bot was restarted, confirmed by directly starting the real
      decorated task with an injected error and checking `.failed()`. Fixed by wrapping all
      three remaining unguarded steps in their own try/except, matching the pattern
      `update_liquidity_scores` already used - one failed step no longer prevents the
      others from running, and no failure here ever escapes the loop.
      `tests/test_marketplace.py::test_transient_database_error_does_not_kill_marketplace_collector`.
    - **A13 - deployment's missing-pip abort bypassed its own rollback.** bash's `ERR`
      trap does not fire for an explicit `exit N` (only for a command that itself fails
      under `set -e`) - `deploy_and_backup.sh`'s missing-virtualenv branch calls `exit 1`
      directly, which `trap rollback_on_failure ERR` silently let bypass the promised
      rollback entirely, leaving the service stopped with no recovery attempted. Fixed by
      switching to `trap rollback_on_failure EXIT`, which fires on every termination path
      (a failing command, an explicit exit, or normal completion) - `rollback_on_failure`'s
      own `DEPLOY_SUCCEEDED`/`SERVICE_STOPPED` guards are what keep it a no-op on success,
      not the trap type, so this needed no other change. Verified directly: a throwaway
      harness reproducing the same trap/guard structure confirmed rollback now fires on an
      injected `exit 1` where it previously wouldn't have.
    - **A14 - revert still assumed the wrong Pi virtualenv path.** Unlike
      `deploy_and_backup.sh` (fixed in entry from a prior session), `revert_last_deploy.sh`
      still hardcoded `.venv/bin/pip`, so a requirements-changing revert on the Pi (which
      uses `venv`, no dot) would fail after the code/DB were already restored but before
      the service restarted. Fixed with the identical `.venv`-then-`venv` detection.
      Verified directly (three branches - `.venv` present, `venv` present, neither -
      confirmed to resolve correctly via a throwaway harness using `-f` checks, since
      Windows Git-Bash's `/tmp` doesn't honor `chmod +x` for a reliable `-x` test - same
      known limitation as before; the real Linux Pi is unaffected).
    - **A15 - revert wrote a backup its own loader couldn't read.** The pre-revert
      snapshot `revert_last_deploy.sh` writes before undoing a revert (so the revert itself
      is undoable) only recorded `commit`/`db_path` into `meta.txt`, but the loader
      unconditionally expands `timestamp_utc` and `branch` under `set -u` - reverting to
      *that* snapshot later (undoing the undo) crashed with `timestamp_utc: unbound
      variable` before touching anything. Fixed by writing the same complete 4-field
      format `deploy_and_backup.sh` already uses, and defensively defaulting the two
      informational-only fields (`${timestamp_utc:-unknown}`, `${branch:-unknown}`) at
      their one point of use, so a meta.txt from any other source missing just those two
      degrades gracefully instead of crashing - `commit`/`db_path` stay hard-required via
      the pre-existing explicit checks, since the revert logic actually needs them.
      Verified directly: the fixed writer's output loads cleanly, the defensive defaults
      handle the old incomplete format, and removing the defaults reproduces the exact
      original crash against that same old format.

    256 tests passing (18 new since entry 45).
47. **A follow-up review of `b1170e8`/`bd2d50b` (`data/audit-bd2d50b/REVIEW.md`, 2026-09-05)
    found 5 P2 gaps INTRODUCED BY those two fix rounds themselves - not new independent
    defects, but places where a fix was subtly incomplete or its own regression tests
    happened to bypass the exact mechanism that still had a hole.** All 5 fixed and
    verified the same session, each confirmed to fail without its fix and pass with it:
    - **A failed DM still let the negotiation checkpoint advance.** The A07 fix (entry 46)
      made `_check_negotiation` skip marking a failed-delivery message as seen, but the
      function still unconditionally `return`ed `True` - so `poll_negotiation_messages`
      still advanced that negotiation's `date_modified` checkpoint. Since the poller skips
      any negotiation whose `date_modified` hasn't moved past its checkpoint, the
      undelivered message was never retried unless the negotiation got further, unrelated
      activity later. A07's own regression test called `_check_negotiation` directly,
      bypassing the poller's checkpoint gate entirely - missing exactly this interaction.
      Fixed by tracking `all_delivered` across the loop and returning that instead of a
      hardcoded `True`. New test drives two real `poll_negotiation_messages` cycles (not
      `_check_negotiation` directly) with delivery failing then succeeding.
    - **The A11 (entry 46) fallback baseline picked the wrong end of the window.** The
      unified ranked-candidates CTE ordered every tier `... DESC` - correct for the
      pre-window-baseline tier (want the closest one to the window boundary, i.e. most
      recent), but wrong for the in-window fallback tier, which needs the EARLIEST
      in-window observation, not the most recent. A newly tracked pair with 3+ in-window
      observations (100 @ -3h, 600 @ -2h, 200 @ -1h = latest) picked -2h (600) as
      "baseline" instead of -3h (100), reporting -400 instead of the correct +100 - the
      existing 2-observation test couldn't distinguish "most recent other row" from
      "earliest row" since with only 2 rows they're the same row. Fixed by splitting back
      into two separately-ranked CTEs (`pre_window_baseline` DESC, `in_window_earliest`
      ASC) and `COALESCE`-preferring the pre-window one - each tier gets the ordering it
      actually needs. Also made the window boundary consistent with the "at or before"
      policy stated in the fix's own docstring (`windowed` now `>`, `pre_window_baseline`
      now `<=`, complementary rather than both using non-matching comparisons). New test
      reproduces the exact 3-observation case; the 2-observation and single-observation
      tests from entry 46 still pass unchanged.
    - **A confirmed rejection was still classified as ambiguous.** The A01 fix (entry 45)
      made `UexClient._request` raise for any non-"ok" POST/DELETE status, but
      `_post_one_job`'s classifier still matched `str(exc)` against the OLD message
      prefixes (`"uex api error"`, `"uex auth error"`, `"quota reached"`) to decide
      "definitely rejected" vs. "ambiguous" - the new `"UEX rejected POST ..."` message
      never matched any of them, so a definite, documented rejection
      (`user_active_listings_limit_reached`) was treated as ambiguous, reserving inventory
      and telling the user to manually check for a listing UEX never created. Root cause:
      classifying an outcome by parsing exception message text is inherently fragile to
      message-format changes - exactly what A01 did while fixing something else entirely.
      Fixed structurally: new `UexRejectedError(UexApiError)` (`bot/uex/exceptions.py`)
      marks a response UEX explicitly and definitely rejected; `UexAuthError` and
      `UexRateLimitError` now inherit from it (both were already treated as definite by
      the old string classifier); `_request`'s two raise-on-rejection sites now raise
      `UexRejectedError`; `_post_one_job` now checks `isinstance(exc, UexRejectedError)`
      instead of message prefixes. Stable against any future message-text change.
    - **The A08 (entry 46) route-embed budget didn't reserve for the real footer.**
      `_add_chunked_fields`'s 100-char reserve assumed only a short truncation notice would
      follow, but `/top-routes`' real footer (explanation + refresh timestamp + ship note)
      is attached AFTER the field loop and can run well past 100 characters - confirmed to
      let the final assembled embed land at 6,009 characters (254-char footer) with
      longer-than-fixture terminal names. Fixed by computing and attaching the real footer
      BEFORE the field loop in `_send_ranked_routes`, so `_add_chunked_fields`' own
      `len(embed)` check already reflects it; the omission-count suffix is appended
      afterward as a short, bounded addition the existing reserve still covers. Applied the
      same reordering to `/best-route`'s two branches and `/multi-stop-route`'s per-route
      embed in `bot/cogs/prices.py` for consistency, since all three had the identical
      footer-after-loop shape (`/multi-stop-route`'s already has a full plain-text fallback
      on `discord.HTTPException` that independently guarantees no data loss even before
      this fix, so it was lower risk, but still worth correcting to avoid needlessly
      triggering that fallback). New test sweeps terminal-name padding 0-150 checking
      `len(embed) <= 6000` throughout, reproducing the exact 6,009-char/254-char-footer
      case from the review at padding=80.
    - **The A08 budget check could keep a route but silently drop its trailing warning.**
      `_add_chunked_fields` added each chunk of a logical field one at a time, checking
      budget before each - so a route whose first chunk (price/summary) fit but whose
      second chunk (a cargo-risk warning, which lands in a trailing continuation chunk)
      didn't would end up with its first chunk visible and its warning silently missing.
      The caller only tracks whole-route omission, so this route wasn't even counted as
      "omitted" in the footer - it looked like a normal, fully-displayed, warning-free
      (i.e. safe-looking) route. Fixed by making `_add_chunked_fields` preflight the total
      length of ALL chunks before adding any of them - all-or-nothing, never partial. New
      `tests/test_prices_chunked_fields.py` unit-tests the helper directly (reproducing the
      review's exact byte-length fixture); `tests/test_trends_embed_budget.py` adds an
      end-to-end sweep confirming every displayed route field carries "Cargo risk:" text,
      reproducing the review's route-5-visible-without-its-warning case exactly.

    All 6 of the review's own probes (`data/audit-bd2d50b/test_fix_review.py`) pass against
    the fixes. 264 tests passing (8 new).
48. **A second follow-up review of `b95390c` (`data/audit-b95390c/REVIEW.md`, 2026-09-05)
    found 2 more P2 gaps - both regressions from entry 47's own fixes, the same pattern as
    entry 47 itself.** Both fixed and verified the same session:
    - **`/multi-stop-route`'s warnings section could vanish with the route embed still
      "successfully" sent.** Entry 47's atomic `_add_chunked_fields` fix is exactly right
      for a per-route logical field (never show a route with its warning silently
      missing) - but `/multi-stop-route` also uses it for ONE call covering the entire
      accumulated warnings section for a route, and ignored its return value. If the leg
      fields + route summary already consumed most of the 6000-char budget, the warnings
      call could return `False` and add NOTHING - the resulting smaller, warning-free
      embed then sends without raising `discord.HTTPException`, so the existing
      too-large plain-text fallback (which independently rebuilds the full warning list)
      never triggers. Every cargo-risk/cross-system/stale-health warning disappears with
      no visible sign anything was omitted. Fixed by checking the warnings call's return
      value and manually entering the same fallback path used for a real send failure.
      New `tests/test_route_send_shape.py::
      test_multi_stop_route_falls_back_to_plain_text_when_only_the_warnings_section_overflows`
      (a controlled 3-leg/3-commodity-per-leg route, following the review's own approach
      of injecting a fixed route via `monkeypatch` rather than trying to craft real market
      data that happens to land on this exact budget boundary).
    - **The 3-observation ordering fix (entry 47) still mixed two different baseline
      rows' measurements.** The `baseline` selection used `COALESCE(pwb.scu_buy,
      iwe.scu_buy)` and, separately, `COALESCE(pwb.scu_sell, iwe.scu_sell)` - column by
      column, not row by row. Whenever the real pre-window baseline row (`pwb`) exists
      but has just ONE of its two measurements NULL, the OTHER measurement silently came
      from a completely different row (the in-window fallback, `iwe`) - presenting one
      "since baseline" comparison actually built from two different points in time.
      Confirmed: a 48h-old baseline (supply unknown, demand 500) plus in-window rows at
      -3h (600, 400) and -1h/latest (200, 300) reported previous_supply=600 (borrowed
      from -3h) alongside previous_demand=500 (correctly from the 48h baseline) - a
      fabricated -400 supply_change describing no real comparison. Fixed with a
      `baseline` CTE that picks the row ONCE (`pwb` if it exists at all via `CASE WHEN
      pwb.id_commodity IS NOT NULL`, else `iwe`) and takes both measurements from that
      one row - a genuinely NULL measurement on the chosen row stays NULL, and its
      `*_change` becomes NULL too (not a number computed against a substituted value),
      which `intelligence_brief.py`'s `if r["supply_change"]` ranking filter already
      excludes naturally since `None` is falsy - no downstream handling needed. New
      `tests/test_intelligence.py::
      test_terminal_market_shifts_never_mixes_measurements_from_two_baseline_rows`.

    Both of the review's own probes (`data/audit-b95390c/test_followup.py`) pass against
    the fixes. 266 tests passing (2 new).
49. **Self-directed audit of the whole `be40410..bcf9631` fix chain (2026-09-05/06), not
    prompted by an external review this time** - two general-purpose subagents each
    independently audited half the changed files (data/API layer vs. Discord-cogs/scripts),
    plus a `security-review` skill pass over the same range. The security pass found
    nothing (this chain only strengthens existing security properties - see its own report
    for the specific areas checked and cleared). The two correctness subagents together
    found 9 more real gaps, all following the exact same shape this whole chain has shown
    repeatedly: a shared helper's contract improves, and a caller nobody re-checked keeps
    the old, now-unsafe assumption. All 9 fixed and independently verified:
    - **`/best-route`'s two branches never checked `_add_chunked_fields`'s return value**
      (`bot/cogs/prices.py`) - unlike `/top-routes` (trends.py), which already stops and
      discloses. A route past budget just vanished with no "N more omitted" note. Fixed
      identically on both branches (the primary UEX-routes path and the derive-routes-
      ourselves fallback), each independently, since they're materially different code
      paths sharing only the same bug shape.
    - **`/multi-stop-route`'s per-leg loop had the same unchecked-return-value gap** - and
      it's worse than a missing disclosure: the route's title and "Route summary" field
      both unconditionally describe ALL of `route.legs` regardless of which leg fields
      actually got added, so a silently-dropped middle leg left the embed
      self-contradictory (claims N legs, shows fewer, still totals profit for all N).
      Fixed by tracking `all_legs_fit` and folding it into the existing `embed_too_large`
      check already used for the warnings section (entry 48) - a dropped leg now routes
      into the same full-fidelity plain-text fallback as a real send failure. Found and
      fixed a second bug while implementing this: the gate right after
      (`if warnings_fit:`) only checked the warnings flag, not the combined
      `embed_too_large` - so a route with a dropped leg but warnings that DID fit would
      still have sent the incomplete embed anyway. Changed to `if not embed_too_large:`.
    - **`/mixed-routes` had no embed-size budget protection at all**, and batches up to 5
      embeds into ONE message with no try/except. Discord enforces its 6,000-char embed
      limit as a SUM across every embed in one message, not per individual embed -
      confirmed by this same codebase's own comment in `/multi-stop-route` (which
      switched to one-embed-per-message after discovering exactly this in testing).
      Reproduced separately: 5 realistic routes each measured ~2,092 chars individually
      (fine) but ~10,460 combined - an unhandled `discord.HTTPException`, the exact
      "stuck thinking, no followup ever sent" failure this codebase already fixed once for
      `/multi-stop-route` and never checked for `/mixed-routes`. Fixed by switching the
      warnings section to the atomic `_add_chunked_fields` (checked), building a
      plain-text fallback string per route alongside each embed, and wrapping the batched
      send in the same try/except-then-fallback pattern already proven for
      `/multi-stop-route`.
    - **`ConfirmDeleteListingView` had no double-click guard at all**
      (`bot/cogs/marketplace.py`) - unlike its sibling `ConfirmListingView` (fixed under
      A02), which shares the identical real-DELETE-behind-a-button shape. Fixed with the
      same check-then-set `resolved` guard, applied to both `confirm` and `cancel`.
    - **`revert_last_deploy.sh` had no rollback trap at all** - unlike
      `deploy_and_backup.sh` (fixed under A13), any failure between stopping the service
      and restarting it left the bot down with no automatic recovery. Adapted (not
      copied) for this script's different shape: `deploy_and_backup.sh` never overwrites
      the DB so its rollback only restores the commit, but `revert_last_deploy.sh` DOES
      overwrite `db_path` partway through - so its `rollback_on_failure` also restores
      the DB from the just-taken `PRE_REVERT_DIR` snapshot whenever the failure happens
      after that overwrite. `CURRENT_COMMIT`/`CURRENT_BRANCH` moved to the top of the
      script (before anything destructive) so they're always defined by the time the trap
      could ever need them. Verified via a throwaway harness simulating a mid-script
      failure after the DB overwrite: confirmed the DB is restored, the original commit
      checked out, and the service restarted.
    - **`revert_last_deploy.sh`'s closing note still referenced `$branch` unguarded**,
      unlike line 44's `${branch:-unknown}` (A15's own fix, applied to only one of the two
      places `$branch` appears) - a meta.txt missing that field would crash on the very
      last line under `set -u`, AFTER the DB restore/checkout/restart had already fully
      succeeded, reporting a false failure at the least helpful possible moment.
    - **A DELETE retried after a network error, then rejected, was misclassified as a
      definite rejection.** `UexClient._request` never auto-retries POST after a network
      failure (the request may have already reached UEX), but DOES retry DELETE (documented
      as safe since "a repeated DELETE just gets listing_not_found the second time") - true
      before A01, but A01 made ANY non-"ok" DELETE status raise `UexRejectedError`
      ("definitely nothing happened, no reconciliation needed"). A `listing_not_found` on a
      network-retried DELETE is genuinely ambiguous, though: it could mean the listing never
      existed, OR that the FIRST (lost-response) attempt already deleted it. Fixed by
      raising the plain, ambiguous `UexApiError` instead specifically when `method ==
      "DELETE" and last_error is not None` (i.e. this attempt followed an earlier network-
      level failure) - a DELETE rejected on its first attempt is untouched, still a genuine
      `UexRejectedError`. `_cancel_listed_job` (`personal_inventory.py`) doesn't currently
      branch on the exception type for this call, so this fix's practical effect today is
      restoring the accuracy of `UexRejectedError`'s own contract for any future caller that
      reasonably trusts it (exactly why that type was introduced in the first place -
      entry 47's finding 3).
    - **`format_health_note` never learned about A10's new "unknown" cause.**
      `classify_terminal_health` can reach `status == "unknown"` two structurally different
      ways: UEX's own TTL metadata being absent (the original cause), or UEX's metadata
      saying "fresh" while the BOT's own collection has gone stale (A10, entry 46) - but
      `format_health_note` kept hardcoding "TTL metadata missing" for both, which is
      actively wrong for the second cause (the metadata is very much present and says the
      opposite). Confirmed self-contradictory in practice: a locally-stale row showed
      "TTL metadata missing; last update 0d ago" - claiming metadata is missing while
      quoting an age figure that came from that same "missing" metadata. Fixed by adding
      `TerminalDataHealth.locally_stale: bool` (set by `classify_terminal_health` at the
      same point it downgrades to "unknown" for this reason) and branching on it in
      `format_health_note` for a message that actually describes what's wrong.

    9 new regression tests, each confirmed to fail without its fix and pass with it.
    275 tests passing.
50. **A fourth external follow-up review (`data/audit-b21aba0/REVIEW.md`, 2026-09-06),
    against entry 49's own commit, found 3 more gaps - confirming the staging note's own
    prediction that this chain hadn't necessarily terminated.** All 3 fixed:
    - **`revert_last_deploy.sh`'s `DB_OVERWRITTEN` flag was set AFTER the destructive
      copy succeeded, not before.** `cp` can fail partway through (disk exhaustion, an
      I/O error) after already truncating/partially overwriting `db_path` - under
      `set -e` that failure exits immediately, so a flag set only on success left
      `rollback_on_failure` thinking the DB was never touched, skipping restoration of a
      destination that might now hold a partially-written, corrupt file. Verified via a
      throwaway harness reproducing the exact failure both ways: with the flag set
      after the copy, a simulated mid-copy failure left the corrupted content in place;
      with it moved before the copy, the same failure correctly triggered restoration
      from `PRE_REVERT_DIR`. Also brought this script's `PRE_REVERT_DIR` snapshot and its
      rollback restoration up to parity with `deploy_and_backup.sh`'s own backup step,
      which already backs up the `-wal`/`-shm` sidecars alongside the main DB file -
      this script's pre-revert snapshot and its recovery path had never done either.
    - **`/mixed-routes`' plain-text fallback (added earlier this session) dropped the
      footer entirely** - which is where the `route.is_exact` approximation disclosure
      and the budget/space-only/capital-access notes actually live. An approximate
      route's qualification silently vanished the moment the batch send was rejected or
      a route's own warnings didn't fit, unlike `/multi-stop-route`'s fallback, which
      already includes its equivalent disclosure explicitly. Fixed by appending `footer`
      itself to each route's fallback text block.
    - **The 3-observation/NULL-baseline fix (entry 47/48) only made the BASELINE side of
      `get_terminal_market_shifts` NULL-safe - the CURRENT (`latest`) side was still
      wrapped in `COALESCE(latest.scu_buy, 0)`.** A known baseline (500) paired with a
      genuinely unknown current value (UEX simply didn't report `scu_buy` this cycle)
      computed `0 - 500 = -500`, inventing a complete-depletion shift that
      `current_supply` itself correctly reports as unknown, not zero. Fixed by making
      each `*_change` NULL whenever EITHER side is NULL, symmetrically (`CASE WHEN
      baseline.scu_buy IS NULL OR latest.scu_buy IS NULL THEN NULL ELSE latest.scu_buy -
      baseline.scu_buy END`), removing the now-unnecessary `COALESCE`-to-zero entirely
      rather than layering a second guard on top of it.

    3 new regression tests (2 promoted from the review's own probes, 1 shell-only finding
    verified via harness rather than pytest, matching this repo's established practice for
    scripts), each confirmed to fail without its fix and pass with it. 277 tests passing.
51. **A fifth external follow-up review (`data/audit-33d659f/REVIEW.md`, 2026-09-06),
    against entry 50's own commit, found 1 more gap in the same function entry 50 had just
    touched.** `revert_last_deploy.sh`'s `rollback_on_failure` moving `DB_OVERWRITTEN=1`
    before the destructive copy (entry 50) correctly fixed the skipped-restoration path,
    but the *recovery* copy itself (`cp "$PRE_REVERT_DIR/..." "$db_path"`) still only did
    `|| echo "...fix manually." >&2` on failure and fell straight through to sidecar
    handling, `git checkout`, and an unconditional `sudo systemctl start` - so if the
    original copy failed for a persistent reason (disk/I/O problem), the recovery copy
    could fail the exact same way, and the bot would still be started against whatever
    was left in `db_path` (unrestored, possibly still the partially-written file from the
    original failure). The sidecar cleanup/copy loop ran unconditionally afterward too,
    regardless of whether the main file actually came back. Verified via a throwaway
    harness (extracting the real `rollback_on_failure` function verbatim via `sed` and
    driving it with mocked `cp`/`git`/`sudo`, matching entry 50's own verification style):
    confirmed the pre-fix function called `systemctl start` in all three failure
    scenarios (main DB restore cp fails, sidecar restore cp fails, `git checkout` back to
    `CURRENT_COMMIT` fails) - none of the three left the service stopped. Fixed by
    tracking a `restore_ok` flag through every recovery step (main DB cp, each sidecar cp,
    and `git checkout`) and gating the final `sudo systemctl start` on all of them having
    actually succeeded; on any failure the handler now says so explicitly and leaves the
    service stopped rather than starting it against unverified state. `git checkout`
    failure was folded into the same gate even though the review's reproduction only
    named the DB/sidecar copies - it's the identical "continue past a failed recovery
    step toward an unconditional restart" shape, one line further down in the same
    function, and entry 49's own generalized lesson is to check a fix's bug shape against
    every place it appears, not just the specific line a report named. Re-ran the same
    harness against the fix: all three failure scenarios now correctly leave the service
    stopped, and the clean-recovery control case still restarts normally. 277 tests
    passing (bash-only fix, no new pytest cases - matching entry 50's precedent for
    shell-script findings).
52. **Saved Trading Preferences (roadmap item, not an audit fix) - a new
    `bot.cogs.trading_preferences` cog storing per-user route-filter defaults, applied by
    `/best-route`, `/top-routes`, `/mixed-routes`, and `/multi-stop-route` whenever their
    matching option is left unset.** `/set-trading-preferences` (space-only,
    capital-ship-access, auto-load-only, system, risk-tolerance - all optional, only
    passed fields change, matching `negotiation_alert_settings`'s partial-update UPSERT
    idiom via a `bot/uex/trading_preferences.py` `UNSET` sentinel), `/clear-trading-
    preferences`, `/my-trading-preferences`. Two design decisions made with the user
    before implementation, since neither mapped cleanly onto anything that already
    existed:
    - **"Capital-ship access" is a new independent force-on toggle, not just "use my
      capital ship."** Previously, `capital_access_only` in `build_mixed_routes`/
      `build_multi_stop_routes` was ONLY ever derived from `requires_capital_cargo_access
      (ship_vehicle)` - there was no way to preview capital-tier routes without actually
      setting a capital ship as your default. The saved preference now ORs into that same
      variable (`requires_capital_cargo_access(ship_vehicle) or prefs["capital_ship_
      access"]`) rather than replacing it, so a genuine capital ship still always
      triggers the filter regardless of the preference. Per the user's own spec ("extra
      large hangers or external freight elevators, docking is always buggy"),
      `supports_capital_cargo_access` (`bot/uex/mixed_routes.py`) was also fixed to check
      the terminal's own `has_freight_elevator` field - already joined into every market
      row by `get_mixed_route_market_rows` (`t.has_freight_elevator` has been in that
      SELECT since before this feature) but never actually checked by this function,
      which only looked at `has_loading_dock`/`station_has_loading_dock` and
      `station_pad_types`. `has_docking_port` (a real, separate `/terminals` field per
      `docs/UEX_API_2.0_reference.md`) is deliberately never referenced - Star Citizen's
      docking-collar mechanic is exactly the unreliable case the user wanted excluded, and
      UEX's own doc-comment convention (`/commodities_routes`' `has_loading_dock_*`
      fields are documented as `// external freight elevator / autoload area`) confirms
      `has_loading_dock` means freight/autoload infrastructure, not the docking mechanic,
      so including it was already safe.
    - **Risk tolerance is stored and shown, but deliberately NOT enforced yet.** The
      user chose "store now, filter later" over building real filtering immediately.
      `risk_tolerance` accepts low/medium/high via `/set-trading-preferences` and is
      surfaced in `/my-trading-preferences` and route-command footers via
      `describe_active_preferences`, but no route command excludes any commodity based on
      it - every occurrence is labeled "(not yet enforced)" so this isn't mistaken for a
      real guarantee. Building the actual filter (against `is_illegal`/`is_explosive`/
      `is_volatile_qt`/`is_volatile_time`/`is_buggy`) is future work. (Built later: see
      entry 104. Then removed altogether: see entry 114.)

    A real scoping gap, surfaced deliberately rather than silently: **space-only and
    capital-ship-access preferences only affect `/mixed-routes` and `/multi-stop-route`**,
    because those are the only two commands whose underlying pure functions
    (`build_pair_opportunities`) already support `space_only`/`capital_access_only` as
    filters at all - `/best-route` and `/top-routes` have no equivalent filter capability
    today (they don't use `get_mixed_route_market_rows`/`build_pair_opportunities` at
    all). Extending those two commands to support space-only/capital-ship filtering would
    mean porting filtering logic across genuinely different code paths - correctly
    bucketed as part of the future Centralized Route Presentation roadmap item, not
    silently done here under a "low complexity" feature. `auto_load_only` and
    `preferred_system`, by contrast, already existed uniformly on all 4 commands, so
    those two preferences apply everywhere. `/my-trading-preferences` and
    `/set-trading-preferences`'s option descriptions both say "mixed-routes/multi-stop-
    route only" next to the two scoped fields so this isn't discoverable only by reading
    code.

    Verified end-to-end, not just via pytest: stopped the live Pi service (same Discord
    bot token as local dev, confirmed with the user first since running both
    simultaneously would fight over one gateway connection), ran the local bot with
    `PYTHONUNBUFFERED=1` and confirmed `Loaded extension bot.cogs.trading_preferences`
    and `Synced 59 commands` (was 56) with no errors, then immediately restarted the Pi
    service (confirmed back to normal, 56 commands - the Pi hasn't been redeployed with
    this feature yet). Actually invoking the new commands in a live Discord server was
    not completed this round (Claude in Chrome wasn't connected, and downtime on the live
    Pi bot was minimized by not troubleshooting that further) - that's the one item on
    `CONTRIBUTING.md`'s pre-flight checklist still open for this feature. 21 new tests in
    `tests/test_trading_preferences.py` (pure formatting, DB partial-update semantics,
    cog command behavior, and route-command wiring) plus 2 new assertions in
    `tests/test_mixed_routes.py` for the `has_freight_elevator`/`has_docking_port` fix.
    298 tests passing.
53. **Default ship folded into Saved Trading Preferences (user follow-up on entry 52) -
    `user_ship_preference` is superseded by a `ship_name` column on
    `user_trading_preferences`, and a real SQLite grammar limitation was found and
    worked around along the way.** The user's reasoning: a ship shapes route
    recommendations the same way space-only/auto-load/system do, so it belongs in the
    same saved-preferences row, not a separate table. `get_default_ship`/
    `set_default_ship`/`clear_default_ship` (`bot/db/database.py`) are now thin wrappers
    over `get_trading_preferences`/`set_trading_preferences` - `/set-default-ship`,
    `/clear-default-ship`, and `/my-ship` (`bot/cogs/ships.py`) needed zero code changes
    beyond a docstring, since they only ever called those three methods by name.
    `/set-trading-preferences` gained a `ship` option with the same `resolve_ship`
    validation and `ship_name_autocomplete` `/set-default-ship` already used. Two
    deliberately different clear semantics: `/clear-default-ship` only clears the ship
    (`clear_default_ship` reads the current value first, so its existing bool-return
    contract - "was anything actually cleared" - still holds); `/clear-trading-
    preferences` now clears the ship too, since it's the same row (`DELETE FROM
    user_trading_preferences`) - both the command description and confirmation message
    say so explicitly, since this is a real behavior change from entry 52's version of
    that command.

    **Migrating real, already-live data**: the Pi already has a real user's saved ship
    in `user_ship_preference` (confirmed against a copy of the local dev DB too - a
    `Polaris`, coincidentally a capital ship). `_migrate_ship_preference_into_
    trading_preferences` (`bot/db/database.py`, called from `init()` after
    `_run_migrations` so the new `ship_name` column exists first) copies it over,
    designed to run on every startup, not once: new rows are inserted where none exist
    yet, and a NULL `ship_name` on an existing row is backfilled - but a `ship_name`
    already set via the new path (`/set-trading-preferences` or `/set-default-ship`,
    both of which write here now) is never overwritten by a stale value from the old
    table on a later restart. `user_ship_preference` itself is left in place, unwritten,
    matching this codebase's additive-only/never-drop convention for tables that have
    held real data.

    **A genuine SQLite grammar limitation, not a typo**: the first version of that
    migration used one statement - `INSERT INTO user_trading_preferences (...) SELECT
    ... FROM user_ship_preference ON CONFLICT(user_id) DO UPDATE SET ... WHERE
    ship_name IS NULL` - and failed with `near "DO": syntax error` on this project's
    actual SQLite build (3.50.4, bundled with Python 3.13). Confirmed via a standalone
    repro this ISN'T a mistake in the query: SQLite's own documented upsert-from-SELECT
    example (the `phonebook2`/`tempPhonebook` example from sqlite.org's UPSERT page)
    fails identically on this build, while the exact same `ON CONFLICT DO UPDATE`
    clause after `INSERT INTO ... VALUES (...)` (used everywhere else in this file)
    works fine - the limitation is specifically pairing `ON CONFLICT` with an INSERT
    whose source is a SELECT, not `ON CONFLICT`/`DO UPDATE` in general. `DO NOTHING`
    and a CTE-wrapped SELECT both failed the same way, ruling out `DO UPDATE`
    specifically or the SELECT's own shape as the cause. Worked around with two plain
    statements (an `INSERT ... SELECT ... WHERE user_id NOT IN (...)` for brand-new
    rows, then an `UPDATE ... SET ship_name = (SELECT ...) WHERE ship_name IS NULL AND
    user_id IN (...)` for backfilling existing rows) instead of hunting for alternate
    upsert syntax - both statement forms are unambiguously supported, and the two-step
    version was verified for correctness and idempotency (new-row, backfill, and
    already-set-don't-clobber cases, run 3x in a row) before being trusted. Worth
    remembering if a future migration reaches for `INSERT ... SELECT ... ON CONFLICT
    DO UPDATE/NOTHING` again on this project: it doesn't work here regardless of how
    correct the SQL looks against SQLite's own docs - test it standalone first.

    Verified against real data, not just synthetic tests: ran the actual migration
    against a byte-for-byte copy of the local dev database (which has one real saved
    ship) and confirmed the ship migrated correctly and stayed stable across 3 repeated
    `init()` calls - the first attempt at this check appeared to fail (`ship_name` came
    back `None`), which turned out to be a test-harness artifact (a git-bash-style
    absolute path like `/c/Users/...` doesn't resolve correctly when handed to the
    native Windows Python 3.13 used for this check, silently opening a fresh empty
    database at a misinterpreted path instead of erroring) - re-run with a plain
    relative path confirmed the migration was correct all along. Also re-ran the same
    stop-Pi/run-local/restart-Pi verification as entry 52 (same live token constraint):
    confirmed `Loaded extension bot.cogs.trading_preferences` and `Synced 59 commands`
    against the real local dev DB (not just a fresh test DB) with no errors, and
    confirmed via direct query afterward that the real `Polaris` row had actually been
    copied into `user_trading_preferences`. 10 new tests (migration correctness/
    idempotency/non-clobbering, ship round-trip through the new storage, clear-ship-only
    vs. clear-everything semantics). 308 tests passing.
54. **Load-Limiting Explanations (roadmap item) - every `/mixed-routes`/`/multi-stop-route`
    cargo item now says which constraint actually capped its quantity: stock, demand,
    cargo space, or budget.** `MixedCargoItem` gained a `limiting_factors: tuple[str,
    ...]` field (`bot/uex/mixed_routes.py`), and a proof (in `allocate_pair_cargo`'s
    docstring) that every item is provably capped by at least one of the four: since
    every included item has strictly positive profit per unit, an item below its own
    stock/demand cap must be capacity- or budget-bound instead, or a strictly more
    profitable allocation (one more unit of that item) would have been found and chosen
    instead. That proof only holds for `_exact_allocate`'s FINAL/aggregate totals,
    though - it explores every valid combination jointly, not sequentially, so nothing
    about "what remained at some intermediate point" matters there. `_greedy_fill` is
    different: it processes commodities in a fixed order and never revisits an earlier
    one once a later one consumes more of the shared capacity/budget pool, so it needs
    each item's own LOCAL remaining capacity/budget at the moment it was actually picked,
    not the final totals after the whole pass. Confirmed this distinction matters, not
    just theoretically: a standalone repro using final-aggregate values for the greedy
    path misattributed an item that was genuinely only budget-bound as also "cargo
    space"-bound, purely because a later item exhausted whatever capacity happened to
    remain - `test_greedy_path_does_not_misattribute_an_earlier_budget_bound_item_as_
    cargo_space` (`tests/test_mixed_routes.py`) reproduces this exact scenario through
    the public `allocate_pair_cargo` API (2 real commodities + 7 low-profit fillers to
    force the greedy path past `EXACT_SEARCH_MAX_CANDIDATES`) and was verified to fail
    against the aggregate-based version before being restored to the correct local-value
    one.

    Display: replaced the old imprecise per-item warning (`"origin stock limits this
    load to N SCU"`, which fired whenever the market's own stock/demand was below the
    ship's FULL capacity - not necessarily related to why THIS item's actual allocated
    quantity ended up what it did) with a warning built from the new precise
    `format_limiting_factors(item.limiting_factors)` in both `/mixed-routes` and
    `/multi-stop-route`. First attempt put this text inline on the cargo line itself
    instead of in the `warnings` list - wrong, because `/multi-stop-route`'s plain-text
    overflow fallback explicitly omits per-leg cargo-line detail ("Full leg-by-leg cargo/
    distance details omitted") and only carries `warnings`, so the new explanation would
    have silently vanished in exactly the large/complex-route scenario where it matters
    most. Moved into `warnings` instead, matching where the old (now-replaced) stock/
    demand warning already lived - `test_multi_stop_route_fallback_preserves_warnings`
    (already existing, updated for the new wording) confirms this survives the fallback
    path. Two existing tests needed their synthetic fixtures updated after the old
    warning's removal shortened the warnings section enough to no longer trigger the
    size-overflow condition they were built to test - not a logic bug, just recalibrating
    manually-constructed `MixedCargoItem`s that never previously specified
    `limiting_factors` at all.

    12 new tests in `tests/test_mixed_routes.py` (stock/demand/cargo-space/budget/tie,
    each via both the exact and greedy solver paths where applicable, plus the
    local-vs-aggregate regression above). 317 tests passing.
55. **A sixth external review (`data/audit-f562ae0/REVIEW.md`, 2026-09-06), covering
    entries 52-54's whole arc (saved preferences, ship consolidation, load-limiting
    explanations), found 4 more P2 gaps - all reproduced independently before fixing,
    all fixed:**
    - **The ship migration re-applied a ship the user had just deliberately cleared.**
      `_migrate_ship_preference_into_trading_preferences` (entry 53) guarded only on
      "does `user_trading_preferences.ship_name` look empty" - which `/clear-default-ship`
      (sets it to NULL) and `/clear-trading-preferences` (deletes the whole row) both
      satisfy just as well as "never migrated yet," so the legacy ship silently came back
      on the very next restart regardless of what the user had just asked to clear.
      Fixed with a new `ship_preference_migrated (user_id)` marker table that neither
      clear path touches - once a user is marked, the migration never looks at their row
      again, and their `ship_name` is entirely under their own control from then on.
    - **`set_trading_preferences` had a real lost-update race.** It read the whole
      preferences row, applied its one field change in Python, then wrote the whole row
      back - two concurrent calls touching DIFFERENT fields (e.g. one setting
      `space_only`, the other `auto_load_only`) could both read the same pre-change row,
      each merge their own change onto that same stale copy, and whichever wrote last
      would silently discard the other's change. Reproduced with a synchronized
      interleaving forcing both reads before either write. Fixed by rebuilding the method
      around a single atomic `INSERT ... ON CONFLICT DO UPDATE` whose `DO UPDATE SET`
      clause names ONLY the columns the caller actually passed (built dynamically from
      the same six fixed, hardcoded column names - never string-built from caller input) -
      two concurrent calls touching different columns now can never clobber each other,
      regardless of interleaving, since neither statement's `SET` clause even mentions the
      other's column. `DEFAULT_TRADING_PREFERENCES` still supplies fallback values for the
      `INSERT` branch (a brand-new row has no prior state), but those defaults are never
      named in `DO UPDATE SET`, so an untouched field on an existing row is never touched.
    - **The load-limiting explanation (entry 54) exposed the exact solver's own internal
      25-SCU search cap as if it were the ship's real capacity.** Above
      `EXACT_SEARCH_MAX_CAPACITY`, `_exact_allocate` is still run capped at 25 (as if the
      ship only had 25 SCU) and compared against the uncapped greedy passes - when that
      capped result wins, `_annotate_exact_allocation_limits` was checking bindingness
      against the SAME capped value it searched with, not the ship's real capacity, so a
      26-SCU ship with 1 SCU of real spare room got told "cargo space" limited it,
      identically to a genuinely full ship. Confirmed with the review's own reproduction
      (26-SCU ship, 25 SCU used, both items labeled cargo-space-limited despite 1,000
      stock/demand and a 1,000,000 budget on each). Fixed by threading the REAL,
      uncapped ship capacity through `_exact_allocate` as a separate `real_capacity`
      parameter (search bounding still uses the capped value, unchanged), checking
      cargo-space bindingness against `real_capacity` instead, and adding a genuinely new
      fifth factor - `"search cap"` - for the case where none of the four real
      constraints (stock, demand, real cargo space, budget) explain an item's quantity
      but the search itself stopped at its own internal boundary. Telling a player "bring
      a bigger ship" when the ship they already have has room to spare is actively worse
      than not explaining at all.
    - **`/set-trading-preferences` could exceed Discord's ~3s initial-response deadline.**
      When a `ship` option is passed, the command awaited `self.bot.uex.get_vehicles()`
      (and then the DB write) before ever acknowledging the interaction - a cold UEX
      vehicle-list cache or a slow/retried request could exceed that window, and the
      eventual `interaction.response.send_message` call then fails with an
      expired-interaction error even though the preferences may have already been saved,
      leaving the user with an apparently-failed command and silently changed settings.
      Fixed by deferring (ephemerally) immediately after the cheap "at least one option
      passed" validation and before any network/DB work, routing every response after
      that point through `interaction.followup.send` instead of
      `interaction.response.send_message`. The validation-only early return (no
      network/DB work at all) deliberately keeps responding immediately rather than
      deferring first, since there's nothing slow on that path to defer around.

    17 new tests across `tests/test_mixed_routes.py` and `tests/test_trading_preferences.py`
    (migration-survives-both-clear-paths x2, concurrent-partial-update-preservation,
    search-cap-vs-real-cargo-space, defer-before-network-fetch, plus updating 4 existing
    command tests to read from `interaction.followup.send` instead of
    `interaction.response.send_message` now that the command defers first). 322 tests
    passing.
56. **User-initiated investigation, not an audit: "why does /multi-stop-route's ROI go
    down as budget goes up?" led to a real algorithmic bug in candidate-terminal
    selection, not just expected diminishing returns.** Two real live-Discord screenshots
    for the same ship (Ironclad Assault, 1440 SCU) showed a no-budget chain (35.9% ROI)
    that was WORSE on both profit and ROI than an explicit 2,000,000-budget chain (170.8%
    ROI) - not the shape "more budget dilutes margin but raises profit" would predict, so
    it was investigated as a suspected search defect rather than accepted as "just
    diminishing returns."

    **Confirmed diminishing returns is real, using the local dev market snapshot**: for a
    fixed ship, `build_multi_stop_routes`'s top result's ROI declines steadily as budget
    rises, then goes fully flat (byte-for-byte identical route) once real stock/demand/
    cargo capacity is saturated - 96 SCU ship plateaus above ~2.5M aUEC at 80.5% ROI, 384
    SCU above ~5M at 55.5%. Explicitly ruled out `max_commodities` (the per-leg 3-slot
    cap) as a contributing cause by re-running with 6 and 10 - identical results, since
    the winning routes never used more than 2 commodities per leg anyway.

    **But the two screenshots' specific inversion was a different, real bug**: rank_edges
    (`bot/uex/multi_stop_routes.py`) only ever ranked candidate terminals at "unlimited
    budget" + "exactly the caller's requested budget" (or just unlimited, when no budget
    was given). Confirmed on real data that once a checkpoint budget is large enough that
    every edge's own allocation is already capped by real stock/demand rather than by
    that budget, its ranking becomes IDENTICAL to the unlimited one - measured 20/20
    top-20 overlap between the 10M-budget ranking and the unlimited ranking, vs only 4/20
    at 5M. This permanently excludes any edge that only ranks well at a MODERATE budget,
    even when it leads to a strictly better route: budget=5,000,000 found a chain with
    BOTH higher profit and higher ROI (3.03M profit, 79.8% ROI) than budget=10,000,000 or
    no budget at all (2.86M profit, 32.6% ROI) against the identical market snapshot -
    proof this was a search defect, not real economics, since a bigger budget should
    never make the best ACHIEVABLE profit go down.

    **Fix has two parts, because the first alone wasn't enough**: (1) rank candidate
    edges at a spread of budget checkpoints (0.1x/0.25x/0.5x/1.0x of a ceiling) instead of
    just two fixed points - with a real budget, the ceiling is that budget; with none, a
    data-derived ceiling from the dominant top edges' own unlimited-budget saturation
    investment. (2) A separate profit-per-aUEC-invested ("efficiency") ranking, always
    included regardless of budget. Part (2) was necessary because part (1) alone has a
    self-referential blind spot for the no-budget case: fractions of "however much the
    CURRENTLY-DOMINANT edges can absorb" still favor those same edges in smaller
    quantities (their economics scale linearly), so they're never actually excluded by any
    fraction of their own derived ceiling - confirmed by a regression test that failed
    against the checkpoint-only fix (a tiny-but-highly-efficient synthetic chain stayed
    invisible at every checkpoint) and only passed once the scale-invariant efficiency
    ranking was added. After both fixes, profit at the top result is now correctly
    monotonically increasing with budget on the real snapshot (2M < 5M < 10M < unlimited),
    and ROI declines smoothly instead of dipping and recovering - a diminishing-returns
    chart built on top of this search would now be showing a real economic curve, not a
    search artifact.

    Verified with 2 new synthetic regression tests (21-decoy-edge constructions mirroring
    the existing `test_a_real_budget_ranking_keeps_an_affordable_chain_from_being_crowded_
    out` pattern), both confirmed to fail against the pre-fix code and pass with the fix.
    Real-data verification, not just synthetic: re-ran the exact budget sweep against the
    local dev snapshot before and after - top-result profit went from non-monotonic
    (unlimited budget's 2.86M was WORSE than 5M's 3.03M) to monotonically increasing
    (2M < 5M < 10M < unlimited), exactly matching the mechanism found. Known tradeoff:
    `/multi-stop-route` now takes noticeably longer (~4-5.5s measured on real data vs
    faster before) since candidate ranking now runs up to 5 passes instead of 1-2 - left
    as-is since the command is already deferred/offloaded to a worker thread and the
    correctness gain (recommendations that are no longer sometimes strictly worse than
    achievable) was judged worth it; revisit if this becomes a real user complaint.
    324 tests passing.
57. **`/diminishing-returns` (new command, follow-up to entry 56) - charts a ship's
    multi-stop route ROI against starting budget, and found one more real gap in entry
    56's own fix while building it.** `bot/uex/multi_stop_routes.py` gained
    `sweep_budget_curve()` (geometric budget sweep - 3x growth, up to 12 checkpoints,
    starting at 5,000 aUEC - with early exit once two consecutive checkpoints return the
    byte-for-byte identical best chain) and `find_diminishing_returns_budget()` (the
    smallest swept budget whose result already matches the largest one). `bot/uex/
    charts.py` gained `render_budget_curve_chart()` (ROI-only y-axis, log-scale budget
    x-axis, matching the house dark-theme dataviz style - profit/investment deliberately
    left off the chart itself since they're on a wildly different scale than a
    percentage; shown as embed text fields for the first/last swept points instead). The
    new `/diminishing-returns` command (`bot/cogs/prices.py`) mirrors `/multi-stop-route`'s
    own ship/market-row/capital-access resolution, offloads the sweep to a worker thread
    (it calls `build_multi_stop_routes` up to a dozen times), and sends a status message
    first since a full sweep can take up to a minute.

    **Found while smoke-testing against real data, before shipping**: entry 56's fix
    reduces but does not fully eliminate its own failure mode - real collected data
    showed a 96 SCU ship's swept profit going from 1,036,624 at a 3,645,000 budget DOWN
    to 961,983 at 10,935,000, because each `sweep_budget_curve` call to
    `build_multi_stop_routes` ranks candidates independently for its OWN specific budget,
    and the fraction checkpoints at one budget can still occasionally miss a combination
    that a smaller budget's own fractions happened to find - entry 56's fix narrowed this
    gap considerably (confirmed: it no longer reproduces for the specific 2M/5M/10M/
    unlimited checkpoints from that entry's own investigation) but a sweep spanning many
    more, closer-together checkpoints found a case it still doesn't fully close. Since a
    bigger starting budget can never truly make the best ACHIEVABLE profit go down (you
    can always choose not to spend the extra capital), `sweep_budget_curve` now applies
    `_enforce_monotonic_profit` as a final pass: whenever a point's raw search result is
    worse than an earlier, smaller budget's already-found result, it reports that earlier
    result's profit/investment/ROI/stops for the larger budget instead - not hiding the
    residual heuristic imperfection, but reflecting the economic fact that whatever a
    smaller budget already achieves remains achievable at any larger one too. Verified
    with a regression test using a monkeypatched `build_multi_stop_routes` (deterministic
    hand-picked profits per budget, including a real dip) rather than trying to
    synthetically reconstruct the exact real-data conditions that produced one - confirmed
    to fail without `_enforce_monotonic_profit` and pass with it. Re-ran the real-data
    smoke test after the fix: both ship sizes now show correctly monotonic profit curves.

    7 new tests (sweep plateau/early-exit/max-points behavior, `find_diminishing_returns_
    budget` correctness, the monotonic-enforcement regression, and one cog-level test
    confirming the command sends a chart embed with a plateau note). Command-surface
    limits checked (name 19/32, all descriptions under 100 chars) and confirmed live:
    `Synced 60 commands` (was 59) with no errors. 331 tests passing.
58. **Centralized Route Presentation (roadmap item) - new `bot/uex/route_presentation.py`,
    the single home for the warning/confidence/chunking logic that had been independently
    copy-pasted (with small, silently drifting differences) across `/best-route`,
    `/top-routes`, `/mixed-routes`, `/multi-stop-route`, and `/intelligence-brief`.** The
    roadmap entry named this exact failure mode: "this is why repeated audits kept
    finding a fix applied to one command and not another." Auditing all five commands
    side by side (not prompted by an external review this time) confirmed it: `/top-routes`
    and `/best-route`'s own UEX-routes branch had NO cross-system warning at all, despite
    `/best-route`'s fallback branch and `/multi-stop-route`'s per-leg lines both having
    one; `/intelligence-brief`'s route recommendations had no terminal-health warnings, no
    limiting-factor explanation (Load-Limiting Explanations, entry 54, never reached this
    caller), no confidence rating, and - the most serious gap - ZERO Discord embed-size
    protection at all, the exact "silently drops everything, sends nothing, interaction
    looks stuck" class of bug every other route command had already been bitten by and
    fixed (A08 and its many follow-ups).

    New shared functions, each replacing 2-4 near-duplicate call sites: `chunk_lines`/
    `add_chunked_fields` (moved from `bot/cogs/prices.py`, which now just re-exports them
    under their historical `_chunk_lines`/`_add_chunked_fields` names so existing
    monkeypatch-based tests keep working unchanged), `side_health_warnings`,
    `cargo_item_warnings` (risk + limiting-factors + buy/sell market status, per cargo
    item), `cargo_item_line`, `cargo_confidences`/`worst_confidence`, `capital_access_note`,
    `approximation_note`, and `travel_warning` - the trickiest one, since the three
    existing call sites genuinely differed by whether a real UEX distance/GM figure was
    already shown elsewhere for that route, not by which command it was: unified into one
    `has_real_distance: bool` parameter (True for `/best-route`'s UEX-routes branch,
    `/top-routes`, and `/multi-stop-route`'s per-leg lines, which all pull real distance
    data; False for `/best-route`'s self-derived fallback, `/mixed-routes`, and
    `/intelligence-brief`, none of which have any distance figure at all) rather than
    forcing every caller into identical wording. `/multi-stop-route`'s existing wording
    ("crosses systems") was kept as the `has_real_distance=True` canonical text per
    explicit user direction to treat its presentation as the reference, since the user
    called out being satisfied with how it looks; the other four commands' behavior moved
    to match its logic, not just its words.

    Deliberate behavior changes, not just deduplication: `/best-route`'s primary branch
    and `/top-routes` now show a cross-system warning where they previously showed
    nothing; `/intelligence-brief` now shows terminal-health warnings, per-item limiting-
    factor and market-status lines, a confidence rating, and (via `add_chunked_fields`) a
    "N more omitted" disclosure instead of an unprotected field loop; `/intelligence-
    brief`'s old three-way `_format_cross_system_note` (with a distinct "star-system data
    incomplete" message) was folded into the shared two-way `travel_warning`, losing that
    specific wording in exchange for one tested code path instead of a fourth bespoke one.

    Verification: full test suite (333 -> 353 passing) plus new coverage specifically for
    what changed - `tests/test_route_presentation.py` (16 tests directly against the new
    module: cargo-item warnings, prefix handling, confidence reduction, every
    `travel_warning` branch including the "never print None as a system name" guard,
    capital-access/approximation wording); `tests/test_intelligence.py`'s old
    `_format_cross_system_note` tests moved onto `travel_warning` directly;
    `tests/test_trends_embed_budget.py` gained a cross-system regression test for
    `/top-routes`; `tests/test_route_send_shape.py` gained one for `/best-route`'s
    primary branch (seeded via `db.upsert_terminal_reference`, since that branch reads
    real terminal references, not a mock); `tests/test_intelligence_brief_routes.py`
    gained two - one confirming limiting-factor/confidence text now appears, one forcing
    `add_chunked_fields` to reject a route deterministically and confirming the command
    discloses the omission instead of crashing or silently dropping it. All three
    modified cogs (`prices.py`, `trends.py`, `intelligence_brief.py`) confirmed to load
    cleanly via a local dry-run (`bot.load_extension` without a gateway connection) with
    no command-surface limit violations across all 11 of their commands - a full stop-Pi/
    local-run/restart-Pi cycle was deliberately skipped this round since no command name,
    option, or description actually changed (only internal logic), unlike every schema-
    or interaction-shape-changing round before it.
59. **Evidence-Level Labels (roadmap item) - /best-route and /top-routes now always show
    an explicit Stock/Demand evidence line, instead of silently rendering nothing for a
    missing figure.** Before this: a route with a live `scu_origin`/`scu_destination`
    figure of `0` (confirmed empty) and one with `None` (never reported) looked visually
    IDENTICAL - both just showed nothing, since the display code only ever added a stock
    line `if scu is not None`. User picked the broadest of three offered scopes for this
    roadmap item, explicitly including a real "inferred trend" fallback (wiring
    `/terminal-history`'s existing time-weighted historical-availability analysis into
    every route recommendation, not just its own standalone command) rather than just the
    narrower "fix the conflation" bug alone.

    **Four evidence tiers** (`bot/uex/supply_demand.py`'s new `EvidenceLevel`/
    `classify_supply_evidence`, `bot/uex/route_presentation.py`'s new
    `format_evidence_note`): "current" (a live figure, terminal health fresh/recent),
    "aging" (a live figure, but health limited/stale/unknown - a REAL number, just not a
    fresh one), "inferred" (no live figure, but ≥`MIN_HISTORY_HOURS` of collected
    observation history to estimate historical supply/demand availability from, via the
    same `analyze_terminal_market_history` `/terminal-history` already uses for one pair
    at a time), "unknown" (no live figure and no usable history - genuinely nothing,
    which must never render as if it meant a confirmed zero). Deliberately distinct from
    `RouteConfidence`'s existing blended 0-100 score (`bot/uex/route_confidence.py`) -
    that answers "how much should I trust this route overall," this answers "where did
    THIS specific number come from."

    **New bulk DB method** `get_terminal_market_observations_by_ids` (`bot/db/
    database.py`) - the many-pairs-at-once counterpart to `get_terminal_market_history`'s
    single-pair, name-based lookup, mirroring `get_route_market_signals_by_ids`'s
    existing bulk-then-filter shape (validate ids, one query across all requested
    commodity/terminal id sets, filter back down to only the exact pairs asked for -
    fixed the DB layer's job, not a scan-everything-then-discard approach). `Prices.
    _history_by_pair` (`bot/cogs/prices.py`) is the shared bulk-fetch-then-reduce helper
    both `/best-route` branches use for their single commodity; `/top-routes`
    (`trends.py`) does the equivalent inline in `_send_ranked_routes` since it spans
    multiple commodities across its ranked routes.

    **Real bug caught by the end-to-end smoke test, not a synthetic one**: the first
    version passed `observed_until=datetime.now(timezone.utc).isoformat()` (an
    offset-AWARE ISO string) into `analyze_terminal_market_history`, which parses
    `terminal_market_observations.observed_at` - always a naive UTC string, since it's
    written via SQLite's own `datetime('now')` - and raised `TypeError: can't compare
    offset-naive and offset-aware datetimes` the instant a route with real observation
    history was exercised end-to-end. Every purely-synthetic unit test for
    `classify_supply_evidence` itself passed regardless, since they call
    `analyze_terminal_market_history` directly with matched-format fixtures - only the
    cog-level test (real command callback, real bulk-fetched observation rows, real
    "now") reached the actual mismatch. Fixed by using
    `datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")` (a naive-looking string in
    SQLite's own format) instead of `.isoformat()`. Generalizes past this one fix: a
    pure-function test with matched-format fixtures cannot catch a caller supplying the
    WRONG format in the first place - only a test exercising the real caller path proves
    the two sides of an interface actually agree on their string shape.

    **Deliberately scoped to `/best-route` and `/top-routes` only** - `/mixed-routes`,
    `/multi-stop-route`, and `/intelligence-brief`'s cargo items always carry a live
    `scu_buy`/`scu_sell` figure by construction (`allocate_pair_cargo` requires one to
    build a route at all), so the "inferred"/"unknown" tiers can't structurally occur
    there; their existing `side_health_warnings`/`format_limiting_factors` display
    already covers what a live-but-degraded number needs. Extending the SAME tiering
    there anyway was considered and rejected as redundant signal stacking (health
    warning + limiting factor + market status + a fourth evidence tag, all describing
    overlapping territory) rather than a genuine gap, unlike the two commands that
    actually got it.

    **Verification**: 353 -> 367 tests passing. New coverage: `tests/test_intelligence.py`
    gained 8 pure `classify_supply_evidence` tests (including the confirmed-zero-vs-
    unknown distinction, the demand-vs-supply percentage split, and the too-short-history
    edge case) plus 2 for the new bulk DB method (grouping, pair-filtering, and the
    empty/invalid-id-list case); `tests/test_route_presentation.py` gained 3
    `format_evidence_note` tests; `tests/test_trends_embed_budget.py` and
    `tests/test_route_send_shape.py` each gained one full end-to-end test proving a
    confirmed-zero, a genuinely-unknown, and (for the DB-backed `/best-route` test) a
    real inferred-from-history figure all render as visibly different text in the actual
    sent embed - not just that the pure classifier returns different tiers in isolation.
    Existing fake-DB fixtures across three other test files needed the new
    `get_terminal_market_observations_by_ids` mock added (an `AttributeError` on the
    fake DB object, not a real behavior break) - the same "every fake DB stub needs the
    new method too" mechanical update `get_route_market_signals_by_ids` and
    `get_terminal_data_health_by_ids` each needed when they were added. Cross-checked
    against real collected data (`data/uexbot.sqlite3`) via a throwaway smoke script
    (not committed, per the `diagnose.py` convention) - confirmed the DB queries run
    correctly at realistic row volumes and (this is what caught the naive/aware bug
    above) that the code path actually used by a real command, not just its
    unit-tested pieces, produces sensible output. All modified cogs confirmed to load
    cleanly with no command-surface violations (no command name/option/description
    changed, only internal logic).

60. **Fix 5 defects found by a 3-auditor, cross-reviewed audit of Centralized Route
    Presentation and Evidence-Level Labels (entries 58-59).** Unlike every prior audit
    round in this project's history, this one ran BEFORE any implementation was
    authorized: three independently-scoped auditors (state/persistence, external
    operations/delivery, route correctness/presentation) each investigated the exact
    `d2c28d6..5b347aa` commit range, wrote their own reproductions against real code and
    a real temp/production-copy SQLite database, then a second adversarial reviewer
    independently tried to disprove each confirmed finding before anything was accepted.
    All 5 unique defects (one root cause found independently by two auditors, deduped)
    survived that challenge. Only then was a fix pass authorized. Full findings and
    reproduction detail live in the audit report already delivered to the user; this
    entry documents what was actually implemented.

    **Wall-clock anchor instead of the collector's own `last_seen` (the most serious
    finding)** - `Prices._history_by_pair` (`bot/cogs/prices.py`) and
    `Trends._send_ranked_routes` (`bot/cogs/trends.py`) both fed
    `datetime.now(timezone.utc)` into `analyze_terminal_market_history` as
    `observed_until`, instead of `terminal_market_state.last_seen` the way the
    pre-existing, unmodified `/terminal-history` command already correctly does. Any gap
    since the collector actually last confirmed a pair (bot downtime, a stalled
    collector loop, a pair briefly missing from a UEX response) was silently counted as
    continued, confirmed observation - reproduced as a pair with 2 real hours of
    coverage rendering "historically available ~100% of the time (960h observed)," and
    on real collected data, an audit cross-reviewer found 2 real pairs where this
    currently flips a route from correctly "unknown" to falsely "inferred." Fixed by
    anchoring per-pair to `get_route_market_signals_by_ids`' `last_seen` column (already
    fetched in `trends.py` for confidence scoring - now reused rather than re-fetched;
    newly fetched in `prices.py`'s `_history_by_pair`, which previously had no need for
    `terminal_market_state` at all), falling back to the last recorded observation's own
    timestamp (zero fabricated extension) on the rare case the state row is missing.
    `bot/cogs/prices.py` no longer imports `datetime`/`timezone` at all as a result -
    that import existed solely for this wall-clock line.

    **A single observation was sufficient for "inferred," with no corroboration
    required** - `TerminalMarketHistory.enough_history` (`bot/uex/supply_demand.py`)
    checked only elapsed hours, never `state_changes`, so one recorded reading
    extrapolated across the entire elapsed window (even the corrected last_seen-anchored
    window) rendered a confident-looking percentage from a single point in time. On real
    collected data, ~15% of tracked pairs (independently measured at 361 and 388 of
    2,595 by the original auditor and the cross-reviewer) would show ≥90% "historical
    availability" built mostly from extrapolation with zero real corroboration. Fixed
    with a new `MIN_STATE_CHANGES = 1` constant, required alongside `MIN_HISTORY_HOURS`
    in `enough_history` - at least one real recorded transition, not just time having
    passed since a single snapshot. This also affects (correctly) `/terminal-history`
    itself, which shares the same `enough_history` property and had the identical latent
    gap, just never audited directly since that command wasn't in the audited commit
    range.

    **Evidence-Level "Demand" line ignored the sell-side no-demand status inversion** -
    `classify_supply_evidence` (`bot/uex/supply_demand.py`) checked only `scu is not
    None` for the demand side, never consulting UEX's status code 7 ("Maximum Inventory,
    No Demand" - the same inversion `has_sell_side_demand` already exists for elsewhere
    in this codebase). A route with `scu_sell=500, status_sell=7` rendered `Demand: **500
    SCU** (verify before departure)` in the same embed that separately, correctly showed
    `sell side: Maximum Inventory (No Demand)` - a direct self-contradiction. Fixed by
    adding a `status_sell` parameter, consulted ONLY for `side="demand"`: when status
    confirms code 7, the effective quantity used for tiering becomes a real confirmed
    `0`, not the raw (misleading) reported figure. Any other status, including
    unknown/`None`, never overrides a live figure - code 7 is the only authoritative
    zero-demand signal UEX documents, not merely a missing one. All 4 call sites (both
    `/best-route` branches, `/top-routes`) already had the relevant status value on hand
    for other purposes (`resolve_status_label`/`has_sell_side_demand` calls nearby), so
    no new data fetch was needed.

    **`/intelligence-brief`'s combined 3-embed send had no aggregate size guard** - found
    independently by two of the three auditors, both cross-review-confirmed. The
    command's `await interaction.followup.send(embeds=embeds)` (unguarded since before
    this audit's range) predates `b991fac`, but that commit grew `_routes_embed`'s
    content enough (measured ~1320 chars/3 fields pre-range to ~4300-4900+ chars/6
    fields post-range in equivalent fixtures) to make the combined-across-all-3-embeds
    6000-char total - which `add_chunked_fields` has no visibility into, since it only
    budgets the ONE embed it's called on - newly, easily reachable. Worse: this
    project's own `PROJECT_CONTEXT.md` entry 58 and `ROADMAP.md` explicitly (and
    incorrectly) claimed this command went from "zero Discord embed-size protection" to
    fully fixed; it only closed the per-embed half of that gap. Fixed by wrapping the
    final send in the same try/except `discord.HTTPException` + plain-text fallback
    pattern `/mixed-routes` already established, via a new local
    `_embed_to_plain_text(embed)` helper (title + description + fields + footer,
    generic across all 3 embed shapes this command builds - not shared into
    `route_presentation.py`, since no other command currently needs it and this
    codebase's own convention is not to add abstractions beyond what's needed).

    **`travel_warning(has_real_distance=True)` was a hardcoded per-branch constant, not a
    per-route check** - `/best-route`'s primary (UEX-routes) branch and `/top-routes`
    both passed `has_real_distance=True` unconditionally for every route in the branch,
    even though each route's own `distance` field can independently be `None`. A route
    with `distance=None` got neither a real distance figure (already correctly gated on
    `is not None` for display) NOR a travel-time disclaimer - silently indistinguishable
    from a route where distance genuinely doesn't matter. Fixed by computing
    `has_real_distance` from that route's own `distance`/`r.distance` value at the point
    of the call, in both files. Real-world trigger frequency stays unconfirmed - UEX
    documents `commodities_routes.distance` as non-nullable, and no live UEX credentials
    were available to check whether that holds in practice (this codebase has
    precedent of similar "documented non-null" fields, `scu_origin`/`scu_destination`,
    being null in real data) - the fix is defensive/correct regardless of how often it
    fires live.

    **Verification**: 367 -> 375 tests passing. New coverage: `tests/test_intelligence.py`
    gained 4 pure tests (single-observation-insufficient, demand-side status-override,
    demand-side trusts non-7 status, supply-side never consults status_sell);
    `tests/test_route_send_shape.py` gained 2 real-DB end-to-end tests (last_seen-vs-
    wall-clock anchor divergence, missing-distance disclosure) and had 1 existing
    fixture (`test_best_route_fallback_branch_shows_evidence_levels_for_missing_stock_
    and_demand`) updated to add a matching `terminal_market_state` row and a second
    observation - its original single-observation-no-state-row fixture only produced
    "inferred" via the wall-clock bug this round fixed, so it needed a genuinely
    realistic setup to keep testing what it was meant to; `tests/test_trends_embed_
    budget.py` gained 1 missing-distance test; `tests/test_intelligence_brief_routes.py`
    gained 1 end-to-end fallback test using the same `_EmbedTooLargeFollowup`-style
    pattern `test_route_send_shape.py` already established for `/multi-stop-route`'s
    fallback. Every new/changed test was run against the pre-fix source first (via a
    scoped `git stash` of only the 4 production files, tests left in place) and
    confirmed to fail for the claimed reason - not a broken fixture or unrelated error -
    including one striking real number: the wall-clock anchor test's pre-fix failure
    showed "58610h observed" (6.7 years) for a pair with 2 real confirmed hours. No
    command name/option/description changed; all four modified modules re-verified to
    parse cleanly.

61. **Blueprint Search and Crafting Planner (`/blueprint-search`, `/blueprint-list`) ported
    from the aiv2 experiment - the first feature built in `aiv2` and brought here.**
    `aiv2` (`cghath/aiv2`, a full clone of this bot at `734b637` plus an AI chat layer)
    is where new features get built first; this entry ports its blueprint feature without
    any of the AI code (`bot/ai/`, `bot/cogs/ai_chat.py`, and the one aiv2 test that
    exercised the AI tool were deliberately left behind). Every aiv2 command is
    registered `/ai-<name>`; production has no prefix, so `ai-` was stripped on the way
    over.

    **What players get**: `/blueprint-search blueprint:<name> [craft_quantity]` shows
    which contracts award a crafting blueprint (typo-tolerant, drop chance where the
    Star Citizen Wiki API has it) plus the crafting recipe scaled to `craft_quantity`
    (1-10000), with *Configure crafting*, *Add to shopping list*, and *Mine <ore>*
    buttons. `/blueprint-list` opens the player's private thread holding one combined
    shopping list. Full player-facing wording is in `PATCH_NOTES.md` (new in this same
    change).

    **New external dependency**: the Star Citizen Wiki API (`api.star-citizen.wiki`),
    unauthenticated and volunteer-run, so `bot/wiki_api.py` is kept separate from
    `UexClient` on purpose (different etiquette, no shared cache/rate-limit rules). It
    fails closed - a partial download, missing pagination metadata, or a mix of game
    versions is rejected rather than shown as a plausible-looking snapshot. Its
    `User-Agent` was changed from aiv2's copy (which named the AI bot and its repo) to
    identify this bot and this repo.

    **Files**: new `bot/wiki_api.py`, `bot/uex/blueprints.py` and
    `bot/uex/blueprint_crafting.py` (pure logic), `bot/cogs/blueprints.py` (registered in
    `INITIAL_COGS`) and `bot/cogs/blueprint_planner.py` (the crafting-config/shopping-list
    views the cog imports - not a separate cog). `bot/cogs/help.py` gained a Blueprints
    category. `bot/cogs/mining_locations.py` had `build_where_to_mine_embed(ore)`
    extracted from `/where-to-mine` (the *Mine <ore>* buttons need it) - a pure refactor,
    the slash command's behaviour is unchanged.

    **Database (additive only)**: five new tables - `blueprint_snapshot_state`,
    `blueprint_missions`, `blueprint_pool_entries`, `blueprint_shopping_entries`,
    `blueprint_shopping_threads` - plus their indexes, and twelve `Database` methods.
    The snapshot is replaced wholesale in one transaction (never patched in place), and
    an empty replacement is refused outright, so a bad sync can't wipe a good snapshot.
    Nothing here uses `INSERT ... SELECT ... ON CONFLICT` (this project's SQLite rejects
    it - see the ship-preference migration note above).

    **Pi footprint**: about 9.2k rows in total (784 missions + 8,450 pool entries), well
    under 1 MB. The snapshot refreshes every 12 hours (the API caches for 12 hours
    itself); the first `/blueprint-search` after a start triggers one full sync, roughly
    9 requests.

    **Outside-audit follow-up (2026-09-21)**: three findings were confirmed and fixed. (1)
    `CraftConfigView` capped its children at four INCLUDING the Add button, so at most three
    selectors were ever shown and any others were silently dropped - Discord allows four
    selects plus a button row. It now pages selectors four at a time behind Previous/Next
    buttons, required material choices first (a plan can't be built without them), so every
    control is reachable. Measured first: the fixture plus 12 randomly sampled real blueprints
    needed at most three, so this is latent rather than live, but a bigger recipe would have
    lost controls with no message. (2) `ShoppingService.open` and the Refresh/Clear buttons had
    no error handling after deferring, so a Discord permission or HTTP failure left the player
    at "the application did not respond"; each now replies, and Clear distinguishes "nothing
    was changed" from "cleared, but I couldn't update the message". (3) Stale references to
    the removed AI tool in `blueprints.py` comments. Two other audit findings were not defects
    in this change: the deploy script defaulting to `TestBranch` (the features only ship once
    merged there), and `bot/main.py` requesting `message_content` while the README says no
    privileged intents (both already true on `TestBranch`; untouched here).

    **Verification**: 712 -> 852 tests (140 ported: `test_blueprints*.py`,
    `test_blueprint_crafting*.py`, `test_blueprint_planner.py`,
    `test_blueprint_shopping_db.py`, `test_wiki_api.py`, plus four fixtures in
    `tests/fixtures/`, which did not exist before). `ruff --select F` clean (three
    unused imports in the ported tests fixed). All 23 cogs load with no failures and the
    command surface goes 65 -> 67 with no name/description length violations, checked by
    loading every cog offline against a throwaway database - deliberately without
    logging in, since the local `.env` holds a real bot token and a second live gateway
    session would race the Pi. Both commands still need a real run in Discord.

62. **`/refinery-advisor` ranks in-system refineries first, shows every one of them, and
    judges a multi-ore haul by the systems where every ore is mined - ported from the aiv2
    experiment.** User-reported real case: Quantainium's highest-yield refinery is in Nyx,
    but Quantainium is only mined in Stanton, so a pure yield-bonus ranking could send a
    player planning a multi-system flight for cargo they could only have picked up
    elsewhere. Also confirmed on real data that the flat top-5 cut dropped real in-system
    refineries (Quantainium has 6 in Stanton, Corundum 11).

    **What changed**: a refinery's own star system is compared against the systems the
    ore(s) are mined in (the same `ids_star_systems` data `/where-to-mine` reads, not a
    second lookup). In-system refineries sort first, ties broken by yield bonus then name.
    Nothing is ever excluded - an out-of-system refinery is still a real option once the ore
    is in the hold - so it stays visible, marked with a warning sign, with the reason spelled
    out once in the footer rather than per line. `select_terminals_to_show` displays every
    in-system refinery (capped at `MAX_IN_SYSTEM_TERMINALS = 12` so a pathological ore can't
    flood the embed), fills to `MAX_TERMINALS = 5`, and always keeps the best out-of-system
    option visible; the footer says "Showing N of M" when it trims. A failed star-system
    lookup degrades to the original yield-only ordering instead of breaking the command.

    **Multi-ore hauls** (`combine_mining_systems`): judging against the union of every ore's
    systems let a refinery near ore B pass unflagged for ore A, so the intersection is used
    whenever it is non-empty and the footer says so. When the ores share no system it falls
    back to the union and states that no single mining trip covers the haul. An ore with no
    mining-location data can't narrow anything (unknown is not "mined nowhere") and is named
    in the note. One ore behaves exactly as before, with no note.

    **Files**: `bot/uex/refinery.py` (`rank_refinery_terminals` gained `limit=None` and
    `mining_star_systems`, plus `HaulSystems`, `combine_mining_systems`,
    `select_terminals_to_show`), `bot/cogs/refinery.py`, and `bot/uex/mining_locations.py`
    (`_names_for_ids` made public as `names_for_ids`, no other reference to the old name
    existed). aiv2 additionally extracted `build_refinery_advisor_embed` from the command so
    its AI chat tool could reuse it; nothing here would consume that, so the behaviour was
    ported inline into the existing command body instead. Known gap left on purpose: no
    awareness of the player's current system.

    **Verification**: 21 new tests in `tests/test_refinery.py` (ranking, trimming, haul
    combination, and the command end to end through `refinery_advisor.callback`, including
    the failed-lookup and single-ore cases). The ported command body differs from aiv2's
    only by that missing extraction and comment wording.

63. **`/top-routes`, `/routes-from` and `/route-on-the-way` rank by the profit the player can
    actually earn - ported from the aiv2 experiment.** UEX's `profit` field is computed at
    unlimited cargo and budget, so a route can outrank another purely because of a basis no
    player has. Fixture numbers modeled on real data: Waste is listed at 54,500,000 aUEC
    (250,000 SCU, a 58,000,000 aUEC investment) ahead of Corundum at 1,385,120 aUEC
    (787 SCU), but a 1,440 SCU ship with a 2,000,000 aUEC budget realizes 313,920 from Waste
    and 1,333,333 from Corundum - over 4x more, the reverse of UEX's order.

    **What changed**: `rank_by_achievable_profit` (`bot/uex/trends.py`) re-sorts candidates
    by `estimate_route_cargo`'s `run_profit` for the player's ship cargo and/or budget, with
    `price_roi` as the tie-breaker. It is called in `Trends._send_ranked_routes`
    (`bot/cogs/trends.py`) after the auto-load/system filters and BEFORE the per-commodity
    dedupe and the display truncation - the ordering matters twice over: dedupe keeps the
    first route per commodity, so ranking after it would keep UEX's pick rather than the
    player's; and ranking after truncation could drop the better route before it was ever
    seen. All three commands share that method, so one call covers them. It is a no-op until
    a ship or a budget is known (nothing meaningful to re-rank by without either), and a route
    whose cargo estimate can't be computed ranks last rather than being dropped.

    **What was deliberately not ported**: aiv2 bundled this into a refactor of the method
    into `build_ranked_route_messages` plus an AI-only `get_top_routes_snapshot`; neither has
    a consumer here, so only the ranking call was ported into the existing structure. The same
    aiv2 diff also adds a footer note ("only N routes currently qualify") that is a separate
    player-visible change nobody asked for here - left out and flagged instead.

    **Verification**: 3 pure tests ported from aiv2 (`tests/test_trends.py`) plus 3 new tests
    that drive `_send_ranked_routes` end to end (`tests/test_trends_embed_budget.py`), since
    the pure tests can't prove the caller passes the right arguments in the right place:
    the order flips with a ship and budget, is unchanged without them, and holds when the
    display size is 1. Both behavioural tests were run against the pre-fix cog and failed for
    the stated reason (Waste first, and Waste as the only route shown). aiv2's Corundum
    figure in its own comments (~1.1M, and a 1,333,323 typo) did not match what
    `estimate_route_cargo` returns for the fixture; the comments here use the computed value.

64. **`/top-routes`, `/routes-from` and `/route-on-the-way` footers say how many routes
    qualify when it is fewer than the list shows - ported from the aiv2 experiment.** With
    `auto-load-only`, a system filter, or suppression removing candidates, these commands
    could return far fewer than their usual 10 routes with nothing to distinguish "nothing
    else qualifies" from a fault. `Trends._send_ranked_routes` now captures
    `qualifying_count = len(entries)` after the filters and the one-per-commodity dedupe but
    BEFORE truncation to `display_limit`, and appends a footer sentence when it is lower.
    Counting after the dedupe matters: a second route for an already-listed commodity is not
    one the player will see. The note is part of the intro embed's footer, built before any
    field is added, so it counts toward the embed budget like the rest of the footer.

    **Deliberate differences from aiv2's version**: `display_limit` is a fixed constant here
    (`TOP_SCORED_ROUTES_KEEP` / `TOP_IN_STOCK_ROUTES_KEEP`, both 10) and none of the three
    commands lets the player choose a count, so aiv2's wording "(requested up to N)" implied
    a request nobody made; it reads "(this list shows up to N)" here. aiv2 also produced
    "only 1 route currently qualify"; the singular now reads "qualifies".

    **Verification**: 5 tests through `_send_ranked_routes` in
    `tests/test_trends_embed_budget.py` (fewer qualify, singular grammar, silent when the
    list is full or was truncated, counted after the dedupe, footer within Discord's
    2048-character limit with every other footer part present). Four of the five fail against
    the pre-change cog; the fifth is a regression guard that passes either way by design.

65. **`/best-route` warns when a route would use ALL the stock/demand on record and suggests
    a `Hedge:` commodity for the leftover hold - ported from the aiv2 experiment.** When
    `estimate_route_cargo` reports `limited_by == "stock"`, the plan is to buy out the entire
    quantity UEX currently shows; if that figure is slightly stale, or someone else buys or
    sells into it first, the player arrives to less than planned and a half-empty hold.
    `limited_by` of "ship" or "budget" is the opposite case - the player's own limit already
    leaves headroom - so nothing is shown.

    **What changed**: `stock_headroom_warning` (`bot/uex/route_presentation.py`) returns the
    warning only for a stock-limited estimate, and `find_hedge_cargo`
    (`bot/uex/mixed_routes.py`) finds a commodity (or two) to fill the leftover capacity at
    the SAME origin/destination pair - the anchored counterpart to `build_mixed_routes`'
    whole-market search, with `min_commodities=1` because the anchor is accounted for
    separately and the anchor commodity itself is excluded. Both `/best-route` cargo sites
    (`bot/cogs/prices.py`: the UEX-routes branch and the fallback price-row pairing) call
    them. The market rows come from `get_mixed_route_market_rows()`, loaded lazily on the
    first stock-limited route only, so ordinary calls pay nothing.

    **Two `ai-` traps hit while porting**: `stock_headroom_warning`'s default command name is
    `/ai-mixed-routes` in aiv2's source, so a verbatim copy would tell production players to
    run a command that doesn't exist here (caught by calling it, not by reading a normalised
    diff - the normalisation had hidden it). And aiv2's "command name is overridable" test
    reads as self-contradictory once `ai-` is stripped mechanically (`in warning` and
    `not in warning` for the same string), so it was rewritten with a neutral override name.

    **What was deliberately not ported**: aiv2's `build_mixed_routes` also gained
    `origin_terminal_id`/`destination_terminal_id` pinning in the same diff - that is a new
    slash-command capability, tracked separately.

    **Verification**: 3 headroom tests and 5 `find_hedge_cargo` tests ported, plus 3 end-to-end
    `/best-route` tests from aiv2 (primary branch only) and 2 added here for the fallback
    branch, which aiv2 never exercised - `/best-route` has two independent cargo sites, so a
    test that reaches one proves nothing about the other. The fallback hedge test also asserts
    every embed stays within Discord's 6000-character limit. The three behavioural end-to-end
    tests fail against the pre-change cog.

66. **Route-tracking hedge reports - a buy-side shortfall in a tracking thread suggests one hedge
    commodity, with Report buttons that feed the outcome back like a tracked leg - ported from
    the aiv2 experiment.** Builds on entry 65: `find_hedge_cargo` is the same search, called
    reactively once a shortfall has actually happened rather than warned about in advance.

    **What it does**: `RouteProgression.handle_leg_outcome` (`bot/cogs/route_progression.py`)
    calls `_suggest_shortfall_hedge` after a buy-leg "missing"/"less" outcome. It reads the
    thread's paired sell leg fresh from `route_progression_legs` (so it works after a restart),
    runs `find_hedge_cargo(max_commodities=1)` for the freed-up cargo space, stores the
    suggestion, and posts it with a `HedgeReportView`. The Report button opens a
    `HedgeReportModal` (SCU, optional price); `_record_hedge_report` maps that single figure to
    matched/less/more/missing, writes the market update, and suppresses a confirmed-empty side.
    When the anchor route's paired sell leg is prompted, `_post_pending_hedge_sell_prompt`
    asks about the hedge's sale too, only if its buy side was confirmed. Only a buy-side
    shortfall gets a suggestion - a sell-side one means demand ran short, not stock.

    **Storage**: new table `route_progression_hedges` plus six `Database` methods, additive
    only. Deliberately separate from `route_progression_legs`: a hedge was never part of the
    route the player asked to track, has no claimed `leg_index`, and must never touch the
    idempotency machinery (`claim_route_progression_advance`, the per-leg markers) that makes
    the tracked route's own sequence retry-safe. `record_hedge_report_market_update` and
    `suppress_hedge_market_side` are their own copies of the tracked-leg writes for the same
    reason - in particular the suppression one must never reuse the tracked-leg version with
    the anchor's `destination_leg_index`, which would mark the ANCHOR leg's
    `suppression_applied_at` for a suppression that is really about the hedge.

    **Three defects in aiv2's version, fixed here rather than ported** (worth telling the aiv2
    chat): (1) `_record_hedge_report` marked the side reported BEFORE its market write, so one
    transient failure in that write - a database lock, say - left the side permanently
    "already reported" with the player's data never recorded, and every retry just said so.
    It now checks for a prior report first, writes the market update and any suppression,
    and marks the side reported LAST; both writes are idempotent upserts, so a retry repeats
    them harmlessly. The general rule: a "done" marker must not be set before the work it
    claims is done - the mirror image of the recovery-flag rule, where a "the risky step has
    begun" marker must be set BEFORE that step.
    (2) `HedgeReportView.message` was never assigned after `channel.send`, so
    `disable_in_background` skipped its edit every time and the Report button never
    disabled, despite its own docstring saying it does - production's other views assign
    `view.message = await thread.send(...)`. (3) `disable_in_background` caught only
    `discord.HTTPException`, the exact narrowing the 2026-09-13 audit already widened for
    `LegOutcomeView` because it runs after the report is recorded.

    **Known limitations, not new**: the buttons are ordinary (non-persistent) views, so they
    stop responding after a bot restart just as the tracked-leg buttons do; a hedge suggestion
    is one commodity, not several. Timing checked against a copy of the real local snapshot
    (2,595 rows): a hedge search takes about 4 ms, so it does not need moving off the event
    loop.

    **Verification**: 13 tests ported from aiv2 plus 7 new ones - a retry after a failed
    market write, a repeat report never rewriting market data, both views being given their
    message, `disable_in_background` never raising, and the modal's input validation
    (inf/nan/negative/non-numeric rejected with nothing written; a valid report recorded and a
    repeat refused), which aiv2 never tested. Four of those fail against aiv2's original code
    for the stated reasons; the repeat-report test is a regression guard for the reordering
    and passes either way.

67. **`/mixed-routes` origin/destination pinning and `max-legs` on both multi-stop commands -
    new slash options, built from capabilities aiv2 only exposed to its AI tool.** aiv2's
    `build_mixed_routes(origin_terminal_id=..., destination_terminal_id=...)` and
    `build_multi_stop_routes(max_legs=...)` had no slash command in aiv2 either (its own
    docstring says "no slash command exposes this"), so unlike entries 61-66 this is a product
    decision, made with the user: both multi-stop commands get `max-legs` (3 default, 4 opt-in),
    and `/mixed-routes` gets both `origin` and `destination`.

    **Pinning**: the two ids narrow `build_mixed_routes`' candidate (origin, destination)
    pairs after the shared safety filters and BEFORE cargo allocation and the `limit` cut, so the
    result is the true top five among pinned loads rather than the pinned subset of an
    already-truncated global top five (the "filter before truncating" convention), and the
    expensive allocation is skipped for pairs about to be discarded. The command resolves each
    name with `resolve_terminal_id_by_name` (the same resolver and wording as
    `/route-from-multi`'s `location`, with the same terminal autocomplete) before any slow work,
    never silently falls back to an unpinned search on a bad name, names the pin in the empty
    result message, and discloses it in the footer.

    **`max-legs`, and a defect measured before shipping**: aiv2's own docstring says the deeper
    search "hasn't been measured against real data." It was, on a copy of the real local
    snapshot (2,595 rows), and two things came out. Time: 4 legs takes 4-10 s against 1.6-10 s for
    3, acceptable since the search already runs in a worker thread. Correctness: with a 2,000,000
    aUEC budget a 576 SCU ship's best chain was 2,347,495 at 4 legs but 2,360,888 at 3 (1,440 SCU:
    3,328,622 vs 3,338,672) - allowing more legs made the answer WORSE, which cannot be true of an
    exact search, because every 3-leg chain is also a valid 4-leg chain. The deeper walk spends
    `MAX_CHAINS_EXPLORED` before reaching every shorter chain. Same family as the budget-sweep
    monotonicity fix: enforce the invariant instead of trusting the heuristic. The search became
    the private `_search_multi_stop_routes(max_legs=...)`, and the public
    `build_multi_stop_routes` merges the default-depth results in whenever a deeper request is
    made, so asking for more legs can never come back worse. Re-measured with the guard on the
    same snapshot: both regressed cases now tie the 3-leg result exactly, no case is worse, and
    the no-budget cases find 16-22% more profit (24 SCU: 587,616 vs 482,012; 1,440 SCU: 6,338,320
    vs 5,444,760), while budget-limited cases tie. The cost is that a 4-leg request runs two searches, about twice as long
    (6-16 s). The default depth still runs exactly one search, unchanged.

    **Other notes**: `max-legs` is a two-choice option (3, 4), not a free number, so an
    unmeasured depth like 5 cannot be requested. `/mixed-routes` also took aiv2's description
    change ("hedges against one item's stock or demand running short"). Tracking a 4-hop chain
    creates more tracked legs than a 3-hop one; there is no per-route leg cap in
    `route_progression`, only a cap on how many routes one message offers. Not deployed.

    **Verification**: 4 pin tests ported from aiv2 plus 4 new tests for the depth option and its
    guard (a 4-leg chain only a deeper search finds; the default unchanged; the never-worse
    guard and the single-search default, both with hand-picked results standing in for the
    real-data cutoff, which would be guesswork to reproduce synthetically), and 7 tests through
    the real commands: pin by origin, by destination, by both, an unresolvable terminal named,
    an empty pinned result naming the pin, `max-legs` reaching the search from both multi-stop
    commands, and a real 4-leg chain rendered within Discord's 6000-character limit. Six of
    those seven fail if the commands stop passing the new arguments through; the seventh
    (terminal lookup, which happens before the search) passes either way by design.

68. **Stock-limited warnings and same-pair hedges on the ranked route lists (`/top-routes`,
    `/routes-from`, `/route-on-the-way`) - the coverage gap left after entries 65-66.** The user's
    ask was "hedge protection on all routes that would benefit," so the first step was a survey of
    every route-producing command. Already covered: `/best-route`'s main branch (entry 65),
    route-tracking threads (entry 66, reactive), and `/mixed-routes`, both multi-stop commands
    and `/intelligence-brief`, which are multi-commodity by construction (their allocator already
    fills spare hold space). The gap was the three ranked lists, which share one send path,
    `Trends._send_ranked_routes`, and showed the same stock-limited numbers with no warning and no
    hedge. `/best-route`'s fallback branch (UEX has no precomputed routes) is deliberately left out:
    it sends ONE shared embed with every route as a field and has no per-route messages or Track
    button, so it would need a restructure first.

    **One rule, one home**: `route_presentation.hedge_room(cargo, ship_cargo_scu=..., budget=...)`
    is now the single definition of when a hedge is warranted (only a `stock`-limited haul leaves
    anything idle, and only if spare cargo space and, when a budget is set, spare money remain),
    returning `None` so callers can skip the market lookup entirely. `/best-route`'s two hedge
    sites were rewritten to call it (behaviour unchanged - its existing hedge tests still pass) instead
    of leaving a third hand-copied version of the same conditions. The lists call it from a
    pre-pass in `_send_ranked_routes` that loads `get_mixed_route_market_rows()` at most once and
    only if some shown route needs it, passes the remaining budget to `find_hedge_cargo`, and is
    wrapped so a failure there costs the player the hedge lines and never their routes.
    `_route_cargo_estimate` is the one place a list route's cargo is estimated, so the field
    builder and the pre-pass can never disagree about which routes are stock-limited. Each list
    route is its own embed, so the added lines don't touch the combined-embed budget.

    **What real data says, before this was called done**: on a copy of the local snapshot (2,595
    rows, 58 commodities with a profitable route), only about one warned route in five has a
    same-pair hedge - 576 SCU ship: 6 of 32; 1,440 SCU: 9 of 39; 96 SCU: 3 of 17 - and the count
    of routes with ANY other commodity trading at the pair equalled the hedges shown in every case,
    so the scarcity is the data (most terminal pairs have one profitable commodity), not a bug.
    The top 10 routes for a 576 SCU ship: 6 stock-limited, 1 hedged. Cost: 10 routes in about
    100 ms including one 45 ms market load. The PATCH_NOTES entry says plainly that the warning
    will appear far more often than the hedge line. The follow-up that addresses the scarcity is an
    on-demand "Backup route" button (a load from the same origin that keeps the original
    commodity), prototyped at 11 of 32 for the same ship - a separate PR.

    **Verification**: 8 unit tests for `hedge_room` (including a real `estimate_route_cargo`
    result where rounding leaves a fraction of a cent "spare" on a budget-limited haul) and 10
    end-to-end tests through `_send_ranked_routes` against a real `Database` (plus the real
    `/top-routes` callback): warns and hedges at the same pair, never suggests the anchor itself,
    ship- and budget-limited routes get nothing and never load the market, one market load for
    several routes, a budget caps the hedge quantity, a lookup failure still sends every route.
    Mutation-checked: 7 deliberate breakages, all caught - but two were MISSED on the first
    pass, which exposed weak tests rather than weak code (the fixture never put the anchor
    commodity on record at the pair, so "the anchor may not be its own hedge" was untestable;
    the `limited_by` check was redundant for every case tested except the rounding one), and
    both tests were strengthened until the mutations failed. Not deployed.

69. **The Backup route button - a private plan B for stock-limited routes that keeps the commodity the
    player may already hold (the second half of entry 68's answer to "hedge protection on all
    routes that would benefit").** Entry 68 measured that a same-pair hedge exists for only about one
    warned route in five, so the user asked for something better than a warning: a button, not
    another command; the alternative should KEEP the original commodity in case it is already
    bought; and when nothing can be found, say so and tell the player to continue as planned.

    **What was checked before designing**: `RouteTrackingView` is a plain `discord.ui.View(timeout=900)`
    with plain `Button`s in row 0, no owner check, not persistent (buttons die after 15 minutes or a
    restart), and it is only created when the tracking cog is loaded and the terminal ids are known -
    so `bot.discord_ui.add_backup_button` creates a bare view when there is none and puts the button
    in row 1. `/best-route`'s fallback branch is out of scope: it sends ONE shared embed with no
    per-route messages and no view. The `/mixed-routes` embed is built inline in the command, so it
    could not be reused; the answer is a compact embed built from the shared presentation helpers.
    The button is owner-only through the same `interaction_check` pattern the marketplace and
    inventory views use (Track has none, but this answer depends on the requester's ship, budget and
    filters). The search runs in a worker thread on freshly read market rows.

    **The search (`bot/uex/backup_routes.py`)** answers three separate questions, each `None` unless it
    is clearly better: (1) SAME trip, fuller hold - the held commodity plus up to two others at the
    same terminals, when they add profit; (2) a DIFFERENT destination for the held commodity, only
    when at least `MIN_DETOUR_GAIN_PCT` (10%) better than not detouring, because travel time is in no
    profit figure here; (3) "if you haven't bought it yet" - the best mixed load from that origin
    without it, only when 10% better than every option that keeps it. Rather than asking "have you
    bought it?", the message shows the sections that apply, and when only (3) exists it adds an
    explicit "Already bought X? Nothing I can find beats continuing to Y as planned" so a player who
    holds the commodity always gets an answer for their own situation.

    **Two design flaws found by the tests I wrote, in my own first version**: it needed stock still on
    record at the origin for the original commodity - but a player who bought the whole stock leaves
    the origin at 0, so the commodity being kept vanished exactly when it mattered (and, with no row,
    it told them the route "no longer looks profitable"). Fixed by modelling the anchor as cargo the
    player HOLDS (`anchor_scu` bought at `anchor_buy_price`, the price the list showed), reading only
    the destination side from the market rows, charging the full cost of any units a destination
    cannot absorb, and reporting an unpriceable original route honestly as "no demand" versus "I
    don't have a current price". `eligible_market_rows` was extracted from `build_pair_opportunities`
    (behaviour unchanged) so the anchor destinations honour exactly the same system/auto-load/dock
    filters. The list passes its own ship, budget and filters into the button's context.

    **What real data says** (a copy of the local snapshot, 576 SCU ship, the 32 best routes that hit
    the stock-limited warning): 15 have something to offer (6 fuller hold, 3 different destination,
    9 "if you haven't bought yet" - overlapping) and 17 correctly say nothing beats the plan;
    emptying the origin's stock of the held commodity changed a keep-the-commodity answer in 0 of
    32; a press takes about 20 ms (38 ms worst). The earlier prototype figure of 11 of 32 was before
    the 10% margin (different destinations dropped from 5 to 3).

    **Verification**: 18 unit tests for the search and message (including a 150-market random
    invariant: whatever keeps the commodity earns at least what continuing would, and dropping it is
    only offered when clearly better), 14 tests through the real ranked-list send path and the real
    button callback (layout beside Track, owner-only, off-loop thread, failure handling, no-data
    and bought-everything cases, filters carried through), and the `/best-route` main-branch test
    now asserts the button and its context. Mutation-checked: 22 deliberate breakages, all caught.
    Not deployed.

70. **Outside audit of entries 68-69 (routing hedge/backup work), commit `8f9be8e`: three
    confirmed findings, all fixed with tests.** (1) `/routes-from` and `/route-on-the-way` did
    real DB work (terminal-name resolution, then trading preferences) before ever acknowledging
    the interaction - `_send_ranked_routes` deferred first, but only AFTER both commands' own
    lookups had already run, risking Discord's ~3s initial-response deadline the same way the
    earlier `/set-trading-preferences` fix addressed (CLAUDE.local.md's "Established
    conventions"). Fixed by deferring as the literal first line of each command and routing
    every response after that through
    `interaction.followup`, never `interaction.response`; `_send_ranked_routes` gained an
    `already_deferred` flag (default False, so `/top-routes` - which has no pre-defer DB work -
    keeps its own unconditional defer unchanged) rather than an `is_done()` check, since the
    latter would have required updating every mocked `interaction.response` across several test
    files that construct it as a bare `SimpleNamespace(defer=AsyncMock())` with no `is_done`
    method. The regression test for "does it defer before the DB call" needed the two test
    files' `_FakeResponse.defer()`/`send_message()` to actually raise on a second call (matching
    real discord.py's `InteractionResponded`) - the original no-op mock let a forgotten
    `already_deferred=True` (a real double-defer) pass silently, since nothing observed call
    order or repetition.
    (2) `bot.uex.backup_routes._gain_pct` divides by its reference profit - safe when the
    reference is a real positive figure, but `BackupLoad`'s own accounting charges the FULL cost
    of everything a player holds even when a destination's demand can't absorb all of it
    (`anchor_unsold_scu`), so `baseline_profit` (and `best_keeping_anchor_profit`, which folds it
    in via `x or 0.0` - itself truthy for any nonzero negative) can be genuinely negative: enough
    of a held commodity goes unsold that continuing as planned is already a loss. Dividing by
    that negative reference inverts or explodes the percentage's sign, and one call site's
    literal `+` prefix (rather than a `:+` format spec) turned a negative result into literally
    "+-215%". Fixed with one shared `_profit_comparison(candidate, reference, subject)` used by
    all three comparison lines: a percentage only when the reference is a real positive profit,
    "breaks even" wording for an exactly-zero reference (also fixing a smaller pre-existing bug
    where `if baseline:`/`if reference:`/`if keeping:` silently dropped the comparison line
    entirely for a legitimate zero rather than showing one), "turns a loss into" when the
    candidate is profitable, and "avoids N aUEC of the loss" when both are still losses.
    (3) `/best-route`'s two hedge-lookup call sites called `get_mixed_route_market_rows()` (a DB
    read) and `find_hedge_cargo()` with no try/except, unlike `/top-routes`'/`/routes-from`'s
    shared pre-pass (entry 68), which already wraps this exact fetch - a failure there would
    abort the whole deferred command with no further response, and this bot has no global
    app-command error handler. Fixed with an identical try/except around each site (both the
    UEX-routes primary branch and the raw-price-row fallback), logging and continuing without a
    hedge line rather than losing the route (the `stock_headroom_warning` text and, on the
    primary branch, the Backup route button are both computed before the try block, so neither
    is affected by a failure inside it).
    Also fixed, called out by the audit as lower-severity cleanup: a trailing blank line at the
    end of `bot/discord_ui.py` and `tests/test_route_presentation.py` (`git diff --check`).
    **Deliberately not done this round**, per the audit's own priority ranking (only the three
    findings above were called "should be fixed" before calling the work polished): an explicit
    "searching current market data" message on `/mixed-routes`/`/multi-stop-route`/
    `/route-from-multi`/the ranked route commands (`/diminishing-returns` already has one), and
    visually disabling the Backup route button after its 15-minute timeout (the established
    `disable_in_background` pattern from `LegOutcomeView`/`HedgeReportView` would need the
    button's view to capture `view.message`, which it doesn't yet).

71. **The Backup route button (entries 69-70) removed after live Discord testing - not deployed
    for long enough to reach a real player, so this is a design reversal, not an incident.**
    Entries 69-70 above are left as written, per this file's own convention of appending a new
    dated note rather than editing history away, but nothing in the tree still uses them. During
    smoke testing on `TestBranch` (never on the Pi), the user judged the button itself not
    useful enough to keep: it answers "what should I do about my ship's spare capacity," which
    turned out to be a less pressing question than the one the user actually had in mind -
    "when a player REPORTS a shortfall at the destination, help them find another buyer for the
    cargo that didn't sell." That reactive, destination-side case has no coverage at all today
    (`_suggest_shortfall_hedge`, entry 66, only fires for a BUY-side shortfall at the origin,
    deliberately: "a sell-side 'less'/'missing' means demand ran short, not stock ... a
    different problem"). The next PR builds that sell-side counterpart instead, reusing
    `bot/uex/backup_routes.py`'s search (a player holding unsold cargo and looking for a
    different destination is exactly `find_backup_routes`' `other_destination` case) - so the
    module and its tests were kept in the revert rather than deleted, orphaned until that PR
    wires them into `route_progression.py`. Reverted: the `BackupRouteButton`/`add_backup_button`
    UI in `bot/discord_ui.py`, its attachment in `/best-route`'s primary branch and the three
    ranked-list commands (`bot/cogs/prices.py`, `bot/cogs/trends.py`), and
    `stock_headroom_warning`'s `has_backup_button` parameter (`bot/uex/route_presentation.py`) -
    back to pointing at `/mixed-routes` unconditionally, as it did before entry 69. The hedge/
    warning work from entry 68 and the three real correctness fixes from entry 70 (defer timing,
    the malformed-percentage fix, isolating `/best-route`'s hedge lookup) are untouched - none of
    those were specific to the button, and entry 70's fixes (1) and (3) apply to code that is
    still live. Done as a `git revert` of the button's merge commit against the current tip,
    resolving conflicts against entry 70's later changes to the same files by hand (see the
    revert's own PR description for exactly which lines were kept vs dropped) rather than
    reconstructing the pre-button files from scratch - lower risk of silently losing one of
    entry 70's fixes in the process. The button
    was never its own slash command, only a message component attached to existing route
    messages, so the command surface is unaffected - still 67 commands, unchanged from before
    entry 69.

    One real bug slipped through the conflict resolution: `git revert` reverts a file's
    WHOLE diff, not just the parts meant to go - `bot/uex/mixed_routes.py`'s
    `eligible_market_rows` extraction (also from the button PR) auto-merged away along with
    everything else in that file, even though the plan was explicitly to keep it (comment
    at the time: "harmless, still needed by backup_routes.py"). The keep-decision was made
    for `backup_routes.py` and its test file as whole-file conflicts (`git checkout --ours`),
    but `mixed_routes.py` had no textual conflict at all, so its revert applied silently and
    was never re-examined - `python -c "import bot.uex.backup_routes"` raised `ImportError:
    cannot import name 'eligible_market_rows'` the moment it was actually checked. Fixed by
    re-adding the extraction (`build_pair_opportunities` calling `eligible_market_rows`
    rather than inlining the filter). Full suite re-run after that fix: 989 passed, `ruff
    --select F` clean. Lesson: when a revert is deliberately keeping only PART of what a
    commit touched in some files, every OTHER file the same commit touched needs the same
    "did this take something I meant to keep with it" check - a clean auto-merge is not
    evidence the file's end state is what was intended, only that git found no textual
    overlap to flag.
72. **The reactive hedge the user actually wanted (entry 71's own closing note) lives on the
    SELL side, and reuses find_backup_routes' other_destination case with a deliberate
    origin=destination trick.** `_suggest_shortfall_hedge` (entry 66) only ever fired for a
    BUY-side shortfall, filling cargo space that just opened up at the SAME origin/destination
    pair via `find_hedge_cargo`. The new `_suggest_sell_shortfall_reroute`
    (`bot/cogs/route_progression.py`) fires for a SELL-side shortfall instead: the player is
    left physically holding the unsold remainder, so the question is "where else can I sell
    this," not "what else can fill my hold." Reuses
    `bot.uex.backup_routes.find_backup_routes` - the same search kept unchanged through
    entry 71's removal specifically for this - called with the CURRENT terminal passed as
    BOTH `origin_terminal_id` and `destination_terminal_id`. That is not an approximation of
    the real inputs, it is load-bearing: `find_backup_routes`' `anchor_destinations` already
    excludes `terminal_id == origin_terminal_id`, so passing the same terminal for both
    correctly rules out "sell the rest right back here" as its own candidate, and its
    `baseline`/`fuller_hold` both come back unpriced (there is no "continue as planned" once
    a shortfall already happened) - which in turn means `_clearly_better` compares any
    candidate against a `0` reference, so any profitable reroute qualifies rather than
    needing to clear `MIN_DETOUR_GAIN_PCT` over a real baseline. `ship_capacity_scu` is
    deliberately capped to exactly the shortfall amount (not the player's real ship), which
    has the side effect of zeroing `fuller_hold`'s and `without_anchor`'s search space too -
    exactly right, since only `other_destination` is shown (a design choice, not a
    limitation: `without_anchor` reads as "abandon this cargo," which is not actionable for a
    player who already owns it and needs to do something with it). `anchor_buy_price` comes
    from the paired BUY leg's `actual_price` if reported, else its `quoted_price` - read fresh
    from `route_progression_legs`, same pattern as `_suggest_shortfall_hedge`'s own
    `paired_sell` lookup. Deliberately NOT tracked with a button or a `route_progression_hedges`
    row, unlike the buy-side hedge: that table's confirmation flow piggybacks onto the anchor
    route's own NEXT leg, and a sell-side reroute has no such next leg to attach a
    confirmation to - the tracked route already ends at (or continues past) this shortfall.
    Plain suggestion only, matching `_suggest_shortfall_hedge`'s own best-effort/non-critical-
    path guarantee (wrapped in try/except, logged not raised, never touches leg persistence,
    market update, suppression, or next-leg advance). Same session, also fixed: both
    shortfall-hedge paths now say so explicitly when no complementary commodity/buyer is
    found, instead of silently sending nothing - a player who just reported a shortfall
    deserves to know the search ran and came up empty, not to wonder if the report registered.
    This closes the gap entry 71 identified: the button (removed) answered "what should I do
    with my ship's spare capacity" pre-trip; this answers "I'm stuck holding cargo, help me
    sell it," which is what the user described as their original intent for backups/hedges.
73. **Entry 72's sell-side reroute called find_backup_routes synchronously on the event loop -
    the exact bug class entries 45/46 already found and fixed for /mixed-routes and
    /multi-stop-route, missed here because this call site is new, not one of the ones those
    entries touched.** `find_backup_routes` always computes `without_anchor` internally
    (`build_mixed_routes` over the FULL market snapshot) regardless of whether the caller
    reads that field - entry 72's caller never does, but the function has no way to skip the
    work for a caller that doesn't need it. Caught by an outside audit, not a live incident:
    `_suggest_sell_shortfall_reroute` (`bot/cogs/route_progression.py`) called
    `find_backup_routes` directly in the coroutine handling a leg-outcome report, which would
    run that search on the bot's one asyncio event loop thread on a dense enough market
    snapshot, delaying every other interaction and background poller for as long as it takes -
    matching entries 45/46's own measured ~15s reproduction case almost exactly, just via a
    different entry point into the same underlying cost. Fixed identically to those entries:
    `await asyncio.to_thread(find_backup_routes, ...)`. Regression test follows entries 45/46's
    own pattern exactly - monkeypatch the module-level name to record
    `threading.current_thread()` and assert it isn't `threading.main_thread()`, not a timing
    check, which entry 45 already found can pass by accident from unrelated awaits earlier in
    the same handler. Generalizes past this one fix: entry 45's own lesson ("every OTHER
    caller of a helper, not just the one a report named") applies transitively too - a NEW
    caller added after that lesson was written can still reintroduce the exact bug the lesson
    was about, because the lesson's own audit only covers callers that existed at the time it
    was written. Any future new call site for `find_backup_routes`,
    `build_mixed_routes`/`build_multi_stop_routes`, or `allocate_pair_cargo` needs this same
    check before merging, not just the callers already known to need it.
74. **`/command-usage` (owner-only) exists to inform trimming the command surface for
    new-user friendliness, not as a general-purpose analytics feature - and the write/read
    split it landed on came from a genuine mid-build design change, not the first draft.**
    First version recorded usage as one aggregated row per command
    (`command_usage_stats(command_name, total_count, owner_count, ...)`), with the write path
    (`UexBot.on_app_command_completion`, dispatched by discord.py after every slash command
    that completes WITHOUT raising - confirmed empirically via
    `inspect.getsource(CommandTree._call)`, not assumed) deciding at write time whether the
    caller was the owner (`await self.is_owner(interaction.user)`) and bucketing the count
    accordingly. Once the user asked to also track which users use which commands, that
    per-command aggregate had nowhere to put per-user data without becoming an unbounded
    per-invocation log - the exact thing the schema comment was written to avoid. Redesigned
    around `command_usage_by_user(command_name, user_id, use_count, last_used_at)`, still one
    row per (command, user) pair, not per invocation - the write path
    (`Database.record_command_usage`) now just increments a raw `user_id` with no ownership
    concept at all, and owner-exclusion moved entirely to the read side
    (`Database.get_command_usage_stats(owner_ids: set[int])`), which GROUPs by command and
    computes total/owner/real counts, `last_used_excluding_owner_at`, and
    `distinct_real_users` (how many different non-owner users have ever run it - the clearest
    single "is anyone actually using this" signal) in one query. `owner_ids` is a set, not a
    single id, because `commands.Bot.is_owner()` populates EITHER `owner_id` (single) or
    `owner_ids` (a set, for a team-owned Discord application) depending on which applies -
    confirmed by reading discord.py's own `is_owner()` source rather than assuming a single
    id is always available. The general lesson: when a feature request changes what
    granularity a write path needs to preserve, check whether an aggregate-at-write-time
    design can even represent the new requirement before extending it - here it couldn't,
    and moving the aggregation to read time (GROUP BY over the raw per-user rows) turned out
    simpler than maintaining two synchronized counters ever would have been. `/command-usage`
    itself lives in `bot/cogs/diagnostics.py` (alongside `/test-dm`, the only other
    owner/implementation-facing command) and is listed in `help.py`'s `HIDDEN_COMMANDS` next
    to the pre-existing `marketplace-index-status` - "implementation health checks rather
    than normal player tools," per that set's own comment - so it doesn't add noise to
    `/intro` for a first-time user, which is the entire point of building it.
75. **First command-surface trim (of the new-user-friendliness push entry 74 exists to
    inform): `/my-ship` removed - but only after checking it wasn't a clean duplicate.** A
    background survey ranked `/my-ship` as "medium-high confidence, shows strictly less than
    /my-trading-preferences" - checking the actual code before deleting anything (this
    project's own "verify empirically, don't infer" convention) found that claim wrong:
    `format_trading_preferences` printed only the bare saved ship NAME, while `/my-ship`
    additionally re-resolved it live against UEX's current vehicle list to show real SCU
    cargo capacity, plus a specific "couldn't be matched, maybe renamed" note when a saved
    ship no longer resolves. Removing it outright would have been a real regression, not a
    dedup. Fixed by absorbing that value into `/my-trading-preferences` first, then deleting
    `/my-ship` for real: `format_trading_preferences` (`bot/uex/trading_preferences.py`)
    gained an optional `ship_detail: str | None` parameter appended to the ship line - kept
    the function itself pure/no-I/O per its own docstring, with the live UEX lookup done by
    the caller and passed in as already-resolved text, never fetched inside the formatter.
    `/my-trading-preferences` (`bot/cogs/trading_preferences.py`) only defers and hits
    `get_vehicles()` when a ship is actually saved (mirroring `/my-ship`'s own conditional
    lookup, not paying for a network call when there's nothing to resolve), and treats a
    `UexApiError` during that lookup the same way `/my-ship` did - degrade to the bare name
    rather than fail the whole command. `/set-trading-preferences`' own confirmation message
    still calls `format_trading_preferences` without `ship_detail` (no live re-lookup
    immediately after having just resolved/set the ship - redundant work). Generalizes past
    this one command: a survey or audit's "looks redundant" call is a starting hypothesis to
    verify against the actual code, not a finding to act on directly - the smaller, cheaper
    check (read `/my-ship`'s ~20 lines) caught a real information loss before it shipped.
76. **`/command-usage` (entry 74) grew a per-command drill-down showing real users by name,
    specifically so the owner can reach out to them for feedback - a genuinely different need
    than the aggregate counts alone answered.** `command_usage_by_user` gained a `username`
    column (`ALTER TABLE ... ADD COLUMN username TEXT NOT NULL DEFAULT ''`, plus the matching
    `CREATE TABLE` in `SCHEMA` for a fresh DB - this table already held real accumulating
    production data on the Pi by the time this landed, so the additive-only migration
    convention mattered here for real, not just in theory), refreshed on EVERY write
    (`record_command_usage`'s `ON CONFLICT DO UPDATE SET username = excluded.username`), not
    set once - the point is recognizing who to reach out to RIGHT NOW, and a stale name from
    whenever they first used a command would actively work against that. Stores
    `interaction.user.display_name` (guild nickname, falling back to global display name/
    username outside a guild - discord.py's own `User`/`Member.display_name` already handles
    that distinction), not the raw immutable username, since display name is what the owner
    would actually recognize someone by. New `Database.get_command_users(command_name,
    owner_ids)` - same owner-exclusion pattern as `get_command_usage_stats`, ranked by
    `use_count` - backs a new optional `command` parameter on `/command-usage`
    (autocompleted from `tracked_command_autocomplete`, which only suggests commands with at
    least one recorded invocation, not the full live command list, since suggesting a
    zero-usage command would just send the owner to an empty drill-down). The per-user list
    embeds real `<@user_id>` Discord mentions alongside the display name - safe specifically
    because the report is ephemeral and owner-only, so the mentioned user's client never
    renders the message and never gets pinged by it; this makes the report directly
    actionable (click through to DM) rather than just informational.
77. **Entry 76's own mention didn't actually render - caught the same day, live, by the
    user actually clicking it.** The per-user drill-down wrapped its whole body in a
    ` ```code block``` ` (matching the aggregate report's own formatting), but Discord does
    not parse `<@user_id>` mention syntax inside one - it printed as literal text
    (`<@323346922112811008>`), not a clickable mention, silently defeating the entire
    point of embedding it (click through to that user, no manual ID lookup). Also
    surfaced in the same screenshot: a genuinely correct "(unknown name)" for a row that
    predates this session's own username-tracking deploy (entry 76) - that part was
    working as designed, not a bug, but the message didn't say why, leaving it
    indistinguishable from a real failure. Fixed by dropping the code block for the
    per-user list specifically (the aggregate report keeps its own, since that one has no
    mentions to protect and benefits from monospace column alignment) and expanding the
    unknown-name fallback to explain itself ("hasn't used this command since usernames
    started being tracked") instead of leaving the owner to guess. Generalizes: Discord
    does not parse ANY markup (mentions, bold, links) inside a code block - any future
    message that needs both a code block's alignment AND a clickable mention has to pick
    one or split the two into separate lines/sections, not assume both work together.

78. **`/ingame-item-finder` (which shops sell a weapon/armor/ammo/other item, closest to a
    given location first) needed almost no new plumbing - three pieces of existing infra
    covered item resolution and location handling outright.** `item_name_autocomplete`/
    `find_item_id_by_name` (Marketplace's own item matcher, `bot/uex/marketplace.py`) and
    `terminal_name_autocomplete`/`resolve_terminal_id_by_name` (the same location-anchoring
    `/routes-from` already uses) were imported directly into the new cog rather than
    reimplemented - confirmed via `/categories?type=item`'s docs that `/items` has no
    name-search parameter of its own (only `id_category`/`id_company`/`uuid`/`size`), so
    reusing the already-warm, already-tested full-catalog matcher was the only sane option
    anyway. No new DB table or config was needed either: `/items_prices` (UEX's own
    documented +1 day cache TTL, added to `UexClient._ENDPOINT_CACHE_TTL`) is read live
    through `UexClient`'s existing in-memory cache, the same shape `/price` already uses for
    `/commodities_prices` - a genuinely new *kind* of data (shop inventory, not commodity
    trading) still didn't need a new persistence layer, since nothing about it needs to
    accumulate history the way the `intelligence.py` collectors do. The one piece that
    needed real design thought: `/terminals_distances` has no batch form (one live call per
    origin/destination pair), so ranking N candidate shops by distance means N live calls -
    batched via `asyncio.gather` in groups of 8 (matching `get_item_catalog`'s own per-
    category batch size, for consistency more than necessity) and short-circuited entirely
    when the player's own location is itself one of the candidate shops (distance is
    trivially 0, no call needed). A failed/unpriceable distance lookup (a transient error,
    or a genuinely cross-system pair) sorts LAST, never first or as a fabricated 0 - the
    same "never let unknown look like the best case" principle entry 55's terminal-health
    status field and entry 62's demand-status-code override both already established for
    unrelated fields; worth checking for the same pattern whenever a new ranked list mixes
    measured and possibly-missing values.
79. **UEX terminal names consistently follow a "Vendor - Place" convention - useful for
    display, confirmed empirically rather than assumed. A monospace-table display built on
    top of that split went through two more live-caught bugs before landing on plain text.**
    Live testing of `/ingame-item-finder` surfaced two related complaints: the shown terminal
    name gave no way to navigate (e.g. "Green Imperial Housing Exchange" for what players
    actually call Grim Hex), and two different vendors at the same place looked identical
    since only the raw terminal name was shown. Splitting `terminal_name` on the LAST `" - "`
    (`split_place_and_vendor`, `bot/uex/item_finder.py`) gives a `(place, vendor)` pair -
    verified against a real `/items_prices` pull before shipping (22 live Boomtube Rocket
    listings): 18/22 identical either way, the 4 that differ are all improvements ("GrimHEX"
    vs. the formal station name, "Checkmate" vs. "Checkmate Station"). The one exception with
    no `" - "` separator at all ("Equipment Contested Zone Checkmate") falls back to the
    structured `city_name`/`outpost_name`/`space_station_name` field instead of showing the
    whole raw terminal name - still current, still correct.

    The DISPLAY of that split went through two more live-caught bugs, both instructive. First
    attempt: a fixed-width monospace table (place, vendor, price, distance) inside a Discord
    code block, one column set at 15/17 chars. Real live data broke this immediately - four
    genuinely different Nyx terminals ("People's Service Station Alpha/Delta/Theta/Lambda")
    all truncated to the identical "People's Servi…", making them indistinguishable; worse,
    Discord has no hover/tooltip mechanism for message content at all (no JS runs in a
    message/embed), so there was no way to recover the cut-off text either. Second attempt:
    size columns dynamically to the longest real name in each result set instead of a fixed
    width (`PLACE_COL_MAX_WIDTH`/`VENDOR_COL_MAX_WIDTH`, capped generously) - this fixed the
    collision, but widening the columns made rows wide enough that Discord WRAPS them inside
    an embed field instead of scrolling horizontally, confirmed live via screenshot ("looks
    terrible now"). The "a code block scrolls, it doesn't wrap" assumption both of these
    attempts were built on was simply wrong. Final design, and the one actually live: no
    table at all - `format_item_listing_line` renders plain proportional text,
    `"**Place** (Vendor) — Price aUEC · Distance"`, one line per shop. Plain text has neither
    failure mode a fixed-width table has: it never collapses two different names to the same
    displayed text, and a long name just wraps like an ordinary sentence instead of
    misaligning a column - the entire class of bug a monospace table is exposed to simply
    doesn't apply. `build_item_listing_table`/`format_item_listing_header`/
    `format_item_listing_row` and the column-width constants from the second attempt were
    deleted outright once superseded, not kept around deprecated. Two generalizable lessons:
    (1) verify a rendering assumption (does this actually scroll? does it actually wrap?)
    against the real client before designing around it, the same "verify empirically" rule
    this file already applies to UEX API fields; (2) reusing the underlying `(place, vendor)`
    split for any future feature that displays a UEX terminal name is still worth it - it's
    the DISPLAY LAYOUT choice that needed two more tries, not the data underneath it.

80. **Most of the `/items` catalog isn't actually sold anywhere - an autocomplete built
    straight off it suggests dead ends most of the time.** Live testing flagged
    `/ingame-item-finder`'s `item` autocomplete as feeling "pointlessly bloated," showing
    names a player couldn't actually pick and buy. Confirmed empirically before designing a
    fix (same "verify against real data" rule as entry 79 and the scanner table above): of
    7,769 distinct catalogued item names, only 2,829 ever appear in UEX's own
    `/items_prices_all` - the rest (cosmetics, ship paint, and similar) have zero real shop
    listings, so autocompleting them just guaranteed a "No shop currently lists X for sale"
    reply the instant one was picked. `/items_prices_all` itself was a new discovery this
    session - unlike `/items_prices` (requires `id_item`/`id_terminal`/`id_category` filters,
    one call per item), it returns every item-price row across every terminal unfiltered in
    one call, documented 12h Cache TTL matching UEX's own hourly update cadence. New
    `UexClient.get_items_prices_all()` backs a new `sold_item_name_autocomplete`
    (`bot/cogs/item_finder.py`), scoped to items with at least one real price row.
    Deliberately does NOT fall back to the full catalog the way Marketplace's
    `traded_item_autocomplete` does (`bot/cogs/marketplace.py`) - that fallback exists for a
    documented reason (a gap in the BOT's OWN activity-tracking table, not the item's real
    availability), and that reasoning doesn't transfer here: an item missing from
    `/items_prices_all` means it's genuinely not sold anywhere right now, so surfacing it
    would just reintroduce the exact dead-end complaint being fixed. Generalizes past this
    one command: when an autocomplete or suggestion list is built from a full reference
    catalog, check whether every catalogued entry is actually a valid choice for what the
    command does - a catalog can be a superset of "real options" for reasons (cosmetics,
    unreleased items, discontinued items) that have nothing to do with gaps in the bot's own
    data collection.

81. **`/where-to-buy-ship` (every in-game terminal that sells or rents one ship, aUEC prices
    cheapest first) was shaped almost entirely by how little ship-shop data there really is.
    It has no location option and no distance sort, unlike `/ingame-item-finder`.** It reads
    UEX's per-ship `/vehicles_purchases_prices` and `/vehicles_rentals_prices` (both keyed on
    `id_vehicle`, fetched concurrently, 12h `_ENDPOINT_CACHE_TTL` per UEX's own docs) and pure
    helpers in `bot/uex/ship_shops.py` rank each list cheapest first. Rows with a missing or
    non-positive price are dropped, never shown as 0, and a fixed tie-break keeps equal prices
    in a stable order. The embed has one "Buy" field with the star system on each line, then
    one "Rent — <system>" field per star system. Lines reuse entry 79's
    `split_place_and_vendor` unchanged, in the same plain-text shape as `/ingame-item-finder`:
    `**Place** (Vendor) — Price aUEC · System · updated <t:…:R>`. For three-part terminal
    names the middle segment lands with the vendor (`**Lorville** (New Deal - Teasa
    Spaceport)`), which usefully names the spaceport. The relative timestamp is there because
    `price_buy`/`price_rent` are documented as `// last`, the most recent datarunner report,
    and real rows are often weeks old. In-game aUEC only, never pledge-store prices.

    Live facts checked against real UEX data (2026-09-25) before writing this up:
    - **Only 7 terminals sell ships**, across 4 vendor brands: New Deal (Crusader Showroom in
      Orison, Teasa Spaceport in Lorville), Astro Armada (Area 18), Buy and Fly (Ruin
      Station, Checkmate, Orbituary) and Teach's Ship Shop (Levski).
    - **174 of `/vehicles`' 282 ships can be bought.** 109 of those are sold at exactly one
      terminal (median 1, max 7 for the ATLS and ATLS GEO). With one shop for most ships,
      "closest first" answers nothing, so there is no `location` option or distance sort:
      the user's call when scoping, and price plus system is what the embed shows instead.
    - **Rentals are the wide side:** 46 ships are rentable across 32 terminals (Vantage
      Rentals 17, Traveler Rentals 13, Regal Luxury Rentals 1, Teach's Rentals 1), up to 32
      locations for one ship (Salvation; MOLE 29, Cutlass Black and Prospector 28). That
      spread is why rentals are grouped per star system. The largest real outputs are about
      3,260 chars, well under Discord's 6,000 total, but the embed still goes through
      `add_chunked_fields` all-or-nothing (footer set before the loop, per the earlier
      footer-budget lesson), falling back to plain text rather than a partial embed.
    - **Every rentable ship is also buyable**, so the rental-only path is covered by tests
      only; no live ship reaches it today.
    - **108 ships have nothing listed at all**, e.g. the Idris-P. Those get one plain message
      ("UEX has no in-game purchase or rental location on record for **Idris-P**"). If only
      one of the two fetches fails, that section says it couldn't load, even when the other
      section is empty, so "couldn't check" never reads as "nothing on record."
    - **4 of 339 rental rows arrive with no star system** (`star_system_name` null,
      `id_star_system` 0): MOTH at terminals 814, 559 and 773, and Aurora Mk II at 150, even
      though other rows at those same terminals carry one. `terminal_ids_missing_star_system`
      collects just those ids and the cog looks them up through the existing
      `Database.get_terminal_star_system` (the `terminal_reference` cache). The row's own
      system always wins; a failed (`sqlite3.Error`) or empty lookup leaves the row in an
      "Unknown system" group shown last, never guessed and never dropped.

    **Autocomplete only offers ships with at least one buy or rent row** - entry 80's PR #50
    lesson applied up front instead of after live complaints: suggesting all 282 ships would
    guarantee a dead-end reply for the 108 with nothing listed. It's built from
    `/vehicles_purchases_prices_all` and `/vehicles_rentals_prices_all`, matched on
    `id_vehicle`, not names. Those two endpoints return only short terminal names ("New Deal
    Lorville", not "New Deal - Teasa Spaceport - Lorville"), so they feed the autocomplete and
    nothing on screen. If one `_all` call fails the other's ships are still offered; if both,
    or `/vehicles` itself, fail it offers no suggestions rather than an error.

    **Rental prices are labelled as a 1-day rate.** UEX documents `price_rent` only as `float
    // last`, with no duration. Evidence behind the label, recorded in
    `bot/uex/ship_shops.py`'s `RENTAL_RATE_NOTE` comment: UEX's own terminal rent tabs label
    the figure "UEC / Day", and Cornerstone's per-duration listings match it at the 1-day
    price only. The 3/7/30-day prices differ from it, and not by one fixed discount (it varies
    per ship), so no multi-day price is derived. Live data agrees: the cheapest rent is 1.5% to
    2.8% of the cheapest buy price across all 46 rentable ships (median 2.5%; Cutlass Black
    50,274 vs 2,010,960), the scale of a single day, not a month. Each rent line says
    "aUEC / day", and the caveat "Rental prices are the 1-day rate; longer rentals are
    discounted in-game" appears once in the embed description (and the plain-text fallback),
    not repeated on up to 32 lines.

    Known leftovers: "Sabre Raven EX" is two `/vehicles` ids (290 and 291) and `resolve_ship`
    picks the first, harmless today since neither is sold or rented. It's deliberately
    standalone rather than wired into `/ship-parts-finder` (the user's choice when scoping,
    over a "where to buy" section inside the parts thread); the two only share `/intro`'s
    "🚀 Ship & Cargo" category. Every message
    is sent with `AllowedMentions.none()`, since ship names and whatever the user typed are
    echoed back verbatim.

82. **An outside audit of `370e232..d8a0bc2` found a missing migration and unbounded
    autocomplete latency.** (a) P1: `ship_parts_shopping_entries`' first shape (commit
    `370e232`) had no `port_name` column; #55 added it to the table's `CREATE TABLE IF NOT
    EXISTS`, which never upgrades an existing table, so any database created by `370e232`
    alone would fail every lock-in with "no column named port_name". Production was never
    exposed: the Pi jumped from `1b3fad9` straight to `4be1b26` (which already had the new
    shape), and a live lock-in afterward succeeded. The only old-shape table was the local
    dev DB's, dropped by hand at the time. Still fixed properly:
    `_migrate_ship_parts_entries_port_name` rebuilds the table when `port_name` is missing
    (the same detect-and-rebuild pattern as `_migrate_negotiation_message_seen_scope`).
    Old rows have no record of their physical slot, so they keep their part under the
    placeholder slot `unknown_slot` rather than being dropped or guessed. The regression
    test builds the exact `370e232` table and reproduces the audit's error when the
    migration call is removed. The lesson: a fix that changes an existing table's shape in
    `SCHEMA` needs a migration even when "nothing deployed has the old shape yet", because
    that is easy to be wrong about, and a migration costs little. (b) P2: `/where-to-buy-ship`'s
    and `/ingame-item-finder`'s autocompletes caught `UexApiError` but had no time limit.
    `UexClient` allows a 15s timeout with retries, and Discord drops an autocomplete answer
    after about 3s, so a cold cache quietly produced no suggestions. New
    `bot/autocomplete.py` `gather_within()` stops waiting after 2.5s but deliberately does
    not cancel the slow fetches, so they finish and fill the 12h cache for the next
    keystroke. Both cogs also pre-load those caches in `cog_load`, so the first user after a
    restart isn't the one who pays for the cold fetch. Other autocompletes in the bot
    (e.g. `ship_name_autocomplete`, `terminal_name_autocomplete`) weren't in the audit's
    scope and still wait without a limit.

83. **`/ship-parts-finder`'s comparison text was rebuilt from mockups, and making it
    readable exposed that most of what it listed was wrong for the slot.** The owner's
    verdict on the old text was "looks terrible": each part was one line of raw wiki field names
    (`max_health: 72000 · decay_ratio: 0.25`), with values every option shared repeated on
    every line. The owner picked layout "A" from mockups against real shield data and asked
    for the same treatment per category. New `bot/uex/ship_part_display.py` (pure):
    - A heading names the slot (`Shield Generators · Shield Generator Left (S1)`, or just
      `Radar (S1)` when the port name only repeats the category), then an "All options:"
      line for any stat every part shares.
    - Each part gets three lines: name · grade · class · maker, then price · shop ·
      distance, then labeled stats that differ. `part_stats` has one handler per category
      (weapon, shield, quantum drive, mount, missile rack, radar, power plant, cooler). A
      shape it doesn't know gets no stats, never a field dump.
    - Whole parts are shown up to a 1,400-char budget, stopping at the first that doesn't fit
      (closest-first order kept), plus "+ N more in the dropdown below". The selected part is
      always shown. Real Avenger Titan messages land at 1,500-1,600 chars.
    - The shop is "Place (Vendor)" like `/ingame-item-finder`, or "Vendor at Place" when the
      place already ends in parentheses (`Ship Weapons at Pyro Gateway (Stanton)`).

    **Weapons were unreachable, and are now their own category.** The wiki types every gun
    hardpoint as `Turret`, and UEX's "Turrets" category is gimbal/spinal mounts, so there was
    no way to shop for a gun. A Turret port whose `compatible_types` include `WeaponGun`
    (`ShipPort.accepts_guns`, stored as a new `ship_parts_reference.accepts_guns` column) is
    now offered under both UEX "Guns" (shown as "Weapons") and "Turrets" (shown as "Gun
    Mounts"), separately (the owner's call). UEX category names stay the stored keys, so
    saved entries don't change; `category_label` is display only. Life support was dropped on
    the owner's call: almost none are sold, and the wiki has no stats to compare.

    **Prices come from UEX's `/items_prices_all`, not the wiki's embedded copy.** That copy
    was missing for many parts UEX really lists (Stronghold, 7CA 'Nargun', Durango all showed
    "price unknown"). `cheapest_listing_by_item` picks each part's cheapest shop row, and full
    terminal names come from `terminal_reference`. Candidates are now priced, located and
    sorted closest-first before being cut to 15. Previously the cut came first and silently
    dropped the closest shops (the "filter before truncating" lesson again).

    **UEX's catalog `size` is wrong often enough that it no longer decides fit.** Checked
    every sold part against the wiki's own size (2026-09-25):
    - Missile racks: 18 of 19 listed as "6", including the MSD-322, which is really S3. The
      Avenger Titan's S3 rack slots showed nothing at all.
    - Guns: 7 of 86 wrong (AD4B Ballistic Gatling listed S1, really S4; Revenant Gatling
      listed S4, really S3).
    - Shields: 6 of 41 wrong (GUARD listed S1, but its 72,000 HP is S3-class).
    - Power plants: 4 of 41 wrong (FullForce Pro listed S1, really S3).
    - Gun mounts: 9 of 19 wrong, several with no UEX size at all, so never offered.
    - Coolers: 1 of 52 wrong. Radar: 6 of 56 wrong. Quantum drives: 0 of 44.

    `part_fits_port` uses the wiki's size, with UEX's only as a fallback when the wiki has
    none (it reports 0 for a few, e.g. IonWave). Missile racks never fall back
    (`WIKI_SIZE_ONLY_CATEGORIES`). `candidate_items_for_port` now filters by category only.
    `candidates_for_port` loads wiki detail in closest-first order, a batch at a time, until
    the limit is filled, so a slot doesn't cost a detail call per sold part in its category.
    Details (and misses) are cached 24h.

    **Radars mostly had no wiki detail, because UEX's uuid for them doesn't exist on the
    wiki.** The same name does resolve, so `WikiApiClient.find_item_detail_by_name` is the
    fallback. It takes a single exact, case-insensitive match only, the same rule as
    `get_vehicle_ports`, because `filter[name]` matches substrings. A name with several exact
    matches returns None rather than a guess.

    **Size alone offered other ships' own turrets.** An S4 Avenger nose was offered the
    "Reliant Toshima Turret" and the "Drake Buccaneer Spinal Mount". Wiki items carry
    `required_tags` (`MISC_Reliant_Base`), and a ship carries `port_tags`
    (`AEGS_Avenger_Base`, via new `WikiApiClient.get_vehicle_loadout`, stored space-separated
    in a new `ship_parts_reference.port_tags` column). `tags_allow` applies the game's own
    rule: every required tag must be present.

    That rule then hid the generic VariPuck S4 too. UEX's uuid for "VariPuck S4 Gimbal
    Mount" is the wiki's Polaris-only variant, one of six wiki items with that exact name
    (generic, Polaris, M80, Wolf, Intrepid, Stinger). So a part that fails the tag check gets
    every same-named variant (`find_item_variants_by_name`; the list rows are full records),
    and `pick_fitting_variant` swaps in an unrestricted one, else one this ship's tags allow.
    That also replaces the wrong variant's stats.

    **Some ships had no slots at all, because of name mismatches.** The wiki names some ships
    with their maker ("MISC Reliant Tana", "MISC Freelancer") where UEX's `name` doesn't.
    `_wiki_ports` retries with UEX's `name_full`, which recovers 21 of the 88 UEX ships the
    wiki didn't match by name. Most of the other 67 are concept ships or special editions the
    wiki's game data doesn't have.

    **After deploy:** existing `ship_parts_reference` rows get `accepts_guns=0` and
    `port_tags=''` from the ALTERs until the startup/daily refresh rewrites them. Until then
    there's no Weapons category, and ship-specific parts are hidden (never wrongly offered).
    Still not in `PATCH_NOTES.md` or the Trading Console artifact, per the owner: the finder
    isn't announced until they say it's ready.

84. **Per-category extra stats for `/ship-parts-finder`, picked by the owner from mockups.**
    After entry 83's layout A shipped, each category was mocked up with live Avenger Titan
    data twice, as it was and with extra wiki stats, and the owner picked one per
    category. `part_stats` (`bot/uex/ship_part_display.py`) now adds:
    - Weapons: alpha (damage per shot, later labelled "alpha" on request), fire rate and projectile speed (`vehicle_weapon.
      damage.alpha_total`, `rpm`, `ammunition.speed`). Burst DPS alone hid that the M6A
      Cannon hits 615 per shot at 100 rpm while the AD4B Gatling hits 84 at 900 rpm.
    - Radar: cooldown (lifted into the header when every option shares it), EM
      signature and component HP.
    - Power plants: EM signature and component HP. Coolers: IR and EM signature (coolers
      are the main IR source) and component HP.
    - Shields: EM signature, reserve pool regen rate, and the delay before regen restarts
      after a hit (`shield.regen_delay.damage`).
    - Quantum drives: EM signature. Fuel use was dropped, since it's 0.005 SCU/Gm on every
      S1 drive.

    Signature is `emission.em_max` / `emission.ir`, and component HP is
    `durability.health`. A zero signature is shown (worth seeing), a missing one isn't.
    Gun mounts and missile racks stay as they were: component HP was the only extra
    available, and it's the same 200 HP on every rack. Real messages still land at
    1,450-1,650 chars.

85. **`/ship-parts-finder` pages its list and ranks each category by its key stat.** Live
    feedback on a Perseus quantum-drive list: only 7 of 12 parts fit in one message, and
    the rest were only reachable through the dropdown. It was worse than it looked: each
    slot was also capped at 15 parts, so in the biggest slots (about 25 sold S2 guns, 19 S1
    coolers) some parts weren't in the dropdown either. The owner picked page buttons from
    mockups, over two columns (phones stack them), one-liners for the overflow, or one
    long embed. Worries raised when choosing: a slot too big for any single page, and the
    dropdown's 25-option limit.
    - **Pages** (`paginate_parts`, `bot/uex/ship_part_display.py`): whole parts in ranked
      order, at most 6 per page (`PAGE_SIZE`). A page also stops early if the next part
      would pass the 1,350-char list budget. Room for the one "Selected" note is reserved
      on every page, so picking a part never reflows the pages. Previous/Next sit beside
      "Lock in selected part", with "Page N of M" under the list. The 15-part cap
      (`MAX_CANDIDATES_SHOWN`) is gone. Every fitting part is on some page.
    - **Dropdown per page**: `_PartSelect` holds only the current page's parts, so it can't
      hit Discord's 25-option limit however big the slot. A picked part stays picked across
      pages. The "Selected so far" line keeps naming it, and it's only marked (✅) on its
      own page.
    - **Ranking** (`ranking_stat`): highest first by quantum speed (drive speed), power
      generation, cooling, shield HP, DPS (burst), radar aim assist range, gun mount max
      gun size held (then mount count), and missile size (then count). Ties go to the
      closer shop, then the cheaper one. A part with no wiki detail ranks last. The header
      says "N parts, best <stat> first". This replaces closest-first, which the owner had
      accepted before paging made nothing get cut off.
    - **All details load up front now**, since ranking needs every part's stat. Cold first
      loads measured 0.2-4.7s per category (Perseus and Avenger Titan, live), then 0s from
      the 24h cache. To keep a full cache small on the Pi, `DETAIL_CACHE_MAX` went 500 to
      1,000 and cached details are stripped of fields nothing reads (`_slim_detail`:
      images, descriptions, shop lists, variants...).

    Measured live: the largest page was 1,521 chars (Discord's limit is 2,000). The Titan's
    S1 coolers show all 19, where the cap had hidden 4.

86. **Guns inside turrets, locked weapon ports, and tag checks in both directions.** Live
    report on the Perseus: "Turret Remote Top (S3)" offered only Gun Mounts (a generic
    VariPuck, labelled "Holds 1× S1-S13 gun"), with no way to buy guns for it. The wiki's
    game data showed three separate gaps:
    - **The guns sit inside the turret.** The ship's slot is the "Remote Turret" housing
      (`compatible_types` Turret only), and its two S3 gun hardpoints
      (`hardpoint_gimbal_left`/`_right`) live in that item's own `ports`. New
      `child_gun_ports` (`bot/uex/ship_parts.py`) reads them from the stock item's wiki
      detail. The cog's `_with_child_gun_ports` adds them when a ship is opened, from the
      cached detail, not in the daily refresh (that would be a wiki call per turret across
      all 282 ships). They're named `<turret port>/<gun port>` so a saved entry stays tied
      to that exact slot, and shown as "Turret Remote Top · Gimbal Left (S3)". A gun slot
      whose `compatible_types` also list Turret offers Gun Mounts too. The Perseus now
      offers 4 gun slots with the 18 real S3 guns.
    - **Locked ports.** The wiki's `editable` flag (from the game data) is false for the
      Perseus's remote turret housings and for the PDCs' own guns. A weapon or turret port
      the player can't change is no longer shopped under either category. Other component
      types don't read the flag yet, to limit the change to what the report showed. The
      owner wasn't sure these guns can really be changed in-game. The finder follows the
      game data's flag, which marks them editable.
    - **Port-side tag requirements.** Only the part's `required_tags` were checked against
      the ship. A port's own `required_tags` must also all be in the part's `tags`: the
      Perseus turret slot requires `RSI_Perseus_Remote_Turret_Top`, a PDC slot requires
      `PDC`. PDC slots now offer only the Pepperbox, not ordinary gimbals. A part with no
      wiki detail can't show its tags, so it doesn't fit a tag-gated port.
    - **The S1-S13 label**: twelve wiki items are named "VariPuck S3 Gimbal Mount", and
      `pick_fitting_variant` took the first unrestricted one, `Mount_Gimbal_S3_AllSizes`.
      It now prefers the shortest class name, i.e. the plain `Mount_Gimbal_S3`.

    Three new `ship_parts_reference` columns: `editable`, `required_tags` and
    `equipped_uuid`. Old rows default to editable, no tags and no stock item until the
    startup refresh rewrites them, which is the same behavior as before this change.

    Same round: "the list is missing the S5 Attrition laser repeater" (Constellation
    Andromeda) turned out to be page 2. At 875 DPS in the game data it's the lowest of the
    7, and page 1 holds 6. The page line now says how many more are waiting ("Page 1 of 2 ·
    1 more on the next page").

87. **Every background loop now survives any single failure.** The 2026-09-25 full-project
    audit (`docs/audits/2026-09-25-full-project-audit.md`, finding REL-3) found nine
    `@tasks.loop` bodies where a DB call or a data-shaping step sat outside any
    `try/except`, or was only covered by `except UexApiError`. discord.py restarts a loop
    only after a narrow set of network errors. So a `sqlite3.OperationalError` ("database
    is locked" past the 30s busy timeout) or a `TypeError` from an odd UEX row stopped that
    loop until the next restart, with nothing visible to players. This is the same
    incident as the earlier `snapshot_item_activity` fix. That fix, and
    `retry_pending_route_progression_actions`'s guard, were applied per loop and never
    swept across the rest.
    - **Loops fixed**:
      - `poll_alerts`, `poll_stock_alerts`, `post_scheduled_digests`,
        `poll_marketplace_alerts`, `poll_negotiation_messages`, `poll_scanner`,
        `poll_abandoned_threads`
      - `snapshot_fuel_prices`: its final DB write was the only unguarded step among the
        four collectors.
      - `refresh_trending`: not in the audit's list, found by grepping every
        `@tasks.loop`.
    - **Already fully guarded, left alone**: blueprints, the other three collectors,
      marketplace, personal inventory, the retry loop, and the ship parts refresh.
    - **Two layers.**
      - An outer guard: the loop's body moved into a `_..._once()` helper (or the list
        fetch got its own try), and anything escaping it is logged and retried next cycle.
      - A per-item guard around each alert, keyword group, user, negotiation, watcher,
        guild or stale thread. Without it, one row that fails every time would abort the
        whole cycle at that row and starve everything queued after it, forever.
      - The negotiation checkpoint still only advances on success, so a failed negotiation
        is retried rather than lost.
    - **Tests**: `tests/test_background_loop_guards.py` starts each real loop with a failure
      injected into its first step and asserts `not loop.failed()`. It also has three
      one-bad-item-doesn't-block-the-next cases (price alerts, negotiation users, scanner
      watchers). All 12 fail against the pre-fix code.
    - **Out of scope, still open in the audit**: delivery failures still recorded as
      success in three alert paths (REL-7), and a partial `/top-routes` refresh replacing
      the good snapshot (REL-5). This change keeps each loop alive; it doesn't change what
      a cycle does with a failed delivery or a half-failed fetch.

88. **Ship Parts Finder: wiki outages aren't cached as misses, and a stale load can't
    overwrite a newer pick.** Audit findings REL-1, REL-2 and MSG-3, fixed together since
    the finder is in live testing.
    - **REL-1, outage cached as "no detail" for 24h.** `_item_detail_cached` caught every
      `WikiApiError` as "the wiki has no such part" and cached that for
      `DETAIL_CACHE_SECONDS` (24h). A brief outage therefore left every part loaded during
      it with no stats and fitted by UEX's catalog size for a day. That size is wrong for
      18/19 missile racks (entry 83), so racks vanished ("No currently-sold missile
      racks"), and turret gun slots vanished too.
      - The catch can't simply be dropped, because the wiki also raises for real misses. A
        404 for a UEX uuid it doesn't know is how most radars reach the by-name fallback.
      - So `bot/wiki_api.py` gained `WikiUnavailableError(WikiApiError)`, raised only when
        `_get_json` runs out of retries (network errors, 429s, 5xx). Following the "classify
        by type, not message text" lesson, it's the structural marker for "didn't answer" as
        opposed to a definite answer.
      - A lookup where either the uuid or the name path went unanswered, and nothing was
        found, isn't cached. It goes in `_wiki_outages` and is skipped for
        `WIKI_OUTAGE_RETRY_SECONDS` (5 min), then asked again, so browsing during an outage
        doesn't wait ~96s per part every time. It raises `WikiUnavailableError`, which the
        callers' existing `gather(return_exceptions=True)` already treats as "no detail".
      - Real misses are still cached for 24h, as before.
      - The player is told. `candidates_for_port` returns a `PartCandidates` (a list
        subclass, so every caller and test still sees a list) carrying `wiki_unavailable`,
        the count of the slot's sold parts the wiki didn't answer for, counted before the
        fit filter drops them. The command counts turrets whose gun slots are missing for
        the same reason (`turret_gun_lookups_unanswered`). The browser shows a ⚠️ line for
        either.
      - Those lines come out of the page's list budget (`LIST_BUDGET_CHARS` minus the notes)
        rather than being added on top. Measured worst case, 30 long-named guns with both
        notes: 1,675 chars. Before the budget change it was 1,981, too close to Discord's
        2,000.
    - **REL-2, a stale load overwrote a newer pick.** `show_category`/`_load_candidates` set
      the category and port, then awaited the slow `candidates_for_port`, and applied its
      result unconditionally.
      - The race: pick Power Plants (cold, slow), then Quantum Drives (cached). The power
        plants landed under the Quantum Drives heading, and "Lock in" saved one as the
        ship's quantum drive.
      - Fix: a `_load_seq` counter, bumped on every category or slot pick. A load whose
        number is no longer current drops its result and doesn't touch the message, since
        the newer pick's interaction updates it.
      - A second hole in the same flow: `show_slot` left the previous slot's parts, and
        their dropdown, live during the load. One could be picked and locked in under the
        new slot. `_load_candidates` now clears the list the moment a load starts.
    - **MSG-3.** PATCH_NOTES 2.12, the module docstring and the Trading Console (v14) all
      said "the closest shop". Each part is actually shown at its cheapest shop, with that
      shop's distance; closest-first ordering was replaced by stat ranking in entry 85.
      All three now say so. Older entries here are history and stay as written.
    - Tests: two in `tests/test_wiki_api.py` (exhausted retries raise the subclass; a 404
      raises plain `WikiApiError`, not retried). Eight in `tests/test_ship_parts_finder.py`
      (outage retried rather than cached, real miss still cached, the count, the notes, the
      turret count, the 2,000-char worst case, the stale-load race, and clearing the list
      on a slot switch). The race and slot tests fail on the pre-fix code on behaviour
      alone.

89. **Background notifications are marked done only once they're settled.** Audit findings
    REL-4 and REL-7.
    - **The bug**: several alert paths caught a failed send, logged it, and marked the
      notification done anyway, which is the gap the negotiation-alert fix closed
      earlier. Never applied to:
      - price alerts, which were deactivated before delivery was even tried, so a failed
        channel post plus a failed DM used the alert up;
      - marketplace alerts, which marked the listing seen after a failed DM;
      - the scanner, which marked the deal seen after a failed channel post and, against
        the "any channel post can 403, fall back to DM" convention, had no DM fallback;
      - stock alerts, not in the audit's list and found by checking every caller, which
        saved "in stock" state for a terminal before its notification went out.
    - **The mirror problem (REL-4)**: negotiation alerts already retried a failed DM,
      but retried everything. A message over Discord's 2,000-char limit (UEX allows
      65,535) or a DM to a user with closed DMs failed identically every 5 minutes,
      forever: a lost notification plus an endless stream of refused DMs, the pattern
      that can get a bot flagged.
    - **The shape**: new `bot/delivery.py` gives every send one of three outcomes.
      - `DELIVERED`.
      - `RETRY`: 5xx, 429, network error. Leave it pending.
      - `UNDELIVERABLE`: any other 4xx (closed DMs 403/50007, missing channel
        permissions, unknown user, too long). Settle it and stop.
      - `Delivery.settled` means anything but RETRY.
      - `send_dm` and `send_to_channel_or_dm` do the sending. The latter is delivered if
        either path works, RETRY if either failed only temporarily, and UNDELIVERABLE
        only if neither can work.
      - Callers mark done only when settled:
        - A price alert is deactivated once settled.
        - A stock alert terminal's state is saved only once its restock notice is
          settled, so an unsent one is detected as a restock again next poll.
        - A marketplace listing or scanner deal is marked seen once settled. After a
          RETRY or an UNDELIVERABLE, that alert or watcher stops for the cycle rather
          than failing on every remaining item.
      - Negotiation DMs go through `fit_message`, which trims the body and adds a
        "read the rest on UEX" note. Once one is UNDELIVERABLE, the rest of that
        negotiation's new messages are marked seen without another refused send.
    - **Accepted trade-off**: deactivating or marking seen after the send means a DB
      failure between the two can repeat a notification next poll. A duplicate beats a
      silently lost one.
    - **Deliberately left alone**: `personal_inventory.py`'s status DMs. They report an
      action that has already happened, and the job's own state is the record, so
      there's no "seen" state for a failed DM to advance wrongly; `/inventory-resolve-
      floor` resends the floor prompt.
    - **Tests**: `tests/test_alert_delivery.py`, 13 tests. 8 fail on the pre-fix cogs; the
      other 5 test the new module itself, plus two behaviours the old code already had
      right. Existing negotiation-test fakes now return `Delivery` values instead of bools.

90. **Marketplace quality uses the real 0-1000 scale, movers show their own currency, and
    the scanner can be turned off.** Audit findings MSG-1, MSG-2 and UX-3.
    - **MSG-1.** UEX documents a listing's `quality` as 0-100, but real listings use the
      game's 0-1000 (the "trust the data" convention in CLAUDE.md). Yet
      `/marketplace-search`'s and `/marketplace-alert-add`'s option descriptions, the
      search footer, and `parse_listing_quality`'s docstring all said 0-100. An alert with
      no max quality showed "0-100" in three places: the add confirmation and both
      `/alert-list` views.
      - So a player typing "at least 80" meant high quality, but matched almost every
        listing.
      - The three range displays now share `format_quality_range` (`bot/uex/marketplace.py`),
        and an unset max shows `QUALITY_MAX` (1000).
      - The four options take `app_commands.Range[float, 0, 1000]`, so out-of-scale input is
        refused by Discord itself.
      - Checked read-only on the Pi first: the one live alert with quality bounds is 0-0,
        so no stored alert changes meaning.
    - **MSG-2.** `compute_marketplace_movers` dropped the row's `currency` (UEX's
      `/marketplace_trends` sends UEC, WIF or MGS per row), and `/marketplace-movers`
      printed "UEC" for all of them. `MarketplaceMoverEntry` now carries `currency`
      (default UEC, like the other Marketplace parsers), and the command shows it.
    - **UX-3.** There was no way to stop the deal scanner: no command, no DB delete.
      - New `Database.clear_scanner_channel`, reached from a **Turn off** button on
        `/scanner-status`'s reply (`ScannerOffView`). It's a button rather than a new
        command, to keep the command list short for new players.
      - The button only works for the player who ran the command, and it greys itself
        out on timeout (the "dead buttons look live" finding, UX-7, for this one view).
      - Seen-deal rows are kept, so turning the scanner back on doesn't re-send deals
        already shown.
      - `/set-scanner-channel`'s reply now points at the button.
    - PATCH_NOTES 2.13 covers these, plus PR #66's delivery fixes, which had no player-facing
      note yet. Tests: `tests/test_marketplace_labels_and_scanner_off.py` (8).

91. **Route commands say the real reason nothing, or no cargo math, came back.** Audit
    findings UX-2 and MSG-4, plus MSG-7 in passing.
    - **UX-2.** A saved `/set-trading-preferences` filter (auto-load-only, system,
      space-only, capital-ship access) that ruled out every route read as "No ... found right
      now". `/top-routes`' auto-load branch even said "try again once more route data has
      been collected", with no hint that the player's own saved setting was the cause.
      - Each command now records which filters came from saved preferences, not its own
        options, before filling them in. That's a plain boolean or label per filter, captured
        before the `if x is None: x = prefs[...]` fallback.
      - The empty-result message then appends `saved_filters_hint(saved_filter_labels(...))`
        (`bot/uex/trading_preferences.py`), which names those settings and how to override
        or change them.
      - Where it applies: `/best-route` (both branches) and `_send_ranked_routes`
        (`/top-routes`, `/routes-from`, `/route-on-the-way`) name only the filter that
        emptied that stage. `/mixed-routes`, `/multi-stop-route`, `/route-from-multi` and
        `/diminishing-returns` name every saved filter that's active, since any of them can
        be the cause.
      - Capital-ship access counts as "saved" only when the preference is on and the ship
        wouldn't already require it.
      - A filter passed on the command itself gets no hint, since the player knows they set
        it.
    - **MSG-4.** Three different cases all fell through to `ship_vehicle = None`, then to
      "set a default ship with /set-default-ship", in both the footer and the per-route
      "Cargo: unknown" line:
      - no ship at all;
      - a saved or typed ship that no longer resolves;
      - UEX's vehicle list failing to load.
      - New `missing_ship_note` / `missing_ship_cargo_line` (`bot/uex/route_presentation.py`)
        tell them apart, using a new `ship_lookup_failed` flag set in each command's
        `get_vehicles()` except branch.
      - The "resolved, but no cargo capacity on record" case already had its own wording.
      - `/intelligence-brief`'s vague "ship cargo capacity unavailable" now uses the same note.
    - **MSG-7.** `/mixed-routes`' empty message said "with auto-load at the origin", but it
      checks both ends (see CLAUDE.md's autoload convention). It now says "at both ends".
    - Tests: `tests/test_route_messages.py` (8): the helpers, `/top-routes`' saved-vs-explicit
      auto-load cases, the unmatched-ship and UEX-down footers, `/best-route`'s saved system,
      and `/mixed-routes` naming two saved filters.

92. **Two things that grew on the Pi without limit are now bounded.** Audit findings REL-9
    and REL-10, in line with the standing "keep the Pi lean" preference.
    - **REL-9, UEX response cache.** `UexClient._cache` only replaced an entry when the
      same key was requested again, and never removed one. High-variety keys, such as
      terminal-distance pairs from the item finder, ship parts and multi-stop, plus
      `marketplace_listings?id=` lookups and per-item prices, accumulated until the next
      restart. Frequent deploys were masking it. New `_store_cached`:
      - sweeps expired entries every `_CACHE_SWEEP_EVERY` (200) writes;
      - caps the cache at `_CACHE_MAX_ENTRIES` (5,000), dropping the least recently
        written first (a rewrite moves its key to the end).
    - **REL-10, `liquidity_score_snapshots`.** Measured read-only on the Pi on 2026-09-29:
      445,518 rows over 37 days (~12k/day), in an 80 MB database.
      - Both readers did a full `SCAN`: `get_liquidity_movers` filters by time only, and
        `get_liquidity_history` by name `COLLATE NOCASE` plus time.
      - `idx_liquidity_snapshots_item_time` exactly duplicated the primary key.
      - Fix: the schema now drops that index and adds `idx_liquidity_snapshots_hour`
        `(recorded_hour)` and `idx_liquidity_snapshots_name_hour`
        `(item_name COLLATE NOCASE, recorded_hour)`. The COLLATE has to match the query's
        for SQLite to use the index. Both `EXPLAIN QUERY PLAN`s now show them.
      - New `prune_liquidity_snapshots`, run after each hourly write, keeps
        `LIQUIDITY_SNAPSHOT_RETENTION_DAYS` = 14. That's twice the longest window anything
        reads (`/liquidity-trends`' 7 days), and the full history survives in the PC's
        archived deploy backups.
    - **A rehearsal on a copy of the Pi's real database changed the design.**
      - The first version pruned with one `DELETE`. On the copy, that removed 278k rows in
        8.2s on this PC, and the Pi is several times slower: close to the 30s
        `busy_timeout`, so other writers, players' commands included, could fail with
        "database is locked".
      - It now deletes in `LIQUIDITY_PRUNE_BATCH_ROWS` (5,000) batches, each its own
        transaction (~0.22s each on the PC), with at most `LIQUIDITY_PRUNE_MAX_BATCHES`
        (20) per call.
      - The same copy drained its backlog over three hourly runs (100k, 100k, 73k) to
        167k rows.
      - Index creation took 1.1s. Movers went 0.053s to 0.024s and history 0.054s to
        0.010s, measured on the PC.
      - SQLite reuses freed pages, so the file stops growing but doesn't shrink without a
        `VACUUM`. That's deliberately not run: it rewrites the whole file and locks the
        database while it does.
    - **Not changed**: the other observation tables. They record changes only, so their
      growth is bounded by how often the market changes, not by time.
    - Tests: `tests/test_pi_growth.py` (5): the cache sweep, the cap and its ordering,
      14-day retention, the batch cap, and both indexes being used with the duplicate gone.

93. **Charts draw off the event loop, and every UEX-backed autocomplete is time-limited.**
    Audit findings REL-14 and REL-12.
    - **REL-14.** `/liquidity-trends`, `/marketplace-history`, `/commodity-history` and
      `/diminishing-returns` drew their chart with pyplot directly in the command
      coroutine. The bot has one asyncio event loop, so every other command and poller
      waited while matplotlib rendered.
      - The four `render_*` calls now go through `await asyncio.to_thread(...)`.
      - `bot/uex/charts.py` builds each chart on `matplotlib.figure.Figure` instead of
        pyplot. pyplot keeps a global registry of open figures that isn't thread-safe, so
        two charts drawn in worker threads at once could corrupt each other. A plain
        `Figure` isn't registered anywhere, so there's nothing to close and nothing shared.
    - **REL-12.** PR #59's time limit (`bot/autocomplete.py`) only reached
      `/ingame-item-finder` and `/where-to-buy-ship`. Five autocompletes still awaited UEX
      with the client's full 15s timeout plus retries, well past Discord's ~3s deadline, so
      a cold cache meant no suggestions and nothing logged.
      - Affected: `ship_name_autocomplete` (`ships.py`, shared by several commands),
        `commodity_name_autocomplete` (`prices.py`), `mineable_commodity_autocomplete`
        (`mining_locations.py`), `raw_commodity_autocomplete` (`refinery.py`) and
        `category_autocomplete` (`marketplace.py`).
      - New `fetch_within(aw)` wraps `gather_within` for the common one-fetch case. It
        returns the result, or `None` on a `UexApiError` or past the budget; anything
        else is a real bug and is raised. The slow fetch keeps running and warms the
        cache, as before.
      - Checked every other autocomplete in `bot/cogs/`: the rest read the DB or an
        already-warm in-memory catalog, not UEX.
    - Tests: `tests/test_responsiveness.py` (20). Charts module has no pyplot; eight
      charts drawn from four threads at once are all valid PNGs; `/liquidity-trends` and
      `/diminishing-returns` render in a non-main thread (the first fails if the
      `to_thread` is removed). Each of the five autocompletes is checked for a normal
      answer, a slow UEX (empty, under budget) and UEX down (empty), plus `fetch_within`
      re-raising a non-UEX exception.

94. **`/ship-parts-finder` gets a ↻ Refresh button that keeps working after the browser
    closes.** Reported live with a screenshot: after a while, the browser's dropdowns
    answered "didn't respond in time", and a returning player had no idea how to carry on.
    Audit REL-13's `PartsBrowserView` part and UX-7.
    - **Two causes.** The view's `timeout=600` stopped it listening after 10 idle minutes,
      with nothing on the message saying so. Every restart (several a day while deploying)
      also dropped it, since only the saved list's `ShipPartsShoppingView` is persistent.
    - **Options weighed with the user:** expire visibly; a longer timeout; a "Browse
      parts" button on the saved list; making every control restart-proof; or one
      restart-proof Refresh button. The user picked the Refresh button: it covers both
      causes for one special button, leaves the view's tricky paging and stale-load code
      alone, and is the building block if every control is ever made restart-proof later.
    - **How it works.**
      - The ship id, location terminal id and current category ride in the button's
        custom_id (`ship-parts-browse:refresh:<vehicle>:<terminal>:<category>`, dropping
        the category if it would pass Discord's 100 characters).
      - `RefreshBrowserButton`, a `discord.ui.DynamicItem`, is registered once in
        `cog_load` (`bot.add_dynamic_items`) and handles every click, live view or not.
      - `refresh_browser` defers, rebuilds a fresh view via `_build_browser` (now shared
        with the command) and edits the same message.
      - The view comes back on the same category. `restore_category` reloads its parts,
        or asks for the slot again on a multi-slot category. Page, slot and an unlocked
        pick are not kept. If the reload fails, it reopens with no category and a ⚠️ note.
      - Any unexpected error still answers the player: discord.py only logs a dynamic
        item's exceptions, which would leave "thinking..." forever.
    - **Idle expiry is visible.** `on_timeout` greys out everything except Refresh and
      swaps the message's last line to "Closed after 30 minutes idle. Tap ↻ Refresh...".
      The idle timeout went from 10 to 30 minutes (`BROWSER_IDLE_SECONDS`) at the user's
      request; the note's wording is built from that constant.
      A restart never runs `on_timeout`, so every browser message ends with "Buttons not
      responding? Tap ↻ Refresh." Both lines count against `LIST_BUDGET_CHARS`.
    - **A discord.py trap that shaped the design.** In 2.7, `ViewStore.remove_view` pops
      every `DynamicItem` pattern the view contained from the bot-wide registry. Putting
      the real `RefreshBrowserButton` inside the live view would have made the FIRST
      browser to time out or be replaced silently kill Refresh on every message, including
      old ones after a restart. Reproduced against a real `ViewStore`. The live view
      instead carries `_RefreshStub`, a plain button with the same custom_id and
      `is_dispatchable()` returning False, so the view store never tracks it.
    - **Replacing a live view.** `ShipPartsFinder._browsers` maps message id to its live
      view. A refresh stops the old one BEFORE editing: `remove_view` also pops
      `_synced_message_views[message_id]`, so stopping it afterwards would drop the new
      view's registration. `on_timeout` does nothing unless its view is still the one in
      `_browsers`, so a replaced view can't overwrite the new browser.
    - **Not covered:** browser messages posted before this deploy have no Refresh button;
      rerunning the command replaces them. REL-13's other two stuck states (a failed
      command after its defer, and the browse message after an unexpected exception) are
      still open.
    - Tests: `tests/test_ship_parts_refresh.py` (17), plus the 2,000-character check in
      `tests/test_ship_parts_finder.py` now also measures the idle-closed footer. The store
      test fails if the stub is swapped for a real `DynamicItem`, checked directly.

95. **The ship-slot reference refresh asks the wiki only about ships that are due, and no
    longer wipes saved slots on an empty answer.** Audit finding REL-11.
    - **Measured on the Pi on 2026-09-29, read-only.**
      - Every start re-read every ship: about 383 `GET /api/vehicles` wiki requests in
        15 seconds (04:45:20 to 04:45:35), roughly 25 a second.
      - That morning's three deploy restarts made 1,149 of them in 6 hours.
      - 201 ships had saved slots (2,273 rows).
      - Cause: `refresh_reference` was a `tasks.loop(hours=24)`, which runs immediately
        on every start, and nothing recorded when a ship was last read.
    - **A second defect.** `_wiki_ports` returns `[]` for a ship the wiki has no exact
      match for. That's normal for concept ships, but it also happens on a brief name
      mismatch. `replace_ship_parts_reference(id, name, [])` then deleted that ship's
      saved slots.
    - **Fix.**
      - New table `ship_parts_reference_status` (`id_vehicle` primary key,
        `refreshed_at`, `port_count`) records every ship the wiki was asked about. That
        includes ships with no slots, which have no reference rows to date them.
      - The loop now runs hourly (`REFERENCE_CHECK_HOURS`) and asks only about ships not
        refreshed in `REFERENCE_REFRESH_HOURS` (24). A restart costs nothing, and a crawl
        a restart interrupted resumes where it stopped.
      - `WIKI_CRAWL_SPACING_SECONDS` (1.0) between ships.
      - An empty answer keeps the saved slots, with a logged warning. So does a definite
        error: a 404, an identity mismatch, or data that can't be parsed. Both still mark
        the ship refreshed, so a ship the wiki doesn't have is asked about daily, not
        hourly.
      - `WikiUnavailableError` (the wiki didn't answer at all) leaves the ship due. After
        `WIKI_CRAWL_MAX_OUTAGES` (5) in a row, the crawl stops until the next hourly check,
        instead of trying every ship during an outage. One answered ship resets the count.
      - An unexpected failure, such as a locked database, also leaves the ship due.
    - **After deploy.** The status table starts empty, so the first run reads every ship
      once, about 5-8 minutes at one ship a second. That is deliberately not seeded from
      the existing rows, since those carry no timestamp. All ships then come due together
      roughly a day later, and are read at the same spaced pace.
    - **Not changed:** `_ports_for_vehicle` still falls back to a live wiki lookup for a
      ship with no saved rows, and turret gun slots are still read when a ship is opened
      (entry 86).
    - Tests: `tests/test_ship_parts_reference_refresh.py` (12). The "restart asks only
      about due ships", "empty answer keeps saved slots" and spacing tests each fail
      against the old behaviour, checked by reintroducing it.

96. **Ship Parts Finder's fitting-variant lookups go a batch at a time, and an outage there
    is no longer silent.** Audit finding REL-15.
    - **The burst.** `_swap_in_fitting_variants` looks up every wiki item sharing a
      part's shop name, for each part that fails the tag check (entry 86). On a
      tag-restricted slot, such as a PDC slot or a remote turret, that's most of the
      category: up to ~86 lookups. They all went out in one `asyncio.gather`, while every
      other wiki fetch in the cog goes `DETAIL_BATCH_SIZE` (8) at a time.
    - **Found while fixing it: the REL-1 gap, one function over.** `_variants_cached`
      turned any `WikiApiError`, including `WikiUnavailableError`, into "no variants"
      without recording it. During an outage:
      - the part failed the tag check and was dropped, so the slot silently listed fewer
        parts;
      - the browser's ⚠️ "wiki didn't respond" note didn't count it;
      - every browse fired all the lookups again, each with its full retries.
    - **Fix.**
      - Lookups are batched by `DETAIL_BATCH_SIZE` and deduplicated by shop name, since
        several parts can share one.
      - `_variants_cached` handles outages like `_item_detail_cached`: an unanswered
        lookup is recorded and raises `WikiUnavailableError`, and that name is skipped
        for `WIKI_OUTAGE_RETRY_SECONDS`. A definite error (e.g. an identity mismatch) is
        cached like any other answer.
      - The shared bookkeeping moved into `_record_wiki_outage`, used by both lookups.
      - A part whose variant lookup went unanswered is marked `_detail_unanswered`, so
        `PartCandidates.wiki_unavailable`, and the note built from it, counts it. It is
        still left out of the list, since its fit can't be confirmed.
    - Tests: `tests/test_ship_parts_variant_lookups.py` (5): peak concurrency equals the
      batch size across 86 lookups, one lookup per shared name, the outage flag plus its
      5-minute skip and recovery, caching of a definite error, and the end-to-end note
      count. All 5 fail against the old code. The dedupe test needed its fake to yield
      like a real request: with an instant fake, the old code's cache absorbed the
      duplicates by accident.

97. **A partial trending/top-routes refresh no longer replaces a good snapshot silently.**
    Audit finding REL-5.
    - **What happened.** `Trends.refresh_trending` (every 45 minutes) fetches prices, then
      routes, for each tradeable commodity. It skipped any commodity whose fetch failed,
      but still replaced all three caches (`_trending`, `_top_scored_routes`,
      `_top_in_stock_routes`) and stamped them "refreshed" now. A UEX blip mid-refresh
      made `/trending`, `/top-routes`, `/routes-from` and `/route-on-the-way` silently
      incomplete for the next 45 minutes. An empty `/commodities` answer would have wiped
      all three.
    - **Scope correction.** The audit also named `/movers`, but it fetches
      `/commodities_prices_all` live and never reads these caches. The daily digest's
      "Most Actively Traded" does read `_trending` (via `get_trending_snapshot`), so it
      benefits from the keep-previous rule, but it shows no partial note.
    - **Fix.**
      - The loop now records a `RefreshGap(missing, attempted)` per cache
        (`bot/uex/trends.py`). A failed price fetch, or unexpected data, counts against
        all three caches; a failed route fetch only against the two route lists.
      - `should_replace_snapshot` decides whether to use the result. A refresh missing
        more than `REFRESH_MAX_FAILED_SHARE` (10%; a full refresh covers 159 commodities,
        measured on the Pi, so about 16) keeps the previous snapshot while that
        one is more complete and younger than `REFRESH_KEEP_PREVIOUS_MAX_AGE` (2 hours).
      - Past 2 hours, the fresher partial one is used: fresh prices for most commodities
        beat hours-old stock figures for all of them.
      - The first refresh after a start is always used. An empty commodity list
        (`attempted == 0`) counts as a fully failed refresh.
      - A kept snapshot keeps its own older timestamp, so "refreshed" stays true. It's
        logged as a warning.
    - **What players see.** Any partial snapshot in use adds "partial refresh: N of M
      commodities couldn't be fetched" to the `/trending` and route-command footers. The
      route commands' empty results add "Some routes may be missing: the last refresh
      couldn't fetch N of M commodities.", so "nothing found" isn't read as "nothing
      exists". The route footer is set before the field loop, so
      `add_chunked_fields`' size check already includes the note.
    - **`Trends` class attributes.** The gap attributes also exist at class level (a
      `RefreshGap` is immutable). Many tests build `Trends.__new__(Trends)` by hand, and a
      snapshot set without a refresh then counts as complete.
    - Tests: `tests/test_partial_refresh.py` (17):
      - the replace/keep policy, including the 2-hour give-way and the empty list;
      - the note texts;
      - the real `_refresh_trending_once` against a fake UEX, covering a clean refresh,
        a 30% blip keeping the snapshot, a 5% gap recorded, route-only failures, the
        first refresh, an empty list, and the 2-hour give-way;
      - the `/trending` and `/top-routes` footers, and the auto-load empty-result hint.

      Forcing the decision back to always-replace fails the keep-previous tests.

98. **A `/ship-parts-finder` browse can no longer outlast Discord's 15-minute interaction
    window on a hanging wiki.** Audit finding REL-6.
    - **How long it could take.** `WikiApiClient` gives each request a 30s timeout and 3
      attempts with 2s/4s backoff, so about 96s per lookup when the wiki hangs. A detail
      miss makes two lookups in a row (uuid, then name). `_attach_details` runs batches of
      8 one after another. A cold category of 40-86 parts could therefore take 16-35
      minutes. The deferred component interaction's token lasts 15, so the final edit
      failed and the list never appeared.
    - **Fix.**
      - `candidates_for_port` takes `time_budget`, defaulting to `LOAD_TIME_BUDGET_SECONDS`
        (45). Both callers are interactive: the category/slot load and the ↻ Refresh
        rebuild. `None` means no limit.
      - The three batched steps (`_attach_distances`, `_attach_details`,
        `_swap_in_fitting_variants`) run each batch through a new `_gather_until`, which
        takes zero-argument callables, so a batch reached after the deadline is never
        started at all.
      - Within the deadline, `_gather_until` uses `bot/autocomplete.py`'s `gather_within`:
        a lookup still running when time is up returns `TimeoutError` but is not
        cancelled. It finishes in the background and fills `_detail_cache`, so the next
        browse is fast.
      - `gather_within`'s docs and log line are now generic.
    - **What the player gets.** A timed-out detail or variant lookup counts as
      `_detail_unanswered`, like an outage, so the existing ⚠️ note counts it. It is not
      recorded in `_wiki_outages`, since it may still succeed.
      - The part is still listed from UEX's own data, as before for any unanswered part.
        The note now says "...so they may be missing or listed without their stats", which
        describes both outcomes.
      - A distance lookup cut off by the deadline shows as unknown.
    - **Why 45 seconds.** A healthy cold load measured 0.2-4.7s (entry 85). 45s bounds the
      hanging-wiki case far inside the 15-minute token, and short enough that a player isn't
      left waiting minutes.
    - Tests: `tests/test_ship_parts_load_deadline.py` (7):
      - partial results within the budget, and the cache filled by the cut-off lookups;
      - no batch starting after the deadline;
      - slow distances coming back unknown;
      - no budget waiting for everything, and a normal load being unaffected;
      - the interactive default, and that the browser doesn't opt out.

      Making `_gather_until` ignore the deadline fails the four time-bound tests.

99. **Price and stock alerts only accept real commodities, respond before saving, and a
    restock check sends one message.** Audit findings UX-5 and UX-1, and REL-8 for these two
    commands.
    - **UX-5.** `/alert-add` and `/stock-alert-add` saved whatever commodity text was typed.
      The pollers ask UEX for that exact name, so a typo got no rows back, and the alert
      silently never fired.
      - New `resolve_tradeable_commodity` (`bot/uex/trading.py`) uses the same rule as
        `resolve_ship`: an exact case-insensitive match first, else a unique substring
        match, scoped to tradeable commodities (the ones `commodity_name_autocomplete`
        offers). The canonical name is saved, which also normalizes case for the pollers'
        grouping.
      - An unresolved name is refused by `unknown_commodity_message`, with up to three
        `suggest_commodity_names`: the ambiguous substring matches, else `difflib`'s
        nearest spellings.
      - If UEX's commodity list can't load, the alert isn't saved and the player is told to
        try again.
      - Checked read-only on the Pi first: no live alert had an unmatchable name (0 active
        price alerts, 2 stock alerts, both valid), so no cleanup was needed.
    - **REL-8 (these two commands).** Both wrote to the DB before responding. A slow DB or
      UEX lookup could pass Discord's 3-second window, and a retrying player got a
      duplicate. Both now defer first. `/stock-alert-add` defers at the reply's own
      visibility, so a personal alert's error replies stay private too. The rest of REL-8's
      list is still open.
    - **UX-1.** `detect_restocks` treats every terminal an alert has never seen as a
      restock, deliberately, so a new watch reports stock right away. But each one was its
      own ping, and on a first check that meant every stocked terminal: a flood for a
      common commodity.
      - New `format_restock_message` (`bot/uex/stock_alerts.py`) makes one message per
        alert per check: cheapest first, up to `RESTOCK_MESSAGE_MAX_TERMINALS` (10) lines,
        then "…and N more".
      - Per-line cargo fit shows only when a ship is known; otherwise the "set
        /set-default-ship" hint appears once.
      - A single restock keeps the old wording.
      - Delivery tracking is per message now: if it isn't settled, none of that check's
        terminals are recorded, so all are retried together.
    - Tests: `tests/test_alert_add_and_restock.py` (15):
      - the resolver and its suggestions;
      - both commands' defer-then-look-up-then-save order, the canonical name, typo
        refusal, the UEX-down refusal, and private replies for personal alerts;
      - the combined message: order, "and N more", fit per line vs. hint once, and under
        1,900 chars with 40 long names;
      - the poller sending one message for five terminals, with none recorded when it
        fails.

      All 7 command/poller tests fail against the old cogs.

100. **Every command that writes to the DB now responds first.** Audit finding REL-8, the
     rest of it (entry 99 covered `/alert-add` and `/stock-alert-add`).
     - **The risk.** A write can wait on a lock for up to the 30s `busy_timeout`, far past
       Discord's 3-second window to respond. The player sees "did not respond" and runs
       the command again. That creates a duplicate row (trade log, Marketplace alert), and
       for `/inventory-remove` it removes the quantity twice.
     - **Found by sweeping, not just the audit's list.** An AST scan of every slash command
       and UI callback in `bot/cogs/`, checking whether its first `await` is a response,
       found the audit's eight plus five more writes:
       - the audit's eight: `/trade-log-add`, `/marketplace-alert-add`,
         `/inventory-set-minimum`, `/inventory-remove`, `/inventory-confirm-sale`, the
         link-account modal, `/set-scanner-channel` and `/set-digest-channel`;
       - the five more: `/unlink-uex-account`, `/digest-disable`, the "off" path of
         `/negotiation-alerts`, `/clear-default-ship` and `/clear-trading-preferences`.

       Reads before a reply were left alone: with WAL on, a read never waits on a writer.
       The UI callbacks' first awaits are in-memory claims or owner checks.
     - **Fix.** Each of the 13 now defers ephemerally as its first statement and replies
       through `interaction.followup.send`.
       - The modal uses `defer(ephemeral=True, thinking=True)`: for a modal submit,
         discord.py only makes a private "thinking" reply with `thinking=True`.
       - `/negotiation-alerts` already deferred on its "on" path; that later defer was
         removed, since a second one raises `InteractionResponded`.
     - Tests: `tests/test_defer_before_db_writes.py` (13) runs each handler against a DB
       fake that records whether the defer had already happened when it was first
       touched. A direct `response.send_message` fails the test. All 13 fail against the
       old cogs. Three existing tests that read the reply from `response.send_message`
       now read the followup.

101. **Listing ids where players need them, and plain-text lists that always send.** Audit
     findings UX-4, UX-13, MSG-9 and MSG-10.
     - **UX-4.** `/marketplace-listing` and `/marketplace-delete-listing` take a listing id,
       and their option descriptions say it's shown in `/marketplace-search` - it wasn't.
       - `/my-favorites` printed the favourite row's own `id`, and `/my-negotiations` the
         negotiation's. No command accepts either, and negotiation-alert DMs don't show
         the negotiation id.
       - All three now show the listing's id: search as "· listing #N" on each result plus a
         footer pointer, and the two lists as "Listing #N — ...".
     - **UX-13.** A sweep for plain-text `"\n".join(lines)` sends found four with no length
       guard: `/my-favorites`, `/my-negotiations`, `/trade-log` and `/uex-trades`. Over
       Discord's 2,000 characters a send is refused outright, so the command failed.
       `/trade-log`'s `limit` was also unbounded.
       - New `fit_lines` (`bot/delivery.py`, beside `fit_message`) keeps whole lines, counts
         the rest as "…and N more.", and always keeps a footer line.
       - All four use it now, and `/trade-log`'s `limit` is `Range[int, 1, 50]`.
       - The other joined-list sends already guard themselves: `/alert-list` truncates,
         the blueprint list slices to 1,900, and `/command-usage` pages.
     - **MSG-9.** `/uex-trades` printed UEX's `date_added` unix timestamp raw. It's now a
       Discord `<t:N:f>` timestamp, shown in each viewer's own time zone.
     - **MSG-10.** `/uex-trades` told the player their key "may be invalid or expired" for
       any UEX failure, an outage included. It now uses `describe_uex_api_error`, which
       only suggests re-linking for a `UexAuthError`. That was the only such message in
       the account and trade cogs.
     - Tests: `tests/test_listing_ids.py` (3) and `tests/test_long_lists.py` (8). All 8
       command tests fail against the old cogs; only the 3 pure `fit_lines` tests pass
       there.

102. **Every failed command, button and form now answers; one private thread per player; a
     safe `Retry-After`.** Audit findings REL-13 (the rest of it), REL-16 and REL-17.
     - **REL-13.** There was no command-tree or view error handler anywhere, and discord.py's
       defaults only log. A command that raised after deferring stayed on "thinking..."
       forever, and a failing button or form showed Discord's "interaction failed" with
       nothing saying what to do next.
       - New in `bot/discord_ui.py`: `tell_player_it_failed`, `on_app_command_error`
         (registered in `UexBot.__init__` with `tree.error`), and `BotView`/`BotModal` base
         classes whose `on_error` answers. All 25 views and 7 modals now use them, and a test
         walks every subclass so a new one can't be left on the plain base.
       - A missing permission now names the permission and the command ("You need the Manage
         Server permission to use `/set-digest-channel`."). Digest's own
         `cog_app_command_error` is gone: discord.py calls the tree handler after any cog
         handler, so both would have replied. A test checks no cog adds one back.
       - Not covered, on purpose: autocomplete errors never reach the tree handler
         (discord.py swallows them; the autocompletes already time-limit themselves), and
         dynamic items aren't views - Ship Parts Finder's ↻ Refresh, the only one, already
         catches its own failures.
       - Ship Parts Finder: a failed part load, whatever the exception, now keeps the browser,
         clears the old parts from the message and says "Pick it again to retry". Before, a
         non-UEX, non-wiki failure left the old parts on screen after the view had dropped
         them, and a UEX or wiki failure replaced the whole browser with a bare error line.
         Failing to post the browser in the player's thread now says so too.
     - **REL-16.** Ship Parts Finder's and the blueprint planner's thread services take a
       per-(player, server) `asyncio.Lock` around get-or-create, so two quick calls can't each
       create a private thread and orphan one.
     - **REL-17.**
       - `retry_after_seconds` (`bot/uex/client.py`) reads `Retry-After` as seconds or an HTTP
         date (a past date means now), falls back to `2**attempt` for anything else, and caps
         at 60 s, UEX's per-minute window. `float()` raised `ValueError` on a date, which none
         of the UEX-only excepts catch.
       - The 25-option slot menu: measured on the Pi's saved slots for all 201 ships, the most
         in one category is 12 (the Fury MX's missile racks), and turret gun slots add only a
         few (the Corsair has 8 gun slots). It can't be hit today, so rather than paging the
         menu, the browser now says so if a category ever passes 25.
     - Tests: `tests/test_failed_interactions.py` (26). Each fix was undone one at a time, and
       its test failed every time.

103. **Expired buttons and menus grey out.** Audit finding UX-7. A view's controls stop
     working when it times out, but they looked as usable as before, and a click just showed
     Discord's "This interaction failed". Only the scanner's Turn off button and the Ship
     Parts Finder browser greyed out. The two marketplace confirmations and the alert
     remover disabled their buttons in memory but never edited the message, so they still
     looked live.
     - `BotView` (`bot/discord_ui.py`) now greys out every control on its message when it
       times out (`on_timeout` -> `grey_out`). Editing that message needs something that still
       reaches it, so it tries, in order:
       1. the freshest click whose answer updated the message (`message_update` or
          `deferred_message_update`) - a click answered with a new reply or "thinking..." has
          a different message as its reply, so it's skipped;
       2. `origin`, the interaction that sent the view with `response.send_message` or
          `edit_message`;
       3. `message`, the sent message (`followup.send(..., wait=True)` - without `wait`,
          discord.py returns nothing);
       4. for a public message only, a plain channel edit of the same message.
     - The first three use interaction tokens, which last 15 minutes and are the only way to
       edit an ephemeral message. Clicks are remembered in `BotView.interaction_check`, so a
       subclass that overrides it calls `super()` first; the six that do were updated.
     - Every timed view's send site now sets `origin` or `message` (15 sites, including all
       four route commands' Track buttons). The blueprint Configure crafting menu (ephemeral)
       drops from 15 to 10 idle minutes, so its token still works when it times out.
     - A view that hands its message to another view must `stop()` first, or its timeout
       would put its greyed-out buttons back over the new ones. `SetMinimumPricesView` was the
       one case: it turns into the authorize screen, or clears its buttons.
     - The scanner's own `on_timeout` is gone (the base class does the same), and the
       marketplace confirmations' timeouts now call `super()`. The Ship Parts Finder browser
       keeps its own, which adds a Refresh note.
     - Not verified live: that the channel-edit fallback can edit a public message sent as an
       interaction followup once its token has expired. The Track buttons on route results
       (public, 15 minutes) depend on it. If it can't, those buttons simply stay as they were
       before this change.
     - Tests: `tests/test_expired_views.py` (11), with `tests/bot_views.py` listing every
       BotView subclass. Each change was undone one at a time (12 in all), and its test
       failed every time.

104. **The saved risk tolerance now filters routes.** Audit finding UX-9. It was stored and
     shown but did nothing, labelled "(not yet enforced)" everywhere (entry 52's deliberate
     "store now, filter later"). On the Pi, 5 players had it set to High and 1 to Medium -
     that one expected illegal goods to be left out, and they weren't.
     - What each level leaves out is what its choice has always said:
       - Low: illegal, explosive, volatile (quantum or over time) and buggy goods, i.e.
         every flag in `RISK_FLAG_KEYS`.
       - Medium: illegal and buggy goods.
       - High, or none set: nothing.
     - On the Pi's data, all 205 commodities have their flags collected; of the 125 traded,
       Low leaves out 12 and Medium 11 (18 illegal, 2 explosive, 3 volatile, 0 buggy).
     - New in `bot/uex/commodity_risk.py`: `RISK_TOLERANCE_EXCLUDES`, `RISK_TOLERANCE_SKIPS`,
       `outside_risk_tolerance` and `within_risk_tolerance` (market rows carry their own
       commodity's flags from `get_mixed_route_market_rows`' join). A commodity with no
       collected flags is kept: routes already warn its risk is unknown.
     - Where it applies, always from the saved preference (there's no per-command option):
       - `/top-routes`, `/routes-from`, `/route-on-the-way` (`_send_ranked_routes`): after
         the system filter, on the full pool, before ranking and truncation.
       - `/mixed-routes`, `/multi-stop-route`, `/route-from-multi`,
         `/diminishing-returns`: the whole market pool, before any search.
       - Every "Hedge:" suggestion, since a hedge is a different commodity: `/best-route`
         (both branches), the ranked lists, and a tracking thread's buy-side shortfall
         hedge (which reads the thread owner's current preference). A sell-side reroute
         keeps the same commodity, so it isn't filtered.
     - `/best-route` names its commodity, so it's never filtered out. When that commodity is
       outside the tolerance, the embed says so under its risk warning.
     - An empty result says the tolerance is why (`risk_tolerance_hint`), with its own
       wording: `saved_filters_hint` says "set that option on this command", and risk
       tolerance has no such option.
     - Not changed: `/intelligence-brief` reads no saved preferences at all (only the
       default ship), so it doesn't apply this one either.
     - Tests: `tests/test_risk_tolerance.py` (26). Each change was undone one at a time (13 in
       all, including each of the four mixed-cargo pools separately), and its test failed
       every time.
     - Superseded by entry 114: the setting and all of this filtering were removed the same
       day. The ⚠️ cargo-risk labels stay.

105. **One delivery choice for all three alert types, and each says how often it fires.** Audit
     finding UX-12, decided with the user on 2026-09-30.
     - Before: price alerts (`/alert-add`) only posted in the channel they were set in;
       marketplace alerts only DMed; restock alerts had a `scope` option defaulting to the
       channel. On the Pi: 0 active price alerts, 2 restock alerts (both in-channel), 2
       marketplace alerts.
     - All three add commands now share one `delivery` option (`bot/delivery.py`:
       `DELIVERY_CHOICES`): "DM me (default)" or "Post in this channel and ping me". It's
       stored in each table's `scope` column ('personal' / 'global'), which restock alerts
       already had. Restock's own `scope` option is renamed to `delivery` to match.
     - `price_alerts` and `marketplace_alerts` gain `scope` (plus `guild_id`/`channel_id` on
       marketplace alerts). The column defaults keep existing alerts where they were: old
       price alerts are 'global', old marketplace alerts 'personal'. Restock alerts were
       already stored with their scope.
     - `send_alert` delivers any alert: a channel post with a ping (falling back to a DM), or
       a DM starting "Your ...". Each alert's message now starts with its own name ("price
       alert #3 ..."), so both forms read naturally.
     - A DM alert's add replies are private; a channel alert's are public, as restock's
       already were. Every reply passes `ephemeral=` itself: only the first followup after an
       ephemeral defer inherits it.
     - How often each fires is unchanged - the user agreed each fits its event: a price
       crossing a target fires once (repeating would ping every poll while the price stays
       there), while restocks and new listings are separate events. It's now said
       everywhere: each add confirmation, each `/alert-list` section heading, and next to
       every alert where it arrives (DM or the channel).
     - Tests: `tests/test_alert_delivery_choice.py` (11). Each change was undone one at a time
       (9 in all), and its test failed every time. Three existing tests were updated for the
       new default and wording.

106. **Inventory commands offer a list instead of a raw number; linking checks the key.** Audit
     findings UX-10 and UX-11.
     - **UX-10.** Six inventory commands took a number the player had to copy out of
       /inventory or an old DM first. Each now autocompletes (`bot/cogs/personal_inventory.py`):
       - `/inventory-set-minimum`, `/inventory-remove`, `/inventory-post-now`: the player's
         own stacks (`inventory_stack_autocomplete`), e.g. "#12 Laranite · q650 · ×32 (8
         listed) · Area18" - enough to tell two stacks of one item apart.
       - `/inventory-confirm-sale`: only jobs waiting on a sale confirmation;
         `/inventory-cancel-post`: scheduled, listed or unconfirmed jobs;
         `/inventory-resolve-floor`: only listed jobs paused at their floor (`auto_relist`
         off) - `_job_autocomplete` with one filter per command.
       - Typing a number still works, and matches the stack or job number itself, not a
         quantity like the 32 in "×32".
     - **UX-11.**
       - `/link-uex-account` saved any key unchecked, so a wrong one "linked" and only failed
         later, in whichever command used it first. The form now asks UEX first
         (`UexClient.get_user_profile`, GET `/user` with the player's key): a key UEX rejects
         (`UexAuthError`) isn't saved; an accepted one is confirmed with the UEX username it
         belongs to. If UEX is down, the key is saved with a note that it wasn't checked -
         an outage isn't the key's fault, and MSG-10 (entry 101) already says so plainly if
         it's later rejected.
       - Linking also puts a player on `/leaderboard`, which shows their verified sell
         revenue to anyone in the server, and nothing said so. The link confirmation and
         `/uex-account-status` now do (`LEADERBOARD_NOTE`), with how to come off it.
     - Tests: `tests/test_inventory_pickers_and_key_check.py` (15). Each change was undone
       one at a time (11 in all), and its test failed every time.

107. **Route commands answer in one message, a page per route.** Audit finding UX-6.
     - Seven route commands (`/top-routes`, `/routes-from`, `/route-on-the-way`, `/best-route`,
       `/mixed-routes`, `/multi-stop-route`, `/route-from-multi`) posted an intro and then a
       public message per route, up to 11 for one `/top-routes`, with the Track buttons on
       the last. Each now sends one message (`send_route_pages` in `bot/route_pages.py`):
       the intro as text above one route's embed, ◀ ▶ to page, and **Track this route** for
       the route showing. `/best-route`'s collected-data branch already sent one embed and
       is unchanged.
     - Two options were weighed with the user: a saved "only me" setting that made results
       private, and this. They chose this because it "lets other people see what the bot
       does while also cutting down on clutter".
     - Only whoever ran the command can page, since the routes were worked out for their
       ship, budget and saved settings. Anyone else gets a private note to run it
       themselves. Anyone can still track the route showing, and now every route can be
       tracked, not just the first five (`RouteTrackingView` and `MAX_TRACKABLE_ROUTES` are
       gone).
     - The message shows one route's embed at a time, never all of them. Several embeds in
       one message share Discord's combined 6,000-character limit, which left
       `/multi-stop-route` stuck on "thinking..." before (entry 36).
     - A route too long for an embed becomes plain-text pages marked "part 1 of 2"
       (`text_pages`), so no line is dropped. If Discord refuses a page's embed anyway, on
       the first send or a page turn, that page is shown as its text.
     - The buttons still close after 15 idle minutes. The message then greys them out and
       says so (`BotView.grey_out` now takes message fields, for the note). A single route
       that can't be tracked is sent with no buttons at all.
     - Tests: `tests/test_route_pages.py` (9). `tests/route_results.py` reads the new message
       back for the ten command test files updated to it. Each change was undone one at a
       time (13 in all), and its test failed every time.

108. **Saved preferences: the right commands named, every footer disclosing them.** Audit
     findings MSG-5, MSG-6 and MSG-8, plus the last case of UX-14.
     - **MSG-6.** The `/set-trading-preferences` option descriptions and
       `/my-trading-preferences` named the wrong commands. Budget said four commands (seven
       read it), space-only and capital-ship access said two (five), and auto-load-only and
       system said "all 4 route commands" (eight or nine).
       - The truth is now one table, `PREFERENCE_READERS` in `bot/uex/trading_preferences.py`.
         The descriptions are worded from it by `preference_scope`, e.g. "every route
         command except /route-on-the-way".
       - `tests/test_preference_scope.py` reads each route command's code (its callback plus
         the cog methods it calls) and checks every `prefs["..."]` read against the table,
         so neither can drift again.
     - **MSG-6, second half.** `/intelligence-brief` read no saved preferences at all. Its
       personalized routes now apply the saved budget, space-only, capital-ship access,
       auto-load-only, system and risk tolerance. Its own budget and space-only options
       still win (space-only now defaults to unset, not off, so a saved one can apply). An
       empty result names the saved filters, pointing to `/set-trading-preferences`
       (`saved_filters_hint(..., can_override=False)`, since the brief has no options for
       most of them).
     - **MSG-8.** `/mixed-routes`, `/multi-stop-route` and `/route-from-multi` never said a
       saved auto-load, system or risk filter shaped their results; the others did.
       - Every route command's footer now has the same line from
         `describe_active_preferences`, now "Filters: ..." rather than "Active
         preferences: ...", since a filter set on the command itself isn't a preference.
       - Filters that came from saved preferences are marked "(saved)", e.g. "Filters:
         auto-load-only (saved), system: Stanton (saved), risk tolerance: low (saved)".
         Capital-ship access and risk tolerance have no per-command option, so they're
         always saved. (Risk tolerance has since been removed, from the footer and
         `/intelligence-brief` too: entry 114.)
       - The mixed-cargo commands share `_filters_note` in `bot/cogs/prices.py`. Their
         "surface terminals excluded" fragment is gone, since the Filters line says
         space-only. "Capital access confirmed at ..." stays: it's a fact about the routes,
         and a ship can need it without the preference. `/diminishing-returns` now shows it
         too.
     - **MSG-5.** `/my-trading-preferences` said the default ship "couldn't be matched ...
       maybe renamed" when UEX's ship list simply didn't load. An outage now says so.
       UX-14's other cases were fixed with MSG-4 (entry 91).
     - Tests: `tests/test_preference_scope.py` (5), and the `/top-routes` footer test now
       checks the "(saved)" marks. Each change was undone one at a time (14 in all), and its
       test failed every time.

109. **Four labels made true: "nearby", "live", lock-in prices, and the README.** Audit
     findings MSG-11 to MSG-14; the user chose each fix's direction.
     - **MSG-11, the sell-shortfall reroute's "nearby" (PATCH_NOTES 2.8).** It suggested the
       best-paying buyer anywhere, within the tracked route's own filters only.
       - It now only suggests a buyer in the current terminal's star system, within
         `MAX_REROUTE_DISTANCE_GM` (25) by UEX's `/terminals_distances`, and says how far
         ("(12 Gm away)"). A buyer UEX has no distance for isn't claimed as nearby.
       - 25 Gm was measured live on 2026-09-30, from three terminals to the 72 that buy
         Processed Food. Terminals around one planet sit 3-6 Gm apart, the neighbouring
         planet's stations 14-24 Gm, and the far side of Stanton 28-78 Gm. So 25 Gm reaches
         the next planet over and no further.
       - Same system is required because UEX's distance is a straight line that ignores
         jump points: Levski (Nyx) reads as 56 Gm from ARC-L3 (Stanton).
       - `reroute_buyer_ids` (`bot/uex/backup_routes.py`) lists the same-system buyers,
         best-paying first. Only the first `MAX_REROUTE_DISTANCE_LOOKUPS` (24) get a
         distance lookup, one live call each. `find_backup_routes` takes `destination_ids`
         to search only those in reach.
       - The batched distance lookup is now `fetch_terminal_distances` in
         `bot/uex/client.py`, shared with `/ingame-item-finder`. Ship Parts Finder keeps its
         own copy, which has a load deadline.
     - **MSG-12, `/refinery-advisor`.** Its footer said sell prices were "live from UEX"
       (cached 30 min) and yields were "collected periodically".
       - It now says "Refinery yield bonuses updated every 24h · sell prices updated every
         30 min". Both are read from the real settings: `REFERENCE_SNAPSHOT_HOURS`, and the
         new `cache_interval_text`, which reads the client's own cache table.
       - Failures used to read as missing data. Now a failed sell-price lookup says "UEX
         didn't answer" instead of "No current sell price data". A failed methods lookup
         shows a note instead of dropping the section, and a failed star-system lookup says
         the ranking is by yield bonus alone.
     - **MSG-13, the ship-parts list.** Prices were saved at lock-in and "Refresh list" only
       redrew them. Every redraw now re-prices each part from the same cached
       `/items_prices_all` rows the browser uses (one call, cached 12h). Each line shows the
       cheapest shop and price right now, "(was X aUEC at lock-in)" if it moved, or "no shop
       sells it right now". If UEX doesn't answer, the list shows lock-in prices, labelled
       as such. `list_price_text` in `bot/uex/ship_part_display.py` words it. The saved
       lock-in price is never overwritten, so the "was" stays meaningful.
     - **MSG-14, README.**
       - It said no privileged intents were needed, while `bot/main.py` asked for Message
         Content. Nothing reads other people's messages (the one `thread.history` call only
         reads the bot's own embeds, which a bot always sees), so the intent was removed.
         That's also least privilege, and removes a way startup could fail on a fresh
         bot.
       - The invite permissions now include Attach Files and the three thread permissions
         that route tracking and the shopping lists need.
       - The ideas list dropped two things since built (Marketplace search,
         `/refinery-advisor`) and notes fuel prices are already collected.
       - The project layout said `/help`; the command is `/intro`. The layout now lists
         every cog and its commands, and a test fails if a command is added or removed
         without updating it.
     - Tests: `tests/test_honest_labels.py` (12). The five existing reroute tests got star
       systems and a UEX distance fake. Each change was undone one at a time (15 in all),
       and its test failed every time.

110. **Three route commands folded into their parents (70 commands to 67).** Audit finding
     UX-8: nine commands suggested routes, a lot to choose from for a new player.
     - Six of them were three searches, each with a location-pinned twin. The twins are now
       options on their parent. Nothing was lost: each twin filtered the same results.
       - `/routes-from location:` became `/top-routes origin:`.
       - `/route-on-the-way origin: destination:` became `/top-routes origin: destination:`.
         With both ends set, the system filter is skipped, as before, since nothing is left
         for it to restrict.
       - `/route-from-multi location:` became `/multi-stop-route origin:`. Diffing the two
         callbacks showed the location lookup and `start_terminal_id` were the only
         differences.
       - The option names match what `/mixed-routes` already used (`origin`,
         `destination`). `/top-routes destination:` on its own, "routes ending here", is
         new, since it cost nothing.
     - Command usage on the Pi (tracked since 2026-09-22): `/multi-stop-route` 16,
       `/top-routes` 4, `/route-from-multi` 2, `/best-route` 1, the rest 0.
     - Options weighed with the user:
       - One `/routes` command with a "kind" choice was rejected: Discord shows every
         option at once, so `strict`, `max-legs` and `space-only` would all appear
         together.
       - Only tidying `/intro` was the other alternative.
       - `/diminishing-returns` stays as it is, at the user's choice.
     - `/top-routes` now defers before any work, and its "still gathering" reply is a
       followup. Before, it read preferences before deferring.
     - `/command-usage` already lists commands no longer in the tree under "Retired", so
       the three keep their history.
     - `ROUTE_COMMANDS`/`PREFERENCE_READERS` (entry 108) now list six commands, so the saved
       system reaches "every route command", and space-only "every route command except
       /best-route and /top-routes".
     - Tests: the three twins' tests now call `/top-routes` or `/multi-stop-route` with the
       same options, and `tests/test_route_folds.py` (3) covers what's new. The README layout
       test from entry 109 caught the stale layout lines. Each change was undone one at a time
       (8 in all), and its test failed every time.

111. **P3 wording: units, ROI, "just now", the Sellability Rating, shop names, errors, the
     /price footer, admin visibility.** Audit findings MSG-15 to MSG-20, UX-17, UX-18.
     - **MSG-15.** Two route lines printed distances as "GM"; everything else says "Gm"
       (gigametres). Now all say Gm.
     - **MSG-16.** Checked live against `/commodities_routes` on 2026-09-30: UEX's
       `price_margin` is profit ÷ sell price, and `price_roi` is profit ÷ buy price.
       - `/best-route`'s main branch shows both, correctly labelled.
       - Its fallback branch printed an unlabelled "(Z%)" from a property called
         `margin_pct` that computed profit ÷ buy price, i.e. ROI. Renamed `roi_pct`
         (`bot/uex/trading.py`), and the line now says "(ROI Z%)".
     - **MSG-17.** The digest's data-freshness line said "just now ago".
     - **MSG-18.** Players see the "Sellability Rating" everywhere: `/intro`, the digest,
       the rating lines themselves. But `/liquidity-rank`'s and `/liquidity-trends`'
       titles and messages said "Liquidity", and so did the digest's freshness label.
       Those now say Sellability Rating. The command names stay, to avoid renaming
       commands people know.
     - **MSG-19.** The three shop commands (`/ingame-item-finder`, `/where-to-buy-ship`,
       `/ship-parts-finder`) each formatted "Place (Vendor)" themselves. Only the parts
       finder wrote "Ship Weapons at Pyro Gateway (Stanton)" instead of stacking two
       brackets. One helper now does it for all three: `place_and_vendor_text` in
       `bot/uex/item_finder.py`.
     - **MSG-20.** Ship Parts Finder's slot lookup failure showed the raw exception text.
       It now says the wiki didn't answer (`WikiUnavailableError`), or that the wiki
       doesn't list usable slots for that ship. PR #83 had already fixed the category-load
       message.
     - **UX-17.** `/set-digest-channel`, `/digest-disable` and `/command-usage` now carry
       `default_permissions(manage_guild=True)`, so Discord hides them from members
       without Manage Server. The existing permission and owner checks still run.
       `/digest-now` stays open to everyone, at the user's choice.
     - **UX-18.** `/price`'s footer explained every marker on every reply. It now builds
       the lines first and explains only what's shown ("est. buying", "holds ~N SCU
       already", sell-side status labels). It's still set before the fields, so the
       6,000-character budget counts it, and it says "updated every 30 min" (entry 109).
     - **UX-19.** Its README half (`/help`) was fixed in entry 109. `/intro` stays public,
       at the user's choice.
     - Tests: `tests/test_p3_wording.py` (6), a ROI assertion on the `/best-route` fallback
       test, and updated `/price` footer tests. Each change was undone one at a time (13 in
       all), and its test failed every time.

112. **The default ship is set in one place, and no message names a missing command.**
     Audit findings UX-15 and MSG-21.
     - **UX-15.** The default ship could be set two ways: `/set-default-ship` and
       `/set-trading-preferences ship:`, both writing `user_trading_preferences.ship_name`.
       `/set-default-ship`'s description named only `/best-route`, though every route
       command and stock alerts read the ship. The user chose to fold the two ship commands
       into preferences (67 -> 65 commands, 26 -> 25 cogs):
       - `bot/cogs/ships.py` is no longer a cog. It keeps `ship_name_autocomplete`, which
         every command with a `ship` option imports.
       - The `ship` autocomplete on `/set-trading-preferences` now offers "No default ship
         (clear it)" first (value `none`, like the system option's "Any"). That clears only
         the ship and never asks UEX. Setting a ship confirms its cargo capacity, as
         `/set-default-ship` did.
       - Every hint that said "set a default ship with /set-default-ship" now names
         `/set-trading-preferences` (route commands, `/intelligence-brief`, stock alerts,
         the shared helpers in `bot/uex/route_presentation.py` and `bot/uex/stock_alerts.py`).
       - The `set_default_ship`/`clear_default_ship` DB methods stay; tests and the
         migration docstring use them.
     - **MSG-21.** Descriptions and dev docs had drifted. `tests/test_ship_setting_fold.py`
       now parses every module under `bot/` and fails if any string the bot can send (not
       docstrings, not the two API clients' endpoint paths) names a `/command` that
       doesn't exist. Its first run found a stale `/set-default-ship` in the SQL comments
       inside `SCHEMA`.
       - `/set-trading-preferences` and `/my-trading-preferences` now say they cover the
         default ship and budget, not just route filters. `/intro`'s "Ship & Cargo"
         category, which said "Save a ship once" but held only the two ship-shopping
         commands, is now "Ships".
       - CLAUDE.local.md said 18 cogs and 31 tables; there are 25 and 47. Its cog list
         now covers route tracking, blueprints, the refinery and mining lookups and the
         three shop finders, and its table list is regrouped to cover every table in
         `SCHEMA`. It also listed `bot/uex/price_outliers.py` as if it were here; that
         module exists only in aiv2 so far (it's on the aiv2 -> production list in
         AI_BOT_HANDOFF.md).
     - Tests: `tests/test_ship_setting_fold.py` (5), plus updated hint assertions. Each
       change was undone one at a time (6 in all), and its test failed every time.

113. **A wrong trade-log entry can be removed, and a batch takes a custom price per stack.**
     Audit findings UX-16 and UX-20.
     - **UX-16.** `/trade-log-add` had no autocomplete and nothing could fix a mistyped
       entry.
       - `commodity` and `terminal` now autocomplete, using `/price`'s and the route
         commands' own autocompletes.
       - `/trade-log` now has a "Select a trade to remove" menu under its list, the
         shared `AlertRemovePickerView` (as `/alert-remove`). Picking one deletes it
         (`Database.delete_trade_log_entry`, keyed on user id as well as entry id) and
         redraws the list without it. There's no separate edit: remove, then log it again,
         as the user chose.
     - **REL-8, one more.** That menu's select callback wrote to the DB before answering
       Discord. Entry 100's sweep had treated UI callbacks as in-memory, but this one's
       first await is `remove_callback`'s delete. It now defers first and edits the
       message with `edit_original_response`, which also covers `/alert-remove`.
     - **UX-20.** Picking "Enter a custom price..." on an `/inventory-sell` batch of more
       than one stack refused and said to re-run the command with a single stack; an
       absolute price doesn't carry across different items. It now opens
       `StackPricesModal`, one input per stack labelled with the stack's id and name,
       five per form (Discord's limit).
       - A form saves only if every price in it is a whole number at or above that
         stack's minimum. Otherwise the message lists what's wrong and nothing from that
         form is kept.
       - A button under the preview opens the next five ("Set prices for stacks 6-7 of
         7"), or reopens the prices, prefilled, to change one ("Change custom prices").
         Before, a changed price meant starting over.
       - Authorize refuses a custom batch until every stack has a price, and shows the
         button. Picking another strategy drops the custom prices.
       - The per-stack prices go into each job's existing `custom_price` column; the DB
         already checked each against its stack's minimum. `CustomPriceModal` is now
         only `/inventory-post-now`'s.
     - Tests: `tests/test_trade_log_and_stack_prices.py` (7), plus two inventory tests
       moved to the per-stack prices. Each change was undone one at a time (12 in all),
       and its test failed every time.

114. **The saved risk tolerance is removed; the ⚠️ cargo-risk labels stay.** Decided by the
     user on 2026-09-30, after research into what entry 104's filter actually did. Supersedes
     entry 104.
     - What the research found:
       - Only UEX's illegal flag ever changed a result. UEX flags 18 commodities illegal (11
         traded at terminals), 2 explosive, 1 volatile in quantum travel, 2 unstable over
         time and 0 buggy, and none of the non-illegal flagged ones can form a route:
         Detatrine has no buyer, and raw Quantainium, Diluthermex and Zeta-Prolanide have no
         terminal rows. So Low and Medium behaved identically.
       - What players haul is clean. On the Pi, 1 of 169 tracked buy legs was a flagged
         commodity (Human Food Bars); Laranite, Gold, refined Quantainium, Agricium,
         Taranite and Bexalite are all unflagged.
       - `/mixed-routes` and `/multi-stop-route` almost never suggest flagged cargo (0-1 of
         the top 5; filtering cost under 1% of profit), because black-market terminals
         rarely report demand. `/top-routes` is where it showed: once a ship is set, 1-3 of
         the top 10 are illegal goods (Osoian Hides, Neon, E'tam), often #1, and filtering
         cost 8-25% of top-10 profit.
       - Usage on the Pi: 11 players have saved preferences. Risk tolerance was unset for
         5, High (the same as off) for 5, Medium for 1 and Low for none.
       - The illegal flag is coarse: Neon and Human Food Bars are only restricted in some
         jurisdictions, yet carry the same flag as WiDoW.
     - So a three-level setting almost nobody used, whose two filtering levels behaved the
       same, wasn't worth its surface. The labels already tell players what they're
       hauling, and removing it fits the "trim for new users" direction.
     - Removed:
       - The `risk-tolerance` option on `/set-trading-preferences` (`RISK_TOLERANCE_CHOICES`
         in `bot/cogs/trading_preferences.py`), its line in `/my-trading-preferences` and
         the command's confirmation (`format_trading_preferences`), and "risk tolerance:
         ..." in every route footer (`describe_active_preferences` no longer takes it).
       - The filtering and its helpers: `RISK_TOLERANCE_EXCLUDES`, `RISK_TOLERANCE_SKIPS`,
         `outside_risk_tolerance` and `within_risk_tolerance` (`bot/uex/commodity_risk.py`),
         and `risk_tolerance_hint` plus the unused `RISK_TOLERANCE_LEVELS`
         (`bot/uex/trading_preferences.py`). Every use went with them: `/top-routes`
         (`_send_ranked_routes`), the market pools of `/mixed-routes`, `/multi-stop-route`
         (both forms) and `/diminishing-returns`, `/intelligence-brief`, every "Hedge:"
         suggestion (`/best-route`'s two branches, the ranked list, a tracking thread's
         buy-side shortfall hedge), the empty-result hints, and `/best-route`'s "Outside
         your saved risk tolerance" note.
     - Kept: `commodity_risk_labels`, `format_commodity_risk` and
       `has_commodity_risk_metadata`, so every "⚠️ Cargo risk: ..." line (and "risk metadata
       unavailable") still shows on `/best-route`, `/top-routes`, `/mixed-routes`,
       `/multi-stop-route` and `/intelligence-brief`.
     - Database: the `risk_tolerance` column stays in `user_trading_preferences`, since the
       schema is additive-only and the column has held real values. Nothing reads or writes
       it. It's out of `DEFAULT_TRADING_PREFERENCES`; `get_trading_preferences` selects only
       the six live columns; `set_trading_preferences` no longer takes it, so a new row
       leaves it NULL and an old row's value sits there unread. `/clear-trading-preferences`
       still deletes the whole row.
     - Command surface: still 65 commands, and `/set-trading-preferences` has six options.
       A walk of the command tree found every name, description and choice within
       Discord's limits.
     - Tests: `tests/test_risk_tolerance.py`, rewritten (20). Each test that needs a saved
       value writes it straight into the old column. They check that the option is gone,
       that the DB keeps the column but never reads or writes it (through an update, a
       restart and a clear), that no reply or footer mentions it, that `/top-routes`,
       `/best-route`, the mixed-cargo pools, `/intelligence-brief` and all four hedge paths
       leave nothing out, and that flagged cargo keeps its label on each route command.
       Run against the code from before this change, all 20 fail, each because goods were
       left out or the setting was shown. `tests/test_preference_scope.py` also fails if any
       route command's code mentions `risk_tolerance`.
     - Gap found afterwards: the labels covered each route's own cargo but not its hedge
       lines, so an illegal hedge showed up unflagged. Fixed in entry 115.
115. **Hedge and backup-route cargo carry their ⚠️ cargo-risk label.** Found by a workflow
     audit of PR #96 on 2026-09-30. Entry 114 removed the risk-tolerance filter because every
     route labels risky cargo, but only each route's own cargo was labelled.
     - The gap: a "Hedge:" line (`/best-route`'s two branches, `/top-routes`' ranked list, a
       tracking thread's "this could fill it" message) and the other cargo in a backup load
       (`_load_lines` in `bot/uex/backup_routes.py`) printed `cargo_item_line` alone: name,
       SCU and profit. With the filter gone, an illegal hedge such as WiDoW or Neon showed
       up with no warning anywhere. On a tracking thread that message has no other route
       context at all.
     - Fix: `cargo_item_line(item, risk=True)` appends `format_commodity_risk(item.source)`,
       the same label `cargo_item_warnings` gives `/mixed-routes`' cargo, "metadata
       unavailable" included. The hedge rows already carry the flags, since
       `get_mixed_route_market_rows` joins `commodity_reference`. The player's own commodity
       in a backup load ("(yours)") and the unsold-cargo reroute line stay unlabelled: that
       cargo is already bought.
     - Backup loads never went through the risk filter, so their gap predates PR #96. It's
       the same promise, so it's fixed here too.
     - Tests: PR #96's three hedge tests only checked that a flagged hedge appears; they now
       require the label on the hedge line itself. New:
       `test_cargo_besides_the_players_own_carries_its_risk_label` in
       `tests/test_backup_routes.py`.

116. **A listing looked up by id comes back as a list again; inventory reconciliation was
     stalled.** Found while checking the 2026-10-01 deploy's log, not by a report.
     - The symptom: from 2026-09-30 10:15 UTC, every 5-minute inventory cycle failed with
       `KeyError: 0` at `listing = rows[0]` in `_reconcile_listed_jobs`
       (`bot/cogs/personal_inventory.py`), 202 times before it was noticed. The outer guard
       from entry 87 kept the loop alive, but each cycle stopped there, so tracked listings
       weren't reconciled, repriced or posted.
     - The cause, checked live: UEX answers `/marketplace_listings?id=N` with the one
       listing as a bare object, or `false` when there's none; `id_item=` gets a normal
       list. `get_marketplace_listings` passed the object through, and all seven `id=`
       callers read `rows[0]`. It first fired 45 minutes after jobs 5 and 6 were posted
       (09:30 UTC), about when UEX approval would make them visible: the first tracked
       listings that an `id=` lookup actually found. Whether UEX always answered `id=` this
       way or changed recently isn't known. The Pi's logs (back to 2026-09-22) show this
       error only from the reconcile loop, and nobody ran the other `id=` paths against a
       live listing in that time.
     - The same object also broke `/marketplace-listing`, `/marketplace-delete-listing`
       (and its tracked-listing stock check), `/inventory-cancel-post` on a live listing, and
       the item-link lookups in `/my-favorites`, `/my-negotiations` and negotiation alerts:
       each read `rows[0]`.
     - Fix: `get_marketplace_listings` wraps a bare object in a list, in one place, so
       every caller gets the list it expects.
     - Why tests missed it: the reconcile harness mocked an `id=` lookup answered with a
       one-row list, a shape UEX never sends. It now returns the bare object (and asserts the
       `id` it was asked for), so every reconcile test runs against the real shape; undoing
       the fix reproduces the production `KeyError: 0` in 9 tests. New:
       `tests/test_listing_by_id.py` (the object, `false`, `{}`, and a list).

117. **`/refinery-advisor` prices five more ores, and signs negative yields.** Ported from
     aiv2 commit `f2785ae` (AI_BOT_HANDOFF.md, aiv2 -> production).
     - The gap: the advisor found an ore's sell price only through the raw row's own
       `id_parent`. Checked live on 2026-10-01: 5 of 32 refinable ores (Taranite, Lindinium,
       Savrilium, Torite, Aslarite) have `id_parent` 0 there, while their refined row still
       links back to the raw one. Those five got no sell price at all.
     - Fix: `refined_form` (`bot/uex/refinery.py`) tries the raw row's link first, then a
       single refined row linking back. Two back-links count as no answer, and a forward
       link to another raw row is ignored. Against live data, 30 of 32 ores now resolve, up
       from 25; the other two (Jaclium, Construction Pieces) have no refined form, and none
       of the 25 changed target.
     - `format_yield_bonus` signs the bonus itself: the old `+{bonus}%` template showed a
       negative bonus as "+-3%".
     - Tests: five from aiv2 in `tests/test_refinery.py`, one of them through the real
       `/refinery-advisor` callback. Each change was undone one at a time (6 in all), and
       its test failed every time.

118. **Every name lookup prices only the commodity asked for.** Ported from aiv2 commit
     `c4f1aa6` (AI_BOT_HANDOFF.md, aiv2 -> production), core fix only: aiv2's chat price
     tool, `price_summary.py` and evals have no production counterpart.
     - The bug: `/commodities_prices?commodity_name=` matches by case-insensitive SUBSTRING,
       and all seven name lookups used the mixed rows as-is. Checked live on 2026-10-01: 10
       of 158 tradeable commodities pull in others. The best sell price was wrong for Gold
       (71,000 from Golden Medmon; Gold's own is 31,000), Diamond (99,000 from Diamond
       Laminate; 8,600) and Carbon (26,000 from Carbon-Silk; 430). Tin listed Astatine first
       and Jaclium listed Jaclium (Ore) first, so `/best-route` took the wrong
       `id_commodity` from `rows[0]`. The other five (Borase, Copper, Hydrogen, Iron, Ship
       Ammunition) mixed in their ore or size variants.
     - Fix, in `bot/uex/trading.py`:
       - `rows_for_commodity` serves typed names (`/price`, `/best-route`,
         `/commodity-history` and both alert pollers). It keeps the exact name's rows. A
         partial name that only one commodity matches keeps them all. When several match
         and none exactly, it returns their names, and the commands ask "which one do you
         mean?" (`ambiguous_commodity_text`); the pollers log and skip.
       - `rows_for_known_commodity` serves names taken from UEX's own catalog (the
         trending/top-routes refresh, `/refinery-advisor`'s sell price): by `id_commodity`
         when both sides have one, else the exact name. It has no partial-name leniency.
       - `/price` now says in text when no terminal buys or sells the commodity
         (`no_terminal_trades_text`), instead of sending an embed with no fields.
     - Production's price and stock alerts already store an exact catalog name (PR #80), so
       the pollers' filter always finds the exact match. It still removes the other
       commodity's rows, which is the part that mattered.
     - One change from aiv2: `ambiguous_commodity_text` ends a list of more than five names
       with "and N more". aiv2's " ..." plus the sentence's own period read "Name 4 ....".
       Logged in AI_BOT_HANDOFF.md, production -> aiv2.
     - Live check: no catalog commodity loses all its rows, and the typed-name and id
       filters agree on all 158 names.
     - Tests: `tests/test_exact_commodity_lookups.py` (a fake UEX that matches by substring;
       `/best-route` runs through its real callback over an `httpx.MockTransport`), plus
       additions to `test_trading.py`, `test_price_command.py` and `test_refinery.py`. Each
       change was undone one at a time (13 in all: every call site, each helper rule, the
       empty-embed reply and the wording), and a test failed every time.

119. **Marketplace listings are picked by name, not typed by id.** Asked for by the owner
     on 2026-10-01: `/marketplace-listing` and `/marketplace-delete-listing` took a bare
     `listing_id` that players had to copy out of another command's reply.
     - Both commands' option is now `listing`, an autocomplete; typing an id still works.
       `/marketplace-delete-listing` lists the player's own active listings.
       `/marketplace-listing` lists those, then their favorites, then their open deals, each
       once, marked "Yours", "Favorite" or "Deal".
     - A player's own listings come from `/marketplace_listings?username=`. The username is
       the one their linked key belongs to (`UexClient.get_user_username`, `/user`, cached an
       hour). Checked live on 2026-10-01: `/user?username=cheeno` and the listings' own
       `user_username` agree, and `?username=cheeno` returned all three of the owner's
       listings, including one (#170683) the inventory loop doesn't track.
     - The pick list is kept 60 seconds per player, because Discord asks on every keystroke
       and the client never caches favorites or deals. A delete drops it. Each source is
       fetched with `gather_within`, so a slow one is left out instead of missing Discord's
       3-second deadline. A list missing a source is shown but not kept.
     - `/marketplace-search`, `/my-favorites` and `/my-negotiations` put a "Show details
       for..." menu under their results (`ListingDetailsView`), so browsing never needs an id.
       Picking one replies privately to whoever picked, so anyone can use the menu on a
       public search. It greys out after 10 minutes, inside Discord's 15-minute window for
       editing an ephemeral message. `/marketplace-listing` and the menu share one builder,
       `Marketplace.listing_detail`. Discord refuses a menu with no options, so
       `send_with_details` sends a list whose rows carried no listing id without one.
     - Pure helpers in `bot/uex/marketplace.py`: `listing_choices_from_rows` (a favorite's or
       deal's listing id is `id_listing`, not its own `id`), `merge_listing_choices`,
       `listing_choice_label` (100 characters at most; the title gives way, never the id or
       price) and `match_listing_choices` (a typed number matches the id's start).
     - The first draft named the pick-list cache and its fetch function both `_listing_picks`,
       so the function replaced the cache and a delete raised `TypeError`. The existing
       double-click delete test caught it; ruff doesn't flag a redefinition of a name that's
       already used.
     - Tests: `tests/test_listing_pickers.py` (19), plus `tests/test_listing_ids.py` now
       checking that each menu offers the listing's own id (a favorite's row id is not one).
       Each change was undone one at a time (18 in all), and a test failed every time.

120. **`/where-to-mine` and `/refinery-advisor` accept a misspelled ore.** Ported from aiv2
     commit `c3c14ec` (fix #1 of six; the rest are aiv2's AI chat and evals). Both commands
     autocomplete their ore, but a player can still send what they typed without picking a
     suggestion, and "Quantanium" then failed outright.
     - Both lookups (`resolve_mineable_commodity`, `resolve_raw_commodity`) now end in a typo
       tier, `resolve_raw_material_name` (`bot/uex/trading.py`), after their exact and
       unique-substring tiers. It matches by difflib ratio against the names with their
       "(Raw)"/"(Ore)" tag stripped (`without_form_tag`), and only resolves when the best
       name scores at least 0.7 and leads the next by 0.1 (`_resolve_fuzzy_name`, aiv2's
       calibration). Two real materials sharing a stripped name are never merged.
     - The refinery lookup only accepts refinable ores, but scores the typo against every raw
       material (`compete_with`): scored against refinable ores alone, "Ahorite" (Aphorite,
       not refinable) resolved to Torite.
     - aiv2's fix #2 (bare "Area 18"/"New Babbage"/"Orison" resolving to the city's TDD) has
       no production counterpart: production has no free-text terminal resolver.
     - Checked against the live raw-material list, saved as `tests/fixtures/raw_materials.json`
       (45 raw, 32 refinable): every name with one letter dropped or two adjacent letters
       swapped resolves to the right ore or declines, never to another ore. `/where-to-mine`:
       541 right, 104 declined, 0 wrong, the same as aiv2 measured; the refinery: 372 right,
       0 wrong.
     - Tests: `tests/test_ore_typos.py`, two of them through the real commands. Each change
       was undone one at a time (8 in all), and a test failed every time.

121. **Route commands warn when a price disagrees with every other terminal.** Ported from
     aiv2 commit `a6bd024`, which had itself ported production's own never-merged
     `feature/price-outlier-detection` branch (`c63ca73`, 2026-09-22, 79 commits behind by
     now; its PROJECT_CONTEXT entry 78 was never merged and that number went to another
     entry). Rebuilt on today's commands rather than merging that branch.
     - The incident: UEX showed Rayari Kaltag buying Fresh Food at 2,614 aUEC/SCU while every
       other terminal agreed around 21,614, an ~8x gap confirmed in-game as a UEX data error.
       No existing signal caught it: route confidence rewards freshness, report counts and
       availability, and the bulk snapshot `/mixed-routes` and `/multi-stop-route` read has no
       report counts at all (`/commodities_prices_all` sends them NULL).
     - `bot/uex/price_outliers.py` compares one terminal's buy or sell price with the median of
       every OTHER terminal's price for the same commodity and side in the same data, needing at
       least 3 others, and flags it at 4x or more either way. The warning says the price
       disagrees, never which number is right.
     - `price_outlier_warnings` (`bot/uex/route_presentation.py`) words it once for everyone.
       `cargo_item_warnings` takes an optional `price_outlier_index`, built once per command
       from the market data it already loaded (no extra UEX calls): `/mixed-routes`,
       `/multi-stop-route` (through `_send_multi_stop_routes`) and `/intelligence-brief`, from
       the whole snapshot before any filtering. `/best-route` checks both of its branches
       against the commodity's own `/commodities_prices` rows (exact-commodity since entry
       118).
     - Not covered, as in aiv2: `/top-routes`, whose entries are different commodities with no
       per-commodity listing in memory; and the hedge ("backup load") lines.
     - Live check on 2026-10-01, `/commodities_prices_all`: 2,528 prices had 3+ others to
       compare with; none reached 4x. The largest gaps were 3.4x (Iron and Copper selling for
       about a third of the median at Pickers Field and Rappel), plausibly real regional prices,
       so the warning stays quiet day to day.
     - Tests: `tests/test_price_outliers.py` (19), including every wired command run end to
       end with the real incident's prices. Each change was undone one at a time (13 in all),
       and a test failed every time.

122. **`/ship-loadout`: a recommended part for every slot on a ship.** A new command in the
     `ShipPartsFinder` cog (`INITIAL_COGS` unchanged; 65 -> 66 commands), plus a "Recommend a
     loadout" button in `/ship-parts-finder`'s browser that opens it for the ship and location
     being browsed. Built on the browser's own candidates (`candidates_for_port`: sold, fits
     size and tags, not locked), so it never recommends a part the browser wouldn't list.
     - The owner's decisions: four profiles. Balanced takes each category's key stat
       (`ranking_stat`); Stealth the lowest EM (a cooler's IR only breaks EM ties); Tank shield HP for
       shields and `durability.health` for every other component; Budget the most key stat
       per aUEC, only among parts that beat the stock part. Guns go by DPS in all four.
       Wherever the stock part is already the best pick, the line says "keep stock" with its
       stat; a purchase shows "(was X stock)". Power is a total, never a warning ("⚡ **16** power
       pips in total, from the power plant."), and never changes a pick. Out of
       scope for v1: missiles themselves, damage types, fewer shops, fitting to the power
       budget.
     - Pure logic in `bot/uex/ship_loadout.py` (profiles, keep-stock, grouping into "2x S3 Wing
       Gun" lines, cost, the power total, the message lines and paging). The cog's
       `_loadout_slots` reads the ship's slots and each stock part's wiki detail;
       `LoadoutView` re-picks from the loaded candidates on a profile switch, with no lookups.
     - A gun hardpoint keeps its stock mount. Under a gimbal the slot is the gimbal's own gun
       slot (`loadout_gun_ports` -> `child_gun_ports`), and the size comes from the gimbal's
       ports: every stock VariPuck gimbal on the live wiki (4.10.1) holds a gun of its own size
       (S3 gimbal, S3 gun), not one size down. The stock gun inside it is named only by the
       wiki's single-vehicle endpoint, so `WikiApiClient.get_vehicle_stock_ports` (new) reads
       `GET /vehicles/{uuid}` after the same exact-name match `get_vehicle_loadout` uses, and
       the cog caches its port-path -> uuid map per ship for a day. Without it, a gun line says
       "stock part unknown" rather than treating the slot as empty, and Budget keeps stock.
       The map records a slot the tree lists with nothing in it as `""` (really empty); a path
       it doesn't list at all (a mount row that came back with no `ports`) is "stock part
       unknown" too, never an empty slot, so Budget keeps its beats-stock guard. A mount
       inside a stock mount (a turret holding gimbals) is followed down to the gun slot, up to
       `MAX_MOUNT_DEPTH` (3) levels, so a gimbal's mount rank is never compared with a gun's
       DPS. A swappable turret whose own gun slots are in the loadout is kept the same way:
       no "buy a new turret" line beside guns sized for the stock one, which "Add all" would
       have saved together.
     - Every lookup in one loadout shares one deadline, `LOADOUT_TIME_BUDGET_SECONDS` (90),
       instead of the browser's 45 s per slot; slot shapes load their candidates once however
       many slots share them. What the wiki didn't answer for is said in the header, "it" or
       "they" by count: stock parts (no comparison), gun slots whose mount it didn't answer
       for (left out, since the mount sizes the gun - a slot that only takes a gun keeps its
       own size and stays, with its stock part unknown), turrets whose own gun slots never
       loaded (left out, as the browser says), and sold parts (counted once per category).
     - In a DM there is no thread to post in, so the command says loadouts are server-only
       before the build, not after it. "Add all" and "Recommend a loadout" both have a
       check-then-set guard (`ConfirmListingView`'s pattern), so a double click saves, or
       builds, once. The profile choices name the stat ("the best main stat in every slot:
       DPS, shield HP, ...") instead of the code's "key stat".
     - "Add all to shopping list" saves every purchase, never a kept-stock line, through the new
       `ShipPartsShoppingService.lock_in_many`: one thread lookup, one list refresh and one
       reply. Each entry uses the slot's browser key (the hardpoint's own name for a gun), so it
       replaces what the browser saved there. Only the player who opened the loadout can use
       it. It is posted in the private ship parts thread, like the browser, and pages past
       Discord's 2,000 characters.
     - Live check on 2026-10-01 (live UEX and wiki, fresh cache, nothing sent to Discord):
       Avenger Titan built in 7.5 s, Gladius 6.5 s, Perseus 4.0 s, X1 0.1 s. Titan Balanced:
       keep the Revenant nose gun and racks, 2x Dominance-3 for the wings (930 vs 547 DPS),
       520,274 aUEC total, 16 power pips. The Perseus's remote-turret gimbal
       guns resolve two levels deep. The Cutlass Black has no slots: see the revision below.
     - Tests: `tests/test_ship_loadout.py` (99, the pure logic) and
       `tests/test_ship_loadout_command.py` (51, end to end through the real
       `candidates_for_port` and a real database), plus `tests/test_wiki_api.py` for the new
       client call. The pure rules were mutation-checked earlier (72/72 killed); each piece of
       the Discord wiring was then undone one at a time (35 in all), and a test failed every
       time. A pre-merge review then found the gaps above (silent turret-gun loss, the
       unlisted-path and mount-in-mount stock cases, the turret-plus-guns contradiction, the
       DM ordering, no double-click guards, jargon and grammar) plus 25 mutations its own run
       saw survive. A second run (46 mutations: each fix undone, and each surviving
       mutation re-applied) killed all 46.
     - Revised the same day, after the owner's review of the first build:
       - Power: the first build compared every part's maximum draw with the plants' output and
         warned on 16 of 32 profile builds across 8 live ships (never on Stealth, so 16 of the
         other 24), stock loadouts included (the Titan's own parts: 22.1 against 15). The
         owner's call: no ship is meant to run every part at max, so the warning went. The
         footer now shows the loadout's total power pips, what its plants make (`power_total`,
         `PowerTotal.line`). The cooling check went with it: it never fired, and rested on
         the same maximum draw. A plant with no output figure makes the total "at least",
         never a guess. The plant's own line says "pips" too, so one message never names the
         unit two ways (the browser still says "segments").
       - Stealth: EM matters more (the owner's call), so every component goes by lowest EM and
         a cooler's IR only breaks EM ties. Real coolers tie on EM often (the Bracer and
         Ultra-Flow are both EM 1,490), so a Stealth cooler line shows both figures
         (`shown_stat`: "EM 250 / IR 2,330 (was EM 1,490 / IR 7,260 stock)").
       - Ships the wiki lists twice: `WikiApiClient.get_vehicle_loadout` raises the new
         `WikiDuplicateNameError` when several /vehicles rows share the exact name. The finder
         tries UEX's full name next, then says so in `/ship-parts-finder` and `/ship-loadout`
         ("⚠️ The Star Citizen Wiki lists more than one ship named **Cutlass Black** ... Known
         issue") instead of "no supported component slots". Not just the Cutlass Black: 12
         ships UEX lists (Carrack, Cutlass Black/Blue/Red, Eclipse, F8C Lightning, Hammerhead,
         Idris-P, Polaris, S-65 Stingray, Valkyrie, Zeus Mk II CL; the wiki's list on
         2026-10-01), none with saved slots on the Pi. The real fix is open (ROADMAP.md,
         "Ships the wiki lists twice"). `get_vehicle_stock_ports` still declines duplicates
         rather than guess.
       - Live check after (same ships, fresh cache): Titan Balanced 16 pips, Stealth 13 (a
         quieter plant), Perseus 48 from its 2 plants; the Cutlass Black, Carrack and Polaris
         get the warning. Each change undone in turn (17 mutations) failed a test every time.
123. **`/ship-loadout` guns and point defense: no scatterguns, alpha breaks DPS ties, stock
     PDCs kept.** The owner's
     review of the live Perseus loadout (entry 122): every profile put a Dominance-3
     Scattergun in its turrets, and nobody uses scatterguns at the moment. The wiki's DPS for
     one counts all 8 pellets of a shot (`vehicle_weapon.modes[].pellets_per_shot`), so on
     the live wiki (4.10.1) a scattergun had the most DPS in S1, S2 and S3 (Dominance-1/2/3,
     Havoc, Hellion, Predator). Alpha damage (`vehicle_weapon.damage.alpha_total`, damage
     per shot with every pellet) was asked for as a tiebreaker, "a fairly important stat".
     - `is_scattergun` (`bot/uex/ship_loadout.py`) reads `vehicle_weapon.type` ("Laser
       Scattergun", "Ballistic Scattergun", "Plasma Scattergun" live), else the name. A gun
       slot never ranks one (`rank_candidates`), in any profile. A stock one sorts after
       every other gun (`merit_key` leads with the flag), so it's always replaced, and
       Budget treats any other gun as an upgrade over it. A slot where only scatterguns are
       sold keeps its stock part with the reason `ONLY_SCATTERGUNS`.
     - Guns go by DPS, then alpha, in Balanced, Stealth and Tank (Budget is still DPS per
       aUEC, beating stock). Measured on live candidates for 6 ships: 6 exact DPS ties, so
       the tiebreak decides real picks. The Avenger Titan's nose now buys the AD4B over its
       stock Revenant Gatling (both 1,266 DPS; 84.4 vs 63.3 alpha), and the Tarantula GT-870
       Mark 1 now ranks above the 9-Series Longsword (both 202.5 DPS). An unknown alpha sorts
       last.
     - A gun line shows both figures (`shown_stat`: "1,266 DPS / 84.4 alpha (was 1,266 DPS /
       63.3 alpha stock)"), like a Stealth cooler's EM and IR, so a tie-broken pick doesn't
       read as no improvement.
     - Live check after (fresh cache): the Perseus's turret guns keep their stock Mantis
       (853 DPS) in every profile; no scattergun anywhere across the Perseus, Avenger Titan,
       Gladius, Arrow and Hawk. Each rule undone in turn (11 mutations) failed a test every
       time. The command tests' made-up top gun was the Dominance-3 Scattergun; it's now an
       "M5A Cannon" with the same made-up numbers, plus a test that a cheap, high-DPS
       scattergun for sale is skipped in all four profiles through the real command.
     - Point defense: the same Perseus loadout swapped all six PDCs for the PPB-116
       "Pepperbox" (177,872 aUEC each). Both are `PDCTurret`s on the wiki, and turrets rank by
       the gun size they hold (Pepperbox S5, Swarm S1), which says nothing about point
       defense. The owner: the stock ones are better, since they shoot down incoming missiles
       and never run out of ammo. Every stock PDC on the wiki is the M2C "Swarm" (103 slots,
       11 ships), so `is_point_defense` (stock `sub_type` "PDCTurret", or a slot requiring
       the "PDC" tag) makes `pick_for_slot` keep stock with `POINT_DEFENSE` as the reason, in
       every profile, even when the stock part's stats didn't load. The kept line leaves out
       the turret rank, since that isn't why it's kept. Port labels now say "PDC", not "Pdc"
       (`format_port_label`, so the finder too). Live: the Perseus keeps its six Swarms in
       all four profiles; Balanced drops from 2,722,980 to 1,379,200 aUEC. 6 more mutations,
       all caught.
     - Not changed: `/ship-parts-finder`'s own list still ranks guns by DPS alone, so
       scatterguns still top it, and still lists the Pepperbox for PDC slots; it lists every
       part, so that's a separate call.
124. **`/ship-loadout`: guns inside locked turrets, and alpha within 5% DPS.** The owner's
     review of the live Idris-M loadout: it listed the nose railgun, PDCs and components but
     none of the turret guns. Two separate gaps, both found in the live wiki (4.10.1):
     - Manned turrets are port type `TurretBase`, which `parse_ports` drops (not in
       `PORT_TYPE_TO_UEX_CATEGORY`; UEX sells none), so the Idris-M's six S5 manned turrets
       and its S7 front turret never became slots at all.
     - Its remote turrets are parsed, but every port inside them is locked: each holds a
       locked VariPuck gimbal (`editable: False` in the turret's own item detail), so
       `child_gun_ports` finds no gun slots. The gun inside each gimbal is unlocked, and only
       the single-vehicle tree (`get_vehicle_stock_ports`) shows it: `hardpoint_front_left_turret
       /turret_left/hardpoint_class_2`, editable, a Revenant Gatling. The Perseus worked only
       because its remote turrets' gimbal slots aren't locked.
     - Fix, loadout only: `locked_turret_gun_ports` (`bot/uex/ship_loadout.py`) reads every
       unlocked `WeaponGun` port below a top-level `Turret`/`TurretBase` in that tree, down to
       the cog's `MAX_MOUNT_DEPTH`, skipping PDCs (they keep their stock turret, entry 123).
       The cog caches them with the stock uuids (`_vehicle_stock_tree`, was
       `_vehicle_stock_uuids`) and `_loadout_slots` adds them as gun slots for any turret it
       doesn't already cover, so the Perseus's remote-turret guns aren't added twice. The
       slots are named by their full path, which is also their shopping-list key.
     - Live: the Idris-M now lists 22 turret guns (8x S4 remote, 12x S5 manned, 2x S7 front),
       and manned-turret guns that were missing elsewhere appear too: 4 on the Perseus, 4 on
       the Constellation Andromeda, 4 on the Redeemer.
     - Labels: a path leaves out the gimbal's own `hardpoint_class_N` gun port
       (`format_port_label`, so 'Right Lower Turret · Left'); a word shared across the
       separator reads once ('Front Turret · Turret' -> 'Front Turret'); and a slot already
       ending in "gun" isn't given another ('S10 Nose Railgun', not 'Nose Railgun Gun').
     - Alpha: the owner agreed to widen entry 123's exact-tie rule. Guns within `DPS_BAND`
       (5%) of each other count as level, and the higher alpha wins between them
       (`gun_at_least_as_good` for keep-stock, `_rank_guns` for ranking: the band is
       measured from the highest-DPS gun left, so it doesn't chain down the list). Live: the
       Omnisky IX (546.8 DPS, 218.7 alpha) now beats the CF-337 Panther (545.6, 43.7). Budget
       still ranks by DPS per aUEC. How often the band changes a pick across every weapon is
       saved for a later session (ROADMAP.md), as is a re-check after the next game patch's
       weapon damage changes.
     - 17 mutations, each undone in turn, all caught.
     - Not changed: `/ship-parts-finder` still doesn't list guns inside locked or manned
       turrets (ROADMAP.md).
125. **`/ship-loadout`: a Done button.** The owner's request after using the live Idris-M
     loadout: once the parts are on the shopping list, the loadout message has done its job
     but sat in the private ship parts thread until it went idle (30 minutes), and a player
     can't delete a bot's message themselves. Done (row 1, beside "Add all to shopping
     list") deletes the message; anything already added stays on the list, a message of its
     own. Owner-only, like every loadout button.
     - The first version was an ordinary view button, and the owner spotted the gap before
       merge: it greyed out with the rest at the idle timeout, and stopped answering after a
       restart - exactly the stale messages it exists to clear. Done now follows the
       browser's ↻ Refresh pattern (`RefreshBrowserButton`): a non-dispatchable
       `_LoadoutDoneStub` in the view, and one `LoadoutDoneButton` DynamicItem registered at
       `cog_load`, with the owner's id in its custom_id (`ship-loadout:done:<owner>`). Not a
       DynamicItem inside the view itself: discord.py unregisters a view's DynamicItem
       patterns bot-wide when that view closes.
     - The idle timeout greys out everything but Done (`BotView.grey_out` gained `keep=`) and
       says "**Done** still removes this message." The cog tracks live loadouts by message id
       (`_loadouts`, set in `_post_loadout`, dropped at timeout or Done), so Done stops a live
       view before deleting its message and its timeout never edits a message that's gone.
       If Discord refuses the delete, a live view greys out (Done still works) and the player
       is told to try again. A loadout posted before a restart has no live view; Done just
       deletes it.
     - Tests in `tests/test_ship_loadout_command.py` (live, idle, after a restart, someone
       else's, a refused delete) and `tests/test_ship_parts_refresh.py` (registration); 12
       mutations, all caught.
126. **Ships the wiki lists twice now resolve to the plain ship.** The real fix for entry
     122's known issue, on the owner's request. 12 ships UEX lists (Carrack, Cutlass
     Black/Blue/Red, Eclipse, F8C Lightning, Hammerhead, Idris-P, Polaris, S-65 Stingray,
     Valkyrie, Zeus Mk II CL) share their exact name with a second wiki `/vehicles` row, so
     `/ship-parts-finder` and `/ship-loadout` showed the known-issue warning instead of slots.
     - `base_vehicle_row` (`bot/wiki_api.py`): of the rows sharing a name, the one whose
       `class_name` every other row's extends at a word boundary (`DRAK_Cutlass_Black` for
       `DRAK_Cutlass_Black_BIS2950`). Both `get_vehicle_loadout` (the finder's slots) and
       `get_vehicle_stock_ports` (the loadout's stock tree) use it. With no single such row
       (two rows of one class name, or the five "PYAM Exec" pairs, `..._Exec_Stealth` /
       `..._Exec_Military`, none a ship UEX lists) it still declines: `WikiDuplicateNameError`
       and the known-issue warning, never a guess.
     - Checked first, as the ROADMAP item asked, on the wiki list of 2026-10-01: the base
       row is the standard ship in all 12, and the editions are named variants of it (Best
       in Show 2950, Plat, Collector, GS, TSG, FW-25). Nine editions have identical slots and
       stock parts; the Hammerhead GS (radar size), the Idris-P TSG (no PDCs) and FW-25
       (cooler and turret sizes) and the Zeus Collector (8 stock parts) differ - which is why
       the base row is picked rather than any row.
     - Live: all 12 now build full loadouts (the Cutlass Black: 10 lines, its turret guns
       included, 1,025,248 aUEC in Balanced). The Pi had no saved slots for any of them, so
       the finder reads them live until the hourly reference check saves them (they were
       marked checked with 0 slots, so within a day). 6 mutations, all caught.
127. **`/ship-parts-finder`'s location is optional.** On the owner's request, the same as
     `/ship-loadout`'s has been since entry 122. Location only ever did one thing in the
     finder: each part's cheapest shop shows its distance from you, and ties between equally
     good parts go to the nearer shop (a fix from the finder's pre-merge audit; see the
     module docstring). Without it no distances show
     and ties go to the cheaper part - the ranking itself is unchanged.
     - `PartsBrowserView.origin_terminal` may be None (`origin_id` reads it), and so may
       `open_loadout`'s, so "Recommend a loadout" opens a loadout without a location.
     - ↻ Refresh carries no location as an empty terminal in its custom_id
       (`ship-parts-browse:refresh:100::Radar`; `REFRESH_TEMPLATE`'s terminal is now `\d*`),
       so it works after a restart too. Buttons already posted, which carry a terminal id,
       still parse.
     - Tests in `tests/test_ship_parts_finder.py`, `tests/test_ship_parts_refresh.py` and
       `tests/test_ship_loadout_command.py`; 6 mutations, all caught.
128. **An idle loadout with a location greys out.** `LoadoutView` (entry 122) stored the
     player's location as `self.origin`, a (terminal id, name) tuple - but `origin` is
     `BotView`'s own attribute, the interaction `grey_out` edits the message through
     (`_message_editors` in `bot/discord_ui.py`). So `grey_out` called
     `edit_original_response` on the tuple and raised AttributeError: on the idle timeout, and
     on Done's failed-delete path. Every loadout made with a location kept its live-looking
     buttons after they stopped answering. Done itself still worked (entry 125's DynamicItem).
     - Found while porting the loadout to the AI bot (aiv2, 2026-10-02), where its chat tool
       passes a location whenever the player names one. Entry 125's idle-timeout test used
       no location, which is why the suite never saw it.
     - Fix: the attribute is `origin_terminal`, the name `PartsBrowserView` already uses; the
       constructor's `origin` argument and every caller are unchanged. aiv2 made the same
       rename, so the two copies match again.
     - Test: `test_a_loadout_with_a_location_still_greys_out_when_idle` in
       `tests/test_ship_loadout_command.py` (fails on the old code with
       `'tuple' object has no attribute 'edit_original_response'`).
129. **Loadouts keep every ship's stock missile racks.** The owner's call after entry 126's
     deploy: "keep the 4x S2 racks on the cutlass", then, offered the choice, for every ship
     rather than the Cutlass alone. The rack rank (`_rack_rank`: missile size x 100 + count)
     put the one-missile rack first at every slot size - sold racks surveyed live on
     2026-10-02: S4 slots MSD-414 (1x S4), MSD-481, MSD-423 (2x S3), MSD-442 (4x S2); S5
     MSD-515 (1x S5) down to MSD-582 (8x S2); S6 MSD-625 (2x S5) down to MSD-616 - so the
     Cutlass Black's 4x S2 racks became 1x S4 and most ships' multi-missile racks went the same
     way. More smaller missiles or fewer bigger ones is the player's call, which no rank makes.
     - `pick_for_slot` (`bot/uex/ship_loadout.py`): a Missile Racks slot with a stock rack, or
       one whose stock couldn't be loaded, keeps it in every profile (`STOCK_RACKS`), the same
       shape as the PDC rule (entry 123). A rack slot that comes empty still gets the best
       rack. The kept line shows what the rack holds ("4x S2 missiles") whatever the profile
       ranks by, not Tank's component HP.
     - Why not "more missiles first": the wiki lists the MSD-481 (an S4 rack, 8x S1 by its
       name) as 8x S3, its missile ports sized 1-3, so that rank would have swapped the
       Cutlass's racks for it. The MSD-616 shows as 18x S2. The finder's own rack list still
       ranks by missile size; only the loadout keeps stock.
     - Live (read-only build): the Cutlass Black keeps its 2x MSD-442 (4x S2) and 4x MSD-423
       (2x S3) in all four profiles, Balanced 918,172 aUEC (was 1,025,248); the Avenger Titan
       keeps its MSD-322s. Tests in `tests/test_ship_loadout.py` and
       `tests/test_ship_loadout_command.py`; 5 mutations, all caught.
130. **Listing deletes are sent as production deletes.** Live, 2026-10-02 05:32 EDT: the 48h
     no-interest relist deleted the owner's two helmet listings (175615, 175616) to repost
     them lower. UEX answered both DELETEs "ok" (the client raises on anything else, entry 45),
     and both reposts came back HTTP 409 `listing_already_added`, a status UEX's docs don't
     list. A fresh read-only GET 35 minutes later still showed both listings live at their old
     prices, so the DM's "it currently has no active listing" was wrong: the old listings never
     went away.
     - Cause, most likely: `delete_marketplace_listing` sent only `id`. UEX's own example URL
       for this DELETE also carries `is_production` (0, "for testing"), and POST
       /marketplace_advertise without its `is_production` was already proven to create
       listings that never went live (`bot/cogs/marketplace.py`) - the same silent
       non-production default. Not proven directly: that would mean deleting a real listing
       with the owner's secret key, which isn't this session's to use.
     - Fix: the DELETE sends `is_production=1` (`bot/uex/client.py`). One call covers all
       three deletes: the 48h relist, `/inventory-cancel-post` and the marketplace delete
       button.
     - Left as found: jobs 5 and 6 are `expired` and 7 and 8 `failed` on the Pi, while the old
       listings stay live, so a sale of either wouldn't be tracked. The owner removes them on
       UEX (or with the bot's delete once this is live, which also proves the fix), then
       `/inventory-post-now`.
     - Test: `test_delete_is_sent_as_a_production_delete` in
       `tests/test_client_write_status.py` (fails on the old client).
131. **Alerts can only ping their owner; the bot never pings @everyone or a role.** The 2026-10-03
     range audit's REL-2 (`docs/audits/2026-10-03-range-audit-0e8818b.md`, local): a "Post in
     this channel" marketplace alert (new in entry 105's delivery choice) put the listing title
     and seller name - text any UEX player writes - into message content, and nothing set
     `allowed_mentions`, so a title like `Laranite @everyone <@&999>` would have pinged the
     server, the role and anyone named. Replies that echo what a player typed (an alert's
     keyword, a ship name) had the same gap.
     - `bot/delivery.py`: `send_dm` and `send_to_channel_or_dm` (and so `send_alert` and the
       scanner) default to `owner_only_mentions(user_id)` - only the alert's owner can be
       pinged. A caller's own `allowed_mentions` is kept.
     - `bot/main.py`: the bot-wide default is `AllowedMentions(everyone=False, roles=False)`,
       covering every send and interaction reply that doesn't set its own. No feature pings a
       role or @everyone on purpose (checked: no role mentions anywhere in `bot/`).
     - Tests: `tests/test_alert_mentions.py`; three older delivery tests now read the content
       and ignore the new keyword. 5 mutations, all caught.
132. **A listing delete reads the listing back before anything treats it as gone.** The 2026-10-03
     range audit's REL-1 (P1 while entry 130's fix is unproven live) and MSG-1: entry 130 only
     changed the request (`is_production=1`). If that guess is wrong, the 2026-10-02 incident
     repeats exactly - the 48h relist expires the job, releases the reservation, posts a copy
     UEX refuses, stops tracking the still-live listing (a sale never reconciles) and DMs "no
     active listing". `/inventory-cancel-post` and the marketplace delete button released stock
     and said "deleted" on the same bare "ok".
     - `UexClient.delete_marketplace_listing` (`bot/uex/client.py`) now reads the listing back
       after the DELETE (`use_cache=False`; UEX documents `/marketplace_listings` as uncached
       and realtime) and once more after `DELETE_RECHECK_SECONDS` (3), returning True once
       it's gone, False if UEX still lists it. In the client, not the callers, so no caller
       can skip it - this codebase's recurring sibling-call-site bug shape.
     - Still listed: the relist keeps the job `listed` (so a sale still reconciles), pauses
       auto-relist (`disable_auto_relist`, no 5-minute retry loop) and DMs the player that it's
       still for sale at its price, with how to relist by hand; the cancel and the delete
       button change nothing and say UEX still shows it. A failed read-back is a UexApiError,
       which every caller already handles without touching local state.
     - The relist's "no active listing" DM is now true (the listing was read back gone), and
       PATCH 2.49's claim that the fix works is softened to what's known.
     - Tests: a no-op delete through the real relist path (`tests/test_inventory.py`,
       `_setup_reconcile(delete_noop=True)`), the read-back's retry and freshness
       (`tests/test_client_write_status.py`), the cancel (`tests/test_personal_inventory.py`)
       and the delete button (`tests/test_listing_pickers.py`). 7 mutations, all caught.
133. **Alerts reach players with closed DMs, and a new marketplace alert skips what's already
     listed.** The 2026-10-03 range audit's UX-1, UX-2, UX-3 and MSG-6.
     - **UX-1, closed DMs:** entry 105 made DM the default for every alert, and a DM Discord
       refuses (50007) counted as settled, so the alert never arrived; a one-shot price alert
       was even deactivated. The owner chose a channel fallback (over a DM check at creation):
       `send_alert` (`bot/delivery.py`) now posts a refused DM alert in the channel it was set
       in, pinging only its owner, with a note pointing at `/test-dm`. A temporary DM failure
       still waits for the next poll instead. `send_to_channel` is split out of
       `send_to_channel_or_dm` for this. Confirmations say "I'll DM you (or post here if your
       DMs are closed)".
     - **UX-2, "new" listings that weren't:** a new marketplace alert had no baseline, so its
       first polls announced every listing already up, five per poll - now possibly in a
       public channel (entry 105). `marketplace_alerts.baseline_done` (additive column;
       existing alerts migrate to 1, since they'd been polling; new ones insert 0) makes the
       first poll record what's listed, silently, via `mark_marketplace_alert_baseline` - even
       when nothing matches yet, or the first real listing would be swallowed later.
     - **UX-3 / MSG-6:** `/test-dm` named a `scope:` option that no longer exists; the
       marketplace alert description still said "DM me".
     - Tests: `tests/test_alert_dm_fallback.py` (including the column migration on an old-layout
       database). 7 mutations, all caught.
134. **Loadout picks: guns that beat stock head to head, no paid copies of the fitted part, the
     better grade on a tie, and no "distance unknown" without a location.** The 2026-10-03 range
     audit's LOGIC-1, LOGIC-3 and MSG-5, plus a side finding of the PvP/PvE research pass.
     - **LOGIC-1:** a gun slot compared stock only with the top of `_rank_guns`, whose 5% band
       is anchored on the best *sold* gun. The band isn't transitive, so with the stock gun
       not sold (e.g. stock 1,050 DPS / 10 alpha; sold 1,000 / 20 and 955 / 100) the slot said
       "stock is already the best pick" while the 1,000 / 20 gun beats stock by the owner's own
       rule (3,084 of 200,000 random trials). `pick_for_slot` now ranks only the sold guns that
       beat stock head to head (`gun_at_least_as_good` both ways), keeping stock when none do.
     - **LOGIC-3:** Budget had no `same_part` guard, so a shop copy of the fitted part (another
       uuid, slightly different stats) was a paid "upgrade". Excluded now.
     - **Grade tie (research):** one line's grades share a key stat on the live wiki (4.10.1):
       7SA Concord (A), 6SA Arbiter (B), 5SA Rhada (C) all 3,000 shield HP; power plants at 16
       segments across classes. The shop broke the tie, so Balanced bought the Avenger Titan
       two C-grade Rhadas. `tiebreak_key` (shield regen, then component HP; the better grade
       wins both in every line checked) now orders candidates before the shop; it never
       counts against stock, so a same-stat better grade isn't worth buying over stock. Live:
       the Titan's Balanced shields are now the 7SA Concord; Budget still takes the Rhada.
     - **MSG-5:** without a location, every finder part said "distance unknown" (entry 127's
       slip; PATCH 2.46 promised "just without distances"). `format_part_block` now leaves the
       distance out when no `_distance_gm` key exists (no location), and keeps "distance
       unknown" for a location UEX couldn't measure from.
     - Not changed, by the owner's call: LOGIC-2 (Budget's gun floor is DPS only) waits for
       research on whether the 5% band is wide enough given real armor thresholds.
     - Tests in `tests/test_ship_loadout.py` and `tests/test_ship_part_display.py`; 6
       mutations, all caught.
135. **A recommended gun must hurt a heavy fighter; Budget's gun must beat stock head to head.**
     The owner asked for research on what players use for PvP and PvE, and whether the 5% DPS
     band (entry 123) was wide enough before changing Budget's gun floor (audit LOGIC-2, left
     open in entry 134).
     - **Finding:** since 4.7, a projectile below the target armor's deflection threshold does
       nothing to its armor or hull. The live wiki (4.10.1, `armor.deflection`) puts heavy
       fighters (Hurricane, F8C, Scorpius, Vanguard Warden) at 54 physical and 29-40 energy
       per projectile. The S3 Mantis GT-220 (853 DPS, 32 physical a round), the top S3 gun on
       DPS once scatterguns were out, did nothing to any of them; the S1 YellowJacket (8 a round) bounces off
       even a Gladius. The band was the right width as a tiebreak, the wrong tool for this.
     - **The owner's call:** gate at heavy fighters (`ARMOR_REFERENCE = {"physical": 54,
       "energy": 40}`). `beats_armor` checks each damage type's share of one shot, per pellet
       (`modes[0].pellets_per_shot`), at or above its threshold; types aren't added up. It
       returns None when the wiki gives no per-type damage, and such a gun isn't held back.
       `gun_at_least_as_good` checks the gate after the scattergun rule and before the band;
       `_rank_guns` ranks every gun that gets through ahead of every one that doesn't, the
       band applying within each group.
     - **Budget (the owner's call, "band + no DPS loss"):** a gun upgrade must beat stock head
       to head (`gun_at_least_as_good` both ways, gate included) and have at least stock's
       DPS. So Budget keeps the Gladius's stock Mantis (the M5A gets through but has less DPS)
       and now buys a gun with the same DPS that hits harder: the Avenger Titan's nose gets
       the AD4B (1,266.0 DPS, 84.4 alpha) over the stock Revenant (1,266.0 DPS, 63.3), which
       the old strictly-more-DPS floor never offered. A stock scattergun is still replaced by
       any gun.
     - **The line says why:** when the gate decided (the pick gets through, stock doesn't), the
       stat reads "(was 853 DPS / 32 alpha stock, which can't get through heavy-fighter
       armor)", so a lower-DPS pick doesn't look like a mistake.
     - **Live (read-only, real UEX + wiki), before and after:** every profile, Budget
       included, used to swap the Avenger Titan's and the Gladius's S3 wing guns (stock
       Omnisky IX / CF-337 Panther, both of which get through) for the Mantis, and keep the
       Gladius's stock nose Mantis. Now the wings get the M5A Cannon (684 DPS, 410 energy a
       shot) in all four profiles, and the Gladius's nose gets it in Balanced, Stealth and
       Tank, with the note; Budget keeps the nose Mantis.
     - Re-check `ARMOR_REFERENCE` with the gun rules after the combat patch (ROADMAP.md).
     - Tests in `tests/test_ship_loadout.py`; 9 mutations, all caught.
136. **The item and blueprint lookups answer in Discord's layout components: shared facts
     said once, crafting behind its button.** The owner's presentation pass (2026-10-03):
     "make the messages look much easier on the eyes", one section at a time, mockups first.
     They chose the lookups (`/ingame-item-finder` 23 uses, `/blueprint-search` 14, from
     `command_usage_by_user` on the Pi). The canvas showed today's real reply against three
     options each, then the R97 Shotgun's 30 contracts. The owner picked C, the
     layout-component version, for both.
     - **Layout components** (discord.py 2.6+'s `LayoutView`): a `Container` with the embeds'
       blurple accent, holding `TextDisplay`s (full markdown: `##`/`###` headings, `-#` small
       print, lists), `Separator`s, a `Section` that puts a button beside its text, and
       `ActionRow`s. The whole message is the view, so no `content` or embed goes with it.
       Discord's limits are 40 components (discord.py raises `ValueError`) and 4,000 characters of
       text (`content_length()`). There are no columns, so the mockup's side-by-side nearest and
       cheapest stack instead.
     - **`BotLayoutView`** (`bot/discord_ui.py`) shares BotView's behaviour through
       `_BotViewBehaviour`. `grey_out` now walks nested children (`walk_children`), since a
       layout's buttons sit inside its container. The every-view tests (`tests/bot_views.py`,
       `test_failed_interactions.py`) cover layouts too: a `LayoutView` isn't a `View`.
     - **`/blueprint-search`:** `summarize_contracts` (`bot/uex/blueprints.py`, replacing
       `group_line`) says once what every contract shares. One lead sentence carries the most
       common pool and reward chance ("Each always grants one of the 10 blueprints in its pool
       unless noted; the odds of getting this one aren't published." - still never a
       per-blueprint figure), plus the star system when every contract agrees. Per giver with two
       or more contracts, it gives one rank, one system, or all illegal. Each contract keeps a
       bold title over a small line of what differs: its rank, rep (now with commas), and an
       odd pool or chance. Dropped: the blueprint id, the build number (now "game 4.10.1") and
       "x2 variants" (internal variant ids). The R97 Shotgun went from 4,513 to about 2,400
       characters.
     - **Crafting details** (the owner's call): out of the reply. A "Crafting" line sits beside
       the Configure crafting button, which shows the full recipe (materials, quantities scaled
       to the copies, stat changes); it reads "Crafting N copies" for more than one.
     - **Fit:** the layout goes only when the whole list fits; otherwise the existing text pages
       go, in the same new wording, with "Showing X of Y contracts". A refused or oversized
       layout falls back to the same text. On a copy of the 2026-10-03 snapshot, all 679
       blueprints fit: the most text was 2,985 characters (Parallax Rifle Battery) and the most
       components 32 (R97 Shotgun Magazine, 46 contracts from 9 givers).
     - **`/ingame-item-finder`:** a header with the shop count and origin, then the answer
       first: "Nearest", and "Cheapest" (the nearest shop at the lowest price, naming its system
       when it isn't the player's). Then each system's shops. When every shop in a system
       charges the same, the price (and a shared vendor) goes in the heading once and the shops
       share a line: Pyro's ten P4-AR shops at 4,138. Prices drop the repeated "aUEC" and
       distances drop the ".0". `format_item_listing_line` gives way to `item_header`,
       `highlights_block`, `system_block`, `item_footer` and `distance_text`. Shop lines stay
       proportional text, never a monospace table (the truncated-place bug, kept as a test).
     - Not yet seen in Discord: no local bot run (the dev guild is shared with the Pi), so the
       first real use is the smoke test. Rendered offline from real data (a copy of the Pi's
       backup, live wiki and UEX reads) before shipping.
     - Tests in `tests/test_blueprints.py`, `test_blueprints_cog.py`,
       `test_blueprint_crafting_cog.py`, `test_item_finder.py`, `test_expired_views.py` and
       `test_failed_interactions.py`. 22 mutations, all caught. One was caught only by
       accident (one button row for six buttons) and now has its own test.
137. **`/blueprint-search`: the star system stands out at the top, or sits beside each giver.**
     The owner's first look at entry 136 live (R97 Shotgun): "some dont say what system they
     are in". "All in Nyx" was there, but in the small grey print, where they missed it.
     - **The owner's call:** when every contract is in one system, it stays at the top but on
       a line of its own at full size, in a grey tag ("Every contract is in `Nyx`.": the inline-
       code highlight of the item-finder mockup they pointed at). Otherwise each giver whose
       contracts share one system has it beside the name ("### Bit Zeros · Nyx · 1 contract"),
       even for a single contract. A giver whose contracts differ keeps the system on each line.
     - `GiverContracts.system` (`bot/uex/blueprints.py`) carries it; `contracts_header` writes
       the tagged line ("The contract is in ..." for one contract, "`Nyx` and `Pyro`" for
       several systems). The giver-level system used to go in the giver's small-print line,
       only for 2+ contracts.
     - Mocked up from real output before shipping (R97 Shotgun, Monde Arms Delta Camo,
       Pembroke Helmet). Seen there, but not changed: some wiki missions carry an unfilled
       title placeholder, "[Contractor|RecoverItemTitle]" (Bit Zeros, Dead Saints).
     - Tests in `tests/test_blueprints.py`; 8 mutations, all caught.
138. **`/multi-stop-route` is laid out with layout components, each leg with its own warnings.**
     The second section of the message presentation pass (ROADMAP), and the command with the
     most players. Mocked up from real output first: today's reply, three options, then option
     B in full against the busiest of 120 real routes (12 ships, no budget and 250K, 5 routes
     each: 11-17 warning lines, most 17). The owner picked the C2 Hercules board: "warning per
     leg seems like a way better choice over putting them all at the bottom".
     - **What a route page says** (`multi_stop_blocks` in `bot/uex/route_presentation.py`): a
       summary (profit, ROI, investment, revenue, distance, confidence), a section per leg,
       then the small print. A leg lists its cargo with what limited each load and its market
       status in small print, the leg's investment, revenue, profit and distance in small
       print, then its ⚠️ lines at full size: system crossings, cargo risk, price outliers, and
       each station's limits and stale data.
     - **Said once, by name:** a station's own facts (container size, no dock, player-owned,
       stale data, a cargo center) come under the first leg that stops there. The old list said
       "Leg 2 Destination" and "Leg 3 Origin" for the same station and repeated them.
     - **The owner's cuts:** refuel and repair aren't listed (a cargo center still is), every
       leg shows its own profit, and the footer is "Prices can change before you arrive", plus
       "the cargo split is approximate" only when it is, and the options in force (budget,
       filters, capital-ship access). Dropped: "Collected UEX data + live UEX distance" and
       "warnings do not change profit ranking".
     - **Paging** (`bot/route_pages.py`): `RouteLayoutPagesView` pages the layout the way
       `RoutePagesView` pages embeds; `RoutePaging` holds what both share (only the player who
       ran it pages, anyone tracks, a refused page shows as its text, buttons grey out after 15
       idle minutes). `layout_pages` sends a route over Discord's 4,000 characters as text
       pages, and if Discord refuses the layout the routes go out as text pages through the
       classic view. Real routes use about 1,500-1,700 characters and 15 of 40 components.
     - `cargo_item_notes` and `terminal_limit_notes` split out the pieces of
       `cargo_item_warnings`/`terminal_practical_notes`, whose lines for every other route
       command are unchanged; `system_crossing` likewise under `travel_warning`.
       `LAYOUT_TEXT_LIMIT` moved to `bot/discord_ui.py`, shared with `/blueprint-search`.
     - Only `/multi-stop-route` changed. `/best-route`, `/top-routes` and `/mixed-routes` still
       send embeds, with refuel/repair and the old footer.
     - Tests: `tests/test_multi_stop_layout.py` (new), layout paging in
       `tests/test_route_pages.py`, and the multi-stop tests in `tests/test_route_send_shape.py`
       moved from the embed to the layout. 12 mutations, all caught.
139. **Track this route copies the route into its thread again (`/multi-stop-route`).** The
     owner, tracking a route right after entry 138 deployed: "it doesnt copy the whole route
     to the thread anymore". `start_tracking` (`bot/cogs/route_progression.py`) copied the
     route by re-posting `interaction.message.embeds[0]`, the embed of the message the button
     was on; the layout message has no embed, so the thread started with only "Tracking ...".
     - **Missed before deploying:** the pre-deploy check of tracking looked at how the thread
       is created, not at everything `start_tracking` reads from the clicked message. A
       message's format is an input to anything that reads the message back.
     - **Fix:** the button hands over the page showing (`start_tracking(..., page=page)` from
       `RoutePaging._track`), and `_post_route_copy` posts it as it was shown: a layout page
       as a layout without the paging buttons (`route_copy_view`, sharing `route_container`
       with `RouteLayoutPagesView`), an embed page as its embed, a text page as text, and a
       page Discord refuses as an embed or layout as its text. Without a page it keeps the old
       embed copy. The other route commands' threads are unchanged, except a page shown as
       text after Discord refused its embed now gets copied too (it used to get nothing).
     - Tests in `tests/test_route_progression.py`, one through the real Track this route
       button on a layout page; 4 mutations, all caught (the original bug among them).
140. **Configure crafting (`/blueprint-search`) is a layout: a section per material, then "Your
     craft".** The owner, on the Parallax Energy Assault Rifle: "we need to make this look nicer".
     Before anything was picked, every stat said "requires known quality / supported curve" and
     every total "unavailable", under the blueprint's raw id; the menus reset to their placeholder
     after each pick, so nothing showed what was chosen.
     - **Mockups first** (real recipes, nothing picked and after picking): today, A (material by
       material), B (result first), C (a table). A and C tied; the tie-break boards (the R97
       Shotgun, whose Frame and Stock both move recoil, and phone width) showed C's table wrapping
       on a phone (Discord wraps code-block lines), and the owner chose A.
     - **What it says** (`Recipe.layout_blocks` in `bot/uex/blueprint_crafting.py`): a header (no
       blueprint id; game version in small print), then each material with its amount (1 item, not
       "1 items"), its quality, and what that does. Unpicked, each stat shows its range across the
       qualities on offer ("11% worse at 363 → 40% better at 1000"); picked, its effect. Stats
       sharing one curve are one line ("Recoil (smoothness, handling, kick)"). "Your craft" gives
       the totals once every quality they depend on is picked, else "Pick every quality to see
       it" with the best possible; "Best possible" only when every stat improves with quality,
       otherwise "At top quality". Changes are whole percents, "better"/"worse"
       (`describe_change`); a stat whose curve the bot doesn't compute (value segments) says its
       exact effect isn't published, never a made-up number.
     - **Menus** (`QualitySelect`): each option says what that quality does ("Tungsten 858 —
       Recoil 29% better", `quality_choice_label`) and the pick stays shown.
     - **Views** (`bot/cogs/blueprint_planner.py`): `CraftLayoutView` is the reply;
       `CraftConfigView` sends the same text as a plain message when the layout doesn't fit or
       Discord refuses it. `_CraftConfig` holds what both share (picks, menus and their pages,
       the button, now "Add to shopping list"). `Recipe.lines` and `format_modifier` are gone.
       Real recipes are small (a 20-recipe sample: 2-4 materials, at most 6 stats, no "choose one"
       groups); the Parallax uses 645 of 4,000 characters and 18 of 40 components.
     - Tests in `tests/test_blueprint_crafting.py` and `tests/test_blueprint_crafting_cog.py`
       (the paging tests now run against both views); 9 mutations, all caught.
141. **`/command-usage` shows other players' usage, most used first, and who ran it.** The
     owner, on the old report: "this is a bit confusing ... take the mess at the bottom out and
     just put real usage by users other than me at the focus".
     - **What was wrong.** A monospace table led with the 15 *least*-used commands (all 0 real
       uses, each with the owner's own count), then a list of every command never run. It
       passed 1,900 characters, so the cut fell before "Most used", the one section that
       answered the question. The owner never saw it.
     - **What it says now** (`usage_report`, `bot/cogs/diagnostics.py`): a plain message. A
       heading, then how many players, uses and commands, then each command other players
       ran, most uses first (a tie goes to the most recent). Each line gives its uses, the
       last day it was used and who ran it: one name, or up to four with their counts and
       "+N more". The commands nobody else has run are one count, not a list. A retired
       command's usage is one small line. No owner counts anywhere.
     - **Data** (`Database.get_real_command_usage`): every (command, user) row except the
       owner's, in one query. A row from before usernames were tracked borrows the same
       player's name from another row: the unnamed `/multi-stop-route` use is الوافل [STD].
       The `command:` drill-down (links to each player) is unchanged.
     - Names are the players' own text: mentions and markdown escaped, wrapped in Unicode
       isolates (U+2068/U+2069) so a right-to-left name doesn't reorder the line, and sent
       with no mentions allowed. The report stops adding commands before 1,900 characters and
       says how many it left out.
     - On the Pi's data (2026-10-06): 5 players, 23 uses, 8 of 66 commands; `/multi-stop-route`
       leads with 9 uses from 3 players. Usage figures quoted earlier this session counted
       the owner's testing: `/blueprint-search` and `/ship-parts-finder` have no use by
       another player.
     - Tests in `tests/test_command_usage.py`; 10 mutations, all caught.
142. **`/ship-loadout` is a layout: the total up top, then "Upgrades", then "Keeping stock".**
     The next section of the message-presentation pass, picked by real usage (entry 141: the
     most-used command not yet redone; `/ship-parts-finder` has no use by another player).
     - **Mockups first** (real data, 2026-10-04, the Cutlass Black and the Polaris as the
       stress case): today, A (by kind, slot by slot), B (a shopping trip, by place), C
       (compact, before → after, shops in a list at the end). The owner picked C with each
       part's shop under it rather than in a list, and the Polaris the same way.
     - **What it says** (`bot/uex/ship_loadout.py`): a header (ship · profile, the profile's
       blurb, any wiki notes, then "**1,950,910 aUEC** for 12 parts · ⚡ 20 power pips",
       `summary_line`). "Upgrades" (`upgrade_entry`): the slot → the part · its price, the
       figure the profile chose it by as `before → after` in grey tags (`stat_change`; a figure
       that didn't change is said once, "1,266 DPS"), the armor-gate or stock-unknown note, and
       its shop in small print. "Keeping stock" (`kept_sections`): each reason said once over
       the slots it covers; slots with the same stock part, figure and reason are one line
       ("4x S10 Torpedo"). `pick_line`, `total_line`, `paginate_lines`, `stat_vs_stock` and
       `PowerTotal.line` are gone (`PowerTotal.text` replaces the last).
     - **Projectile speed** is shown on every gun beside DPS and alpha (`projectile_speed`,
       "`1,480 → 1,184` m/s"), the owner's ask: "velocity is a pretty important stat for
       weapons". Shown only, never ranked by - the owner's pick of three (show it; a tie-breaker
       inside the 5% DPS band; a speed floor) after seeing the M5A replace the Panther with
       rounds 20% slower. Compared figure by figure, so a stock gun with no speed on the wiki
       still gets its DPS and alpha compared.
     - **A wording bug fixed on the way:** the header said "ties go to the cheaper part", but
       `rank_candidates` breaks ties on a shield's regen, then the tougher component, and only
       then the shop - the Balanced Cutlass got the 172,800 Snowpack over the 44,000 IceDive,
       both 46 cooling segments. It now says "ties go to the tougher part, then the cheaper one"
       (or "then the shop nearest X").
     - **Views** (`bot/cogs/ship_parts_finder.py`): `_Loadout` holds what both share (picks,
       paging, profile switch, Add all, idle). `LoadoutLayoutView` is what's posted: the blocks
       in a green container, the idle note under it when idle, the profile buttons, then Add
       all, Done and the page buttons. `LoadoutView` is the same loadout as plain text, sent
       when Discord refuses the layout (`as_text`, same profile). Pages are built by
       `paginate_loadout` to each view's budget (3,800 characters laid out, 2,000 as text);
       the Polaris used to take 2 pages and now takes one (1,154 characters, 14 components).
     - Tests in `tests/test_ship_loadout.py` and `tests/test_ship_loadout_command.py`; 14
       mutations, all caught. Rendered offline from live wiki/UEX data for the Cutlass Black
       (Balanced, Budget), the Polaris and the Gladius (Stealth): matches the approved board.

143. **`/blueprint-search material:` lists what an ore or mineral crafts.** The owner's ask
     (2026-10-07): "ask what a certain ore/mineral is used to craft and then it lists the
     blueprints". Settled with the owner before building, from real-data mockups of Aslarite
     (266 blueprints, all armor), Hadanite, Quantainium and Tungsten:
     - **An option, not a command:** `material:` on `/blueprint-search`, beside `blueprint:`
       (now optional); exactly one of the two, or an ephemeral note saying so. Autocomplete
       lists the materials most-used first ("Tungsten · 113 blueprints").
     - **Only blueprints a player can get:** one a stored contract awards (`blueprint_pool_
       entries`) or one unlocked by default (8 on 4.10.1: the S-38, the P4-AR, their
       magazines and the Field Recon Suit). The wiki lists 1,606 blueprints; 917 have neither
       and are left out. Why they exist is an open question the owner wants answered later.
     - **The reply** (`bot/material_pages.py`, `MaterialUsesView`): a header with the count per
       category, a button per category (Armor, Guns, Ship parts, then Other) so any category
       is one click away, then that category 20 to a page with a menu to pick from. Armor is
       folded into sets by name (the piece words stripped: "ADP-mk4 Helmet Woodland" is set
       "ADP-mk4 Woodland"), each colour its own set even though that's crowded, as long as it
       pages; picking a set shows its pieces as buttons (the owner found two menus felt "locked
       into it"). A ship part says what it is ("Agni · quantum drive"). No amounts or stats:
       "keep it simple just what that material is used for".
     - **Picking a blueprint** answers the click by redrawing (the menu resets, so it can be
       picked again), then sends that blueprint's usual `/blueprint-search` reply as a new
       message, found by uuid (`Blueprints.open_blueprint`), so it continues into Configure
       crafting and Mine. A default blueprint has no contract: its reply says it's unlocked by
       default and still offers Configure crafting. Only whoever ran it can click; idle 15
       minutes, it greys out with a note. If Discord refuses the layout, every category goes
       as text pages (`text_listing`).
     - **Data:** the wiki's `/blueprints` listing (`WikiApiClient.get_blueprints`, 9 requests at
       200 a page; the mission crawl became the shared `_crawl`). It's its own snapshot -
       `blueprint_recipe_state`, `blueprint_outputs`, `blueprint_materials`, replaced whole by
       `replace_blueprint_recipes` - synced by `sync_recipes` in the same 12h loop as the
       contracts but in its own try/except, with the same checks (game version unchanged and
       under a week old skips it; rows of another version or a count under the plausible share
       of the last one are refused). Whether a blueprint can be got is decided when it's read
       (`get_material_uses`), against the contracts stored then. First use syncs whatever is
       missing. Sorting and wording are pure, in `bot/uex/blueprint_materials.py`.
     - **Real data:** every page of all 37 materials, every category, with a set picked, fits
       Discord's layout limits (the largest is about 1,000 characters and 15 components;
       limits 4,000 and 40). The largest set has 5 pieces (Testudo), one button row.
     - **A pre-commit audit** (an Opus subagent, read-only) found nothing serious; fixed from it:
       the whole list is checked against the layout limits before it's sent (`fits`: every
       category's every page, with its biggest set picked), so a click can never reach a page
       Discord refuses - a list that wouldn't fit goes as text from the start; a failed
       on-demand recipe sync isn't retried by every query for 10 minutes (each try is ~9
       requests; the loop retries anyway); blueprint ids are lowercased like the contracts';
       a material spelt two ways is one autocomplete entry; "Did you mean" names are
       markdown-safe; and a contract blueprint opened while the contract data is unavailable
       says so instead of "no contract awards it". Kept as is: a material that's one choice
       among alternatives in a recipe counts as "used in".
     - Tests in `tests/test_blueprint_materials.py` (25); 16 mutations before the audit, 15
       caught - the other only moved the recipe sync inside the contracts' try on the success
       path, which changes a log line and nothing else.

144. **Configure crafting reads ship parts' stat curves, given in straight-line parts.** The
     owner, on the FR-86 shield (2026-10-07): "your craft doesnt seem to work on this one" -
     every material said "the exact effect isn't published", and "Your craft" said "Pick every
     quality to see it. At top quality:" with nothing after, though every quality was picked.
     - **Why:** the wiki gives most ship parts' curves in parts (`value_segments`): Integrity
       x0.8 at 0 to x1.0 at 500, then x1.0 at 501 to x1.2 at 1000, and `quality_range`/
       `modifier_range` describe only the first part. `modifier_at` refused anything with
       parts ("never invent a linear curve"), right not to read the first part as the whole
       curve but wrong to give up: each part is itself a straight line. On a 55-blueprint
       sample across every type, 41 of 70 ship-part stats came in parts (35 as 0-500/501-1000);
       no gun or armor stat did.
     - **Now** (`bot/uex/blueprint_crafting.py`, `_segments`): a curve in parts is read part
       by part - exact, not a guess. A part that overlaps another or lacks a figure leaves the
       stat unpublished, as before; so does any other curve kind, e.g. power plants' Power Pips
       (`linear_integer_additive`, every part x1 → x1: the wiki doesn't say how many pips a
       quality adds). Ranges are shown across the whole curve (`_quality_span`). The FR-86 at
       947/1000/1000: Integrity 18% better, Max. Shield Strength 21% better (x1.1 x x1.1).
     - **"Your craft"** only asks to pick every quality while one isn't picked; once all are,
       a stat with no published effect says so ("Power Pips: the exact effect isn't
       published"). A "Best possible"/"At top quality" line is never left empty. A material
       offered at one quality says its effect once ("10% better at 1000"), not "10% better at
       1000 → 10% better at 1000".
     - Tests in `tests/test_blueprint_crafting.py` on the real FR-86 and DuraJet responses
       (`tests/fixtures/blueprint_crafting_shield.json`, `..._power_plant.json`); 4 mutations,
       all caught.

145. **Server anniversaries: a DM and a post on the day, and at the time, a member joined.**
     The owner's idea (2026-10-14), to bring people back to the server - "getting people to stop
     by in general not just use the bot". Star Tech Dynamics has 355 members (365 with bots); 148
     were past their first year and most joined in 2025-2026, so it grows fast.
     - **The owner's decisions:** a DM *and* a post in `#stdynamics-bot` that @mentions the member
       (a DM alone reaches one person; the post invites others to say hello); formal, with no push
       to use the bot; "Star Tech Dynamics" in full, never "STDynamics" (the bot's own name); sent
       at the member's own join time of day, since members are all over the world. The join date
       is a Discord timestamp, so each reader sees it in their own time zone.
     - **How** (`bot/cogs/anniversaries.py`, pure timing/wording in `bot/uex/anniversaries.py`): a
       check every 5 minutes over the channel's guild's members; one is due from its moment
       (same month, day and time; 29 February on 28 February in other years) for 24 hours, so a
       bot that was down still sends it the same day. Each anniversary is claimed in
       `member_anniversaries` before anything is sent, and its DM and post are tracked apart
       through bot/delivery.py's outcomes: a temporary failure is tried again on the next check, a
       refusal (DMs closed) isn't, and one part failing never holds up the other. Bots, members
       under a year, and members who opted out (`anniversary_opt_outs`) get nothing. The post
       pings only that member. "Stop anniversary messages" under the DM (and "Turn them back on"
       in its reply) are DynamicItems, so they work after a restart.
     - **Needs the Server Members intent** - the bot's first privileged intent (audit MSG-14 had
       turned them all off). Switched on in the Developer Portal by the owner on 2026-10-14
       before this deployed; without it Discord refuses the connection at startup. README step 3
       says so; `tests/test_honest_labels.py` now checks it's the only one.
     - **`/anniversary-preview`** (owner-only, hidden from `/intro`): DMs the owner their own
       anniversary message and shows the channel post privately, with the next three
       anniversaries.
     - Tests in `tests/test_anniversaries.py`; 11 mutations, all caught. Real join dates read
       once over the API to check the timing: anniversaries fall on 86 days a year, at most 6 in
       a day (22 June), at all hours.

146. **A welcome DM for new members.**
     The owner's idea (2026-10-14), the second step after anniversaries (entry 145): "nothing
     welcomes and no onboarding at the moment". Each member who joins Star Tech Dynamics gets one
     short DM: a welcome, six commands with a line each, and the bot's channel.
     - **The owner's decisions:** a DM only (no channel post); no pointer to `/intro` - "just let
       them get started and something useful and don't overload them"; `/where-to-mine` and
       `/ship-parts-finder` ("in case people want to compare parts") among the six. The others
       are the commands other players use most (`/multi-stop-route`, `/ingame-item-finder`,
       `/ship-loadout`; `/command-usage` with the owner left out) plus `/blueprint-search`. "Star Tech Dynamics" in full, as everywhere.
     - **How** (`bot/cogs/welcome.py`, wording in `bot/uex/welcome.py`): sent from
       `on_member_join`, for the server `#stdynamics-bot` is in only, never to bots. If the
       server ever turns on membership screening, a member still accepting the rules
       (`member.pending`) is welcomed from `on_member_update` once they accept, so the channel
       it names is one they can open. Each welcome is claimed in `member_welcomes` (one row per
       member, ever) before it's sent, so a rejoin, a restart or a second event never sends it
       twice. bot/delivery.py's outcomes decide the rest: a temporary failure stays 'pending'
       and a 10-minute loop tries again for a day; a refusal (DMs closed) is 'skipped' and never
       retried. Members already in the server don't get it - only joins from the deploy on.
     - **`/welcome-preview`** (owner-only, hidden from `/intro`): DMs the owner the welcome.
     - Tests in `tests/test_welcome.py`. 7 mutations: 6 caught; the seventh was a guard in the
       retry loop for members still pending, which can't happen (a row exists only once they've
       accepted, and Discord never sets `pending` back), so the guard was removed.
     - **The server's places first** (2026-10-30, PR #143): once the owner added #👋welcome,
       #📅events, #📜rules, the role panels and Onboarding, the DM opens with four bullets - say
       hi in #👋welcome, ops in #📅events, roles in Channels & Roles or #🙋‍♂️pick-your-roles🙋‍♂️,
       the rules - then the same six commands. The owner picked this from three layouts (the
       others cut the command descriptions). It arrives after the rules are accepted, so #📜rules
       is for looking back. ~700 characters. The four channel ids live in `bot/uex/welcome.py`;
       the role picker imports `WELCOME_CHANNEL_ID` from there.

147. **`/ship-loadout` shows a gun's fire rate.**
     The owner's ask (2026-10-14): "add the fire rate to all the weapon stats". `/ship-parts-finder`
     already listed rpm (`ship_part_display._weapon_stats`); `/ship-loadout`'s gun lines didn't.
     `shown_stat` (`bot/uex/ship_loadout.py`) now adds it between alpha and projectile speed
     ('1,266 DPS / 84.4 alpha / 900 rpm / 1,332 m/s', the parts finder's order) through a new
     `fire_rate` (`vehicle_weapon.rpm`), so an upgrade line compares it with the stock gun's
     (`` `60 → 750` rpm``), says it once when unchanged, and shows it alone when the stock gun
     has none. Shown, never ranked by.
     - **Crowding, checked on real data at the owner's request:** the 8 longest gun names on the
       wiki, rendered as upgrade lines. The name sits on its own line, so it's unaffected; the
       stats line grows about 18 characters (around 56 to around 74): one line on desktop, two
       on a phone as before. The longest, with the heavy-fighter armor note, goes from 99 to 116.
       The Polaris stays one page (about 1,150 characters of about 3,800).

148. **A sell count UEX leaves out is unknown, not zero (sellability ratings).**
     Found from the owner's question (2026-10-17): why Ouratite "all of a sudden dropped to 0" in
     the digest's Biggest Rating Shifts, alongside V801-12, Aslarite and Gold.
     - **Cause:** `/marketplace_trends` sends null, never 0, for an empty count (425 of 500 items
       had a null buy count, every one with no buy postings). From 2026-10-16 12:00 UTC it also
       sent a null sell count for 18 items that were plainly still being sold: Ouratite had 27
       unexpired, not-sold-out sell listings from about 30 sellers on `/marketplace_listings`,
       one added that day; Lindinium 43 sell rows, Gold 25. `extract_item_activity` turned null
       into 0 sellers, and `compute_liquidity_score` scores no sellers 0 - a guard on the
       division, never a judgement that the item won't sell. Deal counts didn't move.
     - **Not new:** the Pi already had false zeros from 2026-10-03 (2,004 hourly snapshots over
       25 items by 2026-10-17; 30 items rated 0).
     - **Fix (the owner's pick of two):** a null sell count is unknown (`sell_count_unknown`,
       `bot/uex/marketplace.py`): `update_liquidity_scores` doesn't rescore the item, so it keeps
       its last real score and isn't reported as a mover, and logs which items. The other option,
       counting `/marketplace_listings` ourselves, was declined: ~14 more calls an hour, and its
       count doesn't match trends' (47 rows against trends' 20-21 for Ouratite), so the items
       would jump instead. Older rows built without the key keep their total-listings fallback.
     - **Repair** (`Database._repair_unknown_sell_count_scores`, every startup, a no-op once
       clean): a stored row with no sell listings and a 0 score can only have come from a null,
       so each such current rating goes back to its last real snapshot (with that snapshot's
       hour as last_updated), one with none left in the 7 days kept is removed as unrated, and
       the false snapshots are deleted. Dry run on a copy of the Pi's database (SQLite 3.40.1):
       15 restored (Ouratite 67.41, V801-12 68.14, Aslarite 64.58, Gold 56.63), 15 removed, 2,004
       snapshots deleted.
     - Such an item's rating stays frozen until UEX sends the count again; its "last updated"
       says how old it is.
     - Tests in `tests/test_liquidity.py`; 9 mutations, all caught.

149. **Voice-activity ranks, replacing Arcane's levels.**
     The owner's ask (2026-10-26): ranks from time in voice, with SC-themed names, rank-up
     announcements, `/rank` and weekly/seasonal leaderboards, 2x in the Ops channels, a daily cap,
     tracking that survives a restart - and only minutes in voice, never audio.
     - **The owner's decisions:** the ladder Cadet 1h, Crewman 5h, Specialist 15h, Petty Officer
       35h, Officer 75h, Lieutenant 150h, Commander 300h, Captain 500h, Admiral 1,000h of ordinary
       voice (1 XP a minute); Arcane's Level 1-5 roles aren't carried over (everyone starts at 0);
       rank-ups post in `#stdynamics-bot`; and a second ladder for ops attended (Operator 5,
       Veteran Operator 15, Op Specialist 40, Wing Commander 100), picked over plain 2x XP and over
       a ladder of minutes in Ops: an op is an event, and idling alone in an Ops channel doesn't
       make one.
     - **How** (`bot/cogs/voice_ranks.py`, pure rules in `bot/uex/voice_ranks.py`): once a minute
       the cog reads every voice channel's members from discord.py's cache, which voice state
       events keep current (the Guild Voice States intent is in `Intents.default()`, so nothing
       to switch on). A minute counts with 2+ members who aren't bots or deafened (muted counts:
       people listen in on ops), never in the AFK channel, 2 XP in the Ops category
       (`OPS_CATEGORY_ID`, so a new Ops channel counts without a code change), up to 5 hours a UTC
       day (`voice_daily`). Reading state each minute rather than timing sessions from events
       makes a restart nothing to catch up on: the next minute sees whoever is in voice. TempVoice's
       channels count like any other.
     - **Ops:** 3+ counted people across the Ops channels together (one op even when squads split
       across channels) for 30+ minutes; it ends after 5 minutes in a row below 3, so a dropped
       connection doesn't split it; you attended if you were there for half its minutes. The op
       in progress is saved every minute (`voice_op_session`, timed by the cog's own clock); after
       a restart it carries on, or, if the bot was down past the 5-minute grace, it's counted as
       ended when last seen. Every op and its attendees are kept (`voice_ops`,
       `voice_op_attendance`).
     - **Roles and announcements:** the 13 roles are created by name when first needed - the bot
       needs Manage Roles, with its own role above them (the owner adds this; README step 4 says
       so). Each person holds one rank and one op rank. A rank-up is claimed in `voice_members`
       (`claim_voice_rank`) before it's announced, so it's announced once; without Manage Roles
       it's still announced. Roles are put right every 30 minutes, quietly.
     - **Commands:** `/rank [member]` (rank, progress, voice time, this week, ops attended, and a
       line saying audio is never read) and `/rank-leaderboard` (this week from Monday, this
       season - calendar quarters - all time, or ops attended); top 10 still in the server, plus
       your own place.
     - Not done: the fleet bot tie-in (top ship on the leaderboard) waits on where that bot's
       data lives.
     - Tests in `tests/test_voice_ranks.py`; 12 mutations, all caught (one only after a test that
       an op rank isn't announced again at every later op).

150. **Veteran roles, the next event in the anniversary DM, and welcome backs.**
     The owner's asks (2026-10-29): a veteran role when the anniversary message goes out, named
     in it "if it's not too tacky"; a line pointing the member to the next event ("Come fly with
     us Saturday at 8 CT", not that exactly); and a welcome back for anyone who speaks or joins
     voice after 30+ days away. At the time 152 of 387 members were past a first anniversary;
     only the 8 whose anniversary fell after the feature went live (2026-10-14) had had a message
     - all 8 sent, DM and post.
     - **Veteran roles** (`bot/cogs/anniversaries.py`): one per year, "1-Year Veteran", "2-Year
       Veteran"..., each replacing the last (the owner's pick over a single "Veteran"), created by
       name when first needed (Manage Roles, on since voice ranks). Given as the anniversary is
       sent; the DM says "🎖️ You've earned the **N-Year Veteran** role." and the post "...and is
       now a **N-Year Veteran**". `sync_veteran_roles` (every 6 hours and at startup) gives everyone
       theirs quietly - so the 152 got theirs when this shipped, the owner's pick over waiting for
       each one's next anniversary - and repairs a failed change. A role failure never stops the
       message. Members who pressed "Stop anniversary messages" still get the role.
     - **The next event:** the server runs recurring Discord scheduled events (Mining Mondays,
       Contested Tuesdays), so the DM's last line is read from them (`next_event_line`, pure in
       `bot/uex/anniversaries.py: event_line`): the event on now, else the soonest to come, linked,
       with a Discord timestamp so each reader sees their own time - not a fixed "8 CT". No line
       when nothing is scheduled. DM only; the channel post stays a celebration.
     - **Welcome back** (`bot/cogs/welcome_back.py`): a DM (the owner's pick over a public reply)
       when a member posts or joins a voice channel (not AFK) after 30+ days away: "👋 **Welcome
       back, Nova!** It's good to see you around **Star Tech Dynamics** again." plus the event
       line. Only times are kept (`member_activity`), from message and voice state events the bot
       already gets - Message Content isn't needed or asked for. Written at most hourly per member.
       The new time is recorded before the DM, so one return gets one DM.
     - **Starting from day one** (the owner's pick over starting fresh): the first start reads who
       posted in each readable channel over the last 30 days (authors and times only) plus voice
       ranks' voice days, then marks it done (`activity_seed_state`). Before that, a member with
       no record isn't known to be away; after, no record means unseen for 30 days, and only a
       member who joined over 30 days ago is welcomed back. A channel the bot can't read isn't
       counted, so someone active only there could get one welcome back they don't need.
     - `/welcome-preview message:` previews the welcome-back DM too.
     - Tests in `tests/test_veteran_and_welcome_back.py` (11) and the updated
       `tests/test_anniversaries.py`; 16 mutations, all caught (two only after a test for the
       hourly write limit and for the read never rewinding a newer time).

151. **The role picker: self-serve role panels.**
     The owner's spec (2026-10-30): buttons and dropdowns, not emoji reactions, for four groups -
     Activities (Mining, Salvage, Cargo/Trade, Combat/Bounty, FPS, Exploration, Medical, Racing),
     Timezone (Eastern, Central, Mountain, Pacific, Outside US), Experience (New Pilot, Getting
     There, Veteran) and Pings (Org Events, Patch & Server Status, Free Fly & Events, Joint Ops).
     Discord Onboarding was in the spec as optional; the owner is setting it up by hand, using
     these same roles.
     - **`/rolesetup`** (admins; `bot/cogs/role_picker.py`): every role, plus Mentor, is kept by
       its saved id (`role_picker_roles`), so a rename is fine; else an existing role with the same
       name (any case) is used; else it's created with no permissions, no color, not mentionable.
       Never a duplicate - a second run creates nothing. It warns about a matched role with
       permissions of its own, a role above the bot's (can't be given), and a Mentor it can't ping.
       At the time none of the 21 existed; "miner" and "Combat medic" did and are left alone, and
       "Veteran" is not the "N-Year Veteran" roles (entry 150).
     - **`/rolepanel post channel:`** (admins; a command group, so it reads `/rolepanel post`): four
       messages. Activities is a dropdown where each pick toggles that role - the dropdown can't
       show what each member already has, so "pick exactly these" would silently drop the ones
       they didn't re-pick. Timezone and Experience are buttons, one role at a time (picking
       another swaps it, picking yours removes it). Pings are toggle buttons. Pure rules in
       `bot/uex/role_picker.py`.
     - **Through restarts:** each button's custom id carries its role's id
       (`rolepick:btn:<group>:<role id>`), the dropdown's options carry theirs; both are
       DynamicItems registered in `cog_load`. A pick is acted on only if the id is still one of
       the group's saved roles, so an old or forged panel can't hand out anything else ("This
       panel is out of date").
     - **Each pick:** a private "Added **X**. Removed **Y**." reply, and a line in #staff that
       doesn't ping the member. Picking New Pilot also pings Mentor there - the role is
       non-mentionable like the rest, so the bot needs "Mention @everyone, @here and All Roles"
       (the owner granted it) and `/rolesetup` warns without it.
     - Tests in `tests/test_role_picker.py` (17); 17 mutations, all caught. The test caught a
       one-role group removing a member's role on a pick from outside the group.
     - **Everything on Pings** (the owner's ask the same day, PR #141): a fifth button
       (`rolepick:all:pings`, `EverythingButton`) giving all four ping roles, or taking them all off
       once the member has all four - a button, not a fifth role, so announcements still ping just
       the four. `RoleGroup.everything` turns it on per group; only Pings has it. Panels posted
       before it need posting again to show it. 7 more tests, 6 more mutations, all caught.
     - **Streams & Videos** (PR #142): a fifth ping role, for a member of the server going live or
       posting a video. The bot doesn't announce streams itself - whatever posts them pings the
       role. Everything covers it; the Pings panel wraps to two rows (Discord's 5 per row).
       `/rolesetup` creates it (22 roles); the Pings panel needs posting again to show it.
     - **Onboarding** (same PR, the owner's ask once Discord Onboarding was live with these same
       role ids): roles picked there never pass through the panels, so `on_member_update` (and
       `on_member_join`, in case they're already on) catches picker roles a member gained. A role
       a panel gave in the last `PANEL_GRACE` (15s, an in-memory note per member and role) is
       skipped; the rest wait `BATCH_SECONDS` (5s) so one onboarding is one #staff line, "@member
       picked **Mining**, **Eastern**, **New Pilot** via Onboarding", leaving out any taken off
       again meanwhile. New Pilot also pings Mentor in #👋welcome: "New pilot joined: @member
       (Eastern). Say hi and invite them to the next op." Only the saved picker roles count, Mentor
       excepted - voice ranks, the ops ladder and veteran roles are never picker roles. Staff
       giving a picker role by hand also reads "via Onboarding"; telling them apart would need
       the audit log.
     - **#👋welcome intros:** a member's first post there gets a reply from the bot pinging Mentor
       ("first hello from @member! Give them a reply."), so every intro gets an answer. `welcome_intros` keeps who has posted; the first start reads
       the channel's whole history once (`welcome_intro_seed`), and until then nothing counts as a
       first. Staff (Manage Messages, or Mentor) and Discord's join notices don't count.
       Message Content isn't needed - only the author.
     - **Mentor pings in #👋welcome** (the owner's change before merging): both New Pilot pings -
       the panels' and Onboarding's - and the first-hello reply go to #👋welcome, where the new
       member is; the role log lines stay in #staff. Nobody but Mentor is pinged.
     - **#role-log** (PR #143): the owner keeps #staff for moderation, so every role log line -
       panel picks and Onboarding - goes to a new #role-log (`ROLE_LOG_CHANNEL_ID`) instead.
     - 7 more tests (24 in all), 14 mutations, all caught.
     - **Colors** (PR #146, the owner's ask): a fifth panel, "🎨 Colors - What color do you want
       your name to have in text channels?", ten one-at-a-time buttons, each with an emoji
       (`COLOR_ROLES`: name, color, emoji - Orange, Gold, Green, Teal, Ice, Blue, Purple, Pink,
       Silver, Bronze; no red, the owner's call, since the Star Tech Dynamics role is red).
       Created with their color and no permissions; one renamed or recolored in
       Discord is kept by id, as every picker role is. A name shows the color of the highest
       colored role a member has, so `/rolesetup` moves them right under the lowest voice rank
       role (Operator; none of the 13 rank roles has a color) in one `edit_role_positions` call:
       `color_positions` moves only roles under that one, keeping their order (at a shared
       position the newer role is lower, as Discord shows it), and nothing once they're in place.
       On the live server (read 2026-10-30) a picked color beats Star Citizen (the color of 251 of
       389 names), Path of Exile and every other colored role under the ranks, but not Mod,
       Server Booster or the red Star Tech Dynamics role above them (27 members) - unless the
       owner takes that role's color off. 32 roles. 4 more tests (28 in all), 12 mutations, all
       caught.
     - **Audit fixes** (PR #147, the 2026-10-30 full audit's ROLE-1 and ROLE-2):
       - ROLE-1: every add of New Pilot pinged Mentor, so clicking it on and off pinged Mentor
         again and again (Onboarding answers too). Now once per member ever, shared by the panel
         and Onboarding: `new_pilot_pings` (69 tables), claimed before the ping and released
         (`release_new_pilot_ping`) when the ping didn't arrive, so the next pick tries again;
         `ping_mentor` returns whether it was delivered. Members pinged about before this shipped
         aren't in the table, so each can cause one more ping - accepted, not seeded.
       - ROLE-2: the Activities dropdown answered with a private message and never redrew, and
         Discord clients keep a select's last picks ticked, so picking again toggled the old ones
         off. A pick is now answered by re-sending the panel (`edit_message`, the same options,
         none marked default), then the Added/Removed reply follows privately.
       - 1 more test (29 in all), 3 tightened; 8 mutations, all caught.
     - **Polls** (PR #151, the owner's ask 2026-11-04): a sixth ping role, for new polls. Like
       Streams & Videos, the bot doesn't post polls itself - whoever posts one pings the role.
       Everything covers it; the Pings panel is 7 buttons on two rows. `/rolesetup` creates it
       (33 roles); the Pings panel needs posting again to show it, and Onboarding's ping question
       needs it added by hand if it should be offered there.

152. **Event cards: sign-ups for Discord's scheduled events in #📅events.**
     The owner's ask (2026-10-30): members on phones couldn't find Discord's Events list. Designed
     on a mockup first (the "Event Card Mockup" artifact, real Mining Mondays and Contested Tuesdays
     data), the look the owner liked from another bot, our own version. `bot/cogs/event_cards.py`,
     rules and wording in `bot/uex/events.py`.
     - **A card per occurrence**, from Discord's scheduled events (made in Discord as before; the
       bot follows `on_scheduled_event_create/update/delete` and re-reads every event each 10
       minutes, so nothing is missed while it was down). Posted in #📅events pinging Org Events
       (the role picker's saved role) and nobody else. A message of layout components
       (`discord.ui.LayoutView`, no embed): title linked to the event, its cover picture,
       organizer, description, start in each reader's own time with a countdown, Ready by (15
       minutes before), the voice channel, and "Every week" for a repeating event - never a
       weekday, which Discord keeps in UTC (Mining Mondays at 7:30 PM Eastern is a UTC Tuesday).
       A repeating event keeps its event id; each week is a new card (`event_cards`), never
       posted twice (`event_card_exists`, any state).
     - **Roles** (`/event-roles event: roles:"Miner 6, Hauler 2, Escort 2"`, the owner's pick of
       three ways): stored per event id, so they carry over every week; "none" goes back to one
       Going list with a Join button. A role that's taken away moves its people to "Going - no
       role yet" (nobody dropped); more spots move the wait list up.
     - **Joining**: the role menu (or Join), Maybe (its own button, the owner's change: no spot
       taken, its own list), Leave, Voice (the owner's ask: a big target on a phone) and
       Interested on Discord. A full role puts you on its wait list (`queued` orders it, reset on a
       new role or status); a freed spot moves the first one up with a DM. One lock per card, so
       two clicks can't both take the last spot.
     - **After joining** (private): what you're bringing - your default ship (trading
       preferences), then ships you've brought before (`event_ship_history`), Not sure yet, or
       Another ship... (typed, matched against UEX's ship list; several matches ask which, with a
       button each) - and "Sign me up every time" on a repeating event (`event_regulars`: put on
       each new card in their role and ship; Leave skips one week).
     - **Organizers**: the event's creator, the Event Manager role (1565664577088131234, made by
       the owner), admins or anyone with Manage Events. Start pings the roster with a Join button
       for the voice channel and starts the Discord event (the bot has Manage Events since
       2026-10-30); End closes the card and ends it - for a repeating event Discord then moves to
       the next one, which gets its own card. Started from Discord itself counts the same, and
       only one of the two ever pings (`set_event_card_state`'s guarded update).
     - **Changes**: an hour before, the roster (going and maybe) is reminded once
       (`claim_event_reminder`). A new time pings everyone on the card once; an occurrence whose
       time has passed (or that started) closes quietly when Discord moves on; a cancelled or
       deleted event says so; a card nobody ended closes 12 hours after its start.
     - The owner chose a 30-minute rule for counting who showed up; attendance (who on the roster
       was in the voice channel between Start and End) is the next PR, not this one.
     - On the first start after deploy, every scheduled event already in Discord gets its card
       (Mining Mondays and Contested Tuesdays), each pinging Org Events once.
     - Every view and the ship modal use the bot's own bases (`BotLayoutView`, `BotView`,
       `BotModal`), so a failure still answers the player (`test_failed_interactions`). The
       biggest possible card (10 long roles, 300 people, a 5,000-character description) stays
       under Discord's 4,000 characters and 40 components: the roster gets 2,400, the
       description 800.
     - Tests in `tests/test_event_cards.py` (20); 23 mutations, all caught after two gaps were
       closed (a whole ship name inside a longer one, a reminder claimed twice).
     - **Typed ships, fixed the same day** (the owner: "doesn't seem to put in a ship when i type
       certain ones"; nothing in the log - the bot was answering "I don't know a ship called..."):
       the first version looked for the whole typed text inside UEX's short name, and UEX's names
       aren't how people type them - "Aurora MR" is "Aurora Mk I MR", so "aurora mr" found
       nothing, and neither did "hercules c2", "drake cutlass" or "misc prospector". Now every
       typed word has to be somewhere in the name or the full name with its maker, in any order,
       with "Mk II" also read as "mk 2"/"mk2"; an exact name or full name still wins alone.
       Matches list shortest name first in a menu of up to 25 (was buttons, and anything over 5
       asked for more of the name - "aurora" has 7, "hornet" 12). Checked against UEX's real list
       of 283 ships. Discord has no autofill in a pop-up box; a `/event-ship` command with
       autofill was offered and the owner passed ("that's fine").
     - **Audit fixes** (PR #147, the 2026-10-30 full audit's EVT-1 to EVT-5, the owner's "fix
       priority findings"; report `docs/audits/2026-10-30-full-audit-2342dfc.md`):
       - EVT-1: `refresh()` edited with `AllowedMentions.none()`, and Discord re-reads mentions on
         an edit, so every redraw (each 10 minutes, every sign-up) dropped the Org Events mention -
         read live: both cards had `mention_roles: []`. That was the "Contested Tuesdays didn't
         register its ping" mystery from the PR #144 deploy. Post and redraw now share
         `_card_mentions` (Org Events only; an edit never notifies again).
       - EVT-2: a card's row was written before its message; a failed send left it OPEN with no
         message, never posted. `_sync` now posts an OPEN card with no `message_id`
         (`send_card(retry=True)`), also before marking it started. The retry first looks in the
         last 50 messages for one carrying the card's buttons (`_find_posted`, `_card_ids`), so a
         post whose id the bot didn't get to save is adopted, not posted twice.
       - EVT-3: any new time after the old start had passed closed the card quietly and posted a
         new one - an organizer pushing a late op back wiped its roster and re-pinged Org Events.
         Now only `moved_on()`: a started card, or a repeating event whose start passed and which
         now starts at least `CLOSE_AFTER` (12h) later. Anything else follows the new time with
         the roster and the time-change ping. A card stored without a repeat rule asks Discord
         again (`_repeating`; the read when it was posted can fail), saves what it learns, and
         assumes "may repeat" when Discord can't say.
       - EVT-4: an event deleted while the bot was down kept its card and its roster was still
         reminded. Each 10-minute re-read now ends with `close_missing`: a card whose event isn't in
         Discord's list is asked about by id (`fetch_scheduled_event`); gone and not yet started
         means cancelled (said to everyone on it), gone otherwise means over (quiet); Discord not
         answering leaves it for the next round. Each card is checked on its own, and the tick
         counter now moves first, so a failure can't make every minute a re-read.
       - EVT-5: an event under way always takes the started path, whatever start time Discord now
         gives it (not confirmed whether Discord moves it on an early start; harmless either way).
         A card 12h or more past its start is closed quietly first, so after downtime last week's
         card is never "started" for this week's op.
       - Reviewed before shipping by three adversarial reviewers with skeptics (discord.py
         behaviour, the card state machine, the role picker): 12 findings confirmed against the
         first version (the downtime case, the retry missing a started card, the failed rule read,
         the double post, the unguarded re-read) and all fixed.
       - Two of the audit's P3s on the same code, folded in on the owner's say-so. EVT-6: a roster
         ping put every id in `allowed_mentions.users` (Discord's cap is 100, discord.py doesn't
         clamp) and cut the text at 2,000 characters, so a roster past ~87 lost its tail and past
         100 every start/reminder/time-change/cancel ping failed. `ping_messages` (events.py)
         splits it: at most `PING_USERS` (100) members and `PING_CHARS` (2,000) characters a
         message, everyone once, all replying to the card. EVT-7: the reminder always said
         "starts in 1 hour"; it's now Discord's live `<t:...:R>` ("in 25 minutes"), and a time
         change to within the hour claims the reminder, so the roster isn't pinged twice in a row.
       - 13 more tests (33 in all); 21 mutations, 20 caught, the 21st equivalent (an outer guard
         catches the same error).

     - **Edit roles form** (PR #150, 2026-11-03, the owner: "having some difficulty setting up more
       than one role"): `/event-roles` took every role in one slash-command line ("Miner 6, Hauler
       2, Escort 2"), so changing one meant retyping all, the current roles were never shown, and
       "Miner: 6" or "6 Miners" were refused. The owner picked a form over a step-by-step builder or
       a forgiving one-liner: an **Edit roles** button in the organizers' row (beside Start/End, so
       managers only - `on_roles` checks `_can_manage`) and `/event-roles event:` with no `roles`
       both open `RolesModal`, a paragraph box with one role per line, filled in with the current
       roles (`roles_text`). It answers with the form itself (one DB read before it), then
       `save_roles` does what the command did (people on a role that's gone keep their place, a
       longer line moves up). `parse_roles` is forgiving now: "Miner: 6", "Miner - 6", "Miner x6",
       "Miner (6)", "Miner 6 spots", "6 Miners", "6x Miner", and list bullets; a name with no
       number still says why. Typing roles on the command still works. 2 more tests.

153. **The rest of the 2026-10-30 audit: its P3s and the 2026-10-03 findings still open.**
     The owner's "fix everything else" after PR #147. Report `docs/audits/2026-10-30-full-audit-2342dfc.md`
     (P3 ids there) and `docs/audits/2026-10-03-range-audit-0e8818b.md` (REL/UX/MSG/LOGIC ids). One PR,
     built as five themes in parallel worktrees (an implementer each, two adversarial reviewers, a
     skeptic per review finding, a fixer); 15 review findings confirmed and fixed before merging.
     The owner's decisions: welcome-back gets its own Stop button; `/set-scanner-channel` is
     admins only; the owner-only previews are hidden from members.
     - **Event cards and buttons:** EVT-8 a regular who left (only once the member list is fully
       loaded, `guild.chunked`) is dropped from new cards; EVT-9 a reminder that posted nothing is
       released (`release_event_reminder`, scoped to the card's start time so it can't undo a
       time change's claim) and retried next minute; EVT-11, EVT-12 (label cut to 80), EVT-13
       (saved ships starting "~" left out of the menu), EVT-14 ("5 days a week"). UI-1:
       `BotDynamicItem` (bot/discord_ui.py) wraps every DynamicItem's callback the way
       `BotView.on_error` does - all 11 in bot/cogs, checked by a sweep test. ROLE-3 a lock per
       guild, member and group plus a fresh `fetch_member`; ROLE-4 shared warnings on one line and
       `fit_lines`; ROLE-5 labels cut to 80.
     - **Old reliability and logic:** REL-3 (wiki 401/403/407/451 and non-JSON 200s are "unavailable",
       not cached as "no detail"), REL-4, REL-5 (a non-object JSON body is a `UexApiError`; the
       ship-parts refresh guards its own list too), REL-6 (defer before every DB write it named,
       plus the hedge report modal), REL-7, REL-8 (one shared in-flight fetch per user and source
       for listing pickers), REL-9 (reroute distance lookups time-boxed to 10s), LOGIC-4
       (`rows_for_known_commodity` in the price and stock alert pollers), LOGIC-5, LOGIC-7
       (`quality_range_error`). LOGIC-6 skipped: every PDC port in the wiki's 299 ships carries
       the PDC tag the rule already checks.
     - **Old UX and wording:** UX-4..UX-9, UX-10 (`/intro` lists only commands with no
       `default_permissions`, since its reply is public), UX-11/MSG-4 (the saved default ship),
       UX-12 (`/set-scanner-channel`: `default_permissions(manage_channels=True)` plus a runtime
       check; existing channels keep working; Turn off points members at `/scan-now`), MSG-2,
       MSG-3 (`group_marketplace_history_by_currency_unit`), MSG-7, MSG-8 (ROADMAP and patch note
       2.40 wording), MSG-9 (one decimal). Left: MSG-9's second half (the authorize embed with
       per-stack custom prices) and `/marketplace-index-status` staying visible to members.
     - **Community:** COMM-1 (an in-memory "sending now" set, checked and filled with no await
       between); COMM-2 (the seed also reads public archived threads and forum posts; welcome-backs
       wait until `voice_daily` covers 30 days, around 2026-11-25, rather than read "no voice
       record" as away); COMM-3 (`welcome_back_opt_outs`, Stop/Turn back on DynamicItems);
       COMM-4; COMM-5; COMM-6 (`default_permissions(administrator=True)` on `/welcome-preview`,
       `/anniversary-preview`, `/command-usage`); COMM-7 (`home_channel` logs a missing channel once
       per feature); COMM-8 (`bot/managed_roles.py`, table `managed_roles`: rank and veteran roles
       by saved id, matched by name only on first adoption and then only a role that grants
       nothing, the one most members hold; a deleted role is made again; `/rolesetup`'s colour
       placement reads the same ids); COMM-9 (XP, not "voice time"); DOC-2.
     - **Trading, crafting, blueprints, docs:** TRD-1 (the first poll baselines only listings
       added before the alert), TRD-2 (`UexDeleteUnconfirmedError`; the job is held for
       `/inventory-confirm-sale`, which then never relists stock the player cancelled), TRD-3..TRD-10,
       BP-1..BP-12 (BP-10 mostly a misreading of discord.py: a component defer without thinking
       is a message update; the failed-Add path now defers too), DOC-1 (README and `main.py` on
       what the bot reads and pings), DOC-3, OPS-1 (`discord.py>=2.7.0`).
     - Not fixed, by decision: EVT-15, EVT-16, ROLE-6, TEST-1 (see the report). 71 tables.

154. **Server analytics: `/server-stats`, `/invite-label` and a monthly DM to the owner.**
     The owner's plan (2026-11-04, handed over from a planning session): track only the numbers
     that say whether growth, activity and ops are working. `bot/cogs/server_analytics.py`
     records, `bot/uex/server_analytics.py` holds every rule and the wording (pure, tested).
     - **What's kept**: counts and "active that day", never what anyone wrote.
       `member_active_days` (a member's UTC day as active when they post or join voice; voice
       ranks' `voice_daily` counts too), `activity_hours` and `channel_days` (server totals of
       posts and of people in voice, never per person), `member_movements` (joins with the matched
       invite, and leaves), `invite_labels`, `event_attendance` and `event_interest`, and
       `analytics_state` (tracking start, the history read, the last monthly report). 79 tables.
     - **Join sources**: Discord doesn't say which invite a member used, so the bot keeps every
       invite's use count (needs Manage Server, granted 2026-11-04) and on a join looks for the one
       that went up, or a limited invite used up and gone (`match_invite`). Two candidates is no
       answer, never a guess. Matched on the code, never the channel (Discord reuses an invite when
       the channel and settings match, which is why each source invite points at its own channel).
       Labels seeded from the owner's ten codes (`DEFAULT_INVITE_LABELS`), once - a name changed
       with `/invite-label` is never overwritten. Anything else: "Unknown / temporary invite";
       no invite matched at all (vanity link, Discovery): "Not known".
     - **The scorecard** (last 30 days, or the month before in the DM): net joins; first hello
       (of members who joined and have had 7 days, how many posted or joined voice within 7 days);
       30-day retention by source (joined 30-60 days ago, still here and active in the last 30);
       weekly active; average op attendance (voice ranks' ops); lapsed 30/60/90 days, each shown
       only once history reaches back that far (welcome-back's activity times start 30 days before
       its seed). Then sources, peak hours in Eastern time (people in voice on average, posts),
       busiest and silent channels, and each event name's draw.
     - **Event attendance**: a minute for everyone (not deafened) in the event's voice channel or
       the Ops category while the op runs - from Start until it ends, or 4 hours from its start if
       nobody pressed Start; 30 minutes counts as came. Compared with Going and Discord's
       Interested (read every 10 minutes while it runs).
     - **History**: the first start reads the 30 days of chat before tracking began (authors,
       times and channels only, the same walk as welcome-back's, now shared as `recent_threads`).
       Joins, sources, voice by hour and attendance can't be read back, so they start at deploy.
     - **Monthly DM**: after 9 AM Eastern on the 1st, claimed in `analytics_state` before sending,
       skipped for a month that ended before tracking began.
     - Bans, kicks and timeouts from the audit log (View Audit Log, also granted) are a follow-up:
       entry 155.

155. **Server analytics: moderation counts from the audit log.** Entry 154's follow-up (the
     owner's ask, 2026-11-04). `/server-stats` and the monthly DM gain a Moderation section: bans,
     kicks, timeouts, messages deleted by someone other than their author, and AutoMod's actions
     (block, flag, timeout, quarantine), each against the same length of time before.
     - **Where from**: `on_audit_log_entry_create` (Intents.moderation, in the defaults; needs View
       Audit Log), plus a read-back every 6 hours - the first one 45 days, as far as Discord keeps
       the audit log, later ones from a day before the newest entry kept - so nothing is missed
       while the bot is down. Each kind is read with its own `action=` filter: reading every entry
       would mostly be the bot's own role changes. Rules in `moderation_kind` (a member update
       counts only when its timeout changed; AutoMod rule edits never).
     - **Kept**: `moderation_actions`, one row per audit log entry id, so a re-read never counts
       one twice; a re-read keeps the higher `count`, since Discord adds quick deletes by the same
       moderator in one channel to one entry without a new event. That's also why deleted
       messages are shown as "at least". The moderator and target ids are kept with each entry;
       only counts are shown. `analytics_state.audit_read_from` (an added column, migrated) says
       how far back the counts reach. 80 tables.
     - **Shown**: the period's counts, the period before (marked "counted from" when the audit log
       doesn't reach all of it), "Up sharply" only for a kind that at least doubled and rose by 3
       or more, and never against a period only partly counted (a warning that fires all the time
       is noise), and what each bot did (Sapphire's Join Guard and spam filter, by name).
     - Warns aren't in Discord's audit log (they live in whichever bot gives them), so aren't
       counted.

156. **Server analytics: member referrals.** The planning session's ask (2026-11-04): `/invite-label`
     showed about 22 uses on unlabelled invites, mostly short-lived ones members make (often on a
     voice channel like Star Citizen 1) to bring friends - more than the legacy link (12) or
     Disboard (3), and lost in "Unknown". Now `source_of` reads a label first, then "Member
     referral" when a member (not a bot) made the invite (`invite.inviter`), then unknown - so
     naming a member's invite later moves its joins to that name. `member_movements.inviter_id`
     (an added column, migrated) keeps who made it at join time, since a used-up invite is gone
     afterwards; joins recorded before that take the maker from the live invite when the report
     is built. The sources section adds "Top referrers" (top 3 by joins in the period).
     `/invite-label`'s list puts named invites first, folds members' invites into one Member
     referral line (the 5 most used under it, with who made each) and hides unused unnamed ones.
     Matching is unchanged: two candidates is still no answer.

157. **New members: a temporary role and `/new-members`.** The owner's ask (2026-11-04, through the
     planning session), shipped with entry 156. `bot/cogs/new_members.py`, rules and wording in
     `bot/uex/new_members.py`.
     - **The 🌱 New Member role**: given on join, taken off after `NEW_MEMBER_DAYS` (21), by
       Discord's own `joined_at` - no table, nothing lost on a restart, and a rejoin starts again.
       A check every 30 minutes puts it right both ways; its first run is the deploy's backfill.
       A bot-owned role (`bot/managed_roles.py`, whose `get` now takes creation settings): made
       hoisted and not mentionable, no permissions; staff can change those and the bot never
       changes them back. A member list groups a member under their highest hoisted role, so it
       shows only where staff place it. Not Sapphire's new-account role (account age); a member
       can have both. A staff member who takes it off someone new sees it come back at the next check.
     - **`/new-members`** (`days`, default 21, up to 90; `reached_out`): private, for the owner and
       anyone with Moderate Members (`default_permissions(moderate_members=True)` plus a check).
       Newest first, 8 a page: join date and days here, source (entry 154/156, with the referrer's
       name), Onboarding picks (activity, timezone, experience, by the picker's saved role ids),
       first day they posted or were in voice since joining (analytics' `member_active_days` and
       `voice_daily`), and who reached out (`new_member_contacts`, the latest). "Needs a hello":
       nothing after `HELLO_AFTER_DAYS` (3) and nobody's reached out. A menu marks reached out.
       Activity is one line, "🎙️ 95 min voice · 📅 active 4 of 6 days": voice ranks' `voice_daily`
       minutes since joining (the rank rules: 2+ people, not deafened, never AFK, up to 5h a day),
       and days with a post or voice since the join day, of the days from it through today - the
       owner's pick over a post count (no per-person message counting; days say more about
       sticking around). Days are Eastern calendar days (joined yesterday = 1), for every count
       and rule; the activity log's own days are UTC, so X is counted from the join's UTC day and
       capped at Y.
     - **Flags** (thresholds at the top of `bot/uex/new_members.py`): 🔴 Needs a hello - nothing
       after 3 days and nobody's reached out; 🟡 Drifting - active once, then quiet 5+ days
       (welcome-back's `member_activity.last_active`, the exact last post or voice join) and
       nobody's reached out since; 🟢 Settling in - active on half their days or 60+ voice
       minutes. In that order, so a good start that's gone quiet reads as drifting. The header
       counts all three; `status:` shows one. The weekly note lists 🔴 and 🟡, each with why.
     - **Weekly note**: Mondays from 10 AM Eastern, claimed in `new_member_state`, a DM to the owner
       naming members still waiting for a hello; nothing when nobody is. 82 tables.

158. **New members by timezone and activity, and CSV exports.** The planning session's two asks
     (2026-11-04). `/new-members`' first page adds "By timezone" (Eastern ... Outside US, Not
     picked, each with its 🟢/🟡/🔴 counts - do some zones drift more because ops run when they
     can't make them?) and "By activity" (counts; members pick several), over everyone in the
     window whatever `status:` shows. Picks come from the role picker's saved role ids
     (`member_picks` in `bot/uex/new_members.py`). `/server-stats` adds "Members by timezone" for
     every member, to compare. On live data (2026-11-04): 355 of 400 members had no timezone
     role yet (the picker is new), and 28 of the 48 new members.
     - **`export:True`, owner only** (the owner's call: moderators keep the list, not the file).
       `/new-members` sends `new-members-YYYY-MM-DD.csv` (18 columns: names, id, Eastern join
       date, days, source, inviter, timezone, activities, experience, onboarding status, first active, active days,
       voice minutes, status, reached out by/when, still in server), built in memory, honouring
       `days:` and `status:`; with no status it also lists members who joined in the window and
       left (from the join log; status `left`). `/server-stats` sends `server-stats-YYYY-MM-DD.csv`
       as (section, item, metric, value) rows with the same keys every time, so monthly snapshots
       line up. A cell starting with = + - @ gets a leading `'` (`csv_cell`): a spreadsheet would
       run it as a formula, and names are typed by members. UTF-8 with a BOM, for Excel.
     - **Onboarding status** (the owner's correction: Timezone and Experience are already
       Required). Discord's member flags `started_onboarding`/`completed_onboarding` give
       `onboarding_status`: completed, didn't finish (started), not started, or joined before
       Onboarding went live (2026-10-30, `ONBOARDING_LIVE`). No timezone role then reads "Joined
       before Onboarding" or "Didn't finish Onboarding" in both breakdowns, "Not picked" only when
       they completed it without one. `/new-members` marks ⚠️ Didn't finish Onboarding (started or
       not) and counts it in the header; one with no posts or voice is 🔴 after 1 day, not 3
       (Onboarding may be what keeps them out). CSV column `onboarding_status`. Live: of 48 new,
       30 joined before it, 15 completed, 2 didn't finish, 1 never started; server-wide 350 joined
       before it.
     - **Join times and newcomer op times** (`/server-stats` "Joins and newcomer op times"): every
       member's Discord join date by Eastern day and hour, and the period's - no new tracking.
       `activity_hours` gains `new_messages`/`new_voice_minutes` (added columns, migrated): the
       same hourly totals for members in their first 21 days (by `joined_at`, the role's own rule,
       so a role a mod removed doesn't matter) - server totals, never who. "Best times for a
       newcomer op": the 3 best non-overlapping day + 2-hour windows by new members' voice minutes
       plus 10 per post (`NEWCOMER_POST_WEIGHT`), from join times until that series covers 14 days.
       All four histograms and the windows are in the CSV. The report now goes in as many messages
       as it needs (`stats_views`) instead of dropping trailing sections past Discord's limit.

159. **Fixes from the 2026-11-04 range audit** (`8182235..2e30def`, PRs #150-#157; report local,
     `docs/audits/2026-11-04-range-audit-2e30def.md`; a 9-agent workflow, 28 confirmed findings).
     - **P1, system messages as posts:** Discord's own "X joined" message is authored by the member
       who joined, so it marked every joiner active on their join day - first hello near 100%, 🔴
       Needs a hello almost never, the newcomer series leaning to join hours. Analytics, the
       history read and welcome-back now count only `INTRO_TYPES` (default, reply), as the role
       picker already did. `clean_system_posts` re-reads the counted chat once
       (`analytics_state.system_cleaned_at`) and takes system messages back out of the hour and
       channel totals, and drops member-days that were only that (no real post, no voice).
     - **Analytics:** lapsed waits for voice history too (`_seen_from`: the later of the chat seed
       and voice ranks' first day); a rejoin is one person in first hello and retention
       (`_first_per_member`); retention and weekly active count only members here now (`present`,
       for a report ending now); Ops counts for one running card a minute (`ops_card`, the newest)
       and a Started card stops at 6 hours (`EVENT_STARTED_HOURS`); report days follow the Eastern
       calendar (`first_day`/`last_day`, `_last_day`); lapsed says "as of" when measured after the
       period; the monthly DM is built before it's claimed; best windows don't overlap across
       midnight; negative numbers stay numbers in the CSV.
     - **Joins and moderation:** a network error reading invites leaves the source unknown instead
       of dropping the join (`_INVITE_ERRORS`); `match_invite` takes grown and used-up invites as one
       candidate set and skips an expired one or one deleted over a minute before the join
       (`on_invite_delete`, `USED_UP_GRACE`); the audit log is read back from the last completed
       read (`audit_checked_at`), not the newest entry; invite links lose `?event=`.
     - **New members:** the weekly note is cut by length (under a DM's 2,000 characters), built
       before it's claimed and released on a passing failure; a reached-out from before a rejoin is
       ignored; the role waits for Rules Screening (`member.pending`, `on_member_update`, as
       welcome.py); Moderate Members only counts in the home server; pages are measured
       (`_paginate`) so nobody drops off; the view greys out (`origin`); `_md` escapes link and
       mention syntax; empty lists and "1 day" read right.
     - **Event roles (PR #150):** a trailing count is read first, so a form saved unchanged keeps
       "2 Seat Gunner 1" as that role, not "Seat Gunner 1" with 2 spots; the count needs a space or
       separator, so "Pilot Mk2" is refused rather than read as "Pilot Mk", 2.
160. **`/new-members`: who left, and a colour guide** (2026-11-04, after PR #159 showed names as
     profile links, `member_label`, instead of mentions that read "@unknown-user").
     - **Who left:** the command always gathers with `include_left=True`; the view lists only
       `still_here` members by default, and `status: 👋 Who left` (`LEFT`, in `FILTERS` beside
       `FLAGS`) lists the rest. `summary_text` counts "👋 N left" and takes flags and "didn't
       finish Onboarding" from those still here; `breakdown_text` is those still here too.
     - **How they left:** `new_member_data` adds `leaves` (`member_movements`) and `removals`
       (kicks and bans in `moderation_actions` by `target_id`); `gather` sets `left_at` (the
       latest leave since the join) and `removed` ("kicked"/"banned"). `left_text` shows "Left /
       Kicked / Banned <date>, after N days"; `stay_end` makes "active X of Y days" and the CSV's
       `days_in_server` count the stay, not until today. A left member has no picks line (their
       roles went with them), no flag and no reached-out menu.
     - **Names:** the cache usually drops someone once they share no server with the bot, so
       `look_up_names` calls `fetch_user` for them (at most `LOOKUP_LIMIT`, 50), only for the
       Who left list and the CSV. The CSV gains `left_date`; `status` is left, kicked or banned.
     - **Colour guide:** `LEGEND`, one `-#` line under the header, is built from the threshold
       constants, so changing a threshold changes the guide.
161. **Join and leave cards for staff** (2026-11-05; bot/uex/join_cards.py, posted by
     bot/cogs/server_analytics.py). After `on_member_join` matches the invite and records the
     join, a small embed goes to #staff (`STAFF_CHANNEL_ID`) next to Sapphire's join alert: the
     name as a profile link, the user ID, the source (`source_text`: the label and code, "Member
     referral (invited by X)", "Unnamed invite (code)", or "Source unknown" when no single invite
     matched - never a guess), the account age (`account_age`; ⚠️ under `NEW_ACCOUNT_DAYS`, 7)
     and the member count. `on_raw_member_remove` reads the latest join first (`last_join`) and
     posts one line: how long they stayed (`stay_length`: minutes or hours on the first day, then
     days) and the original source, or "joined before join tracking began".
     - **Where:** `analytics_state.join_cards_channel_id`: NULL #staff, 0 off, else that channel;
       `/join-cards` (owner only) shows, moves or turns them off. A missing channel or a failed
       post (no Send Messages / Embed Links) logs one warning, never stops the join being
       recorded.
162. **Ops ranks count event cards' attendance** (2026-11-10; the owner: an op running in Star
     Citizen 1 and "no one has ranked up their op level"). Every op had been held in Star Citizen 1
     (Main Voice Channels), and the Ops ladder only saw 3+ people in the Ops category, so
     `voice_ops` was empty - while event attendance (entry 154) had already counted 14 and 15
     people. Now `VoiceRanks.credit_event_ops` (each minute, after `_step_op`) takes cards that
     have begun and stopped running (`event_cards_to_credit`, then not `event_running`: ended,
     past `EVENT_STARTED_HOURS`, or never started past `EVENT_OPEN_HOURS`; cancelled never) and
     counts an op for everyone with `ATTENDED_MINUTES` (30) or more in `event_attendance`.
     - **Once:** `event_cards.ops_credited`, set in the same transaction as the op
       (`record_op(card_id=...)`, `BEGIN IMMEDIATE`); `voice_ops.card_id` says which op came from a
       card.
     - **Never twice:** `record_op` skips anyone already in `voice_op_attendance` for an op that
       overlaps (an Ops session during an event op is the same op); a card's window is its start
       to now, at most `EVENT_STARTED_HOURS` later.
     - **Backfill:** none needed - cards 1-4 had no credit, so the first minute after the deploy
       credits Nov 9's Mining Mondays (7 at 30+ minutes) and tonight's op when it's over (12 so
       far). The Ops-channel session ladder still runs for ops with no card.
163. **Top referrers count named links, and unmatched joins are logged** (2026-11-11; the owner:
     "i feel like i recruited more then 6 people"). Of 39 joins since Nov 4, 14 came through
     invites the owner made, but `build_report` only counted a referral when `source_of` said
     Member referral, and a label always wins - so the 8 through the owner's named links (RSI org
     page, Reddit LFG replies, ...) counted under the link, not the owner.
     - **Referrers:** every join whose invite has a maker (`inviter_id`) counts for them;
       `report.referrers` is (name, joins, through named links) and `referrer_text` reads
       "Cheeno (14, 8 through named links)". Sources are unchanged (a named link is still its own
       source); the CSV adds `referrer/<name>/through_named_links`.
     - **Unmatched joins:** 12 of 39 matched no single invite, with no vanity URL or Discovery to
       explain it. `joined_with` now logs `invite_changes` (codes and counts: which grew, which are
       new, which went and whether expired or deleted and how long before) whenever a join
       matches none, and says so when the invites hadn't been read yet. Read the next few in the
       journal (`grep "no single invite"`) before changing `match_invite`.
164. **A tidy #events** (2026-11-11; the owner: "keep the next event toward the bottom an clean up
     other stuff"; their picks: clear 6 hours after, other posts once the ops pass). #events had
     3 finished cards, 7 reminder/start/end replies and the owner's role ping, and the next op
     (Interdictions, Nov 15) third from the bottom: each weekly card is posted when its last op
     ends, so post order isn't start order. `EventCards.tidy` runs every SYNC_EVERY minutes,
     after the syncs; the rules are bot/uex/events_tidy.py.
     - **Order:** `to_repost` - upcoming cards read furthest at the top to the next op at the
       bottom; the first out of place and every sooner one are posted again (`send_card(ping=
       False)`: `AllowedMentions.none()`, the next redraw restores the Org Events mention without
       notifying), then the old message deleted - post first, so a failed post leaves it in place.
     - **Clearing:** `due_to_clear` - `TIDY_AFTER` (6h) after `over_at` (set by
       `set_event_card_state(at=)` on ended/cancelled; before this existed, start + 12h). Every
       message in `event_card_posts` (cards, reposts, `ping_roster` and ending replies, via
       `_keep`) plus any bot reply to one of them (older replies) is deleted, then
       `mark_event_card_cleaned` sets `cleaned_at` and clears `message_id` (no redraw of a deleted
       card).
     - **Other posts:** `other_post_due` - anything not the bot's and not pinned goes once every
       card live when it was posted (`created_at` before it, not over) is cleared; posted with
       none live, once the next card made after it is. Needs Manage Messages in #events, which
       the bot didn't have at deploy (one warning in the log until it does).
     - **First run (dry run on live data):** cards 1-4 cleared (11 bot messages), the owner's
       Nov 3 ping removed once Manage Messages is granted, Mining Mondays then Interdictions
       posted again so Interdictions is last.

165. **Misspelled ship names** (2026-11-18; the owner, after "Tiberon" found nothing: "we need to make
     it adjust for spelling errors"). The ship is the Aegis Tiburon (UEX id 285); `resolve_ship` and
     the ship autocomplete only took an exact name or a part of one, so every `ship` option missed it.
     - **Lookup:** `resolve_ship` (bot/uex/ships.py) keeps exact, then a unique part of a name, and a
       part several names share still returns None. Only when no name contains the query does the
       typo step run: `_ship_scores` scores each distinct name (difflib ratio, the closer of `name`
       and `name_full`), and the best resolves at `MIN_SHIP_MATCH_SCORE` 0.75 and
       `MIN_SHIP_MATCH_MARGIN` 0.1 over the next ship (the commodity lookups' margin).
     - **Calibration:** UEX's 281 ship names, each with one letter dropped, two adjacent letters
       swapped or one vowel changed (9,243 typos; ones that are a real name or part of one left out):
       8,098 resolved right, 1,145 declined ("constelation" is as close to every Constellation),
       none to a different ship - true of every setting tried (0.75-0.85, margin 0.05-0.1).
       `tests/fixtures/vehicles.json` holds the real list; `tests/test_ships.py` reruns a slice.
     - **Autocomplete:** `ship_name_suggestions` - the names containing what's typed, as before;
       when none does, spellings scoring `MIN_SHIP_SUGGESTION_SCORE` 0.6 or better, scored against
       each name's start as well (`as_start`, so "tiber" isn't marked down for the letters not
       typed yet) and names sharing the first letter first. `/where-to-buy-ship`'s own list
       (`ship_autocomplete_names`, bot/uex/ship_shops.py) falls back to the same close spellings,
       among the ships with a buy or rent row only.
166. **An op cancelled after it started counts** (2026-11-23; the owner asked whether ops give XP).
     Voice XP was right at every op since Nov 9 (no attendee with 0; Star Citizen 1 is 1 XP a
     minute, Ops double; many hit the 5-hour cap). But Interdictions (card 5, Nov 15): nobody
     pressed Start, and 3h41m after its start the Discord event was cancelled, not ended - so the
     card was cancelled, its roster pinged "was cancelled", and its 17 attendees at 30+ minutes
     got no Ops credit (`credit_event_ops` skips cancelled cards).
     - **The rule:** `EventCards.call_off` - a cancelled or deleted Discord event (on delete, or
       `_sync` seeing cancelled) before its start calls the op off and tells the roster, as before;
       at or after its start it's ENDED quietly, so attendance counts (`close_missing` already
       did this for an event gone while the bot was down).
     - **The fix for card 5:** a statement in `_run_migrations` turns a cancelled card whose
       `over_at` >= `starts_at` into ended; `credit_event_ops` then credits it on the next minute.
       Matched only card 5 on live data; nothing matches afterwards, so it's harmless each start.
167. **Ops ranks by time at ops** (2026-11-23; the owner: "voice time during an op should also
     count toward op xp", then picked op XP from minutes). The Ops ladder counted ops attended
     (5/15/40/100), so a 3-hour op counted the same as 30 minutes.
     - **The ladder:** `OP_RANKS` is minutes now - Operator 5h, Veteran Operator 15h, Op Specialist
       40h, Wing Commander 100h - of `voice_members.op_minutes`. Ops attended (`ops`) are still
       counted and shown.
     - **Op time:** `record_op(present=...)` gives everyone present their minutes (an event card:
       every `event_attendance` minute, its channel or Ops while running; an Ops session: each
       person's minutes in it, for a session of 30+), and each 30+ attendee an op. An overlapping
       op already logged (an Ops session during an event op) counts only the minutes past what was
       credited there, and never a second op: `voice_op_attendance.counted` says which rows were
       an op.
     - **Backfill, each start (idempotent):** credited cards' attendees under 30 minutes get rows
       (`counted` 0), and `op_minutes` is set to the sum of a member's `voice_op_attendance`
       minutes - which is what `record_op` keeps adding, so the two always agree.
     - **Rank-ups:** `reconcile` announces an Ops rank earned but never announced (`_promote`'s
       claim, once) instead of setting the role quietly. Dry run on a copy of the live database:
       48 members with op time; on the first role check 10 announced - 1 Veteran Operator (18h)
       and 9 new Operators (5h 10m to 10h 51m); the two existing Operators had 14h and 18h.
     - `/rank`: "12h 0m at ops · 7 ops attended · **Operator** (3h 0m more to Veteran
       Operator)"; the leaderboard's "Time at ops" board.
     - **`/ranks`** (the owner's ask, same PR): `ladder_text` lists both ladders from `RANKS` and
       `OP_RANKS` (✅ earned, ➡️ next with what's left, ▫️ the rest), ephemeral; in /intro beside
       /rank.
168. **Event XP recaps** (2026-11-23; the owner: "after every event show people how much xp they
     got from the event", then picked a reply on the event card over the rank-up channel or DMs).
     - **Counting:** voice XP was only kept per day (`voice_daily`), so nothing said what an event
       earned. `VoiceRanks._event_xp` adds each minute's XP (what `credit_voice_minute` actually
       gave: the 2+ rule, double in Ops, the daily cap) to `event_xp` for each running card whose
       channels the person is in. Which channels a card counts is `event_channels` (bot/uex/
       server_analytics.py), shared with `count_attendance` so the two always agree: its voice
       channel, plus Ops for the card `ops_card` picks.
     - **The recap:** when `credit_event_ops` credits a card, `_recap` replies on its card
       (`event_recap_text`): everyone in `event_attendance`, most XP first, "+XP · time at the op",
       30 listed then "…and N more", `AllowedMentions.none()`. Once per card
       (`event_cards.xp_recapped`, `claim_event_recap`); none when the card was already cleared
       (`message_id` NULL) or nobody came. Kept in `event_card_posts`, so the tidy clears it with
       the card 6 hours after the op.
     - Ops from before this have no `event_xp`; an op running when it was deployed shows only the
       XP from then on.
169. **Ops ranks need a sign-up** (2026-12-08; the owner: OP xp "only given for people signed up
     for the event either joining, or a role", then "a maybe that shows up can count").
     - **Why:** live data from cards 5-17 - every op had people in its channel who weren't on the
       card, often a third or more (card 15: 10 of 12; card 13: 9 of 12; card 17: 10 of 20), some
       for 3-4 hours.
     - **Rule:** `credit_event_ops` credits op time and the op attended only to those with an
       `event_signups` row when it's credited (Going, Maybe, the wait list - any answer) plus the
       card's `creator_id`. Everyone in the channel still earns voice XP. Sign-ups at credit time
       count, so joining the card during the op is enough.
     - **The recap** still lists everyone there; those not on the card come last, "not on the
       card, so no op time" (`event_recap_text(signed_up=)`).
     - **Start-up fill-in:** entry 167's backfill inserts every attendee of a credited card; it
       would undo the rule on the next restart, so `voice_ops.sign_ups_only` (1 for card ops from
       now on) keeps it to the ops before. Nothing earned before is taken away.
     - **Not covered:** an Ops session (3+ in the Ops category, no card) still credits whoever is
       there - there's no card to sign up on. Ops have been held in Star Citizen 1, so it's rare.
170. **The Org Bank** (2026-12-14; the owner's concept from 2026-10-31, then: owner, mods and a
     banker log deposits; the square-root XP; items donated with a value and a description on the
     ledger; ledger + access roles first; staff make the channel; mid-build, "a permanent graphic
     ... showing the bank balance and recent deposits", "the top 3-5 contributors" and "who the
     bankers are").
     - **Rules** (bot/uex/bank.py): Bank XP `round(sqrt(aUEC / 1000))` a deposit (items at their
       given value), 50 each run crew member, 100 its lead. Balance: aUEC on hand (deposits
       without items + runs - spends); items apart, at their value. Hand-outs move no money.
       Unlocked: 300 lifetime voice minutes or 1 op; Bank Access: unlocked and 10+ minutes of voice
       or op time in 30 days, or a Contributor (a deposit or a run in 60 days).
     - **Ledger** (`bank_entries`, `bank_crew`): never deleted; `/bank void` strikes an entry out
       with a reason, and it stops counting. Logging: the owner, Administrator, Moderate Members,
       or the bot's Banker role. Each entry is posted in the bank channel with no pings.
     - **The board:** a layout message (gold accent) posted and pinned by `/bank setup`, edited in
       place when its text changes (each entry, and the half-hourly check for banker changes):
       balance, items, bankers (the server owner, then Banker holders), top 5 by lifetime Bank XP,
       the latest 8 deposits and runs. Deleted, it's posted again.
     - **Roles** (`ManagedRoles`, no permissions): Bank Access, Contributor, Banker. Every 30
       minutes from voice ranks' data (`voice_members` minutes and ops; `voice_daily` and
       `voice_op_attendance` for the last 30 days). `bank_access` remembers who had access, so
       losing it is DMed once; the first check DMs nobody.
     - **Weekly:** Mondays from 17:00 UTC, once a week (`bank_settings.weekly_key`), only once
       there's a ledger.
     - **Not built yet** (the concept's second version): gear requests for Contributors, Bank XP
       ranks with roles.
171. **The Org Bank board as a picture** (2026-12-14; the owner: show "discord profile picture" on
     the top 5, then "more graphical and less text based", and picked the drawn image over text
     with thumbnails).
     - `bot/uex/bank_board.py` draws a 1200px PNG with Pillow (DejaVu fonts from matplotlib's
       data, so nothing new on the Pi): header with the server icon, the balance and a 30-day
       balance line (`balance_history`), a podium for the top 3 with gold/silver/bronze rings and
       4th/5th under it, the latest 5 deposits with each depositor's picture (`depositor`: the
       donor, or a run's lead). Emoji and symbols are dropped from names (`clean`); a missing or
       unreadable picture is a coloured initial. About 0.7s on the PC, run in a thread.
     - The board message is a MediaGallery of `attachment://org-bank.png` with the bankers under
       it (`board_caption`); each edit replaces the attachment. Redrawn only when what it shows
       changes - the data, the bankers, or a profile picture's URL. Pictures are cached by URL (at
       most 200). If drawing fails, the old text board (`board_text`) stands in.
172. **The Org Bank board stays at the bottom** (2026-12-14; the owner: "always be on the bottom of
     the chat so its always visible regardless of if its pinned", then "maybe move it to the
     bottom every 7 messages or so").
     - `refresh_board(move=True)` posts the board again at the bottom and deletes the old one,
       unless `channel.last_message_id` is already the board. `posted_under=True`: the caller just
       posted under it (a logged or voided entry), so it moves even before the gateway's copy of
       the new message has updated that cache. One lock per server, so two moves never race.
     - `on_message` in the bank channel (channel ids cached from `bank_settings`) counts messages
       under the board; at MOVE_EVERY (7) it moves after MOVE_QUIET (20) seconds of quiet, each new
       message restarting the wait. The count restarts with each new board.
     - The drawn picture is kept with what it showed (`_drawn`), so a move re-uploads it without
       drawing it again. The half-hourly check only edits in place.
     - Never pinned any more: Discord's "pinned a message" notice would land under the board.
       Setup's 403 on the pin (no Pin Messages in the channel) is moot.
173. **Org Bank: adjustments, what you've put in, and a leaderboard** (2026-12-14; the owner: "is
     there a way for me to adjust just the balance", then /bank me "should also have monetary amount
     you deposited", and "a top 20 bank leaderboard that displays to everyone when activated").
     - **`/bank adjust`** (bankers): `amount` (signed) or `set_to` (the balance it should be - the
       difference is logged), and a reason. A new entry kind `adjust`: counts in the balance (and
       its 30-day line and the week's post), no Bank XP, not a deposit on the board, voidable.
       `bank_entries.kind`'s CHECK gained 'adjust': `_migrate_bank_entries_adjust` rebuilds a table
       made before, keeping its rows and ids, once (it reads the stored CREATE TABLE).
     - **`/bank me`** adds `giving()`: aUEC donated, items donated (their value), runs flown or led
       and what they brought in. Voided entries never count.
     - **`/bank leaderboard`** (`by`: Bank XP, or most donated - aUEC plus items): the top 20,
       posted in the channel (not ephemeral) as a gold-accent layout message, names as mentions with
       no pings. For Bank Access holders and bankers, like `/bank ledger`. Posted in the bank
       channel, it counts toward moving the board down.
174. **Bank ranks** (2026-12-15; the owner: "did we make bank ranks ?", kept the proposed names and
     numbers, and "it should show how much xp to the next rank").
     - `BANK_RANKS`: Bank Runner 50, Treasury Crew 250, Vault Keeper 750, Quartermaster 2,000,
       Financier 5,000 lifetime Bank XP (a run is 50, leading one 100, 1M aUEC donated 32).
     - `Bank.bank_ranks` (after each logged or voided entry, and in the half-hourly check): one
       role per rank via `ManagedRoles`, each member holding only their current one; a rank reached
       for the first time is announced in #stdynamics-bot (`RANK_UP_CHANNEL_ID`, as voice
       rank-ups), once - `bank_ranks` keeps the highest announced (`claim_bank_rank`). A void can
       lower a rank: the role follows, quietly, and climbing back isn't announced again.
     - `rank_line`: "🏅 **Treasury Crew** · 450 XP to Vault Keeper" on `/bank me`; the leaderboard
       puts each rank before the XP; the board's picture has it under each top-5 name.
175. **`/member-export`** (2026-12-16; the owner: "a command to export member names and
     nicknames"). In bot/cogs/new_members.py beside /new-members: owner only (`is_owner`, hidden
     from members by `default_permissions(administrator)`), Star Tech Dynamics only, an ephemeral
     CSV `members-YYYY-MM-DD.csv` (UTF-8 with BOM, for Excel). `roster_csv` (bot/uex/new_members.py)
     columns: username, global_display_name (the name set for all of Discord), server_nickname
     (blank when none), shown_as, user_id, joined_date (Eastern), roles (highest first, no
     @everyone); sorted by the name shown; every cell through `csv_cell`, so a name starting with
     = + - @ can't run as a formula. `include_bots` adds the bots. In /intro's hidden list.
176. **`/member-export names_only`** (2026-12-16; the owner: "an option for just discord names and
     nicknames"). `roster_csv(names_only=True)`: the first three columns only (`NAMES_COLUMNS`:
     username, global_display_name, server_nickname), same order and formula-safe cells, as
     `member-names-YYYY-MM-DD.csv`. Combines with `include_bots`.

## Where to look for what

Seven docs, deliberately scoped so they don't duplicate each other:

| Doc | Answers |
|---|---|
| `README.md` | What the bot does, how to install/run/deploy it |
| `CLAUDE.md` | Auto-loaded pointer for AI sessions: the two most critical gotchas + quick facts |
| `CONTRIBUTING.md` | *How* to work on this codebase - required patterns, pre-flight checklist |
| `PROJECT_CONTEXT.md` (this doc) | *What happened and why* - history, hard-won API knowledge, current state |
| `ROADMAP.md` | *What's next* - completed features and the backlog of ideas |
| `AI_BOT_HANDOFF.md` | *What still needs porting* to the separate AI-bot project - a live checklist, not history |
| `docs/AUDIT_LOG.md` | *Which commits have been audited* - `main` is only synced up to an audited commit |

Standalone troubleshooting write-ups have been folded into `CONTRIBUTING.md` rather than kept
as separate files - point-in-time incident logs drift out of date and end up contradicting the
maintained guidance. If you debug something worth remembering, add it to `CONTRIBUTING.md`
(mechanics and prevention) or here (history and context), not a new log file.
`AI_BOT_HANDOFF.md` is a deliberate exception to that rule, not a violation of it: it isn't a
record of what happened in THIS codebase (that's what this file is for), it's a live sync
queue against a DIFFERENT one - entries get checked off and eventually deleted once ported,
rather than accumulating as permanent history the way an incident log would.

## How the scanner's matching logic evolved (read before touching `bot/uex/scanner.py`)

Each version below looked correct in isolation and was wrong for a reason only visible
against real live data - the lesson isn't "the final version is right," it's "assume the
next edge case exists until proven otherwise; verify against real API data, not just unit
tests with synthetic fixtures."

| # | What it did | What was actually wrong | Fixed by |
|---|---|---|---|
| 1 | Matched a listing to an average by `id_item` alone | UEX returns separate average rows per currency (UEC/WIF/MGS) and per unit (unit/scu/crate/pack/stack/...) - comparing across them is comparing unrelated numbers | Key on `(id_item, currency, unit)` |
| 2 | Took the lowest `price_avg_month` across all rows for a match | An average built from 1-2 historical listings can be dominated by a single outlier (troll price, typo) | Require `listings_count >= MIN_LISTINGS_FOR_FAIR_PRICE` (3) before trusting a row |
| 3 | Scanned every Marketplace category | Crafted gear (weapons, armor, ship components) has real value driven by crafting-material quality that UEX **never exposes as structured data** - only as free text a seller typed ("Q970", "-44% dmg", "CRAFTED"). `/items` catalog doesn't even have entries for most of these. No amount of matching logic fixes missing data. | Restrict to `ALLOWED_MARKETPLACE_CATEGORY_IDS = {36, 87}` (Commodities, Harvestables) - the only categories where quality is a real, structured, usable signal |
| 4 | Still took the lowest-price *tier* among an item's averages, ignoring the listing's own reported quality | Even raw ore's price varies enormously by quality tier (one commodity ranged ~150K to 200M+ UEC across tiers 0-7) - comparing against "whichever tier happened to have enough sample data" produced real false positives | Key on `(id_item, quality_tier, currency, unit)`; convert the listing's own `quality` (0-1000) to a tier via `bot/uex/marketplace.py: quality_to_tier` and match **only** that exact tier, skipping if no reported quality or no matching tier exists |

After all four fixes, matching logic was cross-checked against UEX's own field-level docs
(`/marketplace_prices_averages_all`) and confirmed exact on every point: `quality_tier`
boundaries, the 30-day/per-unit definition of `price_avg_month`, and the
`id_item + quality_tier + operation + currency + unit` row-uniqueness key. So if a future
result still looks implausible, **check the threshold and the data first, not the
matching code** - it's doc-verified correct as of this writing.

## Full API reference

`docs/UEX_API_2.0_reference.md` is a complete, machine-readable dump of every documented
endpoint (89 total - request params, response fields, types, cache TTLs) scraped
2026-08-22. Check it before guessing at a field's meaning or writing another
`diagnose.py` round-trip to find out - most of what's below was cross-checked against it.
It's also not infallible (see the `quality` field note below) - real observed data still
wins when the two disagree.

## Useful UEX API facts learned along the way (not all documented obviously)

- Marketplace endpoints return numeric fields as **JSON strings**, not real numbers (e.g.
  `"price": "450000"`). Always go through `parse_uex_number` (`bot/uex/marketplace.py`)
  before comparing or formatting - `commodities_prices`-style endpoints don't have this
  quirk, only Marketplace ones do.
- `POST /marketplace_advertise` returns the created id as **`id_listing`**, not `id`. Treat a
  missing id or a lost/invalid POST response as ambiguous: the public listing may exist, so a
  blind retry can create a duplicate.
- `/items` currently enforces its documented category/filter requirement: the inherited
  unfiltered `get_items()` pattern returns zero rows with `requires_id_category`. Full-catalog
  callers must use `UexClient.get_item_catalog()`, which loads item categories in bounded batches,
  deduplicates the result, and caches it for 12 hours. Fast autocomplete uses the persisted
  Marketplace activity index and only supplements it from an already-warm catalog.
- `/marketplace_listings` may expose a listing with `is_sold_out=1` while it remains in the
  active-advertisement window. Its asking price is useful supporting evidence, but neither that
  flag nor a disappeared listing proves the final negotiated unit price.
- `quality_tier` buckets (confirmed via official docs, `/marketplace_prices_averages_all`):
  `0 = Q0, 1 = Q1-499, 2 = Q500-599, 3 = Q600-699, 4 = Q700-799, 5 = Q800-899, 6 = Q900-949,
  7 = Q950-1000`. Uneven on purpose, not a bug.
- UEX's own "Pricing Parameters" doc table lists a **"Variation Tolerance"** per category -
  e.g. 60% for Ore Sales, 25% for Commodities, 100% for Items - as *normal, expected* price
  variance, not anomalies. Any future "is this discount real" feature should be calibrated
  against this table, not an arbitrary guess.
- `get_marketplace_listings(operation=...)` returns on the order of ~500 rows in practice.
  Per `docs/UEX_API_2.0_reference.md`, the endpoint is documented as capped at 100 rows by
  default, only unlocked to 1,000 when **both** `id_item` and `operation` are supplied
  together - the scanner currently calls it with `operation` alone, so it likely isn't
  getting full coverage. This is a plausible explanation for something observed
  independently: the exact set of listings returned isn't stable, and a specific
  known-active listing can be absent from one pull and present in the next. Not fixed yet -
  would mean restructuring the scanner's fetch (e.g. per-category or per-item calls) to
  unlock the higher limit; flagged as a "worth revisiting" item, not done unprompted.
- `/marketplace_listings`'s documented `quality` field says `string|null // 0-100` in the
  API reference - **this appears to be wrong or stale**. Every real listing pulled during
  this project showed values well above 100 (322, 636, 947, 972, 1000), consistent with
  `/marketplace_prices_history`'s explicitly documented `quality int // 0-1000` and with
  `quality_tier`'s own 0-1000-based boundaries. The scanner's code treats it as 0-1000 and
  that matches every real observation - trust the data over that one doc line if they ever
  seem to disagree again.
- `/items` (the reference catalog) doesn't have entries for most Marketplace-only gear
  (weapons, armor, backpacks) - verified directly by searching for two different flagged
  items and getting zero matches both times. It's mainly scoped to commodities and a
  narrower set of standard goods.
- `marketplace_averages` / `marketplace_averages_all` (no "prices" in the name) are
  **deprecated** UEX endpoints, being phased out - don't use them. The scanner already
  correctly uses `marketplace_prices_averages_all`, the non-deprecated replacement.
- Live API investigation should use the bot's configured environment or a short-lived diagnostic
  script (see below). Some restricted development environments may block direct API access.

## Data collection architecture (the `intelligence` cog)

`bot/cogs/intelligence.py` is shaped differently from every other cog and it's worth knowing
why before extending it: **it has no slash commands at all**, only background `tasks.loop`
collectors. It exists to accumulate history, not to answer questions - the querying happens in
whatever feature later consumes that history.

It runs exactly four loops:

| Loop | Cadence | Writes |
|---|---|---|
| `snapshot_terminal_market` | 2h | `terminal_market_state` + `terminal_market_observations` |
| `snapshot_data_health` | 1h | `terminal_data_health_state` + `terminal_data_health_observations` |
| `snapshot_fuel_prices` | 6h | `fuel_price_state` + `fuel_price_observations` |
| `refresh_reference_data` | 24h | `commodity_reference`, `terminal_reference`, `refinery_yield_observations` |

### Three storage patterns, not one

An earlier version of this section said every table here is a `*_state` / `*_observations`
pair. Six of the ten are, forming three pairs; the other four aren't. If you're adding a
collector, pick the pattern that matches the *shape of the data*, not the one that sounds most
consistent:

- **Change-only pair** - for values that are stable and change unpredictably (market prices,
  data freshness, fuel). The `*_state` table holds one current row per key; the
  `*_observations` table is append-only and **only gets a row when a value actually changes**.
  That's what makes multi-week history affordable - writing a full copy of every terminal every
  hour would balloon the SQLite file for no added signal. Six tables use it, and it's the right
  default for anything polled on a timer.
- **Daily upsert** - for values UEX itself reports at a daily grain.
  `refinery_yield_observations` has no state partner and isn't change-only: it upserts one row
  per `(id_commodity, id_terminal, recorded_day)` (`record_refinery_yield_snapshot` in
  `bot/db/database.py`). Deliberate, not a degraded pair - the source data has a daily grain, so
  one row per day *is* the natural resolution.
- **Reference tables** - `commodity_reference` and `terminal_reference` are slow-moving catalog
  data, refreshed wholesale on the 24h loop. No history is kept because none is useful.

Two traps before you try to count these tables yourself:

- `marketplace_tier_observations` is the tenth table and a real change-only pair, but **nothing
  in this cog writes it** - the writer is `bot/cogs/marketplace.py`. Its state partner is also
  named `marketplace_item_tier_stats` rather than `*_state`, and predates this batch (`29a09f5`).
  Schema location is not a reliable guide to ownership.
- `stock_alert_terminal_state` matches the `*_state` naming but belongs to the stock-alerts
  feature and has nothing to do with data collection.

User-facing intelligence stays outside the collector cog. `bot/cogs/intelligence_brief.py`
queries these durable tables for `/intelligence-brief`, while `bot/uex/mixed_routes.py` owns
the dependency-free mixed-load allocation and terminal-access gates. Keep that split: the
collector records evidence, database methods retrieve it, pure helpers rank it, and cogs only
coordinate Discord/API presentation.

## The `diagnose.py` pattern

Several rounds of debugging used a throwaway script (gitignored, not committed - see
`.gitignore`'s "local investigation notes" block, which also covers `categories.txt`,
`dump.txt`, and friends) that reuses the bot's own `Config`/`UexClient` to pull real data.
Note the split: one-off investigation scripts stay local and ignored, while anything reusable
belongs in `scripts/` and gets committed.

```python
import asyncio
from bot.config import Config
from bot.uex.client import UexClient

async def main():
    cfg = Config.from_env()
    client = UexClient(app_token=cfg.uex_app_token)
    try:
        ...  # whatever needs checking - listings, averages, categories, items
    finally:
        await client.aclose()

asyncio.run(main())
```

Worth reusing this pattern rather than reinventing it - it's how the currency/unit,
sample-size, category, and quality-tier bugs were all actually diagnosed, as opposed to
guessed at.

## Current state / what's pending

- **`bot/sell_list.py` no longer exists.** The per-user `/items-to-sell` feature was
  intentionally dropped as redundant, and `quality_to_tier()` moved to
  `bot/uex/marketplace.py`. Older PR descriptions and commit messages in this repo's history
  still reference the old path - import from `bot.uex.marketplace` instead.
- Discord bot token and UEX app token committed in old git history have not been rotated.
  Low urgency (private repo) but still outstanding.
- **Auto-load-only route filter needs a live check.** `/best-route auto-load-only:True` and
  `/top-routes auto-load-only:True` (timeline entry 21) were built and unit-tested - including
  the schema migration exercised end-to-end against a real SQLite file - from a sandbox with
  no Discord/UEX credentials. Confirm on the next update/deploy: `tree.sync()` actually picks
  up the renamed `auto-load-only` parameter, and real UEX terminal data populates
  `is_auto_load` as expected once the 24h reference refresh has run.
- `Harvestables` (category id 87) is in the scanner's allowlist alongside `Commodities`
  (id 36) but wasn't independently verified against live data the way `Commodities` was -
  the user included it provisionally. Worth confirming it actually produces sane results,
  or dropping it, once there's live signal.
- `MIN_LISTINGS_FOR_FAIR_PRICE` (currently 3) and `SCANNER_STEAL_THRESHOLD` (currently
  0.65) are both tuning knobs, not settled constants - revisit if live results still look
  off after the threshold change.
- `bot/cogs/scanner.py` fetches `get_marketplace_listings(operation="sell")` without
  `id_item`, which per `docs/UEX_API_2.0_reference.md` means it's likely capped at 100
  rows server-side rather than unlocking the documented 1,000-row limit (needs `id_item`
  *and* `operation` together) - not fixed, see the API-facts note above for detail.
- `Local-model-handoff` remains available as a backup, but current development happens on
  `TestBranch`.
- **`scripts/deploy_and_backup.sh` had its first real-Pi run on 2026-09-06** (deploying
  `bcf9631` → `3ec9e9c`, see entry 51's staging note) - confirmed passwordless
  `sudo systemctl stop`/`start` works non-interactively, the plain `data/uexbot.sqlite3`
  default path is correct, the explicit-refspec fetch handles the Pi's main-only
  auto-fetch quirk, and the post-deploy service came up clean (18 cogs, 56 commands
  synced, no errors). **`scripts/revert_last_deploy.sh` still hasn't had a real-Pi run**
  (timeline entry 27) - its logic is verified against a fake git repo with stubbed
  `sudo`/`systemctl`/`cp`/`git` (most recently entries 49-51's harness rounds), but never
  against the actual `uex-trade-bot.service` unit or a real `data/uexbot.sqlite3`. Exercise
  it for real the next time a Pi deploy needs undoing, rather than assuming the harness
  coverage transfers completely.
- **Liquidity rating** is deliberately an indicator, not a predicted percentage chance of
  sale. It is bounded to 0-100 so users can interpret it at a glance. The history/movers view
  needs at least two hourly Marketplace snapshots before it can show a comparison.
- **Two open liquidity judgment calls**, both deliberate deferrals awaiting live results
  rather than oversights - decide them by looking at a real `/liquidity-rank`, not from first
  principles:
  - *Zero sell listings scores 0.* `compute_liquidity_score` returns `0.0` when `listings <= 0`,
    so an item with real demand and no competing sellers disappears from the leaderboard -
    arguably the single best thing to list. The guard conflates "no competition (opportunity)"
    with "no activity (irrelevant)".
  - *The fallback path over-scores.* When `negotiations_success`/`negotiations_open` are both
    absent, `compute_liquidity_score` falls back to `negotiations_count` and weights it at
    `1.0` - the *completed-sale* weight. So an item with 10 open negotiations and zero sales
    scores 29.41 through the fallback but 17.24 when the same reality is reported in detail
    (1.7x). Same class of defect as the buy-posting weight: a signal weighted as something
    stronger than it is. Fixing it means weighting the fallback nearer `WEIGHT_OPEN_NEGOTIATION`,
    or refusing to score without detail. Not decided.
- **Checked and dismissed:** an earlier review worried the 0-100 scale was so compressed that a
  leaderboard leader would read ~12/100. Recomputed against 503 real `marketplace_item_activity`
  rows, the top score is 84.21, the median nonzero score 26.15, and nothing scores 0. The worry
  came from reasoning about completed-sale counts alone; real items carry far larger *total*
  negotiation counts. The scale is fine - don't re-open this without new data.
- The footer text in `bot/cogs/liquidity.py` ("each buy posting adds a small demand bonus")
  described the *intended* behaviour and only became accurate once the buy-posting weight was
  lowered to 0.25 - see timeline item 10.
- **Terminal Data Health** uses UEX's explicit `last_update_days_limit`, `last_update_days`,
  and `last_update_days_percentage` fields for freshness, while
  `prices_updated_percentage` remains coverage only. `has_recent_reports` means pending,
  unconsolidated report ids exist and is retained only as diagnostic state—it must never
  influence freshness. `/price`, `/best-route`, and `/top-routes` warn on stale, unknown,
  or poorly covered terminals but stay quiet for healthy data.
- **Route Confidence Rating** is separate from profit and UEX's proprietary route score.
  `/best-route` and `/top-routes` show a 0-100 High/Medium/Low confidence rating based on
  terminal freshness, directional player-report depth, live stock/demand, and price volatility.
- **Supply & Demand History** is reconstructed from the change-only terminal observations,
  weighting each state by how long it remained active rather than counting database rows.
  `/terminal-history [commodity] [terminal]` shows supply and buyer-demand availability rates,
  the observed window, and state-change count; windows shorter than 24 hours are preliminary.
- **Route evidence and Practical Route Checks** carry UEX terminal ids through both cached and
  fallback route objects. Health, report-depth, and terminal-reference lookups use those ids,
  not names, because endpoint-specific names can include prefixes such as `Admin -`.
  `/best-route` and `/top-routes` surface container-size limits, missing cargo infrastructure,
  player-owned locations, and confirmed refuel, repair, or cargo-center services without
  changing route ranking.
- **Commodity Risk Labels** use collected UEX flags and remain separate from profit and route
  confidence. Route views label jurisdiction restrictions, explosion risk, quantum/time
  volatility, and recent gameplay bugs. `is_illegal` is worded as restricted in some
  jurisdictions, matching UEX's definition rather than overstating it as universal contraband.
  If the commodity reference row or any risk flag is missing, route views explicitly warn that
  risk metadata is unavailable rather than silently presenting the cargo as safe. The labels
  only inform: no setting leaves flagged cargo out of routes (the saved risk tolerance that
  did was removed, entry 114).
- **Mixed Routes** intentionally rank by estimated profit *after* ship, stock, demand, and
  optional budget limits. They do not include travel time/distance in the score, so the output
  retains cross-system and missing-distance warnings. A qualifying result must allocate at
  least two commodities; a commodity that can fill the ship alone remains a `/best-route`
  concern instead of being disguised as a mixed load.
- **Capital-ship cargo access** uses UEX vehicle `pad_type`/`is_loading_dock`, terminal
  `has_loading_dock`, and parent space-station `pad_types`/`has_loading_dock`. Do not infer
  orbital access from `planet_name`: UEX attaches orbiting stations to nearby planets. Also
  treat foreign-key value `0` as absent—real UEX terminal data uses both zero and null for
  missing relationships.
- **Digest freshness thresholds** follow collector schedules: terminal-market data warns
  after three hours; hourly liquidity and Marketplace data warn after two. The rating-shift
  queries request four gainers and four losers independently so one direction cannot crowd
  out the other, and the fields are separated to stay below Discord's 1,024-character limit.
- **Current staging state (2026-09-06)**: `TestBranch` is deployed and running live on the
  Pi (`uex-trade-bot.service`, host `arkwatcher`) - it is no longer just a local-validation
  branch. Local (PC) and the Pi's databases have been fully merged at least twice now; the
  established practice is to back up both sides before any such merge and pull the Pi's
  backup down to the PC afterward, so nothing valuable lives only on the Pi's disk. The full
  suite has 331 passing tests (see entries 45-57). Multiple separate threads so far, kept
  distinct rather than conflated into one round/gap count: the original audit-fix chain
  (entries 45-51 - 15 original findings plus 20 more gaps across five follow-up rounds,
  four external and one self-directed, all fixed), the trading-preferences feature chain
  (entries 52-55 - Saved Trading Preferences, default-ship consolidation, load-limiting
  explanations, and a first review round against all three that found 4 more P2 gaps,
  also fixed), a documentation-only addition to `CONTRIBUTING.md` (written in a separate
  session, not by this one - reviewed for soundness, no code implications), and a
  user-initiated investigation into `/multi-stop-route`'s budget/ROI relationship
  (entries 56-57 - a real candidate-selection bug found and fixed, then a follow-up
  `/diminishing-returns` command whose own development found one more gap in that same
  fix). The Pi was brought up to `f3fa649` (entry 55's commit) via
  `scripts/deploy_and_backup.sh` on 2026-09-06 - the `CONTRIBUTING.md` commit
  (`5082f3e`, docs-only, no deploy needed) and entries 56-57 (not yet committed as of
  this writing) have NOT been
  deployed, so the Pi is currently one commit behind `origin/TestBranch` (the docs-only
  one) plus however many entries 56-57 add once committed. Re-check git log on the Pi
  before assuming either point is still
  true, since it will drift the moment another round of fixes or features is committed
  without a matching deploy. The audit-fix chain alone has now run FIVE review rounds past
  the original audit, each finding real gaps in the round before it (5, then 2, then 9,
  then 3, then 1) - there is no established pattern of the count trending to zero, so
  don't assume round N+1 won't find anything just because round N's count was small (the
  9-then-3 dip already looked like convergence before the next round showed it wasn't a
  trend, just variance). The newer trading-preferences chain is only one round in (4
  gaps) - too early to draw any trend conclusion from, but the audit-fix chain's own
  history argues against assuming a second round would find nothing. Re-check live
  service and branch state rather than assuming this point-in-time
  operational note is still current.
- **Current staging state, updated (2026-09-13)**: the entry above was flagged stale by a
  third-party audit review (of `165d20d..f8886a6`) that explicitly called out its 331-test
  count and 2026-09-06 snapshot as out of date - confirmed correct, and left as its own
  historical record above rather than rewritten in place, since this file's own convention
  is to append a new dated note rather than edit history away. Since that snapshot: the
  full suite has grown to 656 passing tests; `TestBranch` is at `2343465` (a 4-defect audit
  fix round - sell/buy demand filtering, broadened route-progression exception handling,
  Discord field-size guards extended to `/refinery-advisor` and `/where-to-mine`, and
  refinery-yields coverage tracking - see `ROADMAP.md`'s corresponding entries), and this
  commit is confirmed deployed and running live on the Pi (`uex-trade-bot.service`,
  20 cogs, 65 commands synced, verified via `journalctl` with no errors). GitHub Actions CI
  (`.github/workflows/tests.yml`) was already running on every push/PR, but had actually
  been failing silently for at least the last several TestBranch commits (a handful of
  pre-existing unused-import/unused-variable `ruff --select F` findings in test files,
  unrelated to any of those commits' own changes) precisely because nothing required it to
  pass - fixed, and `TestBranch` now has branch protection requiring the `pytest` check
  before merge, closing the audit's "add CI as a required merge gate" recommendation. As
  always: re-check `git log`/`systemctl status uex-trade-bot`/the Actions tab before
  assuming any of this stays true indefinitely - this is a point-in-time note, not a live
  dashboard.
- The data collectors in `bot/cogs/intelligence.py` only pay off once they've been running a
  while - most of the `ROADMAP.md` intelligence backlog depends on accumulated history, so
  those features will look broken/empty if built and tested against a fresh database.

