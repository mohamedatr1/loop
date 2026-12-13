import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
log = open(os.path.join(ROOT, "backend-detached.log"), "ab")
kwargs = {}
if sys.platform == "win32":
    kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
p = subprocess.Popen(
    [sys.executable, "-u", "-m", "uvicorn", "app.main:app", "--app-dir", "backend",
     "--host", "127.0.0.1", "--port", "8000"],
    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, close_fds=True, **kwargs)
print("backend detached pid:", p.pid)
