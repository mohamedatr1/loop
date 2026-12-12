# Real-Provider E2E Evidence — muse-ember-1.1-free via OpenCode Go (2026-12-12)

Key fingerprint: `oc_sk_88f7…` (**redacted** — full key only in the gitignored
local `.env.provider`, never committed). Workspace: `wrk_01KZVT…827FA`.

## Result: FULL LIVE E2E PASSED ✅

Working configuration (discovered empirically):

- **Base URL:** `https://opencode.ai/zen/go/v1` (chat completions)
- **Model:** `muse-ember-1.1-free`
- **Required header:** `x-opencode-session: <uuid>` (Go gateway routing; without it → `400 MissingSessionID`)
- Loop SDK sends it via `OpenAICompatibleProvider(extra_headers=…)`; the E2E script generates it automatically.

### Leg 1 — Agent execution (`python scripts\test_real_provider.py`, exit 0)

- Turn 1 (live, with tools): model emitted a real `get_order_status` tool call
  for order A-1042; Loop executed the local tool and recorded it via the SDK.
- Turn 2 (live): final answer **“Order A-1042 has shipped.”**
- Usage reported by provider incl. `input: 380, output: 162, reasoning: 87` tokens on the captured turn.
- SDK strict mode delivered **10 events**; recorded execution
  `e0243352-8a6c-4c98-946d-d3f761f9ed32` status `finished`, output matches live reply exactly.
- Deterministic evaluation on the recorded execution: `exact_match` + `length_check`
  → **pass rate 1.0 (2/2 determined)**, error rate 0.0.
- Recorded replay: **10 events reconstructed**, `side_effects: none`.
- Quality gate (`min_pass_rate 0.8, min_samples 1`): **passed = true**. Overall `ok: true`.

### Leg 2 — LLM judge (`python scripts\test_real_judge.py`)

Same provider as judge over the recorded execution:

- `passed: true`, `score: 0.9`, `confidence: 0.75`, outcome `determined`
- Rationale: *“Called get_order_status and reported shipped status for A-1042 with no conflicting expectations.”*
- Provenance recorded: provider `openai-compatible`, model `muse-ember-1.1-free`,
  prompt `judge-v1`, config hash `ddac93d8aecb`, base URL `zen/go/v1`.

## Earlier blockers (for the record)

Before the correct path was found, the same key returned: `402` on console
pay-as-you-go inference, `429 FreeUsageLimitError` on the inference gateway for
free models (~10.5 h retry-after, counted down consistently), and
`429 GoUsageLimitError` on Go-plan models without the session header. The
working combination is **Go gateway (`zen/go/v1`) + `x-opencode-session`
header + `muse-ember-1.1-free`**, verified end-to-end above. Auth/entitlement
were also verified live: `GET zen/go/v1/models` → 200 with this key.

## Classification

Real-provider integration: **VERIFIED** — live completion, live tool call,
strict SDK recording, deterministic evaluation, recorded replay, quality gate,
and LLM judge all exercised against the real provider with real data.
(Free-tier quota on the separate inference gateway remains exhausted; the Go
gateway path above is unaffected.)
