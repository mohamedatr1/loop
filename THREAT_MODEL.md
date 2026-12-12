# THREAT_MODEL (STRIDE-lite)

Assets: execution payloads (prompts, tool args/results — may contain PII/
secrets), API keys, dataset contents, gate decisions.

| Threat | Mitigation | Test |
|---|---|---|
| Cross-tenant read/write | project_id scoping on every query + membership check | test_tenant_isolation |
| Stolen API key | hashed at rest, revocable, expirable, rate-limited | test_api_keys |
| Secret leakage into traces | pre-persistence redaction; fail-closed on redaction error | test_redaction |
| Malicious replay executing tools | recorded replay = pure function of stored events; live needs allowlist + approval flag | test_replay_safety |
| Resource exhaustion | payload/batch caps, bounded SDK queue, pagination caps, rate limit | test_limits |
| Injection (SQL) | SQLAlchemy parameterized queries only | code review + tests |
| SSRF via live rerun destinations | destination allowlist; replay makes no outbound calls itself | test_replay_safety |
| Tampered evaluation | results stored immutably with evaluator version + input hash | test_evaluators |
| Storage path traversal via forged refs | v2 namespaced refs, strict hex/ns validation, reserved-field quarantine, symlink rejection, digest verification | test_storage_security |
| Cross-tenant blob access | per-project namespaces enforced at resolve; foreign refs return error markers | test_storage_security |
| SSRF via webhooks/judge | private/loopback/link-local destinations blocked (netguard) unless explicitly allowed | test_hardening |
| Judge-only gate bypass | judge-only runs fail gates by construction | test_hardening |
| SDK silent data loss | retain-until-ack queues, stable batch IDs, strict spool, drop counters | sdk tests (incl. process-kill) |
| Log disclosure | structured logs with credential redaction | review |

Residual risk: if users instrument production agents without redaction
policy, sensitive prompts persist by design — capture policy is explicit
per project (see DATA_GOVERNANCE.md). Judge-based evaluation is advisory
only and never an authorization boundary.
