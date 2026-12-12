"use client";
import { useEffect, useState } from "react";
import { api, getProject } from "../../../lib/api";

const KIND: Record<string, string> = {
  "execution.start": "solid", "execution.finish": "solid",
  "model.request": "plain", "model.response": "plain",
  "tool.request": "strong", "tool.response": "plain",
  error: "strong", retry: "strong",
  "span.start": "plain", "span.finish": "plain", note: "plain",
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

  if (err) return (<div><a className="back-link" href="/executions">← All executions</a><div className="notice"><strong>Error.</strong> {err}</div></div>);
  if (!ex) return (<div><a className="back-link" href="/executions">← All executions</a><p className="muted">Loading execution…</p></div>);

  return (
    <div>
      <a className="back-link" href="/executions">← All executions</a>
      <div className="page-head">
        <div>
          <h1 className="page-title">{ex.agent_name || "Execution"} <span className={`badge ${ex.status === "error" ? "strong" : ex.status === "finished" ? "solid" : "plain"}`} style={{ verticalAlign: "middle" }}>{ex.status}</span></h1>
          <p className="page-desc mono">{ex.external_id}</p>
        </div>
        <div className="page-actions row">
          <button className="btn secondary" onClick={async () => {
            const p = getProject();
            try {
              const r = await api(`/v1/projects/${p}/executions/${params.id}/promote`, { method: "POST", body: "{}" });
              setReplayMsg(`Promoted to dataset "${r.dataset_name}" v${r.version_no} as case "${r.case_key}". Open Datasets to see it, or run it from Evaluations.`);
            } catch (e: any) { setReplayMsg(`Promote failed: ${e.message}`); }
          }}>Promote to dataset</button>
          <button className="btn secondary" onClick={() => replay("recorded")}>Recorded replay</button>
          <button className="btn danger" onClick={() => replay("live")}>Live rerun (mocked tools)</button>
        </div>
      </div>

      <div className="statstrip">
        <div><div className="stat-label">Model</div><div className="stat-value" style={{ fontSize: 14 }}>{ex.model || "—"}</div><div className="stat-note">Environment {ex.environment_name || "—"}</div></div>
        <div><div className="stat-label">Duration</div><div className="stat-value">{ex.duration_ms != null ? `${Math.round(ex.duration_ms)} ms` : "—"}</div><div className="stat-note">Wall-clock</div></div>
        <div><div className="stat-label">Tokens</div><div className="stat-value">{ex.total_tokens ?? "—"}</div><div className="stat-note">Provider-reported</div></div>
        <div><div className="stat-label">Cost</div><div className="stat-value">{ex.total_cost_usd != null ? `$${Number(ex.total_cost_usd).toFixed(4)}` : "—"}</div><div className="stat-note">{ex.cost_estimated ? "Estimated from pricing table" : ex.total_cost_usd != null ? "Provider-reported" : "No pricing available"}</div></div>
        <div><div className="stat-label">Spans / events</div><div className="stat-value">{(ex.spans || []).length} / {ex.event_count}</div><div className="stat-note">Nested structure preserved</div></div>
      </div>

      {replayMsg && (<section className="section"><div className="section-head"><div className="section-title">Replay result</div></div><pre>{replayMsg}</pre></section>)}

      <section className="section">
        <div className="section-head">
          <div><div className="section-title">Timeline</div><div className="section-desc">Events in recorded sequence order. Application, model, tool, and error events are distinguished by type.</div></div>
        </div>
        <div className="box box-flush">
          {events.length === 0 ? (
            <div className="empty"><strong>No events recorded.</strong>This execution has no recorded events.</div>
          ) : (
            <div className="tablewrap">
              <table>
                <thead><tr><th style={{ width: 44 }}>Seq</th><th>Type</th><th>Name</th><th>Span</th><th>Payload</th></tr></thead>
                <tbody>{events.map((e) => (
                  <tr key={e.id}>
                    <td className="timeline-seq">{e.sequence_no}</td>
                    <td><span className={`badge ${KIND[e.type] || "plain"}`}>{e.type}</span></td>
                    <td>{e.name || "—"}</td>
                    <td className="mono muted">{e.span_id || "—"}</td>
                    <td style={{ minWidth: 300 }}><pre style={{ maxHeight: 180 }}>{JSON.stringify(e.payload, null, 1)}</pre></td>
                  </tr>))}</tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      <section className="section">
        <div className="section-head"><div className="section-title">Spans</div></div>
        <div className="box box-flush">
          {(ex.spans || []).length === 0 ? (
            <div className="empty">No spans recorded.</div>
          ) : (
            <div className="tablewrap"><table>
              <thead><tr><th>Span</th><th>Parent</th><th>Name</th><th>Kind</th><th>Status</th></tr></thead>
              <tbody>{ex.spans.map((s: any, i: number) => (
                <tr key={s.span_id + i}><td className="mono">{s.span_id}</td><td className="mono muted">{s.parent_span_id || "—"}</td><td>{s.name || "—"}</td><td>{s.kind || "—"}</td><td>{s.status || "—"}</td></tr>
              ))}</tbody>
            </table></div>
          )}
        </div>
      </section>

      {ex.output != null && (
        <section className="section">
          <div className="section-head"><div className="section-title">Output</div></div>
          <pre>{JSON.stringify(ex.output, null, 2)}</pre>
        </section>
      )}
      {ex.error && (
        <section className="section">
          <div className="section-head"><div className="section-title">Error</div></div>
          <pre>{JSON.stringify(ex.error, null, 2)}</pre>
        </section>
      )}
    </div>
  );
}
