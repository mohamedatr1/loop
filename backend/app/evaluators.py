"""Deterministic evaluators. Pure functions: (execution, events, expected, config) -> result dict.

Every result carries evaluator_type, evaluator_version, passed (bool|None),
score (0..1|None), details. passed=None means 'could not determine' and must
never be treated as a pass by gates. No LLM judge in this module: an optional
judge hook is handled in main.py with full provenance and uncertainty.
"""
from __future__ import annotations
import hashlib, json, re

VERSION = "1.0.0"


def input_hash(execution: dict, expected: dict) -> str:
    blob = json.dumps({"out": execution.get("output"), "exp": expected}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _res(t, passed, details, score=None):
    return {"evaluator_type": t, "evaluator_version": VERSION, "passed": passed,
            "score": (1.0 if passed else 0.0) if score is None and passed is not None else score,
            "details": details}


def _text(v):
    if v is None:
        return None
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        for k in ("text", "output", "answer", "content", "result"):
            if isinstance(v.get(k), str):
                return v[k]
        return json.dumps(v, sort_keys=True)
    return str(v)


def _tools(events, kind="tool.request"):
    return [e for e in events if e.get("type") == kind]


def evaluate_one(spec: dict, execution: dict, events: list, expected: dict) -> dict:
    t = spec.get("type", "")
    cfg = spec.get("config") or {}
    out = execution.get("output")
    try:
        if t == "exact_match":
            exp = cfg.get("expected", expected.get("exact") if isinstance(expected, dict) else None)
            if exp is None:
                return _res(t, None, {"reason": "no expected value configured"})
            return _res(t, _text(out) == _text(exp), {"expected": exp})
        if t == "normalized_text":
            exp = cfg.get("expected", expected.get("text") if isinstance(expected, dict) else None)
            if exp is None or out is None:
                return _res(t, None, {"reason": "missing output or expected"})
            norm = lambda s: re.sub(r"\s+", " ", str(s)).strip().lower()
            return _res(t, norm(_text(out)) == norm(_text(exp)), {})
        if t == "json_schema":
            import jsonschema  # optional dep handled below
            schema = cfg.get("schema") or (expected.get("schema") if isinstance(expected, dict) else None)
            if schema is None:
                return _res(t, None, {"reason": "no schema configured"})
            if out is None:
                return _res(t, False, {"reason": "no output"})
            try:
                import jsonschema
            except ImportError:
                # Minimal required/type check fallback without fabricating a pass:
                return _res(t, None, {"reason": "jsonschema package unavailable; install jsonschema to evaluate"})
            errs = list(jsonschema.Draft7Validator(schema).iter_errors(out))
            return _res(t, not errs, {"errors": [e.message for e in errs][:5]})
        if t == "required_fields":
            fields = cfg.get("fields") or (expected.get("required_fields") if isinstance(expected, dict) else None) or []
            if not isinstance(out, dict):
                return _res(t, False, {"reason": "output is not an object"})
            missing = [f for f in fields if f not in out]
            return _res(t, not missing, {"missing": missing})
        if t == "numeric_range":
            field = cfg.get("field", "value")
            val = out.get(field) if isinstance(out, dict) else out
            if not isinstance(val, (int, float)):
                return _res(t, None, {"reason": "numeric value not found", "field": field})
            lo, hi = cfg.get("min"), cfg.get("max")
            ok = (lo is None or val >= lo) and (hi is None or val <= hi)
            return _res(t, ok, {"value": val, "min": lo, "max": hi})
        if t == "required_tool":
            want = cfg.get("tool") or (expected.get("required_tool") if isinstance(expected, dict) else None)
            names = [(e.get("payload") or {}).get("tool_name") or e.get("name") for e in _tools(events)]
            return _res(t, want in names, {"tools_called": names, "required": want})
        if t == "forbidden_tool":
            bad = cfg.get("tool") or (expected.get("forbidden_tool") if isinstance(expected, dict) else None)
            names = [(e.get("payload") or {}).get("tool_name") or e.get("name") for e in _tools(events)]
            return _res(t, bad not in names, {"tools_called": names, "forbidden": bad})
        if t == "tool_sequence":
            want = cfg.get("sequence") or (expected.get("tool_sequence") if isinstance(expected, dict) else None) or []
            names = [(e.get("payload") or {}).get("tool_name") or e.get("name") for e in _tools(events)]
            idx = 0
            for n in names:
                if idx < len(want) and n == want[idx]:
                    idx += 1
            return _res(t, idx == len(want), {"actual": names, "expected_subsequence": want})
        if t == "state_transition":
            want = cfg.get("to") or (expected.get("state") if isinstance(expected, dict) else None)
            final = None
            for e in events:
                p = e.get("payload") or {}
                if "state" in p:
                    final = p["state"]
            if isinstance(out, dict) and "state" in out:
                final = out["state"]
            if final is None:
                return _res(t, None, {"reason": "no state observed"})
            return _res(t, final == want, {"final_state": final, "expected": want})
        if t == "length_check":
            txt = _text(out)
            if txt is None:
                return _res(t, None, {"reason": "no output text"})
            n = len(txt)
            lo, hi = cfg.get("min"), cfg.get("max")
            ok = (lo is None or n >= lo) and (hi is None or n <= hi)
            return _res(t, ok, {"length": n, "min": lo, "max": hi})
        if t == "contains_evidence":
            needle = cfg.get("contains") or (expected.get("evidence") if isinstance(expected, dict) else None)
            txt = _text(out) or ""
            if needle is None:
                return _res(t, None, {"reason": "no evidence string configured"})
            return _res(t, str(needle) in txt, {"searched_for": needle})
        if t == "rule":
            # Rule-based assertion: dotted field path equality / presence on output.
            field, want = cfg.get("field"), cfg.get("equals")
            cur = out
            for part in str(field).split("."):
                cur = cur.get(part) if isinstance(cur, dict) else None
            return _res(t, cur == want, {"field": field, "actual": cur, "expected": want})
        return _res(t, None, {"reason": f"unknown evaluator type: {t}"})
    except Exception as e:  # evaluator error is distinct from agent failure
        return _res(t, None, {"reason": "evaluator_error", "error": str(e)})


KNOWN_TYPES = ["exact_match", "normalized_text", "json_schema", "required_fields", "numeric_range",
               "required_tool", "forbidden_tool", "tool_sequence", "state_transition",
               "length_check", "contains_evidence", "rule"]
