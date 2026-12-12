import httpx

B = "http://127.0.0.1:8000"
print("health:", httpx.get(B + "/health", timeout=5).json())
r = httpx.post(B + "/v1/auth/forgot-password", timeout=10, json={"email": "dashboard@loop.dev"})
d = r.json()
print("forgot status:", r.status_code, "| sent:", d.get("sent"), "| reset_token present:", bool(d.get("reset_token")))
print("frontend check via backend metrics count:")
m = httpx.get(B + "/metrics", timeout=5).text
print([l for l in m.splitlines() if l.startswith("loop_executions_total")])
