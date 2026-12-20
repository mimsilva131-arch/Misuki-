# Misuki emergency runtime

This directory contains the provider-neutral emergency runtime for the failover plan.

## Test-branch phases

1. **Independent monitoring** — GitHub Actions probes the real Test URL.
2. **Database failover** — database_manager.py implements A → B, the fallback journal, C reconstruction, validation, and delayed A deletion.
3. **Emergency runtime** — the repository can be started on an independent provider with the same Python dependencies and Test environment variables.
4. **Traffic failover** — requires a custom domain and DNS/proxy provider; the Render onrender.com hostname cannot be switched by this repository.
5. **Bot split-brain protection** — `bot_leader.py` uses a shared Supabase lease. Both the Render and emergency instances must use the same fallback/coordination database. If the lease cannot be reached, the bot fails closed.

## Test-only rule

Do not point this runtime at production credentials while validating it.

## Launch

Run:

    python backend/app.py

Expose PORT (default 10000). Use /call as the provider health check because it is database-independent.


## What is now prepared

- `emergency/Dockerfile` packages the same Misuki runtime for a provider outside Render.
- `emergency/cloudflare_failover.py` can switch a custom-domain DNS record between the primary Render origin and the emergency origin.
- `.github/workflows/misuki-test-emergency-failover.yml` exposes the traffic switch as a manual Test workflow until a custom domain and Cloudflare secrets are configured.
- `bot_leader.py` prevents two instances from owning the Discord bot at the same time.

### Test prerequisites

The real Test Render service is currently suspended for billing, so these pieces cannot yet be live-validated there. No production credentials are required for the code changes themselves.

For an actual emergency deployment, configure the Test environment with:
- `DATABASE_FALLBACK_URL` / `SUPABASE_POOLER_URL`
- `DISCORD_BOT_TOKEN`
- the normal Misuki environment variables
- optionally `MISUKI_RUNTIME_NAME` to identify the runtime in logs

For automatic custom-domain switching, add the GitHub Test secrets referenced by `misuki-test-emergency-failover.yml`.
