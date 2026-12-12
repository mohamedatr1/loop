# API_CONTRACT (/v1, OpenAPI at /docs when running)

Auth: `Authorization: Bearer lp_...` (or X-API-Key). Errors:
`{"error":{"code":..,"message":..,"request_id":..}}`.

- POST /auth/bootstrap {org_name, project_name, environment} -> {org, project, api_key(once)}
- GET /health, GET /ready
- POST /projects {name, capture_policy?, retention_days?} ; GET /projects ; GET /projects/{id}
- POST /projects/{id}/environments {name}; GET .../environments
- POST /projects/{id}/agents {name, version?}; GET .../agents
- POST /projects/{id}/api-keys {name, role?, expires_days?} -> {key(once)}; DELETE /projects/{id}/api-keys/{kid}
- POST /projects/{id}/executions/ingest {idempotency_key, events:[...]} -> {accepted, deduplicated, quarantined:[{client_event_id, reason}]}
- GET /projects/{id}/executions?limit&offset&status&agent_name
- GET /projects/{id}/executions/{eid} ; GET .../events?since_seq&limit (paginated, ordered)
- POST /projects/{id}/executions/{eid}/finish {status, output?, error?}
- POST /projects/{id}/datasets {name} ; POST .../datasets/{did}/versions {cases:[...]} (creates new version)
- GET .../datasets ; GET .../datasets/{did}/versions/{vid} ; POST .../datasets/{did}/export
- POST /projects/{id}/evaluations/run {dataset_version_id, execution_ids?, evaluators:[{type, config}]} -> run+results with provenance
- GET /projects/{id}/evaluations ; GET .../evaluations/{rid}
- POST /projects/{id}/replays {execution_id, mode: recorded|live, config?, approved?} -> replay run
- GET /projects/{id}/replays ; GET .../replays/{rid}
- POST /projects/{id}/compare {baseline_execution_id, candidate_execution_id}
- POST /projects/{id}/gates/run {config:{min_pass_rate?, max_regression_rate?, max_error_rate?, max_latency_ms?, max_cost_usd?, required_evaluators?}, baseline_run_id?, candidate_run_id}
- POST /projects/{id}/datasets/{did}/import {cases, provenance} -> new version (export/import roundtrip)
- POST /projects/{id}/evaluations/{rid}/results/{resid}/review {verdict: pass|fail|uncertain, note} (human review; original verdict preserved)
- DELETE /projects/{id} (owner key) -> cascaded deletion with counts
- POST /projects/{id}/retention/run {dry_run}
- GET /projects/{id}/audit
- POST /projects/{id}/executions/{eid}/promote {dataset_name?, case_key?} -> new dataset version with the execution as a test case
- GET /metrics -> Prometheus text (loop_executions_total, loop_events_total, loop_evaluation_results_total, uptime)
- POST /auth/register {email,password,org_name,project_name} -> {api_key(once), project} (requires LOOP_ALLOW_REGISTRATION=true)
- POST /auth/login {email,password} -> {api_key(30d), project_id, role}
- PUT /projects/{id}/webhook {url,secret,events} ; POST /projects/{id}/webhook/test (HMAC-signed; gate.completed fired on gate runs)

Event schema (schema_version=1): {client_event_id, sequence_no, type,
span_id, parent_span_id?, timestamp, name?, payload}. Types: execution.start,
execution.finish, span.start, span.finish, model.request, model.response,
tool.request, tool.response, error, retry, note.
