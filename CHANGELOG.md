# Changelog

## Unreleased — review fixes

- **Judge/deterministic separation**: `deterministic_pass_rate` now counts
  only deterministic evaluators; judge results are reported separately as
  `judge_pass_rate`. A judge pass can no longer compensate for a
  deterministic failure in the same run (regression-tested).
- **Sessions cannot fork**: `POST /v1/auth/session` rejects `ls_` session
  tokens — only a long-lived `lp_` key mints a session, so revoking a
  session revokes everything it could have spawned.
- **Browser keys**: per-project long-lived keys are held only in
  `sessionStorage` (tab-scoped) for project switching — never
  `localStorage`; legacy persisted copies are purged on load.
- **CI browser E2E**: `scripts/e2e_browser.py` seeds its own known
  synthetic execution (`e2e-order-status`) and no longer depends on
  live-server data.
- Docs unified at **100 tests**; `/metrics` auth, TS Node-vs-browser spool
  contract, and live-provider status corrected in README/PROJECT_PLAN/
  RESULTS/REMAINING_RISKS/ARCHITECTURE.

## v1.7.0 — 2026-12-13 (commercial closure)

- **Dashboard sessions**: short-lived session tokens exchanged from API
  keys (browser no longer persists the long-lived key; SDKs unchanged).
- **Authenticated `/metrics`** (API key/session or `LOOP_METRICS_TOKEN`).
- **Demo workspace**: reproducible synthetic seed/reset command, read-only
  viewer access, DEMO badge in the UI, browser-verified visitor path.
- **Secret scanning** in CI-ready script form (working tree + git history).
- Final provider workflow re-verified live (OpenCode Go gateway);
  Loop keys rotated. See `FINAL_COMMERCIAL_READINESS.md`.

## v1.6.1 — 2026-12-13

- DNS resolution bounded by a fixed worker pool (8) + pending cap (16)
  with fail-fast rejection — no unbounded resolver threads.
- Socket timeout refreshed with the *remaining* deadline before TLS and
  write stages; manual buffered reader checks the deadline per recv
  (slowloris/trickle tests over real sockets).
- Release-report contradictions cleaned (OIDC state, TS spool, DNS
  residuals now state one current truth; older sections marked superseded).

## v1.6.0 — 2026-12-13 (final security closure)

- **SSRF/DNS-rebinding closed at the connection boundary**: pinned-IP
  transport with TLS hostname verification, per-hop redirect revalidation,
  strict destination policy (mixed answers denied), bounded responses and
  a total monotonic deadline.
- **OIDC state in PostgreSQL**: one-time, PKCE-bound, nonce-checked,
  atomic consumption — multi-instance safe, fail-closed on store outage.
- **TypeScript SDK persistent spool** with crash recovery (process-kill
  tested); Python/TS delivery contracts now at parity.
- **Version unity**: single source of truth (`backend/app/version.py`),
  all packages aligned, `scripts/check_versions.py` gate in CI.
- Backup completeness (schedules/reset/OIDC tables), cross-tenant test
  sweep, MIT LICENSE. See `FINAL_RELEASE_REPORT.md`.

## v1.5.0 — 2026-12-13 (final security closure)

- **SSRF/DNS-rebinding closed at the connection boundary**: pinned-IP
  transport with TLS hostname verification, per-hop redirect revalidation,
  strict destination policy (mixed answers denied).
- **OIDC state in PostgreSQL**: one-time, PKCE-bound, nonce-checked,
  atomic consumption — multi-instance safe, fail-closed on store outage.
- **TypeScript SDK persistent spool** with crash recovery (process-kill
  tested); Python/TS delivery contracts now at parity.
- **Version unity**: single source of truth (`backend/app/version.py`),
  all packages at 1.5.0, `scripts/check_versions.py` gate in CI.
- Backup completeness (schedules/reset/OIDC tables), cross-tenant test
  sweep, MIT LICENSE. See `FINAL_RELEASE_REPORT.md`.

## v1.4.0 — 2026-12-12 (security hardening release)

- **Storage security rewrite**: versioned, per-project-namespaced payload
  references; reserved-field quarantine at ingestion; traversal/symlink/
  integrity protections; retention & project deletion now clean blobs;
  orphan sweep tooling. (Audit: `FINAL_AUDIT.md` F1–F3, F10.)
- **SDK delivery guarantees**: stable batch IDs as idempotency keys,
  retain-until-acknowledged queues in both SDKs, crash-safe persistent
  spool for Python strict mode (hard-kill recovery tested), honest drop
  counters for best-effort. See `FINAL_RELEASE_REPORT.md`.
- Judge-only evaluations can never pass gates; cross-project dataset
  versions rejected; SSRF guards on webhooks/judge; replay corruption
  warnings. MIT LICENSE added.

## v1.3.0 — 2026-12-12

- **Next.js 16.5 + React 19 upgrade** — dependency audits now clean
  (frontend 0 vulnerabilities, sdk-ts 0, pip-audit clean). Fixed the
  Next 15+ async `params` change on the trace page.
- **Enterprise CI** (`.github/workflows/ci.yml`): backend tests, frontend
  build + `npm audit --audit-level=high`, Docker image builds for backend
  and frontend, and a full browser-E2E job against PostgreSQL.
- **Dependabot** weekly updates (pip/npm/Docker/Actions).
- **Register endpoint rate-limited** (10/min per email, DB-backed).
- **Accessibility checks** in browser E2E: every form control labelled,
  every button named, `lang` declared.
- Production check extended (CI/Dependabot/launchers/artifacts): 0 FAIL.

## v1.2.0 — 2026-12-12

- **Visual dataset editor** in the dashboard: add test cases with plain
  fields (name, expected output, required tool) — no API/JSON needed.
  Each save creates a new immutable dataset version.
- **Execution search** by ID/agent/model from the Executions page.
- **Audit activity** view in Settings (owner/admin).
- **Forgot/reset password flow** (PBKDF2 accounts, single-use hashed
  tokens, SMTP delivery when configured, dev-expose mode for local use).
- Browser E2E extended to 13 checks incl. editor + audit (all passing).

## v1.1.2 — 2026-12-12

- Connect button now gives explicit feedback (“Connected — N executions…”)
  instead of failing silently; covered by browser E2E.
- Browser E2E extended to 11 checks (fresh-browser Connect flow,
  Datasets/Evaluations/Gates pages).
- Live dashboard cleaned of load-test rows (202 removed after backup;
  11 real executions remain).

## v1.1.1 — 2026-12-12

- Replay results render as a compact summary (raw JSON behind a toggle)
  instead of a full-page dump.
- Extended Playwright browser E2E: Datasets/Evaluations/Gates pages
  click-through (10/10 checks); caught & fixed a CORS origin bug.
- One-command launchers `start.ps1` / `start.sh` (PostgreSQL keeper +
  backend + dashboard + browser open) for non-technical users.

## v1.1.0 — 2026-12-12

- **Promote to dataset**: one-click promotion of any recorded execution into
  a versioned dataset test case (API + trace-page button), with expected
  output/required-tool inferred from the recording.
- **Prometheus `/metrics`** endpoint (aggregate counts only).
- **Browser E2E**: Playwright click-through of the real dashboard
  (`scripts/e2e_browser.py`) — connect → list → trace → promote → replay,
  screenshot proof in `dashboard-proof.png`. This caught and fixed a real
  CORS bug (127.0.0.1 origin) during development.
- **Non-technical onboarding**: plain-language “How Loop works” guide on the
  Overview page; one-click connect links (`?loop_key&loop_project`).
- Go-live drill completed: live PostgreSQL stack, load test, backup/restore
  drill, owner-key rotation (see RESULTS.md).

## v1.0.0 — 2026-12-12

First production release. Verified end-to-end locally on SQLite and
PostgreSQL 16 (no Docker required for the verified paths).

### Platform
- Record → Inspect → Reproduce → Evaluate → Compare → Gate workflow for
  AI-agent executions (provider- and framework-neutral core).
- FastAPI backend (SQLAlchemy 2, Alembic), PostgreSQL or SQLite, idempotent
  batched ingestion with quarantine, sequence-ordered events, nested spans.
- Deterministic evaluators (12) + optional LLM judge with provenance and
  human review; versioned datasets (import/export); recorded replay with
  zero side effects; allowlisted/mocked live reruns; execution comparison;
  fail-closed CI quality gates with correct exit codes.
- Scheduled evaluations, monthly quotas, signed webhooks, retention,
  project deletion cascade, logical backup/restore, audit log.

### Security
- Hashed revocable API keys, PBKDF2 accounts + login, OIDC SSO endpoints,
  project-scoped RBAC, fail-closed redaction, DB-backed rate limiting,
  streaming body caps, security headers, HMAC-signed webhooks.

### SDKs & providers
- Python SDK (bounded queue, strict/best-effort delivery, GuardedTools).
- TypeScript SDK (`sdk-ts/`) with identical delivery semantics.
- Provider adapters: OpenAI-compatible (chat + Responses styles),
  Anthropic Messages — verified live against OpenCode Go
  (`muse-ember-1.1-free`: completion + tool call + judge). See
  `REAL_PROVIDER_E2E.md`.

### Web console
- Monochrome enterprise dashboard: overview, executions/traces, datasets,
  evaluations (+ schedules, judge, human review), replays, gates, settings
  (keys, quotas, webhooks), system health. One-click connect links.

### Verification (this release)
- 46 backend/SDK tests on SQLite and PostgreSQL; TS SDK 5 tests.
- Load test on live PostgreSQL: 200 concurrent executions, 500-event trace,
  dedupe storm exact, 60 concurrent reads — 0 errors.
- Backup/restore drill on live data: exact row-count match.
- `scripts/production_check.py`: 0 FAIL.
