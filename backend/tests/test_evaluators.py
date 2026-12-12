import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.evaluators import evaluate_one
from app.gates import evaluate_gate
from app.redaction import redact


def ex(output):
    return {"output": output}


def test_exact_and_normalized():
    assert evaluate_one({"type": "exact_match", "config": {"expected": "Hi"}}, ex("Hi"), [], {})["passed"] is True
    assert evaluate_one({"type": "exact_match", "config": {"expected": "Hi"}}, ex("hi"), [], {})["passed"] is False
    assert evaluate_one({"type": "normalized_text", "config": {"expected": "hello  world"}}, ex("Hello world"), [], {})["passed"] is True


def test_structured():
    assert evaluate_one({"type": "required_fields", "config": {"fields": ["a"]}}, ex({"a": 1}), [], {})["passed"] is True
    assert evaluate_one({"type": "required_fields", "config": {"fields": ["b"]}}, ex({"a": 1}), [], {})["passed"] is False
    assert evaluate_one({"type": "numeric_range", "config": {"field": "v", "min": 0, "max": 10}}, ex({"v": 5}), [], {})["passed"] is True
    assert evaluate_one({"type": "json_schema", "config": {"schema": {"type": "object", "required": ["x"]}}}, ex({"x": 1}), [], {})["passed"] is True
    assert evaluate_one({"type": "json_schema", "config": {"schema": {"type": "object", "required": ["x"]}}}, ex({}), [], {})["passed"] is False


def test_tools():
    evs = [{"type": "tool.request", "payload": {"tool_name": "search"}},
           {"type": "tool.request", "payload": {"tool_name": "fetch"}}]
    assert evaluate_one({"type": "required_tool", "config": {"tool": "search"}}, ex(""), evs, {})["passed"] is True
    assert evaluate_one({"type": "forbidden_tool", "config": {"tool": "delete"}}, ex(""), evs, {})["passed"] is True
    assert evaluate_one({"type": "tool_sequence", "config": {"sequence": ["search", "fetch"]}}, ex(""), evs, {})["passed"] is True
    assert evaluate_one({"type": "tool_sequence", "config": {"sequence": ["fetch", "search"]}}, ex(""), evs, {})["passed"] is False


def test_length_state_rule_evidence():
    assert evaluate_one({"type": "length_check", "config": {"min": 2, "max": 5}}, ex("abc"), [], {})["passed"] is True
    assert evaluate_one({"type": "state_transition", "config": {"to": "done"}}, ex({"state": "done"}), [], {})["passed"] is True
    assert evaluate_one({"type": "rule", "config": {"field": "a.b", "equals": 3}}, ex({"a": {"b": 3}}), [], {})["passed"] is True
    assert evaluate_one({"type": "contains_evidence", "config": {"contains": "refund"}}, ex("your refund arrived"), [], {})["passed"] is True
    assert evaluate_one({"type": "contains_evidence", "config": {"contains": "xyz"}}, ex("your refund arrived"), [], {})["passed"] is False


def test_indeterminate_is_not_pass():
    r = evaluate_one({"type": "exact_match", "config": {}}, ex("x"), [], {})
    assert r["passed"] is None  # can never be counted as a pass


def test_gate_fails_closed_on_missing():
    assert evaluate_gate({"min_pass_rate": 0.5}, None, None)["passed"] is False
    cand = {"id": "r1", "metrics": {"deterministic_pass_rate": 1.0, "sample_count": 3, "evaluators_run": ["exact_match"]}}
    assert evaluate_gate({"min_pass_rate": 0.8, "min_samples": 5}, cand, None)["passed"] is False  # small sample fails
    assert evaluate_gate({"min_pass_rate": 0.8, "min_samples": 1}, cand, None)["passed"] is True
    low = {"id": "r2", "metrics": {"deterministic_pass_rate": 0.2, "sample_count": 3, "error_rate": 0.0, "avg_latency_ms": 10, "total_cost_usd": 0.01, "evaluators_run": []}}
    assert evaluate_gate({"max_regression_rate": 0.1}, low, cand)["passed"] is False
    assert evaluate_gate({"max_cost_usd": 1.0}, {"id": "r3", "metrics": {}}, None)["passed"] is False  # cost unknown -> fail closed


def test_redaction_policies():
    assert redact({"api_key": "abc", "q": "api_key=xyz123"}, "redacted")["api_key"] == "[REDACTED]"
    md = redact({"prompt": "secret text", "model": "m1", "n": 3}, "metadata_only")
    assert "prompt" not in md and md["n"] == 3
    assert redact({"a": 1}, "full") == {"a": 1}
