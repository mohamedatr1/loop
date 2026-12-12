# DATA_GOVERNANCE

- Capture policy: per project (`capture_policy`: full | redacted | metadata_only).
  Default `redacted`. `metadata_only` drops prompt/tool payload bodies.
- Retention: `retention_days` per project; `POST /v1/projects/{id}/retention/run`
  deletes executions older than cutoff and writes an audit record. Dry-run supported.
- Deletion: project delete cascades; dataset delete is soft (tombstone) until
  retention purge so prior evaluation provenance remains interpretable.
- Provenance: every evaluation references dataset_version + evaluator versions
  + input hash. Dataset edits create new versions; old results never change.
- Backups: pg_dump / SQLite file copy + restore procedure in OPERATIONS.md;
  restore tested in test suite against a temp DB.
- No hidden egress: Loop makes no outbound calls except explicit,
  user-configured provider adapters invoked by the user's own agent code.
- Blob lifecycle: offloaded payloads are content-addressed per project
  namespace (v2 references). Retention and project deletion delete the
  blobs they dereference (count reported as `blobs_deleted`); a periodic
  orphan sweep (`scripts/cleanup_orphans.py`, `--delete` to remove) catches
  anything left by crashes. Backups must include the payload storage
  directory alongside the database dump to restore referenced blobs.
