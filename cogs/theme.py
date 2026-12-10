import os
import time

import discord
from discord import app_commands
from discord.ext import commands

from theme_manager import set_theme


class Theme(commands.Cog):
    """Owner-controlled temporary website themes."""

    def __init__(self, bot):
        self.bot = bot
        try:
            self.owner_id = int(os.getenv("OWNER_ID", "1146083816503529545"))
        except (TypeError, ValueError):
            self.owner_id = 1146083816503529545

    async def cog_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            raise app_commands.CheckFailure("Only the Misuki owner can change the global website theme.")
        return True

    @app_commands.command(
        name="christmas",
        description="Temporarily switch the Misuki website to Christmas mode."
    )
    @app_commands.describe(
        duration="How long Christmas mode should stay active (for example 1h, 6h, 24h or 7d)."
    )
    async def christmas(self, interaction: discord.Interaction, duration: str = "24h"):
        seconds = self._parse_duration(duration)
        if seconds is None:
            await interaction.response.send_message(
                "Invalid duration. Use values such as 1h, 6h, 24h or 7d.",
                ephemeral=True
            )
            return

        state = set_theme("christmas", seconds)
        remaining = self._format_remaining(state.get("expires_at"))

        await interaction.response.send_message(
            f"Christmas mode is now active on the Misuki website for {remaining}. "
            "The seasonal interface will automatically return to normal afterwards.",
            ephemeral=True
        )

    @christmas.error
    async def christmas_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            message = "Only the Misuki owner can change the global website theme."
            if not interaction.response.is_done():
                await interaction.response.send_message(message, ephemeral=True)
            else:
                await interaction.followup.send(message, ephemeral=True)
            return
        raise error

    @app_commands.command(
        name="christmas_off",
        description="Turn off the temporary Christmas website theme."
    )
    async def christmas_off(self, interaction: discord.Interaction):
        set_theme("default")
        await interaction.response.send_message(
            "Christmas mode has been turned off. The Misuki website is back to its normal interface.",
            ephemeral=True
        )

    @christmas_off.error
    async def christmas_off_error(self, interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            message = "Only the Misuki owner can change the global website theme."
            if not interaction.response.is_done():
                await interaction.response.send_message(message, ephemeral=True)
            else:
                await interaction.followup.send(message, ephemeral=True)
            return
        raise error

    @staticmethod
    def _parse_duration(value):
        raw = str(value or "").strip().lower()
        if not raw:
            return None

        units = {"m": 60, "h": 3600, "d": 86400}
        number = raw[:-1]
        unit = raw[-1]
        try:
            amount = float(number)
        except ValueError:
            return None

        if amount <= 0 or unit not in units:
            return None

        return min(amount * units[unit], 30 * 86400)

    @staticmethod
    def _format_remaining(expires_at):
        if not expires_at:
            return "until disabled"

        seconds = max(0, int(float(expires_at) - time.time()))
        if seconds >= 86400:
            return f"{seconds // 86400}d"
        if seconds >= 3600:
            return f"{seconds // 3600}h"
        return f"{max(1, seconds // 60)}m"


async def setup(bot):
    await bot.add_cog(Theme(bot))
