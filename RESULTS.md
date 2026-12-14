# LOOP — Complete Project Results

Last updated: 2026-12-12 · Branch: `main` · Verified without Docker (SQLite + real PostgreSQL 16.2) · Services running

---

## 1. What Loop is

Loop is a production-grade, self-hostable platform that turns AI-agent execution
failures into reproducible, versioned regression tests and CI quality gates:

**Record → Inspect → Reproduce → Evaluate → Compare → Gate**

It is provider- and framework-neutral. It is not an agent builder and not a
generic observability dashboard.

## 2. Repository map

| Path | Contents |
|---|---|
| `backend/app/` | FastAPI backend: `main.py` (API), `models.py`, `security.py`, `redaction.py`, `evaluators.py`, `judge.py`, `replay.py`, `gates.py`, `storage.py`, `backup.py`, `cli.py`, `config.py`, `db.py` |
| `backend/alembic/` | Migrations (`0001` initial schema, metadata-driven) |
| `backend/tests/` | API, evaluator, E2E, feature, and perf-smoke tests |
| `sdk/loop_sdk/` | Python SDK: `client.py` (bounded queue, strict/best-effort), `providers.py` (OpenAI-compatible + fake) |
| `sdk/tests/` | SDK contract/failure tests |
| `frontend/app/` | Next.js console: Overview, Executions, Execution detail, Datasets, Evaluations, Replays, Quality gates, Settings, System health |
| `frontend/app/components/Chrome.tsx` | Sidebar (SVG icons) + top bar (breadcrumb, backend status) |
| `scripts/test_real_provider.py` | Real-provider E2E harness (your API key, no mocks on provider leg) |
| `scripts/seed_demo.py` | Seeds live demo data through the SDK + API |
| `scripts/run_postgres_tests.py` | Full suite against real PostgreSQL 16 via pgserver (no Docker) |
| `examples/` | Runnable SDK example, sample dataset, gate YAML |
| `REPORT.md` | Engineering report with classified acceptance criteria |
| `.env.provider.example` | Template for real-provider credentials (copy to `.env.provider`) |

## 3. Backend capabilities (all verified)

- **AuthN/AuthZ:** API keys `lp_…`, SHA-256 hashed at rest, shown once,
  revocable, expirable; project-scoped roles `viewer/member/admin/owner`;
  bootstrap-token-gated first-run setup; DB-backed rate limiting.
  **Accounts:** email/password registration + login (PBKDF2-HMAC-SHA256,
  rate-limited, off unless `LOOP_ALLOW_REGISTRATION=true`) with sign-in UI
  in the dashboard; login mints a normal 30-day project key.
- **Webhooks:** per-project signed notifications (HMAC-SHA256
  `X-Loop-Signature`, Slack-compatible payloads) on gate completion and
  evaluation completion, with test-ping endpoint; failures never affect outcomes.
- **Scheduled evaluations:** named schedules (dataset version + executions +
  evaluators) with `POST .../schedules/run-due` for cron/CI, managed in the UI.
- **Usage quotas:** per-project monthly execution quota enforced at ingestion (429).
- **Multi-project accounts:** login returns a key per membership; organization
  project list + dashboard project switcher.
- **OIDC SSO:** authorize-url + callback (code exchange + userinfo), state
  protection, auto-provisioning; contract-tested with stub IdP transports.
- **Security headers:** nosniff, frame denial, referrer policy, restrictive CSP on every response.
- **Ingestion:** batched, idempotent (`client_event_id` unique per project),
  per-execution `sequence_no` ordering (DB unique constraint), quarantine for
  unknown event types/schema versions/sequence conflicts/redaction failures,
  streaming body cap (413), batch cap (500 events).
- **Redaction:** pattern + field blocklist applied before persistence,
  fail-closed; capture policies `full | redacted | metadata_only`.
- **Storage:** payloads > 64 KiB offloaded to content-addressed local storage
  (S3 backend available with boto3 + `LOOP_S3_BUCKET`); reads resolve transparently.
- **Trace inspection:** nested spans, parent/child, model/tool/error/retry
  events, tokens, duration, cost (pricing-table estimates flagged; unknown = null).
- **Datasets:** versioned, immutable history, import/export roundtrip, labels/tags.
- **Evaluators (deterministic):** exact_match, normalized_text, json_schema,
  required_fields, numeric_range, required_tool, forbidden_tool, tool_sequence,
  state_transition, length_check, contains_evidence, rule.
- **LLM judge (optional):** OpenAI-compatible endpoint; provider/model/prompt-version/
  config-hash recorded per result; errors/low-confidence/malformed → indeterminate
  (`passed=null`), never a pass; human review endpoint + UI.
- **Replay:** recorded = pure reconstruction, zero side effects; live =
  approved simulation with tool allowlist/mocking; SDK `GuardedTools` for real
  local handlers. Server never executes recorded tool calls.
- **Comparison:** sequence equality, missing/added tools, changed arguments,
  output/status/model/latency/cost diffs, divergence flag.
- **Quality gates:** min pass rate, max regression/error/latency/cost, min
  samples, required evaluators — missing data fails closed.
- **Retention & deletion:** retention run (dry-run supported), project delete cascade.
- **Backup/restore:** `loop backup create/restore` (logical, SQLite + PostgreSQL), tested.
- **Ops:** `/health`, `/ready`, structured logs, OpenAPI at `/docs`, Alembic migrations.

## 4. Python SDK capabilities

`LoopClient(base_url, api_key, project_id, mode="strict"|"best_effort", …)`
with typed execution/span context managers, model/tool/error recording,
bounded queue (1000) with drop-oldest (best-effort) or raise-on-full (strict),
background flush thread, exponential-backoff retries, idempotent event IDs.
Honest durability: events are durable only after server acknowledgement
(strict flush raises otherwise). Application exceptions always propagate and
are recorded. Providers: `OpenAICompatibleProvider` (real HTTP, tool-call
parsing, injectable transport) and deterministic `FakeProvider` for CI.

## 5. CLI

`loop doctor · projects list · datasets list · eval run · replay show/run ·
compare · gate run · retention run · backup create/restore`
Exit codes: `0` ok, `1` gate/check failed, `2` connection/usage error.
Verified against the live server (`loop doctor` returns health + readiness).

## 6. Web console design system (redesigned 2026-12-12)

Enterprise SaaS console aesthetic — intentionally plain, calm, and dense:

- **Monochrome only:** white background, near-black text (`#171717`), gray
  scale for secondary text/borders/fills. No green, no gradients, no glass.
- **Flat structure:** hairline-separated sections instead of floating cards;
  bordered boxes only around tables and forms.
- **Sidebar:** grouped navigation (Observe / Evaluate / Configure) with
  thin-stroke SVG icons, active-item state, operator footer.
- **Top bar:** breadcrumb, live backend status, API docs link.
- **Compact stat strip:** divided cells with small labels — no giant numbers.
- **Tables:** uppercase micro-headers, tabular numerals, row hover, mono IDs.
- **Status badges:** flat pills (solid black = pass/finished, outlined = fail,
  gray = neutral) — no colored dots.
- **Forms:** 34px controls, labels above fields, visible focus rings,
  keyboard accessible, `prefers-reduced-motion` respected.
- Verified: zero matches for the old palette (`#D8FF3E`, greens) in frontend source.

## 7. Test evidence (exact commands + outcomes)

| Command | Result |
|---|---|
| `python -m pytest backend/tests sdk/tests -q` | **100 passed** (SQLite; incl. SSRF/OIDC-multi/spool/hardening suites) |
| `python scripts/run_postgres_tests.py` | **100 passed** on PostgreSQL 16.2 (pgserver; no Docker) |
| `python scripts/check_versions.py` | OK — all packages at 1.6.0 from single source (`backend/app/version.py`) |
| `bandit -r backend/app` | 0 medium/high (2 low) |
| SDK reliability | Python 16 tests (stable IDs, strict retention, spool kill/corruption recovery); TS 11 tests (parity incl. spool kill/recovery) |
| SSRF/OIDC closure | Pinned-IP transport + DB-backed OIDC state adversarial suites pass (test_ssrf, test_oidc_multi) |
| Storage security | traversal/forgery/cross-tenant/symlink regressions pass; reserved refs quarantined |
| Dependency audits | frontend npm audit **0 vulnerabilities** (Next 16.5/React 19), sdk-ts 0, pip-audit clean |
| GitHub Actions CI | test + frontend/audit + Docker builds + browser-E2E jobs (`.github/workflows/ci.yml`); Dependabot weekly |
| Visual dataset editor + Audit view + Forgot-password UI | Verified live in browser E2E (below) |
| `python scripts/seed_real_data.py` | 4 fresh live muse-ember executions on dashboard (incl. honest partial refund handling: eval 0.667, judge 0.85 pass, gate correctly fails the regressed run) |
| `python scripts/production_check.py` | **0 FAIL** (1 WARN: bootstrap token — already initialized) |
| `python scripts/load_test.py` (live PostgreSQL) | 200 executions concurrent in 8.27s (24.2/s local), 500-event trace 0.65s, dedupe storm exactly 4/20 accepted, 60 concurrent reads 1.6s, **0 errors** |
| `python scripts/e2e_browser.py` (Playwright/Chromium) | **ALL PASS (10/10)** — connect link → overview → executions list → real trace → Promote → Recorded replay summary → Datasets (promoted-cases visible) → Evaluations (schedules) → Gates, all real UI clicks (`dashboard-proof.png`); caught & fixed a CORS bug |
| `start.ps1` / `start.sh` | One-command launcher verified paths (PostgreSQL keeper + backend + frontend + browser) |
| Promote-to-dataset + `/metrics` | Verified in suite (47 tests) + live browser click |
| `python scripts/backup_drill.py` | PG→restore exact match: 213 executions, 1,393 events, all tables equal |
| `python scripts/rotate_keys.py` | New owner key minted+verified, bootstrap key revoked (401 confirmed) |
| `npm test` in `sdk-ts/` | **11 passed** (TypeScript SDK: delivery parity incl. fsync spool + kill recovery) |
| Live dashboard check | Register 201 · login 200/401 · webhook signed · security headers · all routes 200 |
| `npm run build` (frontend) | Success — 11 routes |
| `alembic upgrade head` | `0001 (head)` on fresh DB |
| `python scripts/seed_demo.py` | 4 executions recorded (incl. seeded error), dataset v1, pass rate 1.0 (2/2 determined... see metrics), recorded replay 8 events, gate passed |
| `loop doctor` (live) | `{"status":"ok","version":"1.0.0"}`, readiness `database: ok` |
| `python scripts/verify_services.py` | Backend health/ready ok; all 8 frontend routes HTTP 200 |

E2E scenario covered by tests: instrument agent → capture → inspect trace →
dataset from captured case → deterministic eval → recorded replay → inject
regression → gate fails → fix → gate passes. Failure/security tests cover
duplicate delivery, malformed/oversized payloads, cross-tenant access,
revoked keys, secret redaction, dangerous replay refusal, SDK shutdown.

Performance smoke (measured conditions): 25 executions ≈ 54 ms/execution via
local TestClient on SQLite. Re-measure on your Postgres:
`pytest backend/tests/test_perf_smoke.py -s`.

## 8. Running production-style (no Docker required)

```powershell
pip install -r backend/requirements.txt
pip install -e sdk
pip install -e backend        # provides the `loop` CLI
cd backend; alembic upgrade head
python -m uvicorn app.main:app --app-dir . --host 0.0.0.0 --port 8000
cd ../frontend; npm install; npm run build; npm start
```

Docker alternative: `docker compose up --build` (Postgres + API + web).

Key environment variables: `DATABASE_URL`, `LOOP_BOOTSTRAP_TOKEN`,
`LOOP_SECRET_KEY`, `LOOP_CORS_ORIGINS`, `LOOP_STORAGE_DIR`,
`LOOP_OFFLOAD_THRESHOLD_BYTES`, `LOOP_RATE_LIMIT_BACKEND=db`.

Backup: `loop backup create --file backup.json`; restore:
`loop backup restore --file backup.json` (+ back up `loop-data/` if offload is used).

## 9. Real-provider E2E — what to give me

Give Loop **any OpenAI-compatible API key**. Recommended options:

1. **OpenAI** (`gpt-4o-mini` — cheapest reliable): key from platform.openai.com.
2. **OpenRouter** — one key, many models (`openai/gpt-4o-mini`).
3. **Groq** — free tier, fast (`llama-3.3-70b-versatile`).
4. **Local Ollama/LM Studio** — no key needed, runs offline.

Steps: `copy .env.provider.example .env.provider`, fill `PROVIDER_BASE_URL`,
`PROVIDER_API_KEY`, `PROVIDER_MODEL`, plus your Loop project/key, then:

```powershell
python scripts/test_real_provider.py
```

That script performs a **live** chat completion (with a real tool call if the
model emits one), records it through the SDK in strict mode, evaluates the
recorded output deterministically, replays it, runs a quality gate, and prints
a JSON evidence report. Never commit `.env.provider` (gitignored).

**Update 2026-12-12 — LIVE E2E PASSED:** with the provided OpenCode Go key,
`muse-ember-1.1-free` via `https://opencode.ai/zen/go/v1` chat completions
(+ `x-opencode-session` header, now built into the SDK provider and harness):
real completion with a live `get_order_status` tool call → strict SDK recording
(10 events) → deterministic evaluation 1.0 (2/2) → recorded replay (10 events)
→ quality gate passed → LLM judge pass (score 0.9, confidence 0.75, full
provenance). Evidence: **REAL_PROVIDER_E2E.md**. Rerun anytime:
`python scripts\test_real_provider.py` and `python scripts\test_real_judge.py`.

## 10. Production-readiness checklist

- [x] Clean install from documented steps; migrations verified (SQLite + PostgreSQL)
- [x] AuthN/AuthZ, tenant isolation, hashed revocable keys — adversarial tests pass
- [x] Secret redaction fail-closed; payload/body/batch limits; rate limiting
- [x] Idempotent ingestion; no silent event loss (quarantine + dedupe counts)
- [x] Replay cannot execute recorded tools against real systems
- [x] Gates fail closed on missing/indeterminate data; correct CI exit codes
- [x] Backup/restore tested; retention + project deletion tested
- [x] Health/readiness endpoints; structured logs; OpenAPI docs
- [x] CI workflow (`.github/workflows/ci.yml`) runs the full suite + E2E gate test
- [x] Live commercial-provider E2E (muse-ember-1.1-free via OpenCode Go: completion + tool call + recording + eval + replay + gate + judge — see REAL_PROVIDER_E2E.md)
- [ ] TLS termination (deploy behind your reverse proxy; see OPERATIONS.md)
- [ ] S3 offload exercised (needs bucket + boto3; local offload verified)

## 11. Known limitations (honest)

- Server-side “live” replay is a controlled simulation; real agent code runs
  SDK-side by design (the server must never execute user agent code).
- Judge scores are advisory, never ground truth; uncertain results route to human review.
- Costs from the pricing table are estimates (flagged); unknown pricing = null.
- Frontend operator key lives in browser localStorage (self-hosted ops tradeoff).
- Dev environment was Python 3.10; Docker image pins Python 3.12.
