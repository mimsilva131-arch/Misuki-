"""Misuki PostgreSQL failover coordinator.

Neon is the primary. Each Render environment supplies its own Supabase
PostgreSQL URL as the emergency store. The coordinator keeps generation A
as a safety snapshot, promotes generation B after a second consecutive
primary failure, journals committed writes while in emergency mode, and
rebuilds Neon from generation C (B + journal) after recovery.

This is event-driven: there are no periodic backups.
"""

from __future__ import annotations

import io
import json
import hashlib
import os
import re
import socket
import subprocess
import threading
import traceback
from urllib.parse import urlsplit, urlunsplit, quote, parse_qsl, urlencode, unquote
from urllib.request import Request, urlopen
from http.client import HTTPResponse
import ssl
import time
from contextlib import contextmanager

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import cursor as BaseCursor
from psycopg2.extensions import connection as BaseConnection
from dotenv import load_dotenv

load_dotenv(override=False)

PRIMARY_URL = (os.getenv("DATABASE_URL") or "").strip()
FALLBACK_URL = (
    os.getenv("SUPABASE_DB_URL")
    or os.getenv("DATABASE_FALLBACK_URL")
    or ""
).strip()
POOLER_URL = (os.getenv("SUPABASE_POOLER_URL") or "").strip()

_HEALTH_TTL = float(os.getenv("DATABASE_FAILOVER_HEALTH_TTL", "5"))
_FAILURE_THRESHOLD = max(2, int(os.getenv("DATABASE_FAILOVER_FAILURE_THRESHOLD", "2")))
_CONNECT_TIMEOUT = max(2, int(os.getenv("DATABASE_CONNECT_TIMEOUT", "5")))
_SNAPSHOT_TIMEOUT_MS = max(10000, int(os.getenv("DATABASE_FAILOVER_SNAPSHOT_TIMEOUT_MS", "30000")))

_lock = threading.RLock()
_TEST_FAILURE_COUNT = 0
_FORCE_BACKUP_A_DONE = False
_CONTROLLED_TEST_RUNNING = False

_state = {
    "active": "primary",
    "consecutive_failures": 0,
    "last_primary_ok": 0.0,
    "last_primary_failure": 0.0,
    "emergency_started": 0.0,
    "generation": "A",
    "a_ready": False,
    "b_ready": False,
    "recovery_in_progress": False,
}

_WRITE_RE = re.compile(
    r"^\s*(INSERT|UPDATE|DELETE|TRUNCATE|CREATE|ALTER|DROP|GRANT|REVOKE|COMMENT|REFRESH|CALL)\b",
    re.IGNORECASE | re.DOTALL,
)


def prepare_backup_a_if_requested() -> bool:
    global _FORCE_BACKUP_A_DONE
    requested = (os.getenv("MISUKI_FORCE_BACKUP_A") or "").strip().lower() in {"1", "true", "yes"}
    if not requested or _FORCE_BACKUP_A_DONE:
        return False
    _FORCE_BACKUP_A_DONE = True
    return _prepare_backup_a()


def fallback_configured() -> bool:
    return bool(FALLBACK_URL)


def status() -> dict:
    with _lock:
        return {
            **_state,
            "fallback_configured": fallback_configured(),
            "primary_configured": bool(PRIMARY_URL),
        }


def _connect(url: str, *, application_name: str = "misuki-db", logging=False):
    if not url:
        raise RuntimeError("Database connection string is not configured.")
    return psycopg2.connect(
        url,
        sslmode="require",
        connect_timeout=_CONNECT_TIMEOUT,
        application_name=application_name,
        cursor_factory=FailoverCursor if logging else BaseCursor,
    )


def _set_statement_timeout(conn, milliseconds=None):
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        timeout = _SNAPSHOT_TIMEOUT_MS if milliseconds is None else int(milliseconds)
        cur.execute("SET statement_timeout = %s", (timeout,))


def _fallback_connection_urls():
    urls = []
    for raw in (POOLER_URL, FALLBACK_URL):
        if not raw:
            continue
        if ".pooler.supabase.com" in raw and ":5432" in raw:
            transaction = raw.replace(":5432", ":6543", 1)
            urls.append(transaction)
        urls.append(raw)
    return list(dict.fromkeys(urls))


def _connect_fallback(application_name: str):
    last_error = None
    for url in _fallback_connection_urls():
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        authority = parsed.netloc.rsplit("@", 1)[-1]
        port = 5432
        if authority.startswith("["):
            closing = authority.find("]")
            if closing >= 0 and authority[closing + 1:closing + 2] == ":":
                tail = authority[closing + 2:].split("/", 1)[0]
                if tail.isdigit():
                    port = int(tail)
        elif ":" in authority:
            tail = authority.rsplit(":", 1)[-1].split("/", 1)[0]
            if tail.isdigit():
                port = int(tail)
        print(f"🧪 Fallback route candidate: {host}:{port}")
        try:
            print(f"🧪 Fallback route selected: {host}:{port}; connecting with {_CONNECT_TIMEOUT}s timeout.")
            return _connect_managed(url, application_name)
        except Exception as exc:
            last_error = exc
            print(f"⚠️ Fallback database route failed: {type(exc).__name__}")
    raise last_error or RuntimeError("Fallback database connection is not configured.")


def _query_text(query):
    if isinstance(query, bytes):
        return query.decode("utf-8", "replace")
    return str(query)


class FailoverCursor(BaseCursor):
    def execute(self, query, vars=None):
        result = super().execute(query, vars)
        with _lock:
            emergency = _state["active"] == "fallback"
        text_query = _mogrify(self, query, vars)
        normalized = text_query.lower()
        internal = (
            "misuki_failover_" in normalized
            or "misuki_backup_" in normalized
        )
        if emergency and _WRITE_RE.match(text_query) and not internal:
            with self.connection.cursor(cursor_factory=BaseCursor) as journal:
                journal.execute(
                    "INSERT INTO misuki_failover_journal (created_at, sql_text) VALUES (%s, %s)",
                    (time.time(), text_query),
                )
        return result


def _mogrify(cursor, query, vars):
    if vars is None:
        return _query_text(query)
    rendered = cursor.mogrify(query, vars)
    return rendered.decode("utf-8", "replace") if isinstance(rendered, bytes) else str(rendered)


def _connect_managed(url: str, application_name: str):
    """Connect to managed PostgreSQL without allowing broken IPv6 routing to stall failover."""
    if not url:
        raise RuntimeError("Database connection string is not configured.")

    started = time.monotonic()
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    hostaddr = None

    # Resolve IPv4 using an OS command with a strict timeout. Do not rely on
    # Python's getaddrinfo here: on Render a broken IPv6 route can make that
    # resolver path block independently of PostgreSQL's connect_timeout.
    if host:
        try:
            result = subprocess.run(
                ["getent", "ahostsv4", host],
                capture_output=True,
                text=True,
                timeout=min(2, max(1, _CONNECT_TIMEOUT)),
                check=False,
            )
            for line in result.stdout.splitlines():
                for token in line.split():
                    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", token):
                        hostaddr = token
                        break
                if hostaddr:
                    break
        except subprocess.TimeoutExpired:
            print("⚠️ IPv4 pre-resolution timed out; refusing to wait on DNS again.")
        except Exception as exc:
            print(f"⚠️ IPv4 pre-resolution skipped: {type(exc).__name__}")

    if not hostaddr:
        # Never silently fall back to an unbounded hostname connection. The
        # Supabase route must be reachable over IPv4 for this failover path.
        raise RuntimeError(f"No IPv4 address resolved for fallback host {host!r}.")

    print(f"🧪 Managed PostgreSQL IPv4 route: {hostaddr}.")
    print("🧪 Managed PostgreSQL connect started.")

    kwargs = {
        "sslmode": "require",
        "connect_timeout": _CONNECT_TIMEOUT,
        "application_name": application_name,
        "cursor_factory": FailoverCursor,
        "hostaddr": hostaddr,
    }
    conn = psycopg2.connect(url, **kwargs)
    print(f"🧪 Managed PostgreSQL connected in {time.monotonic() - started:.2f}s.")
    return conn

