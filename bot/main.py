# Hi
# Hi
"""Entrypoint: python -m bot.main"""
from __future__ import annotations

import asyncio
import logging

import discord
from discord.ext import commands

from bot.config import Config
from bot.db.crypto import load_or_create_key
from bot.db.database import Database
from bot.discord_ui import on_app_command_error
from bot.uex.client import UexClient
from bot.uex.exceptions import UexApiError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("uexbot")

INITIAL_COGS = (
    "bot.cogs.account",
    "bot.cogs.prices",
    "bot.cogs.alerts",
    "bot.cogs.trades",
    "bot.cogs.trends",
    "bot.cogs.marketplace",
    "bot.cogs.intelligence",
    "bot.cogs.intelligence_brief",
    "bot.cogs.marketplace_alerts",
    "bot.cogs.stock_alerts",
    "bot.cogs.digest",
    "bot.cogs.diagnostics",
    "bot.cogs.help",
    "bot.cogs.scanner",
    "bot.cogs.liquidity",
    "bot.cogs.personal_inventory",
    "bot.cogs.negotiation_alerts",
    "bot.cogs.trading_preferences",
    "bot.cogs.route_progression",
    "bot.cogs.refinery",
    "bot.cogs.mining_locations",
    "bot.cogs.blueprints",
    "bot.cogs.item_finder",
    "bot.cogs.ship_parts_finder",
    "bot.cogs.ship_shops",
    "bot.cogs.anniversaries",
    "bot.cogs.welcome",
    "bot.cogs.voice_ranks",
    "bot.cogs.welcome_back",
    "bot.cogs.role_picker",
    "bot.cogs.event_cards",
    "bot.cogs.server_analytics",
    "bot.cogs.new_members",
    "bot.cogs.bank",
)


class UexBot(commands.Bot):
    def __init__(self, config: Config) -> None:
        # One privileged intent, Server Members: server anniversaries (bot/cogs/anniversaries.py)
        # need the member list and join dates. It must also be switched on in the Developer
        # Portal or Discord refuses the connection at startup - README says so. Nothing reads what
        # other people write, so Message Content and Presence stay off (audit MSG-14); welcome_back,
        # role_picker and server_analytics only note who posted where and when (audit DOC-1).
        intents = discord.Intents.default()
        intents.members = True
        # Never @everyone, @here or a role by default, whatever ends up in a message: replies echo
        # what players type, and alerts carry text other players wrote (audit REL-2). A send that
        # should ping only its owner narrows this further (bot/delivery.py). The only role pings are
        # the two sends that name their one role themselves: role_picker's Mentor ping and an event
        # card's Org Events mention (audit DOC-1).
        super().__init__(command_prefix="!uex-unused-", intents=intents,
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False))
        self.config = config
        # Every slash command answers when it fails, instead of leaving "thinking..." up.
        self.tree.error(on_app_command_error)

        # Fernet key for encrypting per-user UEX secret keys at rest, stored next to the DB.
        credentials_key_path = config.database_path.parent / "credentials.key"
        fernet = load_or_create_key(credentials_key_path)

        self.db = Database(config.database_path, fernet)
        self.uex = UexClient(
            app_token=config.uex_app_token,
            # Optional: only used as a fallback if a caller doesn't pass their own key
            # (kept for the bot owner's own convenience/testing). Real multi-user access
            # goes through each member's own linked account (bot/cogs/account.py).
            default_secret_key=config.uex_secret_key,
        )

    async def setup_hook(self) -> None:
        await self.db.init()

        for extension in INITIAL_COGS:
            try:
                await self.load_extension(extension)
                logger.info("Loaded extension %s", extension)
            except Exception as e:
                logger.error("Failed to load extension %s: %s", extension, e)

        if self.config.discord_dev_guild_id:
            guild = discord.Object(id=self.config.discord_dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            # Sync to the specific dev guild for immediate availability
            synced = await self.tree.sync(guild=guild)
            logger.info("Synced %d commands to dev guild %s", len(synced), guild.id)
        else:
            # Fallback to global sync if no dev guild is provided
            synced = await self.tree.sync()
            logger.info("Synced %d global commands", len(synced))

    async def close(self) -> None:
        await self.uex.aclose()
        await super().close()

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (id=%s)", self.user, self.user.id if self.user else "?")
        # Item-name autocomplete reads the warm cache only (get_cached_item_catalog), which
        # never fetches itself - without this, autocomplete returns nothing until some
        # unrelated background loop happens to warm it, up to its own poll interval later.
        try:
            await self.uex.get_item_catalog()
        except UexApiError as exc:
            logger.warning("Could not warm the item catalog at startup: %s", exc)

    async def on_app_command_completion(
        self, interaction: discord.Interaction, command: discord.app_commands.Command,
    ) -> None:
        """discord.py dispatches this after every slash command that completes WITHOUT
        raising - never for a failed one, so this only ever counts real, successful usage.
        Best-effort only: a failure here must never surface to the user, since by this
        point the command's own response has already been sent. Records the raw user_id
        with no owner-exclusion here - see /command-usage (bot/cogs/diagnostics.py) for
        where that happens, at read time. display_name (not the raw username) is stored -
        it's the guild nickname when the interaction has one, falling back to the user's
        global display name/username otherwise (discord.py's own User/Member.display_name
        already handles that distinction), which is the name the owner would actually
        recognize them by when deciding who to reach out to."""
        try:
            await self.db.record_command_usage(
                command.qualified_name, interaction.user.id, interaction.user.display_name,
            )
        except Exception:
            logger.warning("Could not record command usage for %s", command.qualified_name, exc_info=True)

    @commands.command()
    @commands.is_owner()
    async def sync(self, ctx: commands.Context, spec: str | None = None) -> None:
        """Syncs slash commands on demand.
        Usage:
          !sync        -> Syncs commands to the CURRENT guild instantly
          !sync global -> Syncs commands globally (takes up to 1 hour)
          !sync clear  -> Clears commands from the current guild
        """
        if spec == "global":
            synced = await self.tree.sync()
            await ctx.send(f"🌍 Synced {len(synced)} commands globally.")
        elif spec == "clear":
            self.tree.clear_commands(guild=ctx.guild)
            synced = await self.tree.sync(guild=ctx.guild)
            await ctx.send("🧹 Cleared all commands from this guild.")
        else:
            guild = discord.Object(id=ctx.guild.id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            await ctx.send(
                f"✅ Synced {len(synced)} commands instantly to **{ctx.guild.name}**."
            )

async def run() -> None:
    config = Config.from_env()
    bot = UexBot(config)
    async with bot:
        await bot.start(config.discord_bot_token)


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("Shutting down.")


if __name__ == "__main__":
    main()
