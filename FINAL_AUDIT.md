# FINAL_AUDIT — Loop security & reliability audit (2026-12-12)

Scope inspected: backend (ingestion, storage, auth, replay, evaluators,
gates, retention, backup, webhooks), frontend, Python SDK, TypeScript SDK,
CI, docs. Findings below were confirmed by code inspection and, where marked
**PoC**, by a failing test written before the fix.

## Confirmed defects

### F1 (Critical) — Storage path traversal via forged `__loop_ref__`
`LocalFileStorage.get(key)` built `root/key[:2]/key.json` from an unvalidated
string. `resolve()` trusted any stored payload dict containing `__loop_ref__`.
User ingestion payloads are stored verbatim (when below the offload
threshold), so a member-role API key could ingest
`{"__loop_ref__": "../../<path>"}` and later read arbitrary `*.json` content
outside the storage root via the events API. **PoC: test_storage_security.py
(test_reserved_ref_quarantined / test_traversal_refs_rejected).**

### F2 (Critical) — User payloads can forge internal storage references
No reserved-field rejection at ingestion; internal and user JSON share one
namespace (`__loop_ref__`). Any stored payload is auto-resolved on read.

### F3 (High) — No storage ownership checks
References carry no project namespace; any resolved reference is shown to any
caller who can read the owning event. Cross-project reference reuse was not
prevented (events themselves are project-scoped, but defense-in-depth and
blob-level ownership were absent; S3 keys had no per-project prefix).

### F4 (High) — Python SDK loses batches on delivery failure
`_drain_one()` popped the batch before sending; on failure (best-effort) the
batch was gone (only a counter), and in strict mode `flush()` raised *after*
the pop — the batch was lost either way. Worker thread had no exception guard.

### F5 (High) — Idempotency key regenerated per attempt
Python `_send()` minted a new `idempotency_key` uuid on every attempt,
defeating batch-level idempotency across retries/requeues/restarts.

### F6 (High) — TypeScript SDK same loss pattern
`flush()` shifted the queue before awaiting delivery; strict failures lost
the batch. No stable batch identity.

### F7 (Medium) — Cross-project dataset version usable in evaluations
`evaluations/run` loaded test cases by version id without checking the
dataset belongs to the caller's project; `exact_match` details echo the
expected value, leaking the other project's expected data to a caller who
knows/guesses the version UUID.

### F8 (Medium) — Judge-only evaluations could pass gates
`deterministic_pass_rate` counts any determined result, including LLM-judge
verdicts. A judge-only run could satisfy `min_pass_rate`, letting an AI score
override deterministic evidence.

### F9 (Medium) — SSRF surface in webhooks and judge calls
Webhook URLs and judge `base_url` were fetched server-side with no
destination restrictions (private/loopback/link-local hosts reachable by any
project admin/member who can configure them).

### F10 (Medium) — Retention/project-deletion orphan offloaded blobs
Retention and project deletion removed DB rows but never deleted
content-addressed payload files, accumulating orphans indefinitely.

### F11 (Low) — Recorded replay tolerates malformed stored events silently
Missing sequence numbers/types/payloads produced no warnings in replay output.

### F12 (Low) — Accepted risks documented
Unauthenticated `/metrics` (aggregate counts only, restrict at proxy);
OIDC `state` held in single-process memory; login/register email-existence
signal (409) accepted; register/login/forgot rate limits are per-identity
(DB-backed) not per-IP.

## Addendum — final closure audit (post-v1.4.0)

### F13 (High) — SSRF TOCTOU / DNS rebinding
`netguard.is_blocked_destination` resolves DNS at check time, but httpx then
re-resolves independently at connect time. A hostname can return a public IP
for validation and a private IP for connection (rebinding), or mixed
public/private record sets can be picked apart by the client. Redirects were
not revalidated per-hop (httpx default: no redirect following in our
clients, but any future follow would inherit trust), and unsafe ports /
userinfo URLs / encoded IP forms (decimal/octal/hex, IPv4-mapped IPv6) were
only partially covered.

### F14 (High) — OIDC state kept in process memory
`app.state.oidc_states` (dict) breaks multi-instance deployments: a callback
landing on a different instance fails, and state replay protection depends on
single-process memory. No PKCE, no nonce.

### F15 (Medium) — TypeScript SDK has no persistent spool
TS strict mode retains batches only in memory; a process kill loses them.
Its documented contract was narrower (honest), but parity with the Python
spool was missing.

### F16 (Medium) — Release version drift
CHANGELOG said 1.4.0 while backend/FastAPI/Python SDK/TS SDK/frontend all
said 1.0.0. No single source of truth or consistency check.

### F17 (Low) — Backup table list incomplete
`backup.py` ORDER omitted `evaluation_schedules`, `password_reset_tokens`,
`oidc_states`, `rate_hits` — logical backups silently skipped those tables.

### F18 (Low) — No dataset-version/audit cross-project tests
Several scoped endpoints relied on the same project check pattern but lacked
direct cross-project regression tests.

## Verified sound (no change needed)
Parameterized SQL everywhere; hashed API keys; PBKDF2 passwords; fail-closed
redaction; ingestion dedupe by `client_event_id` with atomic commit before
ack; recorded replay performs zero network/tool I/O; live replay requires
approval + allowlist with tools mocked by default; gates fail closed on
missing data; frontend ships no `dangerouslySetInnerHTML`.
