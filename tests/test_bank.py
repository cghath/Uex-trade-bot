"""The Org Bank (bot/uex/bank.py, bot/cogs/bank.py).

Guarantees under test: Bank XP grows with the square root of a deposit and is flat for a run (more
for its lead); the balance counts aUEC on hand, donated items apart, and never a voided entry;
only the owner, moderators and Bankers can log; each entry is posted with the board (the balance,
the bankers, the top contributors, the latest deposits) moved under it, never pinged, never pinned,
and 7 messages under the board move it back down;
Bank Access needs unlocking (5h of voice or an op) and recent activity, or a recent contribution;
losing it is told by DM once; the weekly ledger is posted once a week.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from cryptography.fernet import Fernet

from bot.cogs.bank import NOT_A_BANKER, Bank
from bot.db.database import Database
from bot.uex.bank import (
    ACCESS_ROLE, BANKER_ROLE, CONTRIBUTOR_ROLE, DEPOSIT, HANDOUT, PAUSED_DM, RUN, SPEND, TIME, Entry, balance,
    board_text, contributors, deposit_xp, entry_line, has_access, parse_crew, status_text, unlocked, weekly_text,
    xp_by_member,
)

GUILD_ID = 1132378045232197694
OWNER_ID = 302720985168347136
NOW = datetime(2026, 12, 14, 18, 0, tzinfo=timezone.utc)


def _e(entry_id, kind, amount, days_ago=0, **fields):
    return Entry(id=entry_id, kind=kind, at=NOW - timedelta(days=days_ago), amount=amount, **fields)


# -- the rules ------------------------------------------------------------------

def test_bank_xp_is_the_square_root_of_a_deposit_and_flat_for_a_run():
    assert [deposit_xp(a) for a in (0, 1_000, 100_000, 1_000_000, 10_000_000)] == [0, 1, 10, 32, 100]
    entries = [_e(1, DEPOSIT, 1_000_000, member_id=1),
               _e(2, RUN, 5_000_000, run_kind="gold", crew={2: True, 1: False, 3: False}),
               _e(3, DEPOSIT, 100_000, member_id=3, items="12 SCU Quantainium"),
               _e(4, DEPOSIT, 10_000_000, member_id=4, voided="typo"),
               _e(5, SPEND, 2_000_000, note="Quantainium"), _e(6, HANDOUT, 0, member_id=1, items="P8-AR")]
    assert xp_by_member(entries) == {1: 82, 2: 100, 3: 60}, "a voided deposit gives nothing"
    assert balance(entries) == (4_000_000, 100_000), "items apart from aUEC; voided never counts"


def test_access_needs_unlocking_and_recent_activity_or_a_recent_contribution():
    assert not unlocked(299, 0) and unlocked(300, 0) and unlocked(0, 1)
    assert has_access(True, 10, False) and not has_access(True, 9, False) and not has_access(False, 500, False)
    assert has_access(False, 0, True), "a Contributor always sees the bank"
    entries = [_e(1, DEPOSIT, 1_000, days_ago=59, member_id=1), _e(2, DEPOSIT, 1_000, days_ago=61, member_id=2),
               _e(3, RUN, 1_000, days_ago=1, crew={3: False}), _e(4, DEPOSIT, 5_000, days_ago=1, member_id=4, voided="x")]
    assert contributors(entries, NOW) == {1, 3}


def test_crew_is_read_from_mentions_once_each():
    assert parse_crew("<@1> <@!2>, <@1> and Bob <@3>") == [1, 2, 3]
    assert parse_crew(None) == []


def test_ledger_lines():
    assert entry_line(_e(3, DEPOSIT, 250_000, member_id=7)) == "`#3` 💰 Donation from <@7> · 250,000 aUEC"
    assert entry_line(_e(4, DEPOSIT, 250_000, member_id=7, items="12 SCU Quantainium (q800)")) == (
        "`#4` 📦 Donation from <@7>: 12 SCU Quantainium (q800) · valued 250,000 aUEC")
    run = _e(5, RUN, 1_200_000, run_kind="gold", crew={1: True, **{uid: False for uid in range(10, 18)}})
    assert entry_line(run) == ("`#5` 🪙 Gold run · +1,200,000 aUEC · led by <@1> · crew <@10> <@11> <@12> <@13> "
                               "<@14> <@15> +2 more")
    assert entry_line(_e(6, SPEND, 400_000, note="Quantainium for rifles")) == "`#6` 🛒 Spent 400,000 aUEC: Quantainium for rifles"
    assert entry_line(_e(7, HANDOUT, 0, member_id=2, items="Upgraded P8-AR")) == "`#7` 🎁 Handed to <@2>: Upgraded P8-AR"
    assert entry_line(_e(8, DEPOSIT, 1, member_id=2, voided="wrong person")) == (
        "~~`#8` 💰 Donation from <@2> · 1 aUEC~~ · voided: wrong person")


def test_the_board_shows_balance_bankers_top_contributors_and_latest_deposits():
    entries = [_e(i, DEPOSIT, 100_000 * i, days_ago=20 - i, member_id=i) for i in range(1, 11)]
    entries.append(_e(11, SPEND, 500_000, note="mats"))
    text = board_text(entries, [OWNER_ID, 5])
    lines = text.splitlines()
    assert lines[:3] == ["## 🏦 Star Tech Dynamics Org Bank", "**Balance: 5,000,000 aUEC**",
                         f"Bankers: <@{OWNER_ID}>, <@5>"]
    top = lines[lines.index("**Top contributors**") + 1:][:5]
    assert top == ["🥇 <@10> · 32 Bank XP", "🥈 <@9> · 30 Bank XP", "🥉 <@8> · 28 Bank XP",
                   "▫️ <@7> · 26 Bank XP", "▫️ <@6> · 24 Bank XP"]
    latest = lines[lines.index("**Latest deposits**") + 1:-1]
    assert len(latest) == 8 and latest[0].startswith("`#10` ") and "Spent" not in text, "money in, newest first"
    empty = board_text([], [OWNER_ID])
    assert "Banker: <@302720985168347136>" in empty and "None yet." in empty


def test_the_board_picture_draws_with_or_without_profile_pictures():
    import io

    from PIL import Image

    from bot.uex.bank_board import BoardData, Deposit, Person, render
    face = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 30, 30)).save(face, format="PNG")
    full = BoardData(balance=14_250_000, items=650_000, history=[0, 5_000_000, 14_250_000],
                     top=[Person(i, f"Pilot {i} 🚀" * (3 if i == 5 else 1), 500 - i) for i in range(1, 6)],
                     recent=[Deposit(1, "Pilot 1", "12 SCU Quantainium (quality 800)", 650_000, True),
                             Deposit(None, "Former member", "gold run (4 crew)", 4_800_000, False)])
    for data, pictures in ((full, {1: face.getvalue(), 2: b"not a picture"}),
                           (BoardData(balance=0, items=0, history=[], top=[], recent=[]), {})):
        image = Image.open(io.BytesIO(render(data, pictures)))
        assert image.format == "PNG" and image.width == 1200
    assert Image.open(io.BytesIO(render(full, {}))).height > 800, "room for the deposits"


def test_the_balance_over_the_last_month():
    from bot.uex.bank import balance_history
    entries = [_e(1, DEPOSIT, 1_000, days_ago=40, member_id=1), _e(2, DEPOSIT, 500, days_ago=10, member_id=1),
               _e(3, SPEND, 300, days_ago=2, note="x")]
    history = balance_history(entries, NOW)
    assert len(history) == 31 and history[0] == 1_000 and history[-1] == 1_200 and history[25] == 1_500


def test_an_adjustment_moves_only_the_balance():
    from bot.uex.bank import ADJUST
    entries = [_e(1, DEPOSIT, 1_000_000, member_id=1), _e(2, ADJUST, -150_000, note="transfer fees"),
               _e(3, ADJUST, 2_000_000, note="starting balance")]
    assert balance(entries) == (2_850_000, 0) and xp_by_member(entries) == {1: 32}, "no XP for an adjustment"
    assert entry_line(entries[1]) == "`#2` ⚖️ Balance adjusted -150,000 aUEC: transfer fees"
    assert entry_line(entries[2]) == "`#3` ⚖️ Balance adjusted +2,000,000 aUEC: starting balance"
    assert "Out: 0 aUEC · 0 hand-outs · adjusted +1,850,000 aUEC" in weekly_text(entries, NOW)
    assert "None yet." not in board_text(entries, []) and "adjusted" not in board_text(entries, []), "not a deposit"


def test_bank_me_shows_what_you_put_in():
    from bot.uex.bank import giving
    entries = [_e(1, DEPOSIT, 1_000_000, member_id=1), _e(2, DEPOSIT, 250_000, member_id=1, items="ore"),
               _e(3, RUN, 4_000_000, run_kind="gold", crew={2: True, 1: False}),
               _e(4, DEPOSIT, 9_000_000, member_id=1, voided="typo")]
    given = giving(entries)
    text = status_text("Nova", xp=10, voice_minutes=0, ops=0, recent_minutes=0, last=NOW, now=NOW, given=given[1])
    assert "💰 Donated: 1,000,000 aUEC + items valued 250,000 aUEC (1,250,000 aUEC in all)" in text
    assert "🪙 Runs flown: 1, bringing in 4,000,000 aUEC" in text
    none = status_text("Nova", xp=0, voice_minutes=0, ops=0, recent_minutes=0, last=None, now=NOW)
    assert "💰 Donated: 0 aUEC" in none and "Runs flown" not in none


def test_the_leaderboard_is_the_top_20_by_xp_or_by_donations():
    from bot.uex.bank import leaderboard_text
    entries = [_e(i, DEPOSIT, 10_000 * i * i, member_id=i) for i in range(1, 26)]
    entries.append(_e(30, RUN, 100, run_kind="gold", crew={99: True}))       # 100 XP, nothing donated
    by_xp = leaderboard_text(entries).splitlines()
    assert by_xp[0] == "## 🏆 Org Bank leaderboard · top 20 by Bank XP" and len(by_xp) == 22
    assert by_xp[1] == "🥇 <@99> · **Bank Runner** · 100 XP · 1 run"
    assert by_xp[2].startswith("🥈 <@25> · **Bank Runner** · 79 XP · 6,250,000 aUEC donated")
    assert by_xp[4].startswith("` 4` <@23>")
    by_given = leaderboard_text(entries, "given").splitlines()
    assert by_given[1].startswith("🥇 <@25>") and "<@99>" not in "\n".join(by_given), "a run isn't a donation"
    assert "Nobody yet" in leaderboard_text([])


def test_bank_ranks_and_the_xp_to_the_next():
    from bot.uex.bank import bank_rank, rank_line
    assert [bank_rank(x) for x in (0, 49, 50, 250, 749, 750, 2_000, 5_000, 99_999)] == [
        None, None, "Bank Runner", "Treasury Crew", "Treasury Crew", "Vault Keeper", "Quartermaster", "Financier",
        "Financier"]
    assert rank_line(20) == "🏅 No bank rank yet · 30 XP to Bank Runner"
    assert rank_line(300) == "🏅 **Treasury Crew** · 450 XP to Vault Keeper"
    assert rank_line(6_000) == "🏅 **Financier** · the top bank rank"
    me = status_text("Nova", xp=300, voice_minutes=0, ops=0, recent_minutes=0, last=None, now=NOW)
    assert me.splitlines()[1] == "🏅 **Treasury Crew** · 450 XP to Vault Keeper"


def test_bank_me_says_where_you_stand():
    locked = status_text("Nova", xp=0, voice_minutes=100, ops=0, recent_minutes=100, last=None, now=NOW)
    assert "🔒 Bank Access unlocks after 5h in voice with others (3h 20m to go) or one op." in locked
    paused = status_text("Nova", xp=12, voice_minutes=600, ops=0, recent_minutes=0, last=None, now=NOW)
    assert "⏸️ Bank Access is paused" in paused and paused.startswith("🏦 **Nova** · 12 Bank XP")
    giver = status_text("Nova", xp=40, voice_minutes=0, ops=0, recent_minutes=0, last=NOW - timedelta(days=1), now=NOW)
    assert "⭐ Contributor until" in giver and "✅ You have Bank Access." in giver


def test_the_weekly_ledger():
    entries = [_e(1, DEPOSIT, 1_000_000, days_ago=2, member_id=1), _e(2, DEPOSIT, 50_000, days_ago=3, member_id=2, items="ore"),
               _e(3, SPEND, 300_000, days_ago=1, note="mats"), _e(4, HANDOUT, 0, days_ago=1, member_id=3, items="gun"),
               _e(5, DEPOSIT, 9_000_000, days_ago=9, member_id=3)]
    assert weekly_text(entries, NOW).splitlines() == [
        "📒 **Org Bank: the week**", "In: 1,000,000 aUEC plus items valued 50,000 aUEC",
        "Out: 300,000 aUEC · 1 hand-out", "Balance: **9,700,000 aUEC** · items valued 50,000 aUEC",
        "Top Bank XP this week: <@1> 32, <@2> 7"]


# -- the cog ------------------------------------------------------------------

class FakeMember:
    def __init__(self, user_id, *, roles=(), moderator=False, bot=False):
        self.id, self.bot = user_id, bot
        self.roles = list(roles)
        self.guild_permissions = NS(administrator=False, moderate_members=moderator, manage_guild=False)
        self.display_name = f"Member{user_id}"
        self.mention = f"<@{user_id}>"

    async def add_roles(self, *roles, reason=None):
        self.roles += [r for r in roles if r not in self.roles]

    async def remove_roles(self, *roles, reason=None):
        self.roles = [r for r in self.roles if r not in roles]


class FakeChannel:
    def __init__(self, channel_id=77):
        self.id, self.mention = channel_id, f"<#{channel_id}>"
        self.sent, self.edits, self.deleted = [], [], set()
        self.last_message_id = None

    async def send(self, content=None, *, view=None, files=(), allowed_mentions=None):
        message = NS(id=500 + len(self.sent), content=content, view=view, allowed_mentions=allowed_mentions,
                     files=[f.fp.read() for f in files])
        self.sent.append(message)
        self.last_message_id = message.id
        return message

    def live(self):
        return [m for m in self.sent if m.id not in self.deleted]

    def get_partial_message(self, message_id):
        async def edit(*, view=None, attachments=(), allowed_mentions=None):
            self.edits.append((message_id, view, allowed_mentions, [f.fp.read() for f in attachments]))

        async def delete():
            self.deleted.add(message_id)
        return NS(edit=edit, delete=delete)


class FakeGuild:
    def __init__(self, channel):
        self.id, self.owner_id, self.channel = GUILD_ID, OWNER_ID, channel
        self.name, self.icon = "Star Tech Dynamics", None
        self.roles, self._members = [], {}

    @property
    def members(self):
        return list(self._members.values())

    def add(self, member):
        self._members[member.id] = member
        return member

    def get_member(self, user_id):
        return self._members.get(user_id)

    def get_role(self, role_id):
        role = next((r for r in self.roles if r.id == role_id), None)
        if role is not None:
            role.members = [m for m in self.members if role in m.roles]
        return role

    def get_channel(self, channel_id):
        return self.channel if channel_id == self.channel.id else None

    async def create_role(self, name, reason=None, **kwargs):
        role = NS(id=9000 + len(self.roles), name=name, mention=f"<@&{9000 + len(self.roles)}>",
                  permissions=NS(value=0), managed=False, members=[])
        self.roles.append(role)
        return role


class FakeInteraction:
    def __init__(self, guild, user):
        self.guild, self.user, self.guild_id = guild, user, guild.id
        self.replies = []

        self.kwargs = []

        async def send_message(content=None, **kwargs):
            self.replies.append(content)
            self.kwargs.append(kwargs)

        async def defer(**kwargs):
            pass

        self.response = NS(send_message=send_message, defer=defer)
        self.followup = NS(send=send_message)


async def _make(tmp_path):
    db = Database(tmp_path / "bank.sqlite3", Fernet(Fernet.generate_key()))
    await db.init()
    channel = FakeChannel()
    guild = FakeGuild(channel)
    dms = []

    async def dm(content=None, **kwargs):
        dms.append(content)

    bot = NS(db=db, is_owner=AsyncMock(side_effect=lambda user: user.id == OWNER_ID),
             get_channel=lambda cid: None, get_guild=lambda gid: guild if gid == GUILD_ID else None,
             get_user=lambda uid: NS(send=lambda content=None, **kw: dm(f"{uid}: {content}")))
    cog = Bank(bot, start_loop=False)
    owner = guild.add(FakeMember(OWNER_ID))
    await Bank.setup_bank.callback(cog, FakeInteraction(guild, owner), channel)
    return cog, db, guild, channel, owner, dms


def test_only_the_owner_moderators_and_bankers_can_log(tmp_path):
    async def run():
        cog, db, guild, channel, owner, _ = await _make(tmp_path)
        nobody, mod = guild.add(FakeMember(1)), guild.add(FakeMember(2, moderator=True))
        banker = guild.add(FakeMember(3, roles=[r for r in guild.roles if r.name == BANKER_ROLE]))
        tries = {}
        for who in (nobody, mod, banker, owner):
            interaction = FakeInteraction(guild, who)
            await Bank.deposit.callback(cog, interaction, nobody, 1_000, None, None)
            tries[who.id] = interaction.replies[0]
        return tries, len(await db.bank_entries(GUILD_ID))

    tries, logged = asyncio.run(run())
    assert tries[1] == NOT_A_BANKER and logged == 3
    assert all(tries[uid].startswith("Logged `#") for uid in (2, 3, OWNER_ID))


def test_each_entry_is_posted_with_the_board_moved_under_it(tmp_path):
    async def run():
        cog, db, guild, channel, owner, _ = await _make(tmp_path)
        board = channel.sent[0]
        donor, flyer = guild.add(FakeMember(1)), guild.add(FakeMember(2))
        me = FakeInteraction(guild, owner)
        await Bank.deposit.callback(cog, me, donor, 1_000_000, None, None)
        await Bank.deposit.callback(cog, me, donor, 200_000, "8 SCU Quantainium (q900)", None)
        await Bank.run.callback(cog, me, "gold", 3_000_000, flyer, "<@1> <@2>", None)
        await Bank.spend.callback(cog, me, 500_000, "Rifle mats")
        await Bank.void.callback(cog, me, 1, "logged twice")
        await Bank.void.callback(cog, me, 1, "again")
        return board, channel, me.replies, await db.get_bank_settings(GUILD_ID)

    board, channel, replies, settings = asyncio.run(run())
    live = channel.live()
    assert [m.content for m in live] == [
        "`#1` 💰 Donation from <@1> · 1,000,000 aUEC",
        "`#2` 📦 Donation from <@1>: 8 SCU Quantainium (q900) · valued 200,000 aUEC",
        "`#3` 🪙 Gold run · +3,000,000 aUEC · led by <@2> · crew <@1>",
        "`#4` 🛒 Spent 500,000 aUEC: Rifle mats",
        "~~`#1` 💰 Donation from <@1> · 1,000,000 aUEC~~ · voided: logged twice",
        None,
    ], "one board, at the bottom; the old ones deleted"
    assert board.id in channel.deleted and settings["board_message_id"] == live[-1].id
    assert all((m.allowed_mentions.users, m.allowed_mentions.roles, m.allowed_mentions.everyone) == (False,) * 3
               for m in channel.sent), "names, never pings"
    gallery, caption = live[-1].view.children[0].children
    assert gallery.items[0].media.url == "attachment://org-bank.png" and live[-1].files[0].startswith(b"\x89PNG")
    assert caption.content.startswith(f"**Banker:** <@{OWNER_ID}>"), "the picture, then who the bankers are"
    assert board.files and board.files[0].startswith(b"\x89PNG")
    assert replies[-1] == "There's no entry #1 that isn't already voided."
    assert replies[0] == "Logged `#1` 💰 Donation from <@1> · 1,000,000 aUEC\nBalance: **1,000,000 aUEC**"


def test_seven_messages_under_the_board_move_it_back_down_once_the_channel_is_quiet(tmp_path, monkeypatch):
    import bot.cogs.bank as bank_cog
    monkeypatch.setattr(bank_cog, "MOVE_QUIET", 0.01)

    async def run():
        cog, db, guild, channel, owner, _ = await _make(tmp_path)
        board = channel.sent[0].id
        elsewhere = NS(id=99)

        async def chat(count, where=channel):
            for _ in range(count):
                message = await channel.send("hi") if where is channel else NS(id=1)
                await cog.on_message(NS(guild=guild, channel=where, id=message.id))
            await asyncio.sleep(0.05)

        await chat(6)
        after_six = (await db.get_bank_settings(GUILD_ID))["board_message_id"]
        await chat(5, where=elsewhere)
        after_elsewhere = (await db.get_bank_settings(GUILD_ID))["board_message_id"]
        await chat(1)
        moved, bottom = (await db.get_bank_settings(GUILD_ID))["board_message_id"], channel.live()[-1].id
        await chat(6)
        return board, after_six, after_elsewhere, moved, bottom, channel, (
            await db.get_bank_settings(GUILD_ID))["board_message_id"]

    board, after_six, after_elsewhere, moved, bottom, channel, later = asyncio.run(run())
    assert after_six == after_elsewhere == board, "6 under it, and other channels' messages, don't move it"
    assert moved != board and bottom == moved and board in channel.deleted
    assert later == moved, "the count starts again under the new one"


def test_roles_follow_activity_and_contributions_and_losing_access_is_told_once(tmp_path):
    async def run():
        cog, db, guild, channel, owner, dms = await _make(tmp_path)
        regular, newcomer, donor = guild.add(FakeMember(1)), guild.add(FakeMember(2)), guild.add(FakeMember(3))
        guild.add(FakeMember(4, bot=True))
        today = NOW.strftime("%Y-%m-%d")
        async with db.connect() as conn:   # 1: 400 minutes in all, 15 of them today; 2: 30 in all
            await conn.execute("INSERT INTO voice_daily (guild_id, user_id, day, minutes, xp) VALUES (?, 1, ?, 15, 15)",
                               (GUILD_ID, today))
            await conn.execute("INSERT INTO voice_members (guild_id, user_id, minutes) VALUES (?, 1, 400)", (GUILD_ID,))
            await conn.execute("INSERT INTO voice_members (guild_id, user_id, minutes) VALUES (?, 2, 30)", (GUILD_ID,))
            await conn.commit()
        await Bank.deposit.callback(cog, FakeInteraction(guild, owner), donor, 50_000, None, None)
        await cog.sync_roles(guild, await cog.entries(GUILD_ID), NOW)
        first = {m.id: sorted(r.name for r in m.roles) for m in (regular, newcomer, donor)}
        later = NOW + timedelta(days=31)   # 1's voice was 31 days ago now
        await cog.sync_roles(guild, await cog.entries(GUILD_ID), later)
        await cog.sync_roles(guild, await cog.entries(GUILD_ID), later)
        second = {m.id: sorted(r.name for r in m.roles) for m in (regular, newcomer, donor)}
        return first, second, dms

    first, second, dms = asyncio.run(run())
    assert first == {1: [ACCESS_ROLE], 2: [], 3: [ACCESS_ROLE, CONTRIBUTOR_ROLE]}
    assert second == {1: [], 2: [], 3: [ACCESS_ROLE, CONTRIBUTOR_ROLE]}
    assert dms == [f"1: {PAUSED_DM}"], "once, and only to who had it"


def test_the_ledger_is_for_bank_access_and_the_week_is_posted_once(tmp_path):
    async def run():
        cog, db, guild, channel, owner, _ = await _make(tmp_path)
        outsider = guild.add(FakeMember(1))
        access = next(r for r in guild.roles if r.name == ACCESS_ROLE)
        insider = guild.add(FakeMember(2, roles=[access]))
        await Bank.deposit.callback(cog, FakeInteraction(guild, owner), insider, 100_000, None, None)
        asks = []
        for who in (outsider, insider):
            interaction = FakeInteraction(guild, who)
            await Bank.ledger.callback(cog, interaction)
            asks.append(interaction.replies[0])
        entries = await cog.entries(GUILD_ID)
        monday = datetime(2026, 12, 14, 17, 30, tzinfo=timezone.utc)
        for now in (monday - timedelta(hours=1), monday, monday + timedelta(hours=1), monday + timedelta(days=1)):
            await cog._weekly(guild, entries, now)
        return asks, [m.content for m in channel.sent if m.content and m.content.startswith("📒")]

    asks, weekly = asyncio.run(run())
    assert asks[0].startswith("The books are open to everyone with Bank Access")
    assert asks[1].startswith("**Org Bank** · balance 100,000 aUEC")
    assert len(weekly) == 1


def test_adjust_takes_an_amount_or_the_balance_it_should_be(tmp_path):
    async def run():
        cog, db, guild, channel, owner, _ = await _make(tmp_path)
        nobody = guild.add(FakeMember(1))
        me = FakeInteraction(guild, owner)
        await Bank.deposit.callback(cog, me, nobody, 1_000_000, None, None)
        await Bank.adjust.callback(cog, me, "transfer fees", -150_000, None)
        await Bank.adjust.callback(cog, me, "counted in game", None, 12_000_000)
        await Bank.adjust.callback(cog, me, "again", None, 12_000_000)
        await Bank.adjust.callback(cog, me, "both", 5, 5)
        await Bank.adjust.callback(cog, me, "neither", None, None)
        refused = FakeInteraction(guild, nobody)
        await Bank.adjust.callback(cog, refused, "sneaky", 1_000_000, None)
        return me.replies, refused.replies, await cog.entries(GUILD_ID)

    replies, refused, entries = asyncio.run(run())
    assert [(e.kind, e.amount, e.note) for e in entries[1:]] == [
        ("adjust", -150_000, "transfer fees"), ("adjust", 11_150_000, "counted in game")]
    assert balance(entries)[0] == 12_000_000
    assert replies[3] == "The balance is already that: nothing to adjust."
    assert replies[4].startswith("Give either an amount") and replies[5].startswith("Give either an amount")
    assert refused == [NOT_A_BANKER]


def test_the_leaderboard_is_posted_for_everyone_but_only_by_bank_access(tmp_path):
    async def run():
        cog, db, guild, channel, owner, _ = await _make(tmp_path)
        access = next(r for r in guild.roles if r.name == ACCESS_ROLE)
        outsider, insider = guild.add(FakeMember(1)), guild.add(FakeMember(2, roles=[access]))
        await Bank.deposit.callback(cog, FakeInteraction(guild, owner), insider, 100_000, None, None)
        asks = []
        for who in (outsider, insider):
            interaction = FakeInteraction(guild, who)
            await Bank.leaderboard.callback(cog, interaction, "xp")
            asks.append((interaction.replies[0], interaction.kwargs[0]))
        return asks

    (no, no_kwargs), (yes, yes_kwargs) = asyncio.run(run())
    assert no.startswith("The leaderboard is for everyone with Bank Access") and no_kwargs["ephemeral"]
    assert yes is None and not yes_kwargs.get("ephemeral"), "posted for the whole channel"
    text = yes_kwargs["view"].children[0].children[0].content
    assert "🥇 <@2> · 10 XP · 100,000 aUEC donated" in text
    mentions = yes_kwargs["allowed_mentions"]
    assert (mentions.users, mentions.roles, mentions.everyone) == (False, False, False)


def test_a_ledger_made_before_adjustments_is_rebuilt_with_its_entries(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE bank_entries (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('deposit', 'run', 'spend', 'handout')), at TEXT NOT NULL,
        logged_by INTEGER NOT NULL, member_id INTEGER, amount INTEGER NOT NULL DEFAULT 0, items TEXT,
        run_kind TEXT, note TEXT, voided_at TEXT, voided_by INTEGER, void_reason TEXT)""")
    conn.execute("INSERT INTO bank_entries (guild_id, kind, at, logged_by, member_id, amount) "
                 "VALUES (?, 'deposit', '2026-12-14 18:00:00', 1, 2, 500)", (GUILD_ID,))
    conn.commit()
    conn.close()

    async def run():
        db = Database(path, Fernet(Fernet.generate_key()))
        await db.init()
        await db.init()   # once only
        new = await db.add_bank_entry(GUILD_ID, "adjust", at=NOW.strftime(TIME), logged_by=1, amount=-5, note="fee")
        return new, [(r["id"], r["kind"], r["amount"]) for r in await db.bank_entries(GUILD_ID)]

    new, rows = asyncio.run(run())
    assert rows == [(1, "deposit", 500), (2, "adjust", -5)] and new == 2


def test_a_bank_rank_gets_its_role_and_is_announced_once_and_a_void_lowers_it_quietly(tmp_path):
    from bot.cogs.bank import RANK_UP_CHANNEL_ID

    async def run():
        cog, db, guild, channel, owner, _ = await _make(tmp_path)
        shouts = []

        async def shout(content=None, **kwargs):
            shouts.append(content)

        rank_ups = NS(id=RANK_UP_CHANNEL_ID, send=shout)
        cog.bot.get_channel = lambda cid: rank_ups if cid == RANK_UP_CHANNEL_ID else None
        flyer = guild.add(FakeMember(1))
        me = FakeInteraction(guild, owner)
        for _ in range(4):
            await Bank.run.callback(cog, me, "gold", 1_000_000, flyer, None, None)   # 4 x 100 XP: Treasury Crew
        held = sorted(r.name for r in flyer.roles if r.name in ("Bank Runner", "Treasury Crew"))
        await Bank.void.callback(cog, me, 4, "double logged")
        await Bank.void.callback(cog, me, 3, "double logged")                         # 200 XP: Bank Runner
        await cog.sync_guild(guild, NOW)
        await Bank.run.callback(cog, me, "gold", 1_000_000, flyer, None, None)       # 300 again: no new shout
        return shouts, held, sorted(r.name for r in flyer.roles), [r.name for r in flyer.roles]

    shouts, held, after, final = asyncio.run(run())
    assert shouts == ["🏦 <@1> is now a **Bank Runner** of the Star Tech Dynamics Org Bank! (100 Bank XP)",
                      "🏦 <@1> is now a **Treasury Crew** of the Star Tech Dynamics Org Bank! (300 Bank XP)"]
    assert held == ["Treasury Crew"], "one bank rank role at a time"
    assert "Treasury Crew" in final and "Bank Runner" not in final


def test_entries_keep_their_crew_and_time(tmp_path):
    async def run():
        db = Database(tmp_path / "bank.sqlite3", Fernet(Fernet.generate_key()))
        await db.init()
        await db.add_bank_entry(GUILD_ID, RUN, at=NOW.strftime(TIME), logged_by=OWNER_ID, amount=5,
                                run_kind="gold", crew={2: False, 1: True})
        return await db.bank_entries(GUILD_ID)

    (row,) = asyncio.run(run())
    assert row["crew"] == {1: True, 2: False} and list(row["crew"]) == [1, 2], "the lead first"
    assert row["at"] == "2026-12-14 18:00:00"
