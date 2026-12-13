import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
path = sys.argv[1] if len(sys.argv) > 1 else "browser_out.txt"
d = open(path, "rb").read()
t = d.decode("utf-16", errors="replace") if d[:2] in (b"\xff\xfe", b"\xfe\xff") else d.decode("utf-8", errors="replace")
lines = t.splitlines()
print("\n".join(lines[-14:]))
