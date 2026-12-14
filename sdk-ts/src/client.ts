/**
 * Loop TypeScript SDK.
 *
 * Delivery semantics (explicit; mirrors the Python SDK):
 * 1. Queued locally — in a bounded in-memory queue. Nothing is durable
 *    merely because a record call happened.
 * 2. Sent to the server — an HTTP attempt (retried with backoff).
 * 3. Acknowledged as persisted — only when the server confirms
 *    acknowledged_persistence=true after its transactional commit.
 *    Only then is a batch removed from the queue.
 *
 * - Stable batch identity: each batch gets a batchId at enqueue time,
 *   reused as the ingestion idempotency_key on every retry. The server
 *   deduplicates by client_event_id, so re-delivery cannot duplicate
 *   persisted events. Exactly-once is NOT claimed.
 * - strict: a batch is never discarded before acknowledgement. flush()
 *   and close() throw on failure and the batch stays queued. Durability
 *   depends on environment: in Node.js, set `spoolDir` for a crash-safe
 *   on-disk spool (fsync + recovery, parity with the Python SDK). Without
 *   spoolDir — and always in browsers, which have no fs spool — strict
 *   delivery is in-memory retention only: a process kill loses queued
 *   batches (documented narrower contract).
 * - best_effort: exhausted batches are dropped only by the documented
 *   policy, counted in droppedEvents/droppedBatches with
 *   lastDeliveryError as the reason. Dropped data is never reported
 *   as delivered.
 */

export type DeliveryMode = "best_effort" | "strict";

export interface LoopClientOptions {
  baseUrl: string;
  apiKey: string;
  projectId: string;
  mode?: DeliveryMode;
  maxQueue?: number;
  timeoutMs?: number;
  maxRetries?: number;
  fetchFn?: typeof fetch;
  /**
   * Persistent spool directory (Node.js only). When set, every batch is
   * written atomically (0600, file fsync + best-effort directory fsync,
   * rename) BEFORE queueing and deleted only after server
   * acknowledgement; a new client with the same directory recovers
   * pending batches with their stable batchIds — crash-safe, mirroring
   * the Python SDK's spool_dir. Without spoolDir (and in browsers),
   * strict delivery is in-memory retention only — a process kill loses
   * queued batches (narrower contract, documented).
   */
  spoolDir?: string;
  maxSpoolBytes?: number;
}

interface Batch {
  /** Stable identity created once per batch; reused as the ingestion
   *  idempotency_key across every retry/requeue (never regenerated). */
  batchId: string;
  execution: Record<string, unknown>;
  events: LoopEvent[];
  attempts: number;
  spoolPath?: string;
  spoolBytes?: number;
}

export interface LoopEvent {
  client_event_id: string;
  sequence_no: number;
  type: string;
  span_id?: string;
  parent_span_id?: string;
  name?: string;
  payload: Record<string, unknown>;
  schema_version: 1;
}

export class LoopDeliveryError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "LoopDeliveryError";
  }
}

function uuid(): string {
  const c = (globalThis as unknown as { crypto?: { randomUUID?: () => string } }).crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  return `id-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class LoopClient {
  readonly mode: DeliveryMode;
  deliveredEvents = 0;
  droppedEvents = 0;
  droppedBatches = 0;
  lastDeliveryError: string | null = null;
  spoolCorruptCount = 0;
  private queue: Batch[] = [];
  private readonly maxQueue: number;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly fetchFn: typeof fetch;
  private readonly spoolDir?: string;
  private readonly maxSpoolBytes: number;
  private spoolBytes = 0;
  private closed = false;

  constructor(private readonly opts: LoopClientOptions) {
    this.mode = opts.mode ?? "best_effort";
    this.maxQueue = Math.max(1, opts.maxQueue ?? 1000);
    this.timeoutMs = opts.timeoutMs ?? 10_000;
    this.maxRetries = opts.maxRetries ?? 3;
    this.fetchFn = opts.fetchFn ?? fetch;
    this.spoolDir = opts.spoolDir;
    this.maxSpoolBytes = opts.maxSpoolBytes ?? 64 * 1024 * 1024;
    if (this.spoolDir) this.recoverSpool();
  }

  private recoverSpool(): void {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const fs = require("node:fs") as typeof import("node:fs");
    const path = require("node:path") as typeof import("node:path");
    fs.mkdirSync(this.spoolDir!, { recursive: true, mode: 0o700 });
    const names = fs.readdirSync(this.spoolDir!)
      .filter((n) => n.endsWith(".json"))
      .sort();
    for (const name of names) {
      const full = path.join(this.spoolDir!, name);
      try {
        const raw = fs.readFileSync(full);
        const obj = JSON.parse(raw.toString("utf-8")) as Batch;
        if (!obj.batchId || `${obj.batchId}.json` !== name || !obj.execution || !Array.isArray(obj.events)) {
          throw new Error("spool schema mismatch");
        }
        const batch: Batch = { batchId: obj.batchId, execution: obj.execution, events: obj.events, attempts: 0, spoolPath: full, spoolBytes: raw.length };
        this.spoolBytes += raw.length;
        this.queue.push(batch);
      } catch {
        const corruptDir = path.join(this.spoolDir!, "corrupt");
        fs.mkdirSync(corruptDir, { recursive: true, mode: 0o700 });
        try { fs.renameSync(full, path.join(corruptDir, `${name}.corrupt-${Date.now()}`)); } catch { /* preserve best-effort */ }
        this.spoolCorruptCount += 1;
      }
    }
  }

  private spoolWrite(batch: Batch): void {
    if (!this.spoolDir) return;
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const fs = require("node:fs") as typeof import("node:fs");
    const path = require("node:path") as typeof import("node:path");
    const payload = Buffer.from(JSON.stringify({ batchId: batch.batchId, execution: batch.execution, events: batch.events }));
    if (this.spoolBytes + payload.length > this.maxSpoolBytes) {
      throw new LoopDeliveryError("spool quota exceeded (backpressure; nothing dropped)");
    }
    const final = path.join(this.spoolDir, `${batch.batchId}.json`);
    const tmp = `${final}.tmp-${process.pid}`;
    const fd = fs.openSync(tmp, "w", 0o600);
    try {
      fs.writeSync(fd, payload);
      fs.fsyncSync(fd); // file content durable before rename
    } finally {
      fs.closeSync(fd);
    }
    fs.renameSync(tmp, final);
    try { // directory entry durability (best-effort: unsupported on some platforms)
      const dfd = fs.openSync(this.spoolDir, "r");
      try { fs.fsyncSync(dfd); } finally { fs.closeSync(dfd); }
    } catch { /* Windows may not allow fsync on directories */ }
    batch.spoolPath = final;
    batch.spoolBytes = payload.length;
    this.spoolBytes += payload.length;
  }

  private spoolRemove(batch: Batch): void {
    if (!batch.spoolPath) return;
    try {
      // eslint-disable-next-line @typescript-eslint/no-var-requires
      const fs = require("node:fs") as typeof import("node:fs");
      fs.unlinkSync(batch.spoolPath);
      this.spoolBytes = Math.max(0, this.spoolBytes - (batch.spoolBytes ?? 0));
    } catch { /* already gone */ }
    batch.spoolPath = undefined;
  }

  private enqueue(batch: Batch): void {
    if (this.closed) throw new LoopDeliveryError("client closed");
    if (this.queue.length >= this.maxQueue) {
      if (this.mode === "strict") throw new LoopDeliveryError("queue full (strict mode backpressure)");
      const dropped = this.queue.shift()!;
      this.droppedEvents += dropped.events.length;
      this.droppedBatches += 1;
      this.lastDeliveryError = "queue saturation (best_effort policy)";
      this.spoolRemove(dropped);
    }
    if (this.spoolDir) {
      try {
        this.spoolWrite(batch);
      } catch (e) {
        if (this.mode === "strict") throw e;
        // best_effort + spool full: drop oldest queued batch, then retry once
        if (this.queue.length > 0) {
          const oldest = this.queue.shift()!;
          this.dropBatch(oldest, "spool quota (best_effort policy)");
          this.spoolRemove(oldest);
          this.spoolWrite(batch);
        } else {
          throw e;
        }
      }
    }
    this.queue.push(batch);
  }

  private dropBatch(batch: Batch, reason: string): void {
    this.droppedEvents += batch.events.length;
    this.droppedBatches += 1;
    this.lastDeliveryError = reason;
    this.spoolRemove(batch);
  }

  private async send(batch: Batch): Promise<boolean> {
    const url = `${this.opts.baseUrl.replace(/\/$/, "")}/v1/projects/${this.opts.projectId}/executions/ingest`;
    const body = JSON.stringify({
      idempotency_key: batch.batchId,
      execution: batch.execution,
      events: batch.events,
    });
    let lastErr: unknown = null;
    for (let attempt = 0; attempt <= this.maxRetries; attempt++) {
      try {
        const res = await this.fetchFn(url, {
          method: "POST",
          headers: { Authorization: `Bearer ${this.opts.apiKey}`, "Content-Type": "application/json" },
          body,
          signal: AbortSignal.timeout(this.timeoutMs),
        });
        if (res.status === 200) {
          const data = (await res.json()) as { acknowledged_persistence?: boolean };
          if (data.acknowledged_persistence) return true;
          lastErr = new LoopDeliveryError(`unexpected response: ${JSON.stringify(data)}`);
        } else {
          lastErr = new LoopDeliveryError(`HTTP ${res.status}`);
          if (res.status < 500 && res.status !== 408 && res.status !== 429) break;
        }
      } catch (e) {
        lastErr = e;
      }
      if (attempt < this.maxRetries) await sleep(Math.min(1000, 100 * 2 ** attempt) + Math.random() * 50);
    }
    this.lastDeliveryError = String(lastErr);
    if (this.mode === "strict") {
      throw new LoopDeliveryError(`delivery failed after ${this.maxRetries} retries: ${String(lastErr)}`);
    }
    return false;
  }

  /**
   * Deliver from the head of the queue. A batch is removed ONLY after the
   * server acknowledges persistence. Strict: on failure the batch stays
   * queued and flush() throws. Best-effort: exhausted batches are dropped
   * with counters (never reported as delivered).
   */
  async flush(): Promise<void> {
    while (this.queue.length > 0) {
      const batch = this.queue[0];
      batch.attempts += 1;
      let ok = false;
      try {
        ok = await this.send(batch);
      } catch (e) {
        if (this.mode === "strict") {
          throw new LoopDeliveryError(`flush failed; batch ${batch.batchId} retained in queue: ${e instanceof Error ? e.message : String(e)}`);
        }
        ok = false;
      }
      if (ok) {
        this.queue.shift();
        this.deliveredEvents += batch.events.length;
        this.spoolRemove(batch); // deleted ONLY after acknowledgement
      } else if (this.mode === "strict") {
        throw new LoopDeliveryError(`flush failed; batch ${batch.batchId} retained ${this.spoolDir ? "in on-disk spool" : "in in-memory queue (no spoolDir configured)"} for retry (acknowledgement not received)`);
      } else {
        this.queue.shift();
        this.dropBatch(batch, this.lastDeliveryError || "delivery failed");
      }
    }
  }

  /** Strict: a failed flush throws and the client stays OPEN (batches
   *  retained) so close() can be retried. Best-effort never throws. */
  async close(): Promise<void> {
    await this.flush();
    this.closed = true;
  }

  /**
   * Run an instrumented unit of work. Exceptions from `fn` are recorded as
   * error events and re-thrown unchanged — the SDK never swallows app errors.
   */
  async execution<T>(
    name: string,
    opts: { model?: string; environment?: string; agentVersion?: string; input?: unknown; externalId?: string },
    fn: (ctx: ExecutionContext) => Promise<T>,
  ): Promise<T> {
    const ctx = new ExecutionContext(this, name, opts);
    ctx.begin();
    const started = Date.now();
    try {
      const result = await fn(ctx);
      ctx.finish("finished", Date.now() - started, await resultOutput(ctx, result));
      ctx.enqueueBatch();
      return result;
    } catch (e) {
      ctx.recordError(e instanceof Error ? e.name : "Error", e instanceof Error ? e.message : String(e));
      ctx.finish("error", Date.now() - started, undefined, e);
      ctx.enqueueBatch();
      throw e;
    }
  }
}

async function resultOutput(_ctx: ExecutionContext, result: unknown): Promise<unknown> {
  return result;
}

export class ExecutionContext {
  output: unknown;
  private seq = 0;
  private events: LoopEvent[] = [];
  private readonly rootSpan = uuid().slice(0, 16);

  constructor(
    private readonly client: LoopClient,
    private readonly name: string,
    private readonly opts: { model?: string; environment?: string; agentVersion?: string; input?: unknown; externalId?: string },
  ) {}

  get externalId(): string {
    return this.opts.externalId ?? `exec-${uuid()}`;
  }

  begin(): void {
    this.add("execution.start", this.rootSpan, undefined, this.name, {
      agent_name: this.name,
      model: this.opts.model,
      agent_version: this.opts.agentVersion,
    });
  }

  finish(status: string, durationMs: number, output?: unknown, error?: unknown): void {
    this.add("execution.finish", this.rootSpan, undefined, this.name, {
      status,
      duration_ms: durationMs,
      output: output !== undefined ? output : this.output,
      error: error
        ? { type: error instanceof Error ? error.name : "Error", message: error instanceof Error ? error.message : String(error) }
        : undefined,
    });
  }

  enqueueBatch(): void {
    (this.client as unknown as { enqueue(b: Batch): void }).enqueue({
      batchId: uuid(),
      attempts: 0,
      execution: {
        external_id: this.externalId,
        agent_name: this.name,
        model: this.opts.model,
        environment_name: this.opts.environment ?? "dev",
        agent_version: this.opts.agentVersion,
        input: this.opts.input,
      },
      events: [...this.events],
    });
  }

  private add(type: string, spanId: string, parent: string | undefined, name: string | undefined, payload: Record<string, unknown>): void {
    this.seq += 1;
    this.events.push({
      client_event_id: uuid(),
      sequence_no: this.seq,
      type,
      span_id: spanId,
      parent_span_id: parent,
      name,
      payload,
      schema_version: 1,
    });
  }

  recordModelCall(model: string, request: unknown, response: unknown, usage?: Record<string, unknown>, spanId?: string): void {
    const s = spanId ?? this.rootSpan;
    this.add("model.request", s, this.rootSpan, this.name, { model, request: request as Record<string, unknown> });
    this.add("model.response", s, this.rootSpan, this.name, { model, response: response as Record<string, unknown>, usage: usage ?? {} });
  }

  recordToolCall(toolName: string, args: Record<string, unknown>, result?: unknown, spanId?: string): void {
    const s = spanId ?? this.rootSpan;
    this.add("tool.request", s, this.rootSpan, toolName, { tool_name: toolName, arguments: args });
    this.add("tool.response", s, this.rootSpan, toolName, { tool_name: toolName, result: result as Record<string, unknown> });
  }

  recordError(errorType: string, message: string): void {
    this.add("error", this.rootSpan, undefined, this.name, { error_type: errorType, message });
  }

  recordNote(note: string, extra?: Record<string, unknown>): void {
    this.add("note", this.rootSpan, undefined, this.name, { note, ...(extra ?? {}) });
  }

  async span<T>(name: string, fn: (span: SpanContext) => Promise<T>): Promise<T> {
    const span = new SpanContext(this, name);
    span.begin();
    try {
      return await fn(span);
    } finally {
      span.end();
    }
  }

  addSpanEvent(type: string, spanId: string, parent: string, name: string, payload: Record<string, unknown>): void {
    this.add(type, spanId, parent, name, payload);
  }
}

export class SpanContext {
  readonly spanId = uuid().slice(0, 16);
  constructor(private readonly ctx: ExecutionContext, private readonly name: string) {}
  begin(): void {
    this.ctx.addSpanEvent("span.start", this.spanId, "", this.name, { name: this.name });
  }
  end(): void {
    this.ctx.addSpanEvent("span.finish", this.spanId, "", this.name, { status: "finished" });
  }
  recordModelCall(model: string, request: unknown, response: unknown, usage?: Record<string, unknown>): void {
    this.ctx.recordModelCall(model, request, response, usage, this.spanId);
  }
  recordToolCall(toolName: string, args: Record<string, unknown>, result?: unknown): void {
    this.ctx.recordToolCall(toolName, args, result, this.spanId);
  }
  recordNote(note: string, extra?: Record<string, unknown>): void {
    this.ctx.addSpanEvent("note", this.spanId, "", this.name, { note, ...(extra ?? {}) });
  }
}
