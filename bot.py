# =========================================================
# MISUKI BOT
# Main Bot File
# =========================================================

import os
import requests
import asyncio
import json
import time
import uuid
import math

import discord
from discord.ext import commands
from dotenv import load_dotenv

from cogs.utility import get_server_translation, get_bot_permissions_for_interaction
from database_manager import get_connection as _failover_get_connection


load_dotenv(override=False)

DATABASE_URL = os.getenv("DATABASE_URL")
VERSION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "misuki_version.json")

def get_misuki_version():
    try:
        with open(VERSION_FILE, "r", encoding="utf-8") as file:
            state = json.load(file)
        version = str(state.get("bot_version") or "").strip()
        if version:
            return version
    except Exception:
        pass
    return "1.0.0"

MISUKI_VERSION = get_misuki_version()
try:
    OWNER_ID = int(os.getenv("OWNER_ID", "1146083816503529545"))
except (TypeError, ValueError):
    OWNER_ID = 1146083816503529545
BOT_START_TIME = time.time()
# True only while the Discord Gateway connection is actually ready.
# The website heartbeat is a process heartbeat; it must never claim the
# Discord bot is Online while the Gateway is disconnected/reconnecting.
GATEWAY_CONNECTED = False
GATEWAY_HAS_BEEN_READY = False
GATEWAY_LAST_READY = 0.0
BOT_INSTANCE_ID = uuid.uuid4().hex

RUNTIME_STATUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "bot_runtime_status.json")


def write_runtime_status(status):
    try:
        os.makedirs(os.path.dirname(RUNTIME_STATUS_FILE), exist_ok=True)
        now = time.time()
        guild_ids = (
            [str(guild.id) for guild in bot.guilds]
            if "bot" in globals()
            else []
        )
        payload = {
            "status": str(status),
            "last_seen": now,
            "version": MISUKI_VERSION,
            "gateway_connected": bool(GATEWAY_CONNECTED),
            "ready": bool(bot.is_ready()) if "bot" in globals() else False,
            "guild_count": len(guild_ids),
            "guild_ids": guild_ids,
            "latency": (
                round(bot.latency * 1000)
                if "bot" in globals()
                and bot.is_ready()
                and math.isfinite(float(bot.latency))
                else None
            ),
        }
        temporary_file = RUNTIME_STATUS_FILE + ".tmp"
        with open(temporary_file, "w", encoding="utf-8") as file:
            json.dump(payload, file)
        os.replace(temporary_file, RUNTIME_STATUS_FILE)
    except Exception as error:
        print(f"⚠️ Could not write bot runtime status: {error}")


write_runtime_status("Offline")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)


PREMIUM_COMMANDS = {
    "ticket", "verify", "warn", "warnings", "unwarn", "clearwarnings",
    "clear", "timeout", "untimeout", "kick", "ban", "unban", "softban",
    "jail", "unjail", "jailinfo", "announce", "trigger", "impersonate"
}


async def global_license_check(interaction: discord.Interaction):
    """Apply maintenance restrictions before normal command/license checks."""
    command = getattr(interaction, "command", None)
    command_name = getattr(command, "qualified_name", None) or getattr(command, "name", None)
    if command_name:
        command_name = str(command_name).split()[-1].lower()
    else:
        command_name = ""

    maintenance = bot.get_cog("Maintenance")
    if maintenance is not None and maintenance.is_active():
        scope = maintenance.scope
        if scope in {"bot", "both"} and not maintenance.is_command_allowed(command_name):
            await interaction.response.send_message(
                get_server_translation(
                    interaction.guild,
                    "maintenance"
                ),
                ephemeral=True
            )
            return False

    # Bot permissions are checked independently from the user's permissions.
    # This prevents commands from appearing to work when Discord has denied
    # Misuki the permissions required to perform the action.
    if interaction.guild is not None:
        missing_permissions = get_bot_permissions_for_interaction(
            interaction,
            command_name
        )
        if missing_permissions:
            await interaction.response.send_message(
                get_server_translation(
                    interaction.guild,
                    "bot_missing_permissions",
                    permissions=", ".join(missing_permissions)
                ),
                ephemeral=True
            )
            return False

    # The bot owner is never blocked by license or server permission gates.
    # Maintenance is intentionally different: even the owner uses only
    # essential commands while maintenance is active.
    if OWNER_ID and interaction.user.id == OWNER_ID:
        return True

    if interaction.guild is None:
        return True

    if command_name not in PREMIUM_COMMANDS:
        return True

    license_manager = bot.get_cog("LicenseManager")
    if license_manager is None:
        await interaction.response.send_message(
            get_server_translation(
                interaction.guild,
                "premium_unavailable"
            ),
            ephemeral=True
        )
        return False

    try:
        active = await license_manager.has_active_license(interaction.guild.id)
    except Exception as error:
        print(f"⚠️ Could not verify license for /{command_name}: {error}")
        await interaction.response.send_message(
            get_server_translation(
                interaction.guild,
                "license_verify_error"
            ),
            ephemeral=True
        )
        return False

    if active:
        return True

    await interaction.response.send_message(
        get_server_translation(
            interaction.guild,
            "license_required"
        ),
        ephemeral=True
    )
    return False


bot.tree.interaction_check = global_license_check


def count_commands(commands_list):
    total = 0
    for command in commands_list:
        if isinstance(command, discord.app_commands.Group):
            total += count_commands(command.commands)
        else:
            total += 1
    return total


def is_human_member(member):
    """Discord's authoritative bot flag: human accounts only."""
    return not bool(getattr(member, "bot", False))


BOT_INSTALLERS = {}
BOT_GUILD_HUMAN_COUNTS = {}
AUDIT_LOG_WARNED_GUILDS = set()


async def refresh_bot_installers():
    """Find who actually added Misuki when the bot can read the audit log."""
    if not bot.user:
        return

    for guild in bot.guilds:
        guild_key = str(guild.id)

        # Reading the audit log requires the View Audit Log permission.
        # A server without that permission must not generate an error every
        # statistics cycle. The installer simply remains unknown.
        me = guild.me
        if me is not None and not me.guild_permissions.view_audit_log:
            if guild_key not in AUDIT_LOG_WARNED_GUILDS:
                print(
                    f"ℹ️ Cannot determine installer for {guild.name} "
                    f"({guild.id}): Missing View Audit Log permission."
                )
                AUDIT_LOG_WARNED_GUILDS.add(guild_key)
            continue

        try:
            async for entry in guild.audit_logs(
                limit=50,
                action=discord.AuditLogAction.bot_add
            ):
                target = getattr(entry, "target", None)
                target_id = getattr(target, "id", None)
                if target_id == bot.user.id:
                    actor = getattr(entry, "user", None)
                    actor_id = getattr(actor, "id", None)
                    if actor_id:
                        BOT_INSTALLERS[guild_key] = str(actor_id)
                    break
        except discord.Forbidden:
            if guild_key not in AUDIT_LOG_WARNED_GUILDS:
                print(
                    f"ℹ️ Cannot determine installer for {guild.name} "
                    f"({guild.id}): Discord denied Audit Log access."
                )
                AUDIT_LOG_WARNED_GUILDS.add(guild_key)
        except discord.HTTPException as error:
            if guild_key not in AUDIT_LOG_WARNED_GUILDS:
                print(
                    f"⚠️ Could not read installer audit log for "
                    f"{guild.name} ({guild.id}): {error}"
                )
                AUDIT_LOG_WARNED_GUILDS.add(guild_key)


BOT_ADMIN_USERS = []

async def populate_member_cache():
    """Populate Discord member caches so statistics can use real member data."""
    for guild in bot.guilds:
        try:
            await guild.chunk(cache=True)
        except Exception as error:
            print(
                f"⚠️ Could not populate members for {guild.name} "
                f"({guild.id}): {error}"
            )


async def count_statistics_users():
    """Count unique human Discord users from the bot's populated member cache."""
    global BOT_ADMIN_USERS

    BOT_GUILD_HUMAN_COUNTS.clear()

    users_by_id = {}

    for guild in bot.guilds:
        guild_humans = set()

        for member in guild.members:
            member_id = getattr(member, "id", None)

            if member_id is None:
                continue

            if not is_human_member(member):
                continue

            member_id = str(member_id)
            guild_humans.add(member_id)

            username = str(
                getattr(member, "name", "")
                or ""
            )

            display_name = str(
                getattr(member, "display_name", "")
                or username
                or "Discord User"
            )

            avatar_url = None

            try:
                avatar = getattr(member, "display_avatar", None)
                if avatar:
                    avatar_url = str(avatar.url)
            except Exception:
                avatar_url = None

            user = users_by_id.get(member_id)

            if user is None:
                user = {
                    "id": member_id,
                    "name": display_name,
                    "username": username,
                    "avatar": avatar_url,
                    "servers_count": 0,
                    "created_at": None,
                    "added_bot": False
                }
                users_by_id[member_id] = user

            user["servers_count"] += 1

            if avatar_url:
                user["avatar"] = avatar_url

            if display_name:
                user["name"] = display_name

            if username:
                user["username"] = username

        BOT_GUILD_HUMAN_COUNTS[str(guild.id)] = len(guild_humans)

    installer_ids = {
        str(value)
        for value in BOT_INSTALLERS.values()
        if value
    }

    for user in users_by_id.values():
        try:
            discord_id = int(user["id"])
            timestamp = (
                (discord_id >> 22) + 1420070400000
            ) / 1000

            user["created_at"] = time.strftime(
                "%d/%m/%Y",
                time.gmtime(timestamp)
            )
        except Exception:
            user["created_at"] = None

        user["added_bot"] = user["id"] in installer_ids

    BOT_ADMIN_USERS = sorted(
        users_by_id.values(),
        key=lambda user: (
            str(user.get("name") or "").lower(),
            str(user.get("id") or "")
        )
    )

    print(f"   Unique human users: {len(BOT_ADMIN_USERS)}")

    return len(BOT_ADMIN_USERS)

def count_verified_users():
    """
    Count unique human users who are verified either by the database record
    or by currently having the configured Verified Role in any guild.

    The role is authoritative for recovery: if a user has the Verified Role
    but a verification database record is missing/corrupted, the user is
    still included in the statistics. A user is counted only once globally.
    """
    connection = None
    verified_user_ids = set()

    try:
        connection = get_database_connection()
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT DISTINCT user_id
                FROM verification_requests
                WHERE status = 'verified'
            """)
            for row in cursor.fetchall():
                if row and row[0] is not None:
                    verified_user_ids.add(str(row[0]))
    except Exception as error:
        print(f"⚠️ Could not read verification database statistics: {error}")
    finally:
        if connection:
            connection.close()

    verification_cog = bot.get_cog("Verification")

    if verification_cog is not None:
        for guild in bot.guilds:
            try:
                role = verification_cog.get_verified_role(guild)

                if role is None:
                    continue

                for member in role.members:
                    if is_human_member(member):
                        verified_user_ids.add(str(member.id))

            except Exception as error:
                print(
                    f"⚠️ Could not read Verified Role statistics for "
                    f"{guild.name} ({guild.id}): {error}"
                )

    return len(verified_user_ids)


def get_uptime():
    elapsed = max(0, int(time.time() - BOT_START_TIME))
    days, remainder = divmod(elapsed, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if not parts:
        parts.append(f"{seconds}s")
    return " ".join(parts)


def get_database_connection():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL não está configurado.")
    return _failover_get_connection(application_name="misuki-bot")


def initialize_statistics_database():
    connection = None
    try:
        connection = get_database_connection()
        with connection.cursor() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS bot_statistics (
                    id INTEGER PRIMARY KEY,
                    servers INTEGER NOT NULL DEFAULT 0,
                    users INTEGER NOT NULL DEFAULT 0,
                    channels INTEGER NOT NULL DEFAULT 0,
                    latency INTEGER NOT NULL DEFAULT 0,
                    commands INTEGER NOT NULL DEFAULT 0,
                    tickets BIGINT NOT NULL DEFAULT 0,
                    moderation_actions BIGINT NOT NULL DEFAULT 0,
                    announcements BIGINT NOT NULL DEFAULT 0,
                    verifications INTEGER NOT NULL DEFAULT 0,
                    bot_status TEXT NOT NULL DEFAULT 'Offline',
                    uptime TEXT NOT NULL DEFAULT '0s',
                    version TEXT NOT NULL DEFAULT '',
                    last_seen DOUBLE PRECISION,
                    admin_servers JSONB NOT NULL DEFAULT '[]'::jsonb,
                    admin_users JSONB NOT NULL DEFAULT '[]'::jsonb,
                    runtime_id TEXT,
                    updated_at DOUBLE PRECISION NOT NULL
                )
            """)
            migrations = [
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS verifications INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS tickets BIGINT NOT NULL DEFAULT 0",
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS moderation_actions BIGINT NOT NULL DEFAULT 0",
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS announcements BIGINT NOT NULL DEFAULT 0",
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS admin_servers JSONB NOT NULL DEFAULT '[]'::jsonb",
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS admin_users JSONB NOT NULL DEFAULT '[]'::jsonb",
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS last_seen DOUBLE PRECISION",
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS updated_at DOUBLE PRECISION NOT NULL DEFAULT 0",
                "ALTER TABLE bot_statistics ADD COLUMN IF NOT EXISTS runtime_id TEXT",
            ]
            for migration in migrations:
                cursor.execute(migration)

            # Legacy fallback copies may have lost the unique arbiter on id.
            # Repair duplicate rows and recreate the unique index before
            # using INSERT ... ON CONFLICT (id).
            cursor.execute("""
                DELETE FROM bot_statistics a
                USING bot_statistics b
                WHERE a.id = b.id AND a.ctid < b.ctid
            """)
            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS bot_statistics_id_unique
                ON bot_statistics (id)
            """)
            cursor.execute("""
                INSERT INTO bot_statistics (
                    id, servers, users, channels, latency, commands, tickets,
                    moderation_actions, announcements, verifications, bot_status,
                    uptime, version, last_seen, admin_servers, admin_users, runtime_id, updated_at
                ) VALUES (
                    1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 'Offline', '0s', %s,
                    NULL, '[]'::jsonb, '[]'::jsonb, NULL, %s
                ) ON CONFLICT (id) DO NOTHING
            """, (MISUKI_VERSION, time.time()))
        # Claim the shared statistics row for this bot process.
        # This prevents an old Render instance from marking a newer
        # bot instance Offline during zero-downtime deploys.
        cursor = connection.cursor()
        try:
            now = time.time()
            cursor.execute("""
                UPDATE bot_statistics
                SET bot_status = 'Offline',
                    last_seen = NULL,
                    runtime_id = %s,
                    version = %s,
                    updated_at = %s
                WHERE id = 1
                  AND (
                      runtime_id = %s
                      OR last_seen IS NULL
                      OR %s - last_seen > 20
                  )
            """, (
                BOT_INSTANCE_ID,
                MISUKI_VERSION,
                now,
                BOT_INSTANCE_ID,
                now,
            ))
            connection.commit()
        finally:
            cursor.close()
        print("🗄️ Statistics database initialized.")
    except Exception as error:
        if connection:
            connection.rollback()
        print(f"❌ Error initializing statistics database: {error}")
        raise
    finally:
        if connection:
            connection.close()


def get_detected_servers():
    servers = []
    for guild in bot.guilds:
        icon = None
        try:
            if guild.icon:
                icon = str(guild.icon.url)
        except Exception:
            icon = None
        installer_id = BOT_INSTALLERS.get(str(guild.id))
        servers.append({
            "name": guild.name,
            "id": str(guild.id),
            "icon": icon,
            # Kept for compatibility with the existing dashboard backend.
            # This is the actual installer, never the current guild owner.
            "owner_id": installer_id,
            "installer_id": installer_id,
            "server_owner_id": str(guild.owner_id) if guild.owner_id else None,
            "members": BOT_GUILD_HUMAN_COUNTS.get(
                str(guild.id),
                sum(1 for member in guild.members if is_human_member(member))
            )
        })
    return servers


def print_detected_servers():
    detected_servers = get_detected_servers()
    print("🔎 Discord guilds detected:")
    if not detected_servers:
        print("   ⚠️ No guilds detected.")
        return
    for server in detected_servers:
        print(
            f"   • {server['name']} ({server['id']}) "
            f"— {server['members']} members"
        )


async def update_stats_snapshot(raise_on_error=False):
    connection = None
    try:
        await refresh_bot_installers()
        users_count = await count_statistics_users()
        detected_servers = get_detected_servers()
        servers_count = len(detected_servers)
        commands_count = count_commands(bot.tree.get_commands())
        verifications_count = count_verified_users()
        last_seen = time.time()
        latency = round(bot.latency * 1000)
        bot_status = "Online" if bot.is_ready() else "Offline"
        uptime = get_uptime()
        version = MISUKI_VERSION
        channels_count = sum(len(guild.channels) for guild in bot.guilds)
        connection = get_database_connection()
        with connection.cursor() as cursor:
            # IMPORTANT: activity counters are maintained by their cogs.
            # Do not overwrite tickets/moderation/announcements here.
            cursor.execute("""
                UPDATE bot_statistics
                SET
                    servers = %s,
                    users = %s,
                    channels = %s,
                    latency = %s,
                    commands = %s,
                    verifications = %s,
                    bot_status = %s,
                    uptime = %s,
                    version = %s,
                    last_seen = %s,
                    admin_servers = %s::jsonb,
                    admin_users = %s::jsonb,
                    runtime_id = %s,
                    updated_at = %s
                WHERE id = 1
                  AND runtime_id = %s
            """, (
                servers_count, users_count, channels_count, latency,
                commands_count, verifications_count, bot_status, uptime,
                version, last_seen, json.dumps(detected_servers, ensure_ascii=False),
                json.dumps(BOT_ADMIN_USERS, ensure_ascii=False), BOT_INSTANCE_ID,
                last_seen, BOT_INSTANCE_ID
            ))
        connection.commit()
        print("📊 Bot statistics updated:")
        print(f"   Servers: {servers_count}")
        print(f"   Users: {users_count}")
        print(f"   Verifications: {verifications_count}")
        print(f"   Channels: {channels_count}")
        print(f"   Commands: {commands_count}")
        print(f"   Latency: {latency}ms")
        print(f"   Uptime: {uptime}")
        print(f"   Status: {bot_status}")
        print(f"   Heartbeat: {last_seen}")
        print_detected_servers()
    except Exception as error:
        print(f"❌ Error updating bot statistics: {error}")
        if raise_on_error:
            raise
    finally:
        if connection:
            connection.close()


async def statistics_loop():
    await bot.wait_until_ready()
    interval = 600
    retry_delay = 600
    while not bot.is_closed():
        try:
            await update_stats_snapshot(raise_on_error=True)
            retry_delay = 600
        except asyncio.CancelledError:
            raise
        except Exception as error:
            # Neon quota/outage: do not hammer PostgreSQL. Back off up to
            # 15 minutes and automatically return to the normal interval
            # after a successful database update.
            print(f"⚠️ Statistics worker paused while PostgreSQL is unavailable: {error}")
            retry_delay = min(max(retry_delay * 2, interval), 900)
        await asyncio.sleep(retry_delay)



async def _send_command_error_message(
    interaction,
    message
):
    try:
        if interaction.response.is_done():
            await interaction.followup.send(
                message,
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                message,
                ephemeral=True
            )
    except Exception as error:
        print(
            f"⚠️ Could not send command error response: {error}"
        )


@bot.tree.error
async def on_app_command_error(
    interaction,
    error
):
    """
    Show a short, private warning when a slash command reaches the bot
    but cannot be completed. A completely offline bot cannot receive an
    interaction, so that case is represented by the website status instead.
    """
    original_error = getattr(
        error,
        "original",
        error
    )

    if isinstance(
        original_error,
        discord.app_commands.CommandNotFound
    ):
        return

    if isinstance(
        original_error,
        discord.app_commands.CheckFailure
    ):
        if not interaction.response.is_done():
            await _send_command_error_message(
                interaction,
                get_server_translation(
                    interaction.guild,
                    "command_check_failure"
                )
            )
        return

    print(
        f"❌ Application command error "
        f"({getattr(interaction.command, 'qualified_name', 'unknown')}): "
        f"{original_error}"
    )
    if getattr(interaction.command, "qualified_name", "") == "themes set":
        try:
            print(f"🔎 THEMES DEBUG interaction_data={json.dumps(getattr(interaction, 'data', {}), default=str)}")
            cmd = getattr(interaction, "command", None)
            if cmd is not None:
                print(f"🔎 THEMES DEBUG command_id={getattr(cmd, 'id', None)}")
                print(f"🔎 THEMES DEBUG params={json.dumps({name: {'display_name': getattr(param, 'display_name', None), 'type': str(getattr(param, 'type', None)), 'required': getattr(param, 'required', None), 'annotation': str(getattr(param, 'annotation', None))} for name, param in getattr(cmd, '_params', {}).items()}, default=str)}")
                print(f"🔎 THEMES DEBUG command_to_dict={json.dumps(cmd.to_dict(bot.tree), default=str)}")
        except Exception as debug_error:
            print(f"⚠️ THEMES DEBUG failed: {debug_error}")


    await _send_command_error_message(
        interaction,
        get_server_translation(
            interaction.guild,
            "command_error"
        )
    )


statistics_task = None
heartbeat_task = None
website_heartbeat_task = None
gateway_watchdog_task = None
COMMANDS_SYNCED_THIS_PROCESS = False
THEMES_REPAIR_DONE_THIS_PROCESS = False


async def gateway_watchdog_loop():
    """Restart Render if a previously-ready Discord Gateway stays disconnected too long."""
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            if GATEWAY_HAS_BEEN_READY and not GATEWAY_CONNECTED:
                disconnected_for = time.time() - GATEWAY_LAST_READY
                if disconnected_for >= 180:
                    print(f"🚨 Discord Gateway disconnected for {int(disconnected_for)}s; restarting process.", flush=True)
                    os._exit(1)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"⚠️ Gateway watchdog failed: {error}", flush=True)
        await asyncio.sleep(30)


async def website_heartbeat_loop():
    """Publish Discord Gateway availability to the website without PostgreSQL."""
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            status = "Online" if GATEWAY_CONNECTED and bot.is_ready() else "Offline"
            write_runtime_status(status)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"⚠️ Website bot heartbeat failed: {error}")
        await asyncio.sleep(10)


async def heartbeat_loop():
    """Keep the Discord bot heartbeat independent from PostgreSQL."""
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            # This heartbeat is deliberately runtime-file based. The website
            # uses it to determine whether the Discord Gateway is alive, so a
            # PostgreSQL outage must never stop or delay the bot heartbeat.
            status = "Online" if GATEWAY_CONNECTED and bot.is_ready() else "Offline"
            write_runtime_status(status)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"⚠️ Bot heartbeat failed: {error}")
        await asyncio.sleep(10)


async def sync_owner_license_command_permissions():
    """Kept as a compatibility hook; owner checks are enforced in the commands."""
    # discord.py's CommandTree has no set_permissions() API. The license
    # commands already validate OWNER_ID inside their callbacks, so attempting
    # to edit command permissions here only creates runtime warnings.
    return


@bot.event
async def on_disconnect():
    """Record the Gateway disconnect without invalidating the live heartbeat."""
    global GATEWAY_CONNECTED
    GATEWAY_CONNECTED = False
    write_runtime_status("Offline")

    # Do not overwrite PostgreSQL here. discord.py can disconnect briefly
    # while automatically reconnecting; the heartbeat loop will continue to
    # publish the real ready state. The website only declares the bot Offline
    # when the shared heartbeat becomes stale.
    print("⚠️ Discord Gateway disconnected; waiting for automatic reconnect.")


@bot.event
async def on_resumed():
    """Mark the bot online again after the Discord Gateway resumes."""
    global GATEWAY_CONNECTED, GATEWAY_HAS_BEEN_READY, GATEWAY_LAST_READY
    GATEWAY_CONNECTED = True
    GATEWAY_HAS_BEEN_READY = True
    GATEWAY_LAST_READY = time.time()
    write_runtime_status("Online")

    connection = None
    try:
        heartbeat = time.time()
        connection = get_database_connection()
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE bot_statistics
                SET bot_status = 'Online',
                    latency = %s,
                    uptime = %s,
                    version = %s,
                    last_seen = %s,
                    updated_at = %s
                WHERE id = 1
                  AND runtime_id = %s
            """, (
                round(bot.latency * 1000),
                get_uptime(),
                MISUKI_VERSION,
                heartbeat,
                heartbeat,
                BOT_INSTANCE_ID,
            ))
        connection.commit()
    except Exception as error:
        print(f"⚠️ Could not publish resumed Gateway state: {error}")
    finally:
        if connection:
            connection.close()


@bot.event
async def on_guild_join(guild):
    print("➕ Bot joined a new server:")
    print(f"   Name: {guild.name}")
    print(f"   ID: {guild.id}")
    print(f"   Members: {sum(1 for member in guild.members if is_human_member(member))}")
    await asyncio.sleep(2)
    await refresh_bot_installers()
    await update_stats_snapshot()


@bot.event
async def on_guild_remove(guild):
    BOT_INSTALLERS.pop(str(guild.id), None)
    print("➖ Bot left a server:")
    print(f"   Name: {guild.name}")
    print(f"   ID: {guild.id}")
    await update_stats_snapshot()


@bot.event
async def on_ready():
    global statistics_task, heartbeat_task, website_heartbeat_task, gateway_watchdog_task, GATEWAY_CONNECTED, GATEWAY_HAS_BEEN_READY, GATEWAY_LAST_READY
    GATEWAY_CONNECTED = True
    GATEWAY_HAS_BEEN_READY = True
    GATEWAY_LAST_READY = time.time()
    write_runtime_status("Online")
    await bot.change_presence(status=discord.Status.online, activity=discord.Game(name="Misuki Server"))
    print(f"🤖 Bot connected as {bot.user}")
    print(f"🟢 Bot status: {bot.status}")
    print(f"🏠 Discord guild count: {len(bot.guilds)}")

    # Publish the website heartbeat immediately after the Discord Gateway
    # becomes ready. Do not wait for member-cache population, installer
    # lookups, command sync, or other startup work: any of those operations
    # may take time or fail independently of the live Gateway connection.
    if website_heartbeat_task is None or website_heartbeat_task.done():
        website_heartbeat_task = asyncio.create_task(website_heartbeat_loop())

    if heartbeat_task is None or heartbeat_task.done():
        heartbeat_task = asyncio.create_task(heartbeat_loop())

    if gateway_watchdog_task is None or gateway_watchdog_task.done():
        gateway_watchdog_task = asyncio.create_task(gateway_watchdog_loop())

    # One-time targeted repair for the existing /themes command resource.
    # This uses Discord's PUT update endpoint on the existing command ID, so it
    # does not create a new application command and does not consume the daily
    # command-create budget. Remove the env var after the repair is confirmed.
    repair_themes_id = (os.getenv("MISUKI_REPAIR_THEMES_COMMAND_ID") or "").strip()
    global THEMES_REPAIR_DONE_THIS_PROCESS
    if repair_themes_id and bot.user and not THEMES_REPAIR_DONE_THIS_PROCESS:
        try:
            themes_group = bot.tree.get_command("themes")
            if themes_group is None:
                raise RuntimeError("themes group is not loaded in the local command tree")
            payload = themes_group.to_dict(bot.tree)
            application_id = str(bot.user.id)
            guild_id = (os.getenv("MISUKI_COMMAND_SYNC_GUILD_ID") or "").strip()
            if not guild_id:
                raise RuntimeError("MISUKI_COMMAND_SYNC_GUILD_ID is required for targeted repair")
            url = f"https://discord.com/api/v10/applications/{application_id}/guilds/{guild_id}/commands/{repair_themes_id}"
            response = requests.patch(
                url,
                headers={"Authorization": f"Bot {os.getenv('DISCORD_BOT_TOKEN')}", "Content-Type": "application/json"},
                json=payload,
                timeout=10,
            )
            if response.status_code not in (200, 201):
                raise RuntimeError(f"Discord targeted command update failed: HTTP {response.status_code} {response.text[:500]}")
            THEMES_REPAIR_DONE_THIS_PROCESS = True
            print(f"✅ Targeted /themes command update completed for existing command {repair_themes_id}. No command was recreated.")
        except Exception as repair_error:
            print(f"❌ Targeted /themes command repair failed: {repair_error}")

    # Synchronise application commands only once per process.
    # on_ready can fire again after Gateway reconnects; syncing on every
    # ready event can generate unnecessary Discord API traffic and contribute
    # to global rate limits. Reconnects do not need a command re-sync.
    global COMMANDS_SYNCED_THIS_PROCESS
    if not COMMANDS_SYNCED_THIS_PROCESS:
        try:
            force_command_refresh = os.getenv("MISUKI_FORCE_COMMAND_REFRESH", "").strip().lower() in {"1", "true", "yes", "on"}
            sync_guild_id = (os.getenv("MISUKI_COMMAND_SYNC_GUILD_ID") or "").strip()
            if sync_guild_id:
                sync_guild = discord.Object(id=int(sync_guild_id))
                bot.tree.copy_global_to(guild=sync_guild)
                synced = await bot.tree.sync(guild=sync_guild)
                print(f"✅ Safe guild-scoped Discord command sync completed for {sync_guild_id}.")
            elif force_command_refresh:
                synced = await bot.tree.sync()
                print("✅ Safe Discord command sync completed (no command clearing).")
            else:
                synced = await bot.tree.sync()

            registered_top_level_count = len(bot.tree.get_commands())
            synced_top_level_count = len(synced)
            print(f"⚡ {synced_top_level_count} top-level command(s)/group(s) synced")
            print("📋 Comandos sincronizados:")

            for command in synced:
                if isinstance(command, discord.app_commands.Group):
                    print(f"   /{command.name}")
                    for subcommand in command.commands:
                        print(f"      /{command.name} {subcommand.name}")
                else:
                    print(f"   /{command.name}")

            if synced_top_level_count != registered_top_level_count:
                raise RuntimeError(
                    "Discord command sync mismatch: "
                    f"top_level_registered={registered_top_level_count}, "
                    f"top_level_synced={synced_top_level_count}"
                )

            COMMANDS_SYNCED_THIS_PROCESS = True
            print("✅ All registered commands/groups were successfully synchronised with Discord.")
            await sync_owner_license_command_permissions()
        except discord.HTTPException as error:
            print(f"⚠️ Command sync hit Discord HTTP {getattr(error, 'status', 'unknown')}: {error}")
        except Exception as error:
            print(f"❌ Command sync error: {error}")
    else:
        print("↩️ Gateway reconnected; command sync skipped (already synced this process).")


    await refresh_bot_installers()
    await populate_member_cache()
    print_detected_servers()
    print("📋 Comandos registados:")
    registered_count = 0

    for command in bot.tree.get_commands():
        if isinstance(
            command,
            discord.app_commands.Group
        ):
            print(f"   /{command.name}")

            for subcommand in command.commands:
                registered_count += 1
                print(
                    f"      /{command.name} "
                    f"{subcommand.name}"
                )
        else:
            registered_count += 1
            print(f"   /{command.name}")

    print(
        f"📊 Total de comandos registados: "
        f"{registered_count}"
    )

    await update_stats_snapshot()

    license_manager = bot.get_cog("LicenseManager")
    if license_manager is not None:
        license_manager.start_expiration_worker()


    if website_heartbeat_task is None or website_heartbeat_task.done():
        website_heartbeat_task = asyncio.create_task(website_heartbeat_loop())

    if heartbeat_task is None or heartbeat_task.done():
        heartbeat_task = asyncio.create_task(heartbeat_loop())

    if statistics_task is None or statistics_task.done():
        statistics_task = asyncio.create_task(statistics_loop())


EXTENSIONS = [
    "cogs.config",
    "cogs.tickets",
    "cogs.stats",
    "cogs.verification",
    "cogs.jail",
    "cogs.moderation",
    "cogs.announcements",
    "cogs.utility",
    "cogs.licenses",
    "cogs.onboarding",
    "cogs.triggers",
    "cogs.impersonate",
    "cogs.maintenance",
    "cogs.music",
    "cogs.games",
    "cogs.bank",
    "cogs.theme",
]


async def load_extensions():
    failed_extensions = []

    for extension in EXTENSIONS:
        try:
            await bot.load_extension(extension)
            print(f"🧩 Loaded extension: {extension}")
        except Exception as error:
            failed_extensions.append(
                (extension, error)
            )

            print(
                f"❌ Failed to load extension "
                f"{extension}: {error}"
            )

    # Do not start a partially loaded bot.
    # A missing cog means its commands would not be
    # registered/synchronised with Discord.
    if failed_extensions:
        print(
            "❌ Bot startup aborted: "
            f"{len(failed_extensions)} extension(s) failed."
        )

        for extension, error in failed_extensions:
            print(
                f"   • {extension}: {error}"
            )

        raise RuntimeError(
            "One or more Discord extensions failed to load."
        )

    loaded_count = len(EXTENSIONS)

    print(
        f"🧩 All Discord extensions loaded "
        f"successfully ({loaded_count}/{len(EXTENSIONS)})."
    )


async def main():
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_BOT_TOKEN não está configurado.")
    # PostgreSQL is optional for the Discord Gateway startup.
    # The bot must still load its code and connect to Discord when Neon is
    # temporarily unavailable. Database-backed features handle their own
    # unavailable state instead of preventing the entire bot from starting.
    try:
        if DATABASE_URL:
            initialize_statistics_database()
        else:
            print("⚠️ DATABASE_URL não está configurado; a base de dados ficará indisponível.")
    except Exception as error:
        print(f"⚠️ PostgreSQL indisponível durante o arranque; o bot continuará sem a base de dados: {error}")

    await load_extensions()

    # Discord can temporarily reject the Gateway login with HTTP 429 when the
    # account/IP has hit a global API limit. Do not crash immediately and let
    # Render restart us in a tight loop: respect Discord's retry_after and use
    # a conservative capped backoff.
    retry_attempt = 0
    while not bot.is_closed():
        try:
            await bot.start(token)
            break
        except discord.HTTPException as error:
            if getattr(error, "status", None) != 429:
                raise

            retry_after = getattr(error, "retry_after", None)
            if retry_after is None:
                response = getattr(error, "response", None)
                retry_after = getattr(response, "retry_after", None)

            try:
                retry_after = float(retry_after)
            except (TypeError, ValueError):
                retry_after = 60.0

            retry_attempt += 1
            backoff = min(max(retry_after, 60.0) * (2 ** min(retry_attempt - 1, 3)), 600.0)
            print(
                f"🛑 Discord API returned HTTP 429 during login. "
                f"Waiting {int(backoff)}s before retry "
                f"(attempt {retry_attempt}).",
                flush=True,
            )
            await asyncio.sleep(backoff)
        except discord.LoginFailure:
            raise


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("🛑 Bot stopped.")
