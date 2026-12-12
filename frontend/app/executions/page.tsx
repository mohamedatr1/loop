"use client";
import { useEffect, useState } from "react";
import { api, getProject } from "../../lib/api";

export default function Executions() {
  const [rows, setRows] = useState<any[]>([]);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState("");
  const [status, setStatus] = useState("");
  const [agent, setAgent] = useState("");
  const [offset, setOffset] = useState(0);

  async function load(off = offset) {
    const p = getProject();
    if (!p) { setErr("Set your API key and project ID on the Overview page first."); return; }
    try {
      const q = new URLSearchParams({ limit: "50", offset: String(off) });
      if (status) q.set("status", status);
      if (agent) q.set("agent_name", agent);
      const d = await api(`/v1/projects/${p}/executions?${q}`);
      setRows(d.executions); setTotal(d.total); setErr("");
    } catch (e: any) { setErr(String(e.message || e)); }
  }
  useEffect(() => { load(0); }, [status, agent]);

  return (
    <div>
      <h1>Executions</h1>
      <div className="sub">{total} recorded execution(s) in this project. Open one for the full trace timeline.</div>
      {err && <div className="card err">{err}</div>}
      <div className="card row">
        <label htmlFor="st" style={{ margin: 0 }}>Status</label>
        <select id="st" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">any</option><option>running</option><option>finished</option><option>error</option>
        </select>
        <label htmlFor="ag" style={{ margin: 0 }}>Agent</label>
        <input id="ag" value={agent} onChange={(e) => setAgent(e.target.value)} placeholder="agent name" />
      </div>
      <div className="card">
        {rows.length === 0 ? <p className="muted">No executions match. Empty is a real state — ingest via the SDK to populate.</p> : (
          <table><thead><tr><th>Execution</th><th>Agent</th><th>Model</th><th>Status</th><th>Duration</th><th>Tokens</th><th>Cost (est.)</th></tr></thead>
          <tbody>{rows.map((e) => (
            <tr key={e.id}>
              <td><a href={`/executions/${e.id}`}>{e.external_id || e.id.slice(0, 8)}</a></td>
              <td>{e.agent_name || "-"} {e.agent_version ? `v${e.agent_version}` : ""}</td>
              <td>{e.model || "-"}</td>
              <td><span className={`badge ${e.status === "error" ? "bad" : e.status === "finished" ? "ok" : ""}`}>{e.status}</span></td>
              <td>{e.duration_ms != null ? `${Math.round(e.duration_ms)} ms` : "-"}</td>
              <td>{e.total_tokens ?? "-"}</td>
              <td>{e.total_cost_usd != null ? `$${Number(e.total_cost_usd).toFixed(4)}` : "—"}</td>
            </tr>))}</tbody></table>
        )}
        <div className="row" style={{ marginTop: 10 }}>
          <button className="ghost" disabled={offset === 0} onClick={() => { const o = Math.max(0, offset - 50); setOffset(o); load(o); }}>← Prev</button>
          <button className="ghost" disabled={offset + 50 >= total} onClick={() => { const o = offset + 50; setOffset(o); load(o); }}>Next →</button>
          <span className="muted">offset {offset} / {total}</span>
        </div>
      </div>
    </div>
  );
}
