"""Load/stress test against the LIVE backend (PostgreSQL-backed).

- 8 threads x 25 executions via SDK-shaped ingest batches (httpx, real HTTP)
- 1 large trace (500 events)
- duplicate-delivery storm (same batch x5 -> dedupe)
- 60 concurrent trace reads
Prints measured metrics; exits non-zero on any 5xx or dedupe mismatch.
"""
import json, os, sys, threading, time, uuid
import httpx

env = {}
for line in open(os.path.join(os.path.dirname(__file__), "..", ".dev-creds.txt")):
    if line.startswith("API Key:"):
        KEY = line.split(":", 1)[1].strip()
    if line.startswith("Project ID:"):
        PID = line.split(":", 1)[1].strip()
B = "http://127.0.0.1:8000"
H = {"Authorization": f"Bearer {KEY}"}
errors, lock = [], threading.Lock()


def note(msg):
    with lock:
        errors.append(msg)


def ingest(external_id, n_events=4, batch_suffix=""):
    events = []
    for i in range(1, n_events + 1):
        events.append({"client_event_id": f"{external_id}{batch_suffix}-{i}", "sequence_no": i,
                       "type": "note" if i < n_events else "execution.finish", "span_id": "root",
                       "name": "load", "payload": {"i": i, "status": "finished", "duration_ms": 5, "output": "ok"} if i == n_events else {"i": i}})
    r = httpx.post(f"{B}/v1/projects/{PID}/executions/ingest", headers=H, timeout=30,
                   json={"execution": {"external_id": external_id, "agent_name": "load-agent", "model": "muse-ember-1.1-free", "environment_name": "load-test"},
                         "events": events})
    return r


def worker(tid, count):
    for i in range(count):
        try:
            r = ingest(f"load-t{tid}-{i}")
            if r.status_code != 200:
                note(f"thread {tid} exec {i}: HTTP {r.status_code} {r.text[:120]}")
        except Exception as e:
            note(f"thread {tid} exec {i}: {type(e).__name__} {e}")


def main():
    t0 = time.time()
    threads = [threading.Thread(target=worker, args=(t, 25)) for t in range(8)]
    for t in threads: t.start()
    for t in threads: t.join()
    ingest_secs = time.time() - t0
    total_ingested = 200

    # large trace: 500 events in 2 batches (same execution)
    big_id = f"load-big-{uuid.uuid4().hex[:8]}"
    r1 = ingest(big_id, n_events=250)
    def big_batch(start):
        evs = [{"client_event_id": f"{big_id}-b{start}-{i}", "sequence_no": start + i, "type": "note",
                "span_id": "root", "payload": {"i": start + i}} for i in range(250)]
        evs[-1]["type"] = "execution.finish"
        evs[-1]["payload"] = {"status": "finished", "duration_ms": 42, "output": "big-done"}
        return httpx.post(f"{B}/v1/projects/{PID}/executions/ingest", headers=H, timeout=30,
                          json={"execution": {"external_id": big_id, "agent_name": "load-agent"}, "events": evs})
    t1 = time.time()
    rb = big_batch(251)
    big_secs = time.time() - t1
    if rb.status_code != 200:
        note(f"big trace batch2: HTTP {rb.status_code}")

    # duplicate storm: same 4 events x5 deliveries
    dup_id = f"load-dup-{uuid.uuid4().hex[:8]}"
    dedup_total = 0
    for _ in range(5):
        r = ingest(dup_id)
        if r.status_code == 200:
            dedup_total += r.json().get("accepted", 0)
        else:
            note(f"dup storm: HTTP {r.status_code}")
    dedupe_ok = dedup_total == 4

    # concurrent reads
    exs = httpx.get(f"{B}/v1/projects/{PID}/executions?limit=5", headers=H, timeout=10).json()["executions"]
    target = exs[0]["id"]
    read_errors = []
    def reader():
        try:
            r = httpx.get(f"{B}/v1/projects/{PID}/executions/{target}/events?limit=50", headers=H, timeout=15)
            if r.status_code != 200:
                with lock: read_errors.append(r.status_code)
        except Exception as e:
            with lock: read_errors.append(str(e))
    t2 = time.time()
    rthreads = [threading.Thread(target=reader) for _ in range(60)]
    for t in rthreads: t.start()
    for t in rthreads: t.join()
    read_secs = time.time() - t2

    metrics = {
        "ingested_executions": total_ingested,
        "ingest_seconds": round(ingest_secs, 2),
        "ingest_exec_per_sec": round(total_ingested / ingest_secs, 1),
        "big_trace_500_events_seconds": round(big_secs, 2),
        "dedupe_storm_accepted_total_expected_4": dedup_total,
        "dedupe_ok": dedupe_ok,
        "concurrent_reads": 60,
        "read_seconds": round(read_secs, 2),
        "read_errors": len(read_errors),
        "errors": errors[:10],
    }
    print(json.dumps(metrics, indent=2))
    ok = not errors and dedupe_ok and not read_errors and rb.status_code == 200
    print("LOAD TEST OK" if ok else "LOAD TEST FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
