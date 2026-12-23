import sqlite3
from datetime import datetime
import os

import discord
from discord import app_commands
from discord.ext import commands

from cogs.utility import SettingsView, LanguageView, TimezoneModal, get_user_preferences, TRANSLATIONS, DEFAULT_LANGUAGE, DEFAULT_TIMEZONE, get_bot_permission_checklist, get_bot_permissions_for_interaction, BOT_FEATURE_TRANSLATIONS, BOT_FEATURE_PERMISSIONS
from cogs.welcome import WelcomeSetupView, get_settings as get_welcome_settings


# =========================================================
# PATHS
# =========================================================

BASE_DIR = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)
    )
)

DATA_DIR = os.path.join(
    BASE_DIR,
    "data"
)

os.makedirs(
    DATA_DIR,
    exist_ok=True
)

DATABASE = os.path.join(
    DATA_DIR,
    "misuki.db"
)


# =========================================================
# ROLE OPTIONS
# =========================================================

ROLE_OPTIONS = [
    ("Staff Role", "staff", "👮"),
    ("Moderator Role", "moderator", "🛡️"),
    ("Jailed Role", "jailed", "⛓️"),
    ("Verified Role", "verified", "✅"),
]


# =========================================================
# CHANNEL OPTIONS
# =========================================================

GAME_CHANNEL_SETTINGS = {"games_all_channel_id", "games_animal_channel_id", "games_economy_channel_id"}


CHANNEL_OPTIONS = [
    (
        "Configuration Logs",
        "configuration_log_channel_id",
        "📋"
    ),
    (
        "Transcript Channel",
        "transcript_log_channel_id",
        "🧾"
    ),
    (
        "Jail Logs",
        "jail_log_channel_id",
        "⛓️"
    ),
    (
        "Moderation Logs",
        "moderation_log_channel_id",
        "🛡️"
    ),
    (
        "Welcome Channel",
        "welcome_channel_id",
        "👋"
    ),
    (
        "Announcements Channel",
        "announcement_channel_id",
        "📢"
    ),
    (
        "Verification Channel",
        "verification_channel_id",
        "🔐"
    ),
    (
        "Verified Logs",
        "verified_log_channel_id",
        "✅"
    ),
    (
        "Unverified Logs",
        "unverified_log_channel_id",
        "❌"
    ),
]


# =========================================================
# CONFIG
# =========================================================

class Config(commands.Cog):

    def __init__(self, bot):

        self.bot = bot

        self.create_database()

    # =====================================================
    # DATABASE
    # =====================================================

    def create_database(self):

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS guild_config (
                guild_id INTEGER PRIMARY KEY,

                configuration_log_channel_id INTEGER,

                transcript_log_channel_id INTEGER,

                jail_log_channel_id INTEGER,

                moderation_log_channel_id INTEGER,

                welcome_channel_id INTEGER,

                announcement_channel_id INTEGER,

                verification_channel_id INTEGER,

                verified_log_channel_id INTEGER,

                unverified_log_channel_id INTEGER,

                ticket_category_id INTEGER,
                games_all_channel_id INTEGER,
                games_animal_channel_id INTEGER,
                games_economy_channel_id INTEGER
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS role_permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,

                guild_id INTEGER NOT NULL,

                setting TEXT NOT NULL,

                role_id INTEGER NOT NULL,

                UNIQUE(
                    guild_id,
                    setting,
                    role_id
                )
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS config_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,

                guild_id INTEGER NOT NULL,

                user_id INTEGER NOT NULL,

                setting TEXT NOT NULL,

                old_value TEXT,

                new_value TEXT,

                timestamp TEXT NOT NULL
            )
        """)

        # -------------------------------------------------
        # MIGRATIONS
        # -------------------------------------------------

        cursor.execute(
            "PRAGMA table_info(guild_config)"
        )

        columns = {
            row[1]
            for row in cursor.fetchall()
        }

        migrations = {
            "configuration_log_channel_id": "INTEGER",
            "transcript_log_channel_id": "INTEGER",
            "jail_log_channel_id": "INTEGER",
            "moderation_log_channel_id": "INTEGER",
            "welcome_channel_id": "INTEGER",
            "announcement_channel_id": "INTEGER",
            "verification_channel_id": "INTEGER",
            "verified_log_channel_id": "INTEGER",
            "unverified_log_channel_id": "INTEGER",
            "ticket_category_id": "INTEGER",
            "games_all_channel_id": "INTEGER",
            "games_animal_channel_id": "INTEGER",
            "games_economy_channel_id": "INTEGER",
        }

        for column, data_type in migrations.items():

            if column not in columns:

                cursor.execute(
                    f"""
                    ALTER TABLE guild_config
                    ADD COLUMN {column} {data_type}
                    """
                )

        connection.commit()

        connection.close()

    # =====================================================
    # GUILD ROW
    # =====================================================

    def ensure_guild(
        self,
        guild_id
    ):

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            INSERT OR IGNORE INTO guild_config
            (guild_id)
            VALUES (?)
        """, (
            guild_id,
        ))

        connection.commit()

        connection.close()

    # =====================================================
    # ROLES
    # =====================================================

    def get_roles(
        self,
        guild_id,
        setting
    ):

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            SELECT role_id
            FROM role_permissions

            WHERE guild_id = ?
            AND setting = ?

            ORDER BY id
        """, (
            guild_id,
            setting
        ))

        roles = [
            row[0]
            for row in cursor.fetchall()
        ]

        connection.close()

        return roles

    async def add_roles(
        self,
        guild_id,
        user_id,
        setting,
        roles
    ):

        old_roles = self.get_roles(
            guild_id,
            setting
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        for role in roles:

            cursor.execute("""
                INSERT OR IGNORE INTO role_permissions
                (
                    guild_id,
                    setting,
                    role_id
                )

                VALUES (?, ?, ?)
            """, (
                guild_id,
                setting,
                role.id
            ))

        connection.commit()

        connection.close()

        new_roles = self.get_roles(
            guild_id,
            setting
        )

        await self.add_history(
            guild_id,
            user_id,
            setting,
            old_roles,
            new_roles
        )

        await self.send_config_log(
            guild_id,
            user_id,
            setting,
            old_roles,
            new_roles
        )

    async def remove_role(
        self,
        guild_id,
        user_id,
        setting,
        role_id
    ):

        old_roles = self.get_roles(
            guild_id,
            setting
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            DELETE FROM role_permissions

            WHERE guild_id = ?
            AND setting = ?
            AND role_id = ?
        """, (
            guild_id,
            setting,
            role_id
        ))

        connection.commit()

        connection.close()

        new_roles = self.get_roles(
            guild_id,
            setting
        )

        await self.add_history(
            guild_id,
            user_id,
            setting,
            old_roles,
            new_roles
        )

        await self.send_config_log(
            guild_id,
            user_id,
            setting,
            old_roles,
            new_roles
        )

    async def clear_roles(
        self,
        guild_id,
        user_id,
        setting
    ):

        old_roles = self.get_roles(
            guild_id,
            setting
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            DELETE FROM role_permissions

            WHERE guild_id = ?
            AND setting = ?
        """, (
            guild_id,
            setting
        ))

        connection.commit()

        connection.close()

        await self.add_history(
            guild_id,
            user_id,
            setting,
            old_roles,
            []
        )

        await self.send_config_log(
            guild_id,
            user_id,
            setting,
            old_roles,
            []
        )

    # =====================================================
    # CHANNELS
    # =====================================================

    def get_channel_value(
        self,
        guild_id,
        setting
    ):

        allowed_settings = {option[1] for option in CHANNEL_OPTIONS} | GAME_CHANNEL_SETTINGS

        if setting not in allowed_settings:

            return None

        self.ensure_guild(
            guild_id
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute(
            f"""
            SELECT {setting}

            FROM guild_config

            WHERE guild_id = ?
            """,
            (
                guild_id,
            )
        )

        result = cursor.fetchone()

        connection.close()

        if result is None:

            return None

        return result[0]

    # =====================================================
    # TICKET CATEGORY
    # =====================================================

    def get_ticket_category(
        self,
        guild_id
    ):

        self.ensure_guild(
            guild_id
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            SELECT ticket_category_id

            FROM guild_config

            WHERE guild_id = ?
        """, (
            guild_id,
        ))

        result = cursor.fetchone()

        connection.close()

        if result is None:

            return None

        return result[0]

    async def save_ticket_category(
        self,
        guild_id,
        user_id,
        category_id
    ):

        old_value = self.get_ticket_category(
            guild_id
        )

        self.ensure_guild(
            guild_id
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            UPDATE guild_config

            SET ticket_category_id = ?

            WHERE guild_id = ?
        """, (
            category_id,
            guild_id
        ))

        connection.commit()

        connection.close()

        await self.add_history(
            guild_id,
            user_id,
            "ticket_category_id",
            old_value,
            category_id
        )

        await self.send_config_log(
            guild_id,
            user_id,
            "ticket_category_id",
            old_value,
            category_id
        )

    async def remove_ticket_category(
        self,
        guild_id,
        user_id
    ):

        old_value = self.get_ticket_category(
            guild_id
        )

        self.ensure_guild(
            guild_id
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            UPDATE guild_config

            SET ticket_category_id = NULL

            WHERE guild_id = ?
        """, (
            guild_id,
        ))

        connection.commit()

        connection.close()

        await self.add_history(
            guild_id,
            user_id,
            "ticket_category_id",
            old_value,
            None
        )

        await self.send_config_log(
            guild_id,
            user_id,
            "ticket_category_id",
            old_value,
            None
        )

    # =====================================================
    # SAVE CHANNEL
    # =====================================================

    async def save_channel(
        self,
        guild_id,
        user_id,
        setting,
        channel_id
    ):

        allowed_settings = {option[1] for option in CHANNEL_OPTIONS} | GAME_CHANNEL_SETTINGS

        if setting not in allowed_settings:

            return

        old_value = self.get_channel_value(
            guild_id,
            setting
        )

        self.ensure_guild(
            guild_id
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute(
            f"""
            UPDATE guild_config

            SET {setting} = ?

            WHERE guild_id = ?
            """,
            (
                channel_id,
                guild_id
            )
        )

        connection.commit()

        connection.close()

        await self.add_history(
            guild_id,
            user_id,
            setting,
            old_value,
            channel_id
        )

        await self.send_config_log(
            guild_id,
            user_id,
            setting,
            old_value,
            channel_id
        )

    async def remove_channel(
        self,
        guild_id,
        user_id,
        setting
    ):

        allowed_settings = {
            option[1]
            for option in CHANNEL_OPTIONS
        }

        if setting not in allowed_settings:

            return

        old_value = self.get_channel_value(
            guild_id,
            setting
        )

        self.ensure_guild(
            guild_id
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute(
            f"""
            UPDATE guild_config

            SET {setting} = NULL

            WHERE guild_id = ?
            """,
            (
                guild_id,
            )
        )

        connection.commit()

        connection.close()

        await self.add_history(
            guild_id,
            user_id,
            setting,
            old_value,
            None
        )

        await self.send_config_log(
            guild_id,
            user_id,
            setting,
            old_value,
            None
        )

    # =====================================================
    # HISTORY
    # =====================================================

    async def add_history(
        self,
        guild_id,
        user_id,
        setting,
        old_value,
        new_value
    ):

        timestamp = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        connection = sqlite3.connect(
            DATABASE
        )

        cursor = connection.cursor()

        cursor.execute("""
            INSERT INTO config_history
            (
                guild_id,
                user_id,
                setting,
                old_value,
                new_value,
                timestamp
            )

            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            guild_id,
            user_id,
            setting,
            str(old_value),
            str(new_value),
            timestamp
        ))

        connection.commit()

        connection.close()

    # =====================================================
    # CONFIG LOG
    # =====================================================

    async def send_config_log(
        self,
        guild_id,
        user_id,
        setting,
        old_value,
        new_value
    ):

        log_channel_id = self.get_channel_value(
            guild_id,
            "configuration_log_channel_id"
        )

        if not log_channel_id:

            return

        channel = self.bot.get_channel(
            int(log_channel_id)
        )

        if channel is None:

            return

        guild = self.bot.get_guild(
            guild_id
        )

        if guild is None:

            return

        def format_value(value):

            # ---------------------------------------------
            # LIST OF ROLES
            # ---------------------------------------------

            if isinstance(value, list):

                if not value:

                    return "None"

                mentions = []

                for role_id in value:

                    try:

                        role = guild.get_role(
                            int(role_id)
                        )

                    except (
                        TypeError,
                        ValueError
                    ):

                        continue

                    if role:

                        mentions.append(
                            role.mention
                        )

                return (
                    "\n".join(mentions)
                    if mentions
                    else "None"
                )

            # ---------------------------------------------
            # NONE
            # ---------------------------------------------

            if value is None:

                return "None"

            # ---------------------------------------------
            # INTEGER
            # ---------------------------------------------

            try:

                value = int(value)

            except (
                TypeError,
                ValueError
            ):

                return str(value)

            # ---------------------------------------------
            # CATEGORY
            # ---------------------------------------------

            category = guild.get_channel(
                value
            )

            if isinstance(
                category,
                discord.CategoryChannel
            ):

                return f"**{category.name}**"

            # ---------------------------------------------
            # ROLE
            # ---------------------------------------------

            role = guild.get_role(
                value
            )

            if role:

                return role.mention

            # ---------------------------------------------
            # CHANNEL
            # ---------------------------------------------

            channel_obj = guild.get_channel(
                value
            )

            if channel_obj:

                return channel_obj.mention

            # ---------------------------------------------
            # UNKNOWN ID
            # ---------------------------------------------

            return f"`{value}`"

        embed = discord.Embed(
            title="⚙️ Configuration Changed",
            color=discord.Color.blurple(),
            timestamp=datetime.now()
        )

        embed.add_field(
            name="Administrator",
            value=f"<@{user_id}>",
            inline=False
        )

        embed.add_field(
            name="Setting",
            value=setting,
            inline=False
        )

        embed.add_field(
            name="Previous",
            value=format_value(old_value),
            inline=True
        )

        embed.add_field(
            name="New",
            value=format_value(new_value),
            inline=True
        )

        try:

            await channel.send(
                embed=embed
            )

        except discord.HTTPException:

            pass

    # =====================================================
    # /SETUP
    # =====================================================

    @app_commands.command(
        name="setup",
        description="Configure the Misuki Bot."
    )
    @app_commands.default_permissions(
        administrator=True
    )
    async def setup_command(
        self,
        interaction: discord.Interaction
    ):

        if interaction.guild is None:

            await interaction.response.send_message(
                "❌ This command can only be used in a server.",
                ephemeral=True
            )

            return

        # Acknowledge immediately. Building the setup panel may touch local
        # configuration state and must never consume Discord's 3-second window.
        await interaction.response.defer(ephemeral=True)

        language, _ = get_user_preferences(interaction.user.id)
        text = TRANSLATIONS.get(
            language, TRANSLATIONS[DEFAULT_LANGUAGE]
        )

        embed = discord.Embed(
            title=f"⚙️ {text['setup_title']}",
            description=(
                text['setup_description']
                + "\n\n"
                + text['setup_choose']
            ),
            color=discord.Color.blurple()
        )

        try:
            await interaction.edit_original_response(
                embed=embed,
                view=MainSetupView(self, interaction.user.id)
            )
        except Exception as error:
            print(f"❌ /setup failed while rendering the setup panel: {type(error).__name__}: {error}")
            try:
                await interaction.followup.send(
                    "❌ The setup panel could not be opened. Please try /setup again.",
                    ephemeral=True,
                )
            except Exception:
                pass


    @setup_command.error
    async def setup_command_error(self, interaction: discord.Interaction, error):
        print(f"❌ /setup command error: {type(error).__name__}: {error}")
        try:
            message = "❌ Setup could not be opened. Please try /setup again."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except Exception as response_error:
            print(f"⚠️ Could not send /setup error response: {type(response_error).__name__}: {response_error}")


    # =========================================================
    # /TUTORIAL
    # =========================================================

    @app_commands.command(
        name="tutorial",
        description="Show the setup tutorial and required permissions."
    )
    async def tutorial_command(
        self,
        interaction: discord.Interaction
    ):
        # Acknowledge immediately so Discord never expires the interaction
        # while the tutorial is being built.
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command can only be used in a server.",
                ephemeral=True
            )
            return

        try:
            await interaction.response.defer(ephemeral=True)

            language, _ = get_user_preferences(
                interaction.user.id
            )

            text = TRANSLATIONS.get(
                language,
                TRANSLATIONS[DEFAULT_LANGUAGE]
            )

            embed = discord.Embed(
                title=text.get(
                    "tutorial_title",
                    "Misuki setup tutorial"
                ),
                description=text.get(
                    "tutorial_description",
                    "Configure Misuki from the setup panel."
                ),
                color=discord.Color.blurple()
            )

            def command_mention(name):
                command = self.bot.tree.get_command(name)
                if command is None or not getattr(command, "id", None):
                    return f"/{name}"
                return f"</{name}:{command.id}>"

            setup_mention = command_mention("setup")
            tutorial_mention = command_mention("tutorial")

            # Build the command directory from the live Discord command tree.
            # This keeps /tutorial complete whenever new commands are added,
            # while still presenting them in useful categories.
            command_categories = [
                ("👋 Welcome", {"welcome", "welcome-test"}),
                ("🚀 Getting Started", {"help", "ping", "setup", "tutorial"}),
                ("⚙️ Server Configuration", {"announce", "trigger"}),
                ("🎫 Tickets", {"ticket"}),
                ("🛡️ Moderation", {
                    "warn", "warnings", "unwarn", "clearwarnings", "clear",
                    "timeout", "untimeout", "kick", "ban", "unban", "softban"
                }),
                ("🔐 Verification & Jail", {"verify", "jail", "unjail", "jailinfo"}),
                ("📜 Licenses", {"license", "createlicense", "revokelicense", "extendlicense"}),
                ("🎭 Impersonation", {"impersonate"}),
                ("🎄 Themes & Appearance", {"christmas", "christmas_off"}),
                ("🪙 Games & Economy", {
                    "balance", "work", "economy", "daily", "profile", "shop",
                    "buy", "inventory", "pay", "quests", "claimquest",
                    "streak", "checkin", "animals", "leaderboard", "money"
                }),
                ("🏦 Banking", {
                    "bank", "deposit", "withdraw", "loan", "repay", "bankstatement"
                }),
                ("📈 Investments", {
                    "stocks", "buyshares", "sellshares", "portfolio"
                }),
                ("🎵 Music", {
                    "play", "voicetest", "pause", "resume", "skip", "stop",
                    "queue", "nowplaying", "loop", "leave"
                }),
                ("🛠️ Maintenance & Diagnostics", {"maintenance", "diagnose"}),
            ]

            category_lookup = {}
            for title, roots in command_categories:
                for root in roots:
                    category_lookup[root] = title

            def collect_leaf_commands(command, prefix=""):
                name = getattr(command, "name", None)
                if not name:
                    return []

                full_name = f"{prefix} {name}".strip()
                children = getattr(command, "commands", None)
                if children:
                    result = []
                    for child in children:
                        result.extend(collect_leaf_commands(child, full_name))
                    return result

                return [(full_name, command)]

            live_commands = []
            for root_command in self.bot.tree.get_commands():
                live_commands.extend(collect_leaf_commands(root_command))

            grouped_commands = {title: [] for title, _ in command_categories}
            grouped_commands["📦 Other"] = []

            for full_name, command in sorted(live_commands, key=lambda item: item[0].lower()):
                root = full_name.split(" ", 1)[0].lower()
                category = category_lookup.get(root, "📦 Other")
                command_id = getattr(command, "id", None)
                mention = f"</{full_name}:{command_id}>" if command_id else f"/{full_name}"

                # Use each command's own Discord description so the tutorial
                # gives a quick explanation instead of only listing names.
                description = (getattr(command, "description", None) or "").strip()
                if description:
                    line = f"{mention} — {description}"
                else:
                    line = mention

                grouped_commands[category].append(line)

            # Discord embeds are limited to 25 fields and 6000 total
            # characters. The old tutorial created one field per command-category
            # chunk, which could exceed those limits and make /tutorial fail even
            # when the bot had every permission. Keep the command directory compact.
            # Build the directory without ever truncating the full list.
            # Discord limits an embed field to 1024 characters, so pagination
            # happens below, before any field is created. Every live command
            # remains visible and no artificial "..." is inserted.
            command_directory_lines = []
            for title, commands in grouped_commands.items():
                if not commands:
                    continue
                command_directory_lines.append(
                    f"**{title}:**"
                )
                command_directory_lines.extend(
                    f"• {command_line}"
                    for command_line in commands
                )

            command_directory = "\n".join(command_directory_lines)

            # Live checklist: show which bot permissions are actually present
            # in this server, so administrators can immediately see what is ready.
            checklist = get_bot_permission_checklist(interaction.guild)
            current_channel_missing = get_bot_permissions_for_interaction(interaction, "tutorial")
            checklist_lines = []
            feature_labels = BOT_FEATURE_TRANSLATIONS.get(
                language,
                BOT_FEATURE_TRANSLATIONS["en"]
            )
            ready_label = text.get("tutorial_checklist_ready", "Ready")
            missing_label = text.get("tutorial_checklist_missing", "Missing")

            for feature, missing in checklist:
                feature_label = feature_labels.get(feature, feature)
                if missing:
                    checklist_lines.append(
                        f"🔴 **{feature_label}:** {missing_label} — "
                        + ", ".join(missing)
                    )
                else:
                    checklist_lines.append(
                        f"🟢 **{feature_label}:** {ready_label}"
                    )

            embed.add_field(
                name="🤖 Bot permissions — server-wide",
                value="\n".join(checklist_lines) or "No server-wide permission data available.",
                inline=False
            )

            # Discord channel overwrites can deny permissions even when the bot
            # has them at server level. Keep this separate so the tutorial never
            # ambiguously says only "permissions are missing".
            if current_channel_missing:
                channel_value = (
                    "🔴 **Missing in this channel:** "
                    + ", ".join(current_channel_missing)
                    + "\n\n"
                    "These are channel-level/effective permissions. "
                    "The bot may have the same permissions server-wide but "
                    "a channel overwrite can still block them."
                )
            else:
                channel_value = (
                    "🟢 **All core permissions required here are available.**\n\n"
                    "No channel-level permission issue was detected for /tutorial."
                )

            embed.add_field(
                name="📍 Channel permissions — current channel",
                value=channel_value,
                inline=False
            )

            permission_lines = []
            permission_labels = {
                "view_channel": "View Channels",
                "send_messages": "Send Messages",
                "embed_links": "Embed Links",
                "read_message_history": "Read Message History",
                "manage_channels": "Manage Channels",
                "manage_roles": "Manage Roles",
                "manage_messages": "Manage Messages",
                "moderate_members": "Moderate Members",
                "kick_members": "Kick Members",
                "ban_members": "Ban Members",
                "manage_webhooks": "Manage Webhooks",
                "view_audit_log": "View Audit Log",
            }
            for feature, required in BOT_FEATURE_PERMISSIONS.items():
                feature_label = feature_labels.get(feature, feature)
                names = [permission_labels.get(p, p) for p in sorted(required)]
                suffix = " (optional)" if feature == "Installer detection (optional)" else ""
                permission_lines.append(
                    f"**{feature_label}{suffix}:** " + ", ".join(names)
                )

            embed.add_field(
                name="📋 Required permissions — bot",
                
                value="\n".join(permission_lines),
                inline=False
            )

            embed.add_field(
                name="🧭 What to do next",
                
                value=text.get(
                    "tutorial_steps",
                    "Open {setup} to configure Misuki."
                ).format(
                    setup=setup_mention,
                    tutorial=tutorial_mention
                ),
                inline=False
            )

            embed.add_field(
                name="⚙️ Setup panel",
                
                value=text.get(
                    "tutorial_setup",
                    "Open {setup} to configure the server."
                ).format(
                    setup=setup_mention
                ),
                inline=False
            )

            embed.add_field(
                name="✅ Recommended setup order",
                
                value=text.get(
                    "tutorial_configuration",
                    "Configure Personal Settings, Roles, Channels and the features you want to use."
                ).format(
                    setup=setup_mention,
                    tutorial=tutorial_mention
                ),
                inline=False
            )

            # Split the tutorial into compact pages. Page 1 contains setup,
            # permissions and the live checklist; following pages contain the
            # command directory in manageable chunks.
            pages = []

            page_one = embed.copy()
            pages.append(page_one)

            command_lines = command_directory.split("\n") if command_directory else []
            command_chunks = []
            chunk_lines = []
            chunk_length = 0

            for line in command_lines:
                # Keep every complete command line intact. Command descriptions
                # are already bounded by Discord; 950 leaves room for the field.
                extra_length = len(line) + (1 if chunk_lines else 0)
                if chunk_lines and chunk_length + extra_length > 950:
                    command_chunks.append("\n".join(chunk_lines))
                    chunk_lines = []
                    chunk_length = 0

                chunk_lines.append(line)
                chunk_length += len(line) + (1 if len(chunk_lines) > 1 else 0)

            if chunk_lines:
                command_chunks.append("\n".join(chunk_lines))

            for number, chunk in enumerate(command_chunks, start=2):
                command_page = discord.Embed(
                    title=text.get(
                        "tutorial_title",
                        "Misuki setup tutorial"
                    ) + f" · {number}",
                    description="📚 Command directory",
                    color=discord.Color.blurple()
                )
                command_page.add_field(
                    name="Commands",
                    value=chunk,
                    inline=False
                )
                pages.append(command_page)

            total_pages = len(pages)
            for number, page in enumerate(pages, start=1):
                page.set_footer(
                    text=(
                        text.get(
                            "tutorial_footer",
                            "Use the setup panel to configure Misuki."
                        )
                        + f" • Page {number}/{total_pages}"
                    )
                )

            await interaction.edit_original_response(
                embed=pages[0],
                view=TutorialView(
                    self,
                    interaction.user.id,
                    pages
                )
            )

        except Exception as error:
            print(
                f"❌ /tutorial failed for user {interaction.user.id}: "
                f"{type(error).__name__}: {error}"
            )

            error_message = (
                "❌ I couldn't open the tutorial right now. "
                "Please try again in a moment."
            )

            if interaction.response.is_done():
                await interaction.edit_original_response(
                    content=error_message,
                    embed=None,
                    view=None
                )
            else:
                await interaction.response.send_message(
                    error_message,
                    ephemeral=True
                )


class TutorialSetupButton(discord.ui.Button):

    def __init__(self, config, user_id):
        self.config = config
        self.user_id = user_id
        language, _ = get_user_preferences(user_id)
        text = TRANSLATIONS.get(
            language,
            TRANSLATIONS[DEFAULT_LANGUAGE]
        )
        super().__init__(
            label=text.get("tutorial_open_setup", "Open Setup"),
            emoji="⚙️",
            style=discord.ButtonStyle.primary
        )

    async def callback(self, interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                get_translation(
                    interaction.user.id,
                    "tutorial_wrong_user"
                ),
                ephemeral=True
            )
            return

        language, _ = get_user_preferences(self.user_id)
        text = TRANSLATIONS.get(
            language,
            TRANSLATIONS[DEFAULT_LANGUAGE]
        )

        embed = discord.Embed(
            title=f"⚙️ {text['setup_title']}",
            description=(
                text['setup_description']
                + "\n\n"
                + text['setup_choose']
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=MainSetupView(
                self.config,
                self.user_id
            )
        )


class TutorialView(discord.ui.View):

    def __init__(self, config, user_id, pages):
        super().__init__(timeout=600)
        self.config = config
        self.user_id = user_id
        self.pages = pages
        self.page = 0

        self.previous_button = discord.ui.Button(
            label="Previous",
            emoji="◀️",
            style=discord.ButtonStyle.secondary,
            row=0
        )
        self.next_button = discord.ui.Button(
            label="Next",
            emoji="▶️",
            style=discord.ButtonStyle.secondary,
            row=0
        )

        self.previous_button.callback = self.previous_page
        self.next_button.callback = self.next_page

        self.add_item(self.previous_button)
        self.add_item(self.next_button)
        self.add_item(TutorialSetupButton(config, user_id))

        self._update_buttons()

    def _update_buttons(self):
        self.previous_button.disabled = self.page <= 0
        self.next_button.disabled = self.page >= len(self.pages) - 1

    async def _change_page(self, interaction, delta):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                get_translation(
                    interaction.user.id,
                    "tutorial_wrong_user"
                ),
                ephemeral=True
            )
            return

        self.page = max(0, min(len(self.pages) - 1, self.page + delta))
        self._update_buttons()
        await interaction.response.edit_message(
            embed=self.pages[self.page],
            view=self
        )

    async def previous_page(self, interaction):
        await self._change_page(interaction, -1)

    async def next_page(self, interaction):
        await self._change_page(interaction, 1)


# =========================================================
# MAIN SETUP
# =========================================================

class MainSetupView(discord.ui.View):

    def __init__(self, config, user_id=None):
        self.user_id = user_id

        super().__init__(
            timeout=600
        )

        language, _ = (
            get_user_preferences(self.user_id)
            if self.user_id is not None
            else (DEFAULT_LANGUAGE, DEFAULT_TIMEZONE)
        )
        text = TRANSLATIONS.get(
            language,
            TRANSLATIONS[DEFAULT_LANGUAGE]
        )

        # Personal Settings is an explicit top-level Setup category.
        # Language and Timezone are configured inside it.
        # Personal Settings is a top-level Setup category.
        self.add_item(
            PersonalSettingsCategoryButton(
                config,
                self.user_id,
                row=0
            )
        )


        self.add_item(
            RolesButton(config, language, row=1)
        )

        self.add_item(
            ChannelsButton(config, language, row=1)
        )

        category_options = [
            ("tickets", text["setup_tickets"], "🎫", discord.ButtonStyle.success, 2),
            ("moderation", text["setup_moderation"], "🛡️", discord.ButtonStyle.danger, 2),
            ("verification", text["setup_verification"], "🔐", discord.ButtonStyle.secondary, 2),
            ("jail", text["setup_jail"], "⛓️", discord.ButtonStyle.secondary, 3),
            ("stats", text["setup_stats"], "📊", discord.ButtonStyle.secondary, 3),
            ("games", text["setup_games"], "🎮", discord.ButtonStyle.success, 3),
            ("announcements", text["setup_announcements"], "📢", discord.ButtonStyle.secondary, 3),
        ]

        for key, label, emoji, style, row in category_options:
            self.add_item(
                SimpleCategoryButton(
                    config,
                    label,
                    emoji,
                    style,
                    key,
                    row=row
                )
            )


class PersonalSettingsCategoryButton(
    discord.ui.Button
):

    def __init__(self, config, user_id=None, row=1):
        self.config = config
        self.user_id = user_id
        language, _ = (
            get_user_preferences(user_id)
            if user_id is not None
            else (DEFAULT_LANGUAGE, DEFAULT_TIMEZONE)
        )
        text = TRANSLATIONS.get(
            language,
            TRANSLATIONS[DEFAULT_LANGUAGE]
        )
        super().__init__(
            label=text["setup_settings"],
            emoji="⚙️",
            style=discord.ButtonStyle.primary,
            row=row
        )

    async def callback(self, interaction):
        if self.user_id is not None and interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "❌ These settings belong to another user.",
                ephemeral=True
            )
            return

        language, _ = get_user_preferences(interaction.user.id)
        text = TRANSLATIONS.get(
            language, TRANSLATIONS[DEFAULT_LANGUAGE]
        )

        current_language, current_timezone = get_user_preferences(
            interaction.user.id
        )
        language_name = SUPPORTED_LANGUAGES.get(
            current_language,
            DEFAULT_LANGUAGE
        )

        embed = discord.Embed(
            title=f"⚙️ {text['setup_settings']}",
            description=(
                f"{text['setup_settings_description']}\n\n"
                f"**Current language:** {language_name}\n"
                f"**Current timezone:** {current_timezone}"
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=PersonalSettingsMenu(
                self.config,
                interaction.user.id
            )
        )


class PersonalSettingsMenu(discord.ui.View):

    def __init__(self, config, user_id):
        super().__init__(timeout=600)
        self.config = config
        self.user_id = user_id
        self.add_item(PersonalLanguageButton(user_id))
        self.add_item(PersonalTimezoneButton(user_id))
        self.add_item(BackButton(config))


class PersonalLanguageButton(discord.ui.Button):

    def __init__(self, user_id):
        self.user_id = user_id
        language, _ = get_user_preferences(user_id)
        text = TRANSLATIONS.get(
            language,
            TRANSLATIONS[DEFAULT_LANGUAGE]
        )
        super().__init__(
            label=text["setup_language"],
            emoji="🌐",
            style=discord.ButtonStyle.secondary
        )

    async def callback(self, interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "❌ These settings belong to another user.",
                ephemeral=True
            )
            return

        language, _ = get_user_preferences(interaction.user.id)
        text = TRANSLATIONS.get(
            language, TRANSLATIONS[DEFAULT_LANGUAGE]
        )

        await interaction.response.send_message(
            text["language_title"],
            view=LanguageView(interaction.user.id),
            ephemeral=True
        )


class PersonalTimezoneButton(discord.ui.Button):

    def __init__(self, user_id):
        self.user_id = user_id
        language, _ = get_user_preferences(user_id)
        text = TRANSLATIONS.get(
            language,
            TRANSLATIONS[DEFAULT_LANGUAGE]
        )
        super().__init__(
            label=text["setup_timezone"],
            emoji="🕐",
            style=discord.ButtonStyle.secondary
        )

    async def callback(self, interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "❌ These settings belong to another user.",
                ephemeral=True
            )
            return

        await interaction.response.send_modal(
            TimezoneModal(self.user_id)
        )


# =========================================================
# ROLES
# =========================================================

class RolesButton(discord.ui.Button):

    def __init__(self, config, language=DEFAULT_LANGUAGE, row=0):

        self.config = config

        text = TRANSLATIONS.get(
            language,
            TRANSLATIONS[DEFAULT_LANGUAGE]
        )

        super().__init__(
            label=text["setup_roles"],
            emoji="👥",
            style=discord.ButtonStyle.primary,
            row=row
        )

    async def callback(
        self,
        interaction
    ):

        embed = discord.Embed(
            title="👥 Roles",
            description=(
                "Choose which role function "
                "you want to configure."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=RolesMenu(self.config)
        )


class RolesMenu(discord.ui.View):

    def __init__(self, config):

        super().__init__(
            timeout=600
        )

        for label, setting, emoji in ROLE_OPTIONS:

            self.add_item(
                RoleFunctionButton(
                    config,
                    label,
                    setting,
                    emoji
                )
            )

        self.add_item(
            BackButton(config)
        )


class RoleFunctionButton(discord.ui.Button):

    def __init__(
        self,
        config,
        label,
        setting,
        emoji
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            label=label,
            emoji=emoji,
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        role_ids = self.config.get_roles(
            interaction.guild.id,
            self.setting
        )

        current = (
            "\n".join(
                f"<@&{role_id}>"
                for role_id in role_ids
            )
            if role_ids
            else "None"
        )

        embed = discord.Embed(
            title=f"👥 {self.label_name}",
            description=(
                f"**Current roles:**\n"
                f"{current}\n\n"
                "Select one or more roles."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=RoleSelectionView(
                self.config,
                self.label_name,
                self.setting
            )
        )


class RoleSelectionView(discord.ui.View):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        super().__init__(
            timeout=600
        )

        self.add_item(
            MultiRoleSelect(
                config,
                label,
                setting
            )
        )

        self.add_item(
            ManageRolesButton(
                config,
                label,
                setting
            )
        )

        self.add_item(
            ClearRolesButton(
                config,
                label,
                setting
            )
        )

        self.add_item(
            BackToRolesButton(config)
        )


class MultiRoleSelect(discord.ui.RoleSelect):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            placeholder="Select roles...",
            min_values=1,
            max_values=25
        )

    async def callback(
        self,
        interaction
    ):

        roles = self.values

        await self.config.add_roles(
            interaction.guild.id,
            interaction.user.id,
            self.setting,
            roles
        )

        embed = discord.Embed(
            title="✅ Roles Added",
            description=(
                "Added:\n\n"
                + "\n".join(
                    role.mention
                    for role in roles
                )
            ),
            color=discord.Color.green()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=RolesMenu(self.config)
        )


# =========================================================
# MANAGE ROLES
# =========================================================

class ManageRolesButton(discord.ui.Button):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            label="Manage Roles",
            emoji="🛠️",
            style=discord.ButtonStyle.primary
        )

    async def callback(
        self,
        interaction
    ):

        role_ids = self.config.get_roles(
            interaction.guild.id,
            self.setting
        )

        if not role_ids:

            await interaction.response.send_message(
                "❌ No roles are configured.",
                ephemeral=True
            )

            return

        embed = discord.Embed(
            title=f"🛠️ {self.label_name}",
            description=(
                "Select the role you want to remove."
            ),
            color=discord.Color.orange()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=RemoveRoleView(
                self.config,
                self.label_name,
                self.setting
            )
        )


class RemoveRoleView(discord.ui.View):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        super().__init__(
            timeout=600
        )

        self.add_item(
            RemoveRoleSelect(
                config,
                label,
                setting
            )
        )

        self.add_item(
            BackToRoleSelectionButton(
                config,
                label,
                setting
            )
        )


class RemoveRoleSelect(discord.ui.RoleSelect):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            placeholder="Select role to remove...",
            min_values=1,
            max_values=1
        )

    async def callback(
        self,
        interaction
    ):

        role = self.values[0]

        configured = self.config.get_roles(
            interaction.guild.id,
            self.setting
        )

        if role.id not in configured:

            await interaction.response.send_message(
                "❌ This role isn't configured.",
                ephemeral=True
            )

            return

        await self.config.remove_role(
            interaction.guild.id,
            interaction.user.id,
            self.setting,
            role.id
        )

        embed = discord.Embed(
            title="🗑️ Role Removed",
            description=(
                f"{role.mention} was removed from "
                f"**{self.label_name}**."
            ),
            color=discord.Color.red()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=RolesMenu(self.config)
        )


class ClearRolesButton(discord.ui.Button):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            label="Clear All",
            emoji="🗑️",
            style=discord.ButtonStyle.danger
        )

    async def callback(
        self,
        interaction
    ):

        await self.config.clear_roles(
            interaction.guild.id,
            interaction.user.id,
            self.setting
        )

        embed = discord.Embed(
            title="🗑️ Roles Cleared",
            description=(
                f"All roles were removed from "
                f"**{self.label_name}**."
            ),
            color=discord.Color.red()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=RolesMenu(self.config)
        )


# =========================================================
# CHANNELS
# =========================================================

class ChannelsButton(discord.ui.Button):

    def __init__(self, config, language=DEFAULT_LANGUAGE, row=0):

        self.config = config

        text = TRANSLATIONS.get(
            language,
            TRANSLATIONS[DEFAULT_LANGUAGE]
        )

        super().__init__(
            label=text["setup_channels"],
            emoji="📁",
            style=discord.ButtonStyle.primary,
            row=row
        )

    async def callback(
        self,
        interaction
    ):

        embed = discord.Embed(
            title="📁 Channels",
            description=(
                "Choose which channel function "
                "you want to configure."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=ChannelsMenu(self.config)
        )


class ChannelsMenu(discord.ui.View):

    def __init__(self, config):

        super().__init__(
            timeout=600
        )

        for label, setting, emoji in CHANNEL_OPTIONS:

            self.add_item(
                ChannelFunctionButton(
                    config,
                    label,
                    setting,
                    emoji
                )
            )

        self.add_item(
            BackButton(config)
        )


class ChannelFunctionButton(discord.ui.Button):

    def __init__(
        self,
        config,
        label,
        setting,
        emoji
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            label=label,
            emoji=emoji,
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        current = self.config.get_channel_value(
            interaction.guild.id,
            self.setting
        )

        current_text = (
            f"<#{current}>"
            if current
            else "None"
        )

        embed = discord.Embed(
            title=f"{self.emoji} {self.label_name}",
            description=(
                f"**Current:** {current_text}\n\n"
                "Select the channel below."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=ChannelSelectionView(
                self.config,
                self.label_name,
                self.setting
            )
        )


class ChannelSelectionView(discord.ui.View):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        super().__init__(
            timeout=600
        )

        self.add_item(
            ChannelPicker(
                config,
                label,
                setting
            )
        )

        self.add_item(
            RemoveChannelButton(
                config,
                label,
                setting
            )
        )

        self.add_item(
            BackToChannelsButton(config)
        )


class ChannelPicker(discord.ui.ChannelSelect):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            placeholder="Select a channel...",
            channel_types=[
                discord.ChannelType.text
            ],
            min_values=1,
            max_values=1
        )

    async def callback(
        self,
        interaction
    ):

        channel = self.values[0]

        await self.config.save_channel(
            interaction.guild.id,
            interaction.user.id,
            self.setting,
            channel.id
        )

        embed = discord.Embed(
            title="✅ Channel Saved",
            description=(
                f"**{self.label_name}** is now "
                f"{channel.mention}."
            ),
            color=discord.Color.green()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=ChannelsMenu(self.config)
        )


class RemoveChannelButton(discord.ui.Button):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            label="Remove",
            emoji="🗑️",
            style=discord.ButtonStyle.danger
        )

    async def callback(
        self,
        interaction
    ):

        current = self.config.get_channel_value(
            interaction.guild.id,
            self.setting
        )

        if not current:

            await interaction.response.send_message(
                "❌ No channel is configured.",
                ephemeral=True
            )

            return

        await self.config.remove_channel(
            interaction.guild.id,
            interaction.user.id,
            self.setting
        )

        embed = discord.Embed(
            title="🗑️ Channel Removed",
            description=(
                f"**{self.label_name}** has been "
                "removed."
            ),
            color=discord.Color.red()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=ChannelsMenu(self.config)
        )


# =========================================================
# CATEGORY CONFIGURATION
# =========================================================

class SimpleCategoryButton(discord.ui.Button):

    def __init__(
        self,
        config,
        label,
        emoji,
        style,
        category,
        row=None
    ):

        self.config = config
        self.category = category

        super().__init__(
            label=label,
            emoji=emoji,
            style=style,
            row=row
        )

    def _channel_value(self, guild, channel_id):
        if not channel_id:
            return "Not configured"
        channel = guild.get_channel(int(channel_id))
        return channel.mention if channel is not None else "Configured channel unavailable"

    def _role_value(self, guild, setting):
        role_ids = self.config.get_roles(guild.id, setting)
        if not role_ids:
            return "Not configured"
        roles = [guild.get_role(int(role_id)) for role_id in role_ids]
        mentions = [role.mention for role in roles if role is not None]
        return ", ".join(mentions) if mentions else "Configured role unavailable"

    async def callback(
        self,
        interaction
    ):
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "❌ This setup panel can only be used inside a server.",
                ephemeral=True
            )
            return

        # -------------------------------------------------
        # TICKETS
        # -------------------------------------------------

        if self.category == "games":
            guild = interaction.guild
            def cv(value):
                return f"<#{value}>" if value else "Not configured"
            embed = discord.Embed(title="🎮 Games", description=(
                "Choose which game channel to configure.\n\n"
                f"**All Games:** {cv(self.config.get_channel_value(guild.id, 'games_all_channel_id'))}\n"
                f"**Animal Streak:** {cv(self.config.get_channel_value(guild.id, 'games_animal_channel_id'))}\n"
                f"**Economy:** {cv(self.config.get_channel_value(guild.id, 'games_economy_channel_id'))}"
            ), color=discord.Color.blurple())
            await interaction.response.edit_message(embed=embed, view=GamesConfigView(self.config))
            return

        if self.category == "tickets":

            ticket_category = self.config.get_ticket_category(guild.id)
            transcript_channel = self.config.get_channel_value(
                guild.id, "transcript_log_channel_id"
            )

            embed = discord.Embed(
                title="🎫 Tickets",
                description=(
                    "Configure the ticket system.\n\n"
                    f"**Ticket Category:** {self._channel_value(guild, ticket_category)}\n"
                    f"**Transcript Channel:** {self._channel_value(guild, transcript_channel)}"
                ),
                color=discord.Color.blurple()
            )

            await interaction.response.edit_message(
                embed=embed,
                view=TicketConfigView(
                    self.config
                )
            )

            return

        # -------------------------------------------------
        # MODERATION
        # -------------------------------------------------

        if self.category == "moderation":

            moderation_log = self.config.get_channel_value(
                guild.id, "moderation_log_channel_id"
            )

            embed = discord.Embed(
                title="🛡️ Moderation",
                description=(
                    "Configure moderation settings.\n\n"
                    f"**Moderation Logs:** {self._channel_value(guild, moderation_log)}\n"
                    f"**Moderator Role:** {self._role_value(guild, 'moderator')}"
                ),
                color=discord.Color.blurple()
            )

            await interaction.response.edit_message(
                embed=embed,
                view=CategoryConfigView(
                    self.config,
                    [
                        (
                            "Moderation Logs",
                            "moderation_log_channel_id",
                            "🛡️"
                        ),
                    ],
                    [
                        (
                            "Moderator Role",
                            "moderator",
                            "🛡️"
                        ),
                    ]
                )
            )

            return

        # -------------------------------------------------
        # VERIFICATION
        # -------------------------------------------------

        if self.category == "verification":

            verification_channel = self.config.get_channel_value(
                guild.id, "verification_channel_id"
            )
            verified_logs = self.config.get_channel_value(
                guild.id, "verified_log_channel_id"
            )
            unverified_logs = self.config.get_channel_value(
                guild.id, "unverified_log_channel_id"
            )

            embed = discord.Embed(
                title="🔐 Verification",
                description=(
                    "Configure the verification system.\n\n"
                    f"**Verification Channel:** {self._channel_value(guild, verification_channel)}\n"
                    f"**Verified Logs:** {self._channel_value(guild, verified_logs)}\n"
                    f"**Unverified Logs:** {self._channel_value(guild, unverified_logs)}\n"
                    f"**Verified Role:** {self._role_value(guild, 'verified')}"
                ),
                color=discord.Color.blurple()
            )

            await interaction.response.edit_message(
                embed=embed,
                view=CategoryConfigView(
                    self.config,
                    [
                        (
                            "Verification Channel",
                            "verification_channel_id",
                            "🔐"
                        ),
                        (
                            "Verified Logs",
                            "verified_log_channel_id",
                            "✅"
                        ),
                        (
                            "Unverified Logs",
                            "unverified_log_channel_id",
                            "❌"
                        ),
                    ],
                    [
                        (
                            "Verified Role",
                            "verified",
                            "✅"
                        ),
                    ]
                )
            )

            return

        # -------------------------------------------------
        # JAIL
        # -------------------------------------------------

        if self.category == "jail":

            jail_logs = self.config.get_channel_value(
                guild.id, "jail_log_channel_id"
            )

            embed = discord.Embed(
                title="⛓️ Jail",
                description=(
                    "Configure the jail system.\n\n"
                    f"**Jail Logs:** {self._channel_value(guild, jail_logs)}\n"
                    f"**Jailed Role:** {self._role_value(guild, 'jailed')}"
                ),
                color=discord.Color.blurple()
            )

            await interaction.response.edit_message(
                embed=embed,
                view=CategoryConfigView(
                    self.config,
                    [
                        (
                            "Jail Logs",
                            "jail_log_channel_id",
                            "⛓️"
                        ),
                    ],
                    [
                        (
                            "Jailed Role",
                            "jailed",
                            "⛓️"
                        ),
                    ]
                )
            )

            return

        # -------------------------------------------------
        # STATS
        # -------------------------------------------------

        if self.category == "stats":

            embed = discord.Embed(
                title="📊 Stats",
                description=(
                    "The statistics module does not require manual configuration.\n\n"
                    "**Current status:** Automatically managed"
                ),
                color=discord.Color.blurple()
            )

            await interaction.response.edit_message(
                embed=embed,
                view=BackOnlyView(
                    self.config
                )
            )

            return

        # -------------------------------------------------
        # ANNOUNCEMENTS
        # -------------------------------------------------

        if self.category == "announcements":

            announcement_channel = self.config.get_channel_value(
                guild.id, "announcement_channel_id"
            )

            embed = discord.Embed(
                title="📢 Announcements",
                description=(
                    "Configure the channel used for announcements.\n\n"
                    f"**Announcements Channel:** {self._channel_value(guild, announcement_channel)}"
                ),
                color=discord.Color.blurple()
            )

            await interaction.response.edit_message(
                embed=embed,
                view=CategoryConfigView(
                    self.config,
                    [
                        (
                            "Announcements Channel",
                            "announcement_channel_id",
                            "📢"
                        ),
                    ],
                    []
                )
            )

            return


# =========================================================
# TICKET CONFIGURATION
# =========================================================

class TicketConfigView(discord.ui.View):

    def __init__(
        self,
        config
    ):

        super().__init__(
            timeout=600
        )

        self.add_item(
            TicketCategoryButton(
                config
            )
        )

        self.add_item(
            CategoryChannelButton(
                config,
                "Transcript Channel",
                "transcript_log_channel_id",
                "🧾"
            )
        )

        self.add_item(
            BackButton(config)
        )


class TicketCategoryButton(discord.ui.Button):

    def __init__(
        self,
        config
    ):

        self.config = config

        super().__init__(
            label="Ticket Category",
            emoji="📂",
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        category_id = self.config.get_ticket_category(
            interaction.guild.id
        )

        current = (
            f"<#{category_id}>"
            if category_id
            else "None"
        )

        embed = discord.Embed(
            title="📂 Ticket Category",
            description=(
                f"**Current:** {current}\n\n"
                "Select the category where new "
                "tickets should be created."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=TicketCategorySelectionView(
                self.config
            )
        )


class TicketCategorySelectionView(
    discord.ui.View
):

    def __init__(
        self,
        config
    ):

        super().__init__(
            timeout=600
        )

        self.add_item(
            CategoryPicker(
                config
            )
        )

        self.add_item(
            RemoveTicketCategoryButton(
                config
            )
        )

        self.add_item(
            BackToTicketConfigButton(
                config
            )
        )


class CategoryPicker(
    discord.ui.ChannelSelect
):

    def __init__(
        self,
        config
    ):

        self.config = config

        super().__init__(
            placeholder="Select ticket category...",
            channel_types=[
                discord.ChannelType.category
            ],
            min_values=1,
            max_values=1
        )

    async def callback(
        self,
        interaction
    ):

        category = self.values[0]

        await self.config.save_ticket_category(
            interaction.guild.id,
            interaction.user.id,
            category.id
        )

        embed = discord.Embed(
            title="✅ Ticket Category Saved",
            description=(
                f"Tickets will now be created in "
                f"**{category.name}**."
            ),
            color=discord.Color.green()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=TicketConfigView(
                self.config
            )
        )


class RemoveTicketCategoryButton(
    discord.ui.Button
):

    def __init__(
        self,
        config
    ):

        self.config = config

        super().__init__(
            label="Remove",
            emoji="🗑️",
            style=discord.ButtonStyle.danger
        )

    async def callback(
        self,
        interaction
    ):

        current = self.config.get_ticket_category(
            interaction.guild.id
        )

        if not current:

            await interaction.response.send_message(
                "❌ No ticket category is configured.",
                ephemeral=True
            )

            return

        await self.config.remove_ticket_category(
            interaction.guild.id,
            interaction.user.id
        )

        embed = discord.Embed(
            title="🗑️ Ticket Category Removed",
            description=(
                "The ticket category configuration "
                "has been removed."
            ),
            color=discord.Color.red()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=TicketConfigView(
                self.config
            )
        )


class BackToTicketConfigButton(
    discord.ui.Button
):

    def __init__(
        self,
        config
    ):

        self.config = config

        super().__init__(
            label="Back",
            emoji="↩️",
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        embed = discord.Embed(
            title="🎫 Tickets",
            description=(
                "Configure the ticket system."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=TicketConfigView(
                self.config
            )
        )


# =========================================================
# CATEGORY CONFIG VIEW
# =========================================================

class CategoryConfigView(
    discord.ui.View
):

    def __init__(
        self,
        config,
        channels,
        roles
    ):

        super().__init__(
            timeout=600
        )

        for label, setting, emoji in channels:

            self.add_item(
                CategoryChannelButton(
                    config,
                    label,
                    setting,
                    emoji
                )
            )

        for label, setting, emoji in roles:

            self.add_item(
                CategoryRoleButton(
                    config,
                    label,
                    setting,
                    emoji
                )
            )

        self.add_item(
            BackButton(config)
        )


# =========================================================
# CATEGORY CHANNEL
# =========================================================

class CategoryChannelButton(
    discord.ui.Button
):

    def __init__(
        self,
        config,
        label,
        setting,
        emoji
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            label=label,
            emoji=emoji,
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        current = self.config.get_channel_value(
            interaction.guild.id,
            self.setting
        )

        current_text = (
            f"<#{current}>"
            if current
            else "None"
        )

        embed = discord.Embed(
            title=f"{self.emoji} {self.label_name}",
            description=(
                f"**Current:** {current_text}\n\n"
                "Select the channel below."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=CategoryChannelSelectionView(
                self.config,
                self.label_name,
                self.setting
            )
        )


class CategoryChannelSelectionView(
    discord.ui.View
):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        super().__init__(
            timeout=600
        )

        self.add_item(
            ChannelPicker(
                config,
                label,
                setting
            )
        )

        self.add_item(
            RemoveChannelButton(
                config,
                label,
                setting
            )
        )

        self.add_item(
            BackButton(config)
        )


# =========================================================
# CATEGORY ROLE
# =========================================================

class CategoryRoleButton(
    discord.ui.Button
):

    def __init__(
        self,
        config,
        label,
        setting,
        emoji
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            label=label,
            emoji=emoji,
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        role_ids = self.config.get_roles(
            interaction.guild.id,
            self.setting
        )

        current = (
            "\n".join(
                f"<@&{role_id}>"
                for role_id in role_ids
            )
            if role_ids
            else "None"
        )

        embed = discord.Embed(
            title=f"{self.emoji} {self.label_name}",
            description=(
                f"**Current:**\n{current}\n\n"
                "Select a role below."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=CategoryRoleSelectionView(
                self.config,
                self.label_name,
                self.setting
            )
        )


class CategoryRoleSelectionView(
    discord.ui.View
):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        super().__init__(
            timeout=600
        )

        self.add_item(
            MultiRoleSelect(
                config,
                label,
                setting
            )
        )

        self.add_item(
            ClearRolesButton(
                config,
                label,
                setting
            )
        )

        self.add_item(
            BackButton(config)
        )


# =========================================================
# BACK BUTTONS
# =========================================================

class BackButton(
    discord.ui.Button
):

    def __init__(
        self,
        config
    ):

        self.config = config

        super().__init__(
            label="Back",
            emoji="↩️",
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        embed = discord.Embed(
            title="⚙️ Misuki Bot Setup",
            description=(
                "Configure Misuki for this server.\n\n"
                "Choose a category below."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=MainSetupView(
                self.config,
                interaction.user.id
            )
        )


class BackToRolesButton(
    discord.ui.Button
):

    def __init__(
        self,
        config
    ):

        self.config = config

        super().__init__(
            label="Back",
            emoji="↩️",
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        embed = discord.Embed(
            title="👥 Roles",
            description=(
                "Choose which role function "
                "you want to configure."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=RolesMenu(
                self.config
            )
        )


class BackToRoleSelectionButton(
    discord.ui.Button
):

    def __init__(
        self,
        config,
        label,
        setting
    ):

        self.config = config
        self.label_name = label
        self.setting = setting

        super().__init__(
            label="Back",
            emoji="↩️",
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        role_ids = self.config.get_roles(
            interaction.guild.id,
            self.setting
        )

        current = (
            "\n".join(
                f"<@&{role_id}>"
                for role_id in role_ids
            )
            if role_ids
            else "None"
        )

        embed = discord.Embed(
            title=f"👥 {self.label_name}",
            description=(
                f"**Current roles:**\n"
                f"{current}\n\n"
                "Select one or more roles."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=RoleSelectionView(
                self.config,
                self.label_name,
                self.setting
            )
        )


class BackToChannelsButton(
    discord.ui.Button
):

    def __init__(
        self,
        config
    ):

        self.config = config

        super().__init__(
            label="Back",
            emoji="↩️",
            style=discord.ButtonStyle.secondary
        )

    async def callback(
        self,
        interaction
    ):

        embed = discord.Embed(
            title="📁 Channels",
            description=(
                "Choose which channel function "
                "you want to configure."
            ),
            color=discord.Color.blurple()
        )

        await interaction.response.edit_message(
            embed=embed,
            view=ChannelsMenu(
                self.config
            )
        )


class BackOnlyView(
    discord.ui.View
):

    def __init__(
        self,
        config
    ):

        super().__init__(
            timeout=600
        )

        self.add_item(
            BackButton(config)
        )


# =========================================================
# LOAD COG
# =========================================================

async def setup(
    bot
):

    await bot.add_cog(
        Config(bot)
    )

class GamesConfigView(discord.ui.View):
    def __init__(self, config):
        super().__init__(timeout=600)
        self.add_item(GameChannelButton(config, "All Games", "games_all_channel_id", "🎮"))
        self.add_item(GameChannelButton(config, "Animal Streak", "games_animal_channel_id", "🐾"))
        self.add_item(GameChannelButton(config, "Economy", "games_economy_channel_id", "💰"))
        self.add_item(BackButton(config))

class GameChannelButton(discord.ui.Button):
    def __init__(self, config, label, setting, emoji):
        self.config = config
        self.setting = setting
        self.label_name = label
        super().__init__(label=label, emoji=emoji, style=discord.ButtonStyle.secondary)
    async def callback(self, interaction):
        current = self.config.get_channel_value(interaction.guild.id, self.setting)
        current_text = f"<#{current}>" if current else "Not configured"
        embed = discord.Embed(title=f"{self.emoji} {self.label_name}", description=f"**Current:** {current_text}\n\nSelect the channel to use for this game.", color=discord.Color.blurple())
        await interaction.response.edit_message(embed=embed, view=GameChannelSelectionView(self.config, self.label_name, self.setting))

class GameChannelSelectionView(discord.ui.View):
    def __init__(self, config, label, setting):
        super().__init__(timeout=600)
        self.add_item(GameChannelPicker(config, label, setting))
        self.add_item(RemoveChannelButton(config, label, setting))
        self.add_item(BackToGamesButton(config))

class GameChannelPicker(discord.ui.ChannelSelect):
    def __init__(self, config, label, setting):
        self.config = config
        self.label_name = label
        self.setting = setting
        super().__init__(placeholder="Select a channel...", channel_types=[discord.ChannelType.text], min_values=1, max_values=1)
    async def callback(self, interaction):
        channel = self.values[0]
        await self.config.save_channel(interaction.guild.id, interaction.user.id, self.setting, channel.id)
        embed = discord.Embed(title="✅ Game Channel Saved", description=f"**{self.label_name}** is now {channel.mention}.", color=discord.Color.green())
        await interaction.response.edit_message(embed=embed, view=GamesConfigView(self.config))

class BackToGamesButton(discord.ui.Button):
    def __init__(self, config):
        self.config = config
        super().__init__(label="Back", emoji="◀️", style=discord.ButtonStyle.secondary)
    async def callback(self, interaction):
        guild = interaction.guild
        def cv(value):
            return f"<#{value}>" if value else "Not configured"
        embed = discord.Embed(title="🎮 Games", description=("Choose which game channel to configure.\n\n" f"**All Games:** {cv(self.config.get_channel_value(guild.id, 'games_all_channel_id'))}\n" f"**Animal Streak:** {cv(self.config.get_channel_value(guild.id, 'games_animal_channel_id'))}\n" f"**Economy:** {cv(self.config.get_channel_value(guild.id, 'games_economy_channel_id'))}"), color=discord.Color.blurple())
        await interaction.response.edit_message(embed=embed, view=GamesConfigView(self.config))
