import os
import random
import secrets
import sqlite3
import time
import json
import subprocess
import atexit
import sys
import threading
import hmac
import hashlib
from PIL import Image
from contextlib import contextmanager
  
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse

import requests
from pywebpush import webpush, WebPushException
import psycopg2
import psycopg2.extras
from psycopg2.pool import ThreadedConnectionPool
from database_manager import check_primary, get_connection as managed_database_connection, status as database_failover_status, prepare_backup_a_if_requested
from theme_manager import get_theme

# Controlled one-shot failover snapshot for Test/maintenance validation.
# It only runs when MISUKI_FORCE_BACKUP_A is explicitly enabled.
prepare_backup_a_if_requested()

from flask import (
    Flask,
    redirect,
    session,
    request,
    jsonify,
    render_template,
    make_response,
    send_from_directory,
    g
)

from dotenv import load_dotenv
from werkzeug.middleware.proxy_fix import ProxyFix


APP_START_TIME = time.time()


# =========================================================
# ENVIRONMENT
# =========================================================

load_dotenv(
    override=False
)

VERSION_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "misuki_version.json")

def get_misuki_version():
    try:
        with open(VERSION_FILE, "r", encoding="utf-8") as file:
            state = json.load(file)
        version = str(state.get("bot_version") or "").strip()
        if version:
            return version
    except Exception:
        pass
    return "1.0.0"

MISUKI_VERSION = get_misuki_version()

# =========================================================
# PATHS
# =========================================================

BASE_DIR = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)
    )
)

WEBSITE_DIR = os.path.join(
    BASE_DIR,
    "website"
)

CSS_DIR = os.path.join(
    BASE_DIR,
    "css"
)

JS_DIR = os.path.join(
    BASE_DIR,
    "js"
)

ASSETS_DIR = os.path.join(
    BASE_DIR,
    "assets"
)

STATIC_DIR = os.path.join(
    BASE_DIR,
    "static"
)


# =========================================================
# CONFIGURATION
# =========================================================

CLIENT_ID = os.getenv(
    "DISCORD_CLIENT_ID"
)

CLIENT_SECRET = os.getenv(
    "DISCORD_CLIENT_SECRET"
)

# Mantido apenas para compatibilidade.
# O LOGIN usa exclusivamente:
# DISCORD_LOGIN_REDIRECT_URI
DISCORD_REDIRECT_URI = os.getenv(
    "DISCORD_REDIRECT_URI"
)

DISCORD_LOGIN_REDIRECT_URI = os.getenv(
    "DISCORD_LOGIN_REDIRECT_URI"
)

BOT_TOKEN = (
    os.getenv("DISCORD_BOT_TOKEN")
    or os.getenv("DISCORD_TOKEN")
)

VAPID_PUBLIC_KEY = (
    os.getenv("VAPID_PUBLIC_KEY")
    or ""
).strip()

VAPID_PRIVATE_KEY = (
    os.getenv("VAPID_PRIVATE_KEY")
    or ""
).strip()

VAPID_SUBJECT = (
    os.getenv(
        "VAPID_SUBJECT",
        "https://misuki.onrender.com"
    )
    or "https://misuki.onrender.com"
).strip()

DATABASE_URL = os.getenv(
    "DATABASE_URL"
)

SECRET_KEY = os.getenv(
    "FLASK_SECRET_KEY"
)


OWNER_DISCORD_ID = (os.getenv("OWNER_DISCORD_ID") or os.getenv("OWNER_ID") or "1146083816503529545").strip()

ADMIN_DISCORD_IDS = {
    str(admin_id).strip()
    for admin_id in os.getenv("ADMIN_DISCORD_IDS", "").split(",")
    if admin_id.strip()
}

# Owner and configured admins are the canonical staff identities for app actions.
if OWNER_DISCORD_ID:
    ADMIN_DISCORD_IDS.add(OWNER_DISCORD_ID)

try:
    PORT = int(
        os.getenv(
            "PORT",
            "5000"
        )
    )
except (
    ValueError,
    TypeError
):
    PORT = 5000


# =========================================================
# PAYPAL CONFIGURATION
# =========================================================

PAYPAL_CLIENT_ID = (
    os.getenv(
        "PAYPAL_CLIENT_ID"
    )
    or ""
).strip()

PAYPAL_CLIENT_SECRET = (
    os.getenv(
        "PAYPAL_CLIENT_SECRET"
    )
    or ""
).strip()

PAYPAL_MODE = os.getenv(
    "PAYPAL_MODE",
    "live"
).strip().lower()

if PAYPAL_MODE not in (
    "sandbox",
    "live"
):

    PAYPAL_MODE = "sandbox"

if PAYPAL_MODE == "live":

    PAYPAL_API_BASE = (
        "https://api-m.paypal.com"
    )

else:

    PAYPAL_API_BASE = (
        "https://api-m.sandbox.paypal.com"
    )

PAYPAL_CURRENCY = os.getenv(
    "PAYPAL_CURRENCY",
    "EUR"
).strip().upper()

if not PAYPAL_CURRENCY:

    PAYPAL_CURRENCY = "EUR"


# =========================================================
# ADVERTISEMENT PRICES
# =========================================================

ADVERTISEMENT_PRICES = {
    7: Decimal("0.99"),
    14: Decimal("1.50"),
    30: Decimal("2.50")
}


# =========================================================
# COOKIE CONFIGURATION
# =========================================================

app = Flask(
    __name__,
    template_folder=WEBSITE_DIR,
    static_folder=None
)

app.secret_key = SECRET_KEY

COOKIE_SECURE = (
    os.getenv(
        "COOKIE_SECURE",
        "true" if os.getenv("RENDER") else "false"
    ).strip().lower()
    == "true"
)

app.config["PROPAGATE_EXCEPTIONS"] = True

# Dedicated Test-only failover validation.
# The validator is scheduled after the web process starts. It is isolated
# from the normal health monitor, so startup probes cannot consume its state.

@app.route("/api/test/failover", methods=["GET"])
def controlled_failover_test():
    """Run the deterministic failover validation only on the Test service."""
    expected=os.getenv("MISUKI_FAILOVER_TEST_KEY","").strip()
    provided=request.headers.get("X-Misuki-Test-Key","").strip() or str(request.args.get("key") or "").strip()
    if not expected or not hmac.compare_digest(provided, expected):
        return jsonify({"ok":False,"error":"Not authorized."}),403
    if (os.getenv("MISUKI_FAILOVER_TEST_MODE") or "").strip().lower()!="full":
        return jsonify({"ok":False,"error":"Failover test mode is not enabled."}),409
    try:
        from database_manager import _autorun_controlled_failover_test
        threading.Thread(target=_autorun_controlled_failover_test, name="misuki-failover-test-manual", daemon=True).start()
        return jsonify({"ok":True,"started":True})
    except Exception as exc:
        print(f"❌ Could not start controlled failover test: {type(exc).__name__}: {exc}")
        return jsonify({"ok":False,"error":"Could not start failover test."}),500


@app.route("/assets/images/pwa-icon-<int:size>.png")
def pwa_icon(size):
    """Serve exact-size PNG icons required by Chromium PWA installability."""
    if size not in (192, 512):
        return jsonify({"error": "Unsupported PWA icon size."}), 404
    try:
        source_path = os.path.join(BASE_DIR, "static", "assets", "images", "icon.png")
        with Image.open(source_path) as source:
            image = source.convert("RGBA")
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            left = (size - image.width) // 2
            top = (size - image.height) // 2
            canvas.alpha_composite(image, (left, top))
            output = __import__("io").BytesIO()
            canvas.save(output, format="PNG", optimize=True)
        response = make_response(output.getvalue())
        response.headers["Content-Type"] = "image/png"
        response.headers["Cache-Control"] = "public, max-age=86400"
        return response
    except Exception as error:
        print(f"❌ Could not generate PWA icon {size}x{size}: {type(error).__name__}: {error}")
        return jsonify({"error": "PWA icon unavailable."}), 500


app.config["SESSION_COOKIE_HTTPONLY"] = True

app.config["SESSION_COOKIE_SAMESITE"] = (
    "None"
    if COOKIE_SECURE
    else "Lax"
)

app.config["SESSION_COOKIE_SECURE"] = (
    COOKIE_SECURE
)

app.config["SESSION_REFRESH_EACH_REQUEST"] = True

app.config["SESSION_COOKIE_NAME"] = (
    "misuki_session"
)

app.config["PERMANENT_SESSION_LIFETIME"] = (
    timedelta(days=30)
)

app.wsgi_app = ProxyFix(
    app.wsgi_app,
    x_for=1,
    x_proto=1,
    x_host=1
)


# =========================================================
# REQUEST CACHE
# =========================================================
#
# Estes caches existem apenas durante o request atual.
#
# Antes:
#
#   get_user()
#       -> Discord API
#
#   is_admin()
#       -> get_user()
#       -> Discord API outra vez
#
# Agora:
#
#   get_user()
#       -> Discord API
#
#   is_admin()
#       -> usa o mesmo resultado
#
# O mesmo acontece com guilds do utilizador, guilds do bot
# e licenças.
# =========================================================


# =========================================================
# TEMPLATE HELPERS
# =========================================================

def format_short_datetime(value):
    if not value:
        return "—"

    try:
        if isinstance(value, datetime):
            parsed = value
        else:
            text = str(value).strip()
            parsed = datetime.fromisoformat(
                text.replace("Z", "+00:00")
            )

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed.astimezone(timezone.utc).strftime(
            "%d/%m/%Y %H:%M"
        )

    except Exception:
        return str(value)


app.jinja_env.filters["short_datetime"] = format_short_datetime

# A fresh token is rendered into every write form. The database consumes it
# atomically, so repeated clicks/retries with the same request token can never
# create duplicate submissions.
app.jinja_env.globals["submission_token"] = (
    lambda: secrets.token_urlsafe(32)
)


@app.context_processor
def inject_template_helpers():

    return {
        "is_admin": is_admin
    }


# =========================================================
# BROWSER CACHE CONTROL
# =========================================================
#
# HTML pages must always revalidate so a newly deployed version of the site
# cannot remain stuck on an older cached base.html. Versioned CSS/JS assets
# keep their own cache-busting query strings.
# =========================================================

@app.after_request
def prevent_html_cache(response):
    content_type = response.headers.get("Content-Type", "").lower()

    if "text/html" in content_type:
        response.headers["Cache-Control"] = (
            "no-store, no-cache, must-revalidate, max-age=0"
        )
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"

    return response

# =========================================================
# MAINTENANCE MODE
# =========================================================

MAINTENANCE_API_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "")
MAINTENANCE_STATE = {
    "active": False,
    "estimated": "Not specified",
    "changes": "Maintenance work in progress.",
    "scope": "both",
    "started_at": 0.0,
    "duration_seconds": 0,
    "bot_version": MISUKI_VERSION or "Unspecified",
    "site_version": os.getenv("SITE_VERSION", "").strip() or "Unspecified",
}
MAINTENANCE_LOCK = threading.Lock()


def get_maintenance_state():
    with MAINTENANCE_LOCK:
        state = dict(MAINTENANCE_STATE)

    duration = float(state.get("duration_seconds") or 0)
    started = float(state.get("started_at") or 0)
    if state.get("active") and duration > 0 and started > 0:
        if time.time() >= started + duration:
            with MAINTENANCE_LOCK:
                # The bot remains the source of Discord-side completion and
                # announcements, but the site can safely expire its own page
                # even if the web process has not received the next sync yet.
                MAINTENANCE_STATE["active"] = False
                state = dict(MAINTENANCE_STATE)

    return state


@app.before_request
def maintenance_guard():
    """Serve the standalone maintenance page before normal site routes."""
    path = request.path

    if path in {"/maintenance", "/api/maintenance", "/call", "/manifest.json", "/service-worker.js"}:
        return None

    state = get_maintenance_state()
    if not state.get("active"):
        return None

    scope=state.get("scope") or "both"
    if path.startswith("/app") or path.startswith("/installed-app"):
        if scope not in {"app","both"}:
            return None
    elif scope == "app":
        return None

    return _maintenance_response(state)


def _maintenance_response(state):
    return render_template(
        "maintenance.html",
        estimated=state.get("estimated") or "Not specified",
        changes=state.get("changes") or "Maintenance work in progress.",
        scope=state.get("scope") or "both",
        started_at=state.get("started_at") or 0,
        bot_version=state.get("bot_version") or "Unspecified",
        site_version=state.get("site_version") or "Unspecified",
    ), 503


@app.route("/maintenance")
def maintenance_page():
    state = get_maintenance_state()
    if not state.get("active"):
        return redirect("/")
    return _maintenance_response(state)


@app.route("/api/notifications/test-push", methods=["POST"])
def test_push_notification():
    token = request.headers.get("X-Misuki-Bot-Token", "")
    if not MAINTENANCE_API_TOKEN or not hmac.compare_digest(token, MAINTENANCE_API_TOKEN):
        return jsonify({"error": "Unauthorized"}), 401

    payload = request.get_json(silent=True) or {}
    user_id = str(payload.get("user_id") or "").strip()
    if not user_id:
        return jsonify({"error": "user_id is required"}), 400

    try:
        with managed_database_connection(application_name="misuki-push-test") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) FROM notification_subscriptions WHERE user_id = %s",
                    (user_id,),
                )
                subscriptions = int(cursor.fetchone()[0] or 0)
    except Exception as error:
        print(f"❌ Could not count push subscriptions for test: {error}")
        return jsonify({"error": "Could not access notification subscriptions"}), 500

    if subscriptions <= 0:
        print(
            f"ℹ️ Push test readiness: user={user_id}, "
            "no stored browser subscription."
        )
        return jsonify({
            "ok": True,
            "ready": False,
            "subscriptions": 0,
            "sent": 0,
            "error": "No browser push subscription is registered for this account yet.",
        }), 200

    sent = send_web_push_notification(
        user_id,
        "Misuki Push Test",
        "This is a temporary test notification from Misuki.",
        "/app#notifications",
    )
    return jsonify({
        "ok": sent > 0,
        "ready": True,
        "subscriptions": subscriptions,
        "sent": sent,
        "error": None if sent > 0 else "Web Push delivery failed. Check the push subscription and VAPID configuration.",
    }), 200


@app.route("/api/maintenance", methods=["POST"])
def maintenance_api():
    token = request.headers.get("X-Misuki-Bot-Token", "")
    if not MAINTENANCE_API_TOKEN or not hmac.compare_digest(
        token,
        MAINTENANCE_API_TOKEN
    ):
        return jsonify({"error": "Unauthorized"}), 401

    payload = request.get_json(silent=True) or {}

    active = bool(payload.get("active"))
    scope = str(payload.get("scope") or "both").lower()
    if scope not in {"bot", "site", "app", "both"}:
        scope = "both"

    with MAINTENANCE_LOCK:
        MAINTENANCE_STATE.update({
            "active": active,
            "estimated": str(payload.get("estimated") or "Not specified"),
            "changes": str(payload.get("changes") or "Maintenance work in progress."),
            "scope": scope,
            "started_at": float(payload.get("started_at") or time.time()),
            "duration_seconds": max(0, int(payload.get("duration_seconds") or 0)),
            "bot_version": str(payload.get("bot_version") or MISUKI_VERSION or "Unspecified"),
            "site_version": str(
                payload.get("site_version")
                or os.getenv("SITE_VERSION", "").strip()
                or "Unspecified"
            ),
        })

    return jsonify({
        "ok": True,
        "active": active,
        "scope": scope,
    })


# =========================================================
# SERVICE AVAILABILITY / ERROR PAGES
# =========================================================

DATABASE_AVAILABILITY_CACHE_TTL = 30
_database_availability_cache = {
    "checked_at": 0.0,
    "available": True,
}


def _database_is_available():
    """Check the database that Misuki can actually use, including failover."""
    now = time.time()

    if (
        now - _database_availability_cache["checked_at"]
        < DATABASE_AVAILABILITY_CACHE_TTL
    ):
        return _database_availability_cache["available"]

    available = False

    try:
        # Never judge availability from DATABASE_URL alone. The failover
        # manager is the source of truth and may currently be serving the
        # application from the emergency database.
        with managed_database_connection(
            application_name="misuki-availability"
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        available = True
    except Exception as error:
        print(f"⚠️ Database availability check failed: {error}")
        available = False

    _database_availability_cache["checked_at"] = now
    _database_availability_cache["available"] = available
    return available


@app.before_request
def database_availability_guard():
    """Record database availability without taking the whole website offline.

    PostgreSQL is a dependency of individual services, not of the entire
    website. Neon may be unavailable while the Supabase fallback is healthy,
    and even if both databases fail, static/public pages should remain
    accessible. Database-dependent endpoints are responsible for reporting
    their own degraded state.
    """
    try:
        g.database_available = _database_is_available()
    except Exception as error:
        print(f"⚠️ Could not determine database availability: {error}")
        g.database_available = False

    return None


def _availability_error_response(
    title,
    message,
    status_code
):
    # Deliberately use a standalone template. It must remain renderable when
    # PostgreSQL is the component that failed.
    return render_template(
        "error.html",
        title=title,
        message=message,
        status_code=status_code
    ), status_code


def get_bot_runtime_status():
    """Read bot health without touching PostgreSQL."""
    default = {
        "status": "Offline",
        "last_seen": 0,
        "version": MISUKI_VERSION
    }

    try:
        with open(
            os.path.join(
                BASE_DIR,
                "data",
                "bot_runtime_status.json"
            ),
            "r",
            encoding="utf-8"
        ) as file:
            payload = json.load(file)

        if not isinstance(payload, dict):
            return default

        last_seen = float(payload.get("last_seen") or 0)
        age = max(0, time.time() - last_seen) if last_seen else float("inf")
        gateway_connected = bool(payload.get("gateway_connected", False))
        ready = bool(payload.get("ready", False))
        status = str(payload.get("status") or "Offline")

        # The runtime heartbeat is intentionally independent of PostgreSQL.
        # A healthy bot must have a fresh heartbeat AND an active Discord
        # Gateway/ready state. A stale heartbeat is treated as offline quickly.
        if age > 45 or not gateway_connected or not ready:
            status = "Offline"

        return {
            "status": status,
            "last_seen": last_seen,
            "heartbeat_age": round(age, 1) if age != float("inf") else None,
            "gateway_connected": gateway_connected,
            "ready": ready,
            "guild_count": int(payload.get("guild_count") or 0),
            "latency": payload.get("latency"),
            "version": str(payload.get("version") or MISUKI_VERSION)
        }
    except Exception:
        return default


@app.route("/api/bot-status")
def bot_status():
    """Lightweight bot status endpoint; no PostgreSQL access."""
    return jsonify(get_bot_runtime_status())


@app.route("/download")
def download_page():
    """Standalone Misuki PWA download/install page."""
    response = make_response(render_template("pwa.html"))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route("/pwa.html")
def pwa_page_compat():
    """Compatibility URL for the standalone PWA install page."""
    return redirect("/download")


@app.route("/app")
def pwa_app_shell():
    """Stable standalone entry point for both new and existing Misuki PWA installs."""
    response = make_response(render_template("installed_app.html"))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route("/installed-app")
def installed_app():
    """Dedicated mobile-first entry point for the installed Misuki PWA."""
    response = make_response(render_template("installed_app.html"))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route("/database-error")
def database_error_page():
    """Standalone availability page; deliberately independent from PostgreSQL."""
    return _availability_error_response(
        "Misuki Temporarily Unavailable",
        "Misuki's database is temporarily unavailable. Our staff is already working on it. The service will resume responding as soon as the connection is restored.",
        503
    )


@app.errorhandler(psycopg2.OperationalError)
def handle_database_operational_error(error):
    print(f"⚠️ PostgreSQL unavailable: {error}")
    return _availability_error_response(
        "Database Temporarily Unavailable",
        "Misuki could not connect to the database at this time. "
        "Please try again in a few minutes.",
        503
    )


@app.errorhandler(psycopg2.InterfaceError)
def handle_database_interface_error(error):
    print(f"⚠️ PostgreSQL connection error: {error}")
    return _availability_error_response(
        "Database Temporarily Unavailable",
        "The connection to Misuki's database was interrupted. "
        "Please try again in a few minutes.",
        503
    )


@app.errorhandler(404)
def handle_not_found(error):
    return _availability_error_response(
        "🔎 Page Not Found",
        "The page you are looking for does not exist or is no longer available.",
        404
    )


@app.errorhandler(502)
def handle_bad_gateway(error):
    return _availability_error_response(
        "⚠️ Bad Gateway",
        "Misuki could not reach an upstream service at this time. Our staff is already working on it. Please try again in a few minutes.",
        502
    )


@app.errorhandler(500)
def handle_internal_server_error(error):
    print(
        f"❌ Internal server error: {type(error).__name__}: {error}",
        flush=True,
    )
    try:
        traceback.print_exc()
    except Exception:
        pass
    return _availability_error_response(
        "⚠️ Something Went Wrong",
        "Misuki encountered an unexpected error. "
        "Please try again in a few moments.",
        500
    )


@app.errorhandler(503)
def handle_service_unavailable(error):
    return _availability_error_response(
        "🔧 Misuki Temporarily Unavailable",
        "The service is temporarily unavailable. Our staff is already working on it. Please try again in a few minutes.",
        503
    )





# =========================================================
# STATIC FILES
# =========================================================

@app.route("/static/<path:filename>")
def static_files(filename):

    # Keep compatibility with both asset folder layouts.
    root_file = os.path.join(
        BASE_DIR,
        filename
    )

    if os.path.isfile(root_file):

        return send_from_directory(
            BASE_DIR,
            filename
        )

    return send_from_directory(
        STATIC_DIR,
        filename
    )


# =========================================================
# STATIC CSS
# =========================================================

@app.route("/css/<path:filename>")
def static_css(filename):

    return send_from_directory(
        CSS_DIR,
        filename
    )


# =========================================================
# STATIC JAVASCRIPT
# =========================================================

@app.route("/js/<path:filename>")
def static_js(filename):

    return send_from_directory(
        JS_DIR,
        filename
    )


# =========================================================
# ASSETS
# =========================================================

@app.route("/favicon.ico")
def favicon():
    # Keep the conventional browser favicon in sync with the active festive
    # theme, including browsers that request /favicon.ico directly.
    theme_files = {
        "newyear": ("festive-newyear.svg", "image/svg+xml"),
        "valentines": ("festive-valentines.svg", "image/svg+xml"),
        "carnival": ("festive-carnival.svg", "image/svg+xml"),
        "easter": ("festive-easter.svg", "image/svg+xml"),
        "saojoao": ("festive-saojoao.svg", "image/svg+xml"),
        "halloween": ("favicon-halloween.webp", "image/webp"),
        "christmas": ("festive-christmas.svg", "image/svg+xml"),
    }
    theme = str(get_theme().get("theme") or "default").strip().lower()
    filename, mimetype = theme_files.get(theme, ("favicon.png", "image/png"))
    response = send_from_directory(
        os.path.join(ASSETS_DIR, "images"),
        filename,
        mimetype=mimetype
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@app.route("/assets/<path:filename>")
def assets(filename):

    return send_from_directory(
        ASSETS_DIR,
        filename
    )


# =========================================================
# DISCORD API
# =========================================================

DISCORD_API = (
    "https://discord.com/api/v10"
)

DISCORD_OAUTH_URL = (
    "https://discord.com/oauth2/authorize"
)

DISCORD_TOKEN_URL = (
    f"{DISCORD_API}/oauth2/token"
)


# =========================================================
# DATABASE
# =========================================================

# PostgreSQL connection reuse
#
# The old implementation opened a brand-new TCP/PostgreSQL connection for
# every query. With Neon, that creates unnecessary connection churn. Keep a
# very small per-process pool instead. The pool is deliberately small because
# Render can run more than one web worker and the Discord bot also uses the
# database.
DATABASE_POOL_MAX = max(
    1,
    min(
        int(os.getenv("DATABASE_POOL_MAX", "2")),
        4
    )
)

_database_pool = None
_database_pool_lock = threading.Lock()

# Short cross-request caches. They deliberately live only in the web process:
# they reduce repeated Neon reads while keeping the UI responsive. Writes
# invalidate the affected cache immediately, so normal changes still appear
# without waiting for the TTL.
LICENSE_CACHE_TTL = max(
    5,
    min(
        int(os.getenv("LICENSE_CACHE_TTL", "20")),
        60
    )
)

_license_memory_cache = {}
_license_memory_cache_lock = threading.Lock()

# Discord guild lists change far less often than normal page navigation.
# Keep a short per-process cache so every page does not wait on Discord again.
USER_GUILDS_CACHE_TTL = max(
    10,
    min(
        int(os.getenv("USER_GUILDS_CACHE_TTL", "30")),
        120
    )
)

_user_guilds_memory_cache = {}
_user_guilds_memory_cache_lock = threading.Lock()

REVIEW_ANONYMOUS_CACHE_TTL = max(
    5,
    min(
        int(os.getenv("REVIEW_ANONYMOUS_CACHE_TTL", "15")),
        60
    )
)

_review_anonymous_cache = {
    "expires_at": 0.0,
    "amount": 0,
    "reviews": []
}
_review_anonymous_cache_lock = threading.Lock()

STATISTICS_CACHE_TTL = max(
    10,
    min(
        int(os.getenv("STATISTICS_CACHE_TTL", "30")),
        120
    )
)

_statistics_memory_cache = {
    "expires_at": 0.0,
    "snapshot": None
}
_statistics_memory_cache_lock = threading.Lock()


def _get_database_pool():
    global _database_pool

    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is not configured."
        )

    if _database_pool is None:
        with _database_pool_lock:
            if _database_pool is None:
                _database_pool = ThreadedConnectionPool(
                    1,
                    DATABASE_POOL_MAX,
                    DATABASE_URL,
                    sslmode="require",
                    connect_timeout=3,
                    application_name="misuki-web"
                )

    return _database_pool


@contextmanager
def database_connection():
    """
    Use the central failover manager for every web database operation.

    The dashboard, licenses, reviews and other web features must not bypass
    the A -> B -> Emergency Journal -> C failover path through a legacy
    direct-Neon pool. In particular, when Neon is exhausted, these reads must
    transparently use the healthy Supabase fallback.
    """
    with managed_database_connection(application_name="misuki-web") as connection:
        yield connection


# =========================================================
# DATABASE SETUP
# =========================================================

def create_database():

    if not DATABASE_URL:

        print(
            "⚠️ Database initialization skipped."
        )

        return

    try:

        with database_connection() as connection:

            with connection.cursor() as cursor:

                # -------------------------------------------------
                # LICENSES
                # -------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS licenses (

                        guild_id BIGINT PRIMARY KEY,

                        license_key TEXT UNIQUE NOT NULL,

                        status TEXT NOT NULL
                            DEFAULT 'active',

                        expires_at TEXT,

                        created_at TEXT NOT NULL

                    )
                    """
                )

                # -------------------------------------------------
                # REVIEWS
                # -------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS reviews (

                        id SERIAL PRIMARY KEY,

                        user_id TEXT NOT NULL,

                        username TEXT NOT NULL,

                        avatar TEXT,

                        review TEXT NOT NULL,

                        rating INTEGER NOT NULL,

                        created_at TEXT NOT NULL,

                        updated_at TEXT

                    )
                    """
                )

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS review_replies (
                        id SERIAL PRIMARY KEY,
                        review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
                        user_id TEXT NOT NULL,
                        username TEXT NOT NULL,
                        avatar TEXT,
                        reply TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS review_votes (
                        id SERIAL PRIMARY KEY,
                        review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
                        user_id TEXT NOT NULL,
                        vote SMALLINT NOT NULL CHECK (vote IN (-1, 1)),
                        created_at TEXT NOT NULL,
                        UNIQUE (review_id, user_id)
                    )
                    """
                )

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS review_reply_votes (
                        id SERIAL PRIMARY KEY,
                        reply_id INTEGER NOT NULL REFERENCES review_replies(id) ON DELETE CASCADE,
                        user_id TEXT NOT NULL,
                        vote SMALLINT NOT NULL CHECK (vote IN (-1, 1)),
                        created_at TEXT NOT NULL,
                        UNIQUE (reply_id, user_id)
                    )
                    """
                )

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS submission_tokens (
                        token TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )

                cursor.execute(
                    """
                    ALTER TABLE reviews
                    ADD COLUMN IF NOT EXISTS avatar TEXT
                    """
                )

                cursor.execute(
                    """
                    ALTER TABLE reviews
                    ADD COLUMN IF NOT EXISTS updated_at TEXT
                    """
                )

                # -------------------------------------------------
                # VERIFICATION REQUESTS
                # -------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS verification_requests (

                        id BIGSERIAL PRIMARY KEY,

                        guild_id BIGINT NOT NULL,

                        user_id BIGINT NOT NULL,

                        username TEXT,

                        status TEXT NOT NULL DEFAULT 'pending',

                        created_at DOUBLE PRECISION NOT NULL,

                        processed_at DOUBLE PRECISION,

                        UNIQUE (guild_id, user_id)

                    )
                    """
                )

                # -------------------------------------------------
                # ADVERTISEMENTS
                # -------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS advertisements (

                        id SERIAL PRIMARY KEY,

                        user_id TEXT NOT NULL,

                        username TEXT NOT NULL,

                        title TEXT NOT NULL,

                        description TEXT NOT NULL,

                        image_url TEXT,

                        target_url TEXT NOT NULL,

                        status TEXT NOT NULL
                            DEFAULT 'pending',

                        rejection_reason TEXT,

                        approval_reason TEXT,

                        duration_days INTEGER NOT NULL
                            DEFAULT 7,

                        start_at TEXT,

                        end_at TEXT,

                        created_at TEXT NOT NULL,

                        updated_at TEXT NOT NULL

                    )
                    """
                )

                cursor.execute(
                    """
                    ALTER TABLE advertisements
                    ADD COLUMN IF NOT EXISTS duration_days
                    INTEGER NOT NULL DEFAULT 7
                    """
                )

                cursor.execute(
                    """
                    ALTER TABLE advertisements
                    ADD COLUMN IF NOT EXISTS approval_reason TEXT
                    """
                )

                # -------------------------------------------------
                # WEB PUSH NOTIFICATION SUBSCRIPTIONS
                # -------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS notification_subscriptions (

                        id SERIAL PRIMARY KEY,

                        user_id TEXT NOT NULL,

                        endpoint TEXT UNIQUE NOT NULL,

                        p256dh TEXT NOT NULL,

                        auth TEXT NOT NULL,

                        created_at TEXT NOT NULL,

                        updated_at TEXT NOT NULL

                    )
                    """
                )

                # -------------------------------------------------
                # IN-SITE NOTIFICATIONS
                # -------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS notifications (
                        id SERIAL PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        type TEXT NOT NULL,
                        title_key TEXT NOT NULL,
                        body_key TEXT NOT NULL,
                        payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                        url TEXT NOT NULL DEFAULT '/advertise/status',
                        is_read BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TEXT NOT NULL
                    )
                    """
                )

                # -------------------------------------------------
                # ADVERTISEMENT PAYMENTS
                # -------------------------------------------------

                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS advertisement_payments (

                        id SERIAL PRIMARY KEY,

                        advertisement_id INTEGER
                            REFERENCES advertisements(id)
                            ON DELETE CASCADE,

                        user_id TEXT NOT NULL,

                        provider TEXT NOT NULL
                            DEFAULT 'paypal',

                        provider_payment_id TEXT,

                        amount NUMERIC(10, 2),

                        currency TEXT
                            DEFAULT 'EUR',

                        status TEXT NOT NULL
                            DEFAULT 'not_configured',

                        created_at TEXT NOT NULL,

                        updated_at TEXT NOT NULL

                    )
                    """
                )

                # -------------------------------------------------
                # PAYPAL MIGRATION
                # -------------------------------------------------

                cursor.execute(
                    """
                    ALTER TABLE advertisement_payments
                    ADD COLUMN IF NOT EXISTS provider_order_id TEXT
                    """
                )

                cursor.execute(
                    """
                    ALTER TABLE advertisement_payments
                    ADD COLUMN IF NOT EXISTS provider_capture_id TEXT
                    """
                )

            connection.commit()

        print(
            "✅ PostgreSQL database initialized."
        )

    except Exception as error:

        print(
            f"❌ Database initialization error: {error}"
        )


create_database()


# =========================================================
# TIME
# =========================================================

def utc_now():

    return datetime.now(
        timezone.utc
    )


def parse_datetime(value):

    if not value:
        return None

    try:

        parsed = datetime.fromisoformat(
            str(value)
        )

    except (
        ValueError,
        TypeError
    ):

        return None

    if parsed.tzinfo is None:

        parsed = parsed.replace(
            tzinfo=timezone.utc
        )

    return parsed.astimezone(
        timezone.utc
    )


# =========================================================
# URL VALIDATION
# =========================================================

def valid_http_url(value):

    if not value:
        return False

    try:

        parsed = urlparse(
            str(value).strip()
        )

    except Exception:

        return False

    return (
        parsed.scheme.lower()
        in (
            "http",
            "https"
        )
        and bool(
            parsed.netloc
        )
    )


def safe_next_url(value):

    if not value:
        return "/dashboard"

    value = str(
        value
    ).strip()

    if not value.startswith("/"):
        return "/dashboard"

    if value.startswith("//"):
        return "/dashboard"

    return value


# =========================================================
# PAYPAL HELPERS
# =========================================================

def paypal_is_configured():

    return bool(
        PAYPAL_CLIENT_ID
        and PAYPAL_CLIENT_SECRET
    )


def paypal_get_access_token():

    if not paypal_is_configured():

        raise RuntimeError(
            "PayPal is not configured."
        )

    try:

        response = requests.post(
            f"{PAYPAL_API_BASE}/v1/oauth2/token",
            auth=(
                PAYPAL_CLIENT_ID,
                PAYPAL_CLIENT_SECRET
            ),
            data={
                "grant_type":
                    "client_credentials"
            },
            headers={
                "Accept":
                    "application/json",
                "Accept-Language":
                    "en_US",
                "Content-Type":
                    "application/x-www-form-urlencoded"
            },
            timeout=15
        )

    except requests.RequestException as error:

        print(
            f"❌ PayPal authentication request error: {error}"
        )

        raise RuntimeError(
            "Could not contact PayPal."
        ) from error

    if response.status_code != 200:

        print(
            "❌ PayPal authentication failed.",
            flush=True
        )

        print(
            f"   HTTP status: {response.status_code}",
            flush=True
        )

        try:

            error_data = response.json()

            print(
                f"   Name: {error_data.get('name')}"
            )

            print(
                f"   Message: {error_data.get('message')}"
            )

            print(
                f"   Debug ID: {error_data.get('debug_id')}"
            )

            for detail in error_data.get("details", []):

                print(
                    "   Detail: "
                    f"{detail.get('issue')} | "
                    f"{detail.get('description')} | "
                    f"field={detail.get('field')} | "
                    f"value={detail.get('value')}"
                )

        except ValueError:

            print(
                f"   Response: {response.text[:2000]}"
            )

        raise RuntimeError(
            "PayPal authentication failed."
        )

    try:

        data = response.json()

    except ValueError as error:

        raise RuntimeError(
            "PayPal returned invalid authentication data."
        ) from error

    access_token = data.get(
        "access_token"
    )

    if not access_token:

        raise RuntimeError(
            "PayPal did not return an access token."
        )

    return access_token


def paypal_create_order(
    advertisement_id,
    title,
    duration_days,
    amount
):

    if not paypal_is_configured():

        raise RuntimeError(
            "PayPal is not configured."
        )

    print(
        "💳 PayPal order creation started.",
        flush=True
    )

    print(
        f"   Mode: {PAYPAL_MODE}",
        flush=True
    )

    print(
        f"   API: {PAYPAL_API_BASE}",
        flush=True
    )

    print(
        f"   Currency: {PAYPAL_CURRENCY}",
        flush=True
    )

    print(
        f"   Client ID configured: {bool(PAYPAL_CLIENT_ID)}",
        flush=True
    )

    print(
        f"   Client Secret configured: {bool(PAYPAL_CLIENT_SECRET)}",
        flush=True
    )

    print(
        "💳 Requesting PayPal OAuth access token...",
        flush=True
    )

    access_token = paypal_get_access_token()

    print(
        "✅ PayPal OAuth access token obtained.",
        flush=True
    )

    amount = Decimal(
        amount
    ).quantize(
        Decimal("0.01")
    )

    return_url = (
        f"{request.host_url.rstrip('/')}"
        "/advertise/paypal/success"
    )

    cancel_url = (
        f"{request.host_url.rstrip('/')}"
        "/advertise/paypal/cancel"
    )

    payload = {
        "intent": "CAPTURE",

        "purchase_units": [
            {
                "reference_id":
                    f"misuki-ad-{advertisement_id}",

                "description":
                    f"Misuki advertisement - {duration_days} days",

                "custom_id":
                    str(advertisement_id),

                "amount": {
                    "currency_code":
                        PAYPAL_CURRENCY,

                    "value":
                        f"{amount:.2f}"
                }
            }
        ],

        "payment_source": {
            "paypal": {
                "experience_context": {
                    "brand_name":
                        "Misuki",

                    "user_action":
                        "PAY_NOW",

                    "shipping_preference":
                        "NO_SHIPPING",

                    "return_url":
                        return_url,

                    "cancel_url":
                        cancel_url
                }
            }
        }
    }

    headers = {
        "Authorization":
            f"Bearer {access_token}",

        "Content-Type":
            "application/json",

        "Accept":
            "application/json",

        "Prefer":
            "return=representation",

        "PayPal-Request-Id":
            secrets.token_urlsafe(24)
    }

    print(
        f"   Amount: {amount:.2f}",
        flush=True
    )

    try:

        response = requests.post(
            f"{PAYPAL_API_BASE}/v2/checkout/orders",
            json=payload,
            headers=headers,
            timeout=20
        )

    except requests.RequestException as error:

        print(
            f"❌ PayPal create order request error: {error}"
        )

        raise RuntimeError(
            "Could not create the PayPal payment."
        ) from error

    if response.status_code not in (
        200,
        201
    ):

        print(
            "❌ PayPal create order failed.",
            flush=True
        )

        print(
            f"   HTTP status: {response.status_code}",
            flush=True
        )

        try:

            error_data = response.json()

            print(
                f"   Name: {error_data.get('name')}"
            )

            print(
                f"   Message: {error_data.get('message')}"
            )

            print(
                f"   Debug ID: {error_data.get('debug_id')}"
            )

            details = error_data.get(
                "details",
                []
            )

            if details:

                for detail in details:

                    print(
                        "   Detail: "
                        f"{detail.get('issue')} | "
                        f"{detail.get('description')} | "
                        f"field={detail.get('field')} | "
                        f"value={detail.get('value')}"
                    )

        except ValueError:

            print(
                "   Response: "
                f"{response.text[:2000]}"
            )

        raise RuntimeError(
            "PayPal could not create the payment. "
            f"HTTP {response.status_code}: "
            f"{error_data.get('name', 'Unknown')} - "
            f"{error_data.get('message', 'Unknown error')} "
            f"(debug_id={error_data.get('debug_id', 'none')})"
        )

    try:

        data = response.json()

    except ValueError as error:

        raise RuntimeError(
            "PayPal returned invalid order data."
        ) from error

    order_id = data.get(
        "id"
    )

    if not order_id:

        raise RuntimeError(
            "PayPal did not return an order ID."
        )

    approval_url = None
    payer_action_url = None
    approve_url = None

    for link in data.get(
        "links",
        []
    ):

        rel = str(
            link.get(
                "rel"
            )
            or
            ""
        ).lower()

        href = link.get(
            "href"
        )

        if rel == "payer-action" and href:
            payer_action_url = href

        elif rel == "approve" and href:
            approve_url = href

    # PayPal's current Checkout flow may return a payer-action
    # link instead of the legacy approve link.
    approval_url = (
        payer_action_url
        or
        approve_url
    )

    if not approval_url:

        print(
            "❌ PayPal order was created without a checkout link."
        )

        print(
            f"   Order ID: {order_id}"
        )

        print(
            f"   Order status: {data.get('status')}"
        )

        print(
            f"   HATEOAS links: {data.get('links', [])}"
        )

        raise RuntimeError(
            "PayPal did not return a checkout URL."
        )

    return {
        "id":
            order_id,

        "approval_url":
            approval_url,

        "status":
            data.get(
                "status"
            )
    }


def paypal_capture_order(
    order_id
):

    if not paypal_is_configured():

        raise RuntimeError(
            "PayPal is not configured."
        )

    if not order_id:

        raise RuntimeError(
            "PayPal order ID is missing."
        )

    access_token = paypal_get_access_token()

    headers = {
        "Authorization":
            f"Bearer {access_token}",

        "Content-Type":
            "application/json",

        "Accept":
            "application/json",

        "PayPal-Request-Id":
            secrets.token_urlsafe(24)
    }

    try:

        response = requests.post(
            f"{PAYPAL_API_BASE}/v2/checkout/orders/"
            f"{order_id}/capture",
            json={},
            headers=headers,
            timeout=20
        )

    except requests.RequestException as error:

        print(
            f"❌ PayPal capture request error: {error}"
        )

        raise RuntimeError(
            "Could not capture the PayPal payment."
        ) from error

    if response.status_code not in (
        200,
        201
    ):

        print(
            "❌ PayPal capture failed:"
        )

        print(
            response.text
        )

        raise RuntimeError(
            "PayPal could not complete the payment."
        )

    try:

        data = response.json()

    except ValueError as error:

        raise RuntimeError(
            "PayPal returned invalid capture data."
        ) from error

    return data


def paypal_extract_capture_id(
    paypal_response
):

    purchase_units = (
        paypal_response.get(
            "purchase_units",
            []
        )
    )

    for purchase_unit in purchase_units:

        payments = (
            purchase_unit.get(
                "payments",
                {}
            )
        )

        captures = (
            payments.get(
                "captures",
                []
            )
        )

        for capture in captures:

            capture_id = capture.get(
                "id"
            )

            if capture_id:
                return capture_id

    return None


def paypal_extract_captured_amount(
    paypal_response
):

    purchase_units = (
        paypal_response.get(
            "purchase_units",
            []
        )
    )

    for purchase_unit in purchase_units:

        payments = (
            purchase_unit.get(
                "payments",
                {}
            )
        )

        captures = (
            payments.get(
                "captures",
                []
            )
        )

        for capture in captures:

            amount = capture.get(
                "amount"
            )

            if not amount:
                continue

            value = amount.get(
                "value"
            )

            currency = amount.get(
                "currency_code"
            )

            if value is None:
                continue

            try:

                value = Decimal(
                    str(value)
                ).quantize(
                    Decimal("0.01")
                )

            except (
                InvalidOperation,
                ValueError,
                TypeError
            ):

                continue

            return value, currency

    return None, None


def paypal_payment_status_for_ad(
    advertisement_id,
    user_id
):

    if not DATABASE_URL:
        return None

    try:

        with database_connection() as connection:

            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:

                cursor.execute(
                    """
                    SELECT
                        id,
                        advertisement_id,
                        user_id,
                        provider,
                        provider_payment_id,
                        provider_order_id,
                        provider_capture_id,
                        amount,
                        currency,
                        status,
                        created_at,
                        updated_at
                    FROM advertisement_payments
                    WHERE advertisement_id = %s
                    AND user_id = %s
                    AND provider = 'paypal'
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (
                        advertisement_id,
                        user_id
                    )
                )

                return cursor.fetchone()

    except Exception as error:

        print(
            f"❌ PayPal payment lookup error: {error}"
        )

        return None


def update_payment_record(
    payment_id,
    status,
    provider_order_id=None,
    provider_capture_id=None,
    provider_payment_id=None,
    amount=None,
    currency=None
):

    if not DATABASE_URL:
        return False

    now = utc_now().isoformat()

    try:

        with database_connection() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    UPDATE advertisement_payments
                    SET
                        provider_payment_id =
                            COALESCE(%s, provider_payment_id),

                        provider_order_id =
                            COALESCE(%s, provider_order_id),

                        provider_capture_id =
                            COALESCE(%s, provider_capture_id),

                        amount =
                            COALESCE(%s, amount),

                        currency =
                            COALESCE(%s, currency),

                        status = %s,

                        updated_at = %s

                    WHERE id = %s
                    """,
                    (
                        provider_payment_id,
                        provider_order_id,
                        provider_capture_id,
                        amount,
                        currency,
                        status,
                        now,
                        payment_id
                    )
                )

            connection.commit()

        return True

    except Exception as error:

        print(
            f"❌ Payment update error: {error}"
        )

        return False


# =========================================================
# LICENSE HELPERS — OPTIMIZED
# =========================================================

def get_license(guild_id):

    try:

        guild_id = int(
            guild_id
        )

    except (
        TypeError,
        ValueError
    ):

        return None

    # -----------------------------------------------------
    # REQUEST CACHE
    # -----------------------------------------------------

    license_cache = getattr(
        g,
        "license_cache",
        None
    )

    if license_cache is not None:

        return license_cache.get(
            guild_id
        )

    if not DATABASE_URL:
        return None

    try:

        with database_connection() as connection:

            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:

                cursor.execute(
                    """
                    SELECT
                        guild_id,
                        license_key,
                        status,
                        expires_at,
                        created_at
                    FROM licenses
                    WHERE guild_id = %s
                    LIMIT 1
                    """,
                    (
                        guild_id,
                    )
                )

                row = cursor.fetchone()

                if not row:
                    return None

                return (
                    row["guild_id"],
                    row["license_key"],
                    row["status"],
                    row["expires_at"],
                    row["created_at"]
                )

    except Exception as error:

        print(
            f"❌ License database error: {error}"
        )

        return None


def get_licenses_for_guilds(
    guild_ids
):
    """
    Carrega as licenças de vários servidores numa única
    query PostgreSQL.

    Antes do optimization:

        get_license(guild_1)
        get_license(guild_2)
        get_license(guild_3)
        ...

    Cada get_license() abria uma nova ligação PostgreSQL.

    Agora:

        SELECT ... WHERE guild_id = ANY(...)

    Uma única consulta trata de todos os servidores.
    """

    # -----------------------------------------------------
    # CACHE POR REQUEST + SHORT CROSS-REQUEST CACHE
    # -----------------------------------------------------

    existing_cache = getattr(
        g,
        "license_cache",
        None
    )

    if existing_cache is not None:
        return existing_cache

    result = {}

    if not DATABASE_URL:

        g.license_cache = result

        return result

    normalized_ids = []

    for guild_id in guild_ids:

        try:

            normalized_ids.append(
                int(guild_id)
            )

        except (
            TypeError,
            ValueError
        ):

            continue

    # Remove duplicados
    normalized_ids = list(
        dict.fromkeys(
            normalized_ids
        )
    )

    if not normalized_ids:

        g.license_cache = result

        return result

    cache_key = tuple(sorted(normalized_ids))
    now_timestamp = time.time()

    with _license_memory_cache_lock:
        cached = _license_memory_cache.get(cache_key)
        if cached and cached[0] > now_timestamp:
            g.license_cache = dict(cached[1])
            return g.license_cache

    try:

        with database_connection() as connection:

            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:

                cursor.execute(
                    """
                    SELECT
                        guild_id,
                        license_key,
                        status,
                        expires_at,
                        created_at
                    FROM licenses
                    WHERE guild_id = ANY(%s)
                    """,
                    (
                        normalized_ids,
                    )
                )

                rows = cursor.fetchall()

    except Exception as error:

        print(
            f"❌ Could not load guild licenses: {error}"
        )

        g.license_cache = result

        return result

    now = utc_now()

    expired_ids = []

    for row in rows:

        guild_id = int(
            row["guild_id"]
        )

        status = str(
            row["status"]
            or ""
        ).lower()

        expires_at = row[
            "expires_at"
        ]

        # -------------------------------------------------
        # CHECK EXPIRATION
        # -------------------------------------------------

        if (
            status == "active"
            and
            expires_at
        ):

            expiration = parse_datetime(
                expires_at
            )

            if (
                expiration
                and
                now >= expiration
            ):

                status = "expired"

                expired_ids.append(
                    guild_id
                )

        result[guild_id] = (
            guild_id,
            row["license_key"],
            status,
            expires_at,
            row["created_at"]
        )

    # -----------------------------------------------------
    # MARK EXPIRED
    # -----------------------------------------------------

    if expired_ids:

        try:

            with database_connection() as connection:

                with connection.cursor() as cursor:

                    cursor.execute(
                        """
                        UPDATE licenses
                        SET status = 'expired'
                        WHERE guild_id = ANY(%s)
                        AND status = 'active'
                        """,
                        (
                            expired_ids,
                        )
                    )

                connection.commit()

        except Exception as error:

            print(
                f"⚠️ Could not mark licenses as expired: {error}"
            )

    with _license_memory_cache_lock:
        _license_memory_cache[cache_key] = (
            time.time() + LICENSE_CACHE_TTL,
            dict(result)
        )

    g.license_cache = result

    return result


def clear_license_memory_cache(guild_ids=None):
    """Invalidate cached license reads after a license mutation."""
    with _license_memory_cache_lock:
        if guild_ids is None:
            _license_memory_cache.clear()
            return

        normalized = set()
        for guild_id in guild_ids:
            try:
                normalized.add(int(guild_id))
            except (TypeError, ValueError):
                continue

        if not normalized:
            return

        for key in list(_license_memory_cache):
            if normalized.intersection(key):
                _license_memory_cache.pop(key, None)


def license_is_active(
    guild_id
):

    license_data = get_license(
        guild_id
    )

    if not license_data:
        return False

    status = license_data[2]

    expires_at = license_data[3]

    if str(
        status
    ).lower() != "active":

        return False

    if expires_at:

        expiration = parse_datetime(
            expires_at
        )

        if not expiration:
            return False

        if utc_now() >= expiration:

            # -------------------------------------------------
            # If the license wasn't already bulk-loaded,
            # update it here.
            # -------------------------------------------------

            try:

                with database_connection() as connection:

                    with connection.cursor() as cursor:

                        cursor.execute(
                            """
                            UPDATE licenses
                            SET status = 'expired'
                            WHERE guild_id = %s
                            AND status = 'active'
                            """,
                            (
                                int(guild_id),
                            )
                        )

                    connection.commit()

            except Exception as error:

                print(
                    f"❌ License expiration error: {error}"
                )

            # Keep request cache consistent.
            cache = getattr(
                g,
                "license_cache",
                None
            )

            if cache is not None:

                existing = cache.get(
                    int(guild_id)
                )

                if existing:

                    cache[
                        int(guild_id)
                    ] = (
                        existing[0],
                        existing[1],
                        "expired",
                        existing[3],
                        existing[4]
                    )

            return False

    return True


def get_active_license_guild_ids():

    cached = getattr(
        g,
        "active_license_ids",
        None
    )

    if cached is not None:

        return cached

    active_ids = set()

    if not DATABASE_URL:

        g.active_license_ids = (
            active_ids
        )

        return active_ids

    try:

        with database_connection() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT
                        guild_id,
                        status,
                        expires_at
                    FROM licenses
                    """
                )

                rows = cursor.fetchall()

    except Exception as error:

        print(
            f"❌ Could not load licenses: {error}"
        )

        g.active_license_ids = (
            active_ids
        )

        return active_ids

    now = utc_now()

    expired_ids = []

    for row in rows:

        guild_id = row[0]

        status = row[1]

        expires_at = row[2]

        if str(
            status
        ).lower() != "active":

            continue

        if expires_at:

            expiration = parse_datetime(
                expires_at
            )

            if not expiration:

                continue

            if now >= expiration:

                expired_ids.append(
                    guild_id
                )

                continue

        active_ids.add(
            str(guild_id)
        )

    # -----------------------------------------------------
    # MARK EXPIRED LICENSES
    # -----------------------------------------------------

    if expired_ids:

        try:

            with database_connection() as connection:

                with connection.cursor() as cursor:

                    cursor.execute(
                        """
                        UPDATE licenses
                        SET status = 'expired'
                        WHERE guild_id = ANY(%s)
                        AND status = 'active'
                        """,
                        (
                            expired_ids,
                        )
                    )

                connection.commit()

        except Exception as error:

            print(
                f"⚠️ Could not mark licenses as expired: {error}"
            )

    g.active_license_ids = (
        active_ids
    )

    return active_ids


# =========================================================
# DISCORD USER — OPTIMIZED
# =========================================================

def get_user():

    # -----------------------------------------------------
    # REQUEST CACHE
    # -----------------------------------------------------

    if getattr(g, "user_loaded", False):
        return getattr(g, "user", None)

    g.user_loaded = True

    access_token = session.get("access_token")

    if not access_token:
        g.user = None
        return None

    # -----------------------------------------------------
    # SHORT SESSION CACHE
    # -----------------------------------------------------
    # A full Discord /users/@me request on every page makes normal
    # navigation unnecessarily slow. Keep the small user profile in the
    # signed session for a short period, then refresh it from Discord.
    # This does not cache guild permissions or dashboard data.
    # -----------------------------------------------------

    now_timestamp = time.time()
    cached_user = session.get("user_cache")
    cached_at = session.get("user_cache_at", 0)

    if (
        isinstance(cached_user, dict)
        and isinstance(cached_at, (int, float))
        and now_timestamp - cached_at < 60
    ):
        g.user = cached_user
        return g.user

    try:
        response = requests.get(
            f"{DISCORD_API}/users/@me",
            headers={
                "Authorization":
                    f"Bearer {access_token}"
            },
            timeout=5
        )

    except requests.RequestException as error:

        print(
            f"❌ Discord user request error: {error}"
        )

        # A recent cached profile is still better than turning a normal
        # navigation into an empty logged-out page during a transient
        # Discord/API hiccup.
        if isinstance(cached_user, dict):
            g.user = cached_user
            return g.user

        g.user = None
        return None

    if response.status_code != 200:

        if response.status_code in (401, 403):
            session.pop("user_cache", None)
            session.pop("user_cache_at", None)
            session.clear()

        g.user = None
        return None

    try:
        g.user = response.json()
    except ValueError:
        g.user = None
        return None

    if isinstance(g.user, dict):
        session["user_cache"] = g.user
        session["user_cache_at"] = now_timestamp
        session.modified = True

    return g.user


# =========================================================
# USER GUILDS — OPTIMIZED
# =========================================================

def get_user_guilds():

    if getattr(g, "user_guilds_loaded", False):
        return getattr(g, "user_guilds", [])

    g.user_guilds_loaded = True
    access_token = session.get("access_token")
    user_id = str((session.get("user_cache") or {}).get("id") or "").strip()

    if not access_token:
        g.user_guilds = []
        return []

    # Reuse the guild list briefly across page requests. This is safe because
    # Discord membership/permission changes do not need sub-second detection.
    now_timestamp = time.time()
    if user_id:
        with _user_guilds_memory_cache_lock:
            cached = _user_guilds_memory_cache.get(user_id)
            if cached and cached[0] > now_timestamp:
                g.user_guilds = list(cached[1])
                return g.user_guilds

    try:
        response = requests.get(
            f"{DISCORD_API}/users/@me/guilds",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=5
        )
    except requests.RequestException as error:
        print(f"❌ Discord guild request error: {error}")
        g.user_guilds = []
        return []

    if response.status_code in (401, 403):
        session.clear()
        g.user_guilds = []
        return []

    if response.status_code != 200:
        g.user_guilds = []
        return []

    try:
        data = response.json()
    except ValueError:
        g.user_guilds = []
        return []

    g.user_guilds = data if isinstance(data, list) else []

    if user_id:
        with _user_guilds_memory_cache_lock:
            _user_guilds_memory_cache[user_id] = (
                now_timestamp + USER_GUILDS_CACHE_TTL,
                list(g.user_guilds),
            )

    return g.user_guilds


# =========================================================
# BOT GUILDS — RUNTIME GATEWAY SOURCE
# =========================================================

def get_bot_guilds():
    """
    Return the guilds where the live bot is installed.

    The runtime-status file is the fast local source, but it is intentionally
    not treated as an empty list when its heartbeat is briefly stale. A stale
    status must never turn an installed server into an "Add Misuki" server.

    When the runtime snapshot is unavailable, query Discord directly with the
    bot token. This is the authoritative fallback for installation detection.
    """
    if not BOT_TOKEN:
        return []

    runtime_path = os.path.join(
        BASE_DIR,
        "data",
        "bot_runtime_status.json"
    )

    try:
        with open(runtime_path, "r", encoding="utf-8") as file:
            payload = json.load(file)

        if isinstance(payload, dict):
            guild_ids = payload.get("guild_ids")
            if isinstance(guild_ids, list):
                result = []
                seen = set()

                for guild_id in guild_ids:
                    guild_id = str(guild_id or "").strip()
                    if not guild_id or guild_id in seen:
                        continue
                    seen.add(guild_id)
                    result.append({"id": guild_id})

                # A non-empty Gateway snapshot is authoritative even if the
                # heartbeat is a few seconds late.
                if result:
                    return result

                # An explicit ready/connected zero-guild snapshot is also
                # authoritative: the bot is online and currently has none.
                if payload.get("gateway_connected") and payload.get("ready"):
                    return []

    except (OSError, ValueError, TypeError) as error:
        print(f"⚠️ Could not read bot runtime status: {error}")

    # Last-resort authoritative Discord API check. This prevents a transient
    # local runtime-file problem from making an already-installed bot look
    # uninstalled in the dashboard.
    try:
        response = requests.get(
            f"{DISCORD_API}/users/@me/guilds",
            headers=discord_bot_headers(),
            timeout=10,
        )

        if response.status_code == 200:
            data = response.json()
            if isinstance(data, list):
                result = []
                seen = set()

                for guild in data:
                    if not isinstance(guild, dict):
                        continue
                    guild_id = str(guild.get("id") or "").strip()
                    if not guild_id or guild_id in seen:
                        continue
                    seen.add(guild_id)
                    result.append({
                        "id": guild_id,
                        "name": guild.get("name"),
                    })

                return result

        print(
            f"⚠️ Discord bot guild fallback returned HTTP "
            f"{response.status_code}"
        )
    except (requests.RequestException, ValueError, TypeError) as error:
        print(f"⚠️ Discord bot guild fallback failed: {error}")

    # Never claim "not installed" merely because detection failed.
    return None


# =========================================================
# DISCORD BOT HEADERS
# =========================================================

def discord_bot_headers():

    if not BOT_TOKEN:
        return {}

    return {
        "Authorization":
            f"Bot {BOT_TOKEN}",

        "Content-Type":
            "application/json"
    }


# =========================================================
# PERMISSIONS
# =========================================================

ADMINISTRATOR = 1 << 3
MANAGE_GUILD = 1 << 5


def is_admin(user=None):

    if user is None:

        user = get_user()

    if not user:
        return False

    user_id = user.get(
        "id"
    )

    if not user_id:
        return False

    return str(
        user_id
    ) in ADMIN_DISCORD_IDS


def can_manage_guild(guild):

    if not guild:
        return False

    try:

        permissions = int(
            guild.get(
                "permissions",
                0
            )
        )

    except (
        TypeError,
        ValueError
    ):

        permissions = 0

    return bool(
        permissions & ADMINISTRATOR
        or
        permissions & MANAGE_GUILD
    )


# =========================================================
# BOT INVITE
# =========================================================

def get_invite_url(guild_id):

    if not CLIENT_ID:
        return None

    try:

        guild_id = int(
            guild_id
        )

    except (
        TypeError,
        ValueError
    ):

        return None

    permissions = os.getenv(
        "DISCORD_BOT_PERMISSIONS",
        "0"
    ).strip()

    try:

        int(
            permissions
        )

    except (
        ValueError,
        TypeError
    ):

        permissions = "0"

    params = {
        "client_id":
            CLIENT_ID,

        "scope":
            "bot applications.commands",

        "permissions":
            permissions,

        "guild_id":
            str(guild_id)
    }

    return (
        f"{DISCORD_OAUTH_URL}?"
        + urlencode(params)
    )


# =========================================================
# OAUTH STATE
# =========================================================

def create_oauth_state():
    state = secrets.token_urlsafe(32)
    expires_at = (utc_now() + timedelta(minutes=10)).isoformat()

    try:
        with managed_database_connection(application_name="misuki-oauth-state") as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS oauth_login_states (
                        state_hash TEXT PRIMARY KEY,
                        next_url TEXT NOT NULL,
                        expires_at DOUBLE PRECISION NOT NULL
                    )
                """)
                cursor.execute(
                    "DELETE FROM oauth_login_states WHERE expires_at < %s",
                    (time.time(),)
                )
                cursor.execute("""
                    INSERT INTO oauth_login_states
                    (state_hash, next_url, expires_at)
                    VALUES (%s, %s, %s)
                """, (
                    hashlib.sha256(state.encode("utf-8")).hexdigest(),
                    safe_next_url(session.get("next_url")),
                    time.time() + 600,
                ))
            connection.commit()
    except Exception as error:
        print(f"❌ Could not persist OAuth state: {error}")
        return None

    session["oauth_state"] = state
    session["oauth_state_expires_at"] = expires_at
    session.permanent = True
    session.modified = True
    return state


def consume_oauth_state(state):
    if not state:
        return None, False

    state_hash = hashlib.sha256(str(state).encode("utf-8")).hexdigest()
    now = time.time()

    try:
        with managed_database_connection(application_name="misuki-oauth-state") as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS oauth_login_states (
                        state_hash TEXT PRIMARY KEY,
                        next_url TEXT NOT NULL,
                        expires_at DOUBLE PRECISION NOT NULL,
                        consumed_at DOUBLE PRECISION
                    )
                """)
                try:
                    cursor.execute("ALTER TABLE oauth_login_states ADD COLUMN IF NOT EXISTS consumed_at DOUBLE PRECISION")
                except Exception:
                    pass
                cursor.execute("DELETE FROM oauth_login_states WHERE expires_at < %s OR (consumed_at IS NOT NULL AND consumed_at < %s)", (now, now - 120))
                cursor.execute("SELECT next_url, consumed_at FROM oauth_login_states WHERE state_hash = %s AND expires_at >= %s LIMIT 1", (state_hash, now))
                row = cursor.fetchone()
                if not row:
                    connection.rollback()
                    print("⚠️ OAuth state invalid, expired, or unknown")
                    return None, False
                next_url, consumed_at = row
                if consumed_at is not None:
                    connection.commit()
                    print("ℹ️ Duplicate OAuth callback detected; not redeeming the code again")
                    return safe_next_url(next_url), True
                cursor.execute("UPDATE oauth_login_states SET consumed_at = %s WHERE state_hash = %s AND consumed_at IS NULL", (now, state_hash))
            connection.commit()
        session.pop("oauth_state", None)
        session.pop("oauth_state_expires_at", None)
        session.modified = True
        print("✅ OAuth state verified successfully")
        return safe_next_url(next_url), False
    except Exception as error:
        print(f"❌ Could not verify OAuth state: {error}")
        return None, False

def verify_oauth_state(state):
    next_url, _ = consume_oauth_state(state)
    return next_url is not None



# =========================================================
# ERROR PAGE
# =========================================================

def error_page(
    title,
    message,
    status_code=400,
    user=None
):

    return render_template(
        "error.html",
        user=user,
        title=title,
        message=message,
        is_admin=is_admin
    ), status_code


# =========================================================
# DISCORD VERIFICATION
# =========================================================

def verification_guild(guild_id, access_token):

    try:

        guild_id = str(int(guild_id))

    except (TypeError, ValueError):

        return None

    for guild in get_user_guilds():

        if str(guild.get("id", "")) == guild_id:

            return guild

    return None


def verification_bot_is_in_guild(guild_id):

    guild_id = str(guild_id)

    return any(
        str(guild.get("id", "")) == guild_id
        for guild in get_bot_guilds()
    )


def create_verification_captcha(guild_id):
    """Create a short-lived, session-bound verification challenge."""
    first = random.randint(2, 9)
    second = random.randint(2, 9)
    operation = random.choice(["+", "*"])

    if operation == "+":
        answer = first + second
        question = f"{first} + {second} = ?"
    else:
        answer = first * second
        question = f"{first} × {second} = ?"

    token = secrets.token_urlsafe(24)

    session["verification_captcha"] = {
        "guild_id": str(guild_id),
        "token": token,
        "answer": str(answer),
        "expires_at": time.time() + 600,
    }
    session.modified = True

    return question, token


def validate_verification_captcha(guild_id, token, answer):
    challenge = session.get("verification_captcha")

    if not isinstance(challenge, dict):
        return False, "A verificação de segurança expirou. Recarregue a página."

    if str(challenge.get("guild_id")) != str(guild_id):
        return False, "A verificação de segurança não corresponde a este servidor."

    if not secrets.compare_digest(
        str(challenge.get("token", "")),
        str(token or "")
    ):
        return False, "A verificação de segurança é inválida."

    if time.time() > float(challenge.get("expires_at", 0)):
        session.pop("verification_captcha", None)
        session.modified = True
        return False, "A verificação de segurança expirou. Recarregue a página."

    if not secrets.compare_digest(
        str(challenge.get("answer", "")).strip(),
        str(answer or "").strip()
    ):
        return False, "A resposta da verificação está incorreta."

    session.pop("verification_captcha", None)
    session.modified = True

    return True, None


@app.route(
    "/verify/guild=<int:guild_id>",
    methods=["GET"]
)
@app.route(
    "/verification/guild=<int:guild_id>",
    methods=["GET"]
)
@app.route(
    "/verify/<int:guild_id>",
    methods=["GET"]
)
@app.route(
    "/verification/<int:guild_id>",
    methods=["GET"]
)
def verification_legacy_url(guild_id):

    return redirect(
        "/verify?"
        + urlencode({"guild_id": guild_id})
    )


@app.route(
    "/verify",
    methods=["GET"]
)
@app.route(
    "/verification",
    methods=["GET"]
)
def verification():

    user = get_user()

    guild_id = request.args.get(
        "guild_id",
        ""
    ).strip()

    if not user:

        next_url = (
            f"/verify?guild_id={guild_id}"
            if guild_id
            else "/verify"
        )

        login_url = (
            "/login?"
            + urlencode({"next": next_url})
        )

        return render_template(
            "verification.html",
            user=None,
            username=None,
            guild_name=None,
            guild_id=guild_id,
            login_required=True,
            login_url=login_url,
            is_admin=is_admin
        )

    if not guild_id:

        return error_page(
            "❌ Verification Error",
            "No server was specified for verification.",
            400,
            user
        )

    try:

        guild_id_int = int(guild_id)

    except (TypeError, ValueError):

        return error_page(
            "❌ Verification Error",
            "The server ID is invalid.",
            400,
            user
        )

    guild = verification_guild(
        guild_id_int,
        session.get("access_token")
    )

    if guild is None:

        return error_page(
            "❌ Access denied",
            "You are not a member of this Discord server.",
            403,
            user
        )

    if not verification_bot_is_in_guild(guild_id_int):

        return error_page(
            "❌ Verification unavailable",
            "The Misuki bot is not installed on this server.",
            400,
            user
        )

    try:
        with database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT status, expires_at
                    FROM licenses
                    WHERE guild_id = %s
                    """,
                    (guild_id_int,)
                )
                license_data = cursor.fetchone()
        license_active = bool(license_data and license_data[0] == "active")
        if license_active and license_data[1] is not None:
            expiration = license_data[1]
            if expiration.tzinfo is None:
                expiration = expiration.replace(tzinfo=timezone.utc)
            license_active = datetime.now(timezone.utc) < expiration
        if not license_active:
            return error_page(
                "❌ Verification unavailable",
                "This server does not currently have an active Misuki license.",
                403,
                user
            )
    except Exception as error:
        print(f"❌ Verification license check error: {error}")
        return error_page(
            "❌ Verification unavailable",
            "The server license could not be verified.",
            500,
            user
        )

    captcha_question, captcha_token = create_verification_captcha(
        guild_id_int
    )

    return render_template(
        "verification.html",
        user=user,
        username=(
            user.get("global_name")
            or user.get("username")
            or "Discord User"
        ),
        guild_name=guild.get("name") or "Discord Server",
        guild_id=str(guild_id_int),
        captcha_question=captcha_question,
        captcha_token=captcha_token,
        is_admin=is_admin
    )


@app.route(
    "/verify",
    methods=["POST"]
)
@app.route(
    "/verification",
    methods=["POST"]
)
def submit_verification():

    user = get_user()

    guild_id = request.form.get(
        "guild_id",
        ""
    ).strip()

    if not user:

        session["next_url"] = (
            f"/verify?guild_id={guild_id}"
            if guild_id
            else "/verify"
        )

        return redirect("/login")

    try:

        guild_id_int = int(guild_id)

    except (TypeError, ValueError):

        return error_page(
            "❌ Verification Error",
            "The server ID is invalid.",
            400,
            user
        )

    guild = verification_guild(
        guild_id_int,
        session.get("access_token")
    )

    if guild is None or not verification_bot_is_in_guild(guild_id_int):

        return error_page(
            "❌ Verification unavailable",
            "The server could not be verified.",
            400,
            user
        )

    try:
        with database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT status, expires_at
                    FROM licenses
                    WHERE guild_id = %s
                    """,
                    (guild_id_int,)
                )
                license_data = cursor.fetchone()
        license_active = bool(license_data and license_data[0] == "active")
        if license_active and license_data[1] is not None:
            expiration = license_data[1]
            if expiration.tzinfo is None:
                expiration = expiration.replace(tzinfo=timezone.utc)
            license_active = datetime.now(timezone.utc) < expiration
        if not license_active:
            return error_page(
                "❌ Verification unavailable",
                "This server does not currently have an active Misuki license.",
                403,
                user
            )
    except Exception as error:
        print(f"❌ Verification license check error: {error}")
        return error_page(
            "❌ Verification unavailable",
            "The server license could not be verified.",
            500,
            user
        )

    captcha_token = request.form.get(
        "captcha_token",
        ""
    ).strip()

    captcha_answer = request.form.get(
        "captcha_answer",
        ""
    ).strip()

    captcha_valid, captcha_error = validate_verification_captcha(
        guild_id_int,
        captcha_token,
        captcha_answer
    )

    if not captcha_valid:
        captcha_question, new_captcha_token = create_verification_captcha(
            guild_id_int
        )

        return render_template(
            "verification.html",
            user=user,
            username=(
                user.get("global_name")
                or user.get("username")
                or "Discord User"
            ),
            guild_name=guild.get("name") or "Discord Server",
            guild_id=str(guild_id_int),
            captcha_question=captcha_question,
            captcha_token=new_captcha_token,
            captcha_error=captcha_error,
            is_admin=is_admin
        ), 400

    try:

        with database_connection() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    INSERT INTO verification_requests (
                        guild_id,
                        user_id,
                        username,
                        status,
                        created_at,
                        processed_at
                    )
                    VALUES (%s, %s, %s, 'pending', %s, NULL)
                    ON CONFLICT (guild_id, user_id)
                    DO UPDATE SET
                        username = EXCLUDED.username,
                        status = 'pending',
                        created_at = EXCLUDED.created_at,
                        processed_at = NULL
                    """,
                    (
                        guild_id_int,
                        int(user.get("id")),
                        user.get("global_name")
                        or user.get("username")
                        or "Discord User",
                        time.time()
                    )
                )

            connection.commit()

    except (TypeError, ValueError):

        return error_page(
            "❌ Verification Error",
            "Your Discord account could not be identified.",
            400,
            user
        )

    except Exception as error:

        print(
            f"❌ Verification request error: {error}"
        )

        return error_page(
            "❌ Verification Error",
            "The verification request could not be created. Please try again.",
            500,
            user
        )

    return render_template(
        "verification.html",
        user=user,
        username=(
            user.get("global_name")
            or user.get("username")
            or "Discord User"
        ),
        guild_name=guild.get("name") or "Discord Server",
        guild_id=str(guild_id_int),
        verification_submitted=True,
        is_admin=is_admin
    )


# =========================================================
# LOGIN
# =========================================================

@app.route("/login")
def login():

    if not CLIENT_ID:

        return error_page(
            "❌ Configuration Error",
            "DISCORD_CLIENT_ID is missing.",
            500
        )

    if not CLIENT_SECRET:

        return error_page(
            "❌ Configuration Error",
            "Discord OAuth2 is not configured correctly.",
            500
        )

    if not DISCORD_LOGIN_REDIRECT_URI:

        return error_page(
            "❌ Configuration Error",
            "DISCORD_LOGIN_REDIRECT_URI is missing.",
            500
        )

    if not valid_http_url(
        DISCORD_LOGIN_REDIRECT_URI
    ):

        return error_page(
            "❌ Configuration Error",
            "DISCORD_LOGIN_REDIRECT_URI must be a valid HTTP or HTTPS URL.",
            500
        )

    next_url = safe_next_url(
        request.args.get(
            "next"
        )
    )

    session["next_url"] = next_url

    state = create_oauth_state()

    params = {
        "client_id":
            CLIENT_ID,

        "response_type":
            "code",

        "redirect_uri":
            DISCORD_LOGIN_REDIRECT_URI,

        "scope":
            "identify guilds",

        "state":
            state
    }

    discord_url = (
        f"{DISCORD_OAUTH_URL}?"
        +
        urlencode(params)
    )

    return redirect(
        discord_url
    )


# =========================================================
# LOGIN CALLBACK
# =========================================================

@app.route("/login/callback")
def login_callback():

    error = request.args.get(
        "error"
    )

    if error:

        session.pop(
            "oauth_state",
            None
        )

        session.pop(
            "oauth_state_expires_at",
            None
        )

        return error_page(
            "❌ OAuth2 Error",
            f"Discord returned an OAuth error: {error}",
            400
        )

    code = request.args.get(
        "code"
    )

    state = request.args.get(
        "state"
    )

    if not code:

        return error_page(
            "❌ OAuth2 Error",
            "No authorization code was received.",
            400
        )

    next_url, duplicate_callback = consume_oauth_state(state)

    if not next_url:
        return error_page(
            "❌ OAuth2 Error",
            "Invalid OAuth state. Please start the Discord login again.",
            400
        )

    if duplicate_callback:
        print(f"ℹ️ Repeated OAuth callback; redirecting to {next_url}")
        return redirect(next_url)

    if not next_url:
        # Browsers/proxies can repeat the OAuth callback after the first
        # successful request. The authorization code/state has already been
        # consumed in that case, but the session is already authenticated.
        # Never turn a successful login into an error just because the
        # callback URL was requested a second time.
        if session.get("logged_in") and session.get("access_token"):
            print("ℹ️ OAuth callback repeated after successful login; redirecting to /app")
            return redirect("/app")

        return error_page(
            "❌ OAuth2 Error",
            "Invalid OAuth state. Please start the Discord login again.",
            400
        )

    if not DISCORD_LOGIN_REDIRECT_URI:

        return error_page(
            "❌ Configuration Error",
            "DISCORD_LOGIN_REDIRECT_URI is missing.",
            500
        )

    token_data = {
        "client_id":
            CLIENT_ID,

        "client_secret":
            CLIENT_SECRET,

        "grant_type":
            "authorization_code",

        "code":
            code,

        "redirect_uri":
            DISCORD_LOGIN_REDIRECT_URI
    }

    try:

        response = requests.post(
            DISCORD_TOKEN_URL,
            data=token_data,
            headers={
                "Content-Type":
                    "application/x-www-form-urlencoded"
            },
            timeout=10
        )

    except requests.RequestException as error:

        print(
            f"❌ Discord token request error: {error}"
        )

        return error_page(
            "❌ OAuth2 Error",
            "Could not contact Discord.",
            500
        )

    if response.status_code != 200:

        print(
            "❌ Discord token response:",
            response.text
        )

        return error_page(
            "❌ OAuth2 Error",
            "Discord rejected the authorization code.",
            400
        )

    try:

        token_json = response.json()

    except ValueError:

        return error_page(
            "❌ OAuth2 Error",
            "Discord returned an invalid token response.",
            400
        )

    access_token = token_json.get(
        "access_token"
    )

    if not access_token:

        return error_page(
            "❌ OAuth2 Error",
            "Discord did not return an access token.",
            400
        )

    try:

        user_response = requests.get(
            f"{DISCORD_API}/users/@me",
            headers={
                "Authorization":
                    f"Bearer {access_token}"
            },
            timeout=10
        )

    except requests.RequestException as error:

        print(
            f"❌ Discord user request error: {error}"
        )

        return error_page(
            "❌ OAuth2 Error",
            "Failed to retrieve your Discord account.",
            500
        )

    if user_response.status_code != 200:

        return error_page(
            "❌ OAuth2 Error",
            "Failed to verify your Discord account.",
            400
        )

    try:

        user = user_response.json()

    except ValueError:

        return error_page(
            "❌ OAuth2 Error",
            "Discord returned invalid user data.",
            400
        )

    # next_url was recovered from the validated OAuth state.

    # -----------------------------------------------------
    # CLEAR OLD AUTH SESSION
    # -----------------------------------------------------

    session.clear()

    # -----------------------------------------------------
    # CREATE NEW AUTH SESSION
    # -----------------------------------------------------

    session["access_token"] = (
        access_token
    )

    session["logged_in"] = True

    session["user_id"] = user.get(
        "id"
    )

    session["username"] = (
        user.get("global_name")
        or
        user.get("username")
    )

    session.permanent = True

    session.modified = True

    print(
        f"✅ Discord OAuth login completed for user {session.get('user_id')}; "
        f"redirecting to {next_url}"
    )

    return redirect(
        next_url
    )


# =========================================================
# LOGOUT
# =========================================================

@app.route("/logout")
def logout():

    session.clear()

    return redirect("/")


# =========================================================
# REVIEWS
# =========================================================

def review_avatar_url(user_id, avatar):
    """Return a browser-ready Discord avatar URL for review content."""
    if not avatar:
        return None
    avatar_text = str(avatar).strip()
    if avatar_text.startswith(("http://", "https://", "data:")):
        return avatar_text
    if user_id and avatar_text:
        return f"https://cdn.discordapp.com/avatars/{user_id}/{avatar_text}.png?size=128"
    return None


def get_review_replies(review_id, user_id=None):
    if not DATABASE_URL:
        return []

    try:
        with managed_database_connection(application_name="misuki-news-publish") as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT
                        r.id,
                        r.review_id,
                        r.user_id,
                        r.username,
                        r.avatar,
                        r.reply,
                        r.created_at,
                        COALESCE(SUM(CASE WHEN v.vote = 1 THEN 1 ELSE 0 END), 0) AS likes,
                        COALESCE(SUM(CASE WHEN v.vote = -1 THEN 1 ELSE 0 END), 0) AS dislikes,
                        COALESCE(
                            MAX(
                                CASE
                                    WHEN v.user_id = %s THEN v.vote
                                    ELSE NULL
                                END
                            ),
                            0
                        ) AS user_vote
                    FROM review_replies r
                    LEFT JOIN review_reply_votes v ON v.reply_id = r.id
                    WHERE r.review_id = %s
                    GROUP BY
                        r.id, r.review_id, r.user_id, r.username,
                        r.avatar, r.reply, r.created_at
                    ORDER BY r.created_at ASC, r.id ASC
                    """,
                    (str(user_id) if user_id else "", review_id)
                )
                rows = cursor.fetchall()
    except Exception as error:
        print(f"❌ Review replies database error: {error}")
        return []

    return [
        {
            "id": row["id"],
            "review_id": row["review_id"],
            "user_id": row["user_id"],
            "username": row["username"],
            "avatar": review_avatar_url(row["user_id"], row["avatar"]),
            "reply": row["reply"],
            "created_at": row["created_at"],
            "likes": int(row["likes"] or 0),
            "dislikes": int(row["dislikes"] or 0),
            "user_vote": int(row["user_vote"] or 0)
        }
        for row in rows
    ]


def get_random_reviews(
    amount=6,
    user_id=None
):

    if not DATABASE_URL:
        return []

    try:
        amount = int(amount)
    except (ValueError, TypeError):
        amount = 6

    amount = max(1, min(50, amount))

    # Anonymous homepage requests are identical for every visitor.
    # Cache them briefly to avoid repeatedly waking Neon for the same
    # carousel data. Authenticated requests stay uncached because their
    # personal vote state is part of the response.
    if not user_id:
        now_timestamp = time.time()
        with _review_anonymous_cache_lock:
            if (
                _review_anonymous_cache["amount"] == amount
                and _review_anonymous_cache["expires_at"] > now_timestamp
            ):
                return [dict(item) for item in _review_anonymous_cache["reviews"]]

    try:
        with database_connection() as connection:
            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:

                user_key = str(user_id or "")

                if user_id:
                    cursor.execute(
                        """
                        SELECT
                            r.id,
                            r.user_id,
                            r.username,
                            r.avatar,
                            r.review,
                            r.rating,
                            r.created_at,
                            r.updated_at,
                            COALESCE(SUM(CASE WHEN v.vote = 1 THEN 1 ELSE 0 END), 0) AS likes,
                            COALESCE(SUM(CASE WHEN v.vote = -1 THEN 1 ELSE 0 END), 0) AS dislikes,
                            COALESCE(MAX(CASE WHEN v.user_id = %s THEN v.vote ELSE NULL END), 0) AS user_vote
                        FROM reviews r
                        LEFT JOIN review_votes v ON v.review_id = r.id
                        GROUP BY r.id, r.user_id, r.username, r.avatar, r.review, r.rating, r.created_at, r.updated_at
                        ORDER BY
                            CASE WHEN CAST(r.user_id AS TEXT) = %s THEN 0 ELSE 1 END,
                            r.created_at DESC,
                            r.id DESC
                        LIMIT %s
                        """,
                        (user_key, user_key, amount)
                    )
                else:
                    cursor.execute(
                        """
                        SELECT
                            r.id,
                            r.user_id,
                            r.username,
                            r.avatar,
                            r.review,
                            r.rating,
                            r.created_at,
                            r.updated_at,
                            COALESCE(SUM(CASE WHEN v.vote = 1 THEN 1 ELSE 0 END), 0) AS likes,
                            COALESCE(SUM(CASE WHEN v.vote = -1 THEN 1 ELSE 0 END), 0) AS dislikes,
                            0 AS user_vote
                        FROM reviews r
                        LEFT JOIN review_votes v ON v.review_id = r.id
                        GROUP BY r.id
                        ORDER BY r.created_at DESC, r.id DESC
                        LIMIT %s
                        """,
                        (amount,)
                    )

                rows = cursor.fetchall()

                review_ids = [int(row["id"]) for row in rows]
                replies_by_review = {review_id: [] for review_id in review_ids}

                if review_ids:
                    cursor.execute(
                        """
                        SELECT
                            r.id,
                            r.review_id,
                            r.user_id,
                            r.username,
                            r.avatar,
                            r.reply,
                            r.created_at,
                            COALESCE(SUM(CASE WHEN v.vote = 1 THEN 1 ELSE 0 END), 0) AS likes,
                            COALESCE(SUM(CASE WHEN v.vote = -1 THEN 1 ELSE 0 END), 0) AS dislikes,
                            COALESCE(MAX(CASE WHEN v.user_id = %s THEN v.vote ELSE NULL END), 0) AS user_vote
                        FROM review_replies r
                        LEFT JOIN review_reply_votes v ON v.reply_id = r.id
                        WHERE r.review_id = ANY(%s)
                        GROUP BY r.id
                        ORDER BY r.created_at ASC, r.id ASC
                        """,
                        (user_key, review_ids)
                    )
                    for row in cursor.fetchall():
                        replies_by_review.setdefault(int(row["review_id"]), []).append({
                            "id": row["id"],
                            "review_id": row["review_id"],
                            "user_id": row["user_id"],
                            "username": row["username"],
                            "avatar": review_avatar_url(row["user_id"], row["avatar"]),
                            "reply": row["reply"],
                            "created_at": row["created_at"],
                            "likes": int(row["likes"] or 0),
                            "dislikes": int(row["dislikes"] or 0),
                            "user_vote": int(row["user_vote"] or 0)
                        })

    except Exception as error:
        print(f"❌ Reviews database error: {error}")
        return []

    reviews = []
    for row in rows:
        review_id = int(row["id"])
        reviews.append({
            "id": row["id"],
            "user_id": row["user_id"],
            "username": row["username"],
            "avatar": review_avatar_url(row["user_id"], row["avatar"]),
            "review": row["review"],
            "rating": row["rating"],
            "created_at": row["created_at"],
            "updated_at": row.get("updated_at"),
            "edited": bool(row.get("updated_at")),
            "likes": int(row.get("likes") or 0),
            "dislikes": int(row.get("dislikes") or 0),
            "user_vote": int(row.get("user_vote") or 0),
            "replies": replies_by_review.get(review_id, [])
        })

    if not user_id:
        with _review_anonymous_cache_lock:
            _review_anonymous_cache["amount"] = amount
            _review_anonymous_cache["reviews"] = [dict(item) for item in reviews]
            _review_anonymous_cache["expires_at"] = time.time() + REVIEW_ANONYMOUS_CACHE_TTL

    return reviews


def clear_review_memory_cache():
    with _review_anonymous_cache_lock:
        _review_anonymous_cache["expires_at"] = 0.0
        _review_anonymous_cache["reviews"] = []
        _review_anonymous_cache["amount"] = 0


# =========================================================
# ADVERTISEMENTS
# =========================================================

def get_active_advertisements():

    if not DATABASE_URL:
        return []

    # Expira primeiro e depois faz a query dos anúncios.
    # O index() já não chama expire_advertisements()
    # separadamente, evitando duas operações seguidas.
    expire_advertisements()

    try:

        with database_connection() as connection:

            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:

                cursor.execute(
                    """
                    SELECT
                        id,
                        user_id,
                        username,
                        title,
                        description,
                        image_url,
                        target_url,
                        status,
                        duration_days,
                        start_at,
                        end_at,
                        created_at
                    FROM advertisements
                    WHERE status = 'active'
                    ORDER BY id DESC
                    """
                )

                rows = cursor.fetchall()

    except Exception as error:

        print(
            f"❌ Advertisement database error: {error}"
        )

        return []

    now = utc_now()

    active_advertisements = []

    for advertisement in rows:

        start_at = parse_datetime(
            advertisement.get(
                "start_at"
            )
        )

        end_at = parse_datetime(
            advertisement.get(
                "end_at"
            )
        )

        if start_at is not None:

            if now < start_at:
                continue

        if end_at is not None:

            if now >= end_at:
                continue

        active_advertisements.append(
            advertisement
        )

    return active_advertisements


def expire_advertisements():

    if not DATABASE_URL:
        return

    now = utc_now()

    try:

        with database_connection() as connection:

            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:

                cursor.execute(
                    """
                    SELECT
                        id,
                        end_at
                    FROM advertisements
                    WHERE status = 'active'
                    AND end_at IS NOT NULL
                    """
                )

                advertisements = (
                    cursor.fetchall()
                )

                expired_ids = []

                for advertisement in advertisements:

                    end_at = parse_datetime(
                        advertisement.get(
                            "end_at"
                        )
                    )

                    if not end_at:
                        continue

                    if now >= end_at:

                        expired_ids.append(
                            advertisement["id"]
                        )

                if expired_ids:

                    cursor.execute(
                        """
                        UPDATE advertisements
                        SET
                            status = 'expired',
                            updated_at = %s
                        WHERE id = ANY(%s)
                        """,
                        (
                            now.isoformat(),
                            expired_ids
                        )
                    )

            connection.commit()

    except Exception as error:

        print(
            f"❌ Advertisement expiration error: {error}"
        )


def get_all_advertisements():

    if not DATABASE_URL:
        return []

    try:

        with database_connection() as connection:

            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:

                cursor.execute(
                    """
                    SELECT
                        id,
                        user_id,
                        username,
                        title,
                        description,
                        image_url,
                        target_url,
                        status,
                        rejection_reason,
                        approval_reason,
                        duration_days,
                        start_at,
                        end_at,
                        created_at,
                        updated_at
                    FROM advertisements
                    ORDER BY id DESC
                    """
                )

                return cursor.fetchall()

    except Exception as error:

        print(
            f"❌ Could not load advertisements: {error}"
        )

        return []


# =========================================================
# =========================================================
# REVIEW AUTHORIZATION
# =========================================================
def user_can_review():
    """
    Return True only when the logged-in Discord user has access to
    at least one active, non-expired Misuki license.
    
    Keep this as a single source of truth for UI/reply/vote checks.
    """
    user = get_user()

    if not user:
        return False

    try:
        # user_has_license() faz a verificação real da licença através
        # dos servidores que o utilizador tem na conta Discord.
        return bool(user_has_license())
    except Exception as error:
        print(f"⚠️ Review license check error: {error}")
        return False


# USER HAS ACTIVE LICENSE — OPTIMIZED
# =========================================================

def user_has_license():

    guilds = get_user_guilds()

    guild_ids = [
        guild.get("id")
        for guild in guilds
        if guild.get("id")
    ]

    if not guild_ids:
        return False

    # Uma única query para todas as guilds.
    licenses = get_licenses_for_guilds(
        guild_ids
    )

    now = utc_now()

    for guild_id in guild_ids:

        try:

            license_data = licenses.get(
                int(guild_id)
            )

        except (
            TypeError,
            ValueError
        ):

            continue

        if not license_data:
            continue

        status = str(
            license_data[2]
            or ""
        ).lower()

        if status != "active":
            continue

        expires_at = license_data[3]

        if expires_at:

            expiration = parse_datetime(
                expires_at
            )

            if (
                not expiration
                or
                now >= expiration
            ):

                continue

        return True

    return False


# =========================================================
# HOME
# =========================================================

@app.route("/")
def index():

    user = get_user()

    # get_active_advertisements() já faz a expiração.
    # Antes isto era chamado duas vezes.
    reviews = get_random_reviews(
        6,
        user_id=user.get("id") if user else None
    )

    advertisements = (
        get_active_advertisements()
    )

    can_review = user_can_review() if user else False

    return render_template(
        "index.html",
        user=user,
        reviews=reviews,
        advertisements=advertisements,
        can_review=can_review,
        is_admin=is_admin
    )


# =========================================================
# DASHBOARD — OPTIMIZED
# =========================================================

@app.route("/dashboard")
def dashboard():

    dashboard_start = time.perf_counter()

    user = get_user()

    if not user:

        session["next_url"] = (
            "/dashboard"
        )

        return redirect(
            "/login"
        )

    # -----------------------------------------------------
    # DISCORD REQUESTS
    # -----------------------------------------------------

    user_guilds = get_user_guilds()

    bot_guilds = get_bot_guilds()

    # None means installation detection is temporarily unavailable.
    # Do not turn that uncertainty into "bot not installed".
    bot_detection_available = bot_guilds is not None
    if bot_guilds is None:
        bot_guilds = []

    bot_guild_ids = {
        str(
            guild.get("id")
        )
        for guild in bot_guilds
        if guild.get("id")
    }

    # -----------------------------------------------------
    # LOAD ALL USER LICENSES AT ONCE
    # -----------------------------------------------------

    guild_ids = [
        guild.get("id")
        for guild in user_guilds
        if guild.get("id")
    ]

    licenses = get_licenses_for_guilds(
        guild_ids
    )

    # -----------------------------------------------------
    # ACTIVE LICENSE IDS
    # -----------------------------------------------------
    #
    # Não fazemos uma segunda query a toda a tabela licenses.
    # Usamos os dados que acabámos de carregar.
    # -----------------------------------------------------

    active_license_ids = set()

    now = utc_now()

    for guild_id, license_data in licenses.items():

        status = str(
            license_data[2]
            or ""
        ).lower()

        if status != "active":
            continue

        expires_at = license_data[3]

        if expires_at:

            expiration = parse_datetime(
                expires_at
            )

            if (
                not expiration
                or
                now >= expiration
            ):

                continue

        active_license_ids.add(
            str(guild_id)
        )

    authorized = []

    available = []

    # -----------------------------------------------------
    # PROCESS GUILDS
    # -----------------------------------------------------

    for original_guild in user_guilds:

        guild = dict(
            original_guild
        )

        guild_id = str(
            guild.get("id")
            or ""
        ).strip()

        if not guild_id:
            continue

        try:

            license_data = licenses.get(
                int(guild_id)
            )

        except (
            TypeError,
            ValueError
        ):

            license_data = None

        guild["license_data"] = (
            license_data
        )

        guild["license_active"] = (
            guild_id in active_license_ids
        )

        if license_data:

            status = str(
                license_data[2]
                or "none"
            ).strip().lower()

        else:

            status = "none"

        if status not in (
            "active",
            "expired",
            "revoked"
        ):

            status = "none"

        guild["license_status"] = (
            status
        )

        # -------------------------------------------------
        # INSTALLATION + LICENSE + USER AUTHORIZATION
        # -------------------------------------------------
        #
        # These are three separate checks:
        #   1. user_guilds: the logged-in user is a member
        #   2. bot_installed: Misuki is actually in the guild
        #   3. license_active: the guild has a valid active license
        #   4. can_manage: the user can authorize/install the bot
        #
        # A server is only "Authorized" when BOTH the bot is installed
        # AND the license is active. This prevents a licensed server
        # without the bot from incorrectly showing a Manage button.
        # Conversely, a server where the bot is already installed must
        # never show "Add Misuki" again.
        # -------------------------------------------------

        bot_installed = guild_id in bot_guild_ids

        # If detection is temporarily unavailable, do not offer an invite.
        guild["bot_detection_available"] = bot_detection_available
        guild["bot_installed"] = bot_installed

        guild["can_manage"] = can_manage_guild(guild)

        if bot_installed and guild_id in active_license_ids:
            authorized.append(guild)
            continue

        # -------------------------------------------------
        # AVAILABLE / NOT YET AUTHORIZED
        # -------------------------------------------------

        guild["can_add"] = (
            bot_detection_available
            and not bot_installed
            and guild["can_manage"]
        )

        guild["invite_url"] = (
            get_invite_url(guild_id)
            if guild["can_add"]
            else None
        )

        available.append(guild)

    # -----------------------------------------------------
    # SORT
    # -----------------------------------------------------

    authorized.sort(
        key=lambda guild:
            str(
                guild.get(
                    "name",
                    ""
                )
            ).lower()
    )

    # Installed servers without an active license stay in Available,
    # but appear first because they need attention before uninstalled servers.
    available.sort(
        key=lambda guild: (
            # Installed without an active license first, then servers
            # where the user can add Misuki, then everything else.
            0 if (
                guild.get("bot_installed")
                and not guild.get("license_active")
            ) else (
                1 if (
                    not guild.get("bot_installed")
                    and guild.get("can_add")
                ) else 2
            ),
            str(guild.get("name", "")).lower()
        )
    )

    # -----------------------------------------------------
    # PERFORMANCE LOG
    # -----------------------------------------------------
    #
    # Isto aparece nos logs do Render e permite perceber
    # quanto tempo o dashboard realmente demora.
    # -----------------------------------------------------

    elapsed = (
        time.perf_counter()
        -
        dashboard_start
    )

    print(
        f"⚡ Dashboard loaded in "
        f"{elapsed:.3f}s | "
        f"user_guilds={len(user_guilds)} | "
        f"bot_guilds={len(bot_guilds)} | "
        f"licenses={len(licenses)}"
    )

    return render_template(
        "dashboard.html",
        user=user,
        authorized=authorized,
        available=available,
        is_admin=is_admin
    )


# =========================================================
# MANAGE
# =========================================================

@app.route("/manage/<guild_id>")
def manage(guild_id):

    user = get_user()

    if not user:

        session["next_url"] = (
            f"/manage/{guild_id}"
        )

        return redirect(
            "/login"
        )

    try:

        guild_id_int = int(
            guild_id
        )

    except (
        ValueError,
        TypeError
    ):

        return error_page(
            "❌ Invalid server",
            "The server ID is invalid.",
            400,
            user
        )

    user_guilds = get_user_guilds()

    guild = next(
        (
            guild
            for guild in user_guilds
            if str(
                guild.get("id")
            ) == str(guild_id_int)
        ),
        None
    )

    if guild is None:

        return error_page(
            "❌ Access denied",
            "You are not a member of this server.",
            403,
            user
        )

    bot_guilds = get_bot_guilds()

    if bot_guilds is None:
        return error_page(
            "⚠️ Server status unavailable",
            "Misuki could not verify the bot installation right now. Please try again in a moment.",
            503,
            user
        )

    bot_guild_ids = {
        str(
            g.get("id")
        )
        for g in bot_guilds
        if g.get("id")
    }

    if str(
        guild_id_int
    ) not in bot_guild_ids:

        return redirect(
            "/dashboard"
        )

    # -----------------------------------------------------
    # MANAGEMENT REQUIRES A VALID ACTIVE LICENSE.
    # -----------------------------------------------------

    get_licenses_for_guilds([
        guild_id_int
    ])

    license_data = get_license(
        guild_id_int
    )

    license_active = license_is_active(
        guild_id_int
    )

    if not license_active:
        return error_page(
            "🔒 License required",
            "This server does not have an active Misuki license.",
            403,
            user
        )

    return render_template(
        "manage.html",
        user=user,
        guild=guild,
        license_data=license_data,
        license_active=license_active,
        is_admin=is_admin
    )


# =========================================================
# REVIEWS PAGE
# =========================================================

@app.route("/reviews")
def reviews():

    user = get_user()

    # A página de Reviews deve mostrar as avaliações existentes,
    # não apenas um subconjunto pequeno.
    review_list = get_random_reviews(
        50,
        user_id=user.get("id") if user else None
    )

    can_review = False

    if user:

        can_review = user_can_review()

    return render_template(
        "reviews.html",
        user=user,
        review_list=review_list,
        can_review=can_review,
        is_admin=is_admin
    )


@app.route("/reviews/<int:review_id>/reply", methods=["POST"])
def reply_to_review(review_id):
    user = get_user()
    if not user:
        session["next_url"] = "/reviews"
        return redirect("/login")
    if not user_can_review():
        return error_page("🔒 License required", "You need an active Misuki license to reply to reviews.", 403, user)
    reply_text = (request.form.get("reply") or "").strip()
    if not reply_text:
        return error_page("Reply error", "The reply cannot be empty.", 400, user)
    if len(reply_text) > 1000:
        return error_page("Reply error", "The reply is too long.", 400, user)
    submission_token = (request.form.get("submission_token") or "").strip()

    if not submission_token:
        return error_page("Reply error", "The reply request is invalid.", 400, user)

    try:
        with database_connection() as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute(
                    """
                    INSERT INTO submission_tokens (token, user_id, kind, created_at)
                    VALUES (%s, %s, 'review_reply', %s)
                    ON CONFLICT (token) DO NOTHING
                    RETURNING token
                    """,
                    (submission_token, str(user.get("id", "")), utc_now().isoformat())
                )
                token_row = cursor.fetchone()
                if not token_row:
                    connection.rollback()
                    return redirect("/reviews")

                cursor.execute("SELECT id FROM reviews WHERE id = %s LIMIT 1", (review_id,))
                review = cursor.fetchone()
                if not review:
                    connection.rollback()
                    return error_page("Review not found", "This review no longer exists.", 404, user)
                cursor.execute(
                    """
                    INSERT INTO review_replies
                        (review_id, user_id, username, avatar, reply, created_at)
                    VALUES
                        (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        review_id,
                        str(user.get("id", "")),
                        str(user.get("username") or user.get("global_name") or "Discord user"),
                        user.get("avatar"),
                        reply_text,
                        utc_now().isoformat()
                    )
                )
            connection.commit()
    except Exception as error:
        print(f"❌ Review reply error: {error}")
        return error_page("Reply error", "The reply could not be created.", 500, user)
    return redirect("/reviews")


@app.route("/reviews/<int:review_id>/vote", methods=["POST"])
def vote_review(review_id):
    user = get_user()

    if not user:
        return jsonify({"ok": False, "login_required": True}), 401
    if not user_can_review():
        return jsonify({"ok": False, "license_required": True}), 403

    vote_raw = (request.form.get("vote") or "").strip()
    if vote_raw not in ("1", "-1"):
        return jsonify({"ok": False, "error": "Invalid vote."}), 400

    try:
        with database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM reviews WHERE id = %s LIMIT 1",
                    (review_id,)
                )
                if not cursor.fetchone():
                    return jsonify({"ok": False, "error": "Review not found."}), 404

                cursor.execute(
                    """
                    SELECT vote
                    FROM review_votes
                    WHERE review_id = %s AND user_id = %s
                    LIMIT 1
                    """,
                    (review_id, str(user.get("id", "")))
                )
                existing = cursor.fetchone()

                if existing and int(existing[0]) == int(vote_raw):
                    cursor.execute(
                        "DELETE FROM review_votes WHERE review_id = %s AND user_id = %s",
                        (review_id, str(user.get("id", "")))
                    )
                    current_vote = 0
                else:
                    cursor.execute(
                        """
                        INSERT INTO review_votes (review_id, user_id, vote, created_at)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (review_id, user_id)
                        DO UPDATE SET vote = EXCLUDED.vote
                        """,
                        (
                            review_id,
                            str(user.get("id", "")),
                            int(vote_raw),
                            utc_now().isoformat()
                        )
                    )
                    current_vote = int(vote_raw)

                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN vote = 1 THEN 1 ELSE 0 END), 0),
                        COALESCE(SUM(CASE WHEN vote = -1 THEN 1 ELSE 0 END), 0)
                    FROM review_votes
                    WHERE review_id = %s
                    """,
                    (review_id,)
                )
                likes, dislikes = cursor.fetchone()

            connection.commit()

        clear_review_memory_cache()
        clear_review_memory_cache()
        return jsonify({
            "ok": True,
            "likes": int(likes or 0),
            "dislikes": int(dislikes or 0),
            "user_vote": current_vote
        })

    except Exception as error:
        print(f"❌ Review vote error: {error}")
        return jsonify({"ok": False, "error": "Vote could not be saved."}), 500


@app.route("/reviews/replies/<int:reply_id>/vote", methods=["POST"])
def vote_review_reply(reply_id):
    user = get_user()

    if not user:
        return jsonify({"ok": False, "login_required": True}), 401
    if not user_can_review():
        return jsonify({"ok": False, "license_required": True}), 403

    vote_raw = (request.form.get("vote") or "").strip()
    if vote_raw not in ("1", "-1"):
        return jsonify({"ok": False, "error": "Invalid vote."}), 400

    try:
        with database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM review_replies WHERE id = %s LIMIT 1",
                    (reply_id,)
                )
                if not cursor.fetchone():
                    return jsonify({"ok": False, "error": "Reply not found."}), 404

                user_id = str(user.get("id", ""))
                cursor.execute(
                    """
                    SELECT vote
                    FROM review_reply_votes
                    WHERE reply_id = %s AND user_id = %s
                    LIMIT 1
                    """,
                    (reply_id, user_id)
                )
                existing = cursor.fetchone()

                if existing and int(existing[0]) == int(vote_raw):
                    cursor.execute(
                        "DELETE FROM review_reply_votes WHERE reply_id = %s AND user_id = %s",
                        (reply_id, user_id)
                    )
                    current_vote = 0
                else:
                    cursor.execute(
                        """
                        INSERT INTO review_reply_votes (reply_id, user_id, vote, created_at)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (reply_id, user_id)
                        DO UPDATE SET vote = EXCLUDED.vote
                        """,
                        (reply_id, user_id, int(vote_raw), utc_now().isoformat())
                    )
                    current_vote = int(vote_raw)

                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN vote = 1 THEN 1 ELSE 0 END), 0),
                        COALESCE(SUM(CASE WHEN vote = -1 THEN 1 ELSE 0 END), 0)
                    FROM review_reply_votes
                    WHERE reply_id = %s
                    """,
                    (reply_id,)
                )
                likes, dislikes = cursor.fetchone()

            connection.commit()

        return jsonify({
            "ok": True,
            "likes": int(likes or 0),
            "dislikes": int(dislikes or 0),
            "user_vote": current_vote
        })

    except Exception as error:
        print(f"❌ Review reply vote error: {error}")
        return jsonify({"ok": False, "error": "Vote could not be saved."}), 500


@app.route("/reviews/<int:review_id>/edit", methods=["POST"])
def edit_review(review_id):

    user = get_user()

    if not user:
        session["next_url"] = "/reviews"
        return redirect("/login")

    review_text = (request.form.get("review") or "").strip()

    if not review_text:
        return error_page("Review error", "The review cannot be empty.", 400, user)

    if len(review_text) > 1000:
        return error_page("Review error", "The review is too long.", 400, user)

    try:
        with database_connection() as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT user_id
                    FROM reviews
                    WHERE id = %s
                    LIMIT 1
                    """,
                    (review_id,)
                )
                review = cursor.fetchone()

                if not review:
                    return error_page("Review not found", "This review no longer exists.", 404, user)

                owner_id = str(review["user_id"])
                current_user_id = str(user.get("id", ""))

                if not is_admin(user) and owner_id != current_user_id:
                    return error_page("Access denied", "You do not have permission to edit this review.", 403, user)

                cursor.execute(
                    """UPDATE reviews
                    SET review = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s""",
                    (review_text, review_id)
                )

            connection.commit()

    except Exception as error:
        print(f"❌ Review editing error: {error}")
        return error_page("Review error", "The review could not be edited.", 500, user)

    clear_review_memory_cache()
    return redirect("/reviews")


@app.route("/reviews/<int:review_id>/delete", methods=["POST"])
def delete_review(review_id):

    user = get_user()

    if not user:
        session["next_url"] = "/reviews"
        return redirect("/login")

    if not DATABASE_URL:
        return error_page(
            "Reviews unavailable",
            "Reviews are currently unavailable.",
            503,
            user
        )

    try:
        with database_connection() as connection:
            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:
                cursor.execute(
                    """
                    SELECT user_id
                    FROM reviews
                    WHERE id = %s
                    LIMIT 1
                    """,
                    (review_id,)
                )
                review = cursor.fetchone()

                if not review:
                    return error_page(
                        "Review not found",
                        "This review no longer exists.",
                        404,
                        user
                    )

                owner_id = str(review["user_id"])
                current_user_id = str(user.get("id", ""))

                if not is_admin(user) and owner_id != current_user_id:
                    return error_page(
                        "Access denied",
                        "You do not have permission to remove this review.",
                        403,
                        user
                    )

                cursor.execute(
                    "DELETE FROM reviews WHERE id = %s",
                    (review_id,)
                )

            connection.commit()

    except Exception as error:
        print(f"❌ Review deletion error: {error}")
        return error_page(
            "Review error",
            "The review could not be removed.",
            500,
            user
        )

    return redirect("/reviews")


# =========================================================
# ADMIN LICENSE MANAGEMENT
# =========================================================

@app.route("/admin/licenses", methods=["GET", "POST"])
def admin_licenses():

    user = get_user()

    if not user:
        session["next_url"] = "/admin/licenses"
        return redirect("/login")

    if not is_admin(user):
        return error_page(
            "Access denied",
            "Only authorized Misuki administrators can manage licenses.",
            403,
            user
        )

    action = request.form.get("action", "").strip().lower()

    if request.method == "POST":
        guild_id_raw = request.form.get("guild_id", "").strip()
        days_raw = request.form.get("days", "").strip()

        try:
            guild_id = int(guild_id_raw)
        except (TypeError, ValueError):
            return error_page(
                "Invalid server ID",
                "The server ID must be a valid Discord server ID.",
                400,
                user
            )

        if action not in ("create", "extend", "revoke"):
            return error_page(
                "Invalid action",
                "The requested license action is invalid.",
                400,
                user
            )

        if action in ("create", "extend"):
            try:
                days = int(days_raw)
            except (TypeError, ValueError):
                return error_page(
                    "Invalid duration",
                    "The license duration must be a whole number of days.",
                    400,
                    user
                )

            if days < 1 or days > 3650:
                return error_page(
                    "Invalid duration",
                    "License duration must be between 1 and 3650 days.",
                    400,
                    user
                )

        try:
            with database_connection() as connection:
                with connection.cursor(
                    cursor_factory=psycopg2.extras.RealDictCursor
                ) as cursor:

                    cursor.execute(
                        """
                        SELECT
                            guild_id,
                            license_key,
                            status,
                            expires_at,
                            created_at
                        FROM licenses
                        WHERE guild_id = %s
                        LIMIT 1
                        """,
                        (guild_id,)
                    )
                    existing = cursor.fetchone()

                    if action == "create":
                        if existing:
                            return error_page(
                                "License already exists",
                                "This server already has a license record. Revoke it first if you need to create a new license.",
                                409,
                                user
                            )

                        now = utc_now()
                        expires_at = now + timedelta(days=days)

                        while True:
                            license_key = (
                                "MISUKI-"
                                + "-"
                                .join(
                                    secrets.token_hex(4).upper()
                                    for _ in range(4)
                                )
                            )
                            cursor.execute(
                                "SELECT 1 FROM licenses WHERE license_key = %s",
                                (license_key,)
                            )
                            if cursor.fetchone() is None:
                                break

                        cursor.execute(
                            """
                            INSERT INTO licenses
                            (
                                guild_id,
                                license_key,
                                status,
                                expires_at,
                                created_at
                            )
                            VALUES
                            (
                                %s, %s, 'active', %s, %s
                            )
                            """,
                            (
                                guild_id,
                                license_key,
                                expires_at,
                                now
                            )
                        )

                    elif action == "extend":
                        if not existing or str(existing["status"]).lower() != "active":
                            return error_page(
                                "License unavailable",
                                "This server does not have an active license that can be extended.",
                                409,
                                user
                            )

                        expiration = parse_datetime(existing["expires_at"])
                        if not expiration or utc_now() >= expiration:
                            return error_page(
                                "License expired",
                                "This license has already expired and cannot be extended.",
                                409,
                                user
                            )

                        cursor.execute(
                            """
                            UPDATE licenses
                            SET expires_at = %s
                            WHERE guild_id = %s
                            """,
                            (
                                expiration + timedelta(days=days),
                                guild_id
                            )
                        )

                    else:
                        if not existing:
                            return error_page(
                                "License not found",
                                "This server does not have a license.",
                                404,
                                user
                            )

                        cursor.execute(
                            """
                            DELETE FROM licenses
                            WHERE guild_id = %s
                            """,
                            (guild_id,)
                        )

                connection.commit()

            g.license_cache = None
            g.active_license_ids = None

            return redirect("/admin/licenses")

        except Exception as error:
            print(f"❌ Admin license management error: {error}")
            return error_page(
                "License management error",
                "The license change could not be completed.",
                500,
                user
            )

    licenses = []

    try:
        with database_connection() as connection:
            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:
                cursor.execute(
                    """
                    SELECT
                        guild_id,
                        license_key,
                        status,
                        expires_at,
                        created_at
                    FROM licenses
                    ORDER BY created_at DESC
                    """
                )
                rows = cursor.fetchall()

        guilds_by_id = {
            str(guild.get("id")): guild
            for guild in get_bot_guilds()
            if guild.get("id")
        }

        now = utc_now()

        for row in rows:
            item = dict(row)
            guild = guilds_by_id.get(str(item["guild_id"]))
            item["server_name"] = (
                guild.get("name")
                if guild
                else "Server not currently visible to the bot"
            )
            item["server_icon"] = (
                guild.get("icon")
                if guild
                else None
            )

            if (
                str(item.get("status") or "").lower() == "active"
                and item.get("expires_at")
            ):
                expiration = parse_datetime(item["expires_at"])
                if expiration and now >= expiration:
                    item["status"] = "expired"

            licenses.append(item)

    except Exception as error:
        print(f"❌ Could not load admin licenses: {error}")
        return error_page(
            "License management error",
            "The licenses could not be loaded.",
            500,
            user
        )

    return render_template(
        "admin_licenses.html",
        user=user,
        licenses=licenses,
        is_admin=is_admin
    )


# =========================================================
# STATISTICS PAGE
# =========================================================

@app.route("/statistics")
def statistics():

    current_user = get_user()

    user_is_admin = is_admin(
        current_user
    )

    statistics_data = {

        "servers": 0,
        "users": 0,
        "channels": 0,
        "latency": 0,
        "commands": 0,
        "tickets": 0,
        "verifications": 0,

        "bot_status": "Offline",

        "database_status": "Operational",

        "api_status": "Offline",

        "misuki_version": MISUKI_VERSION,

        "version": MISUKI_VERSION,

        "uptime": "0s",

        "updated_at": None,
    }


    # =====================================================
    # BOT SNAPSHOT — POSTGRESQL
    # =====================================================

    bot_snapshot = {}

    now_timestamp = time.time()
    with _statistics_memory_cache_lock:
        cached_snapshot = _statistics_memory_cache.get("snapshot")
        cache_valid = (
            cached_snapshot is not None
            and _statistics_memory_cache.get("expires_at", 0.0) > now_timestamp
        )
        if cache_valid:
            bot_snapshot = dict(cached_snapshot)

    if not bot_snapshot:
        try:
            with database_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        SELECT
                            servers, users, channels, latency, commands,
                            tickets, moderation_actions, announcements,
                            verifications,
                            bot_status, uptime, version,
                            last_seen, admin_servers, admin_users, updated_at
                        FROM bot_statistics
                        WHERE id = 1
                    """)
                    result = cursor.fetchone()
                    if result:
                        bot_snapshot = {
                            "servers": result[0], "users": result[1],
                            "channels": result[2], "latency": result[3],
                            "commands": result[4], "tickets": result[5],
                            "moderation_actions": result[6],
                            "announcements": result[7],
                            "verifications": result[8],
                            "bot_status": result[9], "uptime": result[10],
                            "version": result[11], "last_seen": result[12],
                            "admin_servers": result[13] or [],
                            "admin_users": result[14] or [],
                            "updated_at": result[15],
                        }
                        with _statistics_memory_cache_lock:
                            _statistics_memory_cache["snapshot"] = dict(bot_snapshot)
                            _statistics_memory_cache["expires_at"] = (
                                time.time() + STATISTICS_CACHE_TTL
                            )
        except Exception as error:
            print(f"⚠️ Could not load live bot statistics: {error}")

    if bot_snapshot:
        for key in (
            "servers", "users", "channels", "latency",
            "commands", "tickets", "moderation_actions",
            "announcements", "verifications", "bot_status",
            "uptime", "updated_at"
        ):
            if key in bot_snapshot:
                statistics_data[key] = bot_snapshot[key]
        statistics_data["misuki_version"] = MISUKI_VERSION
        statistics_data["version"] = MISUKI_VERSION

    # =====================================================
    # BOT RUNTIME STATUS
    # =====================================================

    # Read the bot heartbeat from its local runtime-status file instead of
    # PostgreSQL. This means the website can still tell whether the Discord
    # bot is alive even when the database is unavailable.
    runtime_status = get_bot_runtime_status()
    statistics_data["bot_status"] = runtime_status["status"]

    if statistics_data["bot_status"] != "Online":
        statistics_data["latency"] = 0
        statistics_data["uptime"] = "0s"
    else:
        statistics_data["last_seen"] = runtime_status["last_seen"]

    # =====================================================
    # API STATUS
    # =====================================================

    # The statistics endpoint being reached successfully means
    # the API itself is operational. The Discord bot state is
    # reported independently through its heartbeat.
    statistics_data[
        "api_status"
    ] = "Operational"


    # =====================================================
    # DATABASE STATUS
    # =====================================================

    # The site itself is not gated by PostgreSQL. Report database health
    # independently so only database-dependent functionality is degraded.
    database_ok = bool(getattr(g, "database_available", _database_is_available()))


    # -----------------------------------------------------
    # TICKETS DATABASE
    # -----------------------------------------------------

    try:

        tickets_database = os.path.join(
            BASE_DIR,
            "data",
            "tickets.db"
        )


        with sqlite3.connect(
            tickets_database
        ) as connection:

            result = connection.execute(
                """
                SELECT
                    COALESCE(
                        SUM(number),
                        0
                    )
                FROM ticket_counter
                """
            ).fetchone()


            statistics_data[
                "tickets"
            ] = int(
                result[0] or 0
            )


    except (
        OSError,
        sqlite3.Error,
        TypeError,
        ValueError
    ):

        statistics_data[
            "tickets"
        ] = 0


    # -----------------------------------------------------
    # MODERATION DATABASE
    # -----------------------------------------------------

    moderation_actions = 0


    try:

        moderation_database = os.path.join(
            BASE_DIR,
            "data",
            "moderation.db"
        )


        with sqlite3.connect(
            moderation_database
        ) as connection:

            result = connection.execute(
                """
                SELECT
                    COUNT(*)
                FROM warnings
                """
            ).fetchone()


            moderation_actions = int(
                result[0] or 0
            )


    except (
        OSError,
        sqlite3.Error,
        TypeError,
        ValueError
    ):

        moderation_actions = 0


    if database_ok:
        statistics_data["database_status"] = "Operational"
    else:
        statistics_data["database_status"] = "Error"

# =====================================================
# ADMIN SERVER INFORMATION
# =====================================================

    admin_servers = []

    if user_is_admin:
        try:
            admin_servers = bot_snapshot.get(
                "admin_servers",
                []
            )
        except Exception:
            admin_servers = []

    # =====================================================
    # ADMIN USER INFORMATION
    # =====================================================

    admin_users = []

    if user_is_admin:
        try:
            admin_users = get_admin_users(
                admin_servers,
                bot_snapshot.get("admin_users", [])
            )
        except Exception as error:
            print(
                f"⚠️ Could not load administrator user information: {error}"
            )

            admin_users = []

    # Always read activity counters from bot_statistics after any legacy calculations.
    # The bot cogs maintain these counters directly in PostgreSQL.
    try:
        with database_connection() as stats_connection:
            with stats_connection.cursor() as stats_cursor:
                stats_cursor.execute(
                    """
                    SELECT tickets, moderation_actions, announcements
                    FROM bot_statistics
                    WHERE id = 1
                    """
                )
                activity_row = stats_cursor.fetchone()
                if activity_row:
                    statistics_data["tickets"] = int(activity_row[0] or 0)
                    statistics_data["moderation_actions"] = int(activity_row[1] or 0)
                    statistics_data["announcements"] = int(activity_row[2] or 0)
    except Exception as error:
        print(f"⚠️ Could not refresh activity statistics: {error}")

    admin_statistics = {
        "commands": int(statistics_data.get("commands", 0) or 0),
        "tickets": int(statistics_data.get("tickets", 0) or 0),
        "moderation": int(statistics_data.get("moderation_actions", 0) or 0),
        "announcements": int(statistics_data.get("announcements", 0) or 0),
    }

    return render_template(
        "statistics.html",
        user=current_user,
        is_admin=is_admin,
        can_view_user_search=user_is_admin,
        statistics=statistics_data,
        admin_statistics=admin_statistics,
        admin_servers=admin_servers,
        admin_users=admin_users
    )


# =====================================================
# ADMIN USER INFORMATION
# =====================================================
def get_admin_users(admin_servers, snapshot_users=None):
    """Return the administrator user index generated by the bot."""
    if isinstance(snapshot_users, list) and snapshot_users:
        return snapshot_users

    # Compatibility fallback for older bot snapshots.
    if not BOT_TOKEN:
        return []

    if not admin_servers:
        try:
            admin_servers = get_bot_guilds()
        except Exception as error:
            print(
                f"⚠️ Could not load bot servers for user search: {error}"
            )
            admin_servers = []

    users_by_id = {}

    headers = {
        "Authorization": f"Bot {BOT_TOKEN}",
        "Content-Type": "application/json"
    }

    # IDs reais de quem adicionou o Misuki, obtidos pelo bot
    # através do Audit Log do Discord.
    bot_installer_ids = {
        str(server.get("installer_id"))
        for server in (admin_servers or [])
        if server.get("installer_id")
    }

    for server in admin_servers or []:

        guild_id = server.get("id")

        if not guild_id:
            continue

        after = "0"

        while True:

            try:
                response = requests.get(
                    f"{DISCORD_API}/guilds/{guild_id}/members",
                    headers=headers,
                    params={
                        "limit": 1000,
                        "after": after
                    },
                    timeout=10
                )

            except requests.RequestException as error:

                print(
                    f"⚠️ Could not fetch members for guild {guild_id}: {error}"
                )

                break

            if response.status_code != 200:

                print(
                    f"⚠️ Could not fetch members for guild {guild_id}: "
                    f"HTTP {response.status_code}"
                )

                break

            try:
                members = response.json()

            except ValueError:

                print(
                    f"⚠️ Discord returned invalid member data for guild {guild_id}."
                )

                break

            if not members:
                break

            for member in members:

                discord_user = member.get("user", {})

                # Ignorar bots
                if discord_user.get("bot", False):
                    continue

                user_id = discord_user.get("id")

                if not user_id:
                    continue

                username = discord_user.get(
                    "username",
                    "Discord User"
                )

                display_name = (
                    discord_user.get("global_name")
                    or member.get("nick")
                    or username
                    or "Discord User"
                )

                avatar_hash = discord_user.get("avatar")

                if avatar_hash:
                    avatar_url = (
                        f"https://cdn.discordapp.com/avatars/"
                        f"{user_id}/{avatar_hash}.png?size=128"
                    )
                else:
                    avatar_url = None

                # Criar utilizador se ainda não existir
                if user_id not in users_by_id:

                    users_by_id[user_id] = {
                        "id": user_id,
                        "name": display_name,
                        "username": username,
                        "avatar": avatar_url,
                        "servers_count": 0,
                        "created_at": None,
                        "added_bot": str(user_id) in bot_installer_ids
                    }

                user = users_by_id[user_id]

                # Atualizar dados caso estejam disponíveis
                if not user.get("avatar") and avatar_url:
                    user["avatar"] = avatar_url

                if display_name:
                    user["name"] = display_name

                if username:
                    user["username"] = username

                # Contar este servidor apenas uma vez
                user["servers_count"] += 1

                # Garantir o badge do instalador
                if str(user_id) in bot_installer_ids:
                    user["added_bot"] = True

            if len(members) < 1000:
                break

            after = str(
                members[-1]
                .get("user", {})
                .get("id", "")
            )

            if not after:
                break

    # Data de criação da conta através do Discord ID
    for user in users_by_id.values():

        try:
            discord_id = int(user["id"])

            timestamp = (
                (discord_id >> 22) + 1420070400000
            ) / 1000

            from datetime import datetime, timezone

            user["created_at"] = datetime.fromtimestamp(
                timestamp,
                timezone.utc
            ).strftime("%d/%m/%Y %H:%M")

        except Exception:
            user["created_at"] = None

    return list(users_by_id.values())
# =====================================================
# ADMIN SERVER INFORMATION
# =====================================================

    admin_servers = []


    if user_is_admin:

        try:

            admin_servers = (
                bot_snapshot.get(
                    "admin_servers",
                    []
                )
            )

        except Exception:

            admin_servers = []


    # =====================================================
    # ADMIN USER INFORMATION
    # =====================================================

    admin_users = []


    if user_is_admin:

        try:

            admin_users = get_admin_users(
                admin_servers,
                bot_snapshot.get("admin_users", [])
            )

        except Exception as error:

            print(
                f"⚠️ Could not load administrator user information: {error}"
            )

            admin_users = []


    # =====================================================
    # ADMIN STATISTICS
    # =====================================================

    admin_statistics = {

        "commands": statistics_data[
            "commands"
        ],

        "tickets": statistics_data[
            "tickets"
        ],

        "moderation": int(statistics_data.get("moderation_actions", 0) or 0),

        "announcements": statistics_data["announcements"],
    }


    # =====================================================
    # RENDER
    # =====================================================

    return render_template(
        "statistics.html",

        user=current_user,

        is_admin=is_admin,

        is_misuki_admin=user_is_admin,

        statistics=statistics_data,

        admin_statistics=admin_statistics,

        admin_servers=admin_servers,

        admin_users=admin_users
    )

# =========================================================
# LIVE STATISTICS API
# =========================================================

@app.route("/api/statistics")
def statistics_api():

    cached = getattr(app, "_statistics_api_cache", None)
    if cached and time.time() - cached[0] < 5:
        return jsonify(cached[1])

    current_user = get_user()

    user_is_admin = is_admin(
        current_user
    )

    statistics_data = {

        "servers": 0,
        "users": 0,
        "channels": 0,
        "latency": 0,
        "commands": 0,
        "tickets": 0,
        "verifications": 0,

        "moderation_actions": 0,

        "announcements": 0,

        "bot_status": "Offline",

        "database_status": "Operational",

        "api_status": "Unavailable",
        "app_status": "Operational",

        "misuki_version": MISUKI_VERSION,

        "version": MISUKI_VERSION,

        "uptime": "0s",

        "last_seen": None,
    }


    # =====================================================
    # BOT STATISTICS — NEON / POSTGRESQL
    # =====================================================

    bot_snapshot = {}
    # PostgreSQL is the single source of truth for the live statistics.
    # Start as unavailable so a database error can never leave a stale/fixed value.
    postgres_ok = False

    try:

        with managed_database_connection(application_name="misuki-statistics") as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT
                        servers,
                        users,
                        channels,
                        latency,
                        commands,
                        verifications,
                        bot_status,
                        uptime,
                        version,
                        last_seen,
                        admin_servers,
                        admin_users,
                        updated_at,
                        tickets,
                        moderation_actions,
                        announcements
                    FROM bot_statistics
                    WHERE id = 1
                    """
                )

                result = cursor.fetchone()


                postgres_ok = True

                if result:

                    bot_snapshot = {

                        "servers": result[0],

                        "users": result[1],

                        "channels": result[2],

                        "latency": result[3],

                        "commands": result[4],

                        "verifications": result[5],

                        "bot_status": result[6],

                        "uptime": result[7],

                        "version": result[8],

                        "last_seen": result[9],

                        "admin_servers": result[10] or [],

                        "admin_users": result[11] or [],

                        "updated_at": result[12],

                        "tickets": result[13],

                        "moderation_actions": result[14],

                        "announcements": result[15],
                    }

                    # The verification counter is also read directly from the
                    # verification table on every API request. This prevents
                    # the website from waiting for the bot statistics loop
                    # before showing a newly completed verification.
                    try:
                        cursor.execute(
                            """
                            SELECT COUNT(DISTINCT user_id)
                            FROM verification_requests
                            WHERE status = 'verified'
                            """
                        )
                        verification_row = cursor.fetchone()
                        database_verification_count = int(
                            verification_row[0] or 0
                        ) if verification_row else 0
                        bot_snapshot["verifications"] = max(
                            int(bot_snapshot.get("verifications") or 0),
                            database_verification_count
                        )
                    except Exception as verification_error:
                        print(
                            f"⚠️ Could not refresh verification count: {verification_error}"
                        )


    except (
        OSError,
        psycopg2.Error,
        TypeError,
        ValueError,
        RuntimeError
    ) as error:

        print(
            f"❌ Statistics API database error: {error}"
        )
        return _availability_error_response(
            "🗄️ Database Temporarily Unavailable",
            "Misuki could not connect to the database at this time. Our staff is already working on it. Please try again in a few minutes.",
            503
        )

    # =====================================================
    # COPY BOT DATA
    # =====================================================

    for key in (
        "servers",
        "users",
        "channels",
        "latency",
        "commands",
        "verifications",
        "uptime",
        "last_seen",
        "updated_at",
        "tickets",
        "moderation_actions",
        "announcements",
    ):

        if key in bot_snapshot:

            statistics_data[key] = (
                bot_snapshot[key]
            )

    statistics_data["misuki_version"] = MISUKI_VERSION
    statistics_data["version"] = MISUKI_VERSION


    # =====================================================
    # HEARTBEAT
    # =====================================================

    # PostgreSQL is the single shared source of truth for the Discord
    # Gateway heartbeat. Never use a local file here because Render can
    # temporarily run more than one instance during deployments.
    current_time = time.time()

    last_seen = bot_snapshot.get("last_seen")

    if last_seen is not None:
        try:
            heartbeat_age = current_time - float(last_seen)

            if (
                heartbeat_age <= 20
                and str(
                    bot_snapshot.get("bot_status") or ""
                ).strip().lower() == "online"
            ):
                statistics_data["bot_status"] = "Online"
            else:
                statistics_data["bot_status"] = "Offline"
                statistics_data["latency"] = 0
                statistics_data["uptime"] = "0s"

        except (TypeError, ValueError):
            statistics_data["bot_status"] = "Offline"
            statistics_data["latency"] = 0
            statistics_data["uptime"] = "0s"

    else:
        statistics_data["bot_status"] = "Offline"
        statistics_data["latency"] = 0
        statistics_data["uptime"] = "0s"

    # =====================================================
    # API STATUS
    # =====================================================

    # Reaching this endpoint successfully means the API is operational.
    # The API status must never depend on the Discord bot heartbeat.
    statistics_data[
        "api_status"
    ] = "Operational"


    # =====================================================
    # DATABASE STATUS
    # =====================================================

    # All displayed statistics are taken from the current PostgreSQL row.
    # There are no hard-coded production counters and no local SQLite fallback
    # is allowed to overwrite the authoritative values.

    # PostgreSQL is the authoritative database for the live statistics
    # snapshot. Local SQLite files are auxiliary activity stores and must
    # never make the main database indicator report a false error.
    statistics_data[
        "database_status"
    ] = "Operational" if postgres_ok else "Error"


    # =====================================================
    # RESPONSE
    # =====================================================

    response = {

        "servers": statistics_data[
            "servers"
        ],

        "users": statistics_data[
            "users"
        ],

        "channels": statistics_data[
            "channels"
        ],

        "latency": statistics_data[
            "latency"
        ],

        "commands": statistics_data[
            "commands"
        ],

        "tickets": statistics_data[
            "tickets"
        ],

        "moderation_actions": statistics_data[
            "moderation_actions"
        ],

        "announcements": statistics_data[
            "announcements"
        ],

        "verifications": statistics_data[
            "verifications"
        ],

        "bot_status": statistics_data[
            "bot_status"
        ],

        "database_status": statistics_data[
            "database_status"
        ],

        "api_status": statistics_data[
            "api_status"
        ],

        "uptime": statistics_data[
            "uptime"
        ],

        "version": statistics_data[
            "version"
        ],

        "last_seen": statistics_data[
            "last_seen"
        ],

        "updated_at": statistics_data.get(
            "updated_at"
        ) or statistics_data.get(
            "last_seen"
        ),
    }


    # =====================================================
    # ADMIN DATA
    # =====================================================

    if user_is_admin:

        response[
            "admin_servers"
        ] = bot_snapshot.get(
            "admin_servers",
            []
        )
        response[
            "admin_users"
        ] = get_admin_users(
            response.get(
                "admin_servers",
                []
            ),
            bot_snapshot.get(
                "admin_users",
                []
            )
        )
        response[
            "admin_statistics"
        ] = {

            "commands": statistics_data[
                "commands"
            ],

            "tickets": statistics_data[
                "tickets"
            ],

            "moderation": int(statistics_data.get("moderation_actions", 0) or 0),

            "announcements": statistics_data["announcements"],
        }


    app._statistics_api_cache = (time.time(), response)

    return jsonify(
        response
    )
# =========================================================
# SUBMIT REVIEW
# =========================================================

@app.route(
    "/reviews",
    methods=["POST"]
)
def submit_review():

    user = get_user()

    if not user:

        session["next_url"] = (
            "/reviews"
        )

        return redirect(
            "/login"
        )

    if not user_can_review():

        return error_page(
            "🔒 License required",
            "Only users with an active Misuki license can submit reviews.",
            403,
            user
        )

    submission_token = (request.form.get("submission_token") or "").strip()

    if not submission_token:
        return error_page(
            "Review Error",
            "The review request is invalid.",
            400,
            user
        )

    review = request.form.get(
        "review",
        ""
    ).strip()

    rating_raw = request.form.get(
        "rating",
        "5"
    )

    try:

        rating = int(
            rating_raw
        )

    except (
        ValueError,
        TypeError
    ):

        rating = 5

    rating = max(
        1,
        min(
            5,
            rating
        )
    )

    if not review:

        return redirect(
            "/reviews"
        )

    review = review[:1000]

    user_id = str(
        user.get("id")
        or ""
    )

    if not user_id:

        return error_page(
            "❌ Review Error",
            "Your Discord account could not be identified.",
            400,
            user
        )

    username = (
        user.get("global_name")
        or
        user.get("username")
        or
        "Discord User"
    )

    avatar_hash = user.get(
        "avatar"
    )

    if avatar_hash:

        avatar = (
            "https://cdn.discordapp.com/"
            f"avatars/{user_id}/"
            f"{avatar_hash}.png?size=128"
        )

    else:

        avatar = None

    try:

        with database_connection() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    INSERT INTO submission_tokens
                    (token, user_id, kind, created_at)
                    VALUES (%s, %s, 'review', %s)
                    ON CONFLICT (token) DO NOTHING
                    RETURNING token
                    """,
                    (
                        submission_token,
                        user_id,
                        utc_now().isoformat()
                    )
                )

                token_row = cursor.fetchone()

                if not token_row:
                    connection.rollback()
                    return redirect("/reviews")

                cursor.execute(
                    """
                    INSERT INTO reviews
                    (
                        user_id,
                        username,
                        avatar,
                        review,
                        rating,
                        created_at
                    )
                    VALUES (
                        %s,
                        %s,
                        %s,
                        %s,
                        %s,
                        %s
                    )
                    RETURNING id
                    """,
                    (
                        user_id,
                        username,
                        avatar,
                        review,
                        rating,
                        utc_now().isoformat()
                    )
                )

                created_review = cursor.fetchone()
                created_review_id = created_review[0] if created_review else None

            connection.commit()

    except Exception as error:

        print(
            f"❌ Review insert error: {error}"
        )

        return error_page(
            "❌ Review Error",
            "The review could not be saved.",
            500,
            user
        )

    if created_review_id:
        return redirect(f"/reviews#review-{created_review_id}")

    return redirect(
        "/reviews"
    )


# =========================================================
# ADVERTISE PAGE
# =========================================================

@app.route("/advertise")
def advertise():

    user = get_user()

    if not user:

        session["next_url"] = (
            "/advertise"
        )

        return redirect(
            "/login"
        )

    return render_template(
        "advertise.html",
        user=user,
        is_admin=is_admin,
        advertisement_prices={
            duration:
                f"{price:.2f}"
            for duration, price
            in ADVERTISEMENT_PRICES.items()
        }
    )


# =========================================================
# CREATE ADVERTISEMENT
# =========================================================

@app.route(
    "/advertise",
    methods=["POST"]
)
def create_advertisement():

    user = get_user()

    if not user:
        session["next_url"] = "/advertise"
        return redirect("/login")

    title = request.form.get("title", "").strip()[:100]
    description = request.form.get("description", "").strip()[:500]
    image_url = request.form.get("image_url", "").strip()[:1000]
    target_url = request.form.get("target_url", "").strip()[:1000]
    duration_raw = request.form.get("duration", "7").strip()

    if not title:
        return error_page("❌ Invalid advertisement", "The advertisement needs a title.", 400, user)

    if not description:
        return error_page("❌ Invalid advertisement", "The advertisement needs a description.", 400, user)

    if not target_url or not valid_http_url(target_url):
        return error_page("❌ Invalid URL", "Please provide a valid HTTP or HTTPS destination URL.", 400, user)

    if image_url and not valid_http_url(image_url):
        return error_page("❌ Invalid image URL", "The image URL must use HTTP or HTTPS.", 400, user)

    try:
        duration = int(duration_raw)
    except (ValueError, TypeError):
        return error_page("❌ Invalid duration", "The advertisement duration is invalid.", 400, user)

    if duration not in (7, 14, 30):
        return error_page("❌ Invalid duration", "The advertisement duration must be 7, 14 or 30 days.", 400, user)

    amount = ADVERTISEMENT_PRICES.get(duration)
    if amount is None:
        return error_page("❌ Invalid price", "The selected advertisement price is invalid.", 400, user)

    if not DATABASE_URL:
        return error_page("❌ Database error", "The database is not configured.", 500, user)

    user_id = str(user.get("id") or "")
    if not user_id:
        return error_page("❌ Advertisement Error", "Your Discord account could not be identified.", 400, user)

    username = user.get("global_name") or user.get("username") or "Discord User"
    now = utc_now().isoformat()

    # IMPORTANT:
    # Submission never creates a PayPal order and never activates the ad.
    # It remains pending until a staff member explicitly approves it.
    try:
        with database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO advertisements
                    (
                        user_id,
                        username,
                        title,
                        description,
                        image_url,
                        target_url,
                        status,
                        rejection_reason,
                        approval_reason,
                        duration_days,
                        start_at,
                        end_at,
                        created_at,
                        updated_at
                    )
                    VALUES
                    (
                        %s, %s, %s, %s, %s, %s,
                        'pending',
                        NULL,
                        NULL,
                        %s,
                        NULL,
                        NULL,
                        %s,
                        %s
                    )
                    RETURNING id
                    """,
                    (
                        user_id,
                        username,
                        title,
                        description,
                        image_url or None,
                        target_url,
                        duration,
                        now,
                        now
                    )
                )
                advertisement_id = cursor.fetchone()[0]

                cursor.execute(
                    """
                    INSERT INTO advertisement_payments
                    (
                        advertisement_id,
                        user_id,
                        provider,
                        provider_payment_id,
                        amount,
                        currency,
                        status,
                        created_at,
                        updated_at
                    )
                    VALUES
                    (
                        %s,
                        %s,
                        'paypal',
                        NULL,
                        %s,
                        %s,
                        'awaiting_approval',
                        %s,
                        %s
                    )
                    """,
                    (
                        advertisement_id,
                        user_id,
                        amount,
                        PAYPAL_CURRENCY,
                        now,
                        now
                    )
                )

            connection.commit()

    except Exception as error:
        print(f"❌ Advertisement creation error: {error}")
        return error_page(
            "❌ Advertisement Error",
            "The advertisement could not be submitted.",
            500,
            user
        )

    return render_template(
        "advertise_success.html",
        user=user,
        is_admin=is_admin,
        advertisement_id=advertisement_id
    )


# =========================================================
# PAY FOR APPROVED ADVERTISEMENT
# =========================================================

@app.route(
    "/advertise/<int:advertisement_id>/pay"
)
def pay_for_advertisement(advertisement_id):

    user = get_user()

    if not user:
        session["next_url"] = f"/advertise/{advertisement_id}/pay"
        return redirect("/login")

    if not DATABASE_URL:
        return error_page("❌ Database error", "The database is not configured.", 500, user)

    user_id = str(user.get("id") or "")
    now = utc_now().isoformat()

    try:
        with database_connection() as connection:
            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:

                cursor.execute(
                    """
                    SELECT
                        id,
                        user_id,
                        title,
                        duration_days,
                        status
                    FROM advertisements
                    WHERE id = %s
                    AND user_id = %s
                    LIMIT 1
                    """,
                    (advertisement_id, user_id)
                )
                advertisement = cursor.fetchone()

                if not advertisement:
                    return error_page(
                        "❌ Advertisement not found",
                        "This advertisement does not exist or does not belong to your account.",
                        404,
                        user
                    )

                if str(advertisement["status"]).lower() != "approved_pending_payment":
                    return error_page(
                        "❌ Payment unavailable",
                        "This advertisement is not currently waiting for payment.",
                        400,
                        user
                    )

                cursor.execute(
                    """
                    SELECT
                        id,
                        amount,
                        currency,
                        status,
                        provider_order_id
                    FROM advertisement_payments
                    WHERE advertisement_id = %s
                    AND user_id = %s
                    AND provider = 'paypal'
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (advertisement_id, user_id)
                )
                payment = cursor.fetchone()

                if not payment:
                    return error_page(
                        "❌ Payment Error",
                        "The payment record could not be found.",
                        404,
                        user
                    )

                amount = Decimal(str(payment["amount"])).quantize(Decimal("0.01"))

                # Reuse a still-open order if one exists.
                existing_order_id = payment.get("provider_order_id")
                payment_status = str(payment.get("status") or "").lower()

                if existing_order_id and payment_status in ("pending", "awaiting_payment"):
                    payment_id = int(payment["id"])
                    order_id = str(existing_order_id)
                    approval_url = None
                else:
                    payment_id = int(payment["id"])
                    order_id = None
                    approval_url = None

            connection.commit()

    except Exception as error:
        print(f"❌ Approved advertisement payment lookup error: {error}")
        return error_page("❌ Payment Error", "The payment could not be prepared.", 500, user)

    # Create a fresh PayPal order only after staff approval.
    if not approval_url:
        try:
            paypal_order = paypal_create_order(
                advertisement_id,
                advertisement["title"],
                int(advertisement["duration_days"]),
                amount
            )
            order_id = paypal_order["id"]
            approval_url = paypal_order["approval_url"]

            with database_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        UPDATE advertisement_payments
                        SET
                            status = 'pending',
                            provider_order_id = %s,
                            provider_payment_id = %s,
                            updated_at = %s
                        WHERE id = %s
                        """,
                        (
                            order_id,
                            order_id,
                            now,
                            payment_id
                        )
                    )
                connection.commit()

        except Exception as error:
            print(f"❌ PayPal order creation error: {error}")
            return error_page(
                "❌ Payment Error",
                "The PayPal payment could not be created. Please try again later.",
                502,
                user
            )

    session["pending_paypal_order_id"] = order_id
    session["pending_paypal_advertisement_id"] = advertisement_id
    session["pending_paypal_payment_id"] = payment_id
    session.permanent = True
    session.modified = True

    return redirect(approval_url)


# =========================================================
# ADVERTISEMENT STATUS
# =========================================================

@app.route(
    "/advertise/status"
)
def advertisement_status():

    user = get_user()

    if not user:
        session["next_url"] = "/advertise/status"
        return redirect("/login")

    user_id = str(user.get("id") or "")
    advertisements = []

    try:
        with database_connection() as connection:
            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:
                cursor.execute(
                    """
                    SELECT
                        a.id,
                        a.title,
                        a.description,
                        a.image_url,
                        a.target_url,
                        a.status,
                        a.rejection_reason,
                        a.approval_reason,
                        a.duration_days,
                        a.start_at,
                        a.end_at,
                        a.created_at,
                        p.status AS payment_status,
                        p.amount,
                        p.currency
                    FROM advertisements a
                    LEFT JOIN LATERAL (
                        SELECT
                            status,
                            amount,
                            currency
                        FROM advertisement_payments
                        WHERE advertisement_id = a.id
                        AND user_id = a.user_id
                        AND provider = 'paypal'
                        ORDER BY id DESC
                        LIMIT 1
                    ) p ON TRUE
                    WHERE a.user_id = %s
                    ORDER BY a.id DESC
                    """,
                    (user_id,)
                )
                advertisements = cursor.fetchall()

    except Exception as error:
        print(f"❌ Could not load advertisement status: {error}")
        return error_page(
            "❌ Advertisement Error",
            "Your advertisements could not be loaded.",
            500,
            user
        )

    return render_template(
        "advertise_status.html",
        user=user,
        is_admin=is_admin,
        advertisements=advertisements
    )


@app.route(
    "/advertise/paypal/success"
)
def paypal_success():

    user = get_user()

    if not user:

        return error_page(
            "❌ Payment Error",
            "Your login session expired. Please log in again.",
            401
        )

    order_id = request.args.get(
        "token"
    )

    if not order_id:

        return error_page(
            "❌ Payment Error",
            "PayPal did not return an order ID.",
            400,
            user
        )

    session_order_id = session.get(
        "pending_paypal_order_id"
    )

    if (
        session_order_id
        and
        str(session_order_id)
        != str(order_id)
    ):

        return error_page(
            "❌ Payment Error",
            "The PayPal order does not match the current payment.",
            400,
            user
        )

    advertisement_id = session.get(
        "pending_paypal_advertisement_id"
    )

    payment_id = session.get(
        "pending_paypal_payment_id"
    )

    if not advertisement_id or not payment_id:

        return error_page(
            "❌ Payment Error",
            "The payment session could not be verified.",
            400,
            user
        )

    # -----------------------------------------------------
    # VERIFY PAYMENT RECORD
    # -----------------------------------------------------

    payment = paypal_payment_status_for_ad(
        advertisement_id,
        str(
            user.get("id")
        )
    )

    if not payment:

        return error_page(
            "❌ Payment Error",
            "The payment record could not be found.",
            404,
            user
        )

    if int(
        payment["id"]
    ) != int(
        payment_id
    ):

        return error_page(
            "❌ Payment Error",
            "The payment session could not be verified.",
            400,
            user
        )

    stored_order_id = (
        payment.get(
            "provider_order_id"
        )
        or
        payment.get(
            "provider_payment_id"
        )
    )

    if (
        not stored_order_id
        or
        str(stored_order_id)
        != str(order_id)
    ):

        return error_page(
            "❌ Payment Error",
            "The PayPal order could not be verified.",
            400,
            user
        )

    # -----------------------------------------------------
    # ALREADY PAID
    # -----------------------------------------------------

    if str(
        payment.get(
            "status"
        )
        or
        ""
    ).lower() == "paid":

        session.pop(
            "pending_paypal_order_id",
            None
        )

        session.pop(
            "pending_paypal_advertisement_id",
            None
        )

        session.pop(
            "pending_paypal_payment_id",
            None
        )

        session.modified = True

        return render_template(
            "payment_success.html",
            user=user,
            is_admin=is_admin
        )

    # -----------------------------------------------------
    # RE-CHECK STAFF APPROVAL BEFORE CAPTURE
    # -----------------------------------------------------

    try:
        with database_connection() as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT status, user_id
                    FROM advertisements
                    WHERE id = %s
                    LIMIT 1
                    """,
                    (advertisement_id,)
                )
                approval_state = cursor.fetchone()

        if not approval_state or str(approval_state["user_id"]) != str(user.get("id")):
            return error_page(
                "❌ Payment Error",
                "The advertisement could not be verified.",
                403,
                user
            )

        if str(approval_state["status"]).lower() != "approved_pending_payment":
            return error_page(
                "❌ Payment unavailable",
                "The advertisement is no longer approved for payment.",
                409,
                user
            )
    except Exception as error:
        print(f"❌ Pre-capture approval verification error: {error}")
        return error_page(
            "❌ Payment Error",
            "The advertisement approval could not be verified.",
            500,
            user
        )

    # -----------------------------------------------------
    # CAPTURE
    # -----------------------------------------------------

    try:

        paypal_response = paypal_capture_order(
            order_id
        )

    except Exception as error:

        print(
            f"❌ PayPal capture error: {error}"
        )

        return error_page(
            "❌ Payment Error",
            "PayPal could not complete the payment. Please try again.",
            502,
            user
        )

    paypal_status = str(
        paypal_response.get(
            "status",
            ""
        )
    ).upper()

    if paypal_status != "COMPLETED":

        print(
            "❌ PayPal payment was not completed:"
        )

        print(
            paypal_response
        )

        update_payment_record(
            payment_id,
            "failed"
        )

        return error_page(
            "❌ Payment not completed",
            "PayPal did not mark the payment as completed.",
            400,
            user
        )

    # -----------------------------------------------------
    # VERIFY PAYMENT AMOUNT
    # -----------------------------------------------------

    captured_amount, captured_currency = (
        paypal_extract_captured_amount(
            paypal_response
        )
    )

    stored_amount = payment.get(
        "amount"
    )

    try:

        stored_amount_decimal = Decimal(
            str(
                stored_amount
            )
        ).quantize(
            Decimal("0.01")
        )

    except (
        InvalidOperation,
        ValueError,
        TypeError
    ):

        return error_page(
            "❌ Payment Error",
            "The stored payment amount is invalid.",
            500,
            user
        )

    if (
        captured_amount is None
        or
        captured_currency is None
    ):

        return error_page(
            "❌ Payment Error",
            "PayPal did not return a valid captured amount.",
            400,
            user
        )

    if captured_amount != stored_amount_decimal:

        print(
            "❌ PayPal amount mismatch:"
        )

        print(
            f"   Expected: {stored_amount_decimal}"
        )

        print(
            f"   Received: {captured_amount}"
        )

        update_payment_record(
            payment_id,
            "amount_mismatch"
        )

        return error_page(
            "❌ Payment Error",
            "The payment amount could not be verified.",
            400,
            user
        )

    if str(
        captured_currency
    ).upper() != str(
        PAYPAL_CURRENCY
    ).upper():

        print(
            "❌ PayPal currency mismatch:"
        )

        print(
            f"   Expected: {PAYPAL_CURRENCY}"
        )

        print(
            f"   Received: {captured_currency}"
        )

        update_payment_record(
            payment_id,
            "currency_mismatch"
        )

        return error_page(
            "❌ Payment Error",
            "The payment currency could not be verified.",
            400,
            user
        )

    # -----------------------------------------------------
    # CAPTURE ID
    # -----------------------------------------------------

    capture_id = paypal_extract_capture_id(
        paypal_response
    )

    # -----------------------------------------------------
    # MARK PAID
    # -----------------------------------------------------

    updated = update_payment_record(
        payment_id,
        "paid",
        provider_order_id=order_id,
        provider_capture_id=capture_id,
        provider_payment_id=(
            capture_id
            or
            order_id
        ),
        amount=captured_amount,
        currency=captured_currency
    )

    if not updated:

        return error_page(
            "❌ Payment Error",
            "The payment was completed but could not be saved. Please contact support.",
            500,
            user
        )

    # -----------------------------------------------------
    # CLEAR PAYMENT SESSION
    # -----------------------------------------------------

    session.pop(
        "pending_paypal_order_id",
        None
    )

    session.pop(
        "pending_paypal_advertisement_id",
        None
    )

    session.pop(
        "pending_paypal_payment_id",
        None
    )

    session.modified = True

    # -----------------------------------------------------
    # SUCCESS
    # -----------------------------------------------------

    # -----------------------------------------------------
    # ACTIVATE ONLY AFTER STAFF APPROVAL + PAYMENT
    # -----------------------------------------------------

    # Re-check the advertisement state from the database so a payment
    # callback can never activate an unapproved advertisement.
    try:
        with database_connection() as connection:
            with connection.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor
            ) as cursor:
                cursor.execute(
                    """
                    SELECT
                        duration_days,
                        status,
                        user_id
                    FROM advertisements
                    WHERE id = %s
                    LIMIT 1
                    """,
                    (advertisement_id,)
                )
                current_advertisement = cursor.fetchone()

        if not current_advertisement:
            return error_page(
                "❌ Payment Error",
                "The advertisement could not be found.",
                404,
                user
            )

        if str(current_advertisement["user_id"]) != str(user.get("id")):
            return error_page(
                "❌ Payment Error",
                "This advertisement does not belong to your account.",
                403,
                user
            )

        if str(current_advertisement["status"]).lower() != "approved_pending_payment":
            return error_page(
                "❌ Payment Error",
                "The advertisement was not approved by staff before payment.",
                409,
                user
            )

        duration_days = int(current_advertisement["duration_days"])

    except Exception as error:
        print(f"❌ Advertisement approval-state verification error: {error}")
        return error_page(
            "❌ Payment Error",
            "The advertisement approval could not be verified.",
            500,
            user
        )

    start_at = utc_now()
    end_at = start_at + timedelta(days=duration_days)
    now = utc_now().isoformat()

    try:
        with database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE advertisements
                    SET
                        status = 'active',
                        rejection_reason = NULL,
                        start_at = %s,
                        end_at = %s,
                        updated_at = %s
                    WHERE id = %s
                    AND user_id = %s
                    AND status = 'approved_pending_payment'
                    """,
                    (
                        start_at.isoformat(),
                        end_at.isoformat() if end_at else None,
                        now,
                        advertisement_id,
                        str(user.get("id"))
                    )
                )
            connection.commit()
    except Exception as error:
        print(f"❌ Advertisement activation error: {error}")
        return error_page(
            "❌ Payment Error",
            "Payment completed, but the advertisement could not be activated automatically.",
            500,
            user
        )



    return render_template(
        "payment_success.html",
        user=user,
        is_admin=is_admin
    )


# =========================================================
# PAYPAL CANCEL
# =========================================================

@app.route(
    "/advertise/paypal/cancel"
)
def paypal_cancel():

    user = get_user()

    advertisement_id = session.get(
        "pending_paypal_advertisement_id"
    )

    payment_id = session.get(
        "pending_paypal_payment_id"
    )

    if payment_id:

        update_payment_record(
            payment_id,
            "cancelled"
        )

    if (
        advertisement_id
        and
        DATABASE_URL
    ):

        try:

            with database_connection() as connection:

                with connection.cursor() as cursor:

                    cursor.execute(
                        """
                        UPDATE advertisements
                        SET
                            status = 'approved_pending_payment',
                            updated_at = %s
                        WHERE id = %s
                        AND status = 'approved_pending_payment'
                        """,
                        (
                            utc_now().isoformat(),
                            advertisement_id
                        )
                    )

                connection.commit()

        except Exception as error:

            print(
                f"⚠️ Could not cancel advertisement: {error}"
            )

    session.pop(
        "pending_paypal_order_id",
        None
    )

    session.pop(
        "pending_paypal_advertisement_id",
        None
    )

    session.pop(
        "pending_paypal_payment_id",
        None
    )

    session.modified = True

    if not user:

        return redirect(
            "/"
        )

    return render_template(
        "payment_cancel.html",
        user=user,
        is_admin=is_admin
    )


# =========================================================
# ADMIN ADVERTISEMENT PANEL
# =========================================================

@app.route(
    "/admin/advertise"
)
def admin_advertisements():

    user = get_user()

    if not user:

        session["next_url"] = (
            "/admin/advertise"
        )

        return redirect(
            "/login"
        )

    if not is_admin(user):

        return error_page(
            "🚫 Access denied",
            "You do not have permission to access the advertisement administration panel.",
            403,
            user
        )

    expire_advertisements()

    advertisements = (
        get_all_advertisements()
    )

    return render_template(
        "admin_advertise.html",
        user=user,
        advertisements=advertisements,
        is_admin=is_admin
    )


def notify_advertisement_user(user_id, title, approved=False, reason=""):

    if not BOT_TOKEN or not user_id:
        return False

    try:
        headers = {
            "Authorization": f"Bot {BOT_TOKEN}",
            "Content-Type": "application/json"
        }
        dm_response = requests.post(
            "https://discord.com/api/v10/users/@me/channels",
            json={"recipient_id": str(user_id)},
            headers=headers,
            timeout=10
        )
        if dm_response.status_code not in (200, 201):
            print(f"⚠️ Could not create Discord DM channel: HTTP {dm_response.status_code}")
            return False
        channel_id = dm_response.json().get("id")
        if not channel_id:
            return False
        if approved:
            content = (
                f"📢 **Publicidade aprovada**\\n\\n"
                f"A sua publicidade **{title}** foi aprovada pela equipa.\\n"
                f"**Motivo:** {reason}\\n\\n"
                f"Pode agora efetuar o pagamento para a publicidade ficar ativa."
            )
        else:
            content = (
                f"📢 **Publicidade rejeitada**\\n\\n"
                f"A sua publicidade **{title}** foi rejeitada pela equipa.\\n"
                f"**Motivo:** {reason}"
            )
        message_response = requests.post(
            f"https://discord.com/api/v10/channels/{channel_id}/messages",
            json={"content": content},
            headers=headers,
            timeout=10
        )
        if message_response.status_code not in (200, 201):
            print(f"⚠️ Could not send advertisement Discord notification: HTTP {message_response.status_code}")
            return False
        return True
    except requests.RequestException as error:
        print(f"⚠️ Advertisement Discord notification error: {error}")
        return False


# =========================================================
# WEB PUSH NOTIFICATIONS
# =========================================================

def create_site_notification(user_id, notification_type, title_key, body_key, payload=None, url="/advertise/status"):
    if not user_id:
        return False

    try:
        with database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO notifications
                        (user_id, type, title_key, body_key, payload, url, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        str(user_id), notification_type, title_key, body_key,
                        json.dumps(payload or {}), url, utc_now().isoformat()
                    )
                )
            connection.commit()
        return True
    except Exception as error:
        print(f"❌ Could not create site notification: {error}")
        return False


def send_web_push_notification(user_id, title, body, url="/advertise/status"):

    if not user_id or not VAPID_PUBLIC_KEY or not VAPID_PRIVATE_KEY:
        return 0

    sent = 0

    try:
        with managed_database_connection(application_name="misuki-notifications") as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT id, endpoint, p256dh, auth
                    FROM notification_subscriptions
                    WHERE user_id = %s
                    """,
                    (str(user_id),)
                )
                subscriptions = cursor.fetchall()

                stale_ids = []

                for subscription in subscriptions:
                    subscription_info = {
                        "endpoint": subscription["endpoint"],
                        "keys": {
                            "p256dh": subscription["p256dh"],
                            "auth": subscription["auth"]
                        }
                    }

                    try:
                        push_response = webpush(
                            subscription_info=subscription_info,
                            data=json.dumps({
                                "title": title,
                                "body": body,
                                "url": url,
                                "tag": "misuki-news"
                            }),
                            vapid_private_key=VAPID_PRIVATE_KEY,
                            vapid_claims={"sub": VAPID_SUBJECT},
                            ttl=86400
                        )
                        sent += 1
                        endpoint = str(subscription.get("endpoint") or "")
                        endpoint_host = urlparse(endpoint).netloc or "unknown"
                        response_status = getattr(push_response, "status_code", None)
                        print(
                            f"🔔 Web push accepted: user={str(user_id)}, "
                            f"subscription={subscription['id']}, provider={endpoint_host}, "
                            f"status={response_status or 'accepted'}"
                        )
                    except WebPushException as error:
                        response = getattr(error, "response", None)
                        status_code = getattr(response, "status_code", None)
                        if status_code in (404, 410, 403):
                            stale_ids.append(subscription["id"])
                            if status_code == 403:
                                print(
                                    "⚠️ Removing push subscription rejected with 403. "
                                    "It is likely bound to an old VAPID key and must be re-created."
                                )
                        print(f"⚠️ Web push notification failed: {error}")
                    except Exception as error:
                        print(f"⚠️ Web push notification error: {error}")

                if stale_ids:
                    cursor.execute(
                        """
                        DELETE FROM notification_subscriptions
                        WHERE id = ANY(%s)
                        """,
                        (stale_ids,)
                    )

            connection.commit()

    except Exception as error:
        print(f"⚠️ Could not load web push subscriptions: {error}")

    return sent


@app.route("/assets/images/pwa-192.png")
def pwa_icon_192():
    return _serve_pwa_icon(192)


@app.route("/assets/images/pwa-512.png")
def pwa_icon_512():
    return _serve_pwa_icon(512)


def _serve_pwa_icon(size):
    source = os.path.join(ASSETS_DIR, "images", "favicon.png")
    try:
        image = Image.open(source).convert("RGBA")
        image = image.resize((size, size), Image.Resampling.LANCZOS)
        # The source favicon is only 32x32. LANCZOS alone makes the enlarged
        # PWA icon visibly soft, so apply a light unsharp mask to preserve
        # crisp logo edges while keeping the original artwork unchanged.
        from PIL import ImageFilter
        image = image.filter(
            ImageFilter.UnsharpMask(
                radius=max(0.6, size / 128),
                percent=180,
                threshold=2
            )
        )
        from io import BytesIO
        output = BytesIO()
        image.save(output, format="PNG", optimize=True)
        output.seek(0)
        from flask import send_file
        return send_file(output, mimetype="image/png", max_age=86400)
    except Exception as error:
        print(f"⚠️ Could not generate PWA icon {size}x{size}: {type(error).__name__}: {error}")
        return send_from_directory(os.path.join(ASSETS_DIR, "images"), "favicon.png", mimetype="image/png")


@app.route(
    "/manifest.json"
)
def pwa_manifest():
    return send_from_directory(
        BASE_DIR,
        "manifest.json",
        mimetype="application/manifest+json"
    )


@app.route(
    "/service-worker.js"
)
def notification_service_worker():

    return send_from_directory(STATIC_DIR, "service-worker.js", mimetype="application/javascript")


@app.route(
    "/api/notifications/public-key"
)
def notification_public_key():

    if not VAPID_PUBLIC_KEY:
        return jsonify({"error": "Notifications are not configured."}), 503

    return jsonify({"public_key": VAPID_PUBLIC_KEY})


@app.route(
    "/api/notifications",
    methods=["GET"]
)
def get_notifications():
    session_user_id = str(session.get("user_id") or "").strip()
    user = get_user() if not session_user_id else {"id": session_user_id}
    if not user:
        return jsonify({"error": "Login required."}), 401

    try:
        with managed_database_connection(application_name="misuki-notifications") as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                # Schema migrations are performed outside this read path so opening
                # the notification panel never waits on an ALTER TABLE lock.
                cursor.execute(
                    """
                    SELECT n.id, n.type,
                           CASE
                               WHEN n.type = 'app_news' THEN COALESCE(news.title, 'Misuki News')
                               ELSE n.title_key
                           END AS title_key,
                           CASE
                               WHEN n.type = 'app_news' THEN COALESCE(news.body, n.body_key)
                               ELSE n.body_key
                           END AS body_key,
                           n.payload, n.url, n.is_read, n.created_at
                    FROM notifications n
                    LEFT JOIN app_news_items news
                      ON n.type = 'app_news'
                     AND news.id = NULLIF(n.payload->>'news_id','')::integer
                    WHERE n.user_id = %s
                    ORDER BY n.created_at DESC, n.id DESC
                    LIMIT 30
                    """,
                    (str(user.get("id")),)
                )
                rows = cursor.fetchall()
                cursor.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM notifications
                    WHERE user_id = %s AND is_read = FALSE
                    """,
                    (str(user.get("id")),)
                )
                unread = int(cursor.fetchone()["count"] or 0)

                cursor.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM notification_subscriptions
                    WHERE user_id = %s
                    """,
                    (str(user.get("id")),)
                )
                subscription_count = int(cursor.fetchone()["count"] or 0)

        return jsonify({
            "notifications": rows,
            "unread": unread,
            "push_subscribed": subscription_count > 0,
            "push_subscription_count": subscription_count,
        })
    except Exception as error:
        print(f"❌ Notification list error: {error}")
        return jsonify({"error": "Could not load notifications."}), 500


@app.route(
    "/api/notifications/read",
    methods=["POST"]
)
def read_notifications():
    session_user_id = str(session.get("user_id") or "").strip()
    user = get_user() if not session_user_id else {"id": session_user_id}
    if not user:
        return jsonify({"error": "Login required."}), 401

    payload = request.get_json(silent=True) or {}
    notification_id = payload.get("id")

    try:
        with managed_database_connection(application_name="misuki-notifications") as connection:
            with connection.cursor() as cursor:
                if notification_id:
                    cursor.execute(
                        """
                        UPDATE notifications
                        SET is_read = TRUE
                        WHERE id = %s AND user_id = %s
                        """,
                        (int(notification_id), str(user.get("id")))
                    )
                else:
                    cursor.execute(
                        """
                        UPDATE notifications
                        SET is_read = TRUE
                        WHERE user_id = %s
                        """,
                        (str(user.get("id")),)
                    )
            connection.commit()
        return jsonify({"success": True})
    except Exception as error:
        print(f"❌ Notification read error: {error}")
        return jsonify({"error": "Could not update notifications."}), 500


@app.route("/api/notifications/subscribe", methods=["DELETE"])
def unsubscribe_notifications():
    user=get_user()
    if not user:
        return jsonify({"error":"Login required."}),401
    payload=request.get_json(silent=True) or {}
    endpoint=str(payload.get("endpoint") or "").strip()
    if not endpoint:
        return jsonify({"error":"Invalid notification subscription."}),400
    try:
        with managed_database_connection(application_name="misuki-notifications") as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM notification_subscriptions WHERE user_id=%s AND endpoint=%s",(str(user.get("id")),endpoint))
            connection.commit()
        return jsonify({"success":True})
    except Exception as error:
        print(f"❌ Notification unsubscribe error: {error}")
        return jsonify({"error":"Could not disable notifications."}),500

@app.route(
    "/api/notifications/subscribe",
    methods=["POST"]
)
def subscribe_notifications():

    session_user_id = str(session.get("user_id") or "").strip()
    user = {"id": session_user_id} if session_user_id else get_user()

    if not user:
        print("⚠️ Notification subscription rejected: no authenticated session user.")
        return jsonify({"error": "Login required."}), 401

    if not VAPID_PUBLIC_KEY or not VAPID_PRIVATE_KEY:
        print("❌ Notification subscription rejected: VAPID is not configured.")
        return jsonify({"error": "Notifications are not configured."}), 503

    payload = request.get_json(silent=True) or {}
    endpoint = str(payload.get("endpoint") or "").strip()
    keys = payload.get("keys") or {}
    p256dh = str(keys.get("p256dh") or "").strip()
    auth = str(keys.get("auth") or "").strip()

    if not endpoint or not p256dh or not auth:
        print(
            "⚠️ Notification subscription rejected: missing endpoint or push keys "
            f"(endpoint={bool(endpoint)}, p256dh={bool(p256dh)}, auth={bool(auth)})."
        )
        return jsonify({"error": "Invalid notification subscription."}), 400

    user_id = str(user.get("id") or "").strip()
    now = utc_now().isoformat()

    try:
        with managed_database_connection(application_name="misuki-notifications") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE notification_subscriptions
                    SET user_id=%s, p256dh=%s, auth=%s, updated_at=%s
                    WHERE endpoint=%s
                    """,
                    (user_id, p256dh, auth, now, endpoint)
                )
                if cursor.rowcount == 0:
                    cursor.execute(
                        """
                        INSERT INTO notification_subscriptions
                            (user_id, endpoint, p256dh, auth, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (user_id, endpoint, p256dh, auth, now, now)
                    )
            connection.commit()

        with managed_database_connection(application_name="misuki-notifications-verify") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) FROM notification_subscriptions WHERE user_id=%s",
                    (user_id,)
                )
                subscription_count = int(cursor.fetchone()[0] or 0)

        print(
            f"🔔 Notification subscription saved: user={user_id}, "
            f"total_subscriptions={subscription_count}"
        )
        return jsonify({
            "success": True,
            "saved": True,
            "subscription_count": subscription_count,
        })
    except Exception as error:
        print(f"❌ Notification subscription error: {type(error).__name__}: {error}")
        return jsonify({"error": "Could not save notification subscription."}), 500


# =========================================================
# ADMIN APPROVE ADVERTISEMENT
# =========================================================

@app.route(
    "/admin/advertise/<int:advertisement_id>/approve",
    methods=["POST"]
)
def approve_advertisement(advertisement_id):

    user = get_user()

    if not user:
        session["next_url"] = "/admin/advertise"
        return redirect("/login")

    if not is_admin(user):
        return error_page(
            "🚫 Access denied",
            "You do not have permission to approve advertisements.",
            403,
            user
        )

    if not DATABASE_URL:
        return error_page("❌ Database error", "The database is not configured.", 500, user)

    reason = request.form.get("reason", "").strip()[:500]

    if not reason:
        return error_page(
            "❌ Motivo obrigatório",
            "Indique a justificação da aprovação antes de aprovar a publicidade.",
            400,
            user
        )

    now = utc_now().isoformat()
    approved_title = None
    approved_user_id = None

    try:
        with database_connection() as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:

                cursor.execute(
                    """
                    UPDATE advertisements
                    SET
                        status = 'approved_pending_payment',
                        rejection_reason = NULL,
                        approval_reason = %s,
                        updated_at = %s
                    WHERE id = %s
                    AND status = 'pending'
                    RETURNING id, title, user_id
                    """,
                    (reason, now, advertisement_id)
                )
                result = cursor.fetchone()

                if result:
                    approved_title = result["title"]
                    approved_user_id = result["user_id"]

                if not result:
                    connection.rollback()
                    return error_page(
                        "❌ Advertisement",
                        "This advertisement is no longer pending.",
                        409,
                        user
                    )

                cursor.execute(
                    """
                    UPDATE advertisement_payments
                    SET
                        status = 'awaiting_payment',
                        updated_at = %s
                    WHERE advertisement_id = %s
                    AND provider = 'paypal'
                    AND status <> 'paid'
                    """,
                    (now, advertisement_id)
                )

            connection.commit()

        notify_advertisement_user(
            approved_user_id,
            approved_title or "Publicidade",
            approved=True,
            reason=reason
        )

        create_site_notification(
            approved_user_id,
            "advertisement_approved",
            "notifications.advertisement_approved_title",
            "notifications.advertisement_approved_body",
            {"advertisement": approved_title or "Publicidade"},
            "/advertise/status"
        )

        send_web_push_notification(
            approved_user_id,
            "Publicidade aprovada — Misuki",
            f"A sua publicidade {approved_title or 'Publicidade'} foi aprovada. Pode agora efetuar o pagamento.",
            "/advertise/status"
        )

    except Exception as error:
        print(f"❌ Advertisement approval error: {error}")
        return error_page(
            "❌ Advertisement Error",
            "The advertisement could not be approved.",
            500,
            user
        )

    return redirect("/admin/advertise")


@app.route(
    "/admin/advertise/<int:advertisement_id>/reject",
    methods=["POST"]
)
def reject_advertisement(advertisement_id):

    user = get_user()

    if not user:
        session["next_url"] = "/admin/advertise"
        return redirect("/login")

    if not is_admin(user):
        return error_page(
            "🚫 Access denied",
            "You do not have permission to reject advertisements.",
            403,
            user
        )

    reason = request.form.get("reason", "").strip()[:500]

    if not reason:
        return error_page(
            "❌ Rejection reason required",
            "Please provide a justification before rejecting this advertisement.",
            400,
            user
        )

    now = utc_now().isoformat()
    rejected_title = None
    rejected_user_id = None

    try:
        with database_connection() as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:

                cursor.execute(
                    """
                    UPDATE advertisements
                    SET
                        status = 'rejected',
                        rejection_reason = %s,
                        approval_reason = NULL,
                        updated_at = %s
                    WHERE id = %s
                    AND status IN ('pending', 'approved_pending_payment')
                    RETURNING id, title, user_id
                    """,
                    (reason, now, advertisement_id)
                )
                result = cursor.fetchone()

                if result:
                    rejected_title = result["title"]
                    rejected_user_id = result["user_id"]

                if not result:
                    connection.rollback()
                    return error_page(
                        "❌ Advertisement",
                        "This advertisement cannot be rejected in its current state.",
                        409,
                        user
                    )

                cursor.execute(
                    """
                    UPDATE advertisement_payments
                    SET
                        status = 'rejected',
                        updated_at = %s
                    WHERE advertisement_id = %s
                    AND provider = 'paypal'
                    AND status <> 'paid'
                    """,
                    (now, advertisement_id)
                )

            connection.commit()

        notify_advertisement_user(
            rejected_user_id,
            rejected_title or "Publicidade",
            approved=False,
            reason=reason
        )

        create_site_notification(
            rejected_user_id,
            "advertisement_rejected",
            "notifications.advertisement_rejected_title",
            "notifications.advertisement_rejected_body",
            {"advertisement": rejected_title or "Publicidade", "reason": reason},
            "/advertise/status"
        )

    except Exception as error:
        print(f"❌ Advertisement rejection error: {error}")
        return error_page(
            "❌ Advertisement Error",
            "The advertisement could not be rejected.",
            500,
            user
        )

    return redirect("/admin/advertise")


@app.route(
    "/admin/advertise/<int:advertisement_id>/disable",
    methods=["POST"]
)
def disable_advertisement(
    advertisement_id
):

    user = get_user()

    if not user:

        session["next_url"] = (
            "/admin/advertise"
        )

        return redirect(
            "/login"
        )

    if not is_admin(user):

        return error_page(
            "🚫 Access denied",
            "You do not have permission to disable advertisements.",
            403,
            user
        )

    now = utc_now().isoformat()

    try:

        with database_connection() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    UPDATE advertisements
                    SET
                        status = 'disabled',
                        updated_at = %s
                    WHERE id = %s
                    """,
                    (
                        now,
                        advertisement_id
                    )
                )

            connection.commit()

    except Exception as error:

        print(
            f"❌ Advertisement disable error: {error}"
        )

        return error_page(
            "❌ Advertisement Error",
            "The advertisement could not be disabled.",
            500,
            user
        )

    return redirect(
        "/admin/advertise"
    )


# =========================================================
# DOCUMENTATION
# =========================================================

@app.route(
    "/documentation"
)
def documentation():

    user = get_user()

    return render_template(
        "documentation.html",
        user=user,
        is_admin=is_admin
    )


# =========================================================
# SUPPORT
# =========================================================

@app.route(
    "/support"
)
def support():

    user = get_user()

    return render_template(
        "support.html",
        user=user,
        is_admin=is_admin
    )


# =========================================================
# TERMS
# =========================================================

@app.route(
    "/terms"
)
def terms():

    user = get_user()

    return render_template(
        "terms.html",
        user=user,
        is_admin=is_admin
    )


# =========================================================
# PRIVACY
# =========================================================

@app.route(
    "/privacy"
)
def privacy():

    user = get_user()

    return render_template(
        "privacy.html",
        user=user,
        is_admin=is_admin
    )


# =========================================================
# DATA
# =========================================================

@app.route(
    "/data"
)
def data_page():

    user = get_user()

    return render_template(
        "data.html",
        user=user,
        is_admin=is_admin
    )


# =========================================================
# COOKIES
# =========================================================

@app.route(
    "/cookies"
)
def cookies_page():

    user = get_user()

    return render_template(
        "cookies.html",
        user=user,
        is_admin=is_admin
    )


# =========================================================
# HEALTH CHECK
# =========================================================

HEALTH_HISTORY_FILE = os.path.join(BASE_DIR, "data", "health_history.json")
# Health is status-reporting only. It must not ping Neon on every /health
# request, because even a tiny periodic probe keeps a 0.25 CU compute awake and
# can consume the entire Free-plan monthly allowance. Database availability is
# updated by real application DB operations/failover events instead.
HEALTH_DB_CACHE_TTL = 120

# Reconstructed health snapshots that were verified from Render logs after the
# original local history was lost during a deploy. These form the baseline for
# the status page and are merged with any newer runtime snapshots.
HEALTH_HISTORY_BASELINE = {
    "2026-11-21": {"api": "operational", "database": "down", "bot": "operational", "incidents": []},
    "2026-11-22": {"api": "operational", "database": "down", "bot": "operational", "incidents": []},
    "2026-11-23": {"api": "operational", "database": "down", "bot": "operational", "incidents": []},
    "2026-11-24": {"api": "operational", "database": "down", "bot": "operational", "incidents": []},
    "2026-11-25": {"api": "operational", "database": "down", "bot": "operational", "incidents": []},
    "2026-11-26": {"api": "operational", "database": "down", "bot": "operational", "incidents": []},
    "2026-11-27": {"api": "operational", "database": "down", "bot": "operational", "incidents": []},
    "2026-11-28": {"api": "operational", "database": "down", "bot": "operational", "incidents": []},
}
_health_db_cache = {"checked_at": 0.0, "status": "unknown"}


def _check_health_database():
    now = time.time()
    if now - _health_db_cache["checked_at"] < HEALTH_DB_CACHE_TTL:
        return _health_db_cache["status"]

    try:
        # Do not open a Neon connection from /health. The health page can be
        # polled frequently by browsers/monitors; probing here would prevent
        # Neon from suspending and waste Free-plan CU-hours. Real database
        # operations update the coordinator state and therefore remain the
        # authoritative failover signal.
        failover = database_failover_status()
        if failover.get("active") == "fallback" and failover.get("b_ready"):
            status = "operational"
        elif failover.get("last_primary_failure", 0) and not failover.get("last_primary_ok", 0):
            status = "down"
        else:
            status = "operational"
    except Exception as error:
        print(f"⚠️ Health database/failover status read failed: {error}")
        status = "down"

    _health_db_cache["checked_at"] = now
    _health_db_cache["status"] = status
    return status


def _health_today_key():
    return datetime.now(timezone.utc).date().isoformat()


def _load_health_history():
    # Keep a complete 90-day visual baseline even when Render's ephemeral
    # filesystem has been reset. Known outage days are overridden below.
    today = datetime.now(timezone.utc).date()
    cutoff = today - timedelta(days=89)
    history = {}
    for offset in range(90):
        day = cutoff + timedelta(days=offset)
        history[day.isoformat()] = {
            "api": "unknown",
            "database": "unknown",
            "bot": "unknown",
            "incidents": [],
            "recorded": False,
        }

    for key, value in HEALTH_HISTORY_BASELINE.items():
        if key in history:
            history[key].update(value)

    try:
        with open(HEALTH_HISTORY_FILE, "r", encoding="utf-8") as file:
            payload = json.load(file)
        if isinstance(payload, dict):
            for key, value in payload.items():
                if (
                    isinstance(value, dict)
                    and key in history
                    and value.get("recorded") is True
                ):
                    history[key].update(value)
                    if "incidents" not in history[key] or not isinstance(history[key]["incidents"], list):
                        history[key]["incidents"] = []
    except Exception:
        pass
    return history


def _save_health_history(history):
    os.makedirs(os.path.dirname(HEALTH_HISTORY_FILE), exist_ok=True)
    temporary = HEALTH_HISTORY_FILE + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(history, file, ensure_ascii=False, indent=2)
    os.replace(temporary, HEALTH_HISTORY_FILE)


def _record_health_snapshot(statuses):
    history = _load_health_history()
    today = _health_today_key()
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    current = history.get(today, {})
    previous_statuses = {
        key: current.get(key, "unknown")
        for key in ("api", "database", "bot")
    }
    incidents = current.get("incidents", [])
    if not isinstance(incidents, list):
        incidents = []

    for service, status in statuses.items():
        previous = previous_statuses.get(service, "unknown")
        if status != previous:
            # Record the moment a service enters an error/degraded state.
            if status in {"down", "degraded"}:
                incidents.append({
                    "service": service,
                    "status": status,
                    "started_at": now_iso,
                    "ended_at": None,
                })

            # Close the most recent open incident when the service recovers.
            elif status == "operational":
                for incident in reversed(incidents):
                    if (
                        incident.get("service") == service
                        and incident.get("status") in {"down", "degraded"}
                        and not incident.get("ended_at")
                    ):
                        incident["ended_at"] = now_iso
                        break

    current.update(statuses)
    current["incidents"] = incidents
    current["recorded"] = True
    history[today] = current

    cutoff = now.date() - timedelta(days=89)
    history = {
        key: value
        for key, value in history.items()
        if key >= cutoff.isoformat()
    }
    _save_health_history(history)
    return history


_health_monitor_started = False
_health_monitor_lock = threading.Lock()


def _run_health_monitor():
    """Keep the status history alive without requiring someone to open /health."""
    global _health_monitor_started

    with _health_monitor_lock:
        if _health_monitor_started:
            return
        _health_monitor_started = True

    last_day = _health_today_key()

    # Test-only failover probe: execute immediately after startup so the
    # controlled A -> B test never depends on a browser request or a 60-second
    # monitor interval. This branch is enabled only by the explicit
    # MISUKI_FAILOVER_TEST_MODE environment variable and is never used in
    # normal operation.
    if (os.getenv("MISUKI_FAILOVER_TEST_MODE") or "").strip().lower() == "fail_first_2":
        try:
            print("🧪 Starting deterministic failover test probe.")
            _check_health_database()
        except Exception as error:
            print(f"⚠️ Deterministic failover test probe failed: {error}")

    while True:
        try:
            current_day = _health_today_key()

            # Do not poll Neon on a timer. A periodic SELECT keeps the
            # compute awake and defeats Neon scale-to-zero. Normal application
            # requests already perform failover-aware database access, while
            # /health performs a live check when someone actually opens it.
            #
            # We only materialise the daily health snapshot when the date
            # changes (or history is missing). This is one database operation
            # per day instead of one every minute, allowing long idle periods.
            if current_day != last_day or not os.path.exists(HEALTH_HISTORY_FILE):
                _health_payload()
                last_day = current_day
        except Exception as error:
            print(f"⚠️ Health monitor could not update history: {error}")

        # Sleep until the next daily maintenance check. The database is never
        # touched during this idle period.
        time.sleep(3600)


def start_health_monitor():
    thread = threading.Thread(
        target=_run_health_monitor,
        name="misuki-health-monitor",
        daemon=True,
    )
    thread.start()


def get_bot_runtime_status():
    """Read the Discord bot's process-independent runtime heartbeat."""
    path = os.path.join(BASE_DIR, "data", "bot_runtime_status.json")
    try:
        with open(path, "r", encoding="utf-8") as file:
            payload = json.load(file)
    except (OSError, ValueError):
        return {
            "status": "Offline",
            "latency": None,
            "uptime": None,
            "version": MISUKI_VERSION,
            "guild_count": 0,
            "last_seen": 0,
            "gateway_connected": False,
            "ready": False,
        }

    last_seen = float(payload.get("last_seen") or 0)
    age = time.time() - last_seen if last_seen else float("inf")
    # A stale heartbeat must not be presented as online.
    status = str(payload.get("status") or "Offline")
    if age > 45 or not payload.get("gateway_connected") or not payload.get("ready"):
        status = "Offline"

    uptime_seconds = max(0, int(time.time() - APP_START_TIME))
    if last_seen and age <= 45:
        uptime_seconds = max(0, int(time.time() - max(0, time.time() - age)))

    return {
        "status": status,
        "latency": payload.get("latency"),
        "uptime": payload.get("uptime") or f"{uptime_seconds}s",
        "version": payload.get("version") or MISUKI_VERSION,
        "guild_count": int(payload.get("guild_count") or 0),
        "last_seen": last_seen,
        "gateway_connected": bool(payload.get("gateway_connected")),
        "ready": bool(payload.get("ready")),
    }


@app.route("/api/bot-status")
def bot_status_api():
    bot = get_bot_runtime_status()
    return jsonify({"ok": True, **bot})


def _health_payload():
    bot_status = get_bot_runtime_status()
    statuses = {
        "api": "operational",
        "database": _check_health_database(),
        "bot": "operational" if str(bot_status.get("status", "")).lower() == "online" else "down",
    }

    # Always materialise today's snapshot before returning the payload. This
    # makes the current day visible immediately, even when the history file
    # was empty after a restart/deploy.
    history = _record_health_snapshot(statuses)
    today = _health_today_key()
    today_snapshot = history.get(today, {})
    today_snapshot.update(statuses)
    history[today] = today_snapshot

    days = []
    today_date = datetime.now(timezone.utc).date()
    # Present the history chronologically: oldest day first, today last.
    for offset in range(89, -1, -1):
        day = today_date - timedelta(days=offset)
        key = day.isoformat()
        saved = history.get(key, {})
        days.append({
            "date": key,
            "api": saved.get("api", "unknown"),
            "database": saved.get("database", "unknown"),
            "bot": saved.get("bot", "unknown"),
            "incidents": saved.get("incidents", []),
        })

    # The overall health verdict must reflect the live site/API pulse,
    # database state and Discord bot heartbeat together. The API being reachable
    # by itself does not mean the whole Misuki service is healthy.
    overall_operational = all(
        statuses.get(name) == "operational"
        for name in ("api", "database", "bot")
    )

    return {
        "days": days,
        "current": statuses,
        "today": today,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "app_version": MISUKI_VERSION,
        "status": "operational" if overall_operational else "degraded",
        "bot": bot_status,
        "database_failover": database_failover_status(),
    }


@app.route("/health")
def health():
    # Record a fresh health snapshot as soon as the status page is opened.
    # The frontend will continue polling /api/health afterwards.
    try:
        _health_payload()
    except Exception as error:
        print(f"⚠️ Could not record initial health snapshot: {error}")
    return render_template("health.html", misuki_version=MISUKI_VERSION)


@app.route("/api/health")
def health_api():
    return jsonify(_health_payload())


@app.route("/call")
def call():
    # Database-independent endpoint used exclusively by external uptime monitors.
    # It must remain lightweight and return 200 even when PostgreSQL is unavailable.
    return "ok", 200, {"Content-Type": "text/plain; charset=utf-8"}

# =========================================================
# START
# =========================================================

bot_process = None
bot_start_lock = threading.Lock()


def start_discord_bot():
    global bot_process

    if not BOT_TOKEN:
        print("⚠️ Discord bot not started: DISCORD_BOT_TOKEN is not configured.")
        return

    bot_path = os.path.join(BASE_DIR, "bot.py")

    # Render runs this web process as a single instance. Do not keep a
    # PostgreSQL advisory-lock connection open just to guard the Discord
    # subprocess: that persistent connection prevents Neon from reaching
    # scale-to-zero and needlessly consumes compute time. Process-local
    # locking is sufficient here; the bot itself remains independent from
    # PostgreSQL availability.
    with bot_start_lock:
        if bot_process is not None and bot_process.poll() is None:
            print("ℹ️ Discord bot process is already running.")
            return

        try:
            bot_process = subprocess.Popen(
                [sys.executable, "-u", bot_path],
                cwd=BASE_DIR
            )
            print(
                f"🤖 Discord bot process started (PID {bot_process.pid}) "
                "without a persistent PostgreSQL lock."
            )
        except Exception as error:
            bot_process = None
            print(f"❌ Could not start Discord bot process: {error}")


def stop_discord_bot():
    global bot_process, bot_lock_connection

    if bot_process and bot_process.poll() is None:
        try:
            bot_process.terminate()
        except Exception:
            pass

    if bot_lock_connection:
        try:
            bot_lock_connection.close()
        except Exception:
            pass
        bot_lock_connection = None


# =========================================================

# =========================================================
# STANDALONE APP — ECONOMY / ANIMAL TEMPLE / RANKINGS
# =========================================================

GAMES_DB = os.path.join(BASE_DIR, "data", "misuki_games.db")
APP_JOBS = [
    (1, "🧹 Cleaner", 100, 60),
    (3, "📦 Warehouse Worker", 180, 90),
    (5, "🛒 Cashier", 280, 120),
    (8, "🔧 Technician", 420, 180),
    (12, "💻 Developer", 650, 240),
    (16, "🧑‍💼 Manager", 900, 300),
    (20, "🚀 Executive", 1300, 420),
]
APP_ANIMALS = [
    (1, "🐶 Dog"), (3, "🐱 Cat"), (7, "🦊 Fox"),
    (14, "🐺 Wolf"), (30, "🦅 Eagle"), (60, "🐯 Tiger"), (100, "🐉 Dragon"),
]

def _app_game_user():
    user=get_user()
    if not user:
        return None
    try:
        return int(str(user.get("id")))
    except (TypeError,ValueError):
        return None

def _app_game_rows(user_id=None):
    if not os.path.isfile(GAMES_DB):
        return []
    db=sqlite3.connect(GAMES_DB)
    db.row_factory=sqlite3.Row
    try:
        if user_id is None:
            rows=db.execute("SELECT guild_id,user_id,xp,balance,level,streak,best_streak,last_streak_date,animal,work_at FROM profiles").fetchall()
        else:
            rows=db.execute("SELECT guild_id,user_id,xp,balance,level,streak,best_streak,last_streak_date,animal,work_at FROM profiles WHERE user_id=?",(user_id,)).fetchall()
        return [dict(row) for row in rows]
    finally:
        db.close()

def _app_game_name(user_id):
    try:
        if "bot" in globals():
            u=bot.get_user(int(user_id))
            if u:
                return getattr(u,"display_name",None) or getattr(u,"name",None) or str(user_id)
    except Exception:
        pass
    return f"User {user_id}"

def _app_job(level):
    available=[job for job in APP_JOBS if level>=job[0]]
    return available[-1] if available else APP_JOBS[0]

@app.route("/api/app/economy",methods=["GET"])
def app_economy():
    user_id=_app_game_user()
    if user_id is None:
        return jsonify({"authenticated":False}),401
    rows=_app_game_rows(user_id)
    return jsonify({
        "ok":True,"authenticated":True,"currency":"MC","currency_name":"Misuki Coins",
        "balance":sum(int(r.get("balance") or 0) for r in rows),
        "xp":sum(int(r.get("xp") or 0) for r in rows),
        "level":max([int(r.get("level") or 1) for r in rows] or [1]),
        "streak":max([int(r.get("streak") or 0) for r in rows] or [0]),
        "best_streak":max([int(r.get("best_streak") or 0) for r in rows] or [0]),
        "animals":sorted({r.get("animal") for r in rows if r.get("animal")}),
        "server_count":len(rows),
    })

@app.route("/api/app/economy/work",methods=["POST"])
def app_economy_work():
    user_id=_app_game_user()
    if user_id is None:
        return jsonify({"authenticated":False}),401
    payload=request.get_json(silent=True) or {}
    try:
        guild_id=int(payload.get("guild_id"))
    except (TypeError,ValueError):
        return jsonify({"ok":False,"error":"A server is required."}),400
    allowed={str(g.get("id")) for g in get_user_guilds()} & {str(g.get("id")) for g in get_bot_guilds()}
    if str(guild_id) not in allowed:
        return jsonify({"ok":False,"error":"You are not authorized for that server."}),403
    if not os.path.isfile(GAMES_DB):
        return jsonify({"ok":False,"error":"Economy is not initialized yet."}),503
    db=sqlite3.connect(GAMES_DB)
    try:
        db.execute("INSERT OR IGNORE INTO profiles (guild_id,user_id) VALUES (?,?)",(guild_id,user_id))
        row=db.execute("SELECT xp,balance,level,work_at FROM profiles WHERE guild_id=? AND user_id=?",(guild_id,user_id)).fetchone()
        xp,balance,level,work_at=row
        now=time.time()
        job=_app_job(int(level or 1))
        if work_at and now<float(work_at):
            return jsonify({"ok":False,"error":"cooldown","remaining":max(1,int(float(work_at)-now))}),429
        amount=random.randint(max(50,job[2]-40),job[2]+80)
        gained=random.randint(12,24)
        new_xp=int(xp or 0)+gained
        thresholds=[0,100,250,500,850,1300,1850,2500,3250,4100,5100,6300,7700,9300,11100,13200,15600,18300,21300,24600,28200]
        new_level=1
        for n,t in enumerate(thresholds,1):
            if new_xp>=t:new_level=n
            else:break
        db.execute("UPDATE profiles SET balance=?,xp=?,level=?,work_at=? WHERE guild_id=? AND user_id=?",(int(balance or 0)+amount,new_xp,new_level,now+job[3],guild_id,user_id))
        db.commit()
        return jsonify({"ok":True,"amount":amount,"balance":int(balance or 0)+amount,"xp":new_xp,"level":new_level,"job":job[1]})
    finally:
        db.close()

@app.route("/api/app/economy/checkin",methods=["POST"])
def app_economy_checkin():
    user_id=_app_game_user()
    if user_id is None:
        return jsonify({"authenticated":False}),401
    payload=request.get_json(silent=True) or {}
    try:guild_id=int(payload.get("guild_id"))
    except (TypeError,ValueError):return jsonify({"ok":False,"error":"A server is required."}),400
    allowed={str(g.get("id")) for g in get_user_guilds()} & {str(g.get("id")) for g in get_bot_guilds()}
    if str(guild_id) not in allowed:return jsonify({"ok":False,"error":"You are not authorized for that server."}),403
    db=sqlite3.connect(GAMES_DB)
    try:
        db.execute("INSERT OR IGNORE INTO profiles (guild_id,user_id) VALUES (?,?)",(guild_id,user_id))
        row=db.execute("SELECT streak,best_streak,last_streak_date,animal FROM profiles WHERE guild_id=? AND user_id=?",(guild_id,user_id)).fetchone()
        streak,best,last_date,animal=row
        today=datetime.now(timezone.utc).date()
        if last_date==today.isoformat():
            return jsonify({"ok":False,"error":"already_checked_in"}),409
        previous=datetime.fromisoformat(last_date).date() if last_date else None
        new_streak=int(streak or 0)+1 if previous and (today-previous).days==1 else 1
        new_best=max(int(best or 0),new_streak)
        new_animal=animal
        for threshold,name in APP_ANIMALS:
            if new_streak>=threshold:new_animal=name
        db.execute("UPDATE profiles SET streak=?,best_streak=?,last_streak_date=?,animal=? WHERE guild_id=? AND user_id=?",(new_streak,new_best,today.isoformat(),new_animal,guild_id,user_id))
        db.commit()
        return jsonify({"ok":True,"streak":new_streak,"best_streak":new_best,"animal":new_animal})
    finally:db.close()

@app.route("/api/app/animals",methods=["GET"])
def app_animals():
    user_id=_app_game_user()
    if user_id is None:return jsonify({"authenticated":False}),401
    rows=_app_game_rows(user_id)
    best=max([int(r.get("best_streak") or 0) for r in rows] or [0])
    return jsonify({"ok":True,"best_streak":best,"animals":[{"threshold":t,"name":n,"unlocked":best>=t} for t,n in APP_ANIMALS]})

@app.route("/api/app/leaderboard",methods=["GET"])
def app_leaderboard():
    if _app_game_user() is None:return jsonify({"authenticated":False}),401
    aggregate={}
    for row in _app_game_rows():
        uid=int(row["user_id"]); item=aggregate.setdefault(uid,{"user_id":uid,"balance":0,"xp":0,"level":1,"best_streak":0})
        item["balance"]+=int(row.get("balance") or 0); item["xp"]+=int(row.get("xp") or 0)
        item["level"]=max(item["level"],int(row.get("level") or 1)); item["best_streak"]=max(item["best_streak"],int(row.get("best_streak") or 0))
    category=request.args.get("category","balance")
    if category not in {"balance","level","xp","best_streak"}:category="balance"
    ranked=sorted(aggregate.values(),key=lambda x:(-x[category],x["user_id"]))[:20]
    for item in ranked:item["name"]=_app_game_name(item["user_id"])
    return jsonify({"ok":True,"category":category,"items":ranked})

# STANDALONE APP MUSIC API
# =========================================================

MUSIC_COMMANDS_DIR = os.path.join(BASE_DIR, "data", "music_commands")
MUSIC_STATE_FILE = os.path.join(BASE_DIR, "data", "music_state.json")
os.makedirs(MUSIC_COMMANDS_DIR, exist_ok=True)

def _app_music_authorized_guilds(user):
    user_guilds = {
        str(guild.get("id")): guild
        for guild in get_user_guilds()
        if guild.get("id")
    }
    bot_guilds = {
        str(guild.get("id")): guild
        for guild in get_bot_guilds()
        if guild.get("id")
    }
    return [
        {"id": guild_id, "name": bot_guilds[guild_id].get("name") or user_guilds[guild_id].get("name") or "Discord Server"}
        for guild_id in user_guilds
        if guild_id in bot_guilds
    ]

@app.route("/api/app/profile", methods=["GET"])
def app_profile():
    user = get_user()
    if not user:
        return jsonify({"authenticated": False}), 401

    avatar_url = None
    if user.get("id") and user.get("avatar"):
        avatar_url = (
            f"https://cdn.discordapp.com/avatars/"
            f"{user['id']}/{user['avatar']}.png?size=128"
        )

    return jsonify({
        "authenticated": True,
        "user": {
            "id": str(user.get("id") or ""),
            "username": user.get("username") or "",
            "global_name": user.get("global_name") or "",
            "avatar_url": avatar_url,
        },
        "plan": "free",
    })


@app.route("/api/app/music/guilds", methods=["GET"])
def app_music_guilds():
    user = get_user()
    if not user:
        return jsonify({"authenticated": False, "guilds": []}), 401
    return jsonify({"authenticated": True, "guilds": _app_music_authorized_guilds(user)})

@app.route("/api/app/music/state", methods=["GET"])
def app_music_state():
    user = get_user()
    if not user:
        return jsonify({"authenticated": False}), 401

    guild_id = str(request.args.get("guild_id") or "").strip()
    if not guild_id:
        return jsonify({"ok": False, "error": "A server is required."}), 400

    allowed = {item["id"] for item in _app_music_authorized_guilds(user)}
    if guild_id not in allowed:
        return jsonify({"ok": False, "error": "You are not a member of that server or Misuki is not installed there."}), 403

    try:
        with open(MUSIC_STATE_FILE, "r", encoding="utf-8") as file:
            state = json.load(file)
    except (OSError, ValueError):
        state = {"guilds": {}}

    guild_state = (state.get("guilds") or {}).get(guild_id) or {
        "playing": False,
        "paused": False,
        "loop": False,
        "volume": 100,
        "voice_channel_id": None,
        "voice_channel_name": None,
        "current": None,
        "queue": [],
    }
    return jsonify({"ok": True, "guild": guild_state})

@app.route("/api/app/music/audio", methods=["GET", "HEAD"])
def app_music_audio():
    """Proxy the current track's resolved audio stream to the installed app."""
    user = get_user()
    if not user:
        return jsonify({"ok": False, "authenticated": False}), 401

    guild_id = str(request.args.get("guild_id") or "").strip()
    if not guild_id:
        return jsonify({"ok": False, "error": "A server is required."}), 400

    allowed = {item["id"] for item in _app_music_authorized_guilds(user)}
    if guild_id not in allowed:
        return jsonify({"ok": False, "error": "You are not authorized for that server."}), 403

    try:
        with open(MUSIC_STATE_FILE, "r", encoding="utf-8") as file:
            state = json.load(file)
    except (OSError, ValueError):
        state = {"guilds": {}}

    current = ((state.get("guilds") or {}).get(guild_id) or {}).get("current") or {}
    stream_url = str(current.get("stream_url") or "").strip()
    if not stream_url:
        return jsonify({"ok": False, "error": "No playable track is ready."}), 404

    upstream_headers = {
        str(key): str(value)
        for key, value in (current.get("http_headers") or {}).items()
        if str(key).lower() in {"user-agent", "referer", "origin", "accept", "accept-language"} and value
    }
    range_header = request.headers.get("Range")
    if range_header:
        upstream_headers["Range"] = range_header

    def _queue_music_refresh():
        command = {
            "id": secrets.token_hex(12),
            "action": "refresh",
            "guild_id": guild_id,
            "user_id": str(user.get("id") or ""),
            "created_at": time.time(),
        }
        command_path = os.path.join(MUSIC_COMMANDS_DIR, command["id"] + ".json")
        temporary_path = command_path + ".tmp"
        try:
            with open(temporary_path, "w", encoding="utf-8") as file:
                json.dump(command, file, ensure_ascii=False)
            os.replace(temporary_path, command_path)
            return True
        except OSError as error:
            print(f"⚠️ Could not queue app music refresh: {type(error).__name__}: {error}")
            try:
                os.remove(temporary_path)
            except OSError:
                pass
            return False

    def _read_current():
        try:
            with open(MUSIC_STATE_FILE, "r", encoding="utf-8") as file:
                fresh_state = json.load(file)
        except (OSError, ValueError):
            return {}
        return ((fresh_state.get("guilds") or {}).get(guild_id) or {}).get("current") or {}

    try:
        upstream = requests.get(
            stream_url,
            headers=upstream_headers,
            stream=True,
            timeout=(10, 30),
            allow_redirects=True,
        )
    except requests.RequestException as error:
        print(f"⚠️ App music upstream request failed: {type(error).__name__}: {error}")
        upstream = None

    if upstream is None or upstream.status_code not in (200, 206):
        if upstream is not None:
            upstream.close()

        # YouTube/SoundCloud stream URLs expire. Refresh the resolved source
        # through the music cog, then retry once with the new URL.
        if _queue_music_refresh():
            deadline = time.monotonic() + 6.0
            previous_url = stream_url
            while time.monotonic() < deadline:
                time.sleep(0.35)
                refreshed = _read_current()
                refreshed_url = str(refreshed.get("stream_url") or "").strip()
                if refreshed_url and refreshed_url != previous_url:
                    stream_url = refreshed_url
                    upstream_headers = {
                        str(key): str(value)
                        for key, value in (refreshed.get("http_headers") or {}).items()
                        if str(key).lower() in {"user-agent", "referer", "origin", "accept", "accept-language"} and value
                    }
                    if range_header:
                        upstream_headers["Range"] = range_header
                    try:
                        upstream = requests.get(
                            stream_url,
                            headers=upstream_headers,
                            stream=True,
                            timeout=(10, 30),
                            allow_redirects=True,
                        )
                    except requests.RequestException:
                        upstream = None
                    if upstream is not None and upstream.status_code in (200, 206):
                        break
                    if upstream is not None:
                        upstream.close()
                        upstream = None

        if upstream is None or upstream.status_code not in (200, 206):
            if upstream is not None:
                upstream.close()
            return jsonify({"ok": False, "error": "The audio stream is temporarily unavailable. Try Play again to refresh it."}), 502

    response_headers = {}
    for header in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Cache-Control"):
        value = upstream.headers.get(header)
        if value:
            response_headers[header] = value
    response_headers.setdefault("Accept-Ranges", "bytes")
    response_headers.setdefault("Cache-Control", "no-store")

    if request.method == "HEAD":
        upstream.close()
        return ("", upstream.status_code, response_headers)

    def stream_chunks():
        try:
            for chunk in upstream.iter_content(chunk_size=64 * 1024):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    return app.response_class(
        stream_chunks(),
        status=upstream.status_code,
        headers=response_headers,
        direct_passthrough=True,
    )


@app.route("/api/app/music/control", methods=["POST"])
def app_music_control():
    user = get_user()
    if not user:
        return jsonify({"ok": False, "authenticated": False}), 401

    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip().lower()
    guild_id = str(payload.get("guild_id") or "").strip()
    allowed_actions = {"play", "play_app", "pause", "resume", "skip", "stop", "loop", "shuffle", "remove", "volume", "leave", "refresh"}

    if action not in allowed_actions or not guild_id:
        return jsonify({"ok": False, "error": "Invalid music request."}), 400

    allowed = {item["id"] for item in _app_music_authorized_guilds(user)}
    if guild_id not in allowed:
        return jsonify({"ok": False, "error": "You are not authorized for that server."}), 403

    command = {
        "id": secrets.token_hex(12),
        "action": action,
        "guild_id": guild_id,
        "user_id": str(user.get("id") or ""),
        "created_at": time.time(),
    }

    if action in {"play", "play_app"}:
        query = str(payload.get("query") or "").strip()
        if not query or len(query) > 500:
            return jsonify({"ok": False, "error": "Enter a valid song name or supported URL."}), 400
        command["query"] = query
    elif action == "remove":
        try:
            index = int(payload.get("index"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid queue position."}), 400
        command["index"] = index
    elif action == "volume":
        try:
            volume = max(0, min(200, int(payload.get("volume"))))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid volume."}), 400
        command["volume"] = volume

    command_path = os.path.join(MUSIC_COMMANDS_DIR, command["id"] + ".json")
    temporary_path = command_path + ".tmp"
    try:
        with open(temporary_path, "w", encoding="utf-8") as file:
            json.dump(command, file, ensure_ascii=False)
        os.replace(temporary_path, command_path)
    except Exception as error:
        try:
            os.remove(temporary_path)
        except OSError:
            pass
        print(f"❌ Could not queue app music command: {error}")
        return jsonify({"ok": False, "error": "The music request could not be queued."}), 500

    return jsonify({"ok": True, "queued": True, "action": action})




# =========================================================
# APP LICENSE SPENDING — OWNER ONLY
# =========================================================

@app.route("/api/app/license-spending", methods=["GET"])
def app_license_spending():
    user = get_user()
    if not user:
        return jsonify({"authenticated": False}), 401

    if not OWNER_DISCORD_ID or str(user.get("id") or "") != str(OWNER_DISCORD_ID):
        return jsonify({"authenticated": True, "authorized": False}), 403

    raw_total = os.getenv("MISUKI_TOTAL_SPENT", "0").strip()
    try:
        total = float(raw_total)
    except (TypeError, ValueError):
        total = 0.0

    currency = (os.getenv("MISUKI_SPENDING_CURRENCY", "EUR") or "EUR").strip().upper()
    history = []
    raw_history = (os.getenv("MISUKI_SPENDING_HISTORY_JSON", "") or "").strip()
    if raw_history:
        try:
            parsed = json.loads(raw_history)
            if isinstance(parsed, list):
                history = parsed[:25]
        except Exception:
            history = []

    return jsonify({
        "authenticated": True,
        "authorized": True,
        "license": os.getenv("MISUKI_LICENSE_NAME", "Misuki License"),
        "total_spent": round(total, 2),
        "currency": currency,
        "purchases": history,
    })
# =========================================================
# STANDALONE APP — NEWS / LICENSES
# =========================================================

@app.route("/api/app/news", methods=["GET"])
def app_news():
    """Return staff-published news and the authenticated user's unread count."""
    session_user_id = str(session.get("user_id") or "").strip()
    try:
        with managed_database_connection(application_name="misuki-news") as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT id, title, body, tag, author_name, created_at, banner_image, banner_color
                    FROM app_news_items
                    ORDER BY created_at DESC, id DESC
                    LIMIT 50
                """)
                rows=cursor.fetchall()
                unread=0
                if session_user_id:
                    cursor.execute("""
                        SELECT COUNT(*) AS count
                        FROM app_news_items n
                        LEFT JOIN app_news_reads r ON r.news_id=n.id AND r.user_id=%s
                        WHERE r.news_id IS NULL
                    """,(session_user_id,))
                    unread=int(cursor.fetchone()["count"] or 0)
        items=[]
        for row in rows:
            item=dict(row)
            created=str(item.get("created_at") or "")
            item["date"]=created[:10] if created else ""
            item["summary"]=str(item.get("body") or "").replace("\n"," ").strip()
            if len(item["summary"])>180:
                item["summary"]=item["summary"][:177].rstrip()+"..."
            items.append(item)
        return jsonify({"ok":True,"items":items,"unread":unread})
    except Exception as error:
        print(f"❌ App news error: {error}")
        return jsonify({"ok":False,"items":[],"unread":0,"error":"News is temporarily unavailable."}),503

@app.route("/api/app/news/read", methods=["POST"])
def app_news_read():
    user=get_user()
    if not user:
        return jsonify({"ok":False,"error":"Login required."}),401
    payload=request.get_json(silent=True) or {}
    ids=payload.get("ids") or []
    if not isinstance(ids,list):
        ids=[ids]
    try:
        news_ids=[int(x) for x in ids if str(x).isdigit()]
        with managed_database_connection(application_name="misuki-news") as connection:
            with connection.cursor() as cursor:
                for news_id in news_ids:
                    cursor.execute("""
                        INSERT INTO app_news_reads(user_id,news_id,read_at)
                        VALUES(%s,%s,%s)
                        ON CONFLICT(user_id,news_id) DO UPDATE SET read_at=EXCLUDED.read_at
                    """,(str(user.get("id")),news_id,utc_now().isoformat()))
            connection.commit()
        return jsonify({"ok":True})
    except Exception as error:
        print(f"❌ App news read error: {error}")
        return jsonify({"ok":False,"error":"Could not update news status."}),500

@app.route("/api/app/news", methods=["POST"])
def app_news_create():
    user=get_user()
    current_user_id=str(user.get("id") or "").strip() if user else ""
    is_owner=bool(OWNER_DISCORD_ID and current_user_id == str(OWNER_DISCORD_ID).strip())
    is_configured_admin=bool(current_user_id and current_user_id in ADMIN_DISCORD_IDS)
    if not user or not (is_owner or is_configured_admin or is_admin(user)):
        return jsonify({"ok":False,"error":"Staff access required."}),403
    payload=request.get_json(silent=True) or {}
    title=str(payload.get("title") or "").strip()
    body=str(payload.get("body") or "").strip()
    tag=str(payload.get("tag") or "NEWS").strip()[:32] or "NEWS"
    if not title or not body:
        return jsonify({"ok":False,"error":"Title and body are required."}),400
    if len(title)>160 or len(body)>5000:
        return jsonify({"ok":False,"error":"News content is too long."}),400
    banner_image=str(payload.get("banner_image") or "").strip()[:1000]
    banner_color=str(payload.get("banner_color") or "#5865F2").strip()
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", banner_color):
        banner_color="#5865F2"
    author_name="Misuki Team"
    now=utc_now().isoformat()
    try:
        with managed_database_connection(application_name="misuki-news-publish") as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute("""
                    INSERT INTO app_news_items(title,body,tag,author_id,author_name,created_at,banner_image,banner_color)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                    RETURNING id
                """,(title,body,tag,str(user.get("id")),author_name,now,banner_image,banner_color))
                news_id=int(cursor.fetchone()["id"])
                cursor.execute("SELECT DISTINCT user_id FROM notification_subscriptions")
                subscribed_users=[str(row["user_id"]) for row in cursor.fetchall()]
                for uid in subscribed_users:
                    cursor.execute("""
                        INSERT INTO notifications(user_id,type,title_key,body_key,payload,url,is_read,created_at)
                        VALUES(%s,'app_news',%s,%s,%s,'/app#news-' || %s,FALSE,%s)
                    """,(uid,"news:"+str(news_id),title,json.dumps({"news_id":news_id,"tag":tag}),news_id,now))
            connection.commit()
        push_count=0
        for uid in subscribed_users:
            push_count += send_web_push_notification(uid,"Misuki News",title,"/app#news")
        return jsonify({"ok":True,"id":news_id,"notifications":len(subscribed_users),"push_sent":push_count})
    except Exception as error:
        print(f"❌ App news publish error: {error}")
        return jsonify({"ok":False,"error":"Could not publish the news item."}),500

@app.route("/api/app/news/<int:news_id>", methods=["PATCH", "DELETE"])
def app_news_modify(news_id):
    user=get_user()
    current_user_id=str(user.get("id") or "").strip() if user else ""
    is_owner=bool(OWNER_DISCORD_ID and current_user_id == str(OWNER_DISCORD_ID).strip())
    is_configured_admin=bool(current_user_id and current_user_id in ADMIN_DISCORD_IDS)
    if not user or not (is_owner or is_configured_admin or is_admin(user)):
        return jsonify({"ok":False,"error":"Staff access required."}),403
    try:
        with managed_database_connection(application_name="misuki-news-modify") as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                if request.method=="DELETE":
                    cursor.execute("DELETE FROM app_news_items WHERE id=%s RETURNING id",(news_id,))
                    deleted=cursor.fetchone()
                    if not deleted:
                        return jsonify({"ok":False,"error":"News item not found."}),404
                    connection.commit()
                    return jsonify({"ok":True,"deleted":news_id})
                payload=request.get_json(silent=True) or {}
                title=str(payload.get("title") or "").strip()
                body=str(payload.get("body") or "").strip()
                tag=str(payload.get("tag") or "NEWS").strip()[:32] or "NEWS"
                banner_image=str(payload.get("banner_image") or "").strip()[:1000]
                banner_color=str(payload.get("banner_color") or "#5865F2").strip()
                if not re.fullmatch(r"#[0-9A-Fa-f]{6}",banner_color):
                    banner_color="#5865F2"
                if not title or not body:
                    return jsonify({"ok":False,"error":"Title and content are required."}),400
                if len(title)>160 or len(body)>5000:
                    return jsonify({"ok":False,"error":"News content is too long."}),400
                cursor.execute("""
                    UPDATE app_news_items
                    SET title=%s,body=%s,tag=%s,author_name='Misuki Team',banner_image=%s,banner_color=%s
                    WHERE id=%s
                    RETURNING id
                """,(title,body,tag,banner_image,banner_color,news_id))
                updated=cursor.fetchone()
                if not updated:
                    connection.rollback()
                    return jsonify({"ok":False,"error":"News item not found."}),404
            connection.commit()
        return jsonify({"ok":True,"id":news_id})
    except Exception as error:
        print(f"❌ App news modify error: {error}")
        return jsonify({"ok":False,"error":"Could not modify the news item."}),500

@app.route("/api/app/news/access", methods=["GET"])
def app_news_access():
    user=get_user()
    current_user_id=str(user.get("id") or "").strip() if user else ""
    is_owner=bool(OWNER_DISCORD_ID and current_user_id == str(OWNER_DISCORD_ID).strip())
    is_configured_admin=bool(current_user_id and current_user_id in ADMIN_DISCORD_IDS)
    staff=bool(user and (is_owner or is_configured_admin or is_admin(user)))
    return jsonify({
        "authenticated": bool(user),
        "staff": staff,
        "owner": is_owner,
        "configured_admin": is_configured_admin,
    })

@app.route("/api/app/licenses", methods=["GET"])
def app_licenses():
    user=get_user()
    if not user:
        return jsonify({"authenticated":False}),401
    guilds=_app_music_authorized_guilds(user)
    ids=[str(g["id"]) for g in guilds]
    if not ids:
        return jsonify({"ok":True,"licenses":[]})
    try:
        with database_connection() as connection:
            with connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT guild_id, status, expires_at, created_at
                    FROM licenses
                    WHERE guild_id = ANY(%s::bigint[])
                    ORDER BY created_at DESC
                """,(ids,))
                rows=cursor.fetchall()
        names={str(g["id"]):g["name"] for g in guilds}
        return jsonify({"ok":True,"licenses":[dict(row,server_name=names.get(str(row["guild_id"]),"Discord Server")) for row in rows]})
    except Exception as error:
        print(f"❌ App license list error: {error}")
        return jsonify({"ok":False,"licenses":[],"error":"Licenses are temporarily unavailable."}),503




@app.route("/api/site-theme", methods=["GET"])
def site_theme():
    """Return the current temporary public website theme."""
    try:
        state = get_theme()
        return jsonify({
            "ok": True,
            "theme": state.get("theme", "default"),
            "expires_at": state.get("expires_at"),
        })
    except Exception as error:
        print(f"⚠️ Site theme state error: {error}")
        return jsonify({"ok": True, "theme": "default", "expires_at": None})



# =========================================================
# FESTIVE THEME ASSETS
# =========================================================
# The festive artwork lives with the website assets. Expose it through the
# same /assets/images URL namespace used by the rest of the site.
@app.route("/assets/images/<path:filename>")
def themed_image_assets(filename):
    root_dir=os.path.join(ASSETS_DIR, "images")
    root_path=os.path.join(root_dir, filename)
    if os.path.isfile(root_path):
        return send_from_directory(root_dir, filename)

    festive_dir=os.path.join(WEBSITE_DIR, "assets", "images")
    festive_path=os.path.join(festive_dir, filename)
    if os.path.isfile(festive_path):
        return send_from_directory(festive_dir, filename)

    return jsonify({"error":"Asset not found."}),404

def _start_runtime():

    print(
        "=========================================="
    )

    print(
        "🌐 Misuki OAuth2 Web Server"
    )

    print(
        "=========================================="
    )

    print(
        f"🌐 Port: {PORT}"
    )

    print(
        f"🔐 Client ID configured: "
        f"{bool(CLIENT_ID)}"
    )

    print(
        f"🔑 Client Secret configured: "
        f"{bool(CLIENT_SECRET)}"
    )

    print(
        f"🤖 Bot Token configured: "
        f"{bool(BOT_TOKEN)}"
    )

    print(
        f"🗄️ PostgreSQL configured: "
        f"{bool(DATABASE_URL)}"
    )

    print(
        f"👑 Admin IDs configured: "
        f"{len(ADMIN_DISCORD_IDS)}"
    )

    print(
        f"🔐 Login Redirect configured: "
        f"{bool(DISCORD_LOGIN_REDIRECT_URI)}"
    )

    print(
        f"💳 PayPal Client ID configured: "
        f"{bool(PAYPAL_CLIENT_ID)}"
    )

    print(
        f"💳 PayPal Client Secret configured: "
        f"{bool(PAYPAL_CLIENT_SECRET)}"
    )

    print(
        f"💳 PayPal Mode: "
        f"{PAYPAL_MODE}"
    )

    print(
        f"💶 PayPal Currency: "
        f"{PAYPAL_CURRENCY}"
    )

    print(
        f"💰 Advertisement Prices: "
        f"7d €{ADVERTISEMENT_PRICES[7]:.2f} | "
        f"14d €{ADVERTISEMENT_PRICES[14]:.2f} | "
        f"30d €{ADVERTISEMENT_PRICES[30]:.2f}"
    )

    print(
        f"🗝️ Persistent Flask Secret: "
        f"{bool(os.getenv('FLASK_SECRET_KEY'))}"
    )

    print(
        f"🍪 Secure Cookies: "
        f"{COOKIE_SECURE}"
    )

    print(
        f"🔔 Web Push configured: "
        f"{bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY)}"
    )

    print(
        "=========================================="
    )

    start_health_monitor()
    start_discord_bot()
    atexit.register(stop_discord_bot)

    # Dedicated Test service only: launch the deterministic validator directly
    # after the bot process has been started. The validator itself has a short
    # startup grace period, so there is no fragile outer timer that can be lost
    # during Render instance transitions.
    test_key_configured = bool((os.getenv("MISUKI_FAILOVER_TEST_KEY") or "").strip())
    test_mode = (os.getenv("MISUKI_FAILOVER_TEST_MODE") or "").strip().lower()
    print(f"🧪 Test failover launcher: key_configured={test_key_configured}, mode={test_mode or 'unset'}")
    if test_key_configured and test_mode == "full":
        def _start_controlled_test():
            try:
                from database_manager import _autorun_controlled_failover_test
                print("🧪 AUTORUN: launching controlled failover validation from Test startup.")
                _autorun_controlled_failover_test()
            except Exception as exc:
                print(f"❌ Could not launch controlled failover validation: {type(exc).__name__}: {exc}")

        thread = threading.Thread(target=_start_controlled_test, name="misuki-failover-test-startup", daemon=False)
        thread.start()

    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False
    )

if __name__ == "__main__":
    _start_runtime()
