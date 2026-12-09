"""Voice ranks (bot/uex/voice_ranks.py, bot/cogs/voice_ranks.py).

Guarantees under test: a minute counts only with 2+ members who aren't bots or deafened, never in
the AFK channel, double in the Ops category, up to the daily cap; a rank-up is announced once and
gives the one rank role; an op is 3+ people for 30+ minutes, attended by those there for half of
it, and survives a restart; roles are put right by the check; /rank and the leaderboard read
right, escape names and say audio is never read; an event's XP is counted where its attendance
is, and its recap is one reply on its card, with no pings.
"""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import discord
from cryptography.fernet import Fernet

from bot.cogs.voice_ranks import (
    ANNOUNCE_CHANNEL_ID, OPS_CATEGORY_ID, PRIVACY_NOTE, VoiceRanks, ladder_text, leaderboard_text, rank_text,
)
from bot.db.database import Database
from bot.uex.voice_ranks import (
    OP_GRACE_MINUTES, RECAP_LINES, OpSession, counted_members, event_recap_text, hours, op_attendees, op_step, progress, rank_index, season_name,
    season_start, week_start,
)

GUILD_ID = 1132378045232197694
AFK_ID = 1161450821750378516
T0 = datetime(2026, 10, 26, 18, 0, tzinfo=timezone.utc)


# -- the rules ------------------------------------------------------------------

def _m(user_id, *, bot=False, self_deaf=False, deaf=False, self_mute=False, name=None):
    return NS(id=user_id, bot=bot, voice=NS(self_deaf=self_deaf, deaf=deaf, self_mute=self_mute),
              display_name=name or f"Member{user_id}", mention=f"<@{user_id}>", roles=[])


def _vc(channel_id, members, category_id=None):
    return NS(id=channel_id, members=members, category_id=category_id)


def test_a_minute_counts_only_with_two_people_who_can_hear_and_never_in_afk():
    pair = [_m(1), _m(2, self_mute=True)]
    assert [m.id for m in counted_members(_vc(10, pair), AFK_ID)] == [1, 2], "muted still counts"
    assert counted_members(_vc(AFK_ID, pair), AFK_ID) == []
    assert counted_members(_vc(10, [_m(1)]), AFK_ID) == [], "alone"
    assert counted_members(_vc(10, [_m(1), _m(2, bot=True)]), AFK_ID) == [], "a bot isn't company"
    assert counted_members(_vc(10, [_m(1), _m(2, self_deaf=True)]), AFK_ID) == [], "nor is someone deafened"
    assert counted_members(_vc(10, [_m(1), _m(2, deaf=True)]), AFK_ID) == []
    assert [m.id for m in counted_members(_vc(10, [_m(1), _m(2), _m(3, self_deaf=True)]), AFK_ID)] == [1, 2]


def test_the_ladder_and_progress():
    assert [rank_index(x) for x in (0, 59, 60, 299, 300, 60_000, 10**7)] == [-1, -1, 0, 0, 1, 8, 8]
    p = progress(600)
    assert (p.rank, p.next_rank, p.needed, round(p.fraction, 2)) == ("Crewman", "Specialist", 300, 0.5)
    top = progress(70_000)
    assert (top.rank, top.next_rank, top.needed) == ("Admiral", None, 0)
    ops = progress(14, (("Operator", 5), ("Veteran Operator", 15)))
    assert (ops.rank, ops.next_rank, ops.needed) == ("Operator", "Veteran Operator", 1)


def test_weeks_start_monday_and_seasons_are_quarters():
    assert week_start(date(2026, 10, 26)) == date(2026, 10, 26)
    assert week_start(date(2026, 11, 1)) == date(2026, 10, 26)
    assert season_start(date(2026, 12, 31)) == date(2026, 10, 1) and season_name(date(2026, 12, 31)) == "Q4 2026"
    assert season_start(date(2027, 1, 1)) == date(2027, 1, 1)


def test_an_op_needs_three_people_for_thirty_minutes_and_half_of_it_to_attend():
    session, ended = None, None
    crew, late = {1, 2, 3}, {1, 2, 3, 4}
    for minute in range(40):
        people = late if minute >= 25 else crew  # 4 joins for the last 15 of 40 minutes
        session, ended = op_step(session, people, T0 + timedelta(minutes=minute))
        assert ended is None
    for minute in range(OP_GRACE_MINUTES - 1):
        session, ended = op_step(session, {1}, T0)
        assert ended is None, "a short gap doesn't end it"
    session, ended = op_step(session, {1}, T0)
    assert session is None and ended.minutes == 40
    assert op_attendees(ended) == [1, 2, 3], "15 of 40 minutes isn't half"
    short = OpSession(started_at=T0, minutes=29, present={1: 29, 2: 29, 3: 29})
    assert op_attendees(short) == []
    assert op_step(None, {1, 2}, T0) == (None, None), "two people aren't an op"


# -- the cog ------------------------------------------------------------------

class FakeMember:
    def __init__(self, user_id, *, bot=False, self_deaf=False, name=None):
        self.id, self.bot = user_id, bot
        self.voice = NS(self_deaf=self_deaf, deaf=False, self_mute=False)
        self.display_name = name or f"Member{user_id}"
        self.mention = f"<@{user_id}>"
        self.roles = []

    async def add_roles(self, *roles, reason=None):
        self.roles += [r for r in roles if r not in self.roles]

    async def remove_roles(self, *roles, reason=None):
        self.roles = [r for r in self.roles if r not in roles]


def _role(role_id, name, permissions=0, members=()):
    return NS(id=role_id, name=name, permissions=NS(value=permissions), managed=False, members=list(members))


class FakeGuild:
    def __init__(self, *, can_manage_roles=True):
        self.id = GUILD_ID
        self.afk_channel = NS(id=AFK_ID)
        self.voice_channels, self.stage_channels, self.roles, self.created, self.members = [], [], [], [], {}
        self.can_manage_roles = can_manage_roles
        self.create_delay = 0.0   # seconds create_role takes; long enough for another caller to run

    def get_member(self, user_id):
        return self.members.get(user_id)

    def get_role(self, role_id):
        return next((r for r in self.roles if r.id == role_id), None)

    async def create_role(self, name, reason=None):
        """Like the real one: an HTTP round trip (other tasks run meanwhile), and the new role isn't
        in `roles` (the cache) until the gateway says so."""
        await asyncio.sleep(self.create_delay)
        if not self.can_manage_roles:
            raise discord.Forbidden(NS(status=403, reason="Forbidden"), "Missing Permissions")
        role = _role(9000 + len(self.created), name)
        self.created.append(role)
        return role

    def put(self, channel_id, members, category_id=None):
        """Seat these members in a voice channel (replacing whoever was there)."""
        for m in members:
            self.members[m.id] = m
        self.voice_channels = [c for c in self.voice_channels if c.id != channel_id]
        self.voice_channels.append(NS(id=channel_id, members=list(members), category_id=category_id))


async def _make(tmp_path, guild, db=None):
    if db is None:
        db = Database(tmp_path / "voice.sqlite3", Fernet(Fernet.generate_key()))
        await db.init()
    posts = []

    async def send(content=None, **kwargs):
        posts.append((content, kwargs.get("allowed_mentions")))

    channel = NS(id=ANNOUNCE_CHANNEL_ID, guild=guild, send=send)
    bot = NS(db=db, get_channel=lambda cid: channel if cid == ANNOUNCE_CHANNEL_ID else None)
    return VoiceRanks(bot, start_loop=False), db, posts


def _sql(tmp_path, statement, params=()):
    conn = sqlite3.connect(tmp_path / "voice.sqlite3")
    rows = conn.execute(statement, params).fetchall()
    conn.commit()
    conn.close()
    return rows


def test_a_minute_credits_xp_double_in_ops_and_nothing_in_afk(tmp_path):
    async def run():
        guild = FakeGuild()
        a, b, c, d, e, f = (FakeMember(i) for i in range(1, 7))
        guild.put(10, [a, b, FakeMember(99, bot=True)])
        guild.put(20, [c, d], category_id=OPS_CATEGORY_ID)
        guild.put(AFK_ID, [e, f])
        cog, db, _posts = await _make(tmp_path, guild)
        await cog.count_minute(T0)
        await cog.count_minute(T0 + timedelta(minutes=1))
        return {r["user_id"]: (r["xp"], r["minutes"]) for r in await db.get_voice_members(GUILD_ID)}

    assert asyncio.run(run()) == {1: (2, 2), 2: (2, 2), 3: (4, 2), 4: (4, 2)}


def test_the_daily_cap_stops_counting_until_the_next_utc_day(tmp_path):
    async def run():
        db = Database(tmp_path / "voice.sqlite3", Fernet(Fernet.generate_key()))
        await db.init()
        got = [await db.credit_voice_minute(GUILD_ID, "2026-10-26", [(1, 2)], 3) for _ in range(5)]
        next_day = await db.credit_voice_minute(GUILD_ID, "2026-10-27", [(1, 2)], 3)
        return got, next_day, await db.get_voice_member(GUILD_ID, 1)

    got, next_day, member = asyncio.run(run())
    assert [len(g) for g in got] == [1, 1, 1, 0, 0] and got[2] == [(1, 4, 6)]
    assert next_day == [(1, 6, 8)] and (member["xp"], member["minutes"]) == (8, 4)


def test_a_rank_up_is_announced_once_and_swaps_the_role(tmp_path):
    async def run():
        guild = FakeGuild()
        a, b = FakeMember(1, name="Nova"), FakeMember(2)
        guild.put(10, [a, b])
        cog, db, posts = await _make(tmp_path, guild)
        await cog.count_minute(T0)
        _sql(tmp_path, "UPDATE voice_members SET xp = 59 WHERE user_id = 1")
        await cog.count_minute(T0 + timedelta(minutes=1))   # 59 -> 60: Cadet
        await cog.count_minute(T0 + timedelta(minutes=2))
        cadet_roles = [r.name for r in a.roles]
        _sql(tmp_path, "UPDATE voice_members SET xp = 299 WHERE user_id = 1")
        await cog.count_minute(T0 + timedelta(minutes=3))   # Crewman
        return posts, cadet_roles, [r.name for r in a.roles], [r.name for r in guild.created]

    posts, cadet_roles, roles, created = asyncio.run(run())
    assert [p[0] for p in posts] == ["🎖️ <@1> has been promoted to **Cadet**! (60 XP)",
                                     "🎖️ <@1> has been promoted to **Crewman**! (300 XP)"]
    assert posts[0][1].users[0].id == 1 and not posts[0][1].everyone
    assert cadet_roles == ["Cadet"] and roles == ["Crewman"], "only the highest rank is held"
    assert len(created) == 13 and "Wing Commander" in created


def test_without_manage_roles_the_rank_up_is_still_announced(tmp_path):
    async def run():
        guild = FakeGuild(can_manage_roles=False)
        a = FakeMember(1)
        guild.put(10, [a, FakeMember(2)])
        cog, _db, posts = await _make(tmp_path, guild)
        await cog.count_minute(T0)
        _sql(tmp_path, "UPDATE voice_members SET xp = 59 WHERE user_id = 1")
        await cog.count_minute(T0 + timedelta(minutes=1))
        return posts, a.roles

    posts, roles = asyncio.run(run())
    assert len(posts) == 1 and roles == []


def _op_minutes(cog, guild, start, count, people):
    async def run():
        for minute in range(count):
            guild.put(20, people, category_id=OPS_CATEGORY_ID)
            await cog.count_minute(start + timedelta(minutes=minute))
    return run()


def test_an_op_is_counted_for_who_attended_and_five_hours_at_ops_earns_operator(tmp_path):
    async def run():
        guild = FakeGuild()
        crew = [FakeMember(i) for i in (1, 2, 3)]
        cog, db, posts = await _make(tmp_path, guild)
        await cog.count_minute(T0)  # creates nobody's row; seed person 1 at 4 ops, 4h 40m at them
        _sql(tmp_path, "INSERT INTO voice_members (guild_id, user_id, ops, op_rank_index, op_minutes) "
             "VALUES (?, 1, 4, -1, 280)", (GUILD_ID,))
        await _op_minutes(cog, guild, T0, 31, crew)
        await _op_minutes(cog, guild, T0 + timedelta(minutes=31), OP_GRACE_MINUTES, crew[:1])
        members = {r["user_id"]: (r["ops"], r["op_minutes"]) for r in await db.get_voice_members(GUILD_ID)}
        ops = _sql(tmp_path, "SELECT minutes FROM voice_ops")
        attended = _sql(tmp_path, "SELECT user_id FROM voice_op_attendance ORDER BY user_id")
        return members, ops, attended, posts, [r.name for r in crew[0].roles], await db.load_op_session(GUILD_ID)

    members, ops, attended, posts, roles, saved = asyncio.run(run())
    assert ops == [(31,)] and attended == [(1,), (2,), (3,)]
    assert [members[i][0] for i in (1, 2, 3)] == [5, 1, 1]
    assert [members[i][1] for i in (2, 3)] == [31, 31] and members[1][1] >= 311, "every minute of the op"
    rank_ups = [p[0] for p in posts if p[0].startswith("🎯")]
    assert rank_ups == [f"🎯 <@1> has earned **Operator**: {hours(members[1][1])} at ops."]
    assert sum("**Cadet**" in p[0] for p in posts) == 3, "31 minutes at double XP is 62: Cadet too"
    assert sorted(roles) == ["Cadet", "Operator"], "one role from each ladder"
    assert saved is None


def test_an_op_carries_on_through_a_restart_and_one_that_ended_meanwhile_is_counted(tmp_path):
    async def run():
        guild = FakeGuild()
        crew = [FakeMember(i) for i in (1, 2, 3)]
        cog, db, _ = await _make(tmp_path, guild)
        await _op_minutes(cog, guild, T0, 20, crew)
        restarted, _, _ = await _make(tmp_path, guild, db)     # a restart: memory gone, DB kept
        await _op_minutes(restarted, guild, T0 + timedelta(minutes=20), 15, crew)
        await _op_minutes(restarted, guild, T0 + timedelta(minutes=35), OP_GRACE_MINUTES, [])
        one_op = _sql(tmp_path, "SELECT minutes FROM voice_ops")
        # Another op that the bot was down for the end of: counted on the first minute back.
        await _op_minutes(restarted, guild, T0 + timedelta(hours=2), 40, crew)
        later, _, _ = await _make(tmp_path, guild, db)
        await _op_minutes(later, guild, T0 + timedelta(hours=5), 1, [])
        return one_op, _sql(tmp_path, "SELECT minutes FROM voice_ops ORDER BY id")

    one_op, both = asyncio.run(run())
    assert one_op == [(35,)], "one op of 35 minutes, not two short ones"
    assert both == [(35,), (40,)]


def test_the_role_check_puts_wrong_roles_right(tmp_path):
    async def run():
        guild = FakeGuild()
        a = FakeMember(1)
        guild.members[1] = a
        cog, db, posts = await _make(tmp_path, guild)
        roles = await cog._rank_roles(guild)
        a.roles = [roles["Admiral"], roles["Wing Commander"]]
        _sql(tmp_path, "INSERT INTO voice_members (guild_id, user_id, xp, minutes, ops) VALUES (?, 1, 400, 400, 0)",
             (GUILD_ID,))
        await VoiceRanks.reconcile.coro(cog)
        return [r.name for r in a.roles], posts

    roles, posts = asyncio.run(run())
    assert roles == ["Crewman"] and posts == [], "fixed quietly, nothing announced"


def test_rank_text():
    assert rank_text("Nova", None, 0) == f"🎖️ **Nova** has no voice time yet.\n{PRIVACY_NOTE}"
    text = rank_text("Nova", {"xp": 600, "minutes": 480, "ops": 7, "op_minutes": 720}, 95)
    assert text.splitlines()[:4] == [
        "🎖️ **Nova** · **Crewman**",
        "`▰▰▰▰▰▱▱▱▱▱` 300 XP to **Specialist**",
        "600 XP · 8h 0m in voice · this week 1h 35m",
        "🎯 12h 0m at ops · 7 ops attended · **Operator** (3h 0m more to Veteran Operator)",
    ]
    assert "never audio" in text


def test_the_leaderboard_skips_who_left_escapes_names_and_shows_your_place():
    members = {i: NS(display_name=f"P{i}") for i in range(1, 14)}
    members[1] = NS(display_name="@everyone *x*")
    rows = [{"user_id": i, "xp": 1000 - i, "minutes": 600} for i in range(1, 15)]  # 14 has left
    text = leaderboard_text("This week", rows, "week", members.get, viewer_id=13)
    lines = text.splitlines()
    assert lines[0] == "🏆 **Voice leaderboard · This week**"
    assert lines[1] == "1. @​everyone \\*x\\* · 999 XP · 10h 0m"
    assert len(lines) == 12 and lines[-1] == "-# You: 13. P13 · 987 XP · 10h 0m"
    assert leaderboard_text("All time", [], "all", members.get, 1).endswith("Nobody yet - hop in voice with someone.")


def test_the_weekly_board_counts_only_this_week(tmp_path):
    async def run():
        db = Database(tmp_path / "voice.sqlite3", Fernet(Fernet.generate_key()))
        await db.init()
        await db.credit_voice_minute(GUILD_ID, "2026-10-25", [(1, 1)], 300)   # last Sunday
        await db.credit_voice_minute(GUILD_ID, "2026-10-26", [(2, 2)], 300)   # this Monday
        return (await db.voice_totals_since(GUILD_ID, "2026-10-26"), await db.voice_totals_since(GUILD_ID, None))

    week, all_time = asyncio.run(run())
    assert week == [{"user_id": 2, "xp": 2, "minutes": 1}]
    assert [r["user_id"] for r in all_time] == [2, 1]


def test_a_rank_already_announced_is_never_announced_again(tmp_path):
    """Each op after five hours leaves you an Operator: only the one that got you there announces it."""
    async def run():
        guild = FakeGuild()
        crew = [FakeMember(i) for i in (1, 2, 3)]
        cog, db, posts = await _make(tmp_path, guild)
        _sql(tmp_path, "INSERT INTO voice_members (guild_id, user_id, ops, op_minutes) VALUES (?, 1, 4, 280)",
             (GUILD_ID,))
        for op in range(2):
            start = T0 + timedelta(hours=op)
            await _op_minutes(cog, guild, start, 30, crew)
            await _op_minutes(cog, guild, start + timedelta(minutes=30), OP_GRACE_MINUTES, [])
        claims = [await db.claim_voice_rank(GUILD_ID, 2, i) for i in (0, 0, 1, 0)]
        return [p[0] for p in posts if p[0].startswith("🎯")], claims

    op_posts, claims = asyncio.run(run())
    assert len(op_posts) == 1 and op_posts[0].startswith("🎯 <@1> has earned **Operator**: 5h ")
    assert claims == [False, False, True, False], "person 2 already announced Cadet (index 0)"


def test_rank_roles_are_remembered_by_id_so_renames_and_look_alikes_change_nothing(tmp_path):  # COMM-8
    async def run():
        guild = FakeGuild()
        cadet_role = _role(400, "Cadet")                          # already on the server: adopted
        staff_officer = _role(401, "Officer", permissions=8)      # a staff role with permissions
        guild.roles = [staff_officer, cadet_role]
        a = FakeMember(1)
        guild.members[1] = a
        cog, db, _posts = await _make(tmp_path, guild)
        # Two callers at once (the minute's rank-up and the role check), the cache not caught up,
        # each creation taking a real round trip.
        guild.create_delay = 0.05
        first, second = await asyncio.gather(cog._rank_roles(guild), cog._rank_roles(guild))
        made = len(guild.created)
        guild.roles += guild.created                               # the gateway catches up
        cadet_role.name = "Cadet ⭐"                                # staff rename it
        guild.roles.append(_role(402, "Crewman"))                  # and a look-alike appears
        restarted, _, _ = await _make(tmp_path, guild, db)         # memory gone, database kept
        again = await restarted._rank_roles(guild)
        _sql(tmp_path, "INSERT INTO voice_members (guild_id, user_id, xp, minutes) VALUES (?, 1, 400, 400)",
             (GUILD_ID,))
        await VoiceRanks.reconcile.coro(restarted)
        return first, second, made, again, a.roles

    first, second, made, again, roles = asyncio.run(run())
    assert made == 12, "13 roles, Cadet adopted: none made twice by two callers at once"
    assert first["Cadet"].id == 400 and first["Officer"].id != 401, "a role with permissions is never adopted"
    assert {n: r.id for n, r in first.items()} == {n: r.id for n, r in second.items()} == \
        {n: r.id for n, r in again.items()}
    assert again["Crewman"].id != 402 and [r.id for r in roles] == [first["Crewman"].id]


def test_a_rank_role_staff_delete_is_made_again_and_the_one_members_hold_is_adopted(tmp_path):  # COMM-8
    async def run():
        guild = FakeGuild()
        a = FakeMember(1)
        lookalike, held = _role(410, "Crewman"), _role(411, "Crewman", members=[a])
        guild.roles = [lookalike, held]                             # the look-alike sits lower
        cog, _db, _posts = await _make(tmp_path, guild)
        first = await cog._rank_roles(guild)
        guild.roles += guild.created                               # the gateway catches up
        await cog._rank_roles(guild)
        deleted = first["Cadet"]
        guild.roles.remove(deleted)                                # staff delete it
        again = await cog._rank_roles(guild)
        return first, deleted, again, len(guild.created)

    first, deleted, again, made = asyncio.run(run())
    assert first["Crewman"].id == 411, "of two harmless roles by the name, the one members hold"
    assert again["Cadet"] is not deleted and again["Cadet"].id != deleted.id and made == 13


def test_a_busy_database_never_stops_a_claimed_rank_up_being_announced(tmp_path):
    async def run():
        guild = FakeGuild()
        a, b = FakeMember(1), FakeMember(2)
        guild.put(10, [a, b])
        cog, db, posts = await _make(tmp_path, guild)
        await cog.count_minute(T0)
        _sql(tmp_path, "UPDATE voice_members SET xp = 59 WHERE user_id = 1")
        db.get_managed_roles = AsyncMock(side_effect=sqlite3.OperationalError("database is locked"))
        await cog.count_minute(T0 + timedelta(minutes=1))           # 59 -> 60: Cadet, claimed
        locked_posts = list(posts)
        del db.get_managed_roles                                    # reads work again, saves don't
        db.save_managed_role = AsyncMock(side_effect=sqlite3.OperationalError("database is locked"))
        await cog.reconcile.coro(cog)
        return locked_posts, a.roles

    posts, roles = asyncio.run(run())
    assert len(posts) == 1 and "Cadet" in posts[0][0], "announced even though the roles couldn't be read"
    assert [r.name for r in roles] == ["Cadet"], "a role whose id couldn't be saved is still given"


def test_the_leaderboard_says_it_ranks_xp_not_time():  # COMM-9
    description = VoiceRanks.rank_leaderboard.description
    assert "XP" in description and "double in Ops" in description and len(description) <= 100


# -- ops from event cards ------------------------------------------------------------

async def _card(db, starts_at, *, state="open", attendance=(), signups=None, creator_id=None):
    """A card; `signups` (user_id -> 'going' or 'maybe') defaults to everyone in `attendance` going."""
    card = await db.create_event_card(guild_id=GUILD_ID, event_id=int(starts_at.timestamp()),
                                      starts_at=int(starts_at.timestamp()), channel_id=1, repeats=None,
                                      name="Mining Mondays", voice_channel_id=55, creator_id=creator_id)
    if state != "open":
        await db.set_event_card_state(card, state, only_from=("open", "started"))
    if signups is None:
        signups = {user_id: "going" for user_id, _ in attendance}
    for queued, (user_id, status) in enumerate(sorted(signups.items())):
        await db.save_event_signup(card, user_id, status=status, role=None, queued=float(queued))
    for user_id, minutes in attendance:
        for _ in range(minutes):
            await db.credit_event_minute(card, [user_id])
    return card


def test_an_event_ops_attendees_get_an_op_once_it_is_over_wherever_it_was_held(tmp_path):
    async def run():
        guild = FakeGuild()
        cog, db, posts = await _make(tmp_path, guild)
        for user_id in (1, 2, 3):
            guild.members[user_id] = FakeMember(user_id)
        _sql(tmp_path, "INSERT INTO voice_members (guild_id, user_id, ops, op_rank_index, op_minutes) "
             "VALUES (?, 1, 4, -1, 280)", (GUILD_ID,))
        start = T0 - timedelta(hours=2)
        running = await _card(db, start, state="started", attendance=[(1, 40), (2, 35), (3, 20)])
        await cog.credit_event_ops(guild, T0)
        during = {r["user_id"]: (r["ops"], r["op_minutes"]) for r in await db.get_voice_members(GUILD_ID)}
        await db.set_event_card_state(running, "ended", only_from=("open", "started"))
        await cog.credit_event_ops(guild, T0 + timedelta(minutes=1))
        await cog.credit_event_ops(guild, T0 + timedelta(minutes=2))  # once only
        after = {r["user_id"]: (r["ops"], r["op_minutes"]) for r in await db.get_voice_members(GUILD_ID)}
        await _card(db, start - timedelta(days=1), state="cancelled", attendance=[(2, 90)])
        await _card(db, start - timedelta(days=2), state="started", attendance=[(2, 90)])  # left Started: 6 hours
        await cog.credit_event_ops(guild, T0 + timedelta(minutes=3))
        later = {r["user_id"]: (r["ops"], r["op_minutes"]) for r in await db.get_voice_members(GUILD_ID)}
        return during, after, later, [p[0] for p in posts if p[0].startswith("🎯")]

    during, after, later, rank_ups = asyncio.run(run())
    assert during == {1: (4, 280)}, "nothing while it's running"
    assert after == {1: (5, 320), 2: (1, 35), 3: (0, 20)}, "every minute counts; 30+ is also an op attended"
    assert later == {1: (5, 320), 2: (2, 125), 3: (0, 20)}, (
        "a cancelled op never counts; one left Started counts once its hours are up")
    assert rank_ups == ["🎯 <@1> has earned **Operator**: 5h 20m at ops."]


def test_an_op_in_ops_that_is_also_an_event_op_counts_once(tmp_path):
    async def run():
        guild = FakeGuild()
        crew = [FakeMember(i) for i in (1, 2, 3)]
        cog, db, _posts = await _make(tmp_path, guild)
        card = await _card(db, T0, state="started", attendance=[(1, 36), (2, 36), (4, 36)])
        await _op_minutes(cog, guild, T0, 31, crew)  # the same op, 3 in Ops: counted for 1, 2, 3
        await _op_minutes(cog, guild, T0 + timedelta(minutes=31), OP_GRACE_MINUTES, crew[:1])
        await db.set_event_card_state(card, "ended", only_from=("open", "started"))
        await cog.credit_event_ops(guild, T0 + timedelta(minutes=40))
        return {r["user_id"]: (r["ops"], r["op_minutes"]) for r in await db.get_voice_members(GUILD_ID) if r["ops"]}

    got = asyncio.run(run())
    assert {uid: ops for uid, (ops, _) in got.items()} == {1: 1, 2: 1, 3: 1, 4: 1}, "4 was only in the event's channel"
    assert (got[2][1], got[3][1], got[4][1]) == (36, 31, 36), (
        "the same op's time once: the Ops session's 31 minutes, topped up to the card's 36")


def test_op_time_already_credited_is_filled_in_at_startup_and_a_rank_it_earns_is_announced(tmp_path):
    async def run():
        guild = FakeGuild()
        guild.members[1] = FakeMember(1)
        cog, db, posts = await _make(tmp_path, guild)
        card = await _card(db, T0, state="ended", attendance=[(1, 320), (2, 20)])
        # credited before op time existed: only the 30+ minute attendee, as an op
        _sql(tmp_path, "INSERT INTO voice_ops (id, guild_id, started_at, ended_at, minutes, card_id) "
             "VALUES (1, ?, '2026-10-26 18:00:00', '2026-10-27 00:00:00', 320, ?)", (GUILD_ID, card))
        _sql(tmp_path, "INSERT INTO voice_op_attendance (op_id, user_id, minutes) VALUES (1, 1, 320)")
        _sql(tmp_path, "INSERT INTO voice_members (guild_id, user_id, ops) VALUES (?, 1, 1)", (GUILD_ID,))
        _sql(tmp_path, "UPDATE event_cards SET ops_credited = 1 WHERE card_id = ?", (card,))
        await db.init()  # the next start-up
        members = {r["user_id"]: (r["ops"], r["op_minutes"]) for r in await db.get_voice_members(GUILD_ID)}
        await VoiceRanks.reconcile.coro(cog)
        await VoiceRanks.reconcile.coro(cog)
        return members, [p[0] for p in posts if p[0].startswith("🎯")], [r.name for r in guild.members[1].roles]

    members, rank_ups, roles = asyncio.run(run())
    assert members == {1: (1, 320), 2: (0, 20)}, "the 20 minutes the 30-minute rule left out count as op time"
    assert rank_ups == ["🎯 <@1> has earned **Operator**: 5h 20m at ops."], "announced once"
    assert roles == ["Operator"]


def test_an_events_recap_lists_everyone_there_most_xp_first():
    text = event_recap_text("Mining Mondays", {1: 30, 2: 95, 3: 95, 4: 12}, {2: 95, 3: 120, 1: 30})
    assert text.splitlines() == [
        "📊 **Mining Mondays** recap: 4 people there, 245 XP earned",
        "<@3> · +120 XP · 1h 35m at the op",
        "<@2> · +95 XP · 1h 35m at the op",
        "<@1> · +30 XP · 30m at the op",
        "<@4> · +0 XP · 12m at the op",
        "-# Voice XP: 1 a minute in voice with others, 2 in Ops, up to 5h a day. "
        "Time at the op counts toward Ops ranks if you're on the card (Going or Maybe). `/rank` shows yours.",
    ]
    assert "1 person there" in event_recap_text("Solo", {1: 5}, {})
    crowd = event_recap_text("Big Op", {uid: 600 for uid in range(1, 101)}, {uid: 1000 for uid in range(1, 101)})
    assert len(crowd) <= 2000 and f"…and {100 - RECAP_LINES} more" in crowd


def test_an_event_gets_one_recap_reply_on_its_card_with_the_xp_earned_there(tmp_path):
    async def run():
        guild = FakeGuild()
        a, b, c, d, e, f = (FakeMember(i) for i in range(1, 7))
        guild.put(55, [a, b])                                # the event's voice channel
        guild.put(20, [c, d], category_id=OPS_CATEGORY_ID)   # Ops: double XP
        guild.put(30, [e, f])                                # not at the event
        cog, db, posts = await _make(tmp_path, guild)
        replies = []

        async def send(content=None, **kwargs):
            replies.append((content, kwargs))
            return NS(id=900 + len(replies))

        events = NS(id=1, send=send)
        announce = cog.bot.get_channel
        cog.bot.get_channel = lambda cid: events if cid == 1 else announce(cid)
        card = await _card(db, T0, state="started", signups={uid: "going" for uid in (1, 2, 3, 4, 7)})
        _sql(tmp_path, "UPDATE event_cards SET message_id = 500 WHERE card_id = ?", (card,))
        for minute in range(2):
            await cog.count_minute(T0 + timedelta(minutes=minute))
            await db.credit_event_minute(card, [1, 2, 3, 4])
        await db.credit_event_minute(card, [7])              # there a minute, alone: no XP
        await db.set_event_card_state(card, "ended", only_from=("open", "started"))
        await cog.count_minute(T0 + timedelta(minutes=2))    # over: no more event XP, and the recap
        await cog.credit_event_ops(guild, T0 + timedelta(minutes=3))
        return replies, await db.event_xp(card), await db.event_card_posts(card)

    replies, xp, kept = asyncio.run(run())
    assert xp == {1: 2, 2: 2, 3: 4, 4: 4}, "2 a minute in Ops, 1 in the event's channel, nothing elsewhere"
    assert len(replies) == 1, "posted once"
    content, kwargs = replies[0]
    assert content.splitlines()[:6] == [
        "📊 **Mining Mondays** recap: 5 people there, 12 XP earned",
        "<@3> · +4 XP · 2m at the op",
        "<@4> · +4 XP · 2m at the op",
        "<@1> · +2 XP · 2m at the op",
        "<@2> · +2 XP · 2m at the op",
        "<@7> · +0 XP · 1m at the op",
    ]
    assert kwargs["reference"].message_id == 500, "a reply on the card"
    mentions = kwargs["allowed_mentions"]
    assert (mentions.users, mentions.roles, mentions.everyone) == (False, False, False), "names, no pings"
    assert 901 in kept, "cleared from #events with the card"


def test_only_those_on_the_card_or_its_creator_get_op_time_and_the_recap_says_who_didnt(tmp_path):
    async def run():
        guild = FakeGuild()
        cog, db, _posts = await _make(tmp_path, guild)
        replies = []

        async def send(content=None, **kwargs):
            replies.append(content)
            return NS(id=900)

        announce = cog.bot.get_channel
        cog.bot.get_channel = lambda cid: NS(id=1, send=send) if cid == 1 else announce(cid)
        card = await _card(db, T0, state="ended", creator_id=4,
                           attendance=[(1, 40), (2, 40), (3, 90), (4, 40), (5, 10)],
                           signups={1: "going", 2: "maybe", 6: "going"})   # 6 signed up, never came
        _sql(tmp_path, "UPDATE event_cards SET message_id = 500 WHERE card_id = ?", (card,))
        await db.add_event_xp(card, [(1, 40), (2, 40), (3, 90), (4, 40), (5, 10)])
        await cog.credit_event_ops(guild, T0 + timedelta(hours=1))
        await db.init()  # a restart's fill-in of op time leaves them out too
        return {r["user_id"]: (r["ops"], r["op_minutes"]) for r in await db.get_voice_members(GUILD_ID)}, replies

    members, replies = asyncio.run(run())
    assert members == {1: (1, 40), 2: (1, 40), 4: (1, 40)}, "Going, Maybe and the creator; 3 and 5 only sat in"
    assert replies[0].splitlines()[1:6] == [
        "<@1> · +40 XP · 40m at the op",
        "<@2> · +40 XP · 40m at the op",
        "<@4> · +40 XP · 40m at the op",
        "<@3> · +90 XP · not on the card, so no op time",
        "<@5> · +10 XP · not on the card, so no op time",
    ]


def test_no_recap_for_a_card_already_cleared_or_with_nobody_there(tmp_path):
    async def run():
        guild = FakeGuild()
        cog, db, _posts = await _make(tmp_path, guild)
        sent = []

        async def send(content=None, **kwargs):
            sent.append(content)
            return NS(id=1)

        cog.bot.get_channel = lambda cid: NS(id=cid, send=send)
        cleared = await _card(db, T0, state="ended", attendance=[(1, 40)])        # message_id NULL
        empty = await _card(db, T0 + timedelta(hours=1), state="ended")
        _sql(tmp_path, "UPDATE event_cards SET message_id = 500 WHERE card_id = ?", (empty,))
        await cog.credit_event_ops(guild, T0 + timedelta(hours=2))
        return sent, cleared

    sent, _ = asyncio.run(run())
    assert [s for s in sent if s and s.startswith("📊")] == []


def test_ranks_lists_both_ladders_and_marks_where_you_are():
    text = ladder_text({"xp": 520, "op_minutes": 650})
    lines = text.splitlines()
    assert lines[1:4] == ["✅ Cadet · 60 XP", "✅ Crewman · 300 XP", "➡️ **Specialist** · 900 XP · 380 XP to go"]
    assert "✅ Operator · 5h" in lines and "➡️ **Veteran Operator** · 15h · 4h 10m to go" in lines
    assert "▫️ Wing Commander · 100h" in lines
    fresh = ladder_text(None).splitlines()
    assert fresh[1] == "➡️ **Cadet** · 60 XP · 60 XP to go" and "➡️ **Operator** · 5h · 5h 0m to go" in fresh
    top = ladder_text({"xp": 10**7, "op_minutes": 10**7})
    assert "➡️" not in top and len(top) < 2000
