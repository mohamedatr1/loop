# REMAINING_RISKS — Loop v1.7.0

Honest register of risks/limitations that remain after the v1.7.0 commercial
closure (`FINAL_COMMERCIAL_READINESS.md`) and the review-fix pass (judge/
deterministic separation, session-forking closed, browser keys session-only,
CI browser-E2E self-seeding). Nothing here is hidden; each item states
impact and the operator action that closes it.

| # | Risk | Severity | Mitigation in place | Operator action to close |
|---|---|---|---|---|
| R1 | DNS rebinding TOCTOU beyond single-resolution pinning (e.g. resolver lies differently per query path) | Low | Single resolution per request, connect to validated IP, TLS hostname verification | Egress firewall/proxy allowlist in production |
| R2 | Docker images not built in the dev environment (no Docker here) | Low | CI `docker-build` job builds both images on push and passed in GitHub Actions; Dockerfiles pinned (python:3.12-slim, node:20-alpine) | Build locally where Docker exists before relying on image-only deployment |
| R3 | Live IdP / SMTP / S3 not exercised with real credentials | Medium | OIDC contract-tested cross-instance; SMTP code path standard; S3 key validation unit-tested | Configure your IdP/SMTP/bucket and run one login/reset/blob round-trip |
| R4 | Local stack depends on pgserver keeper process for PostgreSQL | Medium (local only) | Persistent `pgdata-live/` dir; `scripts/run_live_postgres.py` restarts cleanly | Production: managed PostgreSQL (Compose `db` service or RDS/Cloud SQL) |
| R5 | TS SDK has no browser durability (in-memory strict only) | Low | Documented narrower contract; Node spool provided | None — by design; use Python SDK where crash-safety is required |
| R6 | `/metrics` requires authentication (API key, dashboard session, or `LOOP_METRICS_TOKEN`) | Low | Unauthenticated requests get 401; counts only, no payloads/secrets | Use a dedicated `LOOP_METRICS_TOKEN` for scrapers; rotate it like any credential; optionally also restrict at the reverse proxy |
| R7 | OIDC state/verifier stored server-side in DB (verifier is not hashed) | Low | DB is the trust boundary; state rows expire in 10 min and are single-use | Encrypt DB at rest; short-lived rows limit exposure |
| R8 | Threaded-server E2E test flaked once under full-suite load | Low | Passes standalone + on rerun (100/100 full suite) | None — monitor CI; quarantine only if it recurs |
| R11 | Browser holds per-project long-lived keys in `sessionStorage` only (tab-scoped) to mint short-lived sessions when switching projects — never in `localStorage` | Low | Cleared when the tab closes; same exposure window as the `ls_` session token itself; legacy `localStorage` copies are purged on load | Close the tab to clear; a future backend "switch session" endpoint (org-scoped, old session revoked) could remove even this |
| R9 | Demo/OpenCode keys were shared in chat during development | Medium | Loop owner key rotated (old → 401); .env files gitignored | Rotate the OpenCode Go key in their console; mint fresh Loop keys per user |
| R10 | Judge/provider pricing tables drift | Low | Costs flagged estimated; unknown pricing = null | Refresh `PRICING_PER_1M` per provider changes |
