import { test } from "node:test";
import assert from "node:assert/strict";
import { LoopClient, LoopDeliveryError } from "../dist/index.js";

function okFetch(captured) {
  return async (url, init) => {
    captured.push(JSON.parse(init.body));
    return { status: 200, json: async () => ({ acknowledged_persistence: true, accepted: 1 }) };
  };
}

test("execution records events and flush delivers", async () => {
  const cap = [];
  const client = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", fetchFn: okFetch(cap), maxRetries: 0,
  });
  const out = await client.execution("agent", { model: "m" }, async (ctx) => {
    await ctx.span("answer", async (span) => {
      span.recordModelCall("m", { prompt: "hi" }, { content: "hello" }, { total_tokens: 9 });
      span.recordToolCall("search", { q: "x" }, { hits: 1 });
    });
    return "hello";
  });
  await client.close();
  assert.equal(out, "hello");
  assert.equal(cap.length, 1);
  const types = cap[0].events.map((e) => e.type);
  assert.ok(types.includes("model.response") && types.includes("tool.request"));
  assert.equal(types[types.length - 1], "execution.finish");
  assert.equal(cap[0].events[cap[0].events.length - 1].payload.output, "hello");
  assert.ok(client.deliveredEvents >= 5);
});

test("app exception propagates and is recorded", async () => {
  const cap = [];
  const client = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", fetchFn: okFetch(cap), maxRetries: 0,
  });
  await assert.rejects(
    client.execution("agent", {}, async () => { throw new TypeError("boom"); }),
    TypeError,
  );
  await client.flush();
  const types = cap[0].events.map((e) => e.type);
  assert.ok(types.includes("error"));
});

test("best_effort flush never throws on delivery failure", async () => {
  const client = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "best_effort", maxRetries: 0,
    fetchFn: async () => { throw new Error("down"); },
  });
  await client.execution("agent", {}, async () => "fine");
  await client.flush(); // must not throw
  assert.equal(client.deliveredEvents, 0);
});

test("strict flush throws LoopDeliveryError on failure", async () => {
  const client = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", maxRetries: 0,
    fetchFn: async () => ({ status: 500, json: async () => ({}) }),
  });
  await client.execution("agent", {}, async () => "x");
  await assert.rejects(client.flush(), LoopDeliveryError);
});

test("stable idempotency key across retries", async () => {
  const keys = [];
  let n = 0;
  const client = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", maxRetries: 5,
    fetchFn: async (_url, init) => {
      keys.push(JSON.parse(init.body).idempotency_key);
      n += 1;
      if (n < 3) return { status: 500, json: async () => ({}) };
      return { status: 200, json: async () => ({ acknowledged_persistence: true }) };
    },
  });
  await client.execution("agent", {}, async () => "x");
  await client.flush();
  assert.equal(keys.length, 3);
  assert.equal(new Set(keys).size, 1);
  assert.ok(keys[0].length >= 8);
});

test("strict retains batch on failure, delivers later", async () => {
  let fail = true;
  const client = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", maxRetries: 0,
    fetchFn: async () => fail
      ? { status: 500, json: async () => ({}) }
      : { status: 200, json: async () => ({ acknowledged_persistence: true }) },
  });
  await client.execution("agent", {}, async () => "kept");
  await assert.rejects(client.flush(), LoopDeliveryError);
  assert.equal(client.deliveredEvents, 0);
  fail = false;
  await client.flush();
  assert.ok(client.deliveredEvents >= 2);
  await client.close();
});

test("best_effort drop counters are honest", async () => {
  const client = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "best_effort", maxRetries: 0,
    fetchFn: async () => { throw new Error("down"); },
  });
  await client.execution("agent", {}, async (ctx) => {
    ctx.recordToolCall("search", { q: "x" }, { hits: 1 });
    return "fine";
  });
  await client.flush(); // must not throw
  assert.equal(client.deliveredEvents, 0);
  assert.equal(client.droppedBatches, 1);
  assert.ok(client.droppedEvents >= 3);
  assert.ok(client.lastDeliveryError);
});

test("spool recovery: new client delivers spooled batch with same ID", async () => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const path = await import("node:path");
  const spool = fs.mkdtempSync(path.join(os.tmpdir(), "loop-spool-"));
  const failing = async () => { throw new Error("down"); };
  const c1 = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", maxRetries: 0, fetchFn: failing, spoolDir: spool,
  });
  await c1.execution("agent", {}, async (ctx) => { ctx.recordToolCall("t", { a: 1 }, { ok: 1 }); return "v"; });
  await assert.rejects(c1.flush(), LoopDeliveryError);
  const files = fs.readdirSync(spool).filter((f) => f.endsWith(".json"));
  assert.equal(files.length, 1);
  const batchId = files[0].slice(0, -5);
  const cap = [];
  const c2 = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", maxRetries: 0, spoolDir: spool,
    fetchFn: async (_u, init) => { cap.push(JSON.parse(init.body)); return { status: 200, json: async () => ({ acknowledged_persistence: true }) }; },
  });
  await c2.flush();
  assert.equal(cap[0].idempotency_key, batchId);
  assert.equal(fs.readdirSync(spool).filter((f) => f.endsWith(".json")).length, 0);
});

test("spool survives process kill (child exits hard)", async () => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const path = await import("node:path");
  const { spawnSync } = await import("node:child_process");
  const { pathToFileURL } = await import("node:url");
  const spool = fs.mkdtempSync(path.join(os.tmpdir(), "loop-spool-kill-"));
  const distUrl = new URL("../dist/index.js", import.meta.url).href;
  const child = path.join(spool, "child.mjs");
  fs.writeFileSync(child, `
    import { LoopClient } from ${JSON.stringify(distUrl)};
    const c = new LoopClient({ baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
      mode: "strict", maxRetries: 0, spoolDir: ${JSON.stringify(spool)},
      fetchFn: async () => { throw new Error("down"); } });
    await c.execution("agent", {}, async () => "survive");
    process.stdout.write("QUEUED\\n");
    process.exit(7); // hard kill: no cleanup handlers
  `);
  const proc = spawnSync(process.execPath, [child], { encoding: "utf-8", timeout: 30000 });
  assert.equal(proc.status, 7, proc.stderr);
  const files = fs.readdirSync(spool).filter((f) => f.endsWith(".json"));
  assert.equal(files.length, 1);
  const cap = [];
  const c2 = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", maxRetries: 0, spoolDir: spool,
    fetchFn: async (_u, init) => { cap.push(JSON.parse(init.body)); return { status: 200, json: async () => ({ acknowledged_persistence: true }) }; },
  });
  await c2.flush();
  assert.equal(cap[0].idempotency_key, files[0].slice(0, -5));
});

test("corrupt spool file is preserved and counted", async () => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const path = await import("node:path");
  const spool = fs.mkdtempSync(path.join(os.tmpdir(), "loop-spool-corrupt-"));
  fs.writeFileSync(path.join(spool, "deadbeef.json"), "{not json");
  const c = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "strict", spoolDir: spool,
    fetchFn: async () => ({ status: 200, json: async () => ({ acknowledged_persistence: true }) }),
  });
  assert.equal(c.spoolCorruptCount, 1);
  assert.ok(fs.existsSync(path.join(spool, "corrupt")));
  assert.equal(fs.readdirSync(path.join(spool, "corrupt")).length, 1);
});

test("bounded queue drops oldest in best_effort", async () => {
  const cap = [];
  const client = new LoopClient({
    baseUrl: "http://loop.test", apiKey: "lp_x", projectId: "p1",
    mode: "best_effort", maxQueue: 1, maxRetries: 0, fetchFn: okFetch(cap),
  });
  await client.execution("a1", {}, async () => 1);
  await client.execution("a2", {}, async () => 2);
  assert.ok(client.droppedEvents > 0);
  await client.close();
});
