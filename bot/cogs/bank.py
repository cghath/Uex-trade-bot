"""The Star Tech Dynamics Org Bank (rules and wording in bot/uex/bank.py).

/bank setup points the bot at the bank channel (made by staff, who let the Bank Access role see
it) and makes the bot's roles: Bank Access, Contributor and Banker - no permissions, so holding
one grants nothing by itself. Give Banker to whoever keeps the books.

Logging is for the owner, moderators (Moderate Members) and Bankers: /bank deposit, run, spend,
handout and void. Each entry is posted in the bank channel, and the board - the balance, the
bankers, the top contributors and the latest deposits - is posted again under it.

The board stays near the bottom: once MOVE_EVERY messages have been posted under it, and the
channel has been quiet MOVE_QUIET seconds, it's posted again at the bottom and the old one
deleted (a logged entry moves it at once). It's never pinned: Discord's "pinned a message" notice
would land under it.
/bank ledger shows the books to anyone with Bank Access; /bank me is anyone's own standing.

Every SYNC_MINUTES the roles are put right from voice ranks' data and the ledger. Losing Bank
Access is told by DM, once (bank_access remembers who had it). Mondays from noon Eastern the
week's ledger is posted in the bank channel, once a week.
"""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.cogs.anniversaries import ANNIVERSARY_CHANNEL_ID
from bot.delivery import owner_only_mentions, send_dm, send_to_channel
from bot.discord_ui import BotLayoutView
from bot.managed_roles import ManagedRoles
from bot.uex.bank_board import BoardData, Deposit, Person, render
from bot.uex.bank import (
    ACCESS_ROLE, ACTIVE_DAYS, ADJUST, BANK_RANKS, bank_rank, bank_rank_index, bank_rank_up_text, BANKER_ROLE, CONTRIBUTOR_ROLE, DEPOSIT, HANDOUT, PAUSED_DM, RUN, RUN_KINDS, SPEND,
    BOARD_DEPOSITS_DRAWN, TIME, Entry, aUEC, giving, leaderboard_text, balance, balance_history, board_caption, board_text, deposit_what,
    depositor, latest_deposits, top_contributors, contributors, entry_line, has_access, last_contribution, ledger_text,
    parse_crew, status_text, unlocked, weekly_text, xp_by_member,
)

logger = logging.getLogger("uexbot.bank")

SYNC_MINUTES = 30
MOVE_EVERY = 7                # messages under the board before it moves back to the bottom
MOVE_QUIET = 20               # seconds of quiet first, so it doesn't land mid-conversation
WEEKLY_HOUR_UTC = 17          # Mondays from noon Eastern (17:00 UTC in winter, 1 PM in summer)
BOARD_COLOUR = discord.Colour(0xC9A227)
MAX_AMOUNT = 1_000_000_000_000
NO_PINGS = discord.AllowedMentions.none()
RANK_UP_CHANNEL_ID = ANNIVERSARY_CHANNEL_ID  # #stdynamics-bot, where voice rank-ups go too
NOT_A_BANKER = "Only the owner, moderators and Bankers can log to the Org Bank."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def to_entry(row: dict) -> Entry:
    voided = (row["void_reason"] or "no reason given") if row["voided_at"] else None
    return Entry(id=row["id"], kind=row["kind"], at=datetime.strptime(row["at"], TIME).replace(tzinfo=timezone.utc),
                 amount=row["amount"], member_id=row["member_id"], items=row["items"], run_kind=row["run_kind"],
                 note=row["note"], crew=row["crew"], voided=voided)


BOARD_FILE = "org-bank.png"


def board_view(text: str, *, picture: bool = False) -> BotLayoutView:
    """The board: its drawn picture with `text` (the bankers) under it - or, when it couldn't be
    drawn, the whole board as text."""
    view = BotLayoutView(timeout=None)
    box = discord.ui.Container(accent_colour=BOARD_COLOUR)
    if picture:
        box.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{BOARD_FILE}",
                                                                      description="The Org Bank board")))
    box.add_item(discord.ui.TextDisplay(text))
    view.add_item(box)
    return view


def _picture_asset(user) -> object | None:
    asset = getattr(user, "display_avatar", None) if user is not None else None
    return asset.with_size(128).with_static_format("png") if asset is not None else None


class Bank(commands.Cog):
    bank = app_commands.Group(name="bank", description="The Star Tech Dynamics Org Bank.", guild_only=True)

    def __init__(self, bot: commands.Bot, *, start_loop: bool = True) -> None:
        self.bot = bot
        self.roles = ManagedRoles(bot, reason="Org Bank")
        self._roles_warned = False
        self._board: dict[int, str] = {}  # guild id -> what the board last showed
        self._pictures: dict[str, bytes | None] = {}  # profile picture url -> its bytes
        self._drawn: dict[int, tuple[str, bytes | None]] = {}  # guild id -> (what it showed, its picture)
        self._locks: dict[int, asyncio.Lock] = {}
        self._bank_channels: dict[int, int] | None = None  # guild id -> bank channel id, read once
        self._waiting: dict[int, asyncio.Task] = {}  # guild id -> the board's move down, once quiet
        self._under: dict[int, int] = {}  # guild id -> messages posted under the board
        if start_loop:
            self.sync.start()

    def cog_unload(self) -> None:
        self.sync.cancel()
        for task in self._waiting.values():
            task.cancel()

    # -- who may do what --------------------------------------------------------

    async def _role_id(self, guild: discord.Guild, name: str) -> int | None:
        try:
            return (await self.roles.ids(guild)).get(name)
        except Exception:
            logger.exception("Couldn't read the Org Bank's role ids")
            return None

    async def _is_banker(self, interaction: discord.Interaction) -> bool:
        if await self.bot.is_owner(interaction.user):
            return True
        perms = getattr(interaction.user, "guild_permissions", None)
        if perms is not None and (perms.administrator or perms.moderate_members):
            return True
        banker = await self._role_id(interaction.guild, BANKER_ROLE)
        return banker is not None and any(r.id == banker for r in getattr(interaction.user, "roles", []))

    async def _bankers(self, guild: discord.Guild) -> list[int]:
        """The owner, then everyone holding Banker."""
        ids = [guild.owner_id] if guild.owner_id else []
        banker = await self._role_id(guild, BANKER_ROLE)
        role = guild.get_role(banker) if banker else None
        ids += sorted(m.id for m in getattr(role, "members", []) if m.id not in ids and not m.bot)
        return ids

    # -- the ledger -------------------------------------------------------------

    async def entries(self, guild_id: int) -> list[Entry]:
        return [to_entry(row) for row in await self.bot.db.bank_entries(guild_id)]

    def _channel(self, guild: discord.Guild, settings: dict | None):
        if not settings or not settings.get("channel_id"):
            return None
        return guild.get_channel(settings["channel_id"]) or self.bot.get_channel(settings["channel_id"])

    async def _post(self, guild: discord.Guild, text: str) -> bool:
        channel = self._channel(guild, await self.bot.db.get_bank_settings(guild.id))
        if channel is None:
            return False
        try:
            await channel.send(text, allowed_mentions=NO_PINGS)
            return True
        except discord.HTTPException as exc:
            logger.warning("Couldn't post to the Org Bank channel: %s", exc)
            return False

    async def refresh_board(self, guild: discord.Guild, entries: list[Entry] | None = None, *, force: bool = False,
                            move: bool = False, posted_under: bool = False) -> None:
        """Bring the board up to date with the ledger: edited in place, or with `move` posted again
        at the bottom of the channel (the old one deleted) unless it's already the last message -
        `posted_under`: the caller has just posted under it, whatever the channel's cache says yet."""
        lock = self._locks.setdefault(guild.id, asyncio.Lock())
        async with lock:
            settings = await self.bot.db.get_bank_settings(guild.id)
            channel = self._channel(guild, settings)
            if channel is None:
                return
            old = settings["board_message_id"]
            entries = await self.entries(guild.id) if entries is None else entries
            bankers = await self._bankers(guild)
            data, assets = self._board_data(guild, entries)
            icon = guild.icon.with_size(128).with_static_format("png") if getattr(guild, "icon", None) else None
            key = repr((data, bankers, sorted((uid, str(a.url)) for uid, a in assets.items()),
                        str(icon.url) if icon else None))
            at_bottom = not posted_under and old is not None and getattr(channel, "last_message_id", None) == old
            current = self._board.get(guild.id) == key
            if old and current and not force and (not move or at_bottom):
                return
            move = move and not at_bottom
            drawn_key, png = self._drawn.get(guild.id, (None, None))
            if drawn_key != key or png is None:
                png = await self._draw(data, assets, icon)
                self._drawn[guild.id] = (key, png)
            view = board_view(board_caption(bankers) if png else board_text(entries, bankers), picture=png is not None)

            def files() -> list[discord.File]:  # a file can only be read once
                return [discord.File(io.BytesIO(png), filename=BOARD_FILE)] if png else []

            if old and not move:
                try:
                    await channel.get_partial_message(old).edit(view=view, attachments=files(), allowed_mentions=NO_PINGS)
                    self._board[guild.id] = key
                    return
                except discord.NotFound:
                    old = None  # deleted: post a new one
                except discord.HTTPException as exc:
                    logger.warning("Couldn't update the Org Bank board: %s", exc)
                    return
            try:
                message = await channel.send(view=view, files=files(), allowed_mentions=NO_PINGS)
            except discord.HTTPException as exc:
                logger.warning("Couldn't post the Org Bank board: %s", exc)
                return
            await self.bot.db.set_bank_board(guild.id, message.id)
            self._board[guild.id] = key
            self._under[guild.id] = 0
            if old:
                try:
                    await channel.get_partial_message(old).delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException as exc:
                    logger.warning("Couldn't delete the Org Bank board it replaced: %s", exc)

    async def _bank_channel_id(self, guild_id: int) -> int | None:
        if self._bank_channels is None:
            self._bank_channels = {row["guild_id"]: row["channel_id"] for row in await self.bot.db.bank_guilds()}
        return self._bank_channels.get(guild_id)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Count what's posted under the board; MOVE_EVERY of them, and it moves back down once quiet."""
        guild = message.guild
        if guild is None or message.channel.id != await self._bank_channel_id(guild.id):
            return
        self._under[guild.id] = self._under.get(guild.id, 0) + 1
        if self._under[guild.id] < MOVE_EVERY:
            return
        waiting = self._waiting.pop(guild.id, None)
        if waiting is not None:
            waiting.cancel()
        self._waiting[guild.id] = asyncio.create_task(self._move_down_when_quiet(guild))

    async def _move_down_when_quiet(self, guild: discord.Guild) -> None:
        try:
            await asyncio.sleep(MOVE_QUIET)
        except asyncio.CancelledError:
            return
        self._waiting.pop(guild.id, None)
        try:
            await self.refresh_board(guild, move=True)
        except Exception:
            logger.exception("Moving the Org Bank board down failed")

    def _board_data(self, guild: discord.Guild, entries: list[Entry]) -> tuple[BoardData, dict[int, object]]:
        """What the picture shows, and the profile picture of each person in it (by user id)."""
        people: dict[int, object] = {}

        def name(user_id: int | None) -> str:
            user = (guild.get_member(user_id) or self.bot.get_user(user_id)) if user_id else None
            if user is not None:
                people[user_id] = user
            return getattr(user, "display_name", None) or getattr(user, "name", None) or "Former member"

        top = [Person(uid, name(uid), xp, bank_rank(xp)) for uid, xp in top_contributors(entries)]
        recent = []
        for entry in latest_deposits(entries, BOARD_DEPOSITS_DRAWN):
            uid = depositor(entry)
            recent.append(Deposit(uid, name(uid), deposit_what(entry), entry.amount,
                                  entry.kind == DEPOSIT and bool(entry.items)))
        cash, items = balance(entries)
        data = BoardData(balance=cash, items=items, history=balance_history(entries, _now()) if entries else [],
                         top=top, recent=recent, server=getattr(guild, "name", None) or "Star Tech Dynamics")
        assets = {uid: asset for uid, user in people.items() if (asset := _picture_asset(user)) is not None}
        return data, assets

    async def _read(self, asset) -> bytes | None:
        url = str(asset.url)
        if url not in self._pictures:
            try:
                self._pictures[url] = await asset.read()
            except Exception as exc:  # a picture that won't load becomes an initial
                logger.info("Couldn't load a profile picture for the Org Bank board: %s", exc)
                return None
            if len(self._pictures) > 200:
                self._pictures.pop(next(iter(self._pictures)))
        return self._pictures[url]

    async def _draw(self, data: BoardData, assets: dict[int, object], icon) -> bytes | None:
        """The board's picture as PNG, or None when it can't be drawn (the text board stands in)."""
        try:
            pictures = {uid: await self._read(asset) for uid, asset in assets.items()}
            icon_bytes = await self._read(icon) if icon is not None else None
            return await asyncio.to_thread(render, data, pictures, icon_bytes)
        except Exception:
            logger.exception("Couldn't draw the Org Bank board; posting it as text")
            return None

    async def _log(self, interaction: discord.Interaction, kind: str, **fields) -> None:
        if not await self._is_banker(interaction):
            await interaction.response.send_message(NOT_A_BANKER, ephemeral=True)
            return
        guild = interaction.guild
        entry_id = await self.bot.db.add_bank_entry(guild.id, kind, at=_now().strftime(TIME),
                                                    logged_by=interaction.user.id, **fields)
        entries = await self.entries(guild.id)
        line = entry_line(next(e for e in entries if e.id == entry_id))
        cash, _ = balance(entries)
        await interaction.response.send_message(f"Logged {line}\nBalance: **{aUEC(cash)}**", ephemeral=True,
                                                allowed_mentions=NO_PINGS)
        posted = await self._post(guild, line)
        await self.refresh_board(guild, entries, move=True, posted_under=posted)
        await self.bank_ranks(guild, entries)

    # -- commands ---------------------------------------------------------------

    @bank.command(name="deposit", description="Bankers: log a donation of aUEC, or of items at the value you give them.")
    @app_commands.describe(member="Who donated", amount="aUEC donated, or what the items are worth in aUEC",
                           items="For items: what was donated, e.g. 12 SCU Quantainium (quality 800)",
                           note="Anything else worth noting")
    async def deposit(self, interaction: discord.Interaction, member: discord.Member,
                      amount: app_commands.Range[int, 1, MAX_AMOUNT], items: app_commands.Range[str, 1, 200] | None = None,
                      note: app_commands.Range[str, 1, 200] | None = None) -> None:
        await self._log(interaction, DEPOSIT, member_id=member.id, amount=amount, items=items, note=note)

    @bank.command(name="run", description="Bankers: log a gold run or other op that paid into the bank, with its crew.")
    @app_commands.describe(kind="What paid in", amount="aUEC it brought in",
                           lead="Who led it", crew="Everyone who flew it: @mention them", note="Anything else worth noting")
    @app_commands.choices(kind=[app_commands.Choice(name=label.split(" ", 1)[1], value=key)
                                for key, label in RUN_KINDS.items()])
    async def run(self, interaction: discord.Interaction, kind: str, amount: app_commands.Range[int, 1, MAX_AMOUNT],
                  lead: discord.Member | None = None, crew: str | None = None,
                  note: app_commands.Range[str, 1, 200] | None = None) -> None:
        flown = {lead.id: True} if lead else {}
        for user_id in parse_crew(crew):
            flown.setdefault(user_id, False)
        await self._log(interaction, RUN, amount=amount, run_kind=kind, crew=flown, note=note)

    @bank.command(name="spend", description="Bankers: log aUEC spent from the bank, and what on.")
    @app_commands.describe(amount="aUEC spent", what="What it bought, e.g. 32 SCU Quantainium for rifle upgrades")
    async def spend(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, MAX_AMOUNT],
                    what: app_commands.Range[str, 1, 200]) -> None:
        await self._log(interaction, SPEND, amount=amount, note=what)

    @bank.command(name="handout", description="Bankers: log gear handed to a member (it's posted for everyone).")
    @app_commands.describe(member="Who got it", what="What they got, e.g. upgraded P8-AR",
                           value="What it's worth in aUEC, if you want it on the books")
    async def handout(self, interaction: discord.Interaction, member: discord.Member,
                      what: app_commands.Range[str, 1, 200], value: app_commands.Range[int, 0, MAX_AMOUNT] = 0) -> None:
        await self._log(interaction, HANDOUT, member_id=member.id, items=what, amount=value)

    @bank.command(name="adjust", description="Bankers: correct the balance (fees, a wipe, a starting balance), with a reason.")
    @app_commands.describe(reason="Why, e.g. transfer fees, starting balance, 4.1 wipe",
                           amount="aUEC to add, or take away with a minus, e.g. -150000",
                           set_to="Or: what the balance should be; the difference is logged")
    async def adjust(self, interaction: discord.Interaction, reason: app_commands.Range[str, 1, 200],
                     amount: app_commands.Range[int, -MAX_AMOUNT, MAX_AMOUNT] | None = None,
                     set_to: app_commands.Range[int, 0, MAX_AMOUNT] | None = None) -> None:
        if (amount is None) == (set_to is None):
            await interaction.response.send_message("Give either an amount to add or take away, or `set_to` - "
                                                    "not both.", ephemeral=True)
            return
        if set_to is not None:
            amount = set_to - balance(await self.entries(interaction.guild.id))[0]
        if amount == 0:
            await interaction.response.send_message("The balance is already that: nothing to adjust.", ephemeral=True)
            return
        await self._log(interaction, ADJUST, amount=amount, note=reason)

    @bank.command(name="leaderboard", description="Post the Org Bank's top 20 for everyone in this channel to see.")
    @app_commands.describe(by="Rank by Bank XP (default) or by how much was donated")
    @app_commands.choices(by=[app_commands.Choice(name="Bank XP", value="xp"),
                              app_commands.Choice(name="Most donated", value="given")])
    async def leaderboard(self, interaction: discord.Interaction, by: str = "xp") -> None:
        access = await self._role_id(interaction.guild, ACCESS_ROLE)
        if not (any(r.id == access for r in getattr(interaction.user, "roles", [])) or await self._is_banker(interaction)):
            await interaction.response.send_message("The leaderboard is for everyone with Bank Access: `/bank me` "
                                                    "shows how to get it.", ephemeral=True)
            return
        text = leaderboard_text(await self.entries(interaction.guild.id), by)
        await interaction.response.send_message(view=board_view(text), allowed_mentions=NO_PINGS)

    @bank.command(name="void", description="Bankers: void a ledger entry logged by mistake (it stays, struck out).")
    @app_commands.describe(entry="The entry's number, e.g. 12 for #12", reason="Why it's voided")
    async def void(self, interaction: discord.Interaction, entry: int, reason: app_commands.Range[str, 1, 200]) -> None:
        if not await self._is_banker(interaction):
            await interaction.response.send_message(NOT_A_BANKER, ephemeral=True)
            return
        guild = interaction.guild
        if not await self.bot.db.void_bank_entry(guild.id, entry, at=_now().strftime(TIME), by=interaction.user.id,
                                                 reason=reason):
            await interaction.response.send_message(f"There's no entry #{entry} that isn't already voided.", ephemeral=True)
            return
        entries = await self.entries(guild.id)
        line = entry_line(next(e for e in entries if e.id == entry))
        await interaction.response.send_message(f"Voided: {line}", ephemeral=True, allowed_mentions=NO_PINGS)
        posted = await self._post(guild, line)
        await self.refresh_board(guild, entries, move=True, posted_under=posted)
        await self.bank_ranks(guild, entries)

    @bank.command(name="ledger", description="The Org Bank's books: the balance and the latest entries.")
    async def ledger(self, interaction: discord.Interaction) -> None:
        access = await self._role_id(interaction.guild, ACCESS_ROLE)
        if not (any(r.id == access for r in getattr(interaction.user, "roles", [])) or await self._is_banker(interaction)):
            await interaction.response.send_message("The books are open to everyone with Bank Access: `/bank me` "
                                                    "shows how to get it.", ephemeral=True)
            return
        await interaction.response.send_message(ledger_text(await self.entries(interaction.guild.id)), ephemeral=True,
                                                allowed_mentions=NO_PINGS)

    @bank.command(name="me", description="Your Bank XP, and where you stand for Bank Access and Contributor.")
    async def me(self, interaction: discord.Interaction) -> None:
        guild, user, now = interaction.guild, interaction.user, _now()
        entries = await self.entries(guild.id)
        row = await self.bot.db.get_voice_member(guild.id, user.id)
        since = now - timedelta(days=ACTIVE_DAYS)
        recent = await self.bot.db.recent_activity_minutes(guild.id, since.strftime("%Y-%m-%d"), since.strftime(TIME))
        text = status_text(discord.utils.escape_markdown(user.display_name), xp=xp_by_member(entries).get(user.id, 0),
                           voice_minutes=row["minutes"] if row else 0, ops=row["ops"] if row else 0,
                           recent_minutes=recent.get(user.id, 0), last=last_contribution(entries, user.id), now=now,
                           given=giving(entries).get(user.id))
        await interaction.response.send_message(text, ephemeral=True)

    @bank.command(name="setup", description="Admins: set the bank channel, make the bank's roles and post the board.")
    @app_commands.describe(channel="The bank channel (let the Bank Access role see it)")
    async def setup_bank(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        perms = getattr(interaction.user, "guild_permissions", None)
        if not (await self.bot.is_owner(interaction.user) or (perms is not None and perms.manage_guild)):
            await interaction.response.send_message("Only the owner and admins can set up the Org Bank.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        await self.bot.db.set_bank_channel(guild.id, channel.id)
        if self._bank_channels is not None:
            self._bank_channels[guild.id] = channel.id
        made = []
        for name in (ACCESS_ROLE, CONTRIBUTOR_ROLE, BANKER_ROLE):
            try:
                made.append((await self.roles.get(guild, name)).mention)
            except discord.HTTPException as exc:
                await interaction.followup.send(f"Couldn't make the {name} role (the bot needs Manage Roles): {exc}",
                                                ephemeral=True)
                return
        await self.refresh_board(guild, force=True)
        await interaction.followup.send(
            f"The Org Bank is in {channel.mention}, with its board kept at the bottom. Roles: {', '.join(made)}.\n"
            f"Next: in {channel.mention}'s permissions, let **{ACCESS_ROLE}** (and staff) view it and hide it from "
            f"@everyone, and give **{BANKER_ROLE}** to whoever keeps the books. Bank Access is handed out within "
            f"{SYNC_MINUTES} minutes.", ephemeral=True, allowed_mentions=NO_PINGS)
        await self.sync_guild(guild, _now())

    # -- the half-hourly check ----------------------------------------------------

    @tasks.loop(minutes=SYNC_MINUTES)
    async def sync(self) -> None:
        try:
            now = _now()
            for settings in await self.bot.db.bank_guilds():
                guild = self.bot.get_guild(settings["guild_id"])
                if guild is not None:
                    await self.sync_guild(guild, now)
        except Exception:
            logger.exception("Org Bank check failed")

    @sync.before_loop
    async def before_sync(self) -> None:
        await self.bot.wait_until_ready()

    async def sync_guild(self, guild: discord.Guild, now: datetime) -> None:
        entries = await self.entries(guild.id)
        await self.sync_roles(guild, entries, now)
        await self.bank_ranks(guild, entries)
        await self.refresh_board(guild, entries)  # the bankers may have changed
        await self._weekly(guild, entries, now)

    async def bank_ranks(self, guild: discord.Guild, entries: list[Entry]) -> None:
        """Everyone's bank rank role from their Bank XP; a rank reached for the first time is
        announced in the bot channel, once. A voided entry can lower a rank: the role follows,
        quietly."""
        try:
            roles = [await self.roles.get(guild, name) for name, _ in BANK_RANKS]
        except discord.HTTPException as exc:
            if not self._roles_warned:
                logger.warning("Can't make the bank rank roles (needs Manage Roles): %s", exc)
                self._roles_warned = True
            roles = []
        xp = xp_by_member(entries)
        for member in guild.members:
            if member.bot:
                continue
            index = bank_rank_index(xp.get(member.id, 0))
            for i, role in enumerate(roles):
                await self._set_role(member, role, i == index)
            if index >= 0 and await self.bot.db.claim_bank_rank(guild.id, member.id, index):
                await send_to_channel(self.bot, RANK_UP_CHANNEL_ID,
                                      bank_rank_up_text(member.mention, BANK_RANKS[index][0], xp[member.id]),
                                      label=f"bank rank-up for {member.id}", allowed_mentions=owner_only_mentions(member.id))

    async def sync_roles(self, guild: discord.Guild, entries: list[Entry], now: datetime) -> None:
        """Bank Access and Contributor for everyone, from the ledger and voice ranks; a DM to whoever
        loses Bank Access."""
        try:
            access_role = await self.roles.get(guild, ACCESS_ROLE)
            contributor_role = await self.roles.get(guild, CONTRIBUTOR_ROLE)
        except discord.HTTPException as exc:
            if not self._roles_warned:
                logger.warning("Can't make the Org Bank roles (needs Manage Roles): %s", exc)
                self._roles_warned = True
            return
        givers = contributors(entries, now)
        voice = {row["user_id"]: row for row in await self.bot.db.get_voice_members(guild.id)}
        since = now - timedelta(days=ACTIVE_DAYS)
        recent = await self.bot.db.recent_activity_minutes(guild.id, since.strftime("%Y-%m-%d"), since.strftime(TIME))
        before = await self.bot.db.bank_access_states(guild.id)
        states = {}
        for member in guild.members:
            if member.bot:
                continue
            row = voice.get(member.id)
            contributor = member.id in givers
            access = has_access(unlocked(row["minutes"] if row else 0, row["ops"] if row else 0),
                                recent.get(member.id, 0), contributor)
            states[member.id] = access
            await self._set_role(member, access_role, access)
            await self._set_role(member, contributor_role, contributor)
            if before.get(member.id) and not access:
                await send_dm(self.bot, member.id, PAUSED_DM, label=f"Org Bank access paused for {member.id}")
        await self.bot.db.set_bank_access_states(guild.id, states)

    async def _set_role(self, member: discord.Member, role, wanted: bool) -> None:
        has = any(r.id == role.id for r in member.roles)
        try:
            if wanted and not has:
                await member.add_roles(role, reason="Org Bank")
            elif has and not wanted:
                await member.remove_roles(role, reason="Org Bank")
        except discord.HTTPException as exc:
            logger.warning("Couldn't set the %s role for member %s: %s", role.name, member.id, exc)

    async def _weekly(self, guild: discord.Guild, entries: list[Entry], now: datetime) -> None:
        if now.weekday() != 0 or now.hour < WEEKLY_HOUR_UTC or not entries:
            return
        if await self.bot.db.claim_bank_weekly(guild.id, now.strftime("%G-W%V")):
            await self._post(guild, weekly_text(entries, now))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Bank(bot))
