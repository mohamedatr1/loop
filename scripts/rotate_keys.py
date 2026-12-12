"""Rotate the demo project owner key: mint new owner key, verify it,
revoke the bootstrap key, rewrite local credential files (gitignored)."""
import os, re, sys
import httpx

ROOT = os.path.join(os.path.dirname(__file__), "..")
creds_path = os.path.join(ROOT, ".dev-creds.txt")
creds = open(creds_path).read()
PID = re.search(r"Project ID: (\S+)", creds).group(1)
OLD = re.search(r"API Key: (\S+)", creds).group(1)
B = "http://127.0.0.1:8000"
H = {"Authorization": f"Bearer {OLD}"}

keys = httpx.get(f"{B}/v1/projects/{PID}/api-keys", headers=H, timeout=10).json()["api_keys"]
old_entry = [k for k in keys if k["prefix"] == OLD[:11]][0]
print("old key:", old_entry["name"], old_entry["id"][:8])

r = httpx.post(f"{B}/v1/projects/{PID}/api-keys", headers=H, timeout=10,
               json={"name": "owner-rotated", "role": "owner"})
assert r.status_code == 201, r.text
NEW = r.json()["api_key"]
NH = {"Authorization": f"Bearer {NEW}"}
assert httpx.get(f"{B}/v1/projects/{PID}/executions?limit=1", headers=NH, timeout=10).status_code == 200
print("new key verified working")

revoke = httpx.request("DELETE", f"{B}/v1/projects/{PID}/api-keys/{old_entry['id']}", headers=NH, timeout=10)
assert revoke.status_code == 200, revoke.text
after = httpx.get(f"{B}/v1/projects/{PID}/executions?limit=1", headers=H, timeout=10)
assert after.status_code == 401, after.status_code
print("old key revoked -> 401 confirmed")

open(creds_path, "w").write(
    "Local dev services (PostgreSQL live stack, rotated keys):\n"
    "Frontend: http://localhost:3000\n"
    "Backend:  http://localhost:8000  (OpenAPI: /docs)\n"
    f"Project ID: {PID}\n"
    f"API Key: {NEW}\n"
    "Paste both into the web UI Overview \"Connection\" card, or use the one-click link.\n")
env_path = os.path.join(ROOT, ".env.provider")
env = open(env_path).read()
env = re.sub(r"LOOP_API_KEY=.*", f"LOOP_API_KEY={NEW}", env)
open(env_path, "w").write(env)
print("ROTATION OK -> new key written to .dev-creds.txt + .env.provider (both gitignored)")
