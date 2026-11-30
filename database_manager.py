"""Central PostgreSQL failover manager for Misuki.

Neon remains the primary database.  A Supabase PostgreSQL connection can be
configured as the emergency database with SUPABASE_DB_URL.

This module deliberately does not run periodic backups.  Backup/journal
orchestration is only entered when a real primary failure is detected.
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager

import psycopg2
from dotenv import load_dotenv

load_dotenv(override=False)

PRIMARY_URL = (os.getenv("DATABASE_URL") or "").strip()
FALLBACK_URL = (
    os.getenv("SUPABASE_DB_URL")
    or os.getenv("DATABASE_FALLBACK_URL")
    or ""
).strip()

_HEALTH_TTL = float(os.getenv("DATABASE_FAILOVER_HEALTH_TTL", "5"))
_FAILURE_THRESHOLD = max(1, int(os.getenv("DATABASE_FAILOVER_FAILURE_THRESHOLD", "1")))

print(f"🛟 Database fallback configured: {bool(FALLBACK_URL)}")

_lock = threading.RLock()
_state = {
    "active": "primary",
    "consecutive_failures": 0,
    "last_primary_ok": 0.0,
    "last_primary_failure": 0.0,
    "emergency_started": 0.0,
    "generation": "A",
}


def fallback_configured() -> bool:
    return bool(FALLBACK_URL)


def status() -> dict:
    with _lock:
        return {
            "active": _state["active"],
            "fallback_configured": fallback_configured(),
            "consecutive_failures": _state["consecutive_failures"],
            "last_primary_ok": _state["last_primary_ok"],
            "last_primary_failure": _state["last_primary_failure"],
            "emergency_started": _state["emergency_started"],
            "generation": _state["generation"],
        }


def _connect(url: str, *, application_name: str = "misuki-db"):
    if not url:
        raise RuntimeError("Database connection string is not configured.")
    return psycopg2.connect(
        url,
        sslmode="require",
        connect_timeout=int(os.getenv("DATABASE_CONNECT_TIMEOUT", "5")),
        application_name=application_name,
    )


def check_primary() -> bool:
    """Perform a lightweight primary health check.

    A single transient error is not enough to switch databases.  The primary
    must fail the configured threshold of consecutive checks.
    """
    now = time.time()

    with _lock:
        if now - _state["last_primary_ok"] < _HEALTH_TTL:
            return True

    if not PRIMARY_URL:
        return False

    try:
        with _connect(PRIMARY_URL, application_name="misuki-primary-health") as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        with _lock:
            _state["consecutive_failures"] = 0
            _state["last_primary_ok"] = now
            if _state["active"] == "primary":
                _state["last_primary_failure"] = 0.0
        return True
    except Exception as exc:
        with _lock:
            _state["consecutive_failures"] += 1
            _state["last_primary_failure"] = now
        with _lock:
            failures = _state["consecutive_failures"]
        print(
            "⚠️ Primary database health check failed "
            f"({failures}/{_FAILURE_THRESHOLD}): {exc}"
        )
        if failures >= _FAILURE_THRESHOLD:
            activate_emergency()
        return False


def activate_emergency() -> bool:
    """Switch to the configured emergency database after repeated failure.

    The caller must ensure the fallback contains a compatible schema/state.
    """
    if not FALLBACK_URL:
        return False

    with _lock:
        if _state["active"] == "fallback":
            return True
        if _state["consecutive_failures"] < _FAILURE_THRESHOLD:
            return False

    try:
        with _connect(FALLBACK_URL, application_name="misuki-fallback-health") as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        with _lock:
            _state["active"] = "fallback"
            _state["emergency_started"] = time.time()
            _state["generation"] = "B"
        print("🚨 Misuki database emergency mode activated: Supabase fallback.")
        return True
    except Exception as exc:
        print(f"❌ Supabase fallback is not reachable: {exc}")
        return False


def try_recover_primary() -> bool:
    """Return to Neon only after a successful independent health check."""
    if not PRIMARY_URL:
        return False
    try:
        with _connect(PRIMARY_URL, application_name="misuki-primary-recovery") as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        with _lock:
            _state["active"] = "primary"
            _state["consecutive_failures"] = 0
            _state["last_primary_ok"] = time.time()
            _state["emergency_started"] = 0.0
            _state["generation"] = "C"
        print("🟢 Primary Neon database is reachable again.")
        return True
    except Exception:
        return False


def get_connection(*, application_name: str = "misuki"):
    """Get a connection from the currently active database."""
    with _lock:
        active = _state["active"]

    if active == "fallback":
        try:
            return _connect(FALLBACK_URL, application_name=application_name)
        except Exception as fallback_error:
            print(f"❌ Fallback database connection failed: {fallback_error}")
            raise

    try:
        return _connect(PRIMARY_URL, application_name=application_name)
    except Exception as primary_error:
        print(f"⚠️ Primary database connection failed: {primary_error}")
        with _lock:
            _state["consecutive_failures"] += 1
        if activate_emergency():
            return _connect(FALLBACK_URL, application_name=application_name)
        raise


@contextmanager
def connection(*, application_name: str = "misuki"):
    conn = get_connection(application_name=application_name)
    try:
        yield conn
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        try:
            conn.close()
        except Exception:
            pass
