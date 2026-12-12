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
- Security headers on every response: X-Content-Type-Options nosniff,
  X-Frame-Options DENY, Referrer-Policy no-referrer,
  Content-Security-Policy default-src 'none' (verified by test).
- Accounts: passwords PBKDF2-HMAC-SHA256 (200k iterations, salted);
  login rate-limited (10/min per email); registration disabled by default
  (LOOP_ALLOW_REGISTRATION). Login mints a normal expiring API key.
- Webhooks: HMAC-SHA256 signed deliveries (X-Loop-Signature), secret never
  written to audit details; failures never affect gate outcomes.
- Audit log for admin actions (key create/revoke, dataset delete, retention).
- Replay: recorded mode performs zero external I/O; live mode requires
  explicit tool allowlist, mocks tools by default, enforces budgets.
- No secrets in logs: structured logging redacts Authorization fields.

Not claimed: encryption-at-rest is delegated to the DB/volume layer
(enable pgcrypto / LUKS / cloud KMS per OPERATIONS.md) — Loop does not
invent cryptography. TLS terminates at the reverse proxy.

## Storage security (v2 references, hardened 2026-12-12)

- Offloaded payloads are referenced server-side only:
  `{"__loop_ref_v2__": {"v":2, "ns":"project:<id>", "sha256":"<64hex>", "size":<int>}}`.
  User payloads containing reserved ref fields are quarantined at ingestion.
- Every key/namespace is validated (exact shape, hex, size bounds) before any
  filesystem/S3 operation; resolved paths must stay inside the trusted
  namespace directory; symlinked targets are rejected (`O_NOFOLLOW` where
  available); writes are atomic (0600 temp + fsync + replace, no overwrite);
  SHA-256 integrity is verified on every read. Legacy v1 refs are read-only,
  strictly validated, legacy-namespace only.
- Cross-tenant ref reuse resolves to a generic error marker, never content.
- Retention and project deletion delete the blobs they orphan-check via
  `scripts/cleanup_orphans.py`.

## SSRF policy (connection-time enforcement)

Server-initiated fetches (webhooks, LLM judge) go through `PinnedTransport`:
the hostname is resolved **once**, every A/AAAA answer must be public
(private/loopback/link-local/reserved/multicast, IPv4-mapped IPv6, and
encoded IP forms such as decimal/octal/hex are blocked; mixed public/private
answers are denied), and the socket connects to the validated IP directly
with TLS SNI + certificate verification against the original hostname.
Redirects are revalidated per hop (bounded, loop-detected, no HTTPS→HTTP
downgrade, Authorization stripped cross-host). No env proxies are used for
guarded fetches. `LOOP_ALLOW_PRIVATE_DESTINATIONS=true` (local dev only)
relaxes destination/IP/port policy. Judge errors from blocked destinations
are indeterminate, never passes. Judge-only evaluations can never pass a
quality gate. Egress filtering at the host firewall/proxy remains
recommended defense-in-depth.

## OIDC state

Authorization state (state + nonce + PKCE verifier) is stored server-side in
PostgreSQL (`oidc_states`), single-use with atomic consumption, 10-minute
expiry, issuer/redirect binding — works across instances, replay-proof,
fail-closed (503) if the store is unavailable. Never process memory.
