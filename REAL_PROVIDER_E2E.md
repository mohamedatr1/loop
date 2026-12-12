# Real-Provider E2E Evidence — OpenCode Go key (tested 2026-12-12)

Key fingerprint: `oc_sk_88f7…` (**redacted** — the full key is stored only in
the gitignored local `.env.provider`, never committed). Workspace from provider
metadata: `wrk_01KZVT…827FA`.

## What was proven live (key is valid and correctly routed)

| Check | Endpoint | Result |
|---|---|---|
| Model entitlement list (Go) | `GET https://opencode.ai/zen/go/v1/models` | **200** — 25+ models incl. `glm-5.3-flash`, `deepseek-v4.1-flash`, `kimi-k3` |
| Model list (Console inference) | `GET https://opencode.ai/inference/v1/models` | **200** |
| Go chat routing | `POST https://opencode.ai/zen/go/v1/chat/completions` + `x-opencode-session` header | Routed correctly (see quota below) |

## What blocks a completion today (provider-side quota, not Loop)

| Path | Error | Meaning |
|---|---|---|
| Go models (`glm-5.3-flash`, `deepseek-v4.1-flash`, `kimi-k2.6`, `muse-spark-1.2-contributor`) | `429 GoUsageLimitError` — monthly limit, **resets in ~3d 22h** | Go plan quota exhausted |
| Free models (`muse-ember-1.1-free`, `big-pickle`, `deepseek-v4.1-flash-free`) via inference API | `429 FreeUsageLimitError`, retry-after ≈ 37,913 s (~10.5 h) | Daily free tier exhausted |
| Paid console model (`deepseek-v4.1-flash` via inference) | `402 Payment Required` | No balance billing for this key |
| `iceman-contributor-free` | `400` workspace policy | Owner must allow training-data endpoints in console |

Without the `x-opencode-session` header the Go endpoint returns
`400 MissingSessionID` — Loop's SDK provider now sends this header
(`extra_headers`), and `scripts/test_real_provider.py` generates one
automatically for `zen/go/v1` base URLs.

## To unblock (workspace owner, ~1 minute)

1. Open https://opencode.ai/console/wrk_01KZVTFTJ7KXJX1XRZJFN827FA/go
2. Turn on **“Use balance”** (falls back to pay-as-you-go credits when the Go
   monthly limit resets; the provider states this explicitly in the 429 body).
3. Make sure the workspace has a small balance (a few dollars is plenty for E2E).
4. Tell me “balance on” — I rerun `python scripts\test_real_provider.py`.

Alternative: wait for the Go monthly reset (~3d 22h from 2026-12-12) or the
free-tier reset (~10.5 h), then rerun the same command (config already set:
`PROVIDER_BASE_URL=https://opencode.ai/zen/go/v1`, `PROVIDER_MODEL=glm-5.3-flash`).

## Expected successful run (once unblocked)

`scripts/test_real_provider.py` performs, with zero mocks on the provider leg:
live chat completion → live tool call (if emitted) → strict SDK recording →
deterministic evaluation (exact-match + length) → recorded replay → quality
gate, printing a JSON evidence report. Exit `0` only if recording, evaluation
(1.0 pass rate), and gate all pass. Results will be appended here and in
REPORT.md/RESULTS.md.

## Classification

Real-provider integration: **PARTIALLY VERIFIED** — authentication, endpoint
routing, session-header requirement, and model entitlement verified live;
completion blocked solely by provider-side quota on this key/workspace.
