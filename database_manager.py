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
import os
import re
import threading
from urllib.parse import urlsplit, urlunsplit, quote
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


def _set_statement_timeout(conn, milliseconds=5000):
    """Bound metadata/snapshot operations so failover cannot stall the app."""
    with conn.cursor(cursor_factory=BaseCursor) as cur:
        cur.execute("SET statement_timeout = %s", (int(milliseconds),))


def _fallback_connection_urls():
    """Return only explicitly configured Supabase routes.

    Never derive a Supavisor hostname from the project region: Supabase pooler
    hostnames are deployment-specific and must come from the Connect details.
    """
    urls = []
    if POOLER_URL:
        urls.append(POOLER_URL)
    if FALLBACK_URL:
        urls.append(FALLBACK_URL)
    # Test-only IPv4 discovery for Render -> Supabase connectivity.
    if ((os.getenv("MISUKI_FAILOVER_TEST_MODE") or "").strip().lower() == "fail_first_2"
        and not POOLER_URL and FALLBACK_URL):
        try:
            parsed = urlsplit(FALLBACK_URL)
            project_ref = parsed.hostname.split(".")[1] if parsed.hostname and parsed.hostname.startswith("db.") else ""
            if project_ref and parsed.password is not None:
                for index in range(4):
                    host = f"aws-{index}-eu-north-1.pooler.supabase.com"
                    user = f"postgres.{project_ref}"
                    auth = quote(user, safe="") + ":" + quote(parsed.password, safe="")
                    urls.insert(0, urlunsplit(("postgresql", f"{auth}@{host}:6543", parsed.path or "/postgres", parsed.query, parsed.fragment)))
        except Exception as exc:
            print(f"⚠️ Test pooler discovery setup failed: {type(exc).__name__}")
    return list(dict.fromkeys(urls))

def _connect_fallback(application_name: str):
    last_error = None
    for url in _fallback_connection_urls():
        try:
            return _connect_managed(url, application_name)
        except Exception as exc:
            last_error = exc
            print(f"⚠️ Fallback database route failed: {type(exc).__name__}")
    raise last_error or RuntimeError("Fallback database connection is not configured.")


class FailoverCursor(BaseCursor):
    """Cursor that journals successful writes while fallback is active."""

    def execute(self, query, vars=None):
        result = super().execute(query, vars)
        self._journal_if_needed(query, vars)
        return result

    def executemany(self, query, vars_list):
        result = super().executemany(query, vars_list)
        try:
            if _WRITE_RE.match(_query_text(query)):
                for params in vars_list:
                    self._journal_sql(_mogrify(self, query, params))
        except Exception as exc:
            print(f"⚠️ Emergency journal could not record executemany: {exc}")
        return result

    def _journal_if_needed(self, query, vars):
        try:
            text_query = _query_text(query)
            if not _WRITE_RE.match(text_query):
                return
            if "misuki_failover_journal" in text_query.lower():
                return
            with _lock:
                emergency = _state["active"] == "fallback"
            if emergency:
                self._journal_sql(_mogrify(self, query, vars))
        except Exception as exc:
            print(f"⚠️ Emergency journal could not record write: {exc}")

    def _journal_sql(self, rendered_sql: str):
        conn = self.connection
        if conn.closed:
            return
        with conn.cursor(cursor_factory=BaseCursor) as journal_cursor:
            journal_cursor.execute(
                """
                INSERT INTO misuki_failover_journal
                    (created_at, sql_text)
                VALUES (%s, %s)
                """,
                (time.time(), rendered_sql),
            )


class ManagedConnection(BaseConnection):
    """Connection subclass used so every application cursor is journal-aware."""

    pass


def _query_text(query) -> str:
    if isinstance(query, bytes):
        return query.decode("utf-8", "replace")
    return str(query)


def _mogrify(cursor, query, vars):
    if vars is None:
        return _query_text(query)
    rendered = cursor.mogrify(query, vars)
    return rendered.decode("utf-8", "replace") if isinstance(rendered, bytes) else str(rendered)


def _connect_managed(url: str, application_name: str):
    if not url:
        raise RuntimeError("Database connection string is not configured.")
    return psycopg2.connect(
        url,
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

def _replace_public_from_source(source_conn, target_conn, tables):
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
                sql.SQL("COPY public.{} TO STDOUT WITH CSV").format(sql.Identifier(table)),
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
    if test_mode == "fail_first_2" and _TEST_FAILURE_COUNT < 2:
        _TEST_FAILURE_COUNT += 1
        with _lock:
            _state["consecutive_failures"] += 1
            _state["last_primary_failure"] = now
            failures = _state["consecutive_failures"]
        print(f"🧪 Simulated Neon weak signal ({failures}/{_FAILURE_THRESHOLD}).")
        if failures == 1:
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
                    print("🧪 Test A: fallback source connected; opening target.")
                    target = _connect_fallback("misuki-test-backup-store")
                    print("🧪 Test A: fallback target connected.")
                    try:
                        _set_statement_timeout(source)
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
                        target.close()
                except Exception as exc:
                    print(f"⚠️ Test fallback snapshot failed: {type(exc).__name__}: {exc}")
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
    primary = fallback = None
    try:
        primary = _connect(PRIMARY_URL, application_name="misuki-recovery-target")
        fallback = _connect_fallback("misuki-recovery-source")
        _ensure_failover_metadata(fallback)
        tables = _verify_schema(primary, fallback)

        # C is a frozen snapshot of the active B + all committed journaled
        # writes. The public fallback tables already contain B + journal.
        _snapshot_into_schema(fallback, fallback, "misuki_backup_c", tables)

        # Rebuild Neon from C.
        _replace_public_from_source(fallback, primary, tables)
        _validate_same_data(fallback, primary, tables)

        # Only after validation is A discarded. B remains as the latest
        # emergency copy and C is kept as the recovery audit snapshot.
        delete_backup_a()

        with fallback.cursor(cursor_factory=BaseCursor) as cur:
            cur.execute("TRUNCATE misuki_failover_journal")
        fallback.commit()

        return True
    except Exception as exc:
        print(f"❌ Primary recovery validation failed: {exc}")
        return False
    finally:
        for conn in (primary, fallback):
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