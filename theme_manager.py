"""Shared temporary website theme state for Misuki.

The state is intentionally temporary: it expires automatically and is stored in
a small local JSON file so the Discord bot and Flask website can share it.
"""

import json
import os
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "data", "site_theme.json")
_LOCK = threading.RLock()


def _read():
    with _LOCK:
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as file:
                state = json.load(file)
            if not isinstance(state, dict):
                return {"theme": "default", "expires_at": None}
            return state
        except Exception:
            return {"theme": "default", "expires_at": None}


def _write(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    temporary = STATE_FILE + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False)
    os.replace(temporary, STATE_FILE)


def get_theme():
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

    return {"theme": theme, "expires_at": expires_at}


def set_theme(theme, duration_seconds=None):
    theme = str(theme or "default").strip().lower()
    if theme not in {"default", "newyear", "valentines", "carnival", "easter", "saojoao", "halloween", "christmas"}:
        raise ValueError("Unsupported theme.")

    expires_at = None
    if theme != "default" and duration_seconds:
        expires_at = time.time() + max(60, float(duration_seconds))

    with _LOCK:
        _write({"theme": theme, "expires_at": expires_at})

    return get_theme()
