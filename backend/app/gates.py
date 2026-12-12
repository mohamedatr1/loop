"""Quality-gate evaluation. Missing data fails closed (never a pass)."""
from __future__ import annotations


def evaluate_gate(config: dict, candidate_run: dict | None, baseline_run: dict | None,
                  candidate_executions: list | None = None) -> dict:
    checks = []

    def fail(reason):
        checks.append({"passed": False, "reason": reason})

    if candidate_run is None:
        return {"passed": False, "checks": [{"passed": False, "reason": "candidate evaluation run missing — gate cannot pass"}],
                "config": config}
    metrics = candidate_run.get("metrics") or {}
    cfg = config or {}

    if cfg.get("min_pass_rate") is not None:
        v = metrics.get("deterministic_pass_rate")
        if v is None:
            fail("min_pass_rate: no deterministic results in candidate run")
        else:
            checks.append({"check": "min_pass_rate", "passed": v >= cfg["min_pass_rate"], "actual": v, "threshold": cfg["min_pass_rate"]})
    if cfg.get("max_regression_rate") is not None:
        if baseline_run is None:
            fail("max_regression_rate: baseline run missing")
        else:
            b = (baseline_run.get("metrics") or {}).get("deterministic_pass_rate")
            c = metrics.get("deterministic_pass_rate")
            if b is None or c is None:
                fail("max_regression_rate: pass rates unavailable")
            else:
                reg = max(0.0, b - c)
                checks.append({"check": "max_regression_rate", "passed": reg <= cfg["max_regression_rate"], "actual": reg, "threshold": cfg["max_regression_rate"]})
    if cfg.get("max_error_rate") is not None:
        v = metrics.get("error_rate")
        if v is None:
            fail("max_error_rate: error rate unavailable")
        else:
            checks.append({"check": "max_error_rate", "passed": v <= cfg["max_error_rate"], "actual": v, "threshold": cfg["max_error_rate"]})
    if cfg.get("max_latency_ms") is not None:
        v = metrics.get("avg_latency_ms")
        if v is None:
            fail("max_latency_ms: latency unavailable")
        else:
            checks.append({"check": "max_latency_ms", "passed": v <= cfg["max_latency_ms"], "actual": v, "threshold": cfg["max_latency_ms"]})
    if cfg.get("max_cost_usd") is not None:
        v = metrics.get("total_cost_usd")
        if v is None:
            fail("max_cost_usd: cost unavailable (no reliable pricing) — gate fails closed")
        else:
            checks.append({"check": "max_cost_usd", "passed": v <= cfg["max_cost_usd"], "actual": v, "threshold": cfg["max_cost_usd"]})
    if cfg.get("min_samples") is not None:
        n = metrics.get("sample_count", 0)
        checks.append({"check": "min_samples", "passed": n >= cfg["min_samples"], "actual": n, "threshold": cfg["min_samples"]})
    # An AI judge alone can never pass a gate: security-relevant decisions
    # require deterministic evidence. Judge-only runs fail closed.
    ran = set(metrics.get("evaluators_run") or [])
    deterministic = ran - {"llm_judge"}
    if ran and not deterministic:
        fail("judge-only evaluation cannot pass a quality gate (deterministic evaluators required)")

    required = cfg.get("required_evaluators") or []
    present = set(metrics.get("evaluators_run") or [])
    for r in required:
        checks.append({"check": f"required_evaluator:{r}", "passed": r in present, "actual": sorted(present)})
    if not checks:
        checks.append({"passed": False, "reason": "no gate checks configured"})
    passed = all(c["passed"] for c in checks)
    return {"passed": passed, "checks": checks, "config": cfg,
            "candidate_run_id": candidate_run.get("id"), "baseline_run_id": (baseline_run or {}).get("id")}
