"""Optional LLM-as-judge evaluator with full provenance.

Rules (spec §9D): a judge score is NOT ground truth. Judge errors are
reported separately from agent errors (passed=None with judge_error).
Uncertain / low-confidence / malformed judge responses NEVER become a pass:
they return passed=None ("indeterminate") and require human review.
Judge provider/model/prompt version/config are recorded in every result.
"""
from __future__ import annotations
import hashlib, json, os
import httpx

PROMPT_VERSION = "judge-v1"
DEFAULT_PROMPT = (
    "You are evaluating an AI agent execution. Respond with ONLY JSON: "
    '{"score": <0..1>, "passed": <bool>, "confidence": <0..1>, "rationale": "<short>"}. '
    "Execution output and expected criteria follow."
)


def judge_config_hash(cfg: dict) -> str:
    safe = {k: v for k, v in cfg.items() if k not in ("api_key",)}
    return hashlib.sha256(json.dumps(safe, sort_keys=True, default=str).encode()).hexdigest()[:12]


def run_judge(cfg: dict, execution: dict, events: list, expected: dict, transport=None) -> dict:
    base_url = cfg.get("base_url") or os.environ.get("LOOP_JUDGE_BASE_URL", "")
    model = cfg.get("model") or os.environ.get("LOOP_JUDGE_MODEL", "")
    api_key = cfg.get("api_key") or os.environ.get(cfg.get("api_key_env", "LOOP_JUDGE_API_KEY"), "")
    prompt_version = cfg.get("prompt_version", PROMPT_VERSION)
    threshold = float(cfg.get("confidence_threshold", 0.7))
    provenance = {
        "judge_provider": "openai-compatible",
        "judge_model": model or None,
        "judge_prompt_version": prompt_version,
        "judge_config_hash": judge_config_hash(cfg),
        "judge_base_url": base_url or None,
    }

    def indeterminate(reason, **extra):
        return {"evaluator_type": "llm_judge", "evaluator_version": "1.0.0", "passed": None,
                "score": None, "details": {**provenance, "judge_outcome": "indeterminate",
                                            "reason": reason, "requires_human_review": True, **extra}}

    if not base_url or not model:
        return indeterminate("judge not configured (base_url/model missing)")

    if transport is None:
        from .netguard import is_blocked_destination
        if is_blocked_destination(base_url.rstrip("/") + "/chat/completions"):
            return indeterminate("judge destination blocked by SSRF policy", judge_error="destination_blocked")

    tool_summary = [({"type": e.get("type"), "name": e.get("name"), "tool_name": (e.get("payload") or {}).get("tool_name")})
                    for e in events if e.get("type", "").startswith("tool.")]
    user_content = json.dumps({
        "agent": execution.get("agent_name"), "model": execution.get("model"),
        "output": execution.get("output"), "expected": expected,
        "tool_events": tool_summary,
    }, default=str)[:8000]

    body = {"model": model, "temperature": 0, "messages": [
        {"role": "system", "content": cfg.get("prompt") or DEFAULT_PROMPT},
        {"role": "user", "content": user_content}]}
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    headers.update(cfg.get("extra_headers") or {})  # e.g. OpenCode Go x-opencode-session
    effective_transport = transport
    if effective_transport is None:
        from .netguard import PinnedTransport
        effective_transport = PinnedTransport(total_timeout=float(cfg.get("timeout", 30)))
    try:
        with httpx.Client(timeout=float(cfg.get("timeout", 30)), transport=effective_transport, trust_env=False) as c:
            r = c.post(base_url.rstrip("/") + "/chat/completions", json=body, headers=headers)
            r.raise_for_status()
            data = r.json()
    except Exception as e:  # judge error != agent error
        return indeterminate("judge request failed", judge_error=str(e))

    try:
        content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        parsed = json.loads(content[content.index("{"):content.rindex("}") + 1])
        score = float(parsed["score"]); confidence = float(parsed.get("confidence", 0))
        passed_flag = bool(parsed["passed"])
    except Exception as e:
        return indeterminate("malformed judge response", judge_error=str(e), raw_excerpt=content[:200] if 'content' in dir() else None)

    if confidence < threshold:
        return indeterminate("judge confidence below threshold", score=score, confidence=confidence,
                             judge_passed=passed_flag, rationale=parsed.get("rationale"))

    return {"evaluator_type": "llm_judge", "evaluator_version": "1.0.0",
            "passed": passed_flag and score >= float(cfg.get("pass_score", 0.7)),
            "score": score,
            "details": {**provenance, "judge_outcome": "determined", "confidence": confidence,
                        "rationale": parsed.get("rationale"), "judge_passed": passed_flag,
                        "requires_human_review": False}}
