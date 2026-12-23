import os
import sqlite3

import discord
from discord import app_commands
from discord.ext import commands

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DATABASE = os.path.join(DATA_DIR, "misuki.db")

DEFAULT_MESSAGE = "Welcome {user} to **{server}**! 🎉\nYou are member **#{member_count}**."
DEFAULT_TITLE = "Welcome to {server}!"
DEFAULT_DESCRIPTION = "{user}, welcome! We are happy to have you here. 🎉"
DEFAULT_COLOR = 0x5865F2


def ensure_database():
    os.makedirs(DATA_DIR, exist_ok=True)
    connection = sqlite3.connect(DATABASE)
    cursor = connection.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS guild_config (
            guild_id INTEGER PRIMARY KEY,
            welcome_channel_id INTEGER
        )
    """)
    migrations = {
        "welcome_channel_id": "INTEGER",
        "welcome_enabled": "INTEGER NOT NULL DEFAULT 0",
        "welcome_message": "TEXT",
        "welcome_embed_enabled": "INTEGER NOT NULL DEFAULT 1",
        "welcome_title": "TEXT",
        "welcome_description": "TEXT",
        "welcome_color": "TEXT",
        "welcome_image_url": "TEXT",
        "welcome_thumbnail_enabled": "INTEGER NOT NULL DEFAULT 1",
        "welcome_footer": "TEXT",
    }
    cursor.execute("PRAGMA table_info(guild_config)")
    columns = {row[1] for row in cursor.fetchall()}
    for name, definition in migrations.items():
        if name not in columns:
            cursor.execute(f"ALTER TABLE guild_config ADD COLUMN {name} {definition}")
    connection.commit()
    connection.close()


def ensure_guild(guild_id):
    ensure_database()
    connection = sqlite3.connect(DATABASE)
    cursor = connection.cursor()
    cursor.execute("INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)", (guild_id,))
    connection.commit()
    connection.close()


def get_settings(guild_id):
    ensure_guild(guild_id)
    connection = sqlite3.connect(DATABASE)
    cursor = connection.cursor()
    cursor.execute("""
        SELECT welcome_enabled, welcome_channel_id, welcome_message,
               welcome_embed_enabled, welcome_title, welcome_description,
               welcome_color, welcome_image_url, welcome_thumbnail_enabled,
               welcome_footer
        FROM guild_config WHERE guild_id = ?
    """, (guild_id,))
    row = cursor.fetchone()
    connection.close()
    if not row:
        row = (0, None, None, 1, None, None, None, None, 1, None)
    return {
        "enabled": bool(row[0]),
        "channel_id": row[1],
        "message": row[2] or DEFAULT_MESSAGE,
        "embed_enabled": bool(row[3]) if row[3] is not None else True,
        "title": row[4] or DEFAULT_TITLE,
        "description": row[5] or DEFAULT_DESCRIPTION,
        "color": row[6] or f"{DEFAULT_COLOR:06X}",
        "image_url": row[7] or "",
        "thumbnail_enabled": bool(row[8]) if row[8] is not None else True,
        "footer": row[9] or "Misuki",
    }


def save_settings(guild_id, **changes):
    ensure_guild(guild_id)
    mapping = {
        "enabled": "welcome_enabled",
        "channel_id": "welcome_channel_id",
        "message": "welcome_message",
        "embed_enabled": "welcome_embed_enabled",
        "title": "welcome_title",
        "description": "welcome_description",
        "color": "welcome_color",
        "image_url": "welcome_image_url",
        "thumbnail_enabled": "welcome_thumbnail_enabled",
        "footer": "welcome_footer",
    }
    changes = {k: v for k, v in changes.items() if k in mapping}
    if not changes:
        return
    connection = sqlite3.connect(DATABASE)
    cursor = connection.cursor()
    assignments = []
    values = []
    for key, value in changes.items():
        assignments.append(f"{mapping[key]} = ?")
        values.append(value)
    values.append(guild_id)
    cursor.execute(
        f"UPDATE guild_config SET {', '.join(assignments)} WHERE guild_id = ?",
        values,
    )
    connection.commit()
    connection.close()


def replace_variables(value, member):
    result = str(value or "")
    replacements = {
        "{user}": member.mention,
        "{username}": member.name,
        "{server}": member.guild.name,
        "{member_count}": str(member.guild.member_count or len(member.guild.members)),
        "{user_id}": str(member.id),
    }
    for key, replacement in replacements.items():
        result = result.replace(key, replacement)
    return result


def parse_color(value):
    try:
        cleaned = str(value or "").strip().replace("#", "")
        if len(cleaned) != 6:
            raise ValueError
        return discord.Color(int(cleaned, 16))
    except (TypeError, ValueError):
        return discord.Color(DEFAULT_COLOR)


def build_payload(member, settings):
    message = replace_variables(settings["message"], member)
    if len(message) > 2000:
        message = message[:1999] + "…"
    if not settings["embed_enabled"]:
        return message or None, None

    embed = discord.Embed(
        title=replace_variables(settings["title"], member),
        description=replace_variables(settings["description"], member),
        color=parse_color(settings["color"]),
    )
    if settings["image_url"].strip():
        embed.set_image(url=replace_variables(settings["image_url"], member).strip())
    if settings["thumbnail_enabled"]:
        embed.set_thumbnail(url=member.display_avatar.url)
    footer = replace_variables(settings["footer"], member).strip()
    if footer:
        embed.set_footer(text=footer)
    return message or None, embed


class WelcomeMessageModal(discord.ui.Modal, title="Welcome message"):
    message = discord.ui.TextInput(
        label="Message",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=2000,
        placeholder="Welcome {user} to {server}! 🎉",
    )

    def __init__(self, cog):
        super().__init__()
        self.cog = cog
        self.message.default = get_settings(cog._guild_id)["message"]

    async def on_submit(self, interaction):
        save_settings(interaction.guild.id, message=str(self.message.value))
        await self.cog.refresh_panel(interaction, "✅ Welcome message saved.")


class WelcomeEmbedModal(discord.ui.Modal, title="Welcome embed"):
    title_text = discord.ui.TextInput(label="Embed title", required=False, max_length=256)
    description = discord.ui.TextInput(
        label="Embed description", style=discord.TextStyle.paragraph,
        required=False, max_length=4096
    )
    color = discord.ui.TextInput(label="Color (hex)", required=False, max_length=7)
    image_url = discord.ui.TextInput(label="Image URL", required=False, max_length=500)
    footer = discord.ui.TextInput(label="Footer", required=False, max_length=2048)

    def __init__(self, cog):
        super().__init__()
        self.cog = cog
        settings = get_settings(cog._guild_id)
        self.title_text.default = settings["title"]
        self.description.default = settings["description"]
        self.color.default = settings["color"]
        self.image_url.default = settings["image_url"]
        self.footer.default = settings["footer"]

    async def on_submit(self, interaction):
        color = str(self.color.value).strip().replace("#", "")
        if color and (len(color) != 6 or any(c not in "0123456789abcdefABCDEF" for c in color)):
            await interaction.response.send_message(
                "❌ Color must be a 6-digit hex value, for example #5865F2.",
                ephemeral=True,
            )
            return
        save_settings(
            interaction.guild.id,
            title=str(self.title_text.value),
            description=str(self.description.value),
            color=color or f"{DEFAULT_COLOR:06X}",
            image_url=str(self.image_url.value).strip(),
            footer=str(self.footer.value),
        )
        await self.cog.refresh_panel(interaction, "✅ Welcome embed saved.")


class WelcomeChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, cog):
        self.cog = cog
        super().__init__(
            placeholder="Select the welcome channel...",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction):
        channel = self.values[0]
        save_settings(interaction.guild.id, channel_id=channel.id)
        await self.cog.refresh_panel(interaction, f"✅ Welcome channel set to {channel.mention}.")


class WelcomeSetupView(discord.ui.View):
    def __init__(self, cog, owner_id):
        super().__init__(timeout=600)
        self.cog = cog
        self.owner_id = owner_id
        settings = get_settings(cog._guild_id)

        toggle = discord.ui.Button(
            label="Disable" if settings["enabled"] else "Enable",
            emoji="🟢" if settings["enabled"] else "⚪",
            style=discord.ButtonStyle.danger if settings["enabled"] else discord.ButtonStyle.success,
            row=0,
        )
        toggle.callback = self.toggle_callback
        self.add_item(toggle)
        self.add_item(WelcomeChannelSelect(cog))

        message = discord.ui.Button(label="Message", emoji="✏️", style=discord.ButtonStyle.secondary, row=1)
        message.callback = self.message_callback
        self.add_item(message)

        embed = discord.ui.Button(label="Embed", emoji="🎨", style=discord.ButtonStyle.secondary, row=1)
        embed.callback = self.embed_callback
        self.add_item(embed)

        avatar = discord.ui.Button(label="Avatar", emoji="👤", style=discord.ButtonStyle.secondary, row=1)
        avatar.callback = self.avatar_callback
        self.add_item(avatar)

        test = discord.ui.Button(label="Test", emoji="🧪", style=discord.ButtonStyle.primary, row=2)
        test.callback = self.test_callback
        self.add_item(test)

        reset = discord.ui.Button(label="Reset", emoji="♻️", style=discord.ButtonStyle.danger, row=2)
        reset.callback = self.reset_callback
        self.add_item(reset)

        back = discord.ui.Button(label="Back to Setup", emoji="↩️", style=discord.ButtonStyle.secondary, row=2)
        back.callback = self.back_callback
        self.add_item(back)

    async def interaction_check(self, interaction):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "❌ This setup panel belongs to another user.", ephemeral=True
            )
            return False
        return True

    async def toggle_callback(self, interaction):
        settings = get_settings(interaction.guild.id)
        save_settings(interaction.guild.id, enabled=not settings["enabled"])
        state = "enabled" if not settings["enabled"] else "disabled"
        await self.cog.refresh_panel(interaction, f"✅ Welcome system {state}.")

    async def message_callback(self, interaction):
        await interaction.response.send_modal(WelcomeMessageModal(self.cog))

    async def embed_callback(self, interaction):
        await interaction.response.send_modal(WelcomeEmbedModal(self.cog))

    async def avatar_callback(self, interaction):
        settings = get_settings(interaction.guild.id)
        save_settings(interaction.guild.id, thumbnail_enabled=not settings["thumbnail_enabled"])
        state = "shown" if not settings["thumbnail_enabled"] else "hidden"
        await self.cog.refresh_panel(interaction, f"✅ Member avatar {state}.")

    async def test_callback(self, interaction):
        await self.cog.send_welcome(interaction.guild, interaction.user, test=True, interaction=interaction)

    async def reset_callback(self, interaction):
        save_settings(
            interaction.guild.id,
            enabled=False, channel_id=None, message=DEFAULT_MESSAGE,
            embed_enabled=True, title=DEFAULT_TITLE, description=DEFAULT_DESCRIPTION,
            color=f"{DEFAULT_COLOR:06X}", image_url="", thumbnail_enabled=True, footer="Misuki",
        )
        await self.cog.refresh_panel(interaction, "✅ Welcome settings reset.")

    async def back_callback(self, interaction):
        from cogs.config import MainSetupView
        config = self.cog.bot.get_cog("Config")
        embed = discord.Embed(
            title="⚙️ Misuki Bot Setup",
            description="Configure Misuki for this server.\n\nChoose a category below.",
            color=discord.Color.blurple(),
        )
        await interaction.response.edit_message(
            embed=embed, view=MainSetupView(config, interaction.user.id)
        )


class Welcome(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        ensure_database()
        self._guild_id = None

    def panel_embed(self, guild):
        settings = get_settings(guild.id)
        channel = f"<#{settings['channel_id']}>" if settings["channel_id"] else "Not configured"
        return discord.Embed(
            title="👋 Welcome",
            description=(
                "Configure the welcome system for this server.\n\n"
                f"**Status:** {'Enabled' if settings['enabled'] else 'Disabled'}\n"
                f"**Channel:** {channel}\n"
                f"**Embed:** {'Enabled' if settings['embed_enabled'] else 'Disabled'}\n"
                f"**Avatar:** {'Shown' if settings['thumbnail_enabled'] else 'Hidden'}\n\n"
                "Variables: {user} • {username} • {server} • {member_count} • {user_id}"
            ),
            color=discord.Color.blurple(),
        )

    async def refresh_panel(self, interaction, notice=None):
        self._guild_id = interaction.guild.id
        await interaction.response.edit_message(
            content=notice, embed=self.panel_embed(interaction.guild),
            view=WelcomeSetupView(self, interaction.user.id)
        )

    async def send_welcome(self, guild, member, test=False, interaction=None):
        settings = get_settings(guild.id)
        channel = guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
        if channel is None:
            if interaction:
                await interaction.response.send_message("❌ Configure a welcome channel first.", ephemeral=True)
            return False

        me = guild.me
        if me is None:
            return False
        permissions = channel.permissions_for(me)
        missing = []
        if not permissions.view_channel:
            missing.append("View Channel")
        if not permissions.send_messages:
            missing.append("Send Messages")
        if settings["embed_enabled"] and not permissions.embed_links:
            missing.append("Embed Links")
        if missing:
            if interaction:
                await interaction.response.send_message(
                    "❌ Missing bot permissions in the welcome channel: " + ", ".join(missing),
                    ephemeral=True
                )
            return False

        content, embed = build_payload(member, settings)
        await channel.send(
            content=content, embed=embed,
            allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False)
        )
        if interaction:
            await interaction.response.send_message(
                "🧪 Welcome test sent." if test else "✅ Welcome sent.", ephemeral=True
            )
        return True

    @app_commands.command(name="welcome", description="Configure the server welcome system.")
    @app_commands.default_permissions(administrator=True)
    async def welcome_command(self, interaction):
        if interaction.guild is None:
            await interaction.response.send_message("❌ This command can only be used in a server.", ephemeral=True)
            return
        self._guild_id = interaction.guild.id
        await interaction.response.send_message(
            embed=self.panel_embed(interaction.guild),
            view=WelcomeSetupView(self, interaction.user.id),
            ephemeral=True,
        )

    @app_commands.command(name="welcome-test", description="Send a test of the configured welcome message.")
    @app_commands.default_permissions(administrator=True)
    async def welcome_test_command(self, interaction):
        if interaction.guild is None:
            await interaction.response.send_message("❌ This command can only be used in a server.", ephemeral=True)
            return
        await self.send_welcome(interaction.guild, interaction.user, test=True, interaction=interaction)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        settings = get_settings(member.guild.id)
        if not settings["enabled"]:
            return
        try:
            await self.send_welcome(member.guild, member)
        except discord.Forbidden as error:
            print(f"⚠️ Welcome could not be sent in {member.guild.name}: {error}")
        except discord.HTTPException as error:
            print(f"⚠️ Welcome send failed in {member.guild.name}: {error}")
        except Exception as error:
            print(f"❌ Welcome error in {member.guild.name}: {type(error).__name__}: {error}")


async def setup(bot):
    await bot.add_cog(Welcome(bot))
