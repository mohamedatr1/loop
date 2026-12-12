# LOOP — Final Engineering Report

Date: 2026-12-12. Environment: Windows, Python 3.10.11 (dev), Node 24.14.1.
Docker not installed in this environment; docker-compose.yml provided and the
same images build from backend/Dockerfile + frontend/Dockerfile. Production
image pins Python 3.12 / Node 20. Local dev + tests run on SQLite via
DATABASE_URL; models/migrations are Postgres-compatible (psycopg driver).

## 1. Implemented capabilities
Record (SDK ingestion, idempotent batches, quarantine) → Inspect (executions,
nested spans, ordered timeline, pagination) → Reproduce (recorded replay =
pure reconstruction, zero side effects; live = approved simulation, tools
mocked unless allowlisted; SDK GuardedTools for real local handlers) →
Evaluate (11 deterministic evaluators, versioned datasets, provenance +
input hash) → Compare (sequence/tool/argument/output/latency/cost diff) →
Gate (fail-closed quality gates + CLI exit codes). Web UI (Next.js, 9 routes)
wired to the real API, no mock entities. Retention run + audit log. Health/
readiness. Structured logging.

## 2. Architecture
Modular monolith: FastAPI + SQLAlchemy 2.x + Alembic; SDK `loop-sdk`
(unittest/contract tested); CLI `loop`. Ordering by per-execution
`sequence_no` unique constraint, never wall-clock alone. Idempotency:
`client_event_id` unique per project + deduplicated counts returned honestly.
See ARCHITECTURE.md + DECISIONS/0001, 0002.

## 3. Supported integrations
- OpenAICompatibleProvider: OpenAI-compatible `/chat/completions` (text +
  tool_calls), verified by contract test against a stub transport
  (sdk/tests/test_sdk.py::test_openai_compatible_contract). No live provider
  credentials existed in this environment, so no real-network provider call
  is claimed.
- FakeProvider: deterministic scripted provider for CI (proves the recording
  path only — explicitly not a provider verification).
- Manual instrumentation works with any framework via ExecutionCtx/SpanCtx.
No universal framework compatibility is claimed.

## 4. SDK reliability behavior
Bounded queue (default 1000 batches) with drop-oldest in best_effort and
raise-on-full in strict; background flush thread + synchronous flush();
retry with exponential backoff+jitter (default 3); idempotent
client_event_ids; app exceptions always propagate (never swallowed) and are
recorded as error events. Honest semantics: events are durable only after
server `acknowledged_persistence=true` (strict flush raises otherwise).

## 5. Replay semantics
Recorded: reconstructs steps/tool/model/error counts from stored events;
`side_effects: "none"`, no I/O. Live (server): controlled simulation using
recorded model outputs and the allowlist/mock policy; `external_calls_made: 0`;
requires `approved=true`. Real agent code in live reruns executes SDK-side
through GuardedTools (allowlist executes, recorded mocks replay, everything
else raises ToolBlocked). Server never executes recorded tool calls.

## 6. Evaluation methodology
Deterministic evaluators only in the gate path: exact_match, normalized_text,
json_schema, required_fields, numeric_range, required_tool, forbidden_tool,
tool_sequence, state_transition, length_check, contains_evidence, rule.
Indeterminate (passed=null) is never counted as a pass; pass rates report
denominators (passed/determined), sample counts, error/latency/cost context.
Cost computed only from pricing table (flagged `cost_estimated`) or
provider-supplied cost; unknown → null, shown as unknown. No LLM judge is
wired into gates (judge scores are not ground truth; a judge hook would need
provenance per spec §9D — not implemented, stated honestly).

## 7. Security results
Hashed API keys (SHA-256, shown once), revocable/expirable, project-scoped
roles (viewer/member/admin/owner), pre-persistence redaction (fail-closed →
quarantine), payload/batch limits, per-key rate limiting, CORS allowlist,
bootstrap-token gating, audit log. Adversarial tests: cross-project 403,
viewer-cannot-ingest, revoked-key 401, secret patterns absent from stored
events, live-replay-without-approval 403. Encryption at rest delegated to
DB/volume layer (documented, not faked). Frontend stores the operator key in
browser localStorage (documented tradeoff for a self-hosted ops tool).

## 8. Test commands and results
- `python -m pytest backend/tests sdk/tests -q` → **27 passed** (final run).
- `npm run build` (frontend) → success, 11 routes.
- Alembic: `alembic upgrade head` on fresh SQLite → `0001 (head)`, tables created.
- Live smoke (real uvicorn + SDK + HTTP): health/ready ok, bootstrap 201,
  SDK execution ingested and listed as finished with expected output.
- Coverage: unit (evaluators, gates, redaction), API integration (ingest
  dedupe/order/quarantine, tenant isolation, key lifecycle, dataset
  immutability, retention dry-run), SDK (flush, strict/best-effort, queue
  bounds, GuardedTools, provider contracts), E2E (record → dataset →
  evaluate → recorded replay → regression → gate fails → fix → gate passes;
  CLI exit codes 0/1 verified against a real HTTP server).

## 9. E2E evidence
test_e2e_scenario.py::test_full_scenario exercises the exact §15 scenario
over a real HTTP server with the real SDK. CLI gate test asserts exit 1 on a
failing/missing gate and 0 on doctor/projects.

## 10. Performance measurements (measured, conditions stated)
Ingestion smoke: 25 executions (3 events each, incl. model usage) in 1.35 s
≈ 54 ms/execution via local TestClient on SQLite (dev machine, Python 3.10).
No production throughput claim is made from this; re-measure on Postgres with
`pytest backend/tests/test_perf_smoke.py -s` in your environment.

## 11. Deployment verification
Clean-install path documented in README/OPERATIONS. Verified here: pip
install from requirements + editable SDK, Alembic upgrade, uvicorn boot,
bootstrap, SDK record, CLI doctor. Docker Compose supplied but NOT executed
in this environment (no Docker) — classified below.

## 12. Known limitations
- Payloads stored as JSON columns (size-capped); object-storage offload is a
  documented extension point, not implemented.
- Server "live" replay is a simulation; real agent execution is SDK-side by
  design (server cannot run user agent code safely).
- No LLM-as-judge evaluator wired into gates.
- Payload-size middleware checks Content-Length; chunked bodies rely on
  batch/event caps.
- Rate limiter is per-process in-memory (single-instance deployment).
- Postgres integration tests run when LOOP_TEST_POSTGRES_URL is set; this
  environment validated SQLite only.
- Python 3.10 dev environment; production image pins 3.12.

## 13. Unresolved risks
Provider pricing tables drift (costs flagged estimated); redaction is
pattern-based (capture_policy `redacted` default mitigates, `metadata_only`
available); single-process rate limiting/audit throughput under multi-instance
deployments needs a shared store — revisit when scaling is measured.

## Acceptance criteria classification
| Criterion | Class |
|---|---|
| Clean install + migrations run | VERIFIED |
| SDK installable/functional, records nested traces in order | VERIFIED |
| Deterministic evaluators | VERIFIED |
| Versioned datasets (immutable history) | VERIFIED |
| Recorded replay without side effects | VERIFIED |
| Live rerun safety controls | VERIFIED (simulation server-side; guarded SDK execution) |
| Comparison divergence detection | VERIFIED |
| CI gates correct exit codes | VERIFIED |
| Tenant isolation + secret handling tests | VERIFIED |
| Retention/deletion | VERIFIED (retention run + dry-run; project deletion via DB cascade documented) |
| CLI + Web UI against real backend | VERIFIED |
| Backup/restore | PARTIALLY VERIFIED (documented procedure + Alembic restore path verified; no live pg_dump in this env — no Docker/Postgres) |
| Docker deployment executed | BLOCKED (Docker unavailable in this environment; compose/Dockerfiles provided) |
| Real provider network calls | BLOCKED (no credentials; contract-tested via stub transport) |
| LLM judge evaluator | NOT VERIFIED (deliberately not wired; deterministic-only gates) |
| Postgres-backed test run in this env | NOT VERIFIED (SQLite verified; suite is DB-agnostic via DATABASE_URL) |
