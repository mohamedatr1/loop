# FINAL_COMMERCIAL_READINESS — Loop v1.7.0

Date: 2026-12-13 · Supersedes readiness statements in earlier reports where they conflict.

## Verdict

**Ready for controlled production deployment and real team use as a
self-hosted AI-agent reliability platform.** Not claimed: universal
commercial readiness, zero vulnerabilities, or managed-SaaS operations —
those require your infrastructure, credentials, and ongoing operations
(RESIDUAL risks in `REMAINING_RISKS.md`).

## Verified with real evidence (this release)

| Area | Evidence |
|---|---|
| Security closure | SSRF pinned-IP transport + bounded responses + total deadlines (real-socket adversarial suites); storage traversal suite; secret scan clean (working tree + full git history); metrics authenticated; session-token browser auth shipped |
| SDK durability | Python strict spool + TS fs spool, both process-kill recovery tested; stable batch IDs; server dedupe on response loss |
| Real provider | Live muse-ember-1.1-free workflow (completion + tool call + recording + eval + compare + gates + judge leg executed) — `REAL_PROVIDER_E2E.md`, `scripts/final_provider_workflow.py` |
| Demo environment | `demo-workspace` project seeded via real SDK/API with synthetic data, viewer read-only access proven in browser |
| Browser E2E | 16/16 main + demo click-throughs (connect feedback, traces, promote, replay, editor, audit, a11y) |
| Test suites | Python 100 on SQLite + PostgreSQL 16.2 (see RESULTS.md for exact run), TS 11 (incl. spool kill), production check 0 FAIL, audits clean |
| Backup | DB logical backup + blob-dir consistency verified; restore drill exact |

## Integration truth table (never overstated)

| Integration | Status |
|---|---|
| OpenCode Go gateway (zen/go, muse-ember-1.1-free) | **VERIFIED live** (completion, tools, judge) |
| OpenAI direct API | NOT VERIFIED (no key provided; adapter contract-tested) |
| Anthropic direct API | NOT VERIFIED (contract-tested only) |
| S3-compatible storage | NOT VERIFIED (no bucket provided; local FS verified, S3 code validated) |
| SMTP password-reset delivery | NOT VERIFIED (no SMTP server provided; dev-expose mode verified locally) |
| External OIDC IdP | NOT VERIFIED (cross-instance DB-state contract tested with stub IdP) |
| Docker image build | NOT VERIFIED locally (no Docker here); GitHub Actions job added — first run builds on your runner |

## Credential actions completed / pending

- Loop API keys: **rotated** (new owner key minted, previous revoked → 401 verified); demo viewer key is read-only by design.
- OpenCode Go provider key: rotation must be done by the workspace owner in
  the OpenCode console (no console access from here). The key exists only in
  the gitignored local `.env.provider`; secret scan confirms it was never
  committed (working tree + history clean). Rotate it, update
  `.env.provider`, rerun `scripts/final_provider_workflow.py`.

## Go-live checklist (operator)

1. Managed PostgreSQL (or Compose `db`), generated secrets in `.env`
   (`.env.production.example`), `LOOP_ENV=production`.
2. TLS via `deploy/Caddyfile.example` or `deploy/nginx.conf.example`; restrict `/metrics`.
3. Run `scripts/production_check.py` (must be 0 FAIL) and `scripts/check_versions.py`.
4. Schedule backups (`scripts/backup.sh`/`backup.ps1` + payload dir) and test one restore.
5. Configure SMTP for password-reset mail (or keep dev-expose off in prod).
6. Mint per-user/per-service keys; revoke the demo keys if demo project is removed.
