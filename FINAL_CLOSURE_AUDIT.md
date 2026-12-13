# FINAL_CLOSURE_AUDIT — Loop v1.6.0 closure audit (2026-12-13)

Scope: netguard/transport, production_check, all outbound HTTP (webhooks,
judge), Python + TS SDK spools, ingestion idempotency, OIDC state, storage,
tenant isolation, retention/backup, version metadata, CI. Method: code
inspection + adversarial tests written before fixes (real sockets).

## Confirmed findings

### C1 (Critical) — Unbounded response reads in PinnedTransport
`_read_body()` accumulated bodies via `f.read()` / repeated concatenation
with no byte cap in any framing mode (Content-Length, chunked,
close-delimited). A hostile or compromised webhook/judge endpoint could
force unbounded memory allocation. Content-Length was trusted implicitly
(close-delimited path read until EOF without limit).

### C2 (High) — No total request deadline (slowloris)
Socket timeout applied per operation could be reset by a trickling server
(one byte at a time forever). Deadline must be monotonic across DNS,
connect, TLS, write, headers, body, and redirects.

### C3 (High) — Malformed-header acceptance
Header parsing collapsed duplicates into a dict (duplicate Content-Length
silently merged), accepted TE+CL together, unlimited header count/bytes,
unvalidated status lines, and lax chunk parsing — message-boundary
ambiguity risks.

### C4 (High) — Production private-destination override has no guard
`LOOP_ALLOW_PRIVATE_DESTINATIONS=true` disables SSRF destination checks
globally with no production-mode refusal at startup or in
production_check.py. A misconfigured prod deploy silently reopens SSRF.

### C5 (Medium) — TS spool lacks fsync durability
`spoolWrite` used writeFileSync+rename without fsync of file or directory;
on power loss the rename may not be durable despite "strict" marketing.

### C6 (Medium) — Python spool lacks directory fsync
File is fsynced before rename, but the containing directory is not, so the
rename itself may not survive a crash on some filesystems.

### C7 (Medium) — Version drift (recurring)
v1.4.0/v1.5.0 releases bumped CHANGELOG/tags while package metadata lagged;
Dockerfiles carry no version label; event-schema/storage-ref/API versions
were undocumented as a compatibility matrix.

### C8 (Low) — Backup ORDER (fixed in v1.5) re-verified; OIDC state now
DB-backed and included in backups (this release).

## Verified sound (re-tested this release)
Single-resolution IP pinning with TLS SNI/hostname verification; mixed
public/private denial; redirect revalidation; storage traversal suite;
cross-tenant isolation sweep; judge-only gate block; response-loss
idempotency; spool kill-recovery (Python + TS); OIDC cross-instance
single-use state with PKCE/nonce.
