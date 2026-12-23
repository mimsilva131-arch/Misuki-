import os
import time

import discord
from discord import app_commands
from discord.ext import commands

from theme_manager import get_theme, set_theme


class Theme(commands.Cog):
    """Owner-controlled temporary website themes."""

    THEME_CHOICES = [
        app_commands.Choice(name="🎄 Christmas", value="christmas"),
        app_commands.Choice(name="🎃 Halloween", value="halloween"),
        app_commands.Choice(name="🎭 Carnival", value="carnival"),
        app_commands.Choice(name="🐣 Easter", value="easter"),
        app_commands.Choice(name="🎆 New Year", value="newyear"),
        app_commands.Choice(name="💖 Valentine’s", value="valentines"),
        app_commands.Choice(name="🎉 São João", value="saojoao"),
        app_commands.Choice(name="❌ Off — disable any active theme", value="off"),
    ]

    UNIT_CHOICES = [
        app_commands.Choice(name="Minutes", value="minutes"),
        app_commands.Choice(name="Hours", value="hours"),
        app_commands.Choice(name="Days", value="days"),
    ]

    def __init__(self, bot):
        self.bot = bot
        try:
            self.owner_id = int(os.getenv("OWNER_ID", "1146083816503529545"))
        except (TypeError, ValueError):
            self.owner_id = 1146083816503529545

    async def cog_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            raise app_commands.CheckFailure(
                "Only the Misuki owner can change the global website theme."
            )
        return True

    @app_commands.command(
        name="themes",
        description="Choose a festive theme, duration and unit, or turn the active theme off."
    )
    @app_commands.describe(
        theme="The festive theme to activate, or Off to disable the current theme.",
        duration="How many units the selected theme should remain active.",
        unit="The duration unit: minutes, hours or days."
    )
    @app_commands.choices(theme=THEME_CHOICES, unit=UNIT_CHOICES)
    async def themes(
        self,
        interaction: discord.Interaction,
        theme: app_commands.Choice[str],
        duration: app_commands.Range[int, 1, 43200] | None = None,
        unit: app_commands.Choice[str] | None = None,
    ):
        if theme.value == "off":
            set_theme("default")
            await interaction.response.send_message(
                "🎨 The active festive theme has been turned off. "
                "Misuki is back to the original theme.",
                ephemeral=True,
            )
            return

        if duration is None or unit is None:
            await interaction.response.send_message(
                "❌ Choose a duration and unit as well (Minutes, Hours or Days).",
                ephemeral=True,
            )
            return

        multipliers = {
            "minutes": 60,
            "hours": 3600,
            "days": 86400,
        }
        seconds = int(duration) * multipliers[unit.value]

        if seconds > 30 * 86400:
            await interaction.response.send_message(
                "❌ The maximum theme duration is 30 days.",
                ephemeral=True,
            )
            return

        state = set_theme(theme.value, seconds)
        remaining = self._format_remaining(state.get("expires_at"))
        theme_name = theme.name

        await interaction.response.send_message(
            f"🎨 **{theme_name} theme activated.**\n"
            f"Duration: **{duration} {unit.name.lower()}**\n"
            f"Automatic reset: **{remaining}**.",
            ephemeral=True,
        )

    @staticmethod
    def _format_remaining(expires_at):
        if not expires_at:
            return "Until disabled"

        seconds = max(0, int(float(expires_at) - time.time()))
        if seconds <= 0:
            return "Expired"

        if seconds >= 86400:
            days = seconds // 86400
            return f"{days} day" + ("s" if days != 1 else "")
        if seconds >= 3600:
            hours = seconds // 3600
            return f"{hours} hour" + ("s" if hours != 1 else "")

        minutes = max(1, seconds // 60)
        return f"{minutes} minute" + ("s" if minutes != 1 else "")

    @themes.error
    async def theme_command_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            message = "Only the Misuki owner can change the global website theme."
            if not interaction.response.is_done():
                await interaction.response.send_message(message, ephemeral=True)
            else:
                await interaction.followup.send(message, ephemeral=True)
            return
        raise error


async def setup(bot):
    await bot.add_cog(Theme(bot))
