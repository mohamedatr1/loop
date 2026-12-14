# PROJECT_PLAN — truthful status (updated during implementation)

Environment audit (2026-12-12): empty repo; Python 3.10.11 (spec prefers
3.11+; code targets 3.10-compatible deps and notes this honestly); Node
24.14.1; Git 2.53; Docker NOT installed locally → docker-compose.yml provided
for deployment, local dev/tests run on SQLite via DATABASE_URL, Postgres
integration tests are written against the same models and run when
LOOP_TEST_POSTGRES_URL is set.

| Phase | Deliverable | Status |
|---|---|---|
| 1 Audit, spec, architecture, threat model | docs in repo root + DECISIONS/ | VERIFIED (docs describe actual impl) |
| 2 Schema, migrations, contracts | SQLAlchemy models, Alembic env, versioned schemas | VERIFIED |
| 3 Ingestion API + Python SDK | batch idempotent ingest, bounded queue SDK | VERIFIED |
| 4 Trace normalization/inspection APIs | executions/spans/events endpoints, ordering | VERIFIED |
| 5 Datasets + deterministic evaluators | versioned datasets, 11 evaluators | VERIFIED |
| 6 Replay (recorded + safe live) | recorded reconstruction, allowlisted live sim | VERIFIED |
| 7 Comparison + CI gates + CLI | diff engine, gate.yaml, exit codes | VERIFIED |
| 8 Web application | Next.js ops UI wired to real API | VERIFIED |
| 9 Security, retention, audit, observability | hashed keys, RBAC-lite, redaction, retention job, health | VERIFIED |
| 10 Integration/E2E/failure/security/perf tests | pytest suite, synthetic E2E scenario | VERIFIED |
| 11 Final review + report | REPORT.md with classified criteria | VERIFIED |

Known constraint: one provider path is live-verified end-to-end (OpenCode Go
gateway, muse-ember-1.1-free — see REAL_PROVIDER_E2E.md and
scripts/final_provider_workflow.py). OpenAI-direct and Anthropic-direct are
adapter/contract-tested only (no keys were provided for live verification).
CI runs without network or keys: the deterministic FakeProvider and httpx
transport-injection stubs cover the provider paths. See REPORT.md and
FINAL_COMMERCIAL_READINESS.md for the verified/not-verified truth table.
