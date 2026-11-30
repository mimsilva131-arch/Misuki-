# =========================================================
# MISUKI GAMES
# =========================================================

import json
import os
import random
import sqlite3
import time
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DATABASE = os.path.join(DATA_DIR, "misuki_games.db")
OWNER_ID = str(os.getenv("OWNER_ID", "1146083816503529545")).strip()
CURRENCY = "Misuki Coins"
CURRENCY_SHORT = "🪙"

LEVEL_THRESHOLDS = [0, 100, 250, 500, 850, 1300, 1850, 2500, 3250, 4100, 5100, 6300, 7700, 9300, 11100, 13200, 15600, 18300, 21300, 24600, 28200]
JOBS = [
    (1, "🧹 Cleaner", 100, 60),
    (3, "📦 Warehouse Worker", 180, 90),
    (5, "🛒 Cashier", 280, 120),
    (8, "🔧 Technician", 420, 180),
    (12, "💻 Developer", 650, 240),
    (16, "🧑‍💼 Manager", 900, 300),
    (20, "🚀 Executive", 1300, 420),
]

ANIMALS = [
    (1, "🐶 Dog"),
    (3, "🐱 Cat"),
    (7, "🦊 Fox"),
    (14, "🐺 Wolf"),
    (30, "🦅 Eagle"),
    (60, "🐯 Tiger"),
    (100, "🐉 Dragon"),
]

def fmt_coins(value):
    return f"{int(value):,} {CURRENCY}"

def level_for_xp(xp):
    level = 1
    for index, threshold in enumerate(LEVEL_THRESHOLDS, start=1):
        if xp >= threshold:
            level = index
        else:
            break
    return level

def next_level_xp(level):
    if level < len(LEVEL_THRESHOLDS):
        return LEVEL_THRESHOLDS[level]
    return LEVEL_THRESHOLDS[-1] + (level - len(LEVEL_THRESHOLDS) + 1) * 4000

class Games(commands.Cog):
    """Misuki's virtual games: Animal Streak and Misuki Economy."""

    def __init__(self, bot):
        self.bot = bot
        os.makedirs(DATA_DIR, exist_ok=True)
        self._init_db()

    def _connect(self):
        return sqlite3.connect(DATABASE)

    def _init_db(self):
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS profiles (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    xp INTEGER NOT NULL DEFAULT 0,
                    balance INTEGER NOT NULL DEFAULT 0,
                    level INTEGER NOT NULL DEFAULT 1,
                    streak INTEGER NOT NULL DEFAULT 0,
                    best_streak INTEGER NOT NULL DEFAULT 0,
                    last_streak_date TEXT,
                    animal TEXT,
                    work_at REAL,
                    blackjack_wins INTEGER NOT NULL DEFAULT 0,
                    blackjack_losses INTEGER NOT NULL DEFAULT 0,
                    blackjack_draws INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, user_id)
                )
            """)
            db.commit()

    def _profile(self, guild_id, user_id):
        with self._connect() as db:
            row = db.execute(
                "SELECT guild_id,user_id,xp,balance,level,streak,best_streak,last_streak_date,animal,work_at,blackjack_wins,blackjack_losses,blackjack_draws FROM profiles WHERE guild_id=? AND user_id=?",
                (guild_id, user_id)
            ).fetchone()
            if row:
                return dict(zip([
                    "guild_id","user_id","xp","balance","level","streak","best_streak","last_streak_date","animal","work_at","blackjack_wins","blackjack_losses","blackjack_draws"
                ], row))
            db.execute("INSERT INTO profiles (guild_id,user_id) VALUES (?,?)", (guild_id,user_id))
            db.commit()
        return self._profile(guild_id, user_id)

    def _update(self, guild_id, user_id, **values):
        if not values:
            return
        allowed = {
            "xp","balance","level","streak","best_streak","last_streak_date","animal",
            "work_at","blackjack_wins","blackjack_losses","blackjack_draws"
        }
        values = {k:v for k,v in values.items() if k in allowed}
        if not values:
            return
        assignments = ", ".join(f"{key}=?" for key in values)
        with self._connect() as db:
            db.execute(
                f"UPDATE profiles SET {assignments} WHERE guild_id=? AND user_id=?",
                (*values.values(), guild_id, user_id)
            )
            db.commit()

    def _channel_setting(self, guild_id, setting):
        try:
            config = self.bot.get_cog("Config")
            if config:
                return config.get_channel_value(guild_id, setting)
        except Exception:
            pass
        return None

    def _allowed(self, interaction, game):
        if interaction.guild is None:
            return False
        all_channel = self._channel_setting(interaction.guild.id, "games_all_channel_id")
        game_channel = self._channel_setting(
            interaction.guild.id,
            "games_animal_channel_id" if game == "animal" else "games_economy_channel_id"
        )
        if all_channel is None and game_channel is None:
            return True
        return interaction.channel_id in {value for value in (all_channel, game_channel) if value}

    async def _require_channel(self, interaction, game):
        if self._allowed(interaction, game):
            return True
        await interaction.response.send_message(
            "🎮 This game is configured for another channel. Use the channel selected by the server administrator.",
            ephemeral=True
        )
        return False

    def _add_xp(self, guild_id, user_id, amount):
        profile = self._profile(guild_id, user_id)
        old_level = profile["level"]
        new_xp = profile["xp"] + amount
        new_level = level_for_xp(new_xp)
        self._update(guild_id, user_id, xp=new_xp, level=new_level)
        return old_level, new_level

    def _job_for_level(self, level):
        available = [job for job in JOBS if level >= job[0]]
        return available[-1] if available else JOBS[0]

    @app_commands.command(name="balance", description="View your Misuki Coins balance and economy level.")
    async def balance(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        job = self._job_for_level(p["level"])
        nxt = next_level_xp(p["level"])
        embed = discord.Embed(title="💰 Misuki Economy", color=discord.Color.gold())
        embed.add_field(name="Balance", value=f"{CURRENCY_SHORT} {p['balance']:,}", inline=True)
        embed.add_field(name="Level", value=f"⭐ {p['level']}", inline=True)
        embed.add_field(name="XP", value=f"{p['xp']:,} / {nxt:,}", inline=True)
        embed.add_field(name="Job", value=f"{job[1]} — {job[2]} 🪙 / work", inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="work", description="Work to earn Misuki Coins.")
    async def work(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        now = time.time()
        cooldown = next((job[3] for job in JOBS if p["level"] >= job[0]), JOBS[0][3])
        if p["work_at"] and now < p["work_at"]:
            remaining = int(p["work_at"] - now)
            await interaction.response.send_message(f"⏳ You can work again in **{remaining}s**.", ephemeral=True)
            return
        job = self._job_for_level(p["level"])
        amount = random.randint(max(50, job[2]-40), job[2]+80)
        self._update(interaction.guild.id, interaction.user.id, balance=p["balance"] + amount, work_at=now + cooldown)
        old_level, new_level = self._add_xp(interaction.guild.id, interaction.user.id, random.randint(12, 24))
        message = f"💼 You worked as **{job[1]}** and earned **{CURRENCY_SHORT} {amount:,}**."
        if new_level > old_level:
            message += f"\n\n🎉 **Level Up!** You reached **Level {new_level}**!"
            unlocked = [name for lvl, name, *_ in JOBS if lvl == new_level]
            if unlocked:
                message += f"\n🔓 New job unlocked: **{unlocked[0]}**"
        await interaction.response.send_message(message)

    @app_commands.command(name="streak", description="Check your Animal Streak.")
    async def streak(self, interaction):
        if not await self._require_channel(interaction, "animal"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        today = datetime.now(timezone.utc).date()
        last = p["last_streak_date"]
        if last:
            try:
                last_date = datetime.fromisoformat(last).date()
                delta = (today - last_date).days
                if delta > 1:
                    self._update(interaction.guild.id, interaction.user.id, streak=0, animal=None)
                    p = self._profile(interaction.guild.id, interaction.user.id)
            except ValueError:
                pass
        animal = p["animal"] or "🐾 Starter Animal"
        await interaction.response.send_message(
            f"🐾 **Animal Streak**\n🔥 Current streak: **{p['streak']} day(s)**\n🏆 Best streak: **{p['best_streak']} day(s)**\n🐾 Animal: **{animal}**"
        )

    @app_commands.command(name="checkin", description="Claim today's Animal Streak.")
    async def checkin(self, interaction):
        if not await self._require_channel(interaction, "animal"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        today = datetime.now(timezone.utc).date()
        last_date = None
        if p["last_streak_date"]:
            try:
                last_date = datetime.fromisoformat(p["last_streak_date"]).date()
            except ValueError:
                pass
        if last_date == today:
            await interaction.response.send_message("🐾 You already checked in today.", ephemeral=True)
            return
        streak = p["streak"] + 1 if last_date and (today - last_date).days == 1 else 1
        best = max(p["best_streak"], streak)
        animal = p["animal"]
        unlock = None
        for threshold, name in ANIMALS:
            if streak >= threshold:
                if animal != name:
                    unlock = name
                animal = name
        self._update(interaction.guild.id, interaction.user.id, streak=streak, best_streak=best, last_streak_date=today.isoformat(), animal=animal)
        message = f"🐾 **Streak claimed!**\n🔥 **{streak} day(s)**\n🐾 Your animal: **{animal}**"
        if unlock:
            message += f"\n\n🏛️ **Temple unlocked:** {unlock}"
        await interaction.response.send_message(message)

    @app_commands.command(name="animals", description="Open your Animal Temple.")
    async def animals(self, interaction):
        if not await self._require_channel(interaction, "animal"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        unlocked = [name for threshold, name in ANIMALS if p["best_streak"] >= threshold]
        locked = [name for threshold, name in ANIMALS if p["best_streak"] < threshold]
        embed = discord.Embed(title=f"🏛️ {interaction.user.display_name}'s Animal Temple", color=discord.Color.green())
        embed.add_field(name="🔥 Streak", value=f"{p['streak']} days\n🏆 Best: {p['best_streak']} days", inline=True)
        embed.add_field(name="🐾 Unlocked", value="\n".join(unlocked) if unlocked else "None yet", inline=False)
        embed.add_field(name="🔒 Discover next", value="\n".join(locked[:4]) if locked else "All animals discovered!", inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="leaderboard", description="View Misuki Games rankings.")
    @app_commands.describe(category="Choose the ranking.")
    @app_commands.choices(category=[
        app_commands.Choice(name="Richest", value="balance"),
        app_commands.Choice(name="Highest Level", value="level"),
        app_commands.Choice(name="Most XP", value="xp"),
        app_commands.Choice(name="Best Animal Streak", value="best_streak"),
        app_commands.Choice(name="Blackjack Wins", value="blackjack_wins"),
    ])
    async def leaderboard(self, interaction, category: app_commands.Choice[str] | None = None):
        if interaction.guild is None:
            await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
            return
        key = category.value if category else "balance"
        labels = {
            "balance": ("💰 Richest", lambda r: f"{CURRENCY_SHORT} {r[0]:,}"),
            "level": ("⭐ Highest Level", lambda r: f"Level {r[0]}"),
            "xp": ("✨ Most XP", lambda r: f"{r[0]:,} XP"),
            "best_streak": ("🔥 Best Animal Streak", lambda r: f"{r[0]} days"),
            "blackjack_wins": ("🃏 Blackjack Wins", lambda r: f"{r[0]} wins"),
        }
        title, formatter = labels[key]
        with self._connect() as db:
            rows = db.execute(
                f"SELECT {key}, user_id FROM profiles WHERE guild_id=? ORDER BY {key} DESC, user_id ASC LIMIT 10",
                (interaction.guild.id,)
            ).fetchall()
        lines = []
        for position, (value, user_id) in enumerate(rows, start=1):
            member = interaction.guild.get_member(user_id)
            name = member.display_name if member else f"User {user_id}"
            lines.append(f"**{position}.** {name} — {formatter((value,))}")
        embed = discord.Embed(title=f"🏆 {title}", description="\n".join(lines) or "No game data yet.", color=discord.Color.blurple())
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="blackjack", description="Play Blackjack using Misuki Coins.")
    @app_commands.describe(bet="Amount of Misuki Coins to wager.")
    async def blackjack(self, interaction, bet: app_commands.Range[int, 10, 100000]):
        if not await self._require_channel(interaction, "economy"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        if p["balance"] < bet:
            await interaction.response.send_message(f"❌ You need {CURRENCY_SHORT} {bet:,}; your balance is {CURRENCY_SHORT} {p['balance']:,}.", ephemeral=True)
            return
        player = [random.randint(2, 11), random.randint(2, 11)]
        dealer = [random.randint(2, 11), random.randint(2, 11)]
        player_total = sum(player)
        dealer_total = sum(dealer)
        if player_total > 21:
            result = "loss"
        elif dealer_total > 21 or player_total > dealer_total:
            result = "win"
        elif player_total == dealer_total:
            result = "draw"
        else:
            result = "loss"
        if result == "win":
            delta = bet
            wins, losses, draws = p["blackjack_wins"] + 1, p["blackjack_losses"], p["blackjack_draws"]
            result_text = f"🎉 You won **{CURRENCY_SHORT} {delta:,}**!"
        elif result == "draw":
            delta = 0
            wins, losses, draws = p["blackjack_wins"], p["blackjack_losses"], p["blackjack_draws"] + 1
            result_text = "🤝 Draw — your bet was returned."
        else:
            delta = -bet
            wins, losses, draws = p["blackjack_wins"], p["blackjack_losses"] + 1, p["blackjack_draws"]
            result_text = f"💸 You lost **{CURRENCY_SHORT} {bet:,}**."
        self._update(interaction.guild.id, interaction.user.id, balance=p["balance"] + delta, blackjack_wins=wins, blackjack_losses=losses, blackjack_draws=draws)
        await interaction.response.send_message(
            f"🃏 **Blackjack**\nYour hand: **{player_total}**\nDealer hand: **{dealer_total}**\n\n{result_text}\nBalance: **{CURRENCY_SHORT} {p['balance'] + delta:,}**"
        )

    @app_commands.command(name="money", description="View the Misuki license owner's real spending.")
    async def money(self, interaction):
        if str(interaction.user.id) != OWNER_ID:
            await interaction.response.send_message("🔒 This command is restricted to the Misuki license owner.", ephemeral=True)
            return
        raw_total = os.getenv("MISUKI_TOTAL_SPENT", "0").strip()
        try:
            total = float(raw_total)
        except ValueError:
            total = 0.0
        currency = os.getenv("MISUKI_SPENDING_CURRENCY", "EUR").strip().upper() or "EUR"
        history = []
        raw_history = os.getenv("MISUKI_SPENDING_HISTORY_JSON", "").strip()
        if raw_history:
            try:
                history = json.loads(raw_history)
            except Exception:
                history = []
        embed = discord.Embed(title="💳 Misuki — License Spending", color=discord.Color.blurple())
        embed.add_field(name="Total spent", value=f"{currency} {total:,.2f}", inline=False)
        embed.add_field(name="License owner", value=f"<@{interaction.user.id}>", inline=False)
        if history:
            lines = []
            for item in history[:10]:
                lines.append(f"• {item.get('label','Purchase')} — {currency} {float(item.get('amount',0)):,.2f}")
            embed.add_field(name="Purchases", value="\n".join(lines), inline=False)
        embed.set_footer(text="Private financial information — license owner only.")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or message.guild is None:
            return
        # Anti-spam XP: one qualifying message per user per 30 seconds.
        key = f"xp:{message.guild.id}:{message.author.id}"
        now = time.time()
        last = getattr(self, "_message_xp", {}).get(key, 0)
        if not hasattr(self, "_message_xp"):
            self._message_xp = {}
        if now - last < 30:
            return
        self._message_xp[key] = now
        old_level, new_level = self._add_xp(message.guild.id, message.author.id, random.randint(4, 8))
        if new_level > old_level and new_level in {job[0] for job in JOBS}:
            job = next(job[1] for job in JOBS if job[0] == new_level)
            try:
                await message.channel.send(f"🎉 {message.author.mention} reached **Level {new_level}**! 🔓 New job unlocked: **{job}**")
            except discord.HTTPException:
                pass


async def setup(bot):
    await bot.add_cog(Games(bot))
