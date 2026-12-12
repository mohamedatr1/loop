from __future__ import annotations
import re

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),                     # OpenAI-style keys
    re.compile(r"ghp_[A-Za-z0-9]{10,}"),                      # GitHub tokens
    re.compile(r"AKIA[0-9A-Z]{12,}"),                         # AWS access keys
    re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*\S+"),
]
BLOCKED_KEYS = {"api_key", "apikey", "password", "secret", "authorization", "token", "access_token", "private_key"}
METADATA_ONLY_KEYS = {"id", "type", "name", "model", "duration_ms", "status", "tool_name", "input_hash"}


class RedactionError(Exception):
    pass


def redact(obj, policy: str = "redacted"):
    """Return a redacted deep copy. Raises RedactionError on failure (fail-closed)."""
    if policy == "full":
        return obj
    try:
        return _walk(obj, policy, depth=0)
    except RedactionError:
        raise
    except Exception as e:  # fail closed: never persist unredacted on error
        raise RedactionError(str(e)) from e


def _walk(obj, policy, depth):
    if depth > 40:
        raise RedactionError("payload too deeply nested for redaction")
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            lk = str(k).lower()
            if policy == "metadata_only" and lk not in METADATA_ONLY_KEYS and not isinstance(v, (int, float, bool)):
                continue
            if lk in BLOCKED_KEYS:
                out[k] = "[REDACTED]"
            else:
                out[k] = _walk(v, policy, depth + 1)
        return out
    if isinstance(obj, list):
        return [_walk(v, policy, depth + 1) for v in obj]
    if isinstance(obj, str):
        s = obj
        for p in SECRET_PATTERNS:
            s = p.sub("[REDACTED]", s)
        return s
    return obj
