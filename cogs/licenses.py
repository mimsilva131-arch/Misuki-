# =========================================================
# MISUKI LICENSE SYSTEM
# PostgreSQL / Neon
# =========================================================

import os
import secrets
import asyncio

from datetime import datetime, timedelta, timezone

import asyncpg
import discord

from discord import app_commands
from discord.ext import commands

from cogs.utility import get_server_translation
from database_manager import check_primary, status as database_failover_status


# =========================================================
# ENVIRONMENT
# =========================================================

DATABASE_URL = os.getenv("DATABASE_URL")
FALLBACK_DATABASE_URL = (
    os.getenv("SUPABASE_POOLER_URL")
    or os.getenv("SUPABASE_DB_URL")
    or os.getenv("DATABASE_FALLBACK_URL")
    or ""
).strip()

OWNER_ID = int(
    os.getenv(
        "OWNER_ID",
        "1146083816503529545"
    )
)


# =========================================================
# LICENSE MANAGER
# =========================================================

class LicenseManager(commands.Cog):

    def __init__(self, bot):

        self.bot = bot
        self.pool = None
        self.expiration_task = None
        self.active_database_url = ""

    # =====================================================
    # DATABASE
    # =====================================================

    async def create_database(self):

        failover = database_failover_status()
        if failover.get("active") == "fallback":
            urls = [url for url in (FALLBACK_DATABASE_URL, DATABASE_URL) if url]
        else:
            urls = [url for url in (DATABASE_URL, FALLBACK_DATABASE_URL) if url]
        if not urls:
            raise RuntimeError("No license database connection string is configured.")

        last_error = None
        for url in urls:
            try:
                pool = await asyncpg.create_pool(
                    url,
                    # License traffic is bursty; keep at most one idle
                    # connection so this cog does not hold Neon compute awake.
                    min_size=0,
                    max_size=1,
                    max_inactive_connection_lifetime=15,
                    command_timeout=10,
                )
                async with pool.acquire() as connection:
                    await connection.execute("SELECT 1")
                old_pool = self.pool
                self.pool = pool
                self.active_database_url = url
                if old_pool is not None and old_pool is not pool:
                    try:
                        await old_pool.close()
                    except Exception:
                        pass
                break
            except Exception as error:
                last_error = error
                continue
        else:
            raise RuntimeError(f"License database unavailable: {last_error}")

        async with self.pool.acquire() as connection:

            # -------------------------------------------------
            # Create table with the correct PostgreSQL types
            # -------------------------------------------------

            await connection.execute("""
                CREATE TABLE IF NOT EXISTS licenses (

                    guild_id BIGINT PRIMARY KEY,

                    license_key TEXT UNIQUE NOT NULL,

                    status TEXT NOT NULL
                        DEFAULT 'active',

                    expires_at TIMESTAMPTZ,

                    created_at TIMESTAMPTZ NOT NULL,

                    license_type TEXT NOT NULL DEFAULT 'paid'

                )
            """)

            # -------------------------------------------------
            # IMPORTANT:
            # Older versions of oauth2.py created these
            # columns as TEXT.
            #
            # Convert them to TIMESTAMPTZ if necessary.
            # -------------------------------------------------

            try:

                await connection.execute("""
                    ALTER TABLE licenses
                    ALTER COLUMN expires_at
                    TYPE TIMESTAMPTZ
                    USING
                        CASE
                            WHEN expires_at IS NULL
                            THEN NULL
                            ELSE expires_at::TIMESTAMPTZ
                        END
                """)

            except Exception as error:

                # PostgreSQL may report that the column is
                # already TIMESTAMPTZ. That is harmless.
                message = str(error).lower()

                if (
                    "already" not in message
                    and
                    "cannot cast" not in message
                ):

                    print(
                        "⚠️ Could not migrate expires_at:",
                        error
                    )

            await connection.execute("""
                CREATE TABLE IF NOT EXISTS trial_eligibility (
                    guild_id BIGINT PRIMARY KEY,
                    eligible_at TIMESTAMPTZ NOT NULL,
                    activated_at TIMESTAMPTZ,
                    expires_at TIMESTAMPTZ
                )
            """)

            try:

                await connection.execute("""
                    ALTER TABLE licenses
                    ADD COLUMN IF NOT EXISTS license_type TEXT NOT NULL DEFAULT 'paid'
                """)

            except Exception as error:
                print("⚠️ Could not add license_type:", error)

            try:

                await connection.execute("""
                    ALTER TABLE licenses
                    ALTER COLUMN created_at
                    TYPE TIMESTAMPTZ
                    USING created_at::TIMESTAMPTZ
                """)

            except Exception as error:

                message = str(error).lower()

                if (
                    "already" not in message
                    and
                    "cannot cast" not in message
                ):

                    print(
                        "⚠️ Could not migrate created_at:",
                        error
                    )

    # =====================================================
    # COG LOAD
    # =====================================================

    async def cog_load(self):

        # Neon must never prevent the Discord bot itself from starting.
        # If PostgreSQL is unavailable, keep this cog loaded with no pool;
        # database-backed license commands will return their normal
        # unavailable/blocked responses instead of aborting startup.
        try:

            await self.create_database()

            print(
                "🗄️ LicenseManager conectado à base ativa "
                f"({self.active_database_url.split('@')[-1].split('/')[0] if self.active_database_url else 'unknown'})."
            )

        except Exception as error:

            self.pool = None
            self.active_database_url = ""

            print(
                "⚠️ LicenseManager iniciado sem Neon; "
                "license features are temporarily unavailable."
            )

            print(error)

        return

    def start_expiration_worker(self):
        # Do not start a database worker when Neon was unavailable at startup.
        # The worker itself will retry later and recreate the pool if the
        # database becomes available again.
        if self.expiration_task is None or self.expiration_task.done():
            self.expiration_task = asyncio.create_task(self.license_expiration_worker())

    # =====================================================
    # COG UNLOAD
    # =====================================================

    async def cog_unload(self):

        if self.expiration_task is not None:
            self.expiration_task.cancel()
            try:
                await self.expiration_task
            except asyncio.CancelledError:
                pass
            self.expiration_task = None

        if self.pool is not None:

            await self.pool.close()

            self.pool = None
            self.active_database_url = ""


    async def sync_verification_panel(self, guild_id, active):
        verification = self.bot.get_cog("Verification")
        if verification is None:
            return
        try:
            if active:
                await verification.ensure_active_panel(int(guild_id))
            else:
                await verification.remove_verification_panel(int(guild_id))
        except Exception as error:
            print(f"⚠️ Could not sync verification panel for {guild_id}: {error}")

    async def license_expiration_worker(self):
        await self.bot.wait_until_ready()
        retry_delay = 600
        while not self.bot.is_closed():
            try:
                if self.pool is None:
                    await self.create_database()
                async with self.pool.acquire() as connection:
                    rows = await connection.fetch("""
                        DELETE FROM licenses
                        WHERE status = 'active'
                          AND expires_at IS NOT NULL
                          AND expires_at <= NOW()
                        RETURNING guild_id
                    """)
                for row in rows:
                    await self.sync_verification_panel(int(row["guild_id"]), False)
                # Active panels do not need to be re-sent every cycle.
                # They are synchronized when a license is created/changed.
                # Re-syncing every active guild here generated unnecessary
                # Discord API traffic and could add event-loop latency.
                if rows:
                    print(f"🗑️ Removed {len(rows)} expired license(s).")
                retry_delay = 600
            except asyncio.CancelledError:
                raise
            except Exception as error:
                print(f"⚠️ License expiration worker paused while PostgreSQL is unavailable: {error}")
                try:
                    await asyncio.to_thread(check_primary)
                except Exception:
                    pass
                retry_delay = min(max(retry_delay * 2, 600), 900)
                if self.pool is not None:
                    try:
                        await self.pool.close()
                    except Exception:
                        pass
                    self.pool = None
            await asyncio.sleep(retry_delay)

    async def _recover_database(self):
        """Recreate the license pool, preferring Neon and falling back to Supabase."""
        try:
            if self.pool is not None:
                await self.pool.close()
        except Exception:
            pass
        self.pool = None
        self.active_database_url = ""
        try:
            await asyncio.to_thread(check_primary)
        except Exception as error:
            print(f"License failover probe failed: {type(error).__name__}: {error}")
        await self.create_database()

    # =====================================================
    # DATABASE CHECK
    # =====================================================

    def database_ready(self):

        return self.pool is not None

    # =====================================================
    # GENERATE KEY
    # =====================================================

    async def generate_license_key(self):

        if not self.database_ready():

            raise RuntimeError(
                "License database is not available."
            )

        while True:

            parts = [

                secrets.token_hex(4).upper(),

                secrets.token_hex(4).upper(),

                secrets.token_hex(4).upper(),

                secrets.token_hex(4).upper()

            ]

            key = (
                "MISUKI-"
                + "-".join(parts)
            )

            async with self.pool.acquire() as connection:

                result = await connection.fetchrow(
                    """
                    SELECT 1
                    FROM licenses
                    WHERE license_key = $1
                    """,
                    key
                )

            if result is None:

                return key

    # =====================================================
    # ONE-TIME TRIAL
    # =====================================================

    async def activate_trial(self, guild_id):
        """Activate the server's one-time 30-day free trial."""
        if not self.database_ready():
            try:
                await self._recover_database()
            except Exception:
                return None

        try:
            guild_id = int(guild_id)
        except (TypeError, ValueError):
            return None

        license_key = await self.generate_license_key()
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=30)

        try:
            async with self.pool.acquire() as connection:
                async with connection.transaction():
                    row = await connection.fetchrow(
                        "SELECT activated_at FROM trial_eligibility WHERE guild_id = $1 FOR UPDATE",
                        guild_id
                    )
                    if row is None:
                        await connection.execute(
                            "INSERT INTO trial_eligibility (guild_id, eligible_at) VALUES ($1, $2)",
                            guild_id, now
                        )
                    else:
                        if row["activated_at"] is not None:
                            return None

                    existing = await connection.fetchrow(
                        "SELECT guild_id FROM licenses WHERE guild_id = $1",
                        guild_id
                    )
                    if existing is not None:
                        return None

                    await connection.execute(
                        """
                        INSERT INTO licenses
                        (guild_id, license_key, status, expires_at, created_at, license_type)
                        VALUES ($1, $2, 'active', $3, $4, 'trial')
                        """,
                        guild_id, license_key, expires_at, now
                    )
                    await connection.execute(
                        """
                        UPDATE trial_eligibility
                        SET activated_at = $1, expires_at = $2
                        WHERE guild_id = $3
                        """,
                        now, expires_at, guild_id
                    )
        except Exception as error:
            print(f"⚠️ Could not activate trial for {guild_id}: {error}")
            return None

        await self.sync_verification_panel(guild_id, True)
        return license_key

    # =====================================================
    # GET LICENSE
    # =====================================================

    async def get_license(
        self,
        guild_id
    ):

        if not self.database_ready():
            try:
                await self._recover_database()
            except Exception:
                return None

        try:
            guild_id = int(guild_id)
        except (TypeError, ValueError):
            return None

        for attempt in range(2):
            try:
                async with self.pool.acquire() as connection:
                    return await connection.fetchrow(
                        """
                        SELECT guild_id, license_key, status, expires_at, created_at, license_type
                        FROM licenses
                        WHERE guild_id = $1
                        """,
                        guild_id
                    )
            except Exception:
                if attempt == 0:
                    try:
                        await self._recover_database()
                    except Exception:
                        break
                else:
                    break
        return None

    # =====================================================
    # TRIAL ELIGIBILITY
    # =====================================================

    async def get_trial_eligibility(self, guild_id, create_if_missing=True):
        """Return the server's permanent one-time trial entitlement."""
        if not self.database_ready():
            try:
                await self._recover_database()
            except Exception:
                return None
        try:
            guild_id = int(guild_id)
        except (TypeError, ValueError):
            return None
        try:
            async with self.pool.acquire() as connection:
                row = await connection.fetchrow("SELECT guild_id, eligible_at, activated_at, expires_at FROM trial_eligibility WHERE guild_id = $1", guild_id)
                if row is not None or not create_if_missing:
                    return row
                now = datetime.now(timezone.utc)
                await connection.execute("INSERT INTO trial_eligibility (guild_id, eligible_at) VALUES ($1, $2) ON CONFLICT (guild_id) DO NOTHING", guild_id, now)
                return await connection.fetchrow("SELECT guild_id, eligible_at, activated_at, expires_at FROM trial_eligibility WHERE guild_id = $1", guild_id)
        except Exception as error:
            print(f"⚠️ Could not read trial eligibility for {guild_id}: {error}")
            return None

    # =====================================================
    # ACTIVE LICENSE
    # =====================================================

    async def has_active_license(
        self,
        guild_id
    ):

        license_data = await self.get_license(
            guild_id
        )

        if license_data is None:

            return False

        status = license_data["status"]

        expires_at = license_data["expires_at"]

        if status != "active":

            return False

        if expires_at is None:

            return True

        now = datetime.now(
            timezone.utc
        )

        # asyncpg returns TIMESTAMPTZ as datetime.
        # Make sure it is timezone-aware.

        if expires_at.tzinfo is None:

            expires_at = expires_at.replace(
                tzinfo=timezone.utc
            )

        if now >= expires_at:

            await self.delete_expired_license(
                guild_id
            )

            return False

        return True

    # =====================================================
    # REQUIRE LICENSE
    # =====================================================

    async def require_license(
        self,
        guild_id
    ):

        return await self.has_active_license(
            guild_id
        )

    # =====================================================
    # EXPIRE
    # =====================================================

    async def delete_expired_license(
        self,
        guild_id
    ):

        if not self.database_ready():

            return

        async with self.pool.acquire() as connection:

            await connection.execute(
                """
                DELETE FROM licenses
                WHERE guild_id = $1
                  AND status = 'active'
                  AND expires_at IS NOT NULL
                  AND expires_at <= NOW()
                """,
                int(guild_id)
            )

        await self.sync_verification_panel(int(guild_id), False)

    # =====================================================
    # CREATE
    # =====================================================

    async def create_license(
        self,
        guild_id,
        days,
        license_type="paid"
    ):

        # -------------------------------------------------
        # Make absolutely sure guild_id and days are
        # integers.
        # -------------------------------------------------

        try:

            guild_id = int(
                guild_id
            )

            days = int(
                days
            )

        except (
            TypeError,
            ValueError
        ):

            raise ValueError(
                "guild_id e days têm de ser números inteiros."
            )

        # -------------------------------------------------
        # Validate license type
        # -------------------------------------------------

        if license_type not in ("paid", "trial"):
            raise ValueError("Invalid license type.")

        # -------------------------------------------------
        # Validate duration
        # -------------------------------------------------

        if days < 1:

            raise ValueError(
                "The license duration must be at least 1 day."
            )

        if days > 3650:

            raise ValueError(
                "The maximum license duration is 3650 days."
            )

        # -------------------------------------------------
        # Check existing license
        # -------------------------------------------------

        existing = await self.get_license(
            guild_id
        )

        if existing:

            return None

        # -------------------------------------------------
        # Current UTC time
        # -------------------------------------------------

        now = datetime.now(
            timezone.utc
        )

        # -------------------------------------------------
        # Calculate expiration
        #
        # Example:
        # days = 30
        #
        # expires_at = now + 30 days
        # -------------------------------------------------

        expires_at = (
            now
            + timedelta(
                days=days
            )
        )

        # -------------------------------------------------
        # Generate key
        # -------------------------------------------------

        license_key = await self.generate_license_key()

        # -------------------------------------------------
        # Insert
        # -------------------------------------------------

        async with self.pool.acquire() as connection:

            await connection.execute(
                """
                INSERT INTO licenses
                (
                    guild_id,
                    license_key,
                    status,
                    expires_at,
                    created_at,
                    license_type
                )
                VALUES
                (
                    $1,
                    $2,
                    $3,
                    $4,
                    $5,
                    $6
                )
                """,
                guild_id,
                license_key,
                "active",
                expires_at,
                now,
                license_type
            )

        await self.sync_verification_panel(guild_id, True)

        return license_key

    # =====================================================
    # REVOKE
    # =====================================================

    async def revoke_license(
        self,
        guild_id
    ):

        existing = await self.get_license(
            guild_id
        )

        if existing is None:

            return False

        async with self.pool.acquire() as connection:

            await connection.execute(
                """
                DELETE FROM licenses
                WHERE guild_id = $1
                """,
                int(guild_id)
            )

        await self.sync_verification_panel(int(guild_id), False)

        return True

    # =====================================================
    # EXTEND
    # =====================================================

    async def extend_license(
        self,
        guild_id,
        days
    ):

        try:

            guild_id = int(
                guild_id
            )

            days = int(
                days
            )

        except (
            TypeError,
            ValueError
        ):

            return False

        if days < 1 or days > 3650:

            return False

        existing = await self.get_license(
            guild_id
        )

        if existing is None:

            return False

        status = existing["status"]

        expires_at = existing["expires_at"]

        if status != "active":

            return False

        if expires_at is None:

            return False

        if expires_at.tzinfo is None:

            expires_at = expires_at.replace(
                tzinfo=timezone.utc
            )

        now = datetime.now(
            timezone.utc
        )

        if now >= expires_at:

            await self.delete_expired_license(
                guild_id
            )

            return False

        new_expiration = (
            expires_at
            + timedelta(
                days=days
            )
        )

        async with self.pool.acquire() as connection:

            await connection.execute(
                """
                UPDATE licenses
                SET expires_at = $1
                WHERE guild_id = $2
                """,
                new_expiration,
                guild_id
            )

        return True

    # =====================================================
    # OWNER
    # =====================================================

    def is_owner(
        self,
        interaction
    ):

        return (
            interaction.user.id
            == OWNER_ID
        )

    # =====================================================
    # ADMINISTRATOR
    # =====================================================

    def is_administrator(
        self,
        interaction
    ):

        return (
            interaction.guild is not None
            and
            interaction.user.guild_permissions.administrator
        )

    # =====================================================
    # LICENSE EMBED
    # =====================================================

    async def build_license_embed(self, guild_id):
        license_data = await self.get_license(guild_id)
        trial_data = await self.get_trial_eligibility(guild_id, create_if_missing=True)

        if license_data is None:
            embed = discord.Embed(title="🔐 Misuki License", description="This server does not have a license for Misuki.", color=discord.Color.orange())
            if trial_data is not None and trial_data["activated_at"] is None:
                trial_text = "🆓 **30-day free trial available**\nThis server is entitled to one free trial. Use **/trial** to activate it."
            else:
                trial_text = "⚪ **30-day free trial already used**"
            embed.add_field(name="Trial", value=trial_text, inline=False)
            embed.add_field(name="Server ID", value=f"`{guild_id}`", inline=False)
            embed.set_footer(text="Misuki • License System")
            return embed

        status = license_data["status"]
        expires_at = license_data["expires_at"]
        created_at = license_data["created_at"]
        license_key = license_data["license_key"]
        license_type = license_data["license_type"] or "paid"

        if status == "active" and expires_at:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) >= expires_at:
                await self.delete_expired_license(guild_id)
                status = "expired"

        if status == "active":
            status_text, color = "🟢 Active", discord.Color.green()
        elif status == "expired":
            status_text, color = "🔴 Expired", discord.Color.red()
        elif status == "revoked":
            status_text, color = "⛔ Revoked", discord.Color.red()
        else:
            status_text, color = f"⚪ {status.title()}", discord.Color.orange()

        expiration_text = f"<t:{int(expires_at.timestamp())}:F>" if expires_at else "Never"
        if created_at:
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            created_text = f"<t:{int(created_at.timestamp())}:F>"
        else:
            created_text = "Unknown"

        embed = discord.Embed(title="🔐 Misuki License", color=color)
        if license_type == "trial":
            trial_text = "🆓 **30-day free trial — active**"
        elif trial_data is not None and trial_data["activated_at"] is None:
            trial_text = "🆓 **30-day free trial available** — use /trial to activate"
        elif trial_data is not None:
            trial_text = "⚪ **30-day free trial already used**"
        else:
            trial_text = "⚪ Trial status unavailable"
        embed.add_field(name="Trial", value=trial_text, inline=False)
        embed.add_field(name="Status", value=status_text, inline=True)
        embed.add_field(name="Expires", value=expiration_text, inline=True)
        embed.add_field(name="Server ID", value=f"`{guild_id}`", inline=False)
        embed.add_field(name="License Key", value=f"`{license_key}`", inline=False)
        embed.add_field(name="Created", value=created_text, inline=False)
        embed.set_footer(text="Misuki • License System")
        return embed

    # =====================================================
    # /LICENSE
    # =====================================================

    @app_commands.command(
        name="license",
        description="View the license of this server."
    )
    @app_commands.default_permissions(
        administrator=True
    )
    async def license(
        self,
        interaction: discord.Interaction
    ):

        if interaction.guild is None:

            await interaction.response.send_message(
                "❌ This command can only be used in a server.",
                ephemeral=True
            )

            return

        if not self.is_administrator(
            interaction
        ):

            await interaction.response.send_message(
                "❌ You must be an administrator to use this command.",
                ephemeral=True
            )

            return

        embed = await self.build_license_embed(
            interaction.guild.id
        )

        embed.add_field(
            name="Plans & Benefits",
            value=(
                "🆓 **Misuki Free**\n"
                "Core Misuki app\n"
                "System monitoring\n"
                "Music controls\n"
                "Basic support access\n\n"
                "⭐ **Misuki Plus**\n"
                "Everything in Free\n"
                "Advanced features\n"
                "More customization\n"
                "Priority support"
            ),
            inline=False
        )

        embed.add_field(
            name="Don't have a license?",
            value=(
                "Checkout here: "
                "[**Misuki License Plans**]"
                "(https://misuki.onrender.com/app#settings)\n"
                "Open the **Licenses** section to view plans and purchase/extend a license."
            ),
            inline=False
        )

        view = discord.ui.View(timeout=180)
        view.add_item(
            discord.ui.Button(
                label="View Plans & Checkout",
                style=discord.ButtonStyle.link,
                url="https://misuki.onrender.com/app#settings"
            )
        )

        await interaction.response.send_message(
            embed=embed,
            view=view,
            ephemeral=True
        )

    # =====================================================
    # /TRIAL
    # =====================================================

    @app_commands.command(
        name="trial",
        description="Activate the server's one-time 30-day free trial."
    )
    @app_commands.default_permissions(administrator=True)
    async def trial(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message(
                "❌ This command can only be used in a server.", ephemeral=True
            )
            return
        if not self.is_administrator(interaction):
            await interaction.response.send_message(
                "❌ You must be an administrator to activate the free trial.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        existing = await self.get_license(interaction.guild.id)
        if existing is not None:
            if (existing["license_type"] or "paid") == "trial" and existing["status"] == "active":
                await interaction.followup.send("🆓 This server is already using its 30-day free trial.", ephemeral=True)
            else:
                await interaction.followup.send("❌ This server already has a license. The free trial cannot replace it.", ephemeral=True)
            return

        license_key = await self.activate_trial(interaction.guild.id)
        if license_key is None:
            await interaction.followup.send("❌ This server has already used its one-time free trial.", ephemeral=True)
            return

        license_data = await self.get_license(interaction.guild.id)
        expiration = license_data["expires_at"] if license_data else None
        expiration_text = f"<t:{int(expiration.timestamp())}:F>" if expiration else "30 days after activation"
        await interaction.followup.send(
            "🆓 **Your 30-day Misuki free trial is now active.**\\n\\n"
            f"Expires: {expiration_text}\\n"
            "This trial can only be used once for this server and will not renew automatically.",
            ephemeral=True
        )

    # =====================================================
    # /CREATELICENSE
    # =====================================================

    @app_commands.command(
        name="createlicense",
        description="Create a license for a server."
    )
    @app_commands.describe(
        server_id="ID of the server receiving the license.",
        days="Number of days the license remains active."
    )
    async def createlicense(
        self,
        interaction: discord.Interaction,
        server_id: str,
        days: app_commands.Range[int, 1, 3650]
    ):

        if not self.is_owner(
            interaction
        ):

            await interaction.response.send_message(
                "❌ You are not authorized to create licenses.",
                ephemeral=True
            )

            return

        # -------------------------------------------------
        # Validate server ID
        # -------------------------------------------------

        try:

            guild_id = int(
                server_id
            )

        except (
            ValueError,
            TypeError
        ):

            await interaction.response.send_message(
                "❌ Invalid Server ID.",
                ephemeral=True
            )

            return

        # -------------------------------------------------
        # IMPORTANT:
        # Discord/app_commands can provide the value as an
        # integer-like object. Convert it explicitly.
        # -------------------------------------------------

        try:

            days = int(
                days
            )

        except (
            ValueError,
            TypeError
        ):

            await interaction.response.send_message(
                "❌ Invalid number of days.",
                ephemeral=True
            )

            return

        try:

            await interaction.response.defer(
                ephemeral=True
            )

            license_key = await self.create_license(
                guild_id,
                days
            )

            if license_key is None:

                await interaction.followup.send(
                    "❌ This server already has a license.",
                    ephemeral=True
                )

                return

            guild = self.bot.get_guild(
                guild_id
            )

            server_name = (
                guild.name
                if guild
                else "Unknown / Bot not in server"
            )

            license_data = await self.get_license(
                guild_id
            )

            if license_data is None:

                raise RuntimeError(
                    "License was created but could not be retrieved."
                )

            expiration = license_data["expires_at"]

            if expiration.tzinfo is None:

                expiration = expiration.replace(
                    tzinfo=timezone.utc
                )

            embed = discord.Embed(
                title="✅ License Created",
                color=discord.Color.green()
            )

            embed.add_field(
                name="Server",
                value=server_name,
                inline=True
            )

            embed.add_field(
                name="Server ID",
                value=f"`{guild_id}`",
                inline=True
            )

            embed.add_field(
                name="Duration",
                value=f"{days} day(s)",
                inline=True
            )

            embed.add_field(
                name="License Key",
                value=f"`{license_key}`",
                inline=False
            )

            embed.add_field(
                name="Expires",
                value=(
                    f"<t:{int(expiration.timestamp())}:F>"
                ),
                inline=False
            )

            embed.set_footer(
                text="Misuki • License System"
            )

            await interaction.followup.send(
                embed=embed,
                ephemeral=True
            )

        except Exception as error:

            print(
                "❌ Error while creating license:",
                repr(error)
            )

            try:

                await interaction.followup.send(
                    (
                        "❌ Something went wrong while "
                        "creating the license."
                    ),
                    ephemeral=True
                )

            except Exception:

                pass

    # =====================================================
    # /REVOKELICENSE
    # =====================================================

    @app_commands.command(
        name="revokelicense",
        description="Revoke a server license."
    )
    @app_commands.describe(
        server_id="ID of the server."
    )
    async def revokelicense(
        self,
        interaction: discord.Interaction,
        server_id: str
    ):

        if not self.is_owner(
            interaction
        ):

            await interaction.response.send_message(
                "❌ You are not authorized to revoke licenses.",
                ephemeral=True
            )

            return

        try:

            guild_id = int(
                server_id
            )

        except (
            ValueError,
            TypeError
        ):

            await interaction.response.send_message(
                "❌ Invalid Server ID.",
                ephemeral=True
            )

            return

        success = await self.revoke_license(
            guild_id
        )

        if not success:

            await interaction.response.send_message(
                "❌ This server does not have a license.",
                ephemeral=True
            )

            return

        await interaction.response.send_message(
            (
                "⛔ **License revoked.**\n\n"
                f"Server ID: `{guild_id}`\n\n"
                "All premium functionality is now blocked."
            ),
            ephemeral=True
        )

    # =====================================================
    # /EXTENDLICENSE
    # =====================================================

    @app_commands.command(
        name="extendlicense",
        description="Extend a server license."
    )
    @app_commands.describe(
        server_id="ID of the server.",
        days="Number of days to add."
    )
    async def extendlicense(
        self,
        interaction: discord.Interaction,
        server_id: str,
        days: app_commands.Range[int, 1, 3650]
    ):

        if not self.is_owner(
            interaction
        ):

            await interaction.response.send_message(
                "❌ You are not authorized to extend licenses.",
                ephemeral=True
            )

            return

        try:

            guild_id = int(
                server_id
            )

            days = int(
                days
            )

        except (
            ValueError,
            TypeError
        ):

            await interaction.response.send_message(
                "❌ Invalid Server ID or number of days.",
                ephemeral=True
            )

            return

        success = await self.extend_license(
            guild_id,
            days
        )

        if not success:

            await interaction.response.send_message(
                (
                    "❌ The license cannot be extended.\n\n"
                    "It may be missing, expired, or revoked."
                ),
                ephemeral=True
            )

            return

        license_data = await self.get_license(
            guild_id
        )

        if license_data is None:

            await interaction.response.send_message(
                "❌ Could not retrieve the updated license.",
                ephemeral=True
            )

            return

        expiration = license_data["expires_at"]

        if expiration.tzinfo is None:

            expiration = expiration.replace(
                tzinfo=timezone.utc
            )

        await interaction.response.send_message(
            (
                f"✅ License extended by **{days} days**.\n\n"
                f"Server ID: `{guild_id}`\n"
                f"New expiration: "
                f"<t:{int(expiration.timestamp())}:F>"
            ),
            ephemeral=True
        )



# =========================================================
# SETUP
# =========================================================

async def setup(bot):

    cog = LicenseManager(
        bot
    )

    await bot.add_cog(
        cog
    )

    print(
        "🔐 LicenseManager carregado."
    )

    commands_list = (
        cog.get_app_commands()
    )

    print(
        f"🔐 Comandos do LicenseManager: "
        f"{len(commands_list)}"
    )

    for command in commands_list:

        print(
            f"   /{command.name}"
        )