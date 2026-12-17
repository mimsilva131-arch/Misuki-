# Misuki emergency runtime

This directory contains the provider-neutral emergency runtime for the failover plan.

## Test-branch phases

1. **Independent monitoring** — GitHub Actions probes the real Test URL.
2. **Database failover** — database_manager.py implements A → B, the fallback journal, C reconstruction, validation, and delayed A deletion.
3. **Emergency runtime** — the repository can be started on an independent provider with the same Python dependencies and Test environment variables.
4. **Traffic failover** — requires a custom domain and DNS/proxy provider; the Render onrender.com hostname cannot be switched by this repository.
5. **Bot split-brain protection** — must be enabled before running two bot instances simultaneously. The current Test implementation does not claim that protection is complete.

## Test-only rule

Do not point this runtime at production credentials while validating it.

## Launch

Run:

    python backend/app.py

Expose PORT (default 10000). Use /call as the provider health check because it is database-independent.
