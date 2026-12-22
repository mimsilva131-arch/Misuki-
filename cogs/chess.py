import json
import os
import random
import time

import chess
import discord
from discord import app_commands
from discord.ext import commands

from database_manager import get_connection as _failover_get_connection

START_RATING = 300


class MoveModal(discord.ui.Modal, title="Chess Move"):
    move = discord.ui.TextInput(label="Move", placeholder="e2e4 or Nf3", min_length=2, max_length=10)
    def __init__(self, cog, game_id):
        super().__init__()
        self.cog = cog
        self.game_id = game_id
    async def on_submit(self, interaction):
        await self.cog.play_move(interaction, self.game_id, str(self.move.value).strip())


class GameView(discord.ui.View):
    def __init__(self, cog, game_id):
        super().__init__(timeout=None)
        self.cog = cog
        self.game_id = game_id

    @discord.ui.button(label="Move", style=discord.ButtonStyle.primary, emoji="♟️")
    async def move(self, interaction, button):
        game = self.cog._game(self.game_id)
        if not game or interaction.user.id not in {int(game["white_id"]), int(game["black_id"])}:
            return await interaction.response.send_message("❌ You are not a player in this game.", ephemeral=True)
        await interaction.response.send_modal(MoveModal(self.cog, self.game_id))

    @discord.ui.button(label="Refresh", style=discord.ButtonStyle.secondary, emoji="🔄")
    async def refresh(self, interaction, button):
        game = self.cog._game(self.game_id)
        if not game:
            return await interaction.response.send_message("❌ Game not found.", ephemeral=True)
        if interaction.user.id not in {int(game["white_id"]), int(game["black_id"])}:
            return await interaction.response.send_message("❌ You are not a player in this game.", ephemeral=True)
        await self.cog.render_game(interaction, self.game_id, edit=True)

    @discord.ui.button(label="Resign", style=discord.ButtonStyle.danger, emoji="🏳️")
    async def resign(self, interaction, button):
        game = self.cog._game(self.game_id)
        if not game or game["status"] != "active":
            return await interaction.response.send_message("❌ This game is not active.", ephemeral=True)
        if interaction.user.id not in {int(game["white_id"]), int(game["black_id"])}:
            return await interaction.response.send_message("❌ You are not a player in this game.", ephemeral=True)
        await self.cog.resign_game(interaction, self.game_id)


class Chess(commands.GroupCog, group_name="chess", group_description="Play Chess and run Misuki Chess tournaments."):
    def __init__(self, bot):
        self.bot = bot
        self._init_db()

    def _connect(self):
        return _failover_get_connection(application_name="misuki-chess")

    async def cog_app_command_error(self, interaction, error):
        print(f"⚠️ Chess command error: {error}")
        message = "❌ Chess command failed. Please try again."
        if isinstance(error, app_commands.CommandOnCooldown):
            message = "⏳ Please wait a moment and try again."
        elif isinstance(error, app_commands.TransformerError):
            message = "❌ Invalid argument. Select a real server member and use the correct value."
        try:
            await self._send(interaction, content=message, ephemeral=True)
        except Exception as exc:
            print(f"⚠️ Chess error response failed: {exc}")

    def _init_db(self):
        conn = None
        try:
            conn = self._connect()
            with conn.cursor() as cur:
                cur.execute("""CREATE TABLE IF NOT EXISTS chess_players (
                    guild_id BIGINT NOT NULL, user_id BIGINT NOT NULL, rating INTEGER NOT NULL DEFAULT 300,
                    wins INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0, draws INTEGER NOT NULL DEFAULT 0,
                    games INTEGER NOT NULL DEFAULT 0, created_at DOUBLE PRECISION NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
                    PRIMARY KEY (guild_id,user_id))""")
                cur.execute("""CREATE TABLE IF NOT EXISTS chess_games (
                    id BIGSERIAL PRIMARY KEY, guild_id BIGINT NOT NULL, white_id BIGINT NOT NULL, black_id BIGINT NOT NULL,
                    fen TEXT NOT NULL, moves JSONB NOT NULL DEFAULT '[]'::jsonb, status TEXT NOT NULL DEFAULT 'active',
                    result TEXT, winner_id BIGINT, channel_id BIGINT, message_id BIGINT, tournament_id BIGINT,
                    created_at DOUBLE PRECISION NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()), finished_at DOUBLE PRECISION)""")
                cur.execute("""CREATE TABLE IF NOT EXISTS chess_tournaments (
                    id BIGSERIAL PRIMARY KEY, guild_id BIGINT NOT NULL, name TEXT NOT NULL,
                    type TEXT NOT NULL DEFAULT 'single', status TEXT NOT NULL DEFAULT 'registration',
                    max_players INTEGER NOT NULL DEFAULT 8, creator_id BIGINT NOT NULL,
                    players JSONB NOT NULL DEFAULT '[]'::jsonb, winner_id BIGINT,
                    created_at DOUBLE PRECISION NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()))""")
                cur.execute("""CREATE TABLE IF NOT EXISTS chess_tournament_matches (
                    id BIGSERIAL PRIMARY KEY, tournament_id BIGINT NOT NULL, round INTEGER NOT NULL, slot INTEGER NOT NULL,
                    player1_id BIGINT, player2_id BIGINT, game_id BIGINT, winner_id BIGINT,
                    status TEXT NOT NULL DEFAULT 'pending', UNIQUE(tournament_id,round,slot))""")
            conn.commit()
        except Exception as exc:
            print(f"⚠️ Chess database initialization failed: {exc}")
        finally:
            if conn:
                conn.close()

    def _ensure_player(self, guild_id, user_id):
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO chess_players(guild_id,user_id) VALUES(%s,%s) ON CONFLICT DO NOTHING", (guild_id,user_id))
            conn.commit()
        finally:
            conn.close()

    def _player(self, guild_id, user_id):
        self._ensure_player(guild_id,user_id)
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT rating,wins,losses,draws,games FROM chess_players WHERE guild_id=%s AND user_id=%s",(guild_id,user_id))
                r=cur.fetchone()
                return dict(zip(["rating","wins","losses","draws","games"],r))
        finally:
            conn.close()

    def _game(self, game_id):
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id,guild_id,white_id,black_id,fen,moves,status,result,winner_id,channel_id,message_id,tournament_id FROM chess_games WHERE id=%s",(game_id,))
                r=cur.fetchone()
                if not r: return None
                keys=["id","guild_id","white_id","black_id","fen","moves","status","result","winner_id","channel_id","message_id","tournament_id"]
                d=dict(zip(keys,r))
                if isinstance(d["moves"],str): d["moves"]=json.loads(d["moves"])
                return d
        finally:
            conn.close()

    def _board_text(self, board):
        rows=[]
        for rank in range(7,-1,-1):
            cells=[]
            for file in range(8):
                p=board.piece_at(chess.square(file,rank))
                cells.append(p.symbol() if p else "·")
            rows.append(f"**{rank+1}**  "+" ".join(cells))
        rows.append("     a b c d e f g h")
        return "\n".join(rows)

    def _turn_user(self, game, board):
        return int(game["white_id"]) if board.turn == chess.WHITE else int(game["black_id"])

    async def _send(self, interaction, **kwargs):
        if interaction.response.is_done():
            return await interaction.followup.send(**kwargs)
        return await interaction.response.send_message(**kwargs)

    async def render_game(self, interaction, game_id, edit=False):
        game=self._game(game_id)
        if not game: return await self._send(interaction,content="❌ Game not found.",ephemeral=True)
        board=chess.Board(game["fen"])
        embed=discord.Embed(title=f"♟️ Chess Game #{game_id}",description=self._board_text(board),color=discord.Color.blurple())
        embed.add_field(name="White",value=f"<@{game['white_id']}>",inline=True)
        embed.add_field(name="Black",value=f"<@{game['black_id']}>",inline=True)
        if game["status"]=="active":
            embed.add_field(name="Turn",value=f"<@{self._turn_user(game,board)}>",inline=False)
            if board.is_check(): embed.set_footer(text="⚠️ Check!")
        else:
            embed.add_field(name="Result",value=game["result"] or "Finished",inline=False)
        view=GameView(self,game_id) if game["status"]=="active" else None
        if edit and interaction.message:
            return await interaction.response.edit_message(embed=embed,view=view)
        return await self._send(interaction,embed=embed,view=view)

    async def _update_message(self,game):
        if not game or not game["channel_id"] or not game["message_id"]: return
        channel=self.bot.get_channel(int(game["channel_id"]))
        if not channel: return
        try:
            message=await channel.fetch_message(int(game["message_id"]))
            board=chess.Board(game["fen"])
            embed=discord.Embed(title=f"♟️ Chess Game #{game['id']}",description=self._board_text(board),color=discord.Color.blurple())
            embed.add_field(name="White",value=f"<@{game['white_id']}>",inline=True)
            embed.add_field(name="Black",value=f"<@{game['black_id']}>",inline=True)
            if game["status"]=="active":
                embed.add_field(name="Turn",value=f"<@{self._turn_user(game,board)}>",inline=False)
                if board.is_check(): embed.set_footer(text="⚠️ Check!")
            else: embed.add_field(name="Result",value=game["result"] or "Finished",inline=False)
            await message.edit(embed=embed,view=GameView(self,game["id"]) if game["status"]=="active" else None)
        except Exception as exc: print(f"⚠️ Chess message update failed: {exc}")

    async def play_move(self,interaction,game_id,move_text):
        game=self._game(game_id)
        if not game or game["status"]!="active": return await self._send(interaction,content="❌ This game is not active.",ephemeral=True)
        if interaction.user.id not in {int(game["white_id"]),int(game["black_id"])}: return await self._send(interaction,content="❌ You are not a player in this game.",ephemeral=True)
        board=chess.Board(game["fen"])
        if interaction.user.id != self._turn_user(game,board): return await self._send(interaction,content="⏳ It is not your turn.",ephemeral=True)
        try:
            try:
                move=chess.Move.from_uci(move_text)
                if move not in board.legal_moves: raise ValueError
            except Exception:
                move=board.parse_san(move_text)
        except Exception:
            return await self._send(interaction,content="❌ Invalid move. Use e2e4 or SAN such as Nf3.",ephemeral=True)
        san=board.san(move); board.push(move)
        moves=list(game["moves"] or []); moves.append({"san":san,"uci":move.uci(),"user_id":interaction.user.id})
        status="active"; result=None; winner=None
        if board.is_checkmate():
            status="finished"; result=f"Checkmate — <@{interaction.user.id}> wins"; winner=interaction.user.id
        elif board.is_stalemate() or board.is_insufficient_material() or board.is_fivefold_repetition() or board.can_claim_fifty_moves():
            status="finished"; result="Draw"
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("UPDATE chess_games SET fen=%s,moves=%s,status=%s,result=%s,winner_id=%s,finished_at=%s WHERE id=%s",(board.fen(),json.dumps(moves),status,result,winner,time.time() if status!="active" else None,game_id))
            conn.commit()
        finally: conn.close()
        if status!="active":
            await self._finish_stats(game,winner)
            await self._advance_tournament(game_id,winner)
        await self._update_message(self._game(game_id))
        await self._send(interaction,content=f"♟️ {san}" if status=="active" else f"🏁 {result}",ephemeral=True)

    async def _finish_stats(self,game,winner):
        white=int(game["white_id"]); black=int(game["black_id"]); self._ensure_player(game["guild_id"],white); self._ensure_player(game["guild_id"],black)
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                if winner is None:
                    cur.execute("UPDATE chess_players SET draws=draws+1,games=games+1 WHERE guild_id=%s AND user_id IN (%s,%s)",(game["guild_id"],white,black))
                else:
                    loser=black if winner==white else white
                    cur.execute("UPDATE chess_players SET wins=wins+1,games=games+1 WHERE guild_id=%s AND user_id=%s",(game["guild_id"],winner))
                    cur.execute("UPDATE chess_players SET losses=losses+1,games=games+1 WHERE guild_id=%s AND user_id=%s",(game["guild_id"],loser))
                    cur.execute("SELECT rating FROM chess_players WHERE guild_id=%s AND user_id=%s",(game["guild_id"],white)); rw=cur.fetchone()[0]
                    cur.execute("SELECT rating FROM chess_players WHERE guild_id=%s AND user_id=%s",(game["guild_id"],black)); rb=cur.fetchone()[0]
                    ew=1/(1+10**((rb-rw)/400)); sw=1 if winner==white else 0
                    nrw=max(100,round(rw+32*(sw-ew))); nrb=max(100,round(rb+32*((1-sw)-(1-ew))))
                    cur.execute("UPDATE chess_players SET rating=%s WHERE guild_id=%s AND user_id=%s",(nrw,game["guild_id"],white))
                    cur.execute("UPDATE chess_players SET rating=%s WHERE guild_id=%s AND user_id=%s",(nrb,game["guild_id"],black))
            conn.commit()
        finally: conn.close()

    async def resign_game(self,interaction,game_id):
        game=self._game(game_id)
        if not game or game["status"]!="active": return await self._send(interaction,content="❌ This game is not active.",ephemeral=True)
        if interaction.user.id not in {int(game["white_id"]),int(game["black_id"])}: return await self._send(interaction,content="❌ You are not a player in this game.",ephemeral=True)
        winner=int(game["black_id"]) if interaction.user.id==int(game["white_id"]) else int(game["white_id"])
        conn=self._connect()
        try:
            with conn.cursor() as cur: cur.execute("UPDATE chess_games SET status='finished',result=%s,winner_id=%s,finished_at=%s WHERE id=%s",(f"Resignation — <@{winner}> wins",winner,time.time(),game_id))
            conn.commit()
        finally: conn.close()
        await self._finish_stats(game,winner); await self._advance_tournament(game_id,winner)
        await self._update_message(self._game(game_id))
        await self._send(interaction,content="🏳️ You resigned.")

    @app_commands.command(name="challenge",description="Challenge another member to a chess game.")
    async def challenge(self,interaction,opponent:discord.Member):
        if interaction.guild is None:
            return await self._send(interaction,content="❌ This command can only be used in a server.",ephemeral=True)
        if opponent.bot:
            return await self._send(interaction,content="❌ Invalid opponent. Select a real human server member, not a bot.",ephemeral=True)
        if opponent.id == interaction.user.id:
            return await self._send(interaction,content="❌ You cannot challenge yourself. Select another real server member.",ephemeral=True)
        if opponent not in interaction.guild.members:
            return await self._send(interaction,content="❌ Select a real member of this server.",ephemeral=True)
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO chess_games(guild_id,white_id,black_id,fen,moves,channel_id) VALUES(%s,%s,%s,%s,'[]'::jsonb,%s) RETURNING id",(interaction.guild.id,interaction.user.id,opponent.id,chess.STARTING_FEN,interaction.channel_id))
                gid=cur.fetchone()[0]
            conn.commit()
        finally: conn.close()
        self._ensure_player(interaction.guild.id,interaction.user.id); self._ensure_player(interaction.guild.id,opponent.id)
        await self._send(interaction,content=f"♟️ <@{opponent.id}> — <@{interaction.user.id}> challenged you!")
        msg=await self._send(interaction,embed=discord.Embed(title=f"♟️ Chess Game #{gid}",description=self._board_text(chess.Board()),color=discord.Color.blurple()),view=GameView(self,gid))
        if msg:
            conn=self._connect()
            try:
                with conn.cursor() as cur: cur.execute("UPDATE chess_games SET message_id=%s WHERE id=%s",(msg.id,gid))
                conn.commit()
            finally: conn.close()

    @app_commands.command(name="move",description="Make a move in your active chess game.")
    @app_commands.describe(move="e2e4 or SAN such as Nf3",game_id="Optional game ID")
    async def move(self,interaction,move:str,game_id:int|None=None):
        if interaction.guild is None:
            return await self._send(interaction,content="❌ This command can only be used in a server.",ephemeral=True)
        if game_id is None:
            conn=self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT id FROM chess_games WHERE guild_id=%s AND status='active' AND (white_id=%s OR black_id=%s) ORDER BY id DESC LIMIT 1",(interaction.guild.id,interaction.user.id,interaction.user.id))
                    row=cur.fetchone(); game_id=row[0] if row else None
            finally: conn.close()
        if game_id is None: return await self._send(interaction,content="❌ No active chess game.",ephemeral=True)
        await self.play_move(interaction,game_id,move)

    @app_commands.command(name="resign",description="Resign from your active chess game.")
    async def resign(self,interaction,game_id:int|None=None):
        if interaction.guild is None:
            return await self._send(interaction,content="❌ This command can only be used in a server.",ephemeral=True)
        if game_id is None:
            conn=self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT id FROM chess_games WHERE guild_id=%s AND status='active' AND (white_id=%s OR black_id=%s) ORDER BY id DESC LIMIT 1",(interaction.guild.id,interaction.user.id,interaction.user.id))
                    row=cur.fetchone(); game_id=row[0] if row else None
            finally: conn.close()
        if game_id is None: return await self._send(interaction,content="❌ No active chess game.",ephemeral=True)
        await self.resign_game(interaction,game_id)

    @app_commands.command(name="profile",description="View your Misuki Chess profile.")
    async def profile(self,interaction):
        if interaction.guild is None:
            return await self._send(interaction,content="❌ This command can only be used in a server.",ephemeral=True)
        p=self._player(interaction.guild.id,interaction.user.id)
        e=discord.Embed(title=f"♟️ {interaction.user.display_name} — Chess",color=discord.Color.blurple())
        e.add_field(name="Rating",value=f"**{p['rating']}**",inline=True); e.add_field(name="Record",value=f"{p['wins']}W · {p['draws']}D · {p['losses']}L",inline=True); e.add_field(name="Games",value=str(p["games"]),inline=True)
        await self._send(interaction,embed=e)

    @app_commands.command(name="leaderboard",description="Show the server Chess leaderboard.")
    async def leaderboard(self,interaction):
        if interaction.guild is None:
            return await self._send(interaction,content="❌ This command can only be used in a server.",ephemeral=True)
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id,rating,wins,losses,draws FROM chess_players WHERE guild_id=%s ORDER BY rating DESC,wins DESC LIMIT 20",(interaction.guild.id,)); rows=cur.fetchall()
        finally: conn.close()
        lines=[f"**{i}.** <@{uid}> — **{r}** · {w}W/{l}L/{d}D" for i,(uid,r,w,l,d) in enumerate(rows,1)]
        await self._send(interaction,embed=discord.Embed(title="♟️ Chess Leaderboard",description="\n".join(lines) or "No players yet.",color=discord.Color.gold()))

    @app_commands.command(name="tournament",description="Create, join, start or view a Chess tournament.")
    @app_commands.describe(action="create, join, start or bracket",name="Tournament name",max_players="Maximum players",tournament_id="Tournament ID")
    @app_commands.choices(action=[app_commands.Choice(name="Create",value="create"),app_commands.Choice(name="Join",value="join"),app_commands.Choice(name="Start",value="start"),app_commands.Choice(name="Bracket",value="bracket")])
    async def tournament(self,interaction,action:str,name:str="Misuki Chess Cup",max_players:app_commands.Range[int,2,32]=8,tournament_id:int|None=None):
        if interaction.guild is None:
            return await self._send(interaction,content="❌ This command can only be used in a server.",ephemeral=True)
        if interaction.guild is None: return await self._send(interaction,content="❌ Server only.",ephemeral=True)
        if action=="create":
            conn=self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO chess_tournaments(guild_id,name,max_players,creator_id,players) VALUES(%s,%s,%s,%s,%s) RETURNING id",(interaction.guild.id,name,max_players,interaction.user.id,json.dumps([interaction.user.id]))); tid=cur.fetchone()[0]
                conn.commit()
            finally: conn.close()
            return await self._send(interaction,embed=discord.Embed(title="🏆 Misuki Chess Tournament",description=f"**{name}**\nID: **{tid}**\nPlayers: **1/{max_players}**\n🟢 Registration open",color=discord.Color.gold()))
        if tournament_id is None: return await self._send(interaction,content="❌ Provide a tournament ID.",ephemeral=True)
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT name,max_players,players,status,creator_id FROM chess_tournaments WHERE id=%s AND guild_id=%s",(tournament_id,interaction.guild.id)); row=cur.fetchone()
                if not row: return await self._send(interaction,content="❌ Tournament not found.",ephemeral=True)
                tname,maxp,players,status,creator=row; players=players if isinstance(players,list) else json.loads(players or "[]")
                if action=="join":
                    if status!="registration" or len(players)>=maxp: return await self._send(interaction,content="❌ Registration is closed or full.",ephemeral=True)
                    if interaction.user.id not in [int(x) for x in players]: players.append(interaction.user.id); cur.execute("UPDATE chess_tournaments SET players=%s WHERE id=%s",(json.dumps(players),tournament_id)); conn.commit()
                    return await self._send(interaction,content=f"♟️ <@{interaction.user.id}> joined **{tname}**. Players: **{len(players)}/{maxp}**.")
                if action=="start":
                    if int(creator)!=interaction.user.id: return await self._send(interaction,content="❌ Only the creator can start it.",ephemeral=True)
                    if status!="registration" or len(players)<2: return await self._send(interaction,content="❌ Need at least 2 players.",ephemeral=True)
                    random.shuffle(players); cur.execute("UPDATE chess_tournaments SET status='active',players=%s WHERE id=%s",(json.dumps(players),tournament_id)); conn.commit()
            if action=="start":
                await self._start_round(tournament_id,interaction.guild.id,players,interaction.channel_id,1)
                return await self._send(interaction,content=f"🏆 **{tname}** started with **{len(players)} players**!")
            if action=="bracket":
                return await self._show_bracket(interaction,tournament_id)
        finally:
            conn.close()

    async def _start_round(self,tid,guild_id,players,channel_id,round_no):
        pairs=[(players[i],players[i+1] if i+1<len(players) else None) for i in range(0,len(players),2)]
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                for slot,(p1,p2) in enumerate(pairs):
                    if p2 is None:
                        cur.execute("INSERT INTO chess_tournament_matches(tournament_id,round,slot,player1_id,player2_id,winner_id,status) VALUES(%s,%s,%s,%s,NULL,%s,'bye')",(tid,round_no,slot,p1,p1))
                    else:
                        cur.execute("INSERT INTO chess_tournament_matches(tournament_id,round,slot,player1_id,player2_id,status) VALUES(%s,%s,%s,%s,%s,'pending')",(tid,round_no,slot,p1,p2))
            conn.commit()
        finally: conn.close()
        for p1,p2 in pairs:
            if p2 is None: continue
            await self._make_tournament_game(tid,guild_id,channel_id,p1,p2,round_no)

    async def _make_tournament_game(self,tid,guild_id,channel_id,p1,p2,round_no):
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO chess_games(guild_id,white_id,black_id,fen,moves,channel_id,tournament_id) VALUES(%s,%s,%s,%s,'[]'::jsonb,%s,%s) RETURNING id",(guild_id,p1,p2,chess.STARTING_FEN,channel_id,tid)); gid=cur.fetchone()[0]
                cur.execute("UPDATE chess_tournament_matches SET game_id=%s,status='active' WHERE tournament_id=%s AND round=%s AND player1_id=%s AND player2_id=%s",(gid,tid,round_no,p1,p2)); conn.commit()
        finally: conn.close()
        channel=self.bot.get_channel(channel_id)
        if channel:
            msg=await channel.send(f"♟️ Tournament match: <@{p1}> vs <@{p2}>",view=GameView(self,gid))
            conn=self._connect()
            try:
                with conn.cursor() as cur: cur.execute("UPDATE chess_games SET message_id=%s WHERE id=%s",(msg.id,gid)); conn.commit()
            finally: conn.close()

    async def _advance_tournament(self,game_id,winner_id):
        game=self._game(game_id); tid=game.get("tournament_id") if game else None
        if not tid: return
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT tournament_id,round,slot FROM chess_tournament_matches WHERE game_id=%s",(game_id,)); m=cur.fetchone()
                if not m: return
                tid,round_no,slot=m
                cur.execute("UPDATE chess_tournament_matches SET winner_id=%s,status='finished' WHERE game_id=%s",(winner_id,game_id))
                cur.execute("SELECT player1_id,player2_id,winner_id FROM chess_tournament_matches WHERE tournament_id=%s AND round=%s ORDER BY slot",(tid,round_no)); rows=cur.fetchall()
                if any(r[2] is None for r in rows): conn.commit(); return
                winners=[r[2] for r in rows if r[2]]
                if len(winners)==1:
                    cur.execute("UPDATE chess_tournaments SET status='finished',winner_id=%s WHERE id=%s",(winners[0],tid)); conn.commit(); return
                next_round=round_no+1
                guild_id=game["guild_id"]; channel_id=game["channel_id"]
                for i in range(0,len(winners),2):
                    p1=winners[i]; p2=winners[i+1] if i+1<len(winners) else None
                    cur.execute("INSERT INTO chess_tournament_matches(tournament_id,round,slot,player1_id,player2_id,winner_id,status) VALUES(%s,%s,%s,%s,%s,%s,%s)",(tid,next_round,i//2,p1,p2,p1 if p2 is None else None,"bye" if p2 is None else "pending"))
                conn.commit()
            # New games are created after the transaction, avoiding nested DB writes.
            conn2=self._connect()
            try:
                with conn2.cursor() as cur:
                    cur.execute("SELECT player1_id,player2_id FROM chess_tournament_matches WHERE tournament_id=%s AND round=%s AND status='pending'",(tid,next_round)); pairs=cur.fetchall()
            finally: conn2.close()
            for p1,p2 in pairs:
                await self._make_tournament_game(tid,guild_id,channel_id,p1,p2,next_round)
        finally: conn.close()

    async def _show_bracket(self,interaction,tid):
        conn=self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT name,status,winner_id FROM chess_tournaments WHERE id=%s AND guild_id=%s",(tid,interaction.guild.id)); t=cur.fetchone()
                cur.execute("SELECT round,slot,player1_id,player2_id,winner_id,status FROM chess_tournament_matches WHERE tournament_id=%s ORDER BY round,slot",(tid,)); rows=cur.fetchall()
        finally: conn.close()
        if not t: return await self._send(interaction,content="❌ Tournament not found.",ephemeral=True)
        lines=[f"**Status:** {t[1]}"]
        if t[2]: lines.append(f"🏆 Winner: <@{t[2]}>")
        for r,s,p1,p2,w,status in rows:
            a=f"<@{p1}>" if p1 else "TBD"; b=f"<@{p2}>" if p2 else "BYE"
            mark=f" → <@{w}>" if w else ""
            lines.append(f"R{r}.{s+1}: {a} vs {b} ({status}){mark}")
        await self._send(interaction,embed=discord.Embed(title=f"🏆 {t[0]} — Bracket",description="\n".join(lines),color=discord.Color.gold()))

    @app_commands.command(name="help",description="Show Misuki Chess commands.")
    async def help(self,interaction):
        e=discord.Embed(title="♟️ Misuki Chess",description="Play games, build your rating and run server tournaments.",color=discord.Color.blurple())
        e.add_field(name="Games",value="/chess challenge @player\n/chess move e2e4\n/chess resign\n/chess profile",inline=False)
        e.add_field(name="Rankings",value="/chess leaderboard",inline=False)
        e.add_field(name="Tournaments",value="/chess tournament create\n/chess tournament join\n/chess tournament start\n/chess tournament bracket",inline=False)
        await self._send(interaction,embed=e)


async def setup(bot):
    await bot.add_cog(Chess(bot))
