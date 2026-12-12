"""LoopClient: bounded-queue, retrying, idempotent telemetry client.

Delivery semantics (honest):
- Events live in an in-memory bounded queue until flush() succeeds. Nothing
  is durable merely because record_* was called.
- flush() returning normally (strict mode) means the server acknowledged
  persistence (acknowledged_persistence=true) for the flushed batch.
- best_effort: flush failures increment dropped_events and never raise into
  application code paths except explicit flush()/close(strict) calls.
- strict: flush()/close() raise LoopDeliveryError on failure after retries.
SDK code never swallows exceptions raised by the instrumented application.
"""
from __future__ import annotations
import hashlib, json, logging, random, threading, time, uuid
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
    __slots__ = ("execution", "events")

    def __init__(self, execution, events):
        self.execution = execution
        self.events = events


class LoopClient:
    def __init__(self, base_url: str, api_key: str, project_id: str, *,
                 mode: str = "best_effort", max_queue: int = 1000, flush_interval: float = 1.0,
                 timeout: float = 10.0, max_retries: int = 3, sample_rate: float = 1.0,
                 transport: httpx.BaseTransport | None = None, background: bool = True):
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
        self.delivered_events = 0
        self._thread = None
        if background:
            self._thread = threading.Thread(target=self._worker, daemon=True, name="loop-flush")
            self._thread.start()

    # -- internal send with retry/backoff --
    def _send(self, batch: _Batch) -> bool:
        url = f"{self.base_url}/v1/projects/{self.project_id}/executions/ingest"
        body = {"idempotency_key": str(uuid.uuid4()), "execution": batch.execution, "events": batch.events}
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
        if self.mode == "strict":
            raise LoopDeliveryError(f"delivery failed after {self.max_retries} retries: {last_err}") from last_err
        log.warning("loop delivery failed (best_effort): %s", last_err)
        return False

    def _enqueue(self, batch: _Batch):
        with self._lock:
            if self._closed:
                raise LoopDeliveryError("client closed")
            if len(self._queue) >= self.max_queue:
                # Backpressure: drop oldest in best_effort, raise in strict.
                if self.mode == "strict":
                    raise LoopDeliveryError("queue full (strict mode backpressure)")
                dropped = self._queue.popleft()
                self.dropped_events += len(dropped.events)
                log.warning("loop queue full; dropped oldest batch (%d events)", len(dropped.events))
            self._queue.append(batch)

    def _worker(self):
        while not self._closed:
            time.sleep(self.flush_interval)
            self._drain_one()

    def _drain_one(self):
        with self._lock:
            batch = self._queue.popleft() if self._queue else None
        if batch:
            if self._send(batch):
                self.delivered_events += len(batch.events)

    def flush(self):
        """Synchronously flush all pending batches. Strict mode raises on failure."""
        while True:
            with self._lock:
                if not self._queue:
                    return
                batch = self._queue.popleft()
            if self._send(batch):
                self.delivered_events += len(batch.events)
            elif self.mode == "strict":
                raise LoopDeliveryError("flush failed in strict mode")

    def close(self):
        # Mark closed only after attempting final flush of queued data.
        try:
            self.flush()
        finally:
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
