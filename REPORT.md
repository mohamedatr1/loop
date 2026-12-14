# LOOP — Final Engineering Report

Date: 2026-12-12. Environment: Windows, Python 3.10.11 (dev), Node 24.14.1.
Everything below was verified **without Docker**: SQLite locally, and real
PostgreSQL 16.2 via a `pgserver` test cluster (pip-bundled Postgres). Docker
Compose files are provided for deployment but were not needed for verification.

## 1. Implemented capabilities
Record (SDK ingestion, idempotent batches, quarantine) → Inspect (executions,
nested spans, ordered timeline, pagination) → Reproduce (recorded replay =
pure reconstruction, zero side effects; live = approved simulation, tools
mocked unless allowlisted; SDK GuardedTools for real local handlers) →
Evaluate (11 deterministic evaluators + optional LLM judge with provenance,
versioned datasets with import/export, human review) → Compare
(sequence/tool/argument/output/latency/cost diff) → Gate (fail-closed quality
gates + CLI exit codes). Web UI (Next.js, 9 routes incl. human-review actions
and project deletion) wired to the real API. Retention run, audit log,
logical backup/restore, health/readiness, structured logging.

## 2. Architecture
Modular monolith: FastAPI + SQLAlchemy 2.x + Alembic; SDK `loop-sdk`; CLI
`loop`. Ordering by per-execution `sequence_no` unique constraint. Idempotency:
`client_event_id` unique per project. Large payloads (>64 KiB default,
`LOOP_OFFLOAD_THRESHOLD_BYTES`) offloaded to content-addressed local storage
(`LOOP_STORAGE_DIR`) or S3 when `LOOP_S3_BUCKET`+boto3 configured; DB stores
references, reads resolve transparently. See ARCHITECTURE.md, DECISIONS/.

## 3. Supported integrations
- OpenAICompatibleProvider: OpenAI-compatible `/chat/completions` (text +
  tool_calls), contract-tested against stub transports. No live provider
  credentials existed here, so no real-network call is claimed.
- LLM judge evaluator (`llm_judge`): OpenAI-compatible judge endpoint with
  recorded provider/model/prompt-version/config-hash; errors, malformed
  responses and low confidence (< `confidence_threshold`, default 0.7) are
  indeterminate (`passed=null`, `requires_human_review=true`) — never a pass.
- FakeProvider for deterministic CI. Manual instrumentation for any framework.

## 4. SDK reliability behavior
Bounded queue (1000), drop-oldest (best_effort) / raise (strict), background
flush + synchronous flush(), exponential backoff+jitter retries, idempotent
event IDs, app exceptions never swallowed. Durable only after server
`acknowledged_persistence=true`.

## 5. Replay semantics
Recorded: reconstruction from stored events, `side_effects: "none"`, no I/O.
Live (server): approved simulation with recorded outputs + allowlist/mocking,
`external_calls_made: 0`. Real agent code runs SDK-side via GuardedTools.
The server never executes recorded tool calls.

## 6. Evaluation methodology
Deterministic evaluators: exact_match, normalized_text, json_schema,
required_fields, numeric_range, required_tool, forbidden_tool, tool_sequence,
state_transition, length_check, contains_evidence, rule. Indeterminate is
never counted as a pass; metrics report denominators, sample sizes, error
rate, latency, and cost (pricing-table estimates flagged; unknown = null).
Judge results are advisory, excluded from pass unless determined, and routed
to human review when uncertain (`POST .../results/{id}/review`).

## 7. Security results
Hashed API keys (shown once, revocable/expirable), project-scoped roles,
fail-closed redaction → quarantine, streaming body cap (413 verified),
batch/event caps, DB-backed shared rate limiting (`LOOP_RATE_LIMIT_BACKEND=db`),
CORS allowlist, bootstrap gating, audit log. Adversarial tests: cross-project
403, viewer-cannot-ingest, revoked-key 401, secrets absent from stored events,
live-replay-without-approval 403, oversized-body 413. Encryption at rest is
delegated to the DB/volume layer (documented). Frontend keeps the operator
key in browser localStorage (documented tradeoff).

## 8. Test commands and results
- `python -m pytest backend/tests sdk/tests -q` → **100 passed** (SQLite;
  incl. storage-security, SSRF, OIDC-multi-instance, spool/kill suites).
- `python scripts/run_postgres_tests.py` → **100 passed** on real PostgreSQL
  16.2 (pgserver cluster, no Docker).
- Dependency audits: frontend (Next 16.5.1/React 19.3.1) 0 vulnerabilities,
  sdk-ts 0, pip-audit clean on backend requirements.
- Browser E2E now 16 checks incl. accessibility (labels/buttons/lang).
- `python scripts/production_check.py` → **0 FAIL** against the live local
  production-style `.env` (generated secret, registration posture explicit).
- Real-data seeding (`scripts/seed_real_data.py`): 4 fresh live
  muse-ember-1.1-free executions recorded on the dashboard; dataset/eval/
  judge/replay/compare/gates exercised on real outputs (honest partial
  scores — no fabrication).
- Go-live drill (2026-12-12): live stack migrated SQLite→PostgreSQL 16
  (11 executions/89 events moved losslessly via logical backup);
  load test 200 concurrent executions 24.2/s local, dedupe storm exact,
  0 errors; backup/restore drill exact (213 executions, 1,393 events);
  owner key rotated (old key 401). Release tagged `v1.0.0`.
- `npm test` in `sdk-ts/` → **11 passed** (node:test, TypeScript SDK parity:
  stable IDs, strict retention, drop counters).
- Live verification after final restart: register 201 / wrong-password 401 /
  login 200, webhook configure+test, security headers present, all 8 frontend
  routes 200, real-provider E2E re-run exit 0.
- `npm run build` (frontend) → success, 11 routes.
- Alembic `upgrade head` verified on fresh DB.
- Backup/restore: logical dump → restore into fresh DB → verified via real
  API (test_backup_restore_roundtrip, both databases' code path).
- E2E (real HTTP + real SDK): record → dataset → evaluate → recorded replay →
  regression → gate fails → fix → gate passes; CLI exit codes 0/1 verified.

## 9. E2E evidence
`backend/tests/test_e2e_scenario.py` + live service smoke (uvicorn + Next.js
serving, SDK recording through HTTP, CLI doctor/gate).

## 10. Performance measurements (measured, conditions stated)
Ingestion smoke: 25 executions in 1.35 s ≈ 54 ms/execution via local
TestClient on SQLite. Re-measure on your Postgres with
`pytest backend/tests/test_perf_smoke.py -s`. No production throughput claim.

## 11. Deployment verification (no Docker)
`pip install -r backend/requirements.txt && pip install -e sdk`, Alembic
upgrade, `uvicorn app.main:app --app-dir backend --port 8000`,
`npm run build && npm start` in frontend/. Both services verified running
over HTTP in this environment. Docker Compose provided for container deploys.

## 12. Known limitations
- S3 offload requires boto3 + bucket (fails loudly otherwise); local FS
  offload is the verified default.
- Server "live" replay is a simulation; real agent execution is SDK-side.
- Judge requires a reachable OpenAI-compatible endpoint you configure;
  unverified against a live commercial endpoint in this environment.
- Frontend operator key in localStorage (self-hosted ops tradeoff).
- Dev Python is 3.10; production Docker image pins 3.12.

## 13. Unresolved risks
Pricing-table drift (costs flagged estimated); pattern-based redaction
(`metadata_only` policy available); judge nondeterminism is surfaced, never
hidden — route indeterminate results to human review in your workflow.

## Acceptance criteria classification
| Criterion | Class |
|---|---|
| Clean install + migrations (SQLite + PostgreSQL) | VERIFIED |
| SDK functional; nested traces in order | VERIFIED |
| Deterministic evaluators | VERIFIED |
| LLM judge with provenance, fail-to-indeterminate | VERIFIED (contract tests + live pass vs muse-ember-1.1-free, score 0.9/confidence 0.75 — see REAL_PROVIDER_E2E.md) |
| Versioned datasets incl. import/export roundtrip | VERIFIED |
| Recorded replay without side effects | VERIFIED |
| Live rerun safety controls | VERIFIED |
| Comparison divergence | VERIFIED |
| CI gates correct exit codes | VERIFIED |
| Tenant isolation + secret handling + body limits | VERIFIED |
| Retention + project deletion cascade | VERIFIED |
| Human review of evaluation results | VERIFIED |
| Backup/restore (logical, both DB engines) | VERIFIED |
| Accounts: register/login (PBKDF2, rate-limited), dashboard sign-in UI | VERIFIED |
| Signed webhooks on gate completion (HMAC, Slack-compatible) | VERIFIED |
| Anthropic Messages adapter (contract-tested) + OpenAI chat/responses styles | VERIFIED (live completion verified via OpenCode Go gateway) |
| TypeScript SDK (sdk-ts: queue/retry/strict semantics + fs spool, node:test 11/11) | VERIFIED |
| Security headers middleware | VERIFIED |
| Scheduled evaluations (run-due) + UI management | VERIFIED |
| Monthly execution quotas enforced at ingestion | VERIFIED |
| Multi-project login keys + organization project list/switcher | VERIFIED |
| OIDC SSO authorize/callback (stub-IdP contract tests; live IdP = your config) | VERIFIED (contract) |
| evaluation.completed signed webhooks | VERIFIED |
| Promote execution → dataset test case (API + UI button) | VERIFIED |
| Prometheus `/metrics` (counts only) | VERIFIED |
| Real-browser dashboard E2E (Playwright click-through) | VERIFIED — caught & fixed a real CORS bug |
| Visual dataset editor, audit viewer, execution search, password reset | VERIFIED (tests + browser E2E 16/16) |
| SSRF pinned-IP transport + DNS-rebinding/multi-instance OIDC + TS spool | VERIFIED (adversarial suites; see FINAL_CLOSURE_AUDIT + FINAL_RELEASE_REPORT v1.6.0 closure) |
| Payload offload (local FS) transparency | VERIFIED (S3 backend implemented, untested without bucket/boto3) |
| CLI + Web UI vs real backend; services running | VERIFIED |
| PostgreSQL test run | VERIFIED (pgserver PostgreSQL 16.2, no Docker) |
| Docker deployment executed | NOT VERIFIED (not required; no-Docker verification completed instead) |
| Real provider network calls | VERIFIED — live E2E 2026-12-12 with muse-ember-1.1-free via OpenCode Go gateway (zen/go/v1 + x-opencode-session): real completion + tool call recorded via SDK (10 events), deterministic eval 1.0, recorded replay, gate passed, LLM judge pass (score 0.9, confidence 0.75). Evidence: REAL_PROVIDER_E2E.md |
