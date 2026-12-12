# OPERATIONS

Install: `pip install -r backend/requirements.txt && pip install -e sdk`
Migrate: `cd backend && alembic upgrade head` (SQLite/Postgres).
Run: `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
Docker: `docker compose up --build` (set LOOP_DB_PASSWORD, LOOP_BOOTSTRAP_TOKEN,
LOOP_SECRET_KEY in .env).
Health: GET /health (liveness), GET /ready (DB reachable). Structured JSON logs.
TLS: terminate at reverse proxy (Caddy/nginx/ALB); set LOOP_CORS_ORIGINS.
Backup (tested, DB-agnostic): `loop backup create --file backup.json` /
`loop backup restore --file backup.json` (logical JSON dump/restore, works on
SQLite + PostgreSQL). Native alternative: `pg_dump $DATABASE_URL > backup.sql`
then restore + `alembic upgrade head`. Offloaded payloads live under
LOOP_STORAGE_DIR (default ./loop-data) — back that directory up alongside the DB.
Judge config: set LOOP_JUDGE_BASE_URL / LOOP_JUDGE_MODEL / LOOP_JUDGE_API_KEY
or per-evaluator config in the eval run; results carry full provenance.
Retention: run per-project retention endpoint or CLI `loop retention run`.
Rollback: previous image + DB snapshot; migrations are additive-first.
Upgrade: pull, migrate, restart — verify /ready + smoke E2E.
Reverse proxy: copy deploy/Caddyfile.example (automatic HTTPS) or
deploy/nginx.conf.example (certbot) and set your domain. Production env:
copy .env.production.example to .env, generate the two CHANGE_ME secrets
with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
Accounts: registration is off unless LOOP_ALLOW_REGISTRATION=true.
Webhooks: PUT /v1/projects/{id}/webhook {url, secret, events:["gate.completed"]}
— deliveries are HMAC-SHA256 signed (X-Loop-Signature) and Slack-compatible.
Scheduled backup: scripts/backup.sh (cron) or scripts/backup.ps1 (Task Scheduler).
Scheduled evaluations: POST /v1/projects/{id}/schedules/run-due from cron, e.g.
  curl -X POST -H "Authorization: Bearer $KEY" https://YOUR_DOMAIN/api/v1/projects/$PID/schedules/run-due
SSO (optional): set LOOP_OIDC_ISSUER/CLIENT_ID/CLIENT_SECRET/REDIRECT_URI;
users sign in via GET /v1/auth/oidc/authorize-url → POST /v1/auth/oidc/callback.
State is DB-backed (oidc_states, PKCE+nonce, atomic single-use) so callbacks
work across instances; PostgreSQL is required for multi-instance OIDC.
Pre-flight: python scripts/production_check.py (must show 0 FAIL).
SDK strict spool: pass spool_dir="/var/lib/loop/spool" (0600 files, quota via
max_spool_bytes) for crash-safe delivery; corrupt files land in spool/corrupt/.
SSRF: webhook/judge destinations to private IPs are blocked unless
LOOP_ALLOW_PRIVATE_DESTINATIONS=true (local dev only). Orphan sweep:
python scripts/cleanup_orphans.py [--delete]. Also back up LOOP_STORAGE_DIR
alongside the DB dump so referenced blobs restore consistently.
Local live-PostgreSQL stack (no Docker): python scripts/run_live_postgres.py
(persistent pgdata-live/, writes pg_uri_live.txt), restore with
scripts/go_live_migrate.py, point DATABASE_URL at the URI, start uvicorn.
Load test: python scripts/load_test.py (measured locally ~24 exec/s with
per-request auth+rate-limit overhead; measure on your infra before quoting).
