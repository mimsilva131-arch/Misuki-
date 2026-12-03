import asyncio
import json
import os
import re
import time

import discord
import requests
from discord import app_commands
from discord.ext import commands


OWNER_ID = int(os.getenv("OWNER_ID", "1146083816503529545") or 1146083816503529545)
SITE_URL = os.getenv("MISUKI_SITE_URL", "https://misuki.onrender.com").rstrip("/")
VERSION_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "misuki_version.json")
BOT_VERSION = "1.0.0"
SITE_VERSION = os.getenv("SITE_VERSION", "").strip() or "1.0.0"

STATE_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "maintenance.json",
)

ESSENTIAL_COMMANDS = {
    "maintenance",
    "help",
    "ping",
    "status",
}


class Maintenance(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.active = False
        self.estimated = ""
        self.changes = ""
        self.scope = "both"
        self.started_at = 0.0
        self.duration_seconds = 0
        self._finishing = False
        self.bot_version = self._load_version()
        self.site_version = SITE_VERSION
        self.site_maintenance_count = 0
        self._sync_task = None
        self._load_state()

    def _is_owner(self, interaction):
        """Maintenance is restricted to the bot owner or configured staff roles."""
        try:
            configured = int(os.getenv("OWNER_ID", "1146083816503529545") or "1146083816503529545")
        except (TypeError, ValueError):
            configured = 0

        if configured and interaction.user.id == configured:
            return True

        guild = interaction.guild
        if guild is None:
            return False

        config = self.bot.get_cog("Config")
        if config is not None:
            try:
                staff_role_ids = config.get_roles(guild.id, "staff") or []
                user_role_ids = {role.id for role in getattr(interaction.user, "roles", [])}
                if any(int(role_id) in user_role_ids for role_id in staff_role_ids):
                    return True
            except Exception:
                pass

        return False

    def _load_version(self):
        try:
            with open(VERSION_FILE, "r", encoding="utf-8") as file:
                state = json.load(file)
            version = str(state.get("bot_version") or "").strip()
            if version:
                return version
        except Exception:
            pass
        return BOT_VERSION

    def _save_version(self, version):
        os.makedirs(os.path.dirname(VERSION_FILE), exist_ok=True)
        temporary = VERSION_FILE + ".tmp"
        with open(temporary, "w", encoding="utf-8") as file:
            json.dump({"bot_version": version}, file, ensure_ascii=False, indent=2)
        os.replace(temporary, VERSION_FILE)

    def _load_state(self):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as file:
                state = json.load(file)

            if isinstance(state, dict) and state.get("active"):
                self.active = True
                self.estimated = str(state.get("estimated") or "Not specified")
                self.changes = str(state.get("changes") or "Maintenance work in progress.")
                self.scope = str(state.get("scope") or "both")
                self.started_at = float(state.get("started_at") or time.time())
                self.duration_seconds = int(state.get("duration_seconds") or self._parse_duration(self.estimated) or 0)
                self.bot_version = self._load_version()
                self.site_version = str(state.get("site_version") or SITE_VERSION)
                self.site_maintenance_count = int(state.get("site_maintenance_count") or 0)
        except Exception:
            pass

    def _save_state(self):
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        temporary = STATE_FILE + ".tmp"

        if self.active:
            state = {
                "active": True,
                "estimated": self.estimated,
                "changes": self.changes,
                "scope": self.scope,
                "started_at": self.started_at,
                "duration_seconds": self.duration_seconds,
                "bot_version": self.bot_version,
                "site_version": self.site_version,
                "site_maintenance_count": self.site_maintenance_count,
            }
        else:
            state = {"active": False}

        with open(temporary, "w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False)
        os.replace(temporary, STATE_FILE)

    async def _sync_site(self):
        payload = {
            "active": self.active and self.scope in {"site", "app", "both"},
            "estimated": self.estimated,
            "changes": self.changes,
            "scope": self.scope,
            "started_at": self.started_at,
            "duration_seconds": self.duration_seconds,
            "bot_version": self.bot_version,
            "site_version": self.site_version,
        }

        def send():
            try:
                return requests.post(
                    f"{SITE_URL}/api/maintenance",
                    json=payload,
                    headers={
                        "X-Misuki-Bot-Token": os.getenv("DISCORD_BOT_TOKEN", "")
                    },
                    timeout=4,
                )
            except Exception as error:
                print(f"⚠️ Could not sync maintenance state with site: {error}")
                return None

        response = await asyncio.to_thread(send)
        if response is None:
            return False

        if response.status_code >= 400:
            print(
                f"⚠️ Site maintenance endpoint returned "
                f"{response.status_code}: {response.text[:200]}"
            )
            return False

        return True

    @staticmethod
    def _increment_site_version(version):
        match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(version).strip())
        if not match:
            return "1.0.1"
        major, minor, patch = map(int, match.groups())
        return f"{major}.{minor}.{patch + 1}"

    @staticmethod
    def _parse_duration(value):
        """Convert a friendly interval such as '15 minutes' or '1h 30m' to seconds."""
        text = str(value or "").strip().lower()
        if not text:
            return 0

        total = 0
        matched = False
        for amount, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d)", text):
            matched = True
            number = float(amount)
            if unit.startswith("s"):
                multiplier = 1
            elif unit.startswith("m"):
                multiplier = 60
            elif unit.startswith("h"):
                multiplier = 3600
            else:
                multiplier = 86400
            total += number * multiplier

        if not matched and re.fullmatch(r"\d+(?:\.\d+)?", text):
            total = float(text) * 60
            matched = True

        seconds = int(total)
        if not matched or seconds <= 0 or seconds > 7 * 24 * 60 * 60:
            return 0
        return seconds

    async def _sync_loop(self):
        await self.bot.wait_until_ready()

        while not self.bot.is_closed():
            if self.active:
                if self.duration_seconds > 0 and time.time() >= self.started_at + self.duration_seconds:
                    await self._finish_maintenance(self.changes, automatic=True)
                elif self.scope in {"site", "app", "both"}:
                    await self._sync_site()
            await asyncio.sleep(10)

    @commands.Cog.listener()
    async def on_ready(self):
        if self._sync_task is None or self._sync_task.done():
            self._sync_task = asyncio.create_task(self._sync_loop())

    def cog_unload(self):
        if self._sync_task:
            self._sync_task.cancel()

    def is_active(self):
        return self.active

    def is_command_allowed(self, command_name):
        return command_name in ESSENTIAL_COMMANDS

    def _find_announcement_channel(self, guild):
        """Find the configured announcements channel, then safe fallbacks."""
        me = guild.me
        if me is None:
            return None

        # Prefer the channel explicitly configured in /setup -> Announcements.
        config = self.bot.get_cog("Config")
        if config is not None:
            try:
                channel_id = config.get_channel_value(
                    guild.id,
                    "announcement_channel_id",
                )
            except Exception:
                channel_id = None

            if channel_id:
                channel = guild.get_channel(int(channel_id))
                if channel is not None:
                    permissions = channel.permissions_for(me)
                    if permissions.view_channel and permissions.send_messages:
                        return channel

        # If no configured channel is available, prefer a Discord News channel.
        candidates = [
            channel
            for channel in guild.channels
            if isinstance(channel, discord.TextChannel)
            and channel.type == discord.ChannelType.news
        ]

        for channel in candidates:
            permissions = channel.permissions_for(me)
            if permissions.view_channel and permissions.send_messages:
                return channel

        return None

    async def _finish_maintenance(self, changes, automatic=False):
        if not self.active or self._finishing:
            return False

        self._finishing = True
        try:
            final_changes = (changes or self.changes).strip()
            self.active = False
            self.changes = final_changes
            self.duration_seconds = 0
            self._save_state()

            site_synced = await self._sync_site()
            sent, failed = await self._announce_completion(final_changes)
            if automatic:
                print(
                    "🛠️ Maintenance ended automatically after the estimated interval. "
                    f"Announcements sent: {sent}, unavailable: {failed}."
                )
            return site_synced
        finally:
            self._finishing = False

    async def _announce_completion(self, changes):
        message = (
            "🛠️ **Misuki maintenance completed**\n\n"
            f"**What changed:** {changes}\n"
            f"**Bot version:** {self.bot_version}\n"
            f"**Site version:** {self.site_version}\n\n"
            "The maintenance has finished and normal activity has been restored. "
            "Thank you for your patience."
        )

        sent = 0
        failed = 0

        for guild in list(self.bot.guilds):
            channel = self._find_announcement_channel(guild)
            if channel is None:
                failed += 1
                continue

            try:
                await channel.send(message)
                sent += 1
            except (discord.Forbidden, discord.HTTPException):
                failed += 1

        self._last_announcement_sent = sent
        self._last_announcement_unavailable = failed
        return sent, failed

    @app_commands.command(
        name="maintenance",
        description="Start or finish Misuki maintenance mode."
    )
    @app_commands.describe(
        action="Start or finish maintenance.",
        estimated="Estimated maintenance interval. Required when starting maintenance.",
        scope="What is being maintained.",
        changes="What the update/maintenance will change.",
    )
    @app_commands.choices(
        action=[
            app_commands.Choice(name="Start", value="start"),
            app_commands.Choice(name="Finish", value="finish"),
        ],
        scope=[
            app_commands.Choice(name="Bot + Site", value="both"),
            app_commands.Choice(name="Bot only", value="bot"),
            app_commands.Choice(name="Site only", value="site"),
        ],
    )
    async def maintenance(
        self,
        interaction: discord.Interaction,
        action: app_commands.Choice[str],
        estimated: str | None = None,
        scope: app_commands.Choice[str] | None = None,
        changes: str | None = None,
    ):
        if not self._is_owner(interaction):
            await interaction.response.send_message(
                "❌ You do not have permission to use maintenance mode.",
                ephemeral=True,
            )
            return

        if action.value == "start":
            if self.active:
                await interaction.response.send_message(
                    "⚠️ Maintenance mode is already active.",
                    ephemeral=True,
                )
                return

            self.estimated = (estimated or "").strip()
            self.duration_seconds = self._parse_duration(self.estimated)
            if self.duration_seconds <= 0:
                await interaction.response.send_message(
                    "❌ A valid estimated interval is required when starting maintenance. Use a value such as `15 minutes`, `1 hour`, `1h 30m`, or `90m` (maximum 7 days).",
                    ephemeral=True,
                )
                return

            self.active = True
            self.changes = (changes or "Maintenance work in progress.").strip()
            self.scope = scope.value if scope else "both"
            self.started_at = time.time()
            self.bot_version = self._increment_site_version(self._load_version())
            self._save_version(self.bot_version)
            self.site_version = self._increment_site_version(self.site_version or SITE_VERSION)
            self.site_maintenance_count += 1
            self._save_state()

            site_synced = await self._sync_site()

            await interaction.response.send_message(
                "🛠️ **Maintenance mode enabled.**\n\n"
                f"**Estimated time:** {self.estimated}\n"
                "**Automatic end:** enabled\n"
                f"**Scope:** {self.scope}\n"
                f"**Changes:** {self.changes}\n\n"
                f"**Site page:** {SITE_URL}/maintenance\n"
                f"**Site sync:** {'✅ Active' if site_synced else '⚠️ Waiting for site connection'}\n\n"
                "The bot is now restricted to essential activity.",
                ephemeral=True,
            )
            return

        if not self.active:
            await interaction.response.send_message(
                "ℹ️ Maintenance mode is not active.",
                ephemeral=True,
            )
            return

        final_changes = (changes or self.changes).strip()
        self.bot_version = self._load_version()
        site_synced = await self._finish_maintenance(final_changes)

        # Report the real announcement result instead of claiming every
        # server received an announcement when a channel is unavailable.
        sent, unavailable = await self._announce_completion(final_changes) if False else (0, 0)
        # _finish_maintenance already sends the announcement; the counts are
        # kept in the cog so the command can report them without duplicating it.
        sent = getattr(self, "_last_announcement_sent", 0)
        unavailable = getattr(self, "_last_announcement_unavailable", 0)

        await interaction.response.send_message(
            "✅ **Maintenance completed.**\n\n"
            f"**Bot version:** {self.bot_version}\n"
            f"**Site version:** {self.site_version}\n"
            f"**Server announcements:** {sent} sent, {unavailable} unavailable.\n"
            f"**Site sync:** {'✅ Restored' if site_synced else '⚠️ Site sync pending'}",
            ephemeral=True,
        )


    @maintenance.error
    async def maintenance_error(self, interaction: discord.Interaction, error):
        print(f"❌ /maintenance failed: {type(error).__name__}: {error}")
        try:
            message = (
                "❌ Maintenance could not be completed because the bot encountered "
                "an internal error. No maintenance action was applied."
            )
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except Exception as response_error:
            print(
                "❌ Could not send /maintenance error response: "
                f"{type(response_error).__name__}: {response_error}"
            )


async def setup(bot):
    await bot.add_cog(Maintenance(bot))
