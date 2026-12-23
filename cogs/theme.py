import os
import time

import discord
from discord import app_commands
from discord.ext import commands

from theme_manager import get_theme, set_theme


class Theme(commands.Cog):
    """Owner-controlled temporary website themes."""

    themes = app_commands.Group(
        name="themes",
        description="Manage Misuki's global festive website themes."
    )

    christmas = app_commands.Group(
        name="christmas",
        description="Manage the Christmas theme.",
        parent=themes
    )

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

    @themes.command(
        name="status",
        description="Show the active Misuki website theme and its remaining duration."
    )
    async def themes_status(self, interaction: discord.Interaction):
        state = get_theme()
        theme = str(state.get("theme") or "default").lower()
        remaining = self._format_remaining(state.get("expires_at"))

        embed = discord.Embed(
            title="🎨 Misuki Themes",
            description=(
                "Control the festive appearance of the Misuki website.\n\n"
                "Available themes:\n"
                "🎄 Christmas — /themes christmas on\n"
                "❌ Christmas off — /themes christmas off"
            ),
            color=discord.Color.blurple()
        )
        embed.add_field(name="Current theme", value=f"**{theme.title()}**", inline=True)
        embed.add_field(name="Duration", value=remaining, inline=True)

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @christmas.command(
        name="on",
        description="Activate the Christmas theme for a chosen duration."
    )
    @app_commands.describe(
        duration="How many units the Christmas theme should remain active.",
        unit="The duration unit."
    )
    @app_commands.choices(
        unit=[
            app_commands.Choice(name="Minutes", value="minutes"),
            app_commands.Choice(name="Hours", value="hours"),
            app_commands.Choice(name="Days", value="days"),
        ]
    )
    async def christmas_on(
        self,
        interaction: discord.Interaction,
        duration: app_commands.Range[int, 1, 43200],
        unit: app_commands.Choice[str],
    ):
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

        state = set_theme("christmas", seconds)
        remaining = self._format_remaining(state.get("expires_at"))

        await interaction.response.send_message(
            f"🎄 Christmas theme activated.\n"
            f"Duration: {duration} {unit.name.lower()}\n"
            f"Automatic reset: {remaining}.",
            ephemeral=True,
        )

    @christmas.command(
        name="off",
        description="Turn off the Christmas theme immediately."
    )
    async def christmas_off(self, interaction: discord.Interaction):
        set_theme("default")
        await interaction.response.send_message(
            "🎄 Christmas theme has been turned off. "
            "Misuki is back to the original theme.",
            ephemeral=True,
        )

    @themes_status.error
    @christmas_on.error
    @christmas_off.error
    async def theme_command_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            message = "Only the Misuki owner can change the global website theme."
            if not interaction.response.is_done():
                await interaction.response.send_message(message, ephemeral=True)
            else:
                await interaction.followup.send(message, ephemeral=True)
            return
        raise error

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


async def setup(bot):
    await bot.add_cog(Theme(bot))
