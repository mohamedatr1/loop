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
  const errRate = execs.length ? `${Math.round((errors / execs.length) * 100)}%` : "—";

  return (
    <div>
      <div className="page-head">
        <div>
          <h1 className="page-title">Project overview</h1>
          <p className="page-desc">Recorded agent executions, evaluation results, and gate status for your project. Every value is read live from the Loop backend.</p>
        </div>
        <div className="page-actions">
          <a className="btn secondary" href="/executions">All executions</a>
        </div>
      </div>

      {err && <div className="notice"><strong>Error.</strong> {err}</div>}

      <div className="statstrip">
        <div><div className="stat-label">Backend</div><div className="stat-value">{health?.status || "—"}</div><div className="stat-note">v{health?.version || "—"}</div></div>
        <div><div className="stat-label">Database</div><div className="stat-value">{ready?.database || ready?.status || "—"}</div><div className="stat-note">Readiness probe</div></div>
        <div><div className="stat-label">Executions</div><div className="stat-value">{execs.length}</div><div className="stat-note">Recent page</div></div>
        <div><div className="stat-label">Finished</div><div className="stat-value">{finished}</div><div className="stat-note">of {execs.length} shown</div></div>
        <div><div className="stat-label">Error rate</div><div className="stat-value">{errRate}</div><div className="stat-note">{errors} failed</div></div>
      </div>

      <section className="section">
        <div className="section-head"><div><div className="section-title">Connection</div><div className="section-desc">Project-scoped API key. Stored only in this browser.</div></div></div>
        <div className="box box-pad">
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="k">API key</label>
              <input id="k" className="mono" value={key} onChange={(e) => setKey(e.target.value)} placeholder="lp_…" autoComplete="off" spellCheck={false} />
            </div>
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="p">Project ID</label>
              <input id="p" className="mono" value={proj} onChange={(e) => setProj(e.target.value)} placeholder="Project UUID from bootstrap" spellCheck={false} />
            </div>
          </div>
          <div className="row" style={{ marginTop: 14 }}>
            <button className="btn" onClick={() => { setCreds(key.trim(), proj.trim()); load(); }}>Connect</button>
            <span className="small muted">First run: POST <code>/v1/auth/bootstrap</code> returns a project and owner key.</span>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="section-head">
          <div className="section-title">Recent executions</div>
          <a href="/executions">View all →</a>
        </div>
        {execs.length === 0 ? (
          <div className="box"><div className="empty"><strong>No executions loaded.</strong>Connect above, or record one with the SDK (<code>examples/record_agent.py</code>).</div></div>
        ) : (
          <div className="box box-flush"><div className="tablewrap">
            <table>
              <thead><tr><th>Execution</th><th>Model</th><th>Status</th><th>Duration</th><th>Tokens</th></tr></thead>
              <tbody>{execs.map((e) => (
                <tr key={e.id}>
                  <td><a href={`/executions/${e.id}`}>{e.agent_name || e.external_id}</a></td>
                  <td>{e.model || "—"}</td>
                  <td><span className={`badge ${e.status === "error" ? "strong" : e.status === "finished" ? "solid" : "plain"}`}>{e.status}</span></td>
                  <td>{e.duration_ms != null ? `${Math.round(e.duration_ms)} ms` : "—"}</td>
                  <td>{e.total_tokens ?? "—"}</td>
                </tr>))}</tbody>
            </table>
          </div></div>
        )}
      </section>
    </div>
  );
}
