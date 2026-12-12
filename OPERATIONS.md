# OPERATIONS

Install: `pip install -r backend/requirements.txt && pip install -e sdk`
Migrate: `cd backend && alembic upgrade head` (SQLite/Postgres).
Run: `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
Docker: `docker compose up --build` (set LOOP_DB_PASSWORD, LOOP_BOOTSTRAP_TOKEN,
LOOP_SECRET_KEY in .env).
Health: GET /health (liveness), GET /ready (DB reachable). Structured JSON logs.
TLS: terminate at reverse proxy (Caddy/nginx/ALB); set LOOP_CORS_ORIGINS.
Backup: `pg_dump $DATABASE_URL > backup.sql`; SQLite: copy file after
checkpoint. Restore: drop/create DB, `psql < backup.sql`, `alembic upgrade head`.
Retention: run per-project retention endpoint or CLI `loop retention run`.
Rollback: previous image + DB snapshot; migrations are additive-first.
Upgrade: pull, migrate, restart — verify /ready + smoke E2E.
Vercel CLI note: not required for this stack; deploy API as a container/VM.
