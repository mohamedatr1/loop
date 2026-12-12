import re
import httpx

r = httpx.get("http://127.0.0.1:3000/", timeout=10)
print("overview:", r.status_code)
m = re.findall(r"static/chunks/app/page-[^\"]+\.js", r.text)
found = False
for chunk in m:
    js = httpx.get("http://127.0.0.1:3000/_next/" + chunk, timeout=10).text
    if "loop_key" in js:
        found = True
print("loop_key connect support in bundle:", found)
print("backend health:", httpx.get("http://127.0.0.1:8000/health", timeout=5).json())
