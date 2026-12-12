# loop-sdk (TypeScript)

Record AI-agent executions in Loop from Node/TypeScript apps.

```ts
import { LoopClient } from "loop-sdk";

const client = new LoopClient({
  baseUrl: "http://localhost:8000",
  apiKey: process.env.LOOP_API_KEY!,
  projectId: process.env.LOOP_PROJECT_ID!,
  mode: "strict",
});

const answer = await client.execution("support-flow", { model: "gpt-4o-mini" }, async (ctx) => {
  return ctx.span("answer", async (span) => {
    const res = await callMyModel();
    span.recordModelCall("gpt-4o-mini", { messages: 1 }, { content: res.text }, res.usage);
    span.recordToolCall("refund_lookup", { order: "A-1" }, { status: "refunded" });
    return res.text;
  });
});
await client.close();
```

Semantics match the Python SDK: bounded queue, retries with backoff,
idempotent events, app exceptions recorded and re-thrown, events durable
only after server acknowledgement in strict mode.

Build/test: `npm install && npm test` (compiles with tsc, runs node:test).
