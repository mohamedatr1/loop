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

Module map: backend/app/{main (API+schemas inline),models,security,
redaction,storage,netguard,evaluators,judge,replay,gates,backup,version,
cli}.py; sdk/loop_sdk/{client,providers}.py; sdk-ts/src/client.ts;
frontend/app/*.

Versioning: API under /v1; event schema_version field required; unknown
versions quarantined with explicit errors, never silently coerced.

## Delivery semantics (SDKs) — explicit contract

Three states per batch: **queued locally → sent (attempted) → acknowledged
as persisted**. Only server `acknowledged_persistence=true` (issued after
the ingestion transaction commits) removes a batch.

- **Stable batch identity**: `batch_id` minted at enqueue, reused as the
  ingestion `idempotency_key` on every attempt/requeue/recovery. Server
  deduplicates by `client_event_id`. Guarantee: at-least-once transport +
  server dedupe = effectively-once persisted events. Exactly-once is NOT claimed.
- **Python strict**: batches are retained until ack; with `spool_dir` they
  are persisted atomically (fsync, 0600, quota-bounded) and survive process
  death (verified by hard-kill test). Corrupt spool files are preserved
  under `corrupt/` and counted — never silently dropped. Queue-full and
  spool-full raise backpressure in strict mode; nothing is discarded.
- **Python best-effort**: exhausted batches are dropped only per policy,
  counted in `dropped_events`/`dropped_batches` with `last_delivery_error`.
- **TypeScript (Node)**: same retain-until-ack semantics, plus an
  equivalent fs spool (`spoolDir`, see below) — crash-safe like Python.
  **TypeScript (browser)**: in-memory retention only (no fs spool in
  browsers) — the narrower contract is documented in
  `sdk-ts/src/client.ts`.
- Worker loops never die on delivery exceptions; bounded backoff applies.
- TypeScript SDK mirrors this with an equivalent Node fs spool
  (`spoolDir`); without it, TS strict is in-memory retention only —
  the narrower contract is documented in `sdk-ts/src/client.ts`.

## Outbound network boundary

All server-initiated fetches (webhooks, judge) use `PinnedTransport`
(`backend/app/netguard.py`): single DNS resolution, all-answers policy
check, connect to the validated IP with TLS hostname verification against
the original name, per-hop redirect revalidation. OIDC authorization state
lives in PostgreSQL (`oidc_states`, PKCE + nonce, atomic single-use), so
callbacks work on any instance.
