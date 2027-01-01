"""Shared temporary website theme state for Misuki.

The state is temporary: it expires automatically. PostgreSQL is the shared
source of truth so separate bot and website services see the same theme.
The local JSON file remains only as an offline/development fallback.
"""

import json
import os
import threading
import time

try:
    from database_manager import connection as database_connection
except Exception:
    database_connection = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "data", "site_theme.json")
_LOCK = threading.RLock()
_THEME_CACHE_TTL = max(
    1.0,
    min(float(os.getenv("MISUKI_THEME_CACHE_TTL", "5")), 30.0)
)
_THEME_CACHE = {
    "expires_at": 0.0,
    "state": {"theme": "default", "expires_at": None},
}


def _read_file():
    with _LOCK:
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as file:
                state = json.load(file)
            if not isinstance(state, dict):
                return {"theme": "default", "expires_at": None}
            return state
        except Exception:
            return {"theme": "default", "expires_at": None}


def _write_file(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    temporary = STATE_FILE + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False)
    os.replace(temporary, STATE_FILE)


def _read():
    if database_connection is not None:
        try:
            with database_connection(application_name="misuki-theme-state") as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS misuki_site_theme (
                            id SMALLINT PRIMARY KEY DEFAULT 1,
                            theme TEXT NOT NULL DEFAULT 'default',
                            expires_at DOUBLE PRECISION
                        )
                    """)
                    cur.execute(
                        "SELECT theme, expires_at FROM misuki_site_theme WHERE id = 1"
                    )
                    row = cur.fetchone()
                    if row:
                        state = {"theme": row[0], "expires_at": row[1]}
                        # Keep a local persistent cache in sync. This matters when
                        # Neon is unavailable and the emergency Supabase database
                        # has an older/default theme state.
                        cached = _read_file()
                        if (
                            state.get("theme") == "default"
                            and cached.get("theme") not in (None, "", "default")
                        ):
                            cached_expires = cached.get("expires_at")
                            if cached_expires is None or time.time() < float(cached_expires):
                                print(
                                    f"🎨 Shared theme DB is default; using local active theme: "
                                    f"{cached.get('theme')}",
                                    flush=True,
                                )
                                return cached
                        return state
                    cur.execute(
                        "INSERT INTO misuki_site_theme "
                        "(id, theme, expires_at) VALUES (1, 'default', NULL)"
                    )
                    conn.commit()
                    return {"theme": "default", "expires_at": None}
        except Exception as exc:
            print(f"⚠️ Shared theme database read failed; using local fallback: {exc}")
    return _read_file()


def _write(state):
    if database_connection is not None:
        try:
            with database_connection(application_name="misuki-theme-state") as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS misuki_site_theme (
                            id SMALLINT PRIMARY KEY DEFAULT 1,
                            theme TEXT NOT NULL DEFAULT 'default',
                            expires_at DOUBLE PRECISION
                        )
                    """)
                    cur.execute("""
                        INSERT INTO misuki_site_theme (id, theme, expires_at)
                        VALUES (1, %s, %s)
                        ON CONFLICT (id) DO UPDATE
                        SET theme = EXCLUDED.theme, expires_at = EXCLUDED.expires_at
                    """, (state.get("theme", "default"), state.get("expires_at")))
                    # Commit the shared state before closing the connection.
                    # database_manager.connection() deliberately rolls back on
                    # errors and otherwise just closes the connection; without
                    # an explicit commit here, the theme change is discarded and
                    # the next request immediately sees "default" again.
                    conn.commit()
                    # Always persist locally too. The local cache survives normal
                    # WispByte restarts and bridges the gap when the active DB
                    # changes from Neon to the emergency Supabase route.
                    _write_file(state)
                    return
        except Exception as exc:
            print(f"⚠️ Shared theme database write failed; using local fallback: {exc}")
    _write_file(state)


def get_theme():
    now = time.time()
    with _LOCK:
        if _THEME_CACHE["expires_at"] > now:
            return dict(_THEME_CACHE["state"])

    state = _read()
    theme = str(state.get("theme") or "default").strip().lower()
    expires_at = state.get("expires_at")

    if theme != "default" and expires_at is not None:
        try:
            if time.time() >= float(expires_at):
                with _LOCK:
                    _write({"theme": "default", "expires_at": None})
                return {"theme": "default", "expires_at": None}
        except (TypeError, ValueError):
            with _LOCK:
                _write({"theme": "default", "expires_at": None})
            return {"theme": "default", "expires_at": None}

    result = {"theme": theme, "expires_at": expires_at}
    with _LOCK:
        _THEME_CACHE["state"] = dict(result)
        _THEME_CACHE["expires_at"] = time.time() + _THEME_CACHE_TTL
    return result


def set_theme(theme, duration_seconds=None):
    theme = str(theme or "default").strip().lower()
    if theme not in {"default", "newyear", "valentines", "carnival", "easter", "saojoao", "halloween", "christmas"}:
        raise ValueError("Unsupported theme.")

    expires_at = None
    if theme != "default" and duration_seconds:
        expires_at = time.time() + max(60, float(duration_seconds))

    with _LOCK:
        _write({"theme": theme, "expires_at": expires_at})
        _THEME_CACHE["state"] = {"theme": theme, "expires_at": expires_at}
        _THEME_CACHE["expires_at"] = time.time() + _THEME_CACHE_TTL

    return get_theme()
