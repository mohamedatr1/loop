import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pgctl = os.path.join(os.path.dirname(sys.executable), "Lib", "site-packages", "pgserver", "pginstall", "bin", "pg_ctl.exe")
data = os.path.join(ROOT, "pgdata-live")
r = subprocess.run([pgctl, "-D", data, "-l", os.path.join(data, "log"), "-w", "-t", "300",
                    "-o", "-h 127.0.0.1 -p 39266", "start"],
                   capture_output=True, text=True, timeout=330)
print(r.stdout[-500:] if r.stdout else "")
print(r.stderr[-500:] if r.stderr else "")
print("pg_ctl rc:", r.returncode)
