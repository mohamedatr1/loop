"""LoopClient: bounded-queue, retrying, idempotent telemetry client.

Delivery semantics (explicit — three distinct states):
1. Queued locally: recorded in memory (best_effort) and, in strict mode
   with spool_dir configured, persisted to a crash-safe on-disk spool.
2. Sent to the server: an HTTP attempt was made (may be retried).
3. Acknowledged as persisted: the server responded with
   acknowledged_persistence=true AFTER its transactional commit. Only then
   is a batch removed from the queue/spool. An HTTP response alone, or a
   send without acknowledgement, is never treated as success.

Guarantees:
- At-least-once delivery with stable batch identity: each batch gets a
  batch_id at creation, reused as the ingestion idempotency_key across all
  retries, requeues, and spool recoveries. The server deduplicates by
  client_event_id, so re-delivery cannot duplicate persisted events.
  Exactly-once is NOT claimed.
- strict: a batch is NEVER discarded before acknowledgement. flush()/close()
  raise LoopDeliveryError on failure and the batch stays queued (and in the
  spool, when configured, surviving process death). Queue-full in strict
  raises backpressure instead of dropping.
- best_effort: after retries are exhausted a batch may be dropped ONLY by
  the documented policy: dropped_events/dropped_batches counters increase
  and last_delivery_error records the reason. Dropped data is never
  reported as delivered.
- The background worker never dies on delivery exceptions; failures are
  retried with bounded backoff. SDK code never swallows exceptions raised
  by the instrumented application.
"""
from __future__ import annotations
import hashlib, json, logging, os, random, threading, time, uuid
from collections import deque
from typing import Any, Callable, Optional

import httpx

log = logging.getLogger("loop_sdk")


class LoopDeliveryError(RuntimeError):
    pass


class ToolBlocked(RuntimeError):
    pass


class GuardedTools:
    """Tool proxy for live reruns: only allowlisted tools execute; others are
    mocked from recorded results when provided, else blocked with ToolBlocked."""

    def __init__(self, allowlist, impls=None, mocked=None):
        self.allowlist = set(allowlist or [])
        self.impls = dict(impls or {})
        self.mocked = dict(mocked or {})
        self.calls: list[dict] = []

    def call(self, name: str, arguments: dict | None = None):
        arguments = arguments or {}
        if name in self.allowlist and name in self.impls:
            self.calls.append({"tool_name": name, "arguments": arguments, "decision": "executed"})
            return self.impls[name](**arguments)
        if name in self.mocked:
            self.calls.append({"tool_name": name, "arguments": arguments, "decision": "mocked"})
            return self.mocked[name]
        self.calls.append({"tool_name": name, "arguments": arguments, "decision": "blocked"})
        raise ToolBlocked(f"tool {name!r} not allowlisted and no recorded mock available")


def run_guarded(handler: Callable, tools: GuardedTools):
    """Execute a user agent handler with guarded tools. Returns its result."""
    return handler(tools)


class _Batch:
    __slots__ = ("execution", "events", "batch_id", "attempts", "spool_path")

    def __init__(self, execution, events, batch_id: str | None = None):
        self.execution = execution
        self.events = events
        # Stable identity: created once, survives retries/requeues/restarts;
        # used as the ingestion idempotency_key on every attempt.
        self.batch_id = batch_id or uuid.uuid4().hex
        self.attempts = 0
        self.spool_path = None


class LoopClient:
    def __init__(self, base_url: str, api_key: str, project_id: str, *,
                 mode: str = "best_effort", max_queue: int = 1000, flush_interval: float = 1.0,
                 timeout: float = 10.0, max_retries: int = 3, sample_rate: float = 1.0,
                 transport: httpx.BaseTransport | None = None, background: bool = True,
                 spool_dir: str | None = None, max_spool_bytes: int = 64 * 1024 * 1024):
        if mode not in ("best_effort", "strict"):
            raise ValueError("mode must be best_effort|strict")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.project_id = project_id
        self.mode = mode
        self.max_queue = max(1, max_queue)
        self.flush_interval = flush_interval
        self.timeout = timeout
        self.max_retries = max_retries
        self.sample_rate = max(0.0, min(1.0, sample_rate))
        self._transport = transport
        self._queue: deque[_Batch] = deque()
        self._lock = threading.Lock()
        self._closed = False
        self.dropped_events = 0
        self.dropped_batches = 0
        self.delivered_events = 0
        self.last_delivery_error: str | None = None
        self.spool_corrupt_count = 0
        self._spool_dir = spool_dir
        self._max_spool_bytes = max_spool_bytes
        self._spool_bytes = 0
        if spool_dir:
            os.makedirs(spool_dir, exist_ok=True)
            self._recover_spool()
        self._thread = None
        if background:
            self._thread = threading.Thread(target=self._worker, daemon=True, name="loop-flush")
            self._thread.start()

    # -- persistent spool (strict crash-safety) --
    def _recover_spool(self):
        assert self._spool_dir
        recovered = []
        for name in sorted(os.listdir(self._spool_dir)):
            if not name.endswith(".json"):
                continue
            path = os.path.join(self._spool_dir, name)
            try:
                with open(path, "rb") as f:
                    raw = f.read()
                obj = json.loads(raw.decode())
                batch_id = obj["batch_id"]
                if batch_id + ".json" != name or not isinstance(obj["execution"], dict) or not isinstance(obj["events"], list):
                    raise ValueError("schema mismatch")
                batch = _Batch(obj["execution"], obj["events"], batch_id=batch_id)
                batch.spool_path = path
                self._spool_bytes += len(raw)
                recovered.append(batch)
            except Exception as e:
                corrupt_dir = os.path.join(self._spool_dir, "corrupt")
                os.makedirs(corrupt_dir, exist_ok=True)
                dest = os.path.join(corrupt_dir, f"{name}.corrupt-{int(time.time())}")
                try:
                    os.replace(path, dest)
                except OSError:
                    pass
                self.spool_corrupt_count += 1
                log.error("loop spool file corrupt, preserved at %s: %s", dest, e)
        self._queue.extend(recovered)
        if recovered:
            log.info("loop spool recovered %d pending batch(es)", len(recovered))

    def _spool_write(self, batch: _Batch) -> int:
        assert self._spool_dir
        payload = json.dumps({"batch_id": batch.batch_id, "execution": batch.execution,
                              "events": batch.events}).encode()
        if self._spool_bytes + len(payload) > self._max_spool_bytes:
            raise LoopDeliveryError("spool quota exceeded (backpressure; nothing dropped)")
        final = os.path.join(self._spool_dir, f"{batch.batch_id}.json")
        tmp = final + f".tmp-{os.getpid()}-{threading.get_ident()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, final)
            try:  # directory entry durability (best-effort per platform)
                dfd = os.open(self._spool_dir, os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                pass
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        batch.spool_path = final
        self._spool_bytes += len(payload)
        return len(payload)

    def _spool_remove(self, batch: _Batch):
        if batch.spool_path:
            try:
                size = os.path.getsize(batch.spool_path)
                os.unlink(batch.spool_path)
                self._spool_bytes = max(0, self._spool_bytes - size)
            except OSError:
                pass
            batch.spool_path = None

    def _drop_batch(self, batch: _Batch, reason: str):
        self.dropped_events += len(batch.events)
        self.dropped_batches += 1
        self.last_delivery_error = reason
        self._spool_remove(batch)
        log.warning("loop dropping batch %s (%d events): %s", batch.batch_id[:8], len(batch.events), reason)

    # -- internal send with retry/backoff (stable idempotency key) --
    def _send(self, batch: _Batch) -> bool:
        url = f"{self.base_url}/v1/projects/{self.project_id}/executions/ingest"
        body = {"idempotency_key": batch.batch_id, "execution": batch.execution, "events": batch.events}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        last_err = None
        for attempt in range(self.max_retries + 1):
            try:
                with httpx.Client(timeout=self.timeout, transport=self._transport) as c:
                    r = c.post(url, json=body, headers=headers)
                if r.status_code == 200:
                    data = r.json()
                    if data.get("acknowledged_persistence"):
                        return True
                    last_err = LoopDeliveryError(f"unexpected response: {data}")
                else:
                    last_err = LoopDeliveryError(f"HTTP {r.status_code}: {r.text[:300]}")
                    if r.status_code < 500 and r.status_code not in (408, 429):
                        break
            except Exception as e:  # network errors are retryable
                last_err = e
            if attempt < self.max_retries:
                time.sleep(min(2.0, 0.1 * (2 ** attempt)) + random.uniform(0, 0.05))
        self.last_delivery_error = str(last_err)
        if self.mode == "strict":
            raise LoopDeliveryError(f"delivery failed after {self.max_retries} retries: {last_err}") from last_err
        log.warning("loop delivery failed (best_effort): %s", last_err)
        return False

    def _enqueue(self, batch: _Batch):
        with self._lock:
            if self._closed:
                raise LoopDeliveryError("client closed")
            if len(self._queue) >= self.max_queue:
                if self.mode == "strict":
                    raise LoopDeliveryError("queue full (strict mode backpressure)")
                dropped = self._queue.popleft()
                self._drop_batch(dropped, "queue saturation (best_effort policy)")
            if self._spool_dir:
                try:
                    self._spool_write(batch)
                except LoopDeliveryError:
                    if self.mode == "strict":
                        raise
                    # best_effort + spool full: drop oldest spooled batch to make room
                    if self._queue:
                        oldest = self._queue.popleft()
                        self._drop_batch(oldest, "spool quota (best_effort policy)")
                        self._spool_write(batch)
                    else:
                        raise LoopDeliveryError("spool quota exceeded")
            self._queue.append(batch)

    def _deliver_head(self) -> bool:
        """Attempt delivery of the head batch. True = acknowledged & removed.
        False = failed; strict retains the batch, best_effort drops it."""
        with self._lock:
            if not self._queue:
                return True
            batch = self._queue[0]
        batch.attempts += 1
        try:
            ok = self._send(batch)
        except LoopDeliveryError:
            ok = False
        if ok:
            with self._lock:
                if self._queue and self._queue[0] is batch:
                    self._queue.popleft()
            self.delivered_events += len(batch.events)
            self._spool_remove(batch)
            return True
        if self.mode == "strict":
            return False  # retained at head (and in spool, if any)
        with self._lock:
            if self._queue and self._queue[0] is batch:
                self._queue.popleft()
        self._drop_batch(batch, self.last_delivery_error or "delivery failed")
        return False

    def _worker(self):
        while not self._closed:
            try:
                self._drain_one()
            except Exception as e:  # never let the worker die silently
                log.error("loop worker error (continuing): %s", e)
            delay = self.flush_interval
            with self._lock:
                if self._queue:
                    delay = min(30.0, self.flush_interval * (2 ** min(self._queue[0].attempts, 5)))
            time.sleep(delay)

    def _drain_one(self):
        self._deliver_head()

    def flush(self):
        """Synchronously flush all pending batches until acknowledgement.
        Strict: raises on failure and RETAINS the batch (nothing is lost).
        Best-effort: drops exhausted batches with counters, never raises."""
        while True:
            with self._lock:
                if not self._queue:
                    return
                head = self._queue[0]
            if not self._deliver_head():
                if self.mode == "strict":
                    raise LoopDeliveryError(
                        f"flush failed; batch {head.batch_id} retained in queue"
                        + (" and spool" if self._spool_dir else " (in-memory only; configure spool_dir for crash safety)"))

    def close(self):
        """Flush, then stop the worker. In strict mode a failed flush raises
        and the client stays open (batches retained / spooled) so the caller
        can retry close() after connectivity returns."""
        self.flush()
        self._closed = True
        if self._thread:
            self._thread.join(timeout=self.timeout + 1)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # -- execution context --
    def execution(self, name: str, *, model: str | None = None, environment: str = "dev",
                  agent_version: str | None = None, input_data: Any = None, external_id: str | None = None):
        return ExecutionCtx(self, name, model=model, environment=environment,
                            agent_version=agent_version, input_data=input_data, external_id=external_id)


class ExecutionCtx:
    def __init__(self, client: LoopClient, name: str, *, model, environment, agent_version, input_data, external_id):
        self.client = client
        self.name = name
        self.model = model
        self.environment = environment
        self.agent_version = agent_version
        self.input_data = input_data
        self.external_id = external_id or f"exec-{uuid.uuid4()}"
        self._seq = 0
        self._events: list[dict] = []
        self._root_span = uuid.uuid4().hex[:16]
        self._sampled = random.random() < client.sample_rate
        self._started = time.time()

    def __enter__(self):
        self._add("execution.start", self._root_span, None, self.name,
                  {"agent_name": self.name, "model": self.model, "agent_version": self.agent_version})
        return self

    def __exit__(self, exc_type, exc, tb):
        duration_ms = round((time.time() - self._started) * 1000, 2)
        if exc_type is not None:
            self._add("error", self._root_span, None, self.name,
                      {"error_type": exc_type.__name__, "message": str(exc)})
            self._add("execution.finish", self._root_span, None, self.name,
                      {"status": "error", "duration_ms": duration_ms, "error": {"type": exc_type.__name__, "message": str(exc)}})
        else:
            self._add("execution.finish", self._root_span, None, self.name,
                      {"status": "finished", "duration_ms": duration_ms, "output": getattr(self, "_output", None)})
        if self._sampled:
            meta = {"external_id": self.external_id, "agent_name": self.name, "model": self.model,
                    "environment_name": self.environment, "agent_version": self.agent_version,
                    "input": self.input_data}
            self.client._enqueue(_Batch(meta, list(self._events)))
        return False  # never swallow application exceptions

    @property
    def output(self):
        return getattr(self, "_output", None)

    @output.setter
    def output(self, value):
        self._output = value

    def _add(self, type_, span_id, parent, name, payload):
        self._seq += 1
        self._events.append({"client_event_id": str(uuid.uuid4()), "sequence_no": self._seq,
                             "type": type_, "span_id": span_id, "parent_span_id": parent,
                             "name": name, "payload": payload, "schema_version": 1})

    def span(self, name: str):
        return SpanCtx(self, name)

    # convenience recorders on the root span
    def record_model_call(self, model: str, request: dict, response: dict, usage: dict | None = None):
        self._add("model.request", self._root_span, None, name, {"model": model, "request": request})
        self._add("model.response", self._root_span, None, name, {"model": model, "response": response, "usage": usage or {}})

    def record_tool_call(self, tool_name: str, arguments: dict, result: Any = None, error: str | None = None):
        self._add("tool.request", self._root_span, None, tool_name, {"tool_name": tool_name, "arguments": arguments})
        if error:
            self._add("error", self._root_span, None, tool_name, {"error_type": "tool_error", "message": error, "tool_name": tool_name})
        else:
            self._add("tool.response", self._root_span, None, tool_name, {"tool_name": tool_name, "result": result})

    def record_error(self, error_type: str, message: str):
        self._add("error", self._root_span, None, self.name, {"error_type": error_type, "message": message})

    def record_note(self, note: str, **kw):
        self._add("note", self._root_span, None, self.name, {"note": note, **kw})


class SpanCtx:
    def __init__(self, parent: ExecutionCtx, name: str):
        self.parent = parent
        self.name = name
        self.span_id = uuid.uuid4().hex[:16]

    def __enter__(self):
        self.parent._add("span.start", self.span_id, self.parent._root_span, self.name, {"name": self.name})
        return self

    def __exit__(self, exc_type, exc, tb):
        self.parent._add("span.finish", self.span_id, self.parent._root_span, self.name,
                         {"status": "error" if exc_type else "finished"})
        return False

    def record_model_call(self, model: str, request: dict, response: dict, usage: dict | None = None):
        self.parent._add("model.request", self.span_id, self.parent._root_span, self.name, {"model": model, "request": request})
        self.parent._add("model.response", self.span_id, self.parent._root_span, self.name, {"model": model, "response": response, "usage": usage or {}})

    def record_tool_call(self, tool_name: str, arguments: dict, result: Any = None, error: str | None = None):
        self.parent._add("tool.request", self.span_id, self.parent._root_span, self.name, {"tool_name": tool_name, "arguments": arguments})
        if error:
            self.parent._add("error", self.span_id, self.parent._root_span, self.name, {"error_type": "tool_error", "message": error, "tool_name": tool_name})
        else:
            self.parent._add("tool.response", self.span_id, self.parent._root_span, self.name, {"tool_name": tool_name, "result": result})

    def record_note(self, note: str, **kw):
        self.parent._add("note", self.span_id, self.parent._root_span, self.name, {"note": note, **kw})
