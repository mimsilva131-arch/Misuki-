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

    return {
        "days": days,
        "current": statuses,
        "today": today,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "app_version": MISUKI_VERSION,
    }


@app.route("/health")
def health():
    # Record a fresh health snapshot as soon as the status page is opened.
    # The frontend will continue polling /api/health afterwards.
    try:
        _health_payload()
    except Exception as error:
        print(f"⚠️ Could not record initial health snapshot: {error}")
    return render_template("health.html")