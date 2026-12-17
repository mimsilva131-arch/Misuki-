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


def _is_owner(interaction: discord.Interaction) -> bool:
    try:
        owner_id = int(os.getenv("OWNER_ID", "1146083816503529545"))
    except (TypeError, ValueError):
        owner_id = 1146083816503529545
    return interaction.user.id == owner_id


def _parse_duration(amount, unit):
    units = {"m": 60, "h": 3600, "d": 86400}
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        return None
    if amount <= 0 or unit not in units:
        return None
    return min(amount * units[unit], 30 * 86400)


def _format_remaining(expires_at):
    if not expires_at:
        return "until disabled"
    seconds = max(0, int(float(expires_at) - time.time()))
    if seconds >= 86400:
        return f"{seconds // 86400}d"
    if seconds >= 3600:
        return f"{seconds // 3600}h"
    return f"{max(1, seconds // 60)}m"


class Theme(commands.GroupCog, group_name="themes", group_description="Manage the temporary festive theme of the Misuki website."):
    """Discord command group for temporary Misuki website themes."""

    @app_commands.command(name="set", description="Temporarily activate a festive website theme.")
    @app_commands.choices(
        event=[
            app_commands.Choice(name=name, value=value)
            for value, (name, _) in THEMES.items()
        ],
        unit=[
            app_commands.Choice(name="Minutes", value="m"),
            app_commands.Choice(name="Hours", value="h"),
            app_commands.Choice(name="Days", value="d"),
        ],
    )
    @app_commands.describe(
        event="Choose the festive event.",
        unit="Choose minutes, hours or days.",
        duration="Enter the number of minutes, hours or days.",
    )
    async def themes_set(
        self,
        interaction: discord.Interaction,
        event: str,
        unit: str,
        duration: int,
    ):
        if not _is_owner(interaction):
            await interaction.response.send_message(
                "Only the Misuki owner can change the global website theme.",
                ephemeral=True,
            )
            return

        try:
            duration_value = int(duration)
        except (TypeError, ValueError):
            duration_value = 0

        if event not in THEMES:
            await interaction.response.send_message(
                "Invalid festive event.",
                ephemeral=True,
            )
            return

        seconds = _parse_duration(duration_value, unit)
        if seconds is None or duration_value > 43200:
            await interaction.response.send_message(
                "Invalid duration. Enter a positive number within the allowed limit.",
                ephemeral=True,
            )
            return

        state = set_theme(event, seconds)
        remaining = _format_remaining(state.get("expires_at"))
        label = THEMES[event][0]
        await interaction.response.send_message(
            f"{label} mode is now active on the Misuki website for {remaining}. "
            "The seasonal interface will automatically return to normal afterwards.",
            ephemeral=True,
        )

    @app_commands.command(name="off", description="Turn off the temporary festive website theme.")
    async def themes_off(self, interaction: discord.Interaction):
        if not _is_owner(interaction):
            await interaction.response.send_message(
                "Only the Misuki owner can change the global website theme.",
                ephemeral=True,
            )
            return

        set_theme("default")
        await interaction.response.send_message(
            "The festive theme has been turned off. The Misuki website is back to normal.",
            ephemeral=True,
        )


async def setup(bot):
    await bot.add_cog(Theme(bot))
