"use client";
import { useEffect, useState } from "react";
import { api, apiPublic, getKey, getProject, setCreds } from "../lib/api";

export default function Overview() {
  const [health, setHealth] = useState<any>(null);
  const [ready, setReady] = useState<any>(null);
  const [execs, setExecs] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [key, setKey] = useState("");
  const [proj, setProj] = useState("");

  async function load() {
    try {
      setHealth(await apiPublic("/health"));
      setReady(await apiPublic("/ready"));
    } catch (e: any) { setErr(String(e.message || e)); }
    if (getKey() && getProject()) {
      try {
        const d = await api(`/v1/projects/${getProject()}/executions?limit=20`);
        setExecs(d.executions || []);
      } catch (e: any) { setErr(String(e.message || e)); }
    }
  }
  useEffect(() => { setKey(getKey()); setProj(getProject()); load(); }, []);

  const finished = execs.filter((e) => e.status === "finished").length;
  const errors = execs.filter((e) => e.status === "error").length;

  return (
    <div>
      <h1>Project overview</h1>
      <div className="sub">All numbers below come from the Loop backend — nothing is simulated.</div>
      {err && <div className="card err">{err}</div>}

      <div className="card">
        <strong>Connection</strong>
        <label htmlFor="k">API key (project-scoped)</label>
        <input id="k" style={{ width: "100%" }} value={key} onChange={(e) => setKey(e.target.value)} placeholder="lp_..." autoComplete="off" />
        <label htmlFor="p">Project ID</label>
        <input id="p" style={{ width: "100%" }} value={proj} onChange={(e) => setProj(e.target.value)} placeholder="project uuid from bootstrap" />
        <div style={{ marginTop: 12 }} className="row">
          <button onClick={() => { setCreds(key.trim(), proj.trim()); load(); }}>Connect</button>
          <span className="muted">Stored only in this browser. Bootstrap: POST /v1/auth/bootstrap.</span>
        </div>
      </div>

      <div className="grid">
        <div className="card"><div className="muted">Service</div><div className="stat">{health?.status || "…"}</div><div className="muted">version {health?.version || "-"}</div></div>
        <div className="card"><div className="muted">Database readiness</div><div className="stat">{ready?.database || ready?.status || "…"}</div></div>
        <div className="card"><div className="muted">Executions (recent page)</div><div className="stat">{execs.length}</div><div className="muted">{finished} finished · {errors} error</div></div>
      </div>

      <div className="card">
        <strong>Recent executions</strong>
        {execs.length === 0 ? <p className="muted">No executions loaded yet. Connect with a key, or record one with the SDK (examples/record_agent.py).</p> : (
          <table><thead><tr><th>Agent</th><th>Model</th><th>Status</th><th>Duration</th><th>Tokens</th></tr></thead>
          <tbody>{execs.map((e) => (
            <tr key={e.id}><td><a href={`/executions/${e.id}`}>{e.agent_name || e.external_id}</a></td><td>{e.model || "-"}</td>
            <td><span className={`badge ${e.status === "error" ? "bad" : e.status === "finished" ? "ok" : ""}`}>{e.status}</span></td>
            <td>{e.duration_ms != null ? `${Math.round(e.duration_ms)} ms` : "-"}</td><td>{e.total_tokens ?? "-"}</td></tr>
          ))}</tbody></table>
        )}
      </div>
    </div>
  );
}
