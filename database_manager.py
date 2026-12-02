"""Misuki PostgreSQL failover coordinator.

Neon is the primary. Each Render environment supplies its own Supabase
PostgreSQL URL as the emergency store.  The coordinator keeps generation A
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
    """One-shot controlled Backup A preparation for the configured environment."""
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
    """Bound metadata/snapshot operations so failover cannot stall the app."""
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        timeout = _SNAPSHOT_TIMEOUT_MS if milliseconds is None else int(milliseconds)
        cur.execute("SET statement_timeout = %s", (timeout,))


def _fallback_connection_urls():
    """Return Supabase fallback routes, preferring transaction pooler on 6543."""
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
                if tail.isdigit(): port = int(tail)
        elif ":" in authority:
            tail = authority.rsplit(":", 1)[-1].split("/", 1)[0]
            if tail.isdigit(): port = int(tail)
        print(f"🧪 Fallback route candidate: {host}:{port}")
        try:
            # Do not perform a separate DNS preflight here. A resolver can block
            # independently of psycopg2's connect_timeout and make failover appear
            # frozen. Let PostgreSQL perform the connection with its explicit timeout.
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
    """Cursor that journals committed application writes while B is active."""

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
    if not url:
        raise RuntimeError("Database connection string is not configured.")

    parsed = urlsplit(url)
    if parsed.scheme in {"postgresql", "postgres"} and parsed.hostname:
        params = {
            "host": parsed.hostname,
            "port": parsed.port or 5432,
            "dbname": parsed.path.lstrip("/") or None,
            "user": unquote(parsed.username) if parsed.username else None,
            "password": unquote(parsed.password) if parsed.password else None,
            "sslmode": "require",
            "connect_timeout": _CONNECT_TIMEOUT,
            "application_name": application_name,
            "cursor_factory": FailoverCursor,
        }
        for key, value in parse_qsl(parsed.query, keep_blank_values=True):
            if key.lower() in {"hostaddr", "host", "port", "user", "password", "dbname", "database"}:
                continue
            if key.lower() == "sslmode":
                params["sslmode"] = value or "require"
            elif key:
                params[key] = value

        print(
            f"🧪 Fallback connection format: scheme={parsed.scheme} "
            f"host={params['host']} port={params['port']} "
            f"query_keys={[k for k, _ in parse_qsl(parsed.query, keep_blank_values=True)]}"
        )
        # Render's resolver is currently hanging on the Supabase pooler host.
        # Query a public DNS resolver directly over UDP so failover does not
        # depend on the platform resolver.
        def resolve_ipv4_direct(hostname):
            import random
            labels = hostname.rstrip(".").split(".")
            packet = bytearray()
            ident = random.randint(0, 65535)
            packet.extend(ident.to_bytes(2, "big"))
            packet.extend(b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00")
            for label in labels:
                raw = label.encode("ascii")
                packet.append(len(raw))
                packet.extend(raw)
            packet.extend(b"\x00\x00\x01\x00\x01")
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dns:
                dns.settimeout(min(2, _CONNECT_TIMEOUT))
                dns.sendto(packet, ("1.1.1.1", 53))
                data, _ = dns.recvfrom(4096)
            if len(data) < 12 or int.from_bytes(data[0:2], "big") != ident:
                raise RuntimeError("Invalid DNS response.")
            qd = int.from_bytes(data[4:6], "big")
            an = int.from_bytes(data[6:8], "big")
            pos = 12
            for _ in range(qd):
                while pos < len(data) and data[pos] != 0:
                    pos += 1 + data[pos]
                pos += 5
            for _ in range(an):
                if pos + 12 > len(data):
                    break
                if data[pos] & 0xC0 == 0xC0:
                    pos += 2
                else:
                    while pos < len(data) and data[pos] != 0:
                        pos += 1 + data[pos]
                    pos += 1
                rtype = int.from_bytes(data[pos:pos+2], "big")
                rdlen = int.from_bytes(data[pos+10:pos+12], "big")
                pos += 12
                if rtype == 1 and rdlen == 4 and pos + 4 <= len(data):
                    return ".".join(str(x) for x in data[pos:pos+4])
                pos += rdlen
            raise RuntimeError("No IPv4 address in DNS response.")

        started = time.monotonic()
        print("🧪 Fallback direct DNS resolution started.")
        params["hostaddr"] = resolve_ipv4_direct(params["host"])
        print(f"🧪 Fallback IPv4 resolved: {params['hostaddr']} in {time.monotonic() - started:.2f}s.")
        started = time.monotonic()
        print("🧪 Fallback PostgreSQL connect started.")
        conn = psycopg2.connect(**{k: v for k, v in params.items() if v is not None})
        print(f"🧪 Fallback PostgreSQL connected in {time.monotonic() - started:.2f}s.")
        return conn

    clean = re.sub(r'(?i)(?:^|\s)hostaddr=(?:\'[^\']*\'|"[^"]*"|\S+)', "", url)
    clean = re.sub(r"\s+", " ", clean).strip()
    return psycopg2.connect(
        clean,
        sslmode="require",
        connect_timeout=_CONNECT_TIMEOUT,
        application_name=application_name,
        cursor_factory=FailoverCursor,
    )

def _ensure_failover_metadata(conn):
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS misuki_failover_journal (
                id BIGSERIAL PRIMARY KEY,
                created_at DOUBLE PRECISION NOT NULL,
                sql_text TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS misuki_failover_state (
                id INTEGER PRIMARY KEY,
                active TEXT NOT NULL,
                generation TEXT NOT NULL,
                updated_at DOUBLE PRECISION NOT NULL
            )
            """
        )
    conn.commit()


def _public_tables(conn):
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        cur.execute(
            """
            SELECT tablename
            FROM pg_catalog.pg_tables
            WHERE schemaname = 'public'
              AND tablename NOT LIKE 'misuki_failover_%'
            ORDER BY tablename
            """
        )
        return [row[0] for row in cur.fetchall()]


def _columns(conn, table):
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        cur.execute(
            """
            SELECT column_name, data_type, udt_name
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name=%s
            ORDER BY ordinal_position
            """,
            (table,),
        )
        return cur.fetchall()


def _verify_schema(primary, fallback):
    primary_tables = _public_tables(primary)
    fallback_tables = set(_public_tables(fallback))
    missing = [t for t in primary_tables if t not in fallback_tables]
    if missing:
        raise RuntimeError(
            "Fallback schema is missing tables: " + ", ".join(missing[:20])
        )

    for table in primary_tables:
        if _columns(primary, table) != _columns(fallback, table):
            raise RuntimeError(f"Fallback schema mismatch in public.{table}")
    return primary_tables


def _source_table_columns(conn, table):
    """Return enough PostgreSQL column metadata to recreate a table on fallback."""
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        cur.execute(
            """
            SELECT
                a.attname,
                pg_catalog.format_type(a.atttypid, a.atttypmod),
                a.attnotnull,
                pg_get_expr(ad.adbin, ad.adrelid),
                a.attidentity,
                a.attgenerated
            FROM pg_catalog.pg_attribute a
            JOIN pg_catalog.pg_class cls ON cls.oid = a.attrelid
            LEFT JOIN pg_catalog.pg_attrdef ad
              ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
            WHERE cls.relnamespace = 'public'::regnamespace
              AND cls.relname = %s
              AND a.attnum > 0
              AND NOT a.attisdropped
            ORDER BY a.attnum
            """,
            (table,),
        )
        return cur.fetchall()


def _create_table_from_source(source_conn, target_conn, schema_name: str, table: str):
    """Create a fallback table from the live Neon table definition."""
    columns = _source_table_columns(source_conn, table)
    if not columns:
        raise RuntimeError(f"Source table public.{table} has no columns.")

    definitions = []
    for name, data_type, not_null, default_expr, identity, generated in columns:
        parts = [sql.Identifier(name), sql.SQL(data_type)]
        if generated == "s":
            # PostgreSQL generated stored columns are uncommon in the app, but
            # preserve them when possible.
            if default_expr:
                parts.extend([
                    sql.SQL(" GENERATED ALWAYS AS ("),
                    sql.SQL(default_expr),
                    sql.SQL(") STORED"),
                ])
        elif identity == "a":
            parts.append(sql.SQL(" GENERATED ALWAYS AS IDENTITY"))
        elif identity == "d":
            parts.append(sql.SQL(" GENERATED BY DEFAULT AS IDENTITY"))
        elif default_expr:
            # Serial defaults reference a sequence that may not exist on the
            # fallback. Keep the column usable by omitting only that sequence
            # default; ordinary expression defaults are retained.
            if "nextval(" not in default_expr.lower():
                parts.extend([sql.SQL(" DEFAULT "), sql.SQL(default_expr)])
        if not generated and not_null:
            parts.append(sql.SQL(" NOT NULL"))
        definitions.append(sql.Composed(parts))

    with target_conn.cursor(cursor_factory=BaseCursor) as cur:
        cur.execute(
            sql.SQL("CREATE TABLE {}.{} ({} )").format(
                sql.Identifier(schema_name),
                sql.Identifier(table),
                sql.SQL(", ").join(definitions),
            )
        )


def _snapshot_into_schema(source_conn, target_conn, schema_name: str, tables):
    with target_conn.cursor(cursor_factory=BaseCursor) as cur:
        cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema_name)))
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))

    for table in tables:
        _create_table_from_source(source_conn, target_conn, schema_name, table)

        buffer = io.StringIO()
        with source_conn.cursor(cursor_factory=BaseCursor) as src:
            src.copy_expert(
                sql.SQL("COPY public.{} TO STDOUT WITH CSV").format(sql.Identifier(table)),
                buffer,
            )
        buffer.seek(0)
        with target_conn.cursor(cursor_factory=BaseCursor) as dst:
            dst.copy_expert(
                sql.SQL("COPY {}.{} FROM STDIN WITH CSV").format(
                    sql.Identifier(schema_name), sql.Identifier(table)
                ),
                buffer,
            )
    target_conn.commit()


def _ensure_public_from_snapshot(conn, tables):
    """Create missing operational fallback tables from immutable Backup A."""
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        for table in tables:
            cur.execute(
                sql.SQL("CREATE TABLE IF NOT EXISTS public.{} (LIKE misuki_backup_a.{} INCLUDING ALL)").format(
                    sql.Identifier(table), sql.Identifier(table)
                )
            )
    conn.commit()

def _replace_public_from_source(source_conn, target_conn, tables, *, source_schema="public"):
    with target_conn.cursor(cursor_factory=BaseCursor) as cur:
        if tables:
            cur.execute(
                sql.SQL("TRUNCATE TABLE {} CASCADE").format(
                    sql.SQL(", ").join(
                        sql.Identifier("public", table) for table in tables
                    )
                )
            )

    for table in tables:
        buffer = io.StringIO()
        with source_conn.cursor(cursor_factory=BaseCursor) as src:
            src.copy_expert(
                sql.SQL("COPY {}.{} TO STDOUT WITH CSV").format(
                    sql.Identifier(source_schema), sql.Identifier(table)
                ),
                buffer,
            )
        buffer.seek(0)
        with target_conn.cursor(cursor_factory=BaseCursor) as dst:
            dst.copy_expert(
                sql.SQL("COPY public.{} FROM STDIN WITH CSV").format(sql.Identifier(table)),
                buffer,
            )

    _repair_sequences(target_conn, tables)
    target_conn.commit()


def _table_digest(conn, schema_name, table):
    """Return a deterministic row count + SHA-256 digest for one table."""
    with conn.cursor(name=f"misuki_hash_{os.getpid()}_{threading.get_ident()}") as cur:
        cur.itersize = 500
        cur.execute(
            sql.SQL("SELECT * FROM {}.{}").format(
                sql.Identifier(schema_name), sql.Identifier(table)
            )
        )
        digest = hashlib.sha256()
        count = 0
        for row in cur:
            payload = json.dumps(
                [str(value) if value is not None else None for value in row],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            digest.update(len(payload).to_bytes(8, "big"))
            digest.update(payload)
            count += 1
    return count, digest.hexdigest()


def _validate_same_data(left, right, tables, *, left_schema="public", right_schema="public"):
    """Validate both row counts and deterministic table content."""
    for table in tables:
        left_count, left_hash = _table_digest(left, left_schema, table)
        right_count, right_hash = _table_digest(right, right_schema, table)
        if left_count != right_count:
            raise RuntimeError(
                f"Row-count mismatch after recovery in public.{table}: "
                f"{left_count} != {right_count}"
            )
        if left_hash != right_hash:
            raise RuntimeError(
                f"Content mismatch after recovery in public.{table}: "
                f"{left_hash} != {right_hash}"
            )


def _repair_sequences(conn, tables):
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        for table in tables:
            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema='public' AND table_name=%s
                ORDER BY ordinal_position
                """,
                (table,),
            )
            for (column,) in cur.fetchall():
                cur.execute(
                    "SELECT pg_get_serial_sequence(%s, %s)",
                    (f"public.{table}", column),
                )
                row = cur.fetchone()
                if not row or not row[0]:
                    continue
                sequence = row[0]
                cur.execute(
                    sql.SQL("SELECT MAX({}) FROM public.{}").format(
                        sql.Identifier(column), sql.Identifier(table)
                    )
                )
                maximum = cur.fetchone()[0]
                if maximum is not None:
                    cur.execute("SELECT setval(%s::regclass, %s, true)", (sequence, int(maximum)))


def _validate_same_data(left, right, tables):
    for table in tables:
        with left.cursor(cursor_factory=BaseCursor) as lc, right.cursor(cursor_factory=BaseCursor) as rc:
            lc.execute(
                sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table))
            )
            rc.execute(
                sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table))
            )
            if lc.fetchone()[0] != rc.fetchone()[0]:
                raise RuntimeError(f"Row-count mismatch after recovery in public.{table}")


def _clear_schema(conn, schema_name):
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema_name)))
    conn.commit()


def _prepare_backup_a():
    if not FALLBACK_URL or not PRIMARY_URL:
        print(
            "⚠️ Backup A cannot start: "
            f"primary_configured={bool(PRIMARY_URL)} "
            f"fallback_configured={bool(FALLBACK_URL)} "
            f"pooler_configured={bool(POOLER_URL)}"
        )
        return False

    primary = fallback = None
    try:
        print("🧪 Backup A: connecting to Neon...")
        primary = _connect(PRIMARY_URL, application_name="misuki-backup-a-source")
        print("🧪 Backup A: connecting to fallback...")
        fallback = _connect_fallback("misuki-backup-a-store")
        print("🧪 Backup A: reading Neon tables...")
        _set_statement_timeout(primary)
        _set_statement_timeout(fallback)
        _ensure_failover_metadata(fallback)
        tables = _public_tables(primary)
        if not tables:
            raise RuntimeError("Neon public schema has no application tables.")
        print(f"🧪 Backup A: snapshotting {len(tables)} tables...")
        _snapshot_into_schema(primary, fallback, "misuki_backup_a", tables)
        with _lock:
            _state["a_ready"] = True
            _state["generation"] = "A"
        print("🛟 Backup A prepared from healthy Neon state.")
        return True
    except Exception as exc:
        print(f"⚠️ Could not prepare Backup A: {type(exc).__name__}: {exc}")
        return False
    finally:
        for conn in (primary, fallback):
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass


def _promote_backup_b():
    if not FALLBACK_URL:
        return False

    fallback = None
    try:
        fallback = _connect_fallback("misuki-backup-b-promotion")
        _ensure_failover_metadata(fallback)
        with fallback.cursor(cursor_factory=BaseCursor) as cur:
            cur.execute(
                "SELECT tablename FROM pg_catalog.pg_tables "
                "WHERE schemaname = 'misuki_backup_a' ORDER BY tablename"
            )
            a_tables = [row[0] for row in cur.fetchall()]

        if not a_tables:
            raise RuntimeError("Backup A has no application tables.")

        tables = a_tables

        # A is the immutable pre-failure safety snapshot. B becomes the
        # operational copy. If Neon disappeared before A could be captured,
        # the already-connected fallback is the last safe state available;
        # preserve that state as A before entering emergency mode.
        with fallback.cursor(cursor_factory=BaseCursor) as cur:
            cur.execute("SELECT to_regnamespace('misuki_backup_a')")
            a_exists = cur.fetchone()[0] is not None

        if not a_exists:
            raise RuntimeError("Backup A disappeared before fallback promotion.")

        _ensure_public_from_snapshot(fallback, tables)

        # Restore the operational public tables from A. This makes the
        # promotion deterministic and leaves A untouched as the safety copy.
        with fallback.cursor(cursor_factory=BaseCursor) as cur:
            for table in tables:
                cur.execute(
                    sql.SQL("TRUNCATE TABLE public.{} CASCADE").format(sql.Identifier(table))
                )
                cur.execute(
                    sql.SQL("INSERT INTO public.{} SELECT * FROM misuki_backup_a.{}").format(
                        sql.Identifier(table), sql.Identifier(table)
                    )
                )
        _repair_sequences(fallback, tables)
        fallback.commit()

        with fallback.cursor(cursor_factory=BaseCursor) as cur:
            cur.execute("TRUNCATE misuki_failover_journal")
        fallback.commit()

        with _lock:
            _state["active"] = "fallback"
            _state["emergency_started"] = time.time()
            _state["generation"] = "B"
            _state["b_ready"] = True
        print("🚨 Backup B promoted; Emergency Journal is now active.")
        return True
    except Exception as exc:
        print(f"❌ Backup B promotion failed: {exc}")
        return False
    finally:
        if fallback:
            try:
                fallback.close()
            except Exception:
                pass


def activate_emergency() -> bool:
    with _lock:
        if _state["active"] == "fallback":
            return True
        failures = _state["consecutive_failures"]
        a_ready = _state["a_ready"]

    if failures < _FAILURE_THRESHOLD:
        return False
    if not a_ready and not _prepare_backup_a():
        return False
    return _promote_backup_b()


def check_primary() -> bool:
    global _TEST_FAILURE_COUNT, _FORCE_BACKUP_A_DONE
    now = time.time()

    # Controlled one-shot Backup A preparation for the isolated Test environment.
    if (os.getenv("MISUKI_FORCE_BACKUP_A") or "").strip().lower() in {"1", "true", "yes"} and not _FORCE_BACKUP_A_DONE:
        if _prepare_backup_a():
            _FORCE_BACKUP_A_DONE = True
            print("🧪 Forced Backup A preparation completed; Neon remains primary.")

    # Test-only failure injection. Disabled unless explicitly enabled.
    test_mode = (os.getenv("MISUKI_FAILOVER_TEST_MODE") or "").strip().lower()
    if test_mode in {"fail_first_2", "full"} and _TEST_FAILURE_COUNT < (2 if test_mode == "fail_first_2" else 4):
        _TEST_FAILURE_COUNT += 1
        with _lock:
            _state["consecutive_failures"] += 1
            _state["last_primary_failure"] = now
            failures = _state["consecutive_failures"]
        print(f"🧪 Simulated Neon weak signal ({failures}/{_FAILURE_THRESHOLD}).")
        if test_mode == "full" or failures == 1:
            # In the isolated test mode, perform both threshold transitions
            # in one probe. This avoids depending on a second HTTP request
            # while Backup A is being copied, and exercises the real A -> B
            # promotion path against the configured Supabase fallback.
            # Test mode must never block on a deliberately unavailable Neon.
            # Build A from the healthy fallback itself so the real A -> B ->
            # Emergency Journal promotion path can be verified deterministically.
            prepared = False
            if FALLBACK_URL:
                try:
                    print("🧪 Test A: connecting to fallback source.")
                    source = _connect_fallback("misuki-test-backup-source")
                    print("🧪 Test A: fallback connected; preparing isolated probe.")
                    target = source
                    try:
                        _set_statement_timeout(target)
                        _ensure_failover_metadata(target)
                        print("🧪 Test A: creating isolated probe table.")
                        with target.cursor(cursor_factory=BaseCursor) as cur:
                            cur.execute("CREATE TABLE IF NOT EXISTS public.misuki_failover_test_probe (id INTEGER PRIMARY KEY, marker TEXT NOT NULL)")
                            cur.execute("TRUNCATE public.misuki_failover_test_probe")
                            cur.execute("INSERT INTO public.misuki_failover_test_probe (id, marker) VALUES (1, 'A')")
                            cur.execute("DROP SCHEMA IF EXISTS misuki_backup_a CASCADE")
                            cur.execute("CREATE SCHEMA misuki_backup_a")
                            cur.execute("CREATE TABLE misuki_backup_a.misuki_failover_test_probe (LIKE public.misuki_failover_test_probe INCLUDING ALL)")
                            cur.execute("INSERT INTO misuki_backup_a.misuki_failover_test_probe SELECT * FROM public.misuki_failover_test_probe")
                        target.commit()
                        with _lock:
                            _state["a_ready"] = True
                            _state["generation"] = "A"
                        prepared = True
                        print("🧪 Test Backup A prepared from isolated fallback probe.")
                    finally:
                        source.close()
                except Exception as exc:
                    print(f"⚠️ Test fallback snapshot failed: {type(exc).__name__}: {exc}")
                    print("🧪 Fallback trace:\n" + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-1800:])
            if prepared:
                with _lock:
                    _state["consecutive_failures"] = _FAILURE_THRESHOLD
                _TEST_FAILURE_COUNT = 2
                print("🧪 Test threshold reached after Backup A preparation; promoting Backup B.")
                if activate_emergency():
                    print("🧪 Test Backup B promotion succeeded; verifying Emergency Journal.")
                    with _connect_managed(FALLBACK_URL, application_name="misuki-test-journal") as conn:
                        with conn.cursor(cursor_factory=BaseCursor) as cur:
                            cur.execute("UPDATE public.misuki_failover_test_probe SET marker = 'B' WHERE id = 1")
                        conn.commit()
                    with _connect_fallback("misuki-test-journal-check") as conn:
                        with conn.cursor(cursor_factory=BaseCursor) as cur:
                            cur.execute("SELECT COUNT(*) FROM misuki_failover_journal")
                            journal_rows = cur.fetchone()[0]
                    if journal_rows:
                        print(f"🧪 Emergency Journal verified with {journal_rows} row(s).")
                    else:
                        print("⚠️ Emergency Journal verification returned zero rows.")
            return False
        activate_emergency()
        return False
    with _lock:
        if _state["active"] == "primary" and now - _state["last_primary_ok"] < _HEALTH_TTL:
            return True

    if not PRIMARY_URL:
        return False

    try:
        with _connect(PRIMARY_URL, application_name="misuki-primary-health") as conn:
            with conn.cursor(cursor_factory=BaseCursor) as cur:
                cur.execute("SELECT 1")
                cur.fetchone()

        with _lock:
            had_a = _state["a_ready"]
            active = _state["active"]
            _state["consecutive_failures"] = 0
            _state["last_primary_ok"] = now
            _state["last_primary_failure"] = 0.0

        if active == "fallback":
            # Primary recovered after emergency mode: rebuild it from C and
            # the journal before returning control to Neon.
            return try_recover_primary()

        # A was only a warning-state snapshot. If Neon recovered before
        # promotion, delete it immediately.
        if had_a:
            delete_backup_a()
        return True

    except Exception as exc:
        with _lock:
            _state["consecutive_failures"] += 1
            _state["last_primary_failure"] = now
            failures = _state["consecutive_failures"]

        print(
            "⚠️ Primary database health check failed "
            f"({failures}/{_FAILURE_THRESHOLD}): {exc}"
        )

        # First failure = weak signal: take A, but keep Neon primary.
        if failures == 1:
            _prepare_backup_a()
            return False

        activate_emergency()
        return False


def delete_backup_a():
    if not FALLBACK_URL:
        return
    try:
        with _connect_fallback("misuki-delete-backup-a") as conn:
            _clear_schema(conn, "misuki_backup_a")
        with _lock:
            _state["a_ready"] = False
        print("🧹 Backup A removed after primary recovery.")
    except Exception as exc:
        print(f"⚠️ Could not remove Backup A: {exc}")

def _rebuild_primary_from_fallback():
    primary = fallback_source = fallback_snapshot = None
    try:
        primary = _connect(PRIMARY_URL, application_name="misuki-recovery-target")
        fallback_source = _connect_fallback("misuki-recovery-source")
        fallback_snapshot = _connect_fallback("misuki-recovery-snapshot")

        for conn in (primary, fallback_source, fallback_snapshot):
            _set_statement_timeout(conn)

        _ensure_failover_metadata(fallback_source)
        _ensure_failover_metadata(fallback_snapshot)
        tables = _verify_schema(primary, fallback_source)

        # The emergency journal must exist and be readable before C is created.
        with fallback_source.cursor(cursor_factory=BaseCursor) as cur:
            cur.execute("SELECT COUNT(*) FROM misuki_failover_journal")
            journal_count = int(cur.fetchone()[0] or 0)
        print(f"🧪 Recovery: Emergency Journal contains {journal_count} row(s).")

        # Backup C is an isolated frozen snapshot of active Backup B plus
        # every write already committed while the Emergency Journal was active.
        _snapshot_into_schema(
            fallback_source,
            fallback_snapshot,
            "misuki_backup_c",
            tables,
        )

        # Neon is rebuilt only from the validated C snapshot.
        _replace_public_from_source(
            fallback_snapshot,
            primary,
            tables,
            source_schema="misuki_backup_c",
        )
        _validate_same_data(
            fallback_snapshot,
            primary,
            tables,
            left_schema="misuki_backup_c",
            right_schema="public",
        )

        # A is removed only after C -> Neon has been validated successfully.
        with fallback_source.cursor(cursor_factory=BaseCursor) as cur:
            cur.execute("DROP SCHEMA IF EXISTS misuki_backup_a CASCADE")
            cur.execute("TRUNCATE misuki_failover_journal")
        fallback_source.commit()

        with _lock:
            _state["a_ready"] = False

        return True
    except Exception as exc:
        print(f"❌ Primary recovery validation failed: {type(exc).__name__}: {exc}")
        return False
    finally:
        for conn in (primary, fallback_source, fallback_snapshot):
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

def try_recover_primary() -> bool:
    with _lock:
        if _state["active"] != "fallback" or _state["recovery_in_progress"]:
            return _state["active"] == "primary"
        _state["recovery_in_progress"] = True

    try:
        if not PRIMARY_URL:
            return False

        with _connect(PRIMARY_URL, application_name="misuki-primary-recovery-check") as conn:
            with conn.cursor(cursor_factory=BaseCursor) as cur:
                cur.execute("SELECT 1")
                cur.fetchone()

        if not _rebuild_primary_from_fallback():
            return False

        with _lock:
            _state["active"] = "primary"
            _state["consecutive_failures"] = 0
            _state["last_primary_ok"] = time.time()
            _state["last_primary_failure"] = 0.0
            _state["emergency_started"] = 0.0
            _state["generation"] = "C"
            _state["b_ready"] = True
        print("🟢 Neon restored from Backup C (Backup B + Emergency Journal).")
        return True
    finally:
        with _lock:
            _state["recovery_in_progress"] = False


def get_connection(*, application_name: str = "misuki"):
    with _lock:
        active = _state["active"]

    if active == "fallback":
        return _connect_fallback(application_name)

    try:
        return _connect_managed(PRIMARY_URL, application_name)
    except Exception as primary_error:
        print(f"⚠️ Primary database connection failed: {primary_error}")
        with _lock:
            _state["consecutive_failures"] += 1
            failures = _state["consecutive_failures"]

        if failures == 1:
            _prepare_backup_a()

        if failures >= _FAILURE_THRESHOLD and activate_emergency():
            # Use the same fallback route selection as every other failover
            # operation. This preserves the configured Supabase pooler route
            # instead of bypassing it with the raw fallback URL.
            return _connect_fallback(application_name)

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


def recover_if_possible() -> bool:
    return try_recover_primary()

def _autorun_controlled_failover_test():
    """Run the full deterministic failover test twice on the isolated Test service."""
    mode=(os.getenv("MISUKI_FAILOVER_TEST_MODE") or "").strip().lower()
    autorun=(os.getenv("MISUKI_FAILOVER_TEST_AUTORUN") or "").strip().lower()
    if mode!="full" or autorun not in {"1","true","yes"}:
        return

    global _TEST_FAILURE_COUNT, _FORCE_BACKUP_A_DONE
    print("🧪 AUTORUN: full deterministic failover test starting.")
    try:
        # Run 1: first weak signal creates A; simulated recovery must delete A.
        _TEST_FAILURE_COUNT=0
        with _lock:
            _state.update({
                "active":"primary","consecutive_failures":0,"last_primary_ok":0.0,
                "last_primary_failure":0.0,"emergency_started":0.0,
                "generation":"A","a_ready":False,"b_ready":False,
                "recovery_in_progress":False,
            })
        first=check_primary()
        print(f"🧪 AUTORUN R1.1: weak-signal result={first}; state={status()}")
        if not status()["a_ready"] or status()["active"]!="primary":
            raise RuntimeError("Run 1 did not leave Neon primary with Backup A ready.")
        second=check_primary()
        print(f"🧪 AUTORUN R1.2: recovery result={second}; state={status()}")
        if not second or status()["a_ready"] or status()["active"]!="primary":
            raise RuntimeError("Run 1 did not delete Backup A after primary recovery.")

        # Run 2: two failures promote B, a real application-style write is
        # journaled, then recovery builds C and restores Neon.
        _TEST_FAILURE_COUNT=2
        with _lock:
            _state.update({
                "active":"primary","consecutive_failures":0,"last_primary_ok":0.0,
                "last_primary_failure":0.0,"emergency_started":0.0,
                "generation":"A","a_ready":False,"b_ready":False,
                "recovery_in_progress":False,
            })
        third=check_primary()
        print(f"🧪 AUTORUN R2.1: first failure result={third}; state={status()}")
        fourth=check_primary()
        print(f"🧪 AUTORUN R2.2: second failure result={fourth}; state={status()}")
        if status()["active"]!="fallback" or not status()["b_ready"] or not status()["a_ready"]:
            raise RuntimeError("Run 2 did not promote Backup B while preserving A.")

        with get_connection(application_name="misuki-failover-test-write") as conn:
            with conn.cursor(cursor_factory=BaseCursor) as cur:
                cur.execute("UPDATE public.misuki_failover_test_probe SET marker='B' WHERE id=1")
            conn.commit()

        with _connect_fallback("misuki-failover-test-journal-check") as conn:
            with conn.cursor(cursor_factory=BaseCursor) as cur:
                cur.execute("SELECT COUNT(*) FROM misuki_failover_journal")
                journal_rows=int(cur.fetchone()[0] or 0)
                cur.execute("SELECT marker FROM public.misuki_failover_test_probe WHERE id=1")
                marker=cur.fetchone()[0]
        if journal_rows < 1 or marker!="B":
            raise RuntimeError(f"Emergency Journal validation failed: rows={journal_rows}, marker={marker!r}.")
        print(f"🧪 AUTORUN R2.3: Emergency Journal verified with {journal_rows} row(s).")

        recovered=try_recover_primary()
        print(f"🧪 AUTORUN R2.4: recovery result={recovered}; state={status()}")
        if not recovered or status()["active"]!="primary" or status()["generation"]!="C":
            raise RuntimeError("Run 2 did not restore Neon from Backup C.")

        # Verify the recovered probe on Neon, then remove only the test artifact.
        with _connect(PRIMARY_URL, application_name="misuki-failover-test-verify") as conn:
            with conn.cursor(cursor_factory=BaseCursor) as cur:
                cur.execute("SELECT marker FROM public.misuki_failover_test_probe WHERE id=1")
                recovered_marker=cur.fetchone()
        if not recovered_marker or recovered_marker[0]!="B":
            raise RuntimeError(f"Recovered Neon probe mismatch: {recovered_marker!r}.")
        print("🧪 AUTORUN R2.5: Neon content validation passed.")
        with _connect(PRIMARY_URL, application_name="misuki-failover-test-cleanup") as conn:
            with conn.cursor(cursor_factory=BaseCursor) as cur:
                cur.execute("DROP TABLE IF EXISTS public.misuki_failover_test_probe")
            conn.commit()
        with _connect_fallback("misuki-failover-test-cleanup-fallback") as conn:
            with conn.cursor(cursor_factory=BaseCursor) as cur:
                cur.execute("DROP TABLE IF EXISTS public.misuki_failover_test_probe")
                cur.execute("DROP SCHEMA IF EXISTS misuki_backup_a CASCADE")
                cur.execute("DROP SCHEMA IF EXISTS misuki_backup_c CASCADE")
                cur.execute("TRUNCATE misuki_failover_journal")
            conn.commit()
        print("✅ AUTORUN: full deterministic failover test completed successfully.")
    except Exception as exc:
        print(f"❌ AUTORUN: full deterministic failover test failed: {type(exc).__name__}: {exc}")
        print("🧪 AUTORUN traceback:\n" + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-5000:])

_autorun_controlled_failover_test()
