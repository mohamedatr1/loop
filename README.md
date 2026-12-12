# LOOP — AI Agent Testing, Replay & Reliability Platform

Record → Inspect → Reproduce → Evaluate → Compare → Gate.

Loop turns real AI-agent execution failures into reproducible, versioned
regression tests and CI quality gates. Provider-neutral core; Python SDK;
FastAPI backend; Next.js operations UI; CLI for CI.

## Quick start (local, no Docker)

```powershell
cd D:\loop
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
pip install -e sdk
$env:DATABASE_URL = "sqlite:///./loop.db"
python -m uvicorn app.main:app --app-dir backend --reload --port 8000
```

Bootstrap (creates org / user / project / API key, prints the key once):

```powershell
Invoke-RestMethod -Method Post http://localhost:8000/v1/auth/bootstrap -ContentType application/json -Body '{"org_name":"Acme","project_name":"support-agent","environment":"dev"}'
```

Record an execution with the SDK:

```python
from loop_sdk import LoopClient

c = LoopClient(base_url="http://localhost:8000", api_key="lp_...", project_id="...",
               mode="strict", spool_dir="./loop-spool")  # crash-safe strict delivery
with c.execution("support-flow", model="gpt-4o-mini") as ex:
    with ex.span("answer") as s:
        s.record_model_call("gpt-4o-mini", {"messages": [...]}, {"content": "…"})  # real API
        s.record_tool_call("refund_lookup", {"order_id": "A-1"}, result={"status": "refunded"})
    ex.output = "done"
c.close()
```

**Delivery guarantees (both SDKs):** batches leave the queue only after the
server acknowledges persistence; every batch carries a stable idempotency
key across retries/requeues/restarts (at-least-once transport + server-side
dedupe — never claimed as exactly-once). Python `strict` with `spool_dir`
persists batches on disk (fsync, quota-bounded) and recovers them after a
process kill; best-effort drops are counted, never reported as delivered.

Install the CLI too: `pip install -e backend` (provides the `loop` command).
One-command launch (PostgreSQL + backend + dashboard): `.\start.ps1` (Windows) or `./start.sh`.
Run the test suite: `pytest backend/tests sdk/tests -q` (81 tests) and `cd sdk-ts && npm test` (11 tests).
Real-PostgreSQL run (no Docker): `pip install pgserver && python scripts/run_postgres_tests.py`
Browser E2E (Playwright click-through): `python scripts/e2e_browser.py`
Backup/restore: `loop backup create --file backup.json` / `loop backup restore --file backup.json`
Bundle the whole project into one file: `python scripts/generate_all_project.py` → `all_project_loop.md`
Frontend: `cd frontend; npm install; npm run dev` (set `NEXT_PUBLIC_API_BASE`).

Docker (production-shaped): `docker compose up --build` — see OPERATIONS.md.

## Status

Truthful implementation status is tracked in PROJECT_PLAN.md and the final
engineering report (REPORT.md)._loop never fabricates evaluation scores:
every metric is computed from persisted events by the evaluator named in the
result, with denominators and missing-data flags preserved.
