# PORTFOLIO_DEMO_GUIDE — explore Loop in 3 minutes

A visitor-safe, reproducible demo with **synthetic data generated through the
real SDK and backend** (no hardcoded UI metrics). The demo workspace is a
separate project (`demo-workspace`), clearly labeled **“Demo · synthetic
data”** in the top bar, and the shared key is **read-only (viewer)** — it
cannot ingest, evaluate, promote, or change anything.

## Open the demo

Use the viewer connect link printed by the seeder, or paste into Overview →
**API key** tab:

- Project ID and viewer connect link: see `demo-creds.txt` (local, gitignored)
  or rerun the seeder — it prints the link.

## Guided tour (what to click)

1. **Overview** — live backend/database status, execution counts, and the
   plain-language “How Loop works” guide. Clicking **Connect** confirms with
   “Connected — N executions”.
2. **Executions** — filter by agent (`support-agent`, `research-agent`,
   `coding-agent`) or search `demo-`. Open `demo-support-ok`: nested spans,
   a model call with token usage, and a `get_order_status` tool call/result.
3. **Execution detail** — timeline in recorded order, token/cost strip.
   Try **Recorded replay** (deterministic reconstruction, zero side effects)
   and **Live rerun** (simulation; tools mocked, blocked list shown).
   As a viewer, **Promote to dataset** is correctly rejected — switch to an
   owner key to use it.
4. **Datasets** — `demo-support-suite` (from real provider runs) and
   `promoted-cases`. Use **Add a test case** to create a versioned case
   visually (owner key required).
5. **Evaluations** — good runs pass; the seeded regression run fails;
   human-review buttons record verdicts without overwriting automation.
   **Scheduled evaluations** can be created and run on demand.
6. **Replay history + Quality gates** — replay provenance, gate checks with
   denominators; the regressed candidate correctly fails its gate.
7. **Settings & API keys** — project info, audit activity, quota + webhook
   forms, danger zone (owner only).

## Reseed / reset the demo

```bash
python scripts/seed_demo_workspace.py            # create (idempotent print if exists)
python scripts/seed_demo_workspace.py --reset    # delete + recreate fresh demo data
python scripts/e2e_demo.py                       # automated visitor-path verification
```

## Real (non-demo) data

The main project also contains live muse-ember-1.1-free executions recorded
through the SDK (see `REAL_PROVIDER_E2E.md`). The demo project never touches
production data, and production keys never enter the demo.
