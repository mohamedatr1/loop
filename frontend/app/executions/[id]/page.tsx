"use client";
import { useEffect, useState } from "react";
import { api, getProject } from "../../../lib/api";

const KIND: Record<string, string> = {
  "execution.start": "accent", "execution.finish": "accent", "model.request": "", "model.response": "",
  "tool.request": "accent", "tool.response": "ok", error: "bad", retry: "bad", "span.start": "", "span.finish": "", note: "",
};

export default function TraceDetail({ params }: { params: { id: string } }) {
  const [ex, setEx] = useState<any>(null);
  const [events, setEvents] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [replayMsg, setReplayMsg] = useState("");

  async function load() {
    const p = getProject();
    try {
      setEx(await api(`/v1/projects/${p}/executions/${params.id}`));
      const ev = await api(`/v1/projects/${p}/executions/${params.id}/events?limit=1000`);
      setEvents(ev.events);
    } catch (e: any) { setErr(String(e.message || e)); }
  }
  useEffect(() => { load(); }, []);

  async function replay(mode: string) {
    const p = getProject();
    try {
      const r = await api(`/v1/projects/${p}/replays`, {
        method: "POST",
        body: JSON.stringify({ execution_id: params.id, mode, approved: mode === "live", config: { tool_allowlist: [] } }),
      });
      setReplayMsg(JSON.stringify(r.result, null, 2));
    } catch (e: any) { setReplayMsg(`Replay refused: ${e.message}`); }
  }

  if (err) return <div><h1>Trace detail</h1><div className="card err">{err}</div></div>;
  if (!ex) return <div><h1>Trace detail</h1><p className="muted">Loading…</p></div>;

  return (
    <div>
      <h1>{ex.agent_name || "Execution"} <span className="badge">{ex.status}</span></h1>
      <div className="sub">{ex.external_id} · model {ex.model || "-"} · env {ex.environment_name || "-"} · {ex.event_count} events · duration {ex.duration_ms != null ? `${Math.round(ex.duration_ms)} ms` : "-"}</div>

      <div className="grid">
        <div className="card"><div className="muted">Tokens</div><div className="stat">{ex.total_tokens ?? "-"}</div></div>
        <div className="card"><div className="muted">Cost {ex.cost_estimated ? "(estimated from pricing table)" : ""}</div><div className="stat">{ex.total_cost_usd != null ? `$${Number(ex.total_cost_usd).toFixed(4)}` : "unknown"}</div></div>
        <div className="card"><div className="muted">Spans</div><div className="stat">{(ex.spans || []).length}</div></div>
      </div>

      <div className="card">
        <strong>Timeline (recorded order — sequence_no)</strong>
        <table><thead><tr><th>#</th><th>Type</th><th>Name</th><th>Span</th><th>Payload</th></tr></thead>
        <tbody>{events.map((e) => (
          <tr key={e.id}>
            <td className="muted">{e.sequence_no}</td>
            <td><span className={`badge ${KIND[e.type] || ""}`}>{e.type}</span></td>
            <td>{e.name || "-"}</td>
            <td className="muted">{e.span_id || "-"}</td>
            <td><pre style={{ margin: 0, maxHeight: 160 }}>{JSON.stringify(e.payload, null, 1)}</pre></td>
          </tr>))}</tbody></table>
        {events.length === 0 && <p className="muted">No events recorded for this execution.</p>}
      </div>

      <div className="card">
        <strong>Replay</strong>
        <p className="muted">Recorded replay reconstructs from stored events with zero external side effects. Live replay simulates with tools mocked unless allowlisted and requires approval.</p>
        <div className="row">
          <button onClick={() => replay("recorded")}>Recorded replay</button>
          <button className="danger" onClick={() => replay("live")}>Live (approved, mocked tools)</button>
        </div>
        {replayMsg && <pre>{replayMsg}</pre>}
      </div>

      {ex.output != null && <div className="card"><strong>Output</strong><pre>{JSON.stringify(ex.output, null, 2)}</pre></div>}
      {ex.error && <div className="card"><strong>Error</strong><pre>{JSON.stringify(ex.error, null, 2)}</pre></div>}
    </div>
  );
}
