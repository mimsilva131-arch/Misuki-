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

SHOP = {
    "lucky_charm": {"name": "🍀 Lucky Charm", "price": 750, "description": "A collectible economy item."},
    "moon_token": {"name": "🌙 Moon Token", "price": 2500, "description": "A rare Misuki collectible."},
    "golden_paw": {"name": "🐾 Golden Paw", "price": 5000, "description": "A prestige collectible for the Animal Temple."},
}

DAILY_REWARD = (180, 320)
QUESTS = [
    ("work", "💼 Complete 3 work shifts", 3, 300),
    ("messages", "💬 Earn XP from 10 messages", 10, 250),
    ("checkin", "🐾 Complete today's animal check-in", 1, 200),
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
                    daily_at REAL,
                    inventory TEXT,
                    quest_date TEXT,
                    quest_claimed INTEGER NOT NULL DEFAULT 0,
                    daily_work_count INTEGER NOT NULL DEFAULT 0,
                    daily_message_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, user_id)
                )
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(profiles)").fetchall()}
            migrations = {
                "daily_at": "ALTER TABLE profiles ADD COLUMN daily_at REAL",
                "inventory": "ALTER TABLE profiles ADD COLUMN inventory TEXT",
                "quest_date": "ALTER TABLE profiles ADD COLUMN quest_date TEXT",
                "quest_claimed": "ALTER TABLE profiles ADD COLUMN quest_claimed INTEGER NOT NULL DEFAULT 0",
                "daily_work_count": "ALTER TABLE profiles ADD COLUMN daily_work_count INTEGER NOT NULL DEFAULT 0",
                "daily_message_count": "ALTER TABLE profiles ADD COLUMN daily_message_count INTEGER NOT NULL DEFAULT 0",
            }
            for name, sql in migrations.items():
                if name not in columns:
                    db.execute(sql)
            db.commit()

    def _profile(self, guild_id, user_id):
        with self._connect() as db:
            row = db.execute(
                "SELECT guild_id,user_id,xp,balance,level,streak,best_streak,last_streak_date,animal,work_at,blackjack_wins,blackjack_losses,blackjack_draws,daily_at,inventory,quest_date,quest_claimed,daily_work_count,daily_message_count FROM profiles WHERE guild_id=? AND user_id=?",
                (guild_id, user_id)
            ).fetchone()
            if row:
                return dict(zip([
                    "guild_id","user_id","xp","balance","level","streak","best_streak","last_streak_date","animal","work_at","blackjack_wins","blackjack_losses","blackjack_draws","daily_at","inventory","quest_date","quest_claimed","daily_work_count","daily_message_count"
                ], row))
            db.execute("INSERT INTO profiles (guild_id,user_id) VALUES (?,?)", (guild_id,user_id))
            db.commit()
        return self._profile(guild_id, user_id)

    def _update(self, guild_id, user_id, **values):
        if not values:
            return
        allowed = {
            "xp","balance","level","streak","best_streak","last_streak_date","animal",
            "work_at","blackjack_wins","blackjack_losses","blackjack_draws","daily_at","inventory","quest_date","quest_claimed","daily_work_count","daily_message_count"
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


    def _inventory(self, profile):
        try:
            data = json.loads(profile.get("inventory") or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _today(self):
        return datetime.now(timezone.utc).date().isoformat()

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
        today = self._today()
        if p["quest_date"] != today:
            self._update(interaction.guild.id, interaction.user.id, quest_date=today, quest_claimed=0, daily_work_count=0, daily_message_count=0)
            p = self._profile(interaction.guild.id, interaction.user.id)
        self._update(
            interaction.guild.id,
            interaction.user.id,
            balance=p["balance"] + amount,
            work_at=now + cooldown,
            daily_work_count=p["daily_work_count"] + 1
        )
        old_level, new_level = self._add_xp(interaction.guild.id, interaction.user.id, random.randint(12, 24))
        message = f"💼 You worked as **{job[1]}** and earned **{CURRENCY_SHORT} {amount:,}**."
        if new_level > old_level:
            message += f"\n\n🎉 **Level Up!** You reached **Level {new_level}**!"
            unlocked = [name for lvl, name, *_ in JOBS if lvl == new_level]
            if unlocked:
                message += f"\n🔓 New job unlocked: **{unlocked[0]}**"
        await interaction.response.send_message(message)



    @app_commands.command(name="economy", description="Show all Misuki Economy commands.")
    async def economy(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        embed = discord.Embed(
            title="🪙 Misuki Economy",
            description="A virtual economy using Misuki Coins. No real money is involved.",
            color=discord.Color.gold()
        )
        embed.add_field(
            name="💰 Earn",
            value="/daily — daily reward\n/work — work for Coins\n/quests — daily quest\n/claimquest — claim a completed quest",
            inline=False
        )
        embed.add_field(
            name="🎒 Manage",
            value="/balance — balance and level\n/profile — full profile\n/inventory — collectibles\n/pay — send Coins to another member",
            inline=False
        )
        embed.add_field(
            name="🛍️ Spend",
            value="/shop — browse items\n/buy — purchase collectibles",
            inline=False
        )
        embed.add_field(
            name="🐾 Animals",
            value="/checkin — daily animal streak\n/streak — streak status\n/animals — Animal Temple",
            inline=False
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="daily", description="Claim your daily Misuki Coins reward.")
    async def daily(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        now = time.time()
        if p["daily_at"] and now < p["daily_at"]:
            remaining = int(p["daily_at"] - now)
            hours, rem = divmod(remaining, 3600)
            minutes = rem // 60
            await interaction.response.send_message(
                f"⏳ Your daily reward is ready again in **{hours}h {minutes}m**.",
                ephemeral=True
            )
            return
        amount = random.randint(*DAILY_REWARD)
        self._update(interaction.guild.id, interaction.user.id, balance=p["balance"] + amount, daily_at=now + 86400)
        self._add_xp(interaction.guild.id, interaction.user.id, 20)
        await interaction.response.send_message(f"🎁 **Daily reward claimed!** You received **{CURRENCY_SHORT} {amount:,} Misuki Coins**.")

    @app_commands.command(name="profile", description="View your full Misuki Economy profile.")
    async def profile(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        job = self._job_for_level(p["level"])
        inv = self._inventory(p)
        items = [f"{SHOP[k]['name']} ×{v}" for k, v in inv.items() if k in SHOP and v > 0]
        embed = discord.Embed(title=f"👤 {interaction.user.display_name} — Misuki Profile", color=discord.Color.gold())
        embed.add_field(name="🪙 Balance", value=f"{p['balance']:,}", inline=True)
        embed.add_field(name="⭐ Level", value=str(p["level"]), inline=True)
        embed.add_field(name="✨ XP", value=f"{p['xp']:,}", inline=True)
        embed.add_field(name="💼 Job", value=job[1], inline=False)
        embed.add_field(name="🎒 Inventory", value="\\n".join(items) if items else "Empty", inline=False)
        embed.add_field(name="🔥 Animal Streak", value=f"{p['streak']} days (best {p['best_streak']})", inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="shop", description="Browse the Misuki Coin shop.")
    async def shop(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        description = "\\n".join(
            f"**{key}** — {item['name']} — {CURRENCY_SHORT} {item['price']:,}\\n{item['description']}"
            for key, item in SHOP.items()
        )
        embed = discord.Embed(title="🛍️ Misuki Shop", description=description, color=discord.Color.gold())
        embed.set_footer(text="Buy collectibles with Misuki Coins.")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="buy", description="Buy an item with Misuki Coins.")
    @app_commands.describe(item="Shop item ID", quantity="How many to buy")
    async def buy(self, interaction, item: str, quantity: app_commands.Range[int, 1, 10] = 1):
        if not await self._require_channel(interaction, "economy"):
            return
        key = item.lower().strip()
        if key not in SHOP:
            await interaction.response.send_message("❌ Unknown item. Use /shop to see the item IDs.", ephemeral=True)
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        product = SHOP[key]
        cost = product["price"] * quantity
        if p["balance"] < cost:
            await interaction.response.send_message(f"❌ You need {CURRENCY_SHORT} {cost:,} but only have {CURRENCY_SHORT} {p['balance']:,}.", ephemeral=True)
            return
        inv = self._inventory(p)
        inv[key] = int(inv.get(key, 0)) + quantity
        self._update(interaction.guild.id, interaction.user.id, balance=p["balance"] - cost, inventory=json.dumps(inv, separators=(",", ":")))
        await interaction.response.send_message(f"🛍️ Bought {quantity}× {product['name']} for {CURRENCY_SHORT} {cost:,} Misuki Coins.")

    @app_commands.command(name="inventory", description="View your Misuki Economy inventory.")
    async def inventory(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        inv = self._inventory(p)
        lines = [f"{SHOP[k]['name']} × **{v}**" for k, v in inv.items() if k in SHOP and v > 0]
        embed = discord.Embed(title=f"🎒 {interaction.user.display_name}'s Inventory", description="\\n".join(lines) if lines else "Your inventory is empty.", color=discord.Color.blurple())
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="pay", description="Give Misuki Coins to another server member.")
    @app_commands.describe(member="Member to pay", amount="Amount of Misuki Coins")
    async def pay(self, interaction, member: discord.Member, amount: app_commands.Range[int, 1, 1000000]):
        if not await self._require_channel(interaction, "economy"):
            return
        if member.bot or member.id == interaction.user.id:
            await interaction.response.send_message("❌ Choose another server member.", ephemeral=True)
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        if p["balance"] < amount:
            await interaction.response.send_message("❌ You do not have enough Misuki Coins.", ephemeral=True)
            return
        target = self._profile(interaction.guild.id, member.id)
        self._update(interaction.guild.id, interaction.user.id, balance=p["balance"] - amount)
        self._update(interaction.guild.id, member.id, balance=target["balance"] + amount)
        await interaction.response.send_message(f"💸 {interaction.user.mention} sent {CURRENCY_SHORT} {amount:,} to {member.mention}.")

    @app_commands.command(name="quests", description="View your daily Misuki Economy quest.")
    async def quests(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        today = self._today()
        seed = f"{interaction.guild.id}:{interaction.user.id}:{today}"
        key, description, target, reward = QUESTS[sum(ord(c) for c in seed) % len(QUESTS)]
        if p["quest_date"] != today:
            self._update(interaction.guild.id, interaction.user.id, quest_date=today, quest_claimed=0, daily_work_count=0, daily_message_count=0)
            p = self._profile(interaction.guild.id, interaction.user.id)
        progress = p["daily_work_count"] if key == "work" else (p["daily_message_count"] if key == "messages" else (1 if p["last_streak_date"] == today else 0))
        await interaction.response.send_message(f"📜 **Daily Quest**\\n{description}\\nProgress: **{progress}/{target}**\\nReward: {CURRENCY_SHORT} {reward:,}\\nUse /claimquest when complete.")

    @app_commands.command(name="claimquest", description="Claim a completed daily Misuki quest.")
    async def claimquest(self, interaction):
        if not await self._require_channel(interaction, "economy"):
            return
        p = self._profile(interaction.guild.id, interaction.user.id)
        today = self._today()
        if p["quest_date"] != today:
            await interaction.response.send_message("📜 Use /quests first to start today's quest.", ephemeral=True)
            return
        if p["quest_claimed"]:
            await interaction.response.send_message("✅ Today's quest reward has already been claimed.", ephemeral=True)
            return
        seed = f"{interaction.guild.id}:{interaction.user.id}:{today}"
        key, description, target, reward = QUESTS[sum(ord(c) for c in seed) % len(QUESTS)]
        progress = p["daily_work_count"] if key == "work" else (p["daily_message_count"] if key == "messages" else (1 if p["last_streak_date"] == today else 0))
        complete = progress >= target
        if not complete:
            await interaction.response.send_message(f"📜 {description} is not complete yet.", ephemeral=True)
            return
        self._update(interaction.guild.id, interaction.user.id, balance=p["balance"] + reward, quest_claimed=1)
        await interaction.response.send_message(f"🎉 Quest complete! You earned {CURRENCY_SHORT} {reward:,}.")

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
        p = self._profile(message.guild.id, message.author.id)
        today = self._today()
        if p["quest_date"] != today:
            self._update(message.guild.id, message.author.id, quest_date=today, quest_claimed=0, daily_work_count=0, daily_message_count=0)
            p = self._profile(message.guild.id, message.author.id)
        self._update(message.guild.id, message.author.id, daily_message_count=p["daily_message_count"] + 1)
        old_level, new_level = self._add_xp(message.guild.id, message.author.id, random.randint(4, 8))
        if new_level > old_level and new_level in {job[0] for job in JOBS}:
            job = next(job[1] for job in JOBS if job[0] == new_level)
            try:
                await message.channel.send(f"🎉 {message.author.mention} reached **Level {new_level}**! 🔓 New job unlocked: **{job}**")
            except discord.HTTPException:
                pass


async def setup(bot):
    await bot.add_cog(Games(bot))
