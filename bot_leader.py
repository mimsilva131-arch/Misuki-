"""Cross-instance Discord bot lease.

The lease lives on the independent Supabase fallback database so both a
Render instance and an emergency instance consult the same coordination
store. If the coordination store cannot be reached, the bot refuses to start:
running two bot instances is less safe than temporarily having no bot.
"""
from __future__ import annotations
import asyncio
import os
import time
import uuid
from contextlib import suppress
from database_manager import _connect_fallback

LEASE_TABLE = "misuki_failover_bot_leader"
INSTANCE_ID = f"{os.getenv('MISUKI_RUNTIME_NAME', 'misuki')}-{uuid.uuid4().hex}"
LEASE_SECONDS = max(30, int(os.getenv("MISUKI_BOT_LEASE_SECONDS", "90")))
RENEW_SECONDS = max(10, min(LEASE_SECONDS // 3, int(os.getenv("MISUKI_BOT_LEASE_RENEW_SECONDS", "25"))))

class BotLeaderLease:
    def __init__(self):
        self.instance_id = INSTANCE_ID
        self._lost = asyncio.Event()
        self._stop = asyncio.Event()
        self._task = None

    def _ensure_table(self, conn):
        with conn.cursor() as cur:
            cur.execute(f"""CREATE TABLE IF NOT EXISTS {LEASE_TABLE} (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                instance_id TEXT NOT NULL,
                lease_until DOUBLE PRECISION NOT NULL,
                updated_at DOUBLE PRECISION NOT NULL
            )""")
        conn.commit()

    def _acquire_once(self):
        with _connect_fallback("misuki-bot-leader") as conn:
            self._ensure_table(conn)
            now, until = time.time(), time.time() + LEASE_SECONDS
            with conn.cursor() as cur:
                cur.execute(f"""
                    INSERT INTO {LEASE_TABLE} (id, instance_id, lease_until, updated_at)
                    VALUES (1, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE
                    SET instance_id=EXCLUDED.instance_id,
                        lease_until=EXCLUDED.lease_until,
                        updated_at=EXCLUDED.updated_at
                    WHERE {LEASE_TABLE}.lease_until < %s
                       OR {LEASE_TABLE}.instance_id = %s
                    RETURNING instance_id
                """, (self.instance_id, until, now, now, self.instance_id))
                row = cur.fetchone()
            conn.commit()
            return bool(row and row[0] == self.instance_id)

    def _renew_once(self):
        with _connect_fallback("misuki-bot-leader-renew") as conn:
            now, until = time.time(), time.time() + LEASE_SECONDS
            with conn.cursor() as cur:
                cur.execute(f"""
                    UPDATE {LEASE_TABLE}
                    SET lease_until=%s, updated_at=%s
                    WHERE id=1 AND instance_id=%s AND lease_until >= %s
                    RETURNING instance_id
                """, (until, now, self.instance_id, now))
                row = cur.fetchone()
            conn.commit()
            return bool(row and row[0] == self.instance_id)

    async def acquire(self):
        try:
            acquired = await asyncio.to_thread(self._acquire_once)
        except Exception as exc:
            raise RuntimeError("Bot leader lease unavailable; refusing to start to prevent split-brain.") from exc
        if not acquired:
            raise RuntimeError("Another Misuki bot instance currently owns the leader lease.")

    async def _renew_loop(self):
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=RENEW_SECONDS)
                break
            except asyncio.TimeoutError:
                pass
            try:
                renewed = await asyncio.to_thread(self._renew_once)
            except Exception as exc:
                print(f"🛑 Bot leader lease could not be renewed: {type(exc).__name__}: {exc}", flush=True)
                self._lost.set()
                break
            if not renewed:
                print("🛑 Misuki bot leader lease was lost; shutting down this instance.", flush=True)
                self._lost.set()
                break

    async def start(self):
        await self.acquire()
        self._task = asyncio.create_task(self._renew_loop(), name="misuki-bot-leader-lease")
        print(f"👑 Misuki bot leader lease acquired: {self.instance_id}", flush=True)

    async def stop(self):
        self._stop.set()
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        try:
            await asyncio.to_thread(self._release_once)
        except Exception:
            pass

    def _release_once(self):
        with _connect_fallback("misuki-bot-leader-release") as conn:
            with conn.cursor() as cur:
                cur.execute(f"DELETE FROM {LEASE_TABLE} WHERE id=1 AND instance_id=%s", (self.instance_id,))
            conn.commit()

    async def wait_until_lost(self):
        await self._lost.wait()
