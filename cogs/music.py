# =========================================================
# MISUKI - MUSIC
# =========================================================

import asyncio
import ctypes.util
import json
import os
import random
import re
import time
import requests
import shlex
import subprocess
from dataclasses import dataclass, field
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
import imageio_ffmpeg
import yt_dlp

YTDL_OPTIONS = {
    # Prefer the highest-quality audio-only stream while avoiding video.
    "format": "bestaudio[acodec!=none]/bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "source_address": "0.0.0.0",
    "socket_timeout": 8,
    "retries": 1,
    "fragment_retries": 1,
    "extractor_retries": 1,
    "skip_unavailable_fragments": True,
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}

@dataclass
class Track:
    title: str
    webpage_url: str
    stream_url: str
    duration: Optional[int] = None
    requester_id: Optional[int] = None
    http_headers: dict[str, str] = field(default_factory=dict)
    alternatives: list["Track"] = field(default_factory=list)

@dataclass
class GuildPlayer:
    queue: list[Track] = field(default_factory=list)
    current: Optional[Track] = None
    voice: Optional[discord.VoiceClient] = None
    loop: bool = False
    volume: float = 1.0
    source_wrapper: Optional[discord.PCMVolumeTransformer] = None
    app_playing: bool = False
    app_paused: bool = False
    last_activity: float = field(default_factory=lambda: asyncio.get_running_loop().time())

class Music(commands.Cog):
    """In-memory music player. It does not use PostgreSQL."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.players: dict[int, GuildPlayer] = {}
        self._extract_lock = asyncio.Lock()
        self.ffmpeg_executable = imageio_ffmpeg.get_ffmpeg_exe()
        self.idle_timeout = 60.0
        self._idle_task = asyncio.create_task(self._idle_disconnect_loop())
        self.opus_library = self._load_opus()
        self.data_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
        self.remote_commands_dir = os.path.join(self.data_dir, "music_commands")
        self.remote_state_file = os.path.join(self.data_dir, "music_state.json")
        os.makedirs(self.remote_commands_dir, exist_ok=True)
        self._remote_task = asyncio.create_task(self._remote_control_loop())

        print(
            f"🎵 Music cog loaded. FFmpeg={self.ffmpeg_executable!r}, "
            f"opus_loaded={discord.opus.is_loaded()}, opus_library={self.opus_library!r}"
        )

    @staticmethod
    def _load_opus() -> Optional[str]:
        if discord.opus.is_loaded():
            return "already-loaded"

        candidates = [
            ctypes.util.find_library("opus"),
            "libopus.so.0",
            "libopus.so",
            "/usr/lib/x86_64-linux-gnu/libopus.so.0",
            "/usr/lib/aarch64-linux-gnu/libopus.so.0",
        ]

        seen = set()
        for candidate in candidates:
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            try:
                discord.opus.load_opus(candidate)
                print(f"🎵 Loaded Discord Opus library: {candidate}")
                return candidate
            except Exception as error:
                print(f"⚠️ Could not load Opus library {candidate!r}: {error}")

        print("❌ No system Opus library could be loaded by discord.py.")
        return None

    async def _idle_disconnect_loop(self):
        """Leave voice automatically when there is no active playback/queue."""
        try:
            while True:
                await asyncio.sleep(10)
                now = asyncio.get_running_loop().time()
                for guild_id, player in list(self.players.items()):
                    voice = player.voice
                    if voice is None or not voice.is_connected():
                        continue
                    # Active playback, pause, loop or queued tracks count as use.
                    if voice.is_playing() or voice.is_paused() or player.current is not None or player.queue:
                        player.last_activity = now
                        continue
                    if now - player.last_activity < self.idle_timeout:
                        continue
                    print(f"👋 Leaving idle voice channel in guild {guild_id} after {int(self.idle_timeout)}s without playback or queued tracks.")
                    try:
                        await voice.disconnect()
                    except Exception as error:
                        print(f"⚠️ Could not disconnect idle voice client in guild {guild_id}: {type(error).__name__}: {error}")
                    player.voice = None
                    player.current = None
                    player.queue.clear()
                    player.loop = False
                    player.last_activity = now
        except asyncio.CancelledError:
            return


    def _write_remote_state(self):
        state = {"updated_at": time.time(), "guilds": {}}
        for guild_id, player in self.players.items():
            voice = player.voice
            current = player.current
            state["guilds"][str(guild_id)] = {
                "playing": bool((voice and voice.is_connected() and voice.is_playing()) or player.app_playing),
                "paused": bool((voice and voice.is_connected() and voice.is_paused()) or player.app_paused),
                "loop": bool(player.loop),
                "volume": round(float(player.volume) * 100),
                "voice_channel_id": getattr(getattr(voice, "channel", None), "id", None),
                "voice_channel_name": getattr(getattr(voice, "channel", None), "name", None),
                "current": {
                    "title": current.title,
                    "url": current.webpage_url,
                    "duration": current.duration,
                    "requester_id": current.requester_id,
                    # Kept server-side so the standalone app can stream the
                    # resolved audio without exposing the upstream URL in its API.
                    "stream_url": current.stream_url,
                    "http_headers": current.http_headers,
                } if current else None,
                "queue": [
                    {"title": t.title, "url": t.webpage_url, "duration": t.duration, "requester_id": t.requester_id}
                    for t in player.queue[:50]
                ],
            }
        temporary = self.remote_state_file + ".tmp"
        try:
            with open(temporary, "w", encoding="utf-8") as file:
                json.dump(state, file, ensure_ascii=False)
            os.replace(temporary, self.remote_state_file)
        except Exception as error:
            print(f"⚠️ Could not write music state: {error}")

    async def _remote_control_loop(self):
        try:
            while True:
                await asyncio.sleep(0.35)
                for filename in list(os.listdir(self.remote_commands_dir)):
                    if not filename.endswith(".json"):
                        continue
                    path = os.path.join(self.remote_commands_dir, filename)
                    try:
                        with open(path, "r", encoding="utf-8") as file:
                            command = json.load(file)
                        os.remove(path)
                        await self._handle_remote_command(command)
                    except FileNotFoundError:
                        continue
                    except Exception as error:
                        print(f"⚠️ Remote music command failed: {type(error).__name__}: {error}")
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                self._write_remote_state()
        except asyncio.CancelledError:
            return

    async def _ensure_voice_for_member(self, guild: discord.Guild, member: discord.Member):
        if member.voice is None or member.voice.channel is None:
            raise RuntimeError("Join a voice channel first.")
        channel = member.voice.channel
        player = self.player_for(guild.id)
        if guild.voice_client is not None:
            voice = guild.voice_client
            player.voice = voice
            if voice.channel != channel:
                raise RuntimeError("Misuki is already in another voice channel.")
        else:
            player.voice = await channel.connect()
        return player

    async def _handle_remote_command(self, command: dict):
        try:
            guild_id = int(command.get("guild_id"))
            user_id = int(command.get("user_id"))
        except (TypeError, ValueError):
            return
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return
        member = guild.get_member(user_id)
        if member is None:
            return
        action = str(command.get("action") or "").lower().strip()
        player = self.player_for(guild_id)
        try:
            if action == "play_app":
                query = str(command.get("query") or "").strip()
                if not query:
                    raise RuntimeError("Enter a song name or supported audio URL.")
                track = await self._extract(query)
                track.requester_id = user_id
                player.last_activity = asyncio.get_running_loop().time()
                if player.current is None:
                    player.current = track
                    player.app_playing = True
                    player.app_paused = False
                else:
                    player.queue.append(track)
                return
            if action == "play":
                player = await self._ensure_voice_for_member(guild, member)
                query = str(command.get("query") or "").strip()
                if not query:
                    raise RuntimeError("Enter a song name or supported audio URL.")
                track = await self._extract(query)
                track.requester_id = user_id
                player.last_activity = asyncio.get_running_loop().time()
                was_playing = player.voice is not None and player.voice.is_playing()
                if player.current is None and not was_playing:
                    dave_ok, dave_reason = await self._wait_for_dave(player)
                    if not dave_ok:
                        raise RuntimeError(dave_reason)
                    player.queue.insert(0, track)
                    if not await self._play_next(guild_id):
                        player.current = None
                        raise RuntimeError("The track was found but playback could not be started.")
                    started, reason = await self._wait_for_playback(player)
                    if not started:
                        raise RuntimeError(reason)
                else:
                    player.queue.append(track)
                return
            if action == "refresh":
                if not player.current:
                    raise RuntimeError("Nothing is currently playing.")
                source_url = player.current.webpage_url
                refreshed = await self._extract(source_url)
                refreshed.requester_id = player.current.requester_id
                player.current = refreshed
                player.last_activity = asyncio.get_running_loop().time()
                print(f"🎵 Refreshed app audio stream for {refreshed.title!r}")
                return
            if action in {"pause", "resume", "skip", "stop", "loop", "shuffle", "leave"}:
                if action == "pause" and player.app_playing:
                    player.app_playing = False
                    player.app_paused = True
                    player.last_activity = asyncio.get_running_loop().time()
                    return
                if action == "resume" and player.app_paused:
                    player.app_playing = True
                    player.app_paused = False
                    player.last_activity = asyncio.get_running_loop().time()
                    return
                if action == "skip" and (player.app_playing or player.app_paused):
                    if player.queue:
                        player.current = player.queue.pop(0)
                        player.app_playing = True
                        player.app_paused = False
                    else:
                        player.current = None
                        player.app_playing = False
                        player.app_paused = False
                    player.last_activity = asyncio.get_running_loop().time()
                    return
                if action in {"stop", "leave"} and (player.app_playing or player.app_paused):
                    player.queue.clear()
                    player.current = None
                    player.app_playing = False
                    player.app_paused = False
                    player.loop = False
                    player.last_activity = asyncio.get_running_loop().time()
                    return
                if action == "pause":
                    if not player.voice or not player.voice.is_playing():
                        raise RuntimeError("Nothing is currently playing.")
                    player.voice.pause()
                elif action == "resume":
                    if not player.voice or not player.voice.is_paused():
                        raise RuntimeError("Playback is not paused.")
                    player.voice.resume()
                elif action == "skip":
                    if not player.voice or not (player.voice.is_playing() or player.voice.is_paused()):
                        raise RuntimeError("Nothing is currently playing.")
                    player.loop = False
                    player.current = None
                    player.voice.stop()
                elif action == "stop":
                    player.queue.clear()
                    player.current = None
                    player.loop = False
                    if player.voice and (player.voice.is_playing() or player.voice.is_paused()):
                        player.voice.stop()
                    player.source_wrapper = None
                elif action == "loop":
                    if not player.current:
                        raise RuntimeError("Nothing is currently playing.")
                    player.loop = not player.loop
                elif action == "shuffle":
                    random.shuffle(player.queue)
                elif action == "leave":
                    player.queue.clear()
                    player.current = None
                    player.loop = False
                    if player.voice:
                        await player.voice.disconnect()
                    player.voice = None
                player.last_activity = asyncio.get_running_loop().time()
                return
            if action == "remove":
                index = int(command.get("index")) - 1
                if index < 0 or index >= len(player.queue):
                    raise RuntimeError("That queue position does not exist.")
                player.queue.pop(index)
                player.last_activity = asyncio.get_running_loop().time()
                return
            if action == "volume":
                volume = max(0.0, min(2.0, float(command.get("volume")) / 100.0))
                player.volume = volume
                if player.source_wrapper is not None:
                    player.source_wrapper.volume = volume
                player.last_activity = asyncio.get_running_loop().time()
        except Exception as error:
            print(f"⚠️ Remote music action '{action}' failed in guild {guild_id}: {error}")

    def player_for(self, guild_id: int) -> GuildPlayer:
        return self.players.setdefault(guild_id, GuildPlayer())

    @staticmethod
    def _normalize_search_text(value: str) -> str:
        value = value.lower()
        value = re.sub(r"[^a-z0-9À-ÿ]+", " ", value)
        return re.sub(r"\s+", " ", value).strip()

    @classmethod
    def _score_soundcloud_result(cls, query: str, candidate: dict) -> int:
        wanted = cls._normalize_search_text(query)
        title = cls._normalize_search_text(str(candidate.get("title") or ""))
        if not wanted or not title:
            return -1
        wanted_tokens = [token for token in wanted.split() if len(token) > 1]
        title_tokens = set(title.split())
        score = sum(8 for token in wanted_tokens if token in title_tokens)
        if title == wanted:
            score += 100
        elif wanted in title:
            score += 45
        artist = cls._normalize_search_text(str(candidate.get("artist") or candidate.get("uploader") or ""))
        if artist and artist in wanted:
            score += 15
        for marker, penalty in (
            ("cover",18),("remix",12),("sped up",10),("slowed",10),
            ("live",8),("karaoke",20),("instrumental",8),("nightcore",12)
        ):
            if marker not in wanted and marker in title:
                score -= penalty
        return score

    @staticmethod
    def _safe_headers(headers: dict[str, str]) -> dict[str, str]:
        allowed = {"user-agent", "referer", "origin", "accept", "accept-language"}
        return {
            str(key): str(value)
            for key, value in headers.items()
            if str(key).lower() in allowed and value
        }

    def _make_track(self, resolved: dict, fallback_title: str, fallback_url: str) -> Track:
        stream_url = resolved.get("url")
        if not stream_url:
            formats = resolved.get("formats") or []
            audio_formats = [
                item for item in formats
                if item.get("url") and item.get("acodec") != "none"
            ]
            if audio_formats:
                stream_url = audio_formats[-1]["url"]
        if not stream_url:
            raise RuntimeError("No playable audio stream")
        return Track(
            title=str(resolved.get("title") or fallback_title),
            webpage_url=str(resolved.get("webpage_url") or fallback_url),
            stream_url=str(stream_url),
            duration=resolved.get("duration"),
            http_headers=self._safe_headers(resolved.get("http_headers") or {}),
        )

    async def _extract_soundcloud(self, query: str) -> Track:
        loop = asyncio.get_running_loop()

        def extract():
            search_options = dict(YTDL_OPTIONS)
            search_options["extract_flat"] = True
            with yt_dlp.YoutubeDL(search_options) as search_ytdl:
                info = search_ytdl.extract_info(f"scsearch10:{query}", download=False)

            entries = [entry for entry in (info.get("entries") or []) if entry]
            if not entries:
                raise RuntimeError("No SoundCloud results")

            ranked = sorted(
                entries,
                key=lambda entry: self._score_soundcloud_result(query, entry),
                reverse=True,
            )

            tracks: list[Track] = []
            errors = []
            drm_skipped = 0

            with yt_dlp.YoutubeDL(YTDL_OPTIONS) as ytdl:
                # Resolve only a small number of the best matches. Resolving ten
                # complete streams made /play unnecessarily slow; alternatives are
                # kept for reliability when the selected stream fails.
                for candidate in ranked[:3]:
                    title = str(candidate.get("title") or "Unknown track")
                    webpage_url = str(candidate.get("webpage_url") or candidate.get("url") or "")
                    try:
                        resolved = ytdl.extract_info(webpage_url, download=False)
                        track = self._make_track(resolved, title, webpage_url)
                        tracks.append(track)
                        print(f"🎵 Resolved playable SoundCloud result: {track.title!r}")
                    except Exception as error:
                        error_text = str(error)
                        if "drm" in error_text.lower() or "protected" in error_text.lower():
                            drm_skipped += 1
                            print(f"⚠️ Skipping DRM-protected SoundCloud result: {title!r}")
                        else:
                            errors.append(f"{title}: {type(error).__name__}: {error}")

            if not tracks:
                if drm_skipped:
                    errors.insert(0, f"{drm_skipped} DRM-protected SoundCloud result(s) skipped")
                raise RuntimeError(
                    f"No playable SoundCloud result for '{query}': "
                    f"{' | '.join(errors) if errors else 'no playable results'}"
                )

            selected = tracks[0]
            selected.alternatives = tracks[1:]
            print(
                f"🎵 Selected SoundCloud result: {selected.title!r} "
                f"(fallbacks={len(selected.alternatives)})"
            )
            return selected

        return await loop.run_in_executor(None, extract)

    async def _extract_archive(self, query: str) -> Track:
        loop = asyncio.get_running_loop()

        def extract():
            params = {
                "q": f"title:({query}) OR description:({query})",
                "fl[]": ["identifier", "title", "description"],
                "rows": 5,
                "page": 1,
                "output": "json",
            }
            response = requests.get(
                "https://archive.org/advancedsearch.php",
                params=params,
                timeout=10,
            )
            response.raise_for_status()
            docs = response.json().get("response", {}).get("docs", [])

            with yt_dlp.YoutubeDL(YTDL_OPTIONS) as ytdl:
                last_error = None
                for doc in docs:
                    identifier = doc.get("identifier")
                    if not identifier:
                        continue
                    try:
                        info = ytdl.extract_info(
                            f"https://archive.org/details/{identifier}",
                            download=False,
                        )
                        return self._make_track(
                            info,
                            str(doc.get("title") or "Unknown track"),
                            f"https://archive.org/details/{identifier}",
                        )
                    except Exception as error:
                        last_error = error

            raise RuntimeError(
                f"No playable Internet Archive result: {last_error or 'no results'}"
            )

        return await loop.run_in_executor(None, extract)

    async def _extract(self, query: str) -> Track:
        search_query = query.strip()
        if not search_query:
            raise RuntimeError("Empty music query")

        async with self._extract_lock:
            if search_query.startswith(("http://", "https://")):
                if "youtube.com" in search_query.lower() or "youtu.be" in search_query.lower():
                    raise RuntimeError("YouTube is not supported by Misuki's music player")

                loop = asyncio.get_running_loop()

                def extract_url():
                    with yt_dlp.YoutubeDL(YTDL_OPTIONS) as ytdl:
                        info = ytdl.extract_info(search_query, download=False)
                        return self._make_track(info, "Unknown track", search_query)

                return await loop.run_in_executor(None, extract_url)

            errors = []
            try:
                return await self._extract_soundcloud(search_query)
            except Exception as error:
                errors.append(f"SoundCloud: {error}")

            try:
                return await self._extract_archive(search_query)
            except Exception as error:
                errors.append(f"Internet Archive: {error}")

            raise RuntimeError(" | ".join(errors))

    async def _start_track(self, guild_id: int, track: Track) -> tuple[bool, str]:
        player = self.players.get(guild_id)
        if player is None or player.voice is None or not player.voice.is_connected():
            return False, "Discord voice connection was lost."

        voice = player.voice
        ffmpeg_options = dict(FFMPEG_OPTIONS)

        safe_headers = self._safe_headers(track.http_headers)
        if safe_headers:
            header_lines = "".join(
                f"{key}: {value}\r\n" for key, value in safe_headers.items()
            )
            ffmpeg_options["before_options"] = (
                f"-headers {shlex.quote(header_lines)} "
                + ffmpeg_options["before_options"]
            )

        print(
            f"🎵 Starting stream in guild {guild_id}: "
            f"title={track.title!r}, source={track.webpage_url!r}, "
            f"headers={list(safe_headers.keys())!r}, "
            f"voice_connected={voice.is_connected()}, "
            f"voice_channel={getattr(getattr(voice, 'channel', None), 'id', None)}, "
            f"opus_loaded={discord.opus.is_loaded()}"
        )

        try:
            if not discord.opus.is_loaded():
                return False, "Discord Opus encoder is not available on this host."

            source = discord.FFmpegPCMAudio(
                track.stream_url,
                executable=self.ffmpeg_executable,
                stderr=subprocess.PIPE,
                **ffmpeg_options,
            )
            wrapped_source = discord.PCMVolumeTransformer(source, volume=player.volume)
            player.source_wrapper = wrapped_source
            voice.play(wrapped_source, after=lambda error: self._after_playback(guild_id, error))
        except Exception as error:
            print(
                f"❌ Could not start music in guild {guild_id}: "
                f"{type(error).__name__}: {error}"
            )
            return False, f"{type(error).__name__}: {error}"

        await asyncio.sleep(1.5)

        process = getattr(source, "process", None)
        if process is not None and process.poll() is not None:
            stderr_text = ""
            try:
                stderr_text = (process.stderr.read() or b"").decode(
                    "utf-8", errors="replace"
                ).strip()
            except Exception:
                pass
            if stderr_text:
                safe_error = stderr_text[-1200:]
                print(f"❌ FFmpeg exited immediately for {track.title!r}: {safe_error}")
                return False, f"FFmpeg exited: {safe_error}"

            print(f"❌ FFmpeg exited immediately for {track.title!r} without diagnostics.")
            return False, "FFmpeg exited before audio could start."

        if not voice.is_connected():
            print(f"❌ Voice connection disappeared while starting {track.title!r}.")
            return False, "Discord voice connection was lost while starting audio."

        if not voice.is_playing():
            print(f"❌ FFmpeg/Discord did not enter playback for {track.title!r}.")
            return False, "FFmpeg did not start producing audio."

        print(
            f"🔊 Voice playback active: connected={voice.is_connected()} "
            f"playing={voice.is_playing()} paused={voice.is_paused()} "
            f"opus_loaded={discord.opus.is_loaded()}"
        )
        return True, ""

    def _after_playback(self, guild_id: int, error):
        player = self.players.get(guild_id)
        if player is None:
            return

        player.source_wrapper = None
        if error:
            print(
                f"⚠️ Music playback error in guild {guild_id}: "
                f"{type(error).__name__}: {error}"
            )

        # The callback runs on discord.py's audio thread. Always hand queue
        # advancement back to the bot loop, and let _play_next own the current
        # track state. This is especially important for /skip, where stop()
        # triggers this callback.
        future = asyncio.run_coroutine_threadsafe(
            self._play_next(guild_id),
            self.bot.loop,
        )
        try:
            future.result(timeout=30)
        except Exception as callback_error:
            print(
                f"⚠️ Could not continue music queue in guild {guild_id}: "
                f"{type(callback_error).__name__}: {callback_error}"
            )

    async def _play_next(self, guild_id: int) -> bool:
        player = self.players.get(guild_id)
        if player is None or player.voice is None or not player.voice.is_connected():
            return False

        # Do not rely on the caller clearing current first. The same transition
        # is used by natural track completion and by /skip.
        if player.current is not None and player.loop:
            track = player.current
        elif player.queue:
            track = player.queue.pop(0)
            player.current = track
        else:
            player.current = None
            return False

        candidates = [track] + list(track.alternatives)

        for index, candidate in enumerate(candidates):
            ok, reason = await self._start_track(guild_id, candidate)
            if ok:
                if candidate is not track:
                    player.current = candidate
                print(
                    f"🎵 Audio playback started with candidate "
                    f"{index + 1}/{len(candidates)}: {candidate.title!r}"
                )
                return True

            print(
                f"⚠️ Audio candidate failed ({index + 1}/{len(candidates)}): "
                f"{candidate.title!r} -> {reason}"
            )
            if player.voice and (player.voice.is_playing() or player.voice.is_paused()):
                player.voice.stop()

        player.current = None
        return False

    async def _wait_for_dave(self, player: GuildPlayer, timeout: float = 12.0) -> tuple[bool, str]:
        if player.voice is None or not player.voice.is_connected():
            return False, "Discord voice connection was lost."

        connection = getattr(player.voice, "_connection", None)
        if connection is None:
            return False, "Discord voice connection state is unavailable."

        started = asyncio.get_running_loop().time()
        while asyncio.get_running_loop().time() - started < timeout:
            if not player.voice.is_connected():
                return False, "Discord voice connection was lost."

            if getattr(connection, "dave_protocol_version", 0) == 0:
                await asyncio.sleep(0.2)
                continue

            if getattr(connection, "can_encrypt", False):
                print(
                    f"🔐 DAVE ready: protocol={getattr(connection, 'dave_protocol_version', None)!r} "
                    f"privacy_code={getattr(player.voice, 'voice_privacy_code', None)!r}"
                )
                return True, ""

            await asyncio.sleep(0.25)

        print(
            f"❌ DAVE did not become ready: protocol={getattr(connection, 'dave_protocol_version', None)!r} "
            f"session={getattr(connection, 'dave_session', None)!r} "
            f"ready={getattr(getattr(connection, 'dave_session', None), 'ready', None)!r}"
        )
        return False, "Discord DAVE encryption session did not become ready."

    async def _wait_for_playback(self, player: GuildPlayer, timeout: float = 2.0) -> tuple[bool, str]:
        started = asyncio.get_running_loop().time()
        while asyncio.get_running_loop().time() - started < timeout:
            if player.voice is None or not player.voice.is_connected():
                return False, "Discord voice connection was lost."
            if player.voice.is_playing():
                return True, ""
            await asyncio.sleep(0.2)
        return False, "FFmpeg did not start producing audio within the timeout."

    async def _ensure_voice(self, interaction: discord.Interaction) -> Optional[GuildPlayer]:
        if interaction.guild is None:
            await interaction.followup.send("❌ This command can only be used inside a server.", ephemeral=True)
            return None

        member = interaction.user
        if not isinstance(member, discord.Member) or member.voice is None or member.voice.channel is None:
            await interaction.followup.send("🎧 Join a voice channel first.", ephemeral=True)
            return None

        channel = member.voice.channel
        player = self.player_for(interaction.guild.id)

        if interaction.guild.voice_client is not None:
            voice = interaction.guild.voice_client
            player.voice = voice
            if voice.channel != channel:
                await interaction.followup.send("❌ I am already playing in another voice channel.", ephemeral=True)
                return None
        else:
            try:
                player.voice = await channel.connect()
            except Exception as error:
                print(f"⚠️ Could not join voice channel: {type(error).__name__}: {error}")
                await interaction.followup.send("❌ I could not join your voice channel.", ephemeral=True)
                return None

        return player

    @staticmethod
    def _format_duration(seconds: Optional[int]) -> str:
        if seconds is None:
            return "Live"
        seconds = max(0, int(seconds))
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"

    @app_commands.command(name="play", description="Play a song or add it to the music queue.")
    @app_commands.describe(query="A song name, SoundCloud/Internet Archive URL, or direct audio URL.")
    async def play(self, interaction: discord.Interaction, query: str):
        await interaction.response.defer()
        player = await self._ensure_voice(interaction)
        if player is None:
            return

        try:
            track = await self._extract(query)
        except Exception as error:
            print(f"⚠️ Music search failed: {type(error).__name__}: {error}")
            await interaction.followup.send(
                "❌ I could not find or load that track. Try a different song name or URL.",
                ephemeral=True,
            )
            return

        track.requester_id = interaction.user.id
        player.last_activity = asyncio.get_running_loop().time()
        was_playing = player.voice is not None and player.voice.is_playing()

        if player.current is None and not was_playing:
            dave_ok, dave_reason = await self._wait_for_dave(player)
            if not dave_ok:
                await interaction.followup.send(
                    f"❌ Discord voice encryption is not ready. {dave_reason}",
                    ephemeral=True,
                )
                return

            player.queue.insert(0, track)
            started = await self._play_next(interaction.guild.id)
            if not started:
                player.current = None
                await interaction.followup.send(
                    "❌ I found the track, but none of the available audio streams could be started. "
                    "Try another result or URL.",
                    ephemeral=True,
                )
                return

            playback_started, reason = await self._wait_for_playback(player)
            if not playback_started:
                if player.voice and (player.voice.is_playing() or player.voice.is_paused()):
                    player.voice.stop()
                player.current = None
                print(
                    f"❌ Music playback startup failed in guild "
                    f"{interaction.guild.id}: {reason}"
                )
                await interaction.followup.send(
                    f"❌ I found the track, but playback could not be started. {reason}",
                    ephemeral=True,
                )
                return

            embed = discord.Embed(
                title="🎵 Now Playing",
                description=f"[{player.current.title}]({player.current.webpage_url})",
                color=discord.Color.blurple(),
            )
            embed.add_field(
                name="Duration",
                value=self._format_duration(player.current.duration),
            )
            await interaction.followup.send(embed=embed)
            return

        player.queue.append(track)
        player.last_activity = asyncio.get_running_loop().time()
        position = len(player.queue)
        embed = discord.Embed(
            title="➕ Added to Queue",
            description=f"[{track.title}]({track.webpage_url})",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="Position", value=str(position))
        embed.add_field(name="Duration", value=self._format_duration(track.duration))
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="voicetest", description="Test Discord voice audio without using an online music source.")
    async def voicetest(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        player = await self._ensure_voice(interaction)
        if player is None or player.voice is None:
            return

        if player.voice.is_playing() or player.voice.is_paused():
            player.voice.stop()

        test_source = None
        try:
            dave_ok, dave_reason = await self._wait_for_dave(player)
            if not dave_ok:
                await interaction.followup.send(
                    f"❌ Discord voice encryption is not ready. {dave_reason}",
                    ephemeral=True,
                )
                return

            test_source = discord.FFmpegPCMAudio(
                "sine=frequency=880:sample_rate=48000:duration=12",
                executable=self.ffmpeg_executable,
                before_options="-f lavfi",
                options="-vn",
                stderr=subprocess.PIPE,
            )
            player.voice.play(
                test_source,
                after=lambda error: print(
                    f"🎵 Voice test finished: {type(error).__name__}: {error}" if error
                    else "🎵 Voice test finished successfully."
                ),
            )
            await asyncio.sleep(1.5)

            process = getattr(test_source, "process", None)
            if process is not None and process.poll() is not None:
                stderr_text = ""
                try:
                    stderr_text = (process.stderr.read() or b"").decode("utf-8", errors="replace").strip()
                except Exception:
                    pass
                print(f"❌ Voice test FFmpeg exited: {stderr_text[-1200:] or 'no diagnostics'}")
                await interaction.followup.send("❌ The voice test also failed in FFmpeg. I will use the logs to locate the problem.", ephemeral=True)
                return

            if not player.voice.is_playing():
                await interaction.followup.send("❌ The voice test started, but Discord did not begin playback.", ephemeral=True)
                return

            connection = getattr(player.voice, "_connection", None)
            dave_session = getattr(connection, "dave_session", None)
            print(
                f"🔬 Voice test active: connected={player.voice.is_connected()} "
                f"playing={player.voice.is_playing()} opus_loaded={discord.opus.is_loaded()} "
                f"endpoint={getattr(player.voice, 'endpoint', None)!r} "
                f"mode={getattr(player.voice, 'mode', None)!r} "
                f"ssrc={getattr(player.voice, 'ssrc', None)!r} "
                f"dave_protocol={getattr(connection, 'dave_protocol_version', None)!r} "
                f"dave_ready={getattr(dave_session, 'ready', None)!r} "
                f"can_encrypt={getattr(connection, 'can_encrypt', None)!r}"
            )
            print(
                f"🔬 Voice transport: secret_key_len={len(getattr(player.voice, 'secret_key', []) or [])} "
                f"voice_privacy_code={getattr(player.voice, 'voice_privacy_code', None)!r}"
            )
            await interaction.followup.send("🔊 Teste de voz iniciado durante 12 segundos.", ephemeral=True)
        except Exception as error:
            print(f"❌ Voice test failed: {type(error).__name__}: {error}")
            await interaction.followup.send(f"❌ O teste de voz falhou: {type(error).__name__}: {error}", ephemeral=True)

    @app_commands.command(name="pause", description="Pause the current track.")
    async def pause(self, interaction: discord.Interaction):
        player = self.players.get(interaction.guild.id) if interaction.guild else None
        if not player or not player.voice or not player.voice.is_playing():
            await interaction.response.send_message("❌ Nothing is currently playing.", ephemeral=True)
            return
        player.voice.pause()
        player.last_activity = asyncio.get_running_loop().time()
        await interaction.response.send_message("⏸️ Playback paused.")

    @app_commands.command(name="resume", description="Resume the current track.")
    async def resume(self, interaction: discord.Interaction):
        player = self.players.get(interaction.guild.id) if interaction.guild else None
        if not player or not player.voice or not player.voice.is_paused():
            await interaction.response.send_message("❌ Playback is not paused.", ephemeral=True)
            return
        player.voice.resume()
        player.last_activity = asyncio.get_running_loop().time()
        await interaction.response.send_message("▶️ Playback resumed.")

    @app_commands.command(name="skip", description="Skip the current track.")
    async def skip(self, interaction: discord.Interaction):
        player = self.players.get(interaction.guild.id) if interaction.guild else None
        if not player or not player.voice or not (player.voice.is_playing() or player.voice.is_paused()):
            await interaction.response.send_message("❌ Nothing is currently playing.", ephemeral=True)
            return
        player.loop = False
        # stop() invokes the audio callback, which advances the queue. Do not
        # clear current here; _play_next will atomically replace it with the
        # next queued track.
        player.voice.stop()
        player.last_activity = asyncio.get_running_loop().time()
        await interaction.response.send_message("⏭️ Track skipped.")

    @app_commands.command(name="stop", description="Stop playback and clear the queue.")
    async def stop(self, interaction: discord.Interaction):
        player = self.players.get(interaction.guild.id) if interaction.guild else None
        if not player or not player.voice:
            await interaction.response.send_message("❌ The music player is not active.", ephemeral=True)
            return
        player.queue.clear()
        player.current = None
        player.loop = False
        player.last_activity = asyncio.get_running_loop().time()
        if player.voice.is_playing() or player.voice.is_paused():
            player.voice.stop()
        await interaction.response.send_message("⏹️ Playback stopped and the queue was cleared.")

    @app_commands.command(name="queue", description="Show the current music queue.")
    async def queue(self, interaction: discord.Interaction):
        player = self.players.get(interaction.guild.id) if interaction.guild else None
        if not player or (player.current is None and not player.queue):
            await interaction.response.send_message("🎵 The music queue is empty.", ephemeral=True)
            return
        lines = []
        if player.current:
            lines.append(f"**Now:** [{player.current.title}]({player.current.webpage_url})")
        for index, track in enumerate(player.queue[:10], 1):
            lines.append(f"{index}. [{track.title}]({track.webpage_url})")
        if len(player.queue) > 10:
            lines.append(f"… and {len(player.queue) - 10} more.")
        embed = discord.Embed(
            title="🎵 Music Queue",
            description="\n".join(lines),
            color=discord.Color.blurple(),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="nowplaying", description="Show the current track.")
    async def nowplaying(self, interaction: discord.Interaction):
        player = self.players.get(interaction.guild.id) if interaction.guild else None
        if not player or not player.current:
            await interaction.response.send_message("🎵 Nothing is currently playing.", ephemeral=True)
            return
        track = player.current
        embed = discord.Embed(
            title="🎵 Now Playing",
            description=f"[{track.title}]({track.webpage_url})",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="Duration", value=self._format_duration(track.duration))
        embed.add_field(name="Loop", value="On" if player.loop else "Off")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="loop", description="Toggle looping for the current track.")
    async def loop(self, interaction: discord.Interaction):
        player = self.players.get(interaction.guild.id) if interaction.guild else None
        if not player or not player.current:
            await interaction.response.send_message("❌ Nothing is currently playing.", ephemeral=True)
            return
        player.loop = not player.loop
        await interaction.response.send_message("🔁 Loop enabled." if player.loop else "➡️ Loop disabled.")

    @app_commands.command(name="leave", description="Disconnect Misuki from the voice channel.")
    async def leave(self, interaction: discord.Interaction):
        player = self.players.get(interaction.guild.id) if interaction.guild else None
        if not player or not player.voice:
            await interaction.response.send_message("❌ I am not in a voice channel.", ephemeral=True)
            return
        player.queue.clear()
        player.current = None
        player.loop = False
        await player.voice.disconnect()
        player.voice = None
        player.last_activity = asyncio.get_running_loop().time()
        await interaction.response.send_message("👋 Left the voice channel.")

    async def cog_unload(self):
        if self._idle_task:
            self._idle_task.cancel()
        if self._remote_task:
            self._remote_task.cancel()
        for player in self.players.values():
            if player.voice:
                try:
                    await player.voice.disconnect(force=True)
                except Exception:
                    pass

async def setup(bot: commands.Bot):
    await bot.add_cog(Music(bot))
