# =========================================================
# MISUKI - POSTGRES FAILOVER / EMERGENCY RECOVERY
# =========================================================
#
# Primary: DATABASE_URL
# Fallback: DATABASE_FALLBACK_URL
#
# The fallback is intentionally inactive until DATABASE_FALLBACK_URL
# is configured. No production behaviour changes without that secret.
#
# Recovery model:
#   A = last confirmed backup
#   B = backup taken while Neon is degraded
#   journal = committed writes made during emergency
#   C = new backup after Neon recovery
#
# A is never deleted while an emergency is active.
# A is only retired after the recovered Neon has produced a new,
# independently validated backup.
# =========================================================

import asyncio
import hashlib
import io
import os
import re
import threading
import time
import uuid

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import connection as PsycopgConnection
from psycopg2.extensions import cursor as PsycopgCursor


PRIMARY_URL = os.getenv("DATABASE_URL")
FALLBACK_URL = os.getenv("DATABASE_FALLBACK_URL")

HEALTH_INTERVAL = max(5, int(os.getenv("DATABASE_HEALTH_INTERVAL", "15")))
WEAK_LATENCY_SECONDS = max(0.25, float(os.getenv("DATABASE_WEAK_LATENCY_SECONDS", "1.5")))
WEAK_FAILURES = max(1, int(os.getenv("DATABASE_WEAK_FAILURES", "2")))
EMERGENCY_FAILURES = max(1, int(os.getenv("DATABASE_EMERGENCY_FAILURES", "3")))

_state_lock = threading.RLock()
_state = {
    "mode": "normal",
    "consecutive_failures": 0,
    "last_latency": None,
    "current_backup": None,
    "previous_backup": None,
    "emergency_started_at": None,
}


class EmergencyJournalCursor(PsycopgCursor):
    """Capture committed DML while the fallback is active."""

    def execute(self, query, vars=None):
        connection = self.connection
        if (
            getattr(connection, "_misuki_emergency", False)
            and not getattr(connection, "_misuki_journaling", False)
            and isinstance(query, (str, bytes))
        ):
            statement = query.decode("utf-8") if isinstance(query, bytes) else query
            if _is_write_statement(statement):
                connection._misuki_pending_journal.append(
                    self.mogrify(query, vars).decode("utf-8")
                )
        return super().execute(query, vars)


class EmergencyJournalConnection(PsycopgConnection):
    """Psycopg connection that journals only committed emergency writes."""

    def __init__(self, dsn=None, *args, **kwargs):
        super().__init__(dsn, *args, **kwargs)
        self._misuki_emergency = True
        self._misuki_journaling = False
        self._misuki_pending_journal = []
        self.cursor_factory = EmergencyJournalCursor

    def commit(self):
        pending = list(self._misuki_pending_journal)
        if pending:
            self._misuki_journaling = True
            try:
                with super().cursor() as cursor:
                    for statement in pending:
                        cursor.execute(
                            """
                            INSERT INTO misuki_emergency_journal
                                (created_at, transaction_id, sql_statement)
                            VALUES (%s, %s, %s)
                            """,
                            (time.time(), uuid.uuid4().hex, statement),
                        )
            finally:
                self._misuki_journaling = False
        super().commit()
        self._misuki_pending_journal.clear()

    def rollback(self):
        super().rollback()
        self._misuki_pending_journal.clear()


def configured():
    return bool(PRIMARY_URL and FALLBACK_URL)


def mode():
    with _state_lock:
        return _state["mode"]


def _connect(url, application_name="misuki-db", emergency=False):
    kwargs = {
        "sslmode": "require",
        "connect_timeout": 3,
        "application_name": application_name,
    }
    if emergency:
        kwargs["connection_factory"] = EmergencyJournalConnection
    return psycopg2.connect(url, **kwargs)


def _ensure_control_schema(connection):
    with connection.cursor() as cursor:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS misuki_failover_backups (
                backup_id UUID PRIMARY KEY,
                created_at DOUBLE PRECISION NOT NULL,
                source TEXT NOT NULL,
                status TEXT NOT NULL,
                table_count INTEGER NOT NULL DEFAULT 0,
                total_bytes BIGINT NOT NULL DEFAULT 0,
                validated_at DOUBLE PRECISION
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS misuki_failover_backup_tables (
                backup_id UUID NOT NULL REFERENCES misuki_failover_backups(backup_id)
                    ON DELETE CASCADE,
                table_name TEXT NOT NULL,
                payload BYTEA NOT NULL,
                sha256 TEXT NOT NULL,
                row_count BIGINT NOT NULL DEFAULT 0,
                PRIMARY KEY (backup_id, table_name)
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS misuki_emergency_journal (
                sequence BIGSERIAL PRIMARY KEY,
                created_at DOUBLE PRECISION NOT NULL,
                transaction_id TEXT NOT NULL,
                sql_statement TEXT NOT NULL
            )
        """)
    connection.commit()


def _list_tables(connection):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT schemaname, tablename
            FROM pg_tables
            WHERE schemaname = 'public'
              AND tablename NOT LIKE 'misuki_failover_%'
              AND tablename <> 'misuki_emergency_journal'
            ORDER BY tablename
        """)
        return [(str(row[0]), str(row[1])) for row in cursor.fetchall()]


def _quote_table(schema, table):
    return sql.SQL("{}.{}").format(
        sql.Identifier(schema),
        sql.Identifier(table),
    )


def _copy_table_binary(connection, schema, table):
    stream = io.BytesIO()
    with connection.cursor() as cursor:
        cursor.copy_expert(
            sql.SQL("COPY {} TO STDOUT WITH (FORMAT binary)").format(
                _quote_table(schema, table)
            ).as_string(connection),
            stream,
        )
        cursor.execute(
            sql.SQL("SELECT COUNT(*) FROM {}").format(
                _quote_table(schema, table)
            )
        )
        row_count = int(cursor.fetchone()[0])
    payload = stream.getvalue()
    return payload, row_count


def _create_backup_sync():
    if not configured():
        return None

    primary = None
    fallback = None
    backup_id = uuid.uuid4()

    try:
        primary = _connect(PRIMARY_URL, "misuki-backup-source")
        fallback = _connect(FALLBACK_URL, "misuki-backup-store")
        _ensure_control_schema(fallback)

        tables = _list_tables(primary)

        with fallback.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO misuki_failover_backups
                    (backup_id, created_at, source, status)
                VALUES (%s, %s, 'neon', 'building')
                """,
                (str(backup_id), time.time()),
            )
        fallback.commit()

        total_bytes = 0

        for schema, table in tables:
            payload, row_count = _copy_table_binary(primary, schema, table)
            digest = hashlib.sha256(payload).hexdigest()

            with fallback.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO misuki_failover_backup_tables
                        (backup_id, table_name, payload, sha256, row_count)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        str(backup_id),
                        f"{schema}.{table}",
                        psycopg2.Binary(payload),
                        digest,
                        row_count,
                    ),
                )
            fallback.commit()
            total_bytes += len(payload)

        with fallback.cursor() as cursor:
            cursor.execute(
                """
                UPDATE misuki_failover_backups
                SET status = 'validated',
                    table_count = %s,
                    total_bytes = %s,
                    validated_at = %s
                WHERE backup_id = %s
                """,
                (len(tables), total_bytes, time.time(), str(backup_id)),
            )
        fallback.commit()

        # Verify every stored payload before considering the backup valid.
        with fallback.cursor() as cursor:
            cursor.execute(
                """
                SELECT table_name, payload, sha256
                FROM misuki_failover_backup_tables
                WHERE backup_id = %s
                ORDER BY table_name
                """,
                (str(backup_id),),
            )
            for table_name, payload, digest in cursor.fetchall():
                if hashlib.sha256(bytes(payload)).hexdigest() != digest:
                    raise RuntimeError(
                        f"Backup validation failed for {table_name}"
                    )

        with _state_lock:
            old_current = _state["current_backup"]
            _state["previous_backup"] = old_current
            _state["current_backup"] = str(backup_id)

        return str(backup_id)

    except Exception:
        if fallback:
            try:
                fallback.rollback()
                with fallback.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM misuki_failover_backups WHERE backup_id = %s",
                        (str(backup_id),),
                    )
                fallback.commit()
            except Exception:
                pass
        raise
    finally:
        if primary:
            primary.close()
        if fallback:
            fallback.close()


async def create_backup():
    if not configured():
        return None
    return await asyncio.to_thread(_create_backup_sync)


def _fallback_has_backup(backup_id):
    if not backup_id or not FALLBACK_URL:
        return False
    connection = _connect(FALLBACK_URL, "misuki-backup-check")
    try:
        _ensure_control_schema(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT status = 'validated'
                FROM misuki_failover_backups
                WHERE backup_id = %s
                """,
                (backup_id,),
            )
            row = cursor.fetchone()
            return bool(row and row[0])
    finally:
        connection.close()


def _connect_fallback(emergency=False):
    connection = _connect(
        FALLBACK_URL,
        "misuki-emergency" if emergency else "misuki-fallback",
        emergency=emergency,
    )
    _ensure_control_schema(connection)
    return connection


def connect_database():
    """
    Return a normal PostgreSQL connection.

    During an emergency, the fallback is preferred. In normal mode, a failed
    primary connection can immediately use the fallback if a validated
    emergency backup exists.
    """
    if not PRIMARY_URL:
        raise RuntimeError("DATABASE_URL is not configured.")

    with _state_lock:
        current_mode = _state["mode"]
        backup_id = _state["current_backup"]

    if current_mode == "emergency" and configured() and _fallback_has_backup(backup_id):
        return _connect_fallback()

    try:
        return _connect(PRIMARY_URL, "misuki-primary")
    except Exception:
        if configured() and backup_id and _fallback_has_backup(backup_id):
            with _state_lock:
                _state["mode"] = "emergency"
                if _state["emergency_started_at"] is None:
                    _state["emergency_started_at"] = time.time()
            return _connect_fallback(emergency=True)
        raise


def _is_write_statement(statement):
    normalized = re.sub(r"^\\s*(?:--[^\\n]*\\n|/\\*.*?\\*/\\s*)*", "", statement or "", flags=re.S)
    return bool(re.match(r"^(INSERT|UPDATE|DELETE|MERGE)\\b", normalized, flags=re.I))


def _journal_statement(connection, transaction_id, statement):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO misuki_emergency_journal
                (created_at, transaction_id, sql_statement)
            VALUES (%s, %s, %s)
            """,
            (time.time(), transaction_id, statement),
        )


def health_check():
    if not PRIMARY_URL:
        return False, None

    started = time.monotonic()
    connection = None
    try:
        connection = _connect(PRIMARY_URL, "misuki-health")
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        connection.close()
        return True, time.monotonic() - started
    except Exception:
        if connection:
            try:
                connection.close()
            except Exception:
                pass
        return False, time.monotonic() - started


def _set_normal():
    with _state_lock:
        _state["mode"] = "normal"
        _state["consecutive_failures"] = 0
        _state["emergency_started_at"] = None


def _start_emergency():
    with _state_lock:
        _state["mode"] = "emergency"
        _state["emergency_started_at"] = time.time()


def _clear_journal():
    connection = _connect_fallback()
    try:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM misuki_emergency_journal")
        connection.commit()
    finally:
        connection.close()


def _delete_backup(backup_id):
    if not backup_id:
        return
    connection = _connect_fallback()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM misuki_failover_backups WHERE backup_id = %s",
                (backup_id,),
            )
        connection.commit()
    finally:
        connection.close()


def _recover_primary_sync(backup_id):
    """
    Restore the latest validated snapshot to Neon, then replay committed
    emergency journal statements. The old backup is intentionally retained
    until a post-recovery backup has been created and validated.
    """
    if not backup_id:
        raise RuntimeError("No validated emergency backup is available.")

    fallback = _connect_fallback()
    primary = _connect(PRIMARY_URL, "misuki-recovery")

    try:
        _ensure_control_schema(fallback)

        with fallback.cursor() as cursor:
            cursor.execute(
                """
                SELECT table_name, payload, sha256
                FROM misuki_failover_backup_tables
                WHERE backup_id = %s
                ORDER BY table_name
                """,
                (backup_id,),
            )
            snapshots = cursor.fetchall()

            cursor.execute(
                """
                SELECT sql_statement
                FROM misuki_emergency_journal
                ORDER BY sequence ASC
                """
            )
            journal = [row[0] for row in cursor.fetchall()]

        # A recovered database must use its existing schema. Data is replaced
        # only after the snapshot payloads have all passed hash validation.
        for table_name, payload, digest in snapshots:
            if hashlib.sha256(bytes(payload)).hexdigest() != digest:
                raise RuntimeError(f"Corrupt backup payload: {table_name}")

        with primary.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
            for table_name, payload, _ in snapshots:
                cursor.execute(
                    sql.SQL("TRUNCATE TABLE {} CASCADE").format(
                        sql.SQL(".").join(
                            sql.Identifier(part) for part in table_name.split(".", 1)
                        )
                    )
                )
                cursor.copy_expert(
                    sql.SQL("COPY {} FROM STDIN WITH (FORMAT binary)").format(
                        sql.SQL(".").join(
                            sql.Identifier(part) for part in table_name.split(".", 1)
                        )
                    ).as_string(primary),
                    io.BytesIO(bytes(payload)),
                )

            # Journal statements are already fully rendered SQL via mogrify.
            for statement in journal:
                cursor.execute(statement)

        primary.commit()
        return True
    except Exception:
        primary.rollback()
        raise
    finally:
        fallback.close()
        primary.close()


async def recover_if_ready():
    if not configured():
        return False

    with _state_lock:
        if _state["mode"] != "emergency":
            return False
        recovery_backup = _state["current_backup"]  # B
        old_backup = _state["previous_backup"]      # A

    if not recovery_backup:
        return False

    ok, _ = await asyncio.to_thread(health_check)
    if not ok:
        return False

    try:
        await asyncio.to_thread(_recover_primary_sync, recovery_backup)

        # C is created from recovered Neon. Only after C is validated is A
        # removed. B remains as the second safety copy.
        new_backup = await create_backup()
        if not new_backup:
            return False

        if old_backup:
            await asyncio.to_thread(_delete_backup, old_backup)

        await asyncio.to_thread(_clear_journal)

        with _state_lock:
            _state["previous_backup"] = recovery_backup  # B
            _state["current_backup"] = new_backup       # C

        _set_normal()
        return True
    except Exception as error:
        print(f"⚠️ Emergency recovery not completed: {type(error).__name__}: {error}")
        return False


async def failover_monitor():
    """
    Monitor Neon without touching it aggressively.

    One slow/failed probe marks the service degraded. Once the degraded
    condition persists, create B. If the service still fails afterwards,
    enter emergency mode. A is retained until recovery has produced C.
    """
    if not configured():
        print("ℹ️ Database failover is inactive: DATABASE_FALLBACK_URL is not configured.")
        return

    try:
        fallback = _connect_fallback()
        fallback.close()
        print("🛡️ Database fallback is configured and reachable.")
    except Exception as error:
        print(f"⚠️ Database fallback is configured but unreachable: {error}")
        return

    while True:
        try:
            ok, latency = await asyncio.to_thread(health_check)

            with _state_lock:
                _state["last_latency"] = latency

            weak = (not ok) or (latency is not None and latency >= WEAK_LATENCY_SECONDS)

            if mode() == "normal":
                if weak:
                    with _state_lock:
                        _state["consecutive_failures"] += 1
                        failures = _state["consecutive_failures"]

                    if failures >= WEAK_FAILURES:
                        with _state_lock:
                            already_backed_up = bool(_state["current_backup"])
                        if not already_backed_up:
                            try:
                                backup = await create_backup()
                                print(f"🛡️ Neon degraded: validated backup {backup} created.")
                            except Exception as error:
                                print(f"⚠️ Could not create degraded-state backup: {error}")

                    if failures >= EMERGENCY_FAILURES:
                        with _state_lock:
                            has_backup = bool(_state["current_backup"])
                        if has_backup:
                            _start_emergency()
                            print("🚨 Neon emergency mode enabled; using fallback + emergency journal.")
                else:
                    with _state_lock:
                        was_degraded = _state["consecutive_failures"] > 0
                        old_backup = _state["previous_backup"]
                        _state["consecutive_failures"] = 0

                    # False alarm: B is now the valid backup, so A is retired.
                    if was_degraded and old_backup and mode() == "normal":
                        try:
                            await asyncio.to_thread(_delete_backup, old_backup)
                            with _state_lock:
                                _state["previous_backup"] = None
                            print("🟢 Neon recovered without emergency; old backup retired.")
                        except Exception as error:
                            print(f"⚠️ Could not retire old backup after false alarm: {error}")

            elif mode() == "emergency":
                if ok and latency is not None and latency < WEAK_LATENCY_SECONDS:
                    recovered = await recover_if_ready()
                    if recovered:
                        print("✅ Neon recovered, C validated, A retired; B + C remain.")

            await asyncio.sleep(HEALTH_INTERVAL)

        except asyncio.CancelledError:
            return
        except Exception as error:
            print(f"⚠️ Database failover monitor error: {type(error).__name__}: {error}")
            await asyncio.sleep(HEALTH_INTERVAL)
