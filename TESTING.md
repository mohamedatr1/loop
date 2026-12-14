# TESTING

Run: `pytest backend/tests sdk/tests -q` (SQLite-backed, deterministic,
no network, no API keys) — **100 passed**. PostgreSQL: `python
scripts/run_postgres_tests.py` (pgserver, no Docker) — **100 passed**.
TypeScript SDK: `npm test` in `sdk-ts/` — **11 passed**. Browser:
`python scripts/e2e_browser.py` — **16/16** incl. accessibility checks.
Hardening suites: `test_storage_security.py` (traversal/forgery/symlink/
orphans), `test_hardening.py` (gates/SSRF/idempotency/replay integrity),
`test_ssrf.py` (connection-boundary adversarial), `test_oidc_multi.py`
(cross-instance state, PKCE, fail-closed), SDK spool crash-kill +
corruption tests (Python and TypeScript). See FINAL_RELEASE_REPORT.md.

Coverage of spec §15: unit (evaluators, redaction, ordering, comparison,
gates), API integration (ingestion idempotency, tenant isolation, authz,
retention), SDK (queue bounds, retry, shutdown flush, strict/best-effort),
E2E scenario (record → dataset → evaluate → recorded replay → introduce
regression → gate fails → fix → gate passes), failure/security (duplicates,
oversized payloads, cross-tenant, dangerous replay), perf smoke
(ingestion throughput measured and printed, conditions documented — no
invented claims). Property-based invariants via hypothesis if installed,
else deterministic seeded cases (see tests).
