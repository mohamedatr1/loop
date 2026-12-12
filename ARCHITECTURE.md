# ARCHITECTURE

Modular monolith (single FastAPI process) — no microservices, Kafka, Redis.

```
SDK (loop_sdk) ──HTTPS batch──▶ Ingestion API ──▶ PostgreSQL/SQLite
                                      │                │
CLI ──────────────────────────────────┤   Models: org/user/project/env/agent/
Frontend (Next.js) ───────────────────┘   execution/span/event/dataset/eval/
                                          replay/comparison/gate/audit
Replay engine: recorded = pure reconstruction from stored events (no I/O).
Live = allowlisted, budget-capped simulation; tools mocked unless explicitly
allowlisted server-side. No outbound calls are made by replay itself.
Evaluators: pure functions (input, config) -> result w/ provenance. No LLM
judge in the deterministic core; optional judge hook records provenance and
never auto-passes on uncertainty (see evaluators.py).
Storage: payloads in JSON columns initially; StorageBackend abstraction
(local FS / S3-compatible) reserved for large payload offload (DECISIONS/0002).
Ordering: per-execution monotonic sequence_no (unique constraint), not
wall-clock alone. Idempotency: client_event_id unique per project + batch
idempotency key.
```

Module map: backend/app/{main,models,schemas,security,redaction,
evaluators,replay,compare,gates,cli,routers}.py; sdk/loop_sdk/{client,
providers}.py; frontend/app/*.

Versioning: API under /v1; event schema_version field required; unknown
versions quarantined with explicit errors, never silently coerced.
