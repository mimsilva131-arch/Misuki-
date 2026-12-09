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
CURRENCY = "Misuki Coins"
COIN = "🪙"

SAVINGS_APR = 0.06
LOAN_APR = 0.12
INTEREST_PERIOD = 86400

STOCKS = {
    "MSK": ("Misuki Corp", 120.0, 0.045, 0.012),
    "LUNA": ("Luna Systems", 85.0, 0.065, 0.008),
    "NOVA": ("Nova Energy", 210.0, 0.055, 0.018),
    "PAW": ("Paw Industries", 55.0, 0.085, 0.005),
    "ORBX": ("Orbital Exchange", 340.0, 0.110, 0.002),
}


class Bank(commands.Cog):
    """Simulated Misuki banking and investment system."""

    def __init__(self, bot):
        self.bot = bot
        os.makedirs(DATA_DIR, exist_ok=True)
        self._init_db()

    def _connect(self):
        return sqlite3.connect(DATABASE)

    def _channel_setting(self, guild_id, setting):
        try:
            config = self.bot.get_cog("Config")
            if config:
                return config.get_channel_value(guild_id, setting)
        except Exception:
            pass
        return None

    async def _allowed(self, interaction):
        if interaction.guild is None:
            return False
        all_channel = self._channel_setting(interaction.guild.id, "games_all_channel_id")
        economy_channel = self._channel_setting(interaction.guild.id, "games_economy_channel_id")
        if all_channel is None and economy_channel is None:
            return True
        if interaction.channel_id in {x for x in (all_channel, economy_channel) if x}:
            return True
        await interaction.response.send_message(
            "🏦 Banking and investments are configured for another channel by the server administrator.",
            ephemeral=True,
        )
        return False

    def _init_db(self):
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS bank_accounts (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    savings INTEGER NOT NULL DEFAULT 0,
                    loan INTEGER NOT NULL DEFAULT 0,
                    credit_score INTEGER NOT NULL DEFAULT 650,
                    last_interest REAL,
                    PRIMARY KEY (guild_id, user_id)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS market (
                    guild_id INTEGER NOT NULL,
                    symbol TEXT NOT NULL,
                    price REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (guild_id, symbol)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS holdings (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    symbol TEXT NOT NULL,
                    shares INTEGER NOT NULL DEFAULT 0,
                    avg_price REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, user_id, symbol)
                )
            """)
            db.commit()

    def _profile(self, guild_id, user_id):
        with self._connect() as db:
            row = db.execute(
                "SELECT balance FROM profiles WHERE guild_id=? AND user_id=?",
                (guild_id, user_id),
            ).fetchone()
            if row:
                return int(row[0] or 0)
            db.execute("INSERT INTO profiles (guild_id,user_id) VALUES (?,?)", (guild_id, user_id))
            db.commit()
            return 0

    def _set_balance(self, guild_id, user_id, balance):
        with self._connect() as db:
            db.execute(
                "UPDATE profiles SET balance=? WHERE guild_id=? AND user_id=?",
                (int(balance), guild_id, user_id),
            )
            db.commit()

    def _bank(self, guild_id, user_id):
        with self._connect() as db:
            row = db.execute(
                "SELECT savings,loan,credit_score,last_interest FROM bank_accounts WHERE guild_id=? AND user_id=?",
                (guild_id, user_id),
            ).fetchone()
            if row:
                return dict(zip(("savings","loan","credit_score","last_interest"), row))
            now = time.time()
            db.execute(
                "INSERT INTO bank_accounts (guild_id,user_id,last_interest) VALUES (?,?,?)",
                (guild_id, user_id, now),
            )
            db.commit()
            return {"savings": 0, "loan": 0, "credit_score": 650, "last_interest": now}

    def _update_bank(self, guild_id, user_id, **values):
        allowed = {"savings", "loan", "credit_score", "last_interest"}
        values = {k: v for k, v in values.items() if k in allowed}
        if not values:
            return
        sql = ", ".join(f"{k}=?" for k in values)
        with self._connect() as db:
            db.execute(
                f"UPDATE bank_accounts SET {sql} WHERE guild_id=? AND user_id=?",
                (*values.values(), guild_id, user_id),
            )
            db.commit()

    def _accrue(self, guild_id, user_id):
        b = self._bank(guild_id, user_id)
        now = time.time()
        last = float(b["last_interest"] or now)
        periods = int((now - last) // INTEREST_PERIOD)
        if periods <= 0:
            return b
        savings_interest = int(b["savings"] * SAVINGS_APR / 365 * periods)
        loan_interest = int(b["loan"] * LOAN_APR / 365 * periods)
        credit = max(300, min(850, b["credit_score"] + (2 if savings_interest else 0) - (3 if loan_interest else 0)))
        self._update_bank(
            guild_id,
            user_id,
            savings=b["savings"] + savings_interest,
            loan=b["loan"] + loan_interest,
            credit_score=credit,
            last_interest=last + periods * INTEREST_PERIOD,
        )
        return self._bank(guild_id, user_id)

    def _market(self, guild_id):
        now = time.time()
        with self._connect() as db:
            for symbol, data in STOCKS.items():
                name, initial, volatility, dividend = data
                row = db.execute(
                    "SELECT price,updated_at FROM market WHERE guild_id=? AND symbol=?",
                    (guild_id, symbol),
                ).fetchone()
                if not row:
                    db.execute(
                        "INSERT INTO market (guild_id,symbol,price,updated_at) VALUES (?,?,?,?)",
                        (guild_id, symbol, initial, now),
                    )
                    continue
                price, updated = row
                steps = int((now - updated) // 180)
                if steps > 0:
                    for _ in range(min(steps, 20)):
                        price = max(5.0, price * (1 + random.gauss(0, volatility)))
                    db.execute(
                        "UPDATE market SET price=?,updated_at=? WHERE guild_id=? AND symbol=?",
                        (price, now, guild_id, symbol),
                    )
            db.commit()
            rows = db.execute("SELECT symbol,price FROM market WHERE guild_id=?", (guild_id,)).fetchall()
        return dict(rows)

    def _price(self, guild_id, symbol):
        return self._market(guild_id).get(symbol)

    @app_commands.command(name="bank", description="Open your Misuki Bank account.")
    async def bank(self, interaction):
        if not await self._allowed(interaction):
            return
        balance = self._profile(interaction.guild.id, interaction.user.id)
        b = self._accrue(interaction.guild.id, interaction.user.id)
        embed = discord.Embed(title="🏦 Misuki Bank", description="A simulated banking system using Misuki Coins.", color=discord.Color.blue())
        embed.add_field(name="💳 Current account", value=f"{COIN} {balance:,}", inline=True)
        embed.add_field(name="🏦 Savings", value=f"{COIN} {b['savings']:,}", inline=True)
        embed.add_field(name="💸 Outstanding loan", value=f"{COIN} {b['loan']:,}", inline=True)
        embed.add_field(name="📈 Savings APY", value=f"{SAVINGS_APR*100:.1f}%", inline=True)
        embed.add_field(name="📉 Loan APR", value=f"{LOAN_APR*100:.1f}%", inline=True)
        embed.add_field(name="⭐ Credit score", value=str(b["credit_score"]), inline=True)
        embed.set_footer(text="Fictional game economy — no real money or financial products.")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="deposit", description="Deposit Misuki Coins into savings.")
    async def deposit(self, interaction, amount: app_commands.Range[int,1,100000000]):
        if not await self._allowed(interaction):
            return
        balance = self._profile(interaction.guild.id, interaction.user.id)
        b = self._accrue(interaction.guild.id, interaction.user.id)
        if balance < amount:
            await interaction.response.send_message("❌ Insufficient available Coins.", ephemeral=True)
            return
        self._set_balance(interaction.guild.id, interaction.user.id, balance - amount)
        self._update_bank(interaction.guild.id, interaction.user.id, savings=b["savings"] + amount)
        await interaction.response.send_message(f"🏦 Deposited {COIN} {amount:,}. It now earns simulated interest.")

    @app_commands.command(name="withdraw", description="Withdraw Misuki Coins from savings.")
    async def withdraw(self, interaction, amount: app_commands.Range[int,1,100000000]):
        if not await self._allowed(interaction):
            return
        balance = self._profile(interaction.guild.id, interaction.user.id)
        b = self._accrue(interaction.guild.id, interaction.user.id)
        if b["savings"] < amount:
            await interaction.response.send_message("❌ Insufficient savings.", ephemeral=True)
            return
        self._set_balance(interaction.guild.id, interaction.user.id, balance + amount)
        self._update_bank(interaction.guild.id, interaction.user.id, savings=b["savings"] - amount)
        await interaction.response.send_message(f"🏦 Withdrew {COIN} {amount:,} from savings.")

    @app_commands.command(name="loan", description="Take a simulated bank loan.")
    async def loan(self, interaction, amount: app_commands.Range[int,100,100000]):
        if not await self._allowed(interaction):
            return
        b = self._accrue(interaction.guild.id, interaction.user.id)
        if b["loan"] > 0:
            await interaction.response.send_message("❌ Repay your existing loan before taking another one.", ephemeral=True)
            return
        limit = max(1000, b["credit_score"] * 10)
        if amount > limit:
            await interaction.response.send_message(f"❌ Your simulated credit limit is {COIN} {limit:,}.", ephemeral=True)
            return
        balance = self._profile(interaction.guild.id, interaction.user.id)
        self._set_balance(interaction.guild.id, interaction.user.id, balance + amount)
        self._update_bank(interaction.guild.id, interaction.user.id, loan=amount, last_interest=time.time())
        await interaction.response.send_message(f"🏦 Loan approved: {COIN} {amount:,} at {LOAN_APR*100:.1f}% simulated APR.")

    @app_commands.command(name="repay", description="Repay your simulated bank loan.")
    async def repay(self, interaction, amount: app_commands.Range[int,1,100000000]):
        if not await self._allowed(interaction):
            return
        balance = self._profile(interaction.guild.id, interaction.user.id)
        b = self._accrue(interaction.guild.id, interaction.user.id)
        if b["loan"] <= 0:
            await interaction.response.send_message("✅ You have no outstanding loan.", ephemeral=True)
            return
        payment = min(amount, b["loan"])
        if balance < payment:
            await interaction.response.send_message("❌ Insufficient available Coins.", ephemeral=True)
            return
        remaining = b["loan"] - payment
        credit = min(850, b["credit_score"] + (5 if remaining == 0 else 1))
        self._set_balance(interaction.guild.id, interaction.user.id, balance - payment)
        self._update_bank(interaction.guild.id, interaction.user.id, loan=remaining, credit_score=credit)
        await interaction.response.send_message(f"💳 Paid {COIN} {payment:,}. Remaining debt: {COIN} {remaining:,}.")

    @app_commands.command(name="stocks", description="View the simulated Misuki stock exchange.")
    async def stocks(self, interaction):
        if not await self._allowed(interaction):
            return
        market = self._market(interaction.guild.id)
        lines = []
        for symbol, (name, initial, volatility, dividend) in STOCKS.items():
            lines.append(f"**{symbol}** — {name} — {COIN} {market[symbol]:,.2f} — dividend {dividend*100:.1f}%")
        embed = discord.Embed(title="📈 Misuki Stock Exchange", description="Fictional market with simulated volatility.", color=discord.Color.green())
        embed.add_field(name="Listed companies", value="\n".join(lines), inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="buyshares", description="Buy fictional shares with Misuki Coins.")
    async def buyshares(self, interaction, symbol: str, shares: app_commands.Range[int,1,10000]):
        if not await self._allowed(interaction):
            return
        symbol = symbol.upper().strip()
        if symbol not in STOCKS:
            await interaction.response.send_message("❌ Unknown stock symbol. Use /stocks.", ephemeral=True)
            return
        price = self._price(interaction.guild.id, symbol)
        balance = self._profile(interaction.guild.id, interaction.user.id)
        cost = int(price * shares)
        if balance < cost:
            await interaction.response.send_message("❌ Insufficient available Coins.", ephemeral=True)
            return
        with self._connect() as db:
            row = db.execute("SELECT shares,avg_price FROM holdings WHERE guild_id=? AND user_id=? AND symbol=?", (interaction.guild.id,interaction.user.id,symbol)).fetchone()
            old_shares, old_avg = row if row else (0,0)
            total = old_shares + shares
            avg = ((old_shares * old_avg) + (shares * price)) / total
            db.execute("INSERT OR REPLACE INTO holdings VALUES (?,?,?,?,?)", (interaction.guild.id,interaction.user.id,symbol,total,avg))
            db.commit()
        self._set_balance(interaction.guild.id, interaction.user.id, balance - cost)
        await interaction.response.send_message(f"📈 Bought {shares}× {symbol} for {COIN} {cost:,}.")

    @app_commands.command(name="sellshares", description="Sell fictional shares.")
    async def sellshares(self, interaction, symbol: str, shares: app_commands.Range[int,1,10000]):
        if not await self._allowed(interaction):
            return
        symbol = symbol.upper().strip()
        if symbol not in STOCKS:
            await interaction.response.send_message("❌ Unknown stock symbol. Use /stocks.", ephemeral=True)
            return
        price = self._price(interaction.guild.id, symbol)
        with self._connect() as db:
            row = db.execute("SELECT shares FROM holdings WHERE guild_id=? AND user_id=? AND symbol=?", (interaction.guild.id,interaction.user.id,symbol)).fetchone()
            owned = int(row[0]) if row else 0
            if owned < shares:
                await interaction.response.send_message("❌ You do not own that many shares.", ephemeral=True)
                return
            remaining = owned - shares
            if remaining:
                db.execute("UPDATE holdings SET shares=? WHERE guild_id=? AND user_id=? AND symbol=?", (remaining,interaction.guild.id,interaction.user.id,symbol))
            else:
                db.execute("DELETE FROM holdings WHERE guild_id=? AND user_id=? AND symbol=?", (interaction.guild.id,interaction.user.id,symbol))
            db.commit()
        proceeds = int(price * shares)
        balance = self._profile(interaction.guild.id, interaction.user.id)
        self._set_balance(interaction.guild.id, interaction.user.id, balance + proceeds)
        await interaction.response.send_message(f"📉 Sold {shares}× {symbol} for {COIN} {proceeds:,}.")

    @app_commands.command(name="portfolio", description="View your fictional investment portfolio.")
    async def portfolio(self, interaction):
        if not await self._allowed(interaction):
            return
        market = self._market(interaction.guild.id)
        with self._connect() as db:
            rows = db.execute("SELECT symbol,shares,avg_price FROM holdings WHERE guild_id=? AND user_id=? AND shares>0", (interaction.guild.id,interaction.user.id)).fetchall()
        if not rows:
            await interaction.response.send_message("📊 Your portfolio is empty. Use /stocks to explore the market.")
            return
        lines = []
        total = 0
        for symbol, shares, avg in rows:
            value = int(market.get(symbol, 0) * shares)
            change = (market.get(symbol, 0) - avg) * shares
            total += value
            sign = "+" if change >= 0 else ""
            lines.append(f"**{symbol}** — {shares} shares — {COIN} {value:,} ({sign}{change:,.0f})")
        embed = discord.Embed(title="📊 Investment Portfolio", description="\n".join(lines), color=discord.Color.green())
        embed.add_field(name="Market value", value=f"{COIN} {total:,}", inline=False)
        embed.set_footer(text="Fictional securities for the Misuki game.")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="bankstatement", description="View your simulated financial statement.")
    async def bankstatement(self, interaction):
        if not await self._allowed(interaction):
            return
        balance = self._profile(interaction.guild.id, interaction.user.id)
        b = self._accrue(interaction.guild.id, interaction.user.id)
        market = self._market(interaction.guild.id)
        with self._connect() as db:
            rows = db.execute("SELECT symbol,shares FROM holdings WHERE guild_id=? AND user_id=? AND shares>0", (interaction.guild.id,interaction.user.id)).fetchall()
        investments = sum(int(market.get(symbol,0)*shares) for symbol,shares in rows)
        net = balance + b["savings"] + investments - b["loan"]
        embed = discord.Embed(title="🧾 Misuki Financial Statement", color=discord.Color.blue())
        embed.add_field(name="Available", value=f"{COIN} {balance:,}", inline=True)
        embed.add_field(name="Savings", value=f"{COIN} {b['savings']:,}", inline=True)
        embed.add_field(name="Investments", value=f"{COIN} {investments:,}", inline=True)
        embed.add_field(name="Debt", value=f"{COIN} {b['loan']:,}", inline=True)
        embed.add_field(name="Net worth", value=f"{COIN} {net:,}", inline=True)
        embed.add_field(name="Credit score", value=str(b["credit_score"]), inline=True)
        await interaction.response.send_message(embed=embed)


async def setup(bot):
    await bot.add_cog(Bank(bot))
