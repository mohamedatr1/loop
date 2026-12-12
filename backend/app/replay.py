"""Replay + comparison engines.

Recorded replay is a pure reconstruction from stored events: it performs no
network or tool I/O and cannot trigger original side effects.
Live (server-side) replay is an explicitly-labelled controlled simulation:
it replays recorded model outputs through the allowlist/budget policy. Real
agent code runs SDK-side via loop_sdk.live_replay(). Server never executes
recorded tool calls against external systems.
"""
from __future__ import annotations
import copy


def _malformation_warnings(events: list) -> list:
    warnings = []
    for i, e in enumerate(events):
        if not isinstance(e, dict):
            warnings.append(f"event {i}: not an object")
            continue
        if not isinstance(e.get("sequence_no"), int):
            warnings.append(f"event {i}: missing/invalid sequence_no")
        if not isinstance(e.get("type"), str) or not e.get("type"):
            warnings.append(f"event {i}: missing/invalid type")
        if e.get("payload") is not None and not isinstance(e.get("payload"), dict):
            warnings.append(f"event {i}: payload is not an object")
    seqs = [e.get("sequence_no") for e in events if isinstance(e, dict) and isinstance(e.get("sequence_no"), int)]
    if len(seqs) != len(set(seqs)):
        warnings.append("duplicate sequence_no values present")
    return warnings


def recorded_replay(events: list) -> dict:
    warnings = _malformation_warnings(events)
    ordered = sorted((e for e in events if isinstance(e, dict)),
                     key=lambda e: e.get("sequence_no") if isinstance(e.get("sequence_no"), int) else 0)
    steps, tool_calls, model_calls, errors = [], 0, 0, 0
    for e in ordered:
        p = e.get("payload") or {}
        kind = e.get("type")
        if kind == "tool.request":
            tool_calls += 1
        if kind == "model.request":
            model_calls += 1
        if kind == "error":
            errors += 1
        steps.append({"sequence_no": e.get("sequence_no"), "type": kind, "name": e.get("name"),
                      "span_id": e.get("span_id"), "reconstructed": True,
                      "payload_summary": _summarize(p)})
    return {"mode": "recorded", "side_effects": "none", "steps": steps,
            "counts": {"tool_calls": tool_calls, "model_calls": model_calls, "errors": errors},
            "event_count": len(ordered), "warnings": warnings, "degraded": bool(warnings)}


def _summarize(p: dict) -> dict:
    keep = {}
    for k in ("tool_name", "model", "state", "status", "error_type"):
        if k in p:
            keep[k] = p[k]
    if "arguments" in p:
        keep["arguments_keys"] = list(p["arguments"].keys()) if isinstance(p["arguments"], dict) else type(p["arguments"]).__name__
    return keep


def live_simulation(events: list, config: dict) -> dict:
    """Controlled simulation with allowlist + budgets. Tools not allowlisted
    are mocked from recorded responses when available, else blocked."""
    allow = set(config.get("tool_allowlist") or [])
    dest_allow = set(config.get("destination_allowlist") or [])
    max_steps = int(config.get("max_steps") or 1000)
    max_tokens = config.get("max_token_budget")
    warnings = _malformation_warnings(events)
    # Destination allowlist: hosts captured in recorded payloads that are not
    # explicitly allowed are reported blocked (simulation makes no calls).
    blocked_dests = set()
    for e in events:
        p = e.get("payload") or {}
        for k in ("destination", "url", "host"):
            v = p.get(k)
            if isinstance(v, str) and v:
                from urllib.parse import urlparse
                host = urlparse(v).hostname or v
                if dest_allow and host not in dest_allow:
                    blocked_dests.add(host)
    ordered = sorted((e for e in events if isinstance(e, dict)),
                     key=lambda e: e.get("sequence_no") if isinstance(e.get("sequence_no"), int) else 0)[:max_steps]
    recorded_results = {}
    for e in events:
        p = e.get("payload") or {}
        if e.get("type") == "tool.response" and p.get("tool_name"):
            recorded_results[p["tool_name"]] = p.get("result")
    steps, blocked, tokens = [], [], 0
    for e in ordered:
        p = e.get("payload") or {}
        if e.get("type") == "model.response":
            tokens += int(p.get("usage", {}).get("total_tokens") or 0) if isinstance(p.get("usage"), dict) else 0
        if e.get("type") == "tool.request":
            name = p.get("tool_name") or e.get("name")
            if name not in allow:
                blocked.append(name)
                steps.append({"sequence_no": e.get("sequence_no"), "tool": name,
                              "decision": "mocked_blocked",
                              "mocked_result_present": name in recorded_results})
                continue
            steps.append({"sequence_no": e.get("sequence_no"), "tool": name, "decision": "allowlisted"})
        else:
            steps.append({"sequence_no": e.get("sequence_no"), "type": e.get("type"), "decision": "replayed"})
    over_budget = max_tokens is not None and tokens > int(max_tokens)
    return {"mode": "live", "simulation": True, "note": "Server-side live mode simulates with recorded outputs; real agent execution runs in the SDK. No external calls were made.",
            "steps": steps, "blocked_tools": blocked, "tokens_used": tokens,
            "blocked_destinations": sorted(blocked_dests),
            "warnings": warnings, "degraded": bool(warnings),
            "over_token_budget": over_budget, "external_calls_made": 0}


def compare_executions(baseline: dict, candidate: dict, b_events: list, c_events: list) -> dict:
    def sig(events):
        out = []
        for e in sorted(events, key=lambda x: x.get("sequence_no", 0)):
            p = e.get("payload") or {}
            out.append({"type": e.get("type"), "name": e.get("name"),
                        "tool_name": p.get("tool_name"), "model": p.get("model")})
        return out
    bs, cs = sig(b_events), sig(c_events)
    b_tools = [s["tool_name"] for s in bs if s["type"] == "tool.request"]
    c_tools = [s["tool_name"] for s in cs if s["type"] == "tool.request"]
    diff = {
        "baseline_event_count": len(bs), "candidate_event_count": len(cs),
        "sequence_equal": bs == cs,
        "missing_tools": [t for t in b_tools if t not in c_tools],
        "additional_tools": [t for t in c_tools if t not in b_tools],
        "changed_tool_order": b_tools != c_tools and sorted(b_tools) == sorted(c_tools),
        "output_equal": baseline.get("output") == candidate.get("output"),
        "baseline_output": baseline.get("output"), "candidate_output": candidate.get("output"),
        "status": {"baseline": baseline.get("status"), "candidate": candidate.get("status")},
        "model": {"baseline": baseline.get("model"), "candidate": candidate.get("model")},
        "duration_ms": {"baseline": baseline.get("duration_ms"), "candidate": candidate.get("duration_ms")},
        "latency_delta_ms": None if baseline.get("duration_ms") is None or candidate.get("duration_ms") is None else candidate["duration_ms"] - baseline["duration_ms"],
        "cost_usd": {"baseline": baseline.get("total_cost_usd"), "candidate": candidate.get("total_cost_usd")},
        "error_types_baseline": [ (e.get("payload") or {}).get("error_type") for e in b_events if e.get("type")=="error"],
        "error_types_candidate": [ (e.get("payload") or {}).get("error_type") for e in c_events if e.get("type")=="error"],
    }
    # Changed tool arguments (per tool.request position)
    def tool_args(events):
        m = {}
        for e in sorted(events, key=lambda x: x.get("sequence_no", 0)):
            if e.get("type") == "tool.request":
                p = e.get("payload") or {}
                m.setdefault(p.get("tool_name") or e.get("name"), []).append(p.get("arguments"))
        return m
    ba, ca = tool_args(b_events), tool_args(c_events)
    diff["changed_tool_arguments"] = sorted([k for k in set(ba) & set(ca) if ba[k] != ca[k]])
    diff["diverged"] = not (diff["sequence_equal"] and diff["output_equal"])
    return diff
