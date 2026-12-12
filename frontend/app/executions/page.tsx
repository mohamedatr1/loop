"use client";
import { useEffect, useState } from "react";
import { api, getProject } from "../../lib/api";

export default function Executions() {
  const [rows, setRows] = useState<any[]>([]);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState("");
  const [status, setStatus] = useState("");
  const [agent, setAgent] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);

  async function load(off = offset) {
    const p = getProject();
    if (!p) { setErr("Connect on the Overview page first (API key + project ID)."); return; }
    try {
      const q = new URLSearchParams({ limit: "50", offset: String(off) });
      if (status) q.set("status", status);
      if (agent) q.set("agent_name", agent);
      if (search) q.set("q", search);
      const d = await api(`/v1/projects/${p}/executions?${q}`);
      setRows(d.executions); setTotal(d.total); setErr("");
    } catch (e: any) { setErr(String(e.message || e)); }
  }
  useEffect(() => { load(0); }, [status, agent, search]);

  return (
    <div>
      <div className="page-head">
        <div>
          <h1 className="page-title">Executions</h1>
          <p className="page-desc">{total} recorded execution{total === 1 ? "" : "s"} in this project. Select one to inspect its full trace.</p>
        </div>
      </div>

      {err && <div className="notice"><strong>Error.</strong> {err}</div>}

      <div className="filterbar">
        <div className="field">
          <label htmlFor="st">Status</label>
          <select id="st" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Any status</option><option value="running">Running</option><option value="finished">Finished</option><option value="error">Error</option>
          </select>
        </div>
        <div className="field" style={{ minWidth: 220 }}>
          <label htmlFor="ag">Agent name</label>
          <input id="ag" value={agent} onChange={(e) => setAgent(e.target.value)} placeholder="Filter by agent" />
        </div>
        <div className="field" style={{ minWidth: 240 }}>
          <label htmlFor="q">Search</label>
          <input id="q" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search by execution ID, agent, or model" />
        </div>
      </div>

      <div className="box box-flush">
        {rows.length === 0 ? (
          <div className="empty"><strong>No executions found.</strong>Ingest via the Python SDK to populate this list.</div>
        ) : (<>
          <div className="tablewrap">
            <table>
              <thead><tr><th>Execution</th><th>Agent</th><th>Model</th><th>Status</th><th>Duration</th><th>Tokens</th><th>Cost</th></tr></thead>
              <tbody>{rows.map((e) => (
                <tr key={e.id}>
                  <td><a href={`/executions/${e.id}`} className="mono">{e.external_id || e.id.slice(0, 8)}</a></td>
                  <td>{e.agent_name || "—"}{e.agent_version ? <span className="muted"> · v{e.agent_version}</span> : null}</td>
                  <td>{e.model || "—"}</td>
                  <td><span className={`badge ${e.status === "error" ? "strong" : e.status === "finished" ? "solid" : "plain"}`}>{e.status}</span></td>
                  <td>{e.duration_ms != null ? `${Math.round(e.duration_ms)} ms` : "—"}</td>
                  <td>{e.total_tokens ?? "—"}</td>
                  <td>{e.total_cost_usd != null ? `$${Number(e.total_cost_usd).toFixed(4)}` : "—"}</td>
                </tr>))}</tbody>
            </table>
          </div>
          <div className="pagination">
            <button className="btn secondary sm" disabled={offset === 0} onClick={() => { const o = Math.max(0, offset - 50); setOffset(o); load(o); }}>Previous</button>
            <button className="btn secondary sm" disabled={offset + 50 >= total} onClick={() => { const o = offset + 50; setOffset(o); load(o); }}>Next</button>
            <span>Showing {rows.length} of {total} · offset {offset}</span>
          </div>
        </>)}
      </div>
    </div>
  );
}
