# SECURITY

Controls implemented (see app/security.py, app/redaction.py):
- API keys: `lp_` + 256-bit random token; only SHA-256 hash persisted;
  shown once at creation; revocable; expiry supported.
- Auth: Bearer/X-API-Key on all /v1 routes except health + bootstrap
  (bootstrap gated by LOOP_BOOTSTRAP_TOKEN, first-run only).
- Authorization: project membership roles owner/admin/member/viewer;
  every query scoped by project_id; cross-tenant tests prove isolation.
- Redaction: secret patterns + explicit field blocklist applied before
  persistence; redaction failure rejects the event (no silent passthrough).
- Limits: payload size cap, batch size cap, rate limiting (per-key token
  bucket), pagination caps.
- CORS allowlist from env; no wildcard with credentials.
- Audit log for admin actions (key create/revoke, dataset delete, retention).
- Replay: recorded mode performs zero external I/O; live mode requires
  explicit tool allowlist, mocks tools by default, enforces budgets.
- No secrets in logs: structured logging redacts Authorization fields.

Not claimed: encryption-at-rest is delegated to the DB/volume layer
(enable pgcrypto / LUKS / cloud KMS per OPERATIONS.md) — Loop does not
invent cryptography. TLS terminates at the reverse proxy.
