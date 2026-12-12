# TESTING

Run: `pytest backend/tests sdk/tests -q` (SQLite-backed, deterministic,
no network, no API keys). Postgres: set LOOP_TEST_POSTGRES_URL.

Coverage of spec §15: unit (evaluators, redaction, ordering, comparison,
gates), API integration (ingestion idempotency, tenant isolation, authz,
retention), SDK (queue bounds, retry, shutdown flush, strict/best-effort),
E2E scenario (record → dataset → evaluate → recorded replay → introduce
regression → gate fails → fix → gate passes), failure/security (duplicates,
oversized payloads, cross-tenant, dangerous replay), perf smoke
(ingestion throughput measured and printed, conditions documented — no
invented claims). Property-based invariants via hypothesis if installed,
else deterministic seeded cases (see tests).
