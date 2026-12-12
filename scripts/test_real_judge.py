"""Live LLM-judge leg: evaluate the latest recorded real execution with the
same provider as judge. Prints provenance + verdict (never the API key)."""
import json, uuid
import httpx

env = {}
for line in open(".env.provider"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()

B = env.get("LOOP_BASE_URL", "http://127.0.0.1:8000")
H = {"Authorization": f"Bearer {env['LOOP_API_KEY']}"}
exs = httpx.get(f"{B}/v1/projects/{env['LOOP_PROJECT_ID']}/executions?limit=5", headers=H, timeout=10).json()["executions"]
target = exs[0]
print("target execution:", target["id"], target["agent_name"], repr(target.get("output"))[:120])

run = httpx.post(f"{B}/v1/projects/{env['LOOP_PROJECT_ID']}/evaluations/run", headers=H, timeout=120, json={
    "execution_ids": [target["id"]],
    "evaluators": [{"type": "llm_judge", "config": {
        "base_url": env["PROVIDER_BASE_URL"], "model": env["PROVIDER_MODEL"],
        "api_key": env["PROVIDER_API_KEY"], "confidence_threshold": 0.6, "timeout": 90,
        "extra_headers": {"x-opencode-session": str(uuid.uuid4())},
    }}]}).json()
res = (run.get("results") or [{}])[0]
print(json.dumps({"passed": res.get("passed"), "score": res.get("score"), "details": res.get("details")}, indent=2, default=str))
print("metrics:", json.dumps(run.get("metrics"), default=str))
