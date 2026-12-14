import os
import time

import discord
from discord import app_commands
from discord.ext import commands

from theme_manager import set_theme


THEMES = {
    "newyear": ("New Year", "New Year mode"),
    "valentines": ("Valentine's Day", "Valentine's Day mode"),
    "carnival": ("Carnival", "Carnival mode"),
    "easter": ("Easter", "Easter mode"),
    "saojoao": ("São João", "São João mode"),
    "halloween": ("Halloween", "Halloween mode"),
    "christmas": ("Christmas", "Christmas mode"),
}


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

    @app_commands.command(name="theme", description="Temporarily switch the Misuki website to a festive theme.")
    @app_commands.describe(
        event="Choose the festive event.",
        unit="Choose minutes, hours or days.",
        duration="Enter the number of minutes, hours or days.",
    )
    @app_commands.choices(
        event=[app_commands.Choice(name=name, value=value) for value, (name, _) in THEMES.items()],
        unit=[
            app_commands.Choice(name="Minutes", value="m"),
            app_commands.Choice(name="Hours", value="h"),
            app_commands.Choice(name="Days", value="d"),
        ],
    )
    async def theme(
        self,
        interaction: discord.Interaction,
        event: app_commands.Choice[str],
        unit: app_commands.Choice[str],
        duration: app_commands.Range[int, 1, 43200],
    ):
        seconds = self._parse_duration(duration, unit.value)
        if seconds is None:
            await interaction.response.send_message(
                "Invalid duration. Enter a positive number within the allowed limit.",
                ephemeral=True,
            )
            return

        state = set_theme(event.value, seconds)
        remaining = self._format_remaining(state.get("expires_at"))
        label = THEMES[event.value][0]
        await interaction.response.send_message(
            f"{label} mode is now active on the Misuki website for {remaining}. "
            "The seasonal interface will automatically return to normal afterwards.",
            ephemeral=True,
        )

    @theme.error
    async def theme_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            message = "Only the Misuki owner can change the global website theme."
            if not interaction.response.is_done():
                await interaction.response.send_message(message, ephemeral=True)
            else:
                await interaction.followup.send(message, ephemeral=True)
            return
        raise error

    @app_commands.command(name="theme_off", description="Turn off the temporary festive website theme.")
    async def theme_off(self, interaction: discord.Interaction):
        set_theme("default")
        await interaction.response.send_message(
            "The festive theme has been turned off. The Misuki website is back to normal.",
            ephemeral=True,
        )

    @theme_off.error
    async def theme_off_error(self, interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            message = "Only the Misuki owner can change the global website theme."
            if not interaction.response.is_done():
                await interaction.response.send_message(message, ephemeral=True)
            else:
                await interaction.followup.send(message, ephemeral=True)
            return
        raise error

    @app_commands.command(name="christmas", description="Temporarily switch the Misuki website to Christmas mode.")
    @app_commands.describe(unit="Choose minutes, hours or days.", duration="Enter the number of minutes, hours or days.")
    @app_commands.choices(
        unit=[
            app_commands.Choice(name="Minutes", value="m"),
            app_commands.Choice(name="Hours", value="h"),
            app_commands.Choice(name="Days", value="d"),
        ]
    )
    async def christmas(
        self,
        interaction: discord.Interaction,
        unit: app_commands.Choice[str],
        duration: app_commands.Range[int, 1, 43200],
    ):
        seconds = self._parse_duration(duration, unit.value)
        if seconds is None:
            await interaction.response.send_message(
                "Invalid duration. Enter a positive number within the allowed limit.",
                ephemeral=True,
            )
            return
        state = set_theme("christmas", seconds)
        await interaction.response.send_message(
            f"Christmas mode is now active for {self._format_remaining(state.get('expires_at'))}.",
            ephemeral=True,
        )

    @christmas.error
    async def christmas_error(self, interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "Only the Misuki owner can change the global website theme.", ephemeral=True
                )
            else:
                await interaction.followup.send(
                    "Only the Misuki owner can change the global website theme.", ephemeral=True
                )
            return
        raise error

    @app_commands.command(name="christmas_off", description="Turn off the temporary Christmas website theme.")
    async def christmas_off(self, interaction: discord.Interaction):
        set_theme("default")
        await interaction.response.send_message(
            "Christmas mode has been turned off. The Misuki website is back to normal.",
            ephemeral=True,
        )

    @christmas_off.error
    async def christmas_off_error(self, interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "Only the Misuki owner can change the global website theme.", ephemeral=True
                )
            else:
                await interaction.followup.send(
                    "Only the Misuki owner can change the global website theme.", ephemeral=True
                )
            return
        raise error

    @staticmethod
    def _parse_duration(amount, unit):
        units = {"m": 60, "h": 3600, "d": 86400}
        try:
            amount = int(amount)
        except (TypeError, ValueError):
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
