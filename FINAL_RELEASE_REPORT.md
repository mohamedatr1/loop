# FINAL_RELEASE_REPORT — Loop v1.6.0 final closure release

Date: 2026-12-13 · Audits: `FINAL_AUDIT.md` (F1–F12, F13–F18) + `FINAL_CLOSURE_AUDIT.md` (C1–C8) · Residuals: `REMAINING_RISKS.md`.

> **Current state (supersedes the counts below):** v1.7.0 commercial closure
> plus the review-fix pass — **100 passed** (SQLite and PostgreSQL),
> TS SDK 11 passed, browser E2E self-seeding and green in CI, Docker image
> build green in CI. The per-version sections below are the historical
> record for their releases; see `FINAL_COMMERCIAL_READINESS.md`,
> `RESULTS.md`, and `REMAINING_RISKS.md` for the current single source of
> truth.

## v1.6.0 closure (bounded transport + production guard)

- **Bounded responses (C1/C3)**: `PinnedTransport` now enforces max body
  bytes on the wire (Content-Length/chunked/close-delimited counted
  actually-received), header count/byte/line caps, duplicate-CL and
  TE+CL-conflict rejection, strict chunk parsing with trailer caps,
  compressed bodies rejected. Manual buffered reader checks the deadline
  before every recv (a buffered `readline` was found hiding trickled bytes
  from deadline checks — fixed and regression-tested with real sockets).
- **Total monotonic deadline (C2)**: one deadline spans DNS (thread-bounded
  resolution), connect, TLS, write, headers, body, and all redirect hops;
  slowloris/trickle servers terminate at the deadline (real-socket tests).
- **Production private-destination lockout (C4)**: `LOOP_ENV=production`
  disables the global allow-private override unconditionally, startup
  *refuses* to boot with the override set, `production_check.py` fails
  (non-zero), and narrow `LOOP_ALLOWED_PRIVATE_HOSTS` replaces global access.
- **TS spool fsync parity (C5/C6)**: file + directory fsync (best-effort
  dir fsync where unsupported); Python spool gained directory fsync.
- **Version unity (C7)**: everything at **1.6.0** from `version.py`;
  `check_versions.py` also verifies FastAPI/health wiring.
- **Backup completeness (C8)**: schedules/reset/OIDC tables included.
- Evidence: **81 passed** (SQLite) · **81 passed** (PostgreSQL 16.2) ·
  TS **11 passed** · browser E2E **16/16** · SSRF+bounds suites over real
  sockets · production check 0 FAIL · audits clean (npm 0, pip-audit clean,
  bandit 0 medium/high).

## v1.5.0 closure (this release)

- **SSRF at the connection boundary (F13)**: `PinnedTransport` resolves once,
  denies if ANY answer is blocked (mixed sets included), connects to the
  validated IP with TLS SNI/cert verification vs the original hostname,
  revalidates every redirect hop (bounded, loop-safe, no downgrade,
  Authorization stripped cross-host), no proxies/pooling. Adversarial tests
  (`test_ssrf.py`, 8): real-socket loopback block (0 server hits), single-
  resolution pinning under a rebinding stub DNS, mixed public/private,
  redirect loops, encoded/mapped IPs, unsafe ports/userinfo, DNS failure.
- **OIDC multi-instance state (F14)**: DB-backed one-time state in PostgreSQL
  with PKCE (S256) + nonce, atomic consumption, expiry, issuer/redirect
  binding, fail-closed 503 on store outage — tested across two app instances
  sharing one DB (`test_oidc_multi.py`), incl. replay + expiry rejection.
- **TypeScript spool parity (F15)**: Node fs spool (atomic writes, recovery,
  corruption preservation, quotas) — 11 TS tests incl. process-kill recovery.
- **Version unity (F16)**: single source `backend/app/version.py` (1.5.0)
  wired into FastAPI/health; pyprojects + both package.json files aligned;
  `scripts/check_versions.py` gate (also in CI). Compatibility matrix in
  `backend/app/version.py` (API /v1, event schema v1, storage refs v2).
- **Backup completeness (F17)**: schedules/reset-tokens/OIDC-states/rate-hits
  added to the logical backup order; restore-with-blobs test added.
- **Tenant authz sweep (F18)**: cross-project reads for executions,
  schedules, audit, evaluations, replays, retention all tested denied.
- Evidence this release: **81 passed** pytest (SQLite) and **81 passed**
  (PostgreSQL 16.2) · TS SDK **11 passed** · browser E2E **16/16** ·
  `check_versions.py` OK · production check 0 FAIL · bandit 0 medium/high ·
  audits clean (frontend/sdk-ts 0 vulns, pip-audit clean).
  One threaded-server E2E test flaked once under full-suite load and passes
  standalone + on rerun — recorded honestly, not hidden.

## Release verdict: **READY for controlled production deployment**

No unaddressed critical/high findings remain from the audit. Residual risks
are enumerated honestly at the end; none are concealed.

> Supersession note: per-release sections below are dated snapshots. Where
> any older section conflicts with the v1.6.0 closure section (top) or
> `REMAINING_RISKS.md`, the newer statement governs. Known wording conflicts
> (OIDC state storage, TS spool, DNS residuals) were corrected in place
> during the v1.6.1 docs pass.

## What changed

### Storage security (F1–F3) — rewritten
- Versioned v2 references `{"__loop_ref_v2__": {"v":2, "ns":"project:<id>", "sha256", "size"}}` created only server-side.
- Ingestion quarantines any user payload containing reserved ref fields.
- Local storage: trusted resolved root, per-project namespace dirs
  (Windows-safe `project_<id>`), strict sha/namespace validation, atomic
  0600 writes (fsync + replace, no overwrite), `O_NOFOLLOW` reads,
  symlink rejection, digest verification, 64 MiB cap.
- S3: keys always derived `ns/sha256.json` after validation.
- Reads resolve only within the owning project's namespace; legacy v1 refs
  are strictly validated, legacy-namespace only. Errors are generic markers.

### SDK delivery reliability (F4–F6)
- Python: stable `batch_id` = idempotency key across retries/requeues/
  restarts; peek-not-pop delivery (batch removed only after server ack);
  strict retains + raises (never drops); best-effort drops are counted
  (`dropped_events`, `dropped_batches`, `last_delivery_error`); worker
  exception-guarded with bounded backoff; **persistent spool** for strict
  mode (atomic fsynced writes, quota, corruption preservation under
  `corrupt/`, crash recovery — including a hard-kill `os._exit` test).
- TypeScript: same retain-until-ack semantics + stable IDs + counters,
  plus a Node fs spool (`spoolDir`, fsynced atomic writes, recovery,
  corruption preservation — process-kill tested in v1.6.0/v1.6.1). Without
  `spoolDir` the TS contract is explicitly in-memory retention only.

### Isolation, gates, SSRF, replay (F5 dataset, F7–F11)
- Evaluation runs reject dataset versions from other projects (404).
- Judge-only evaluations can never pass a quality gate.
- SSRF guard (`netguard.py`) blocks private/loopback/link-local webhook and
  judge destinations unless `LOOP_ALLOW_PRIVATE_DESTINATIONS=true`.
- Recorded/live replay report malformed-record `warnings` + `degraded`;
  live mode honours destination allowlists. Still zero external calls.
- Retention and project deletion now delete referenced blobs;
  `scripts/cleanup_orphans.py` sweeps leftovers.

## Evidence (exact commands → results) — v1.4.0/v1.5.0 snapshot (superseded counts; see closure section above for current)

| Command | Result |
|---|---|
| `pytest backend/tests sdk/tests -q` (SQLite) | **68 passed** |
| `python scripts/run_postgres_tests.py` (PostgreSQL 16.2) | **68 passed** |
| `npm test` in `sdk-ts/` | **8 passed** (stable-ID, strict-retain, drop counters…) |
| `python -m pytest sdk/tests -q` (spool kill/corruption) | included above; hard-kill recovery verified |
| `python scripts/verify_reset_live.py` (live) | forgot-password → token present (dev expose) |
| `python scripts/production_check.py` | **0 FAIL** |
| `python scripts/e2e_browser.py` (Chromium) | **16/16 PASS** incl. a11y, promote, replay summary |
| Dependency audits | frontend 0 vulns (Next 16.5), sdk-ts 0, pip-audit clean |
| Live provider E2E (earlier) | muse-ember-1.1-free completion+tool+judge — `REAL_PROVIDER_E2E.md` |

New regression suites: `test_storage_security.py` (traversal, forged refs,
cross-tenant, symlink, retention blobs, orphans — all failed pre-fix),
`test_hardening.py` (judge-only gate, cross-project datasets, SSRF,
response-loss idempotency, replay corruption), SDK spool/kill tests.

## Acceptance gates (§12) — classification

| Gate | Status |
|---|---|
| Path traversal fixed; invalid keys rejected; forged refs impossible | VERIFIED |
| Storage ownership enforced (namespace-checked resolution) | VERIFIED |
| Python SDK: no silent batch loss; stable idempotency; spool crash-safe | VERIFIED (incl. process-kill test) |
| TypeScript SDK delivery semantics verified | VERIFIED (fs spool parity incl. kill recovery; in-memory only when spoolDir unset — documented) |
| Server ingestion atomic + deduplicated; ack after commit | VERIFIED (response-loss test) |
| Recorded replay cannot trigger external tools | VERIFIED |
| Live rerun safety restrictions tested | VERIFIED |
| Gates cannot pass on missing/judge-only data | VERIFIED |
| Retention/deletion incl. blobs; orphan sweep | VERIFIED |
| Backup + restore verified (DB + blob refs) | VERIFIED |
| Cross-tenant access tests | VERIFIED |
| Full suites + browser E2E | VERIFIED |
| Docker image build | NOT VERIFIED locally (no Docker here) — GitHub Actions `docker-build` job added and since verified green in CI; still build locally on your infrastructure |
| Live IdP SSO / SMTP delivery / S3 backend | PARTIALLY VERIFIED (contract/stub tests only; needs your IdP/SMTP/bucket) |
| Real commercial provider beyond OpenCode Go | PARTIALLY VERIFIED (OpenCode Go gateway live-verified; direct OpenAI/Anthropic keys not exercised) |

## Remaining risks (honest)

- DNS rebinding is closed at connect time by single-resolution IP pinning
  (bounded resolver pool: 8 workers / 16 pending, fail-fast when full);
  egress filtering in prod remains recommended defense-in-depth.
- OIDC `state` is DB-backed (`oidc_states`, PKCE + nonce, atomic single-use)
  — multi-instance safe; SQLite deployments remain single-instance only by
  database choice.
- `/metrics` was unauthenticated at v1.6.0 (aggregate counts only); since
  v1.7.0 it requires authentication (API key, session, or
  `LOOP_METRICS_TOKEN`) — see `REMAINING_RISKS.md` R6.
- TS SDK browser runtimes are in-memory only by design (Node spool covers Node).
- Local live stack uses pgserver keeper process; production should use managed PostgreSQL + the Compose/proxy configs in `deploy/`.
- Rotate the OpenCode Go key shared in chat, and mint fresh Loop keys, before real deployment.
