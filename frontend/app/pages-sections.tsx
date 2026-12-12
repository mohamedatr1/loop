"use client";
// Shared small components for datasets/evaluations/replays/gates/settings/health sections.
import { useEffect, useState } from "react";
import { api, apiPublic, getProject } from "../lib/api";

export function useProject() { return getProject(); }

export function DatasetsSection() {
  const [data, setData] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [name, setName] = useState("");
  async function load() {
    const p = getProject(); if (!p) return;
    try { setData((await api(`/v1/projects/${p}/datasets`)).datasets || []); } catch (e: any) { setErr(String(e.message || e)); }
  }
  useEffect(() => { load(); }, []);
  async function create() {
    const p = getProject();
    try { await api(`/v1/projects/${p}/datasets`, { method: "POST", body: JSON.stringify({ name }) }); setName(""); load(); }
    catch (e: any) { setErr(String(e.message || e)); }
  }
  return (
    <div>
      <h1>Datasets</h1><div className="sub">Versioned test-case sets. Edits create new versions — prior evaluation results never change.</div>
      {err && <div className="card err">{err}</div>}
      <div className="card row">
        <input aria-label="New dataset name" placeholder="dataset name" value={name} onChange={(e) => setName(e.target.value)} />
        <button onClick={create}>Create dataset</button>
      </div>
      {data.length === 0 ? <div className="card muted">No datasets yet.</div> : data.map((d) => (
        <div className="card" key={d.id}><strong>{d.name}</strong>
          <table><thead><tr><th>Version</th><th>Cases</th></tr></thead>
          <tbody>{(d.versions || []).map((v: any) => <tr key={v.id}><td>v{v.version_no}</td><td>{v.case_count}</td></tr>)}</tbody></table>
          {(d.versions || []).length === 0 && <p className="muted">No versions yet — add cases via API/CLI.</p>}
        </div>
      ))}
    </div>
  );
}

export function EvaluationsSection() {
  const [runs, setRuns] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [sel, setSel] = useState<any>(null);
  async function load() {
    const p = getProject(); if (!p) return;
    try { setRuns((await api(`/v1/projects/${p}/evaluations`)).evaluation_runs || []); } catch (e: any) { setErr(String(e.message || e)); }
  }
  useEffect(() => { load(); }, []);
  return (
    <div>
      <h1>Evaluations</h1><div className="sub">Deterministic evaluator runs with provenance. “Indeterminate” results are shown, never silently counted as passes.</div>
      {err && <div className="card err">{err}</div>}
      {runs.length === 0 ? <div className="card muted">No evaluation runs yet. Run one via CLI: <code>loop eval run …</code></div> : (
        <div className="card"><table><thead><tr><th>Run</th><th>Samples</th><th>Pass rate</th><th>Error rate</th><th>Evaluators</th></tr></thead>
        <tbody>{runs.map((r) => (
          <tr key={r.id} onClick={() => setSel(r)} style={{ cursor: "pointer" }}>
            <td>{r.id.slice(0, 8)}</td><td>{r.metrics?.sample_count ?? "-"}</td>
            <td>{r.metrics?.deterministic_pass_rate != null ? `${Math.round(r.metrics.deterministic_pass_rate * 100)}% (${r.metrics.passed_count}/${r.metrics.determined_count} determined)` : "—"}</td>
            <td>{r.metrics?.error_rate != null ? `${Math.round(r.metrics.error_rate * 100)}%` : "-"}</td>
            <td>{(r.evaluators || []).map((e: any) => e.type).join(", ")}</td>
          </tr>))}</tbody></table></div>
      )}
      {sel && <div className="card"><strong>Run {sel.id.slice(0, 8)}</strong><pre>{JSON.stringify(sel.metrics, null, 2)}</pre><ReviewList runId={sel.id} /></div>}
    </div>
  );
}

function ReviewList({ runId }: { runId: string }) {
  const [results, setResults] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  async function load() {
    const p = getProject();
    try { setResults((await api(`/v1/projects/${p}/evaluations/${runId}`)).results || []); } catch { /* run list already shows metrics */ }
  }
  useEffect(() => { load(); }, []);
  async function review(rid: string, verdict: string) {
    const p = getProject();
    try {
      await api(`/v1/projects/${p}/evaluations/${runId}/results/${rid}/review`, {
        method: "POST", body: JSON.stringify({ verdict, note: "Reviewed in Loop UI" }),
      });
      setMsg(`Result ${rid.slice(0, 8)} marked ${verdict} by human reviewer.`);
      load();
    } catch (e: any) { setMsg(`Review failed: ${e.message}`); }
  }
  if (!results.length) return null;
  return (
    <div style={{ marginTop: 12 }}>
      <strong>Results — human review</strong>
      <p className="muted">Original evaluator verdicts are preserved; reviews are recorded separately (essential for indeterminate judge results).</p>
      {msg && <p className="muted">{msg}</p>}
      <table><thead><tr><th>Evaluator</th><th>Automated</th><th>Human review</th><th></th></tr></thead>
      <tbody>{results.map((r) => (
        <tr key={r.id}><td>{r.evaluator_type}</td>
        <td>{r.passed === null ? <span className="badge">indeterminate</span> : r.passed ? <span className="badge ok">pass</span> : <span className="badge bad">fail</span>}</td>
        <td>{r.details?.human_review ? `${r.details.human_review.verdict}` : "—"}</td>
        <td><span className="row">
          <button className="ghost" onClick={() => review(r.id, "pass")}>Pass</button>
          <button className="ghost" onClick={() => review(r.id, "fail")}>Fail</button>
          <button className="ghost" onClick={() => review(r.id, "uncertain")}>Uncertain</button>
        </span></td></tr>))}</tbody></table>
    </div>
  );
}

export function ReplaysSection() {
  const [rows, setRows] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [detail, setDetail] = useState<any>(null);
  async function load() {
    const p = getProject(); if (!p) return;
    try { setRows((await api(`/v1/projects/${p}/replays`)).replays || []); } catch (e: any) { setErr(String(e.message || e)); }
  }
  useEffect(() => { load(); }, []);
  async function open(id: string) {
    const p = getProject();
    try { setDetail(await api(`/v1/projects/${p}/replays/${id}`)); } catch (e: any) { setErr(String(e.message || e)); }
  }
  return (
    <div>
      <h1>Replay history</h1><div className="sub">Recorded = reconstruction only. Live = approved simulation with mocked/allowlisted tools.</div>
      {err && <div className="card err">{err}</div>}
      {rows.length === 0 ? <div className="card muted">No replays yet — start one from an execution&apos;s trace page.</div> : (
        <div className="card"><table><thead><tr><th>Replay</th><th>Mode</th><th>Status</th><th>Execution</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id} onClick={() => open(r.id)} style={{ cursor: "pointer" }}><td>{r.id.slice(0, 8)}</td><td><span className="badge accent">{r.mode}</span></td><td>{r.status}</td><td>{r.execution_id.slice(0, 8)}</td></tr>)}</tbody></table></div>
      )}
      {detail && <div className="card"><strong>{detail.mode} replay</strong><pre>{JSON.stringify(detail.result, null, 2)}</pre></div>}
    </div>
  );
}

export function GatesSection() {
  const [cfg, setCfg] = useState('{\n  "min_pass_rate": 0.8,\n  "min_samples": 1\n}');
  const [cand, setCand] = useState("");
  const [base, setBase] = useState("");
  const [out, setOut] = useState("");
  async function run() {
    const p = getProject();
    try {
      const r = await api(`/v1/projects/${p}/gates/run`, {
        method: "POST",
        body: JSON.stringify({ config: JSON.parse(cfg), candidate_run_id: cand || null, baseline_run_id: base || null }),
      });
      setOut(JSON.stringify(r, null, 2));
    } catch (e: any) { setOut(`Error: ${e.message}`); }
  }
  return (
    <div>
      <h1>Quality gates</h1><div className="sub">Missing results fail closed — a gate cannot pass when evaluation did not run. Same config via CLI: <code>loop gate run --config loop-gate.yaml</code></div>
      <div className="card">
        <label htmlFor="cfg">Gate config (JSON)</label>
        <textarea id="cfg" rows={7} style={{ width: "100%" }} value={cfg} onChange={(e) => setCfg(e.target.value)} />
        <label htmlFor="cand">Candidate evaluation run ID</label>
        <input id="cand" style={{ width: "100%" }} value={cand} onChange={(e) => setCand(e.target.value)} placeholder="evaluation run uuid" />
        <label htmlFor="base">Baseline run ID (optional)</label>
        <input id="base" style={{ width: "100%" }} value={base} onChange={(e) => setBase(e.target.value)} placeholder="optional" />
        <div style={{ marginTop: 12 }}><button onClick={run}>Run gate</button></div>
        {out && <pre>{out}</pre>}
      </div>
    </div>
  );
}

export function SettingsSection() {
  const [keys, setKeys] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("member");
  const [minted, setMinted] = useState("");
  const [proj, setProj] = useState<any>(null);
  async function load() {
    const p = getProject(); if (!p) return;
    try {
      setProj(await api(`/v1/projects/${p}`));
      setKeys((await api(`/v1/projects/${p}/api-keys`)).api_keys || []);
    } catch (e: any) { setErr(String(e.message || e)); }
  }
  useEffect(() => { load(); }, []);
  async function create() {
    const p = getProject();
    try {
      const r = await api(`/v1/projects/${p}/api-keys`, { method: "POST", body: JSON.stringify({ name, role }) });
      setMinted(r.api_key); load();
    } catch (e: any) { setErr(String(e.message || e)); }
  }
  async function deleteProject() {
    const p = getProject();
    if (!confirm("Permanently delete this project and ALL its executions, datasets and keys? This cannot be undone.")) return;
    try {
      const r = await fetch(`${process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000"}/v1/projects/${p}`, {
        method: "DELETE", headers: { Authorization: `Bearer ${localStorage.getItem("loop_api_key")}` },
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d?.error?.message || `HTTP ${r.status}`);
      setErr(""); setProj(null); setKeys([]);
      alert("Project deleted.");
    } catch (e: any) { setErr(String(e.message || e)); }
  }
  async function revoke(id: string) {
    const p = getProject();
    try { await fetch(`${process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000"}/v1/projects/${p}/api-keys/${id}`, { method: "DELETE", headers: { Authorization: `Bearer ${localStorage.getItem("loop_api_key")}` } }); load(); }
    catch (e: any) { setErr(String(e.message || e)); }
  }
  return (
    <div>
      <h1>Settings & API keys</h1><div className="sub">Keys are shown once and stored hashed. Revocation takes effect immediately.</div>
      {err && <div className="card err">{err}</div>}
      {proj && <div className="card"><strong>{proj.name}</strong><div className="muted">capture policy: {proj.capture_policy} · retention: {proj.retention_days} days · project {proj.id}</div></div>}
      <div className="card row">
        <input aria-label="Key name" placeholder="key name" value={name} onChange={(e) => setName(e.target.value)} />
        <select aria-label="Role" value={role} onChange={(e) => setRole(e.target.value)}>
          <option>viewer</option><option>member</option><option>admin</option><option>owner</option>
        </select>
        <button onClick={create}>Create key</button>
      </div>
      {minted && <div className="card"><strong>New key (copy now — shown once):</strong><pre>{minted}</pre></div>}
      <div className="card">
        <div className="card" style={{ borderColor: "#54302a" }}>
        <strong>Danger zone</strong>
        <p className="muted">Deleting a project permanently removes its executions, events, datasets, evaluations, replays and keys. Requires the project owner key.</p>
        <button className="danger" onClick={deleteProject}>Delete project</button>
      </div>
      {keys.length === 0 ? <p className="muted">No keys listed (requires owner/admin key).</p> : (
          <table><thead><tr><th>Name</th><th>Prefix</th><th>Role</th><th>Status</th><th></th></tr></thead>
          <tbody>{keys.map((k) => <tr key={k.id}><td>{k.name}</td><td className="muted">{k.prefix}…</td><td>{k.role}</td><td>{k.revoked ? <span className="badge bad">revoked</span> : <span className="badge ok">active</span>}</td><td>{!k.revoked && <button className="danger" onClick={() => revoke(k.id)}>Revoke</button>}</td></tr>)}</tbody></table>
        )}
      </div>
    </div>
  );
}

export function HealthSection() {
  const [h, setH] = useState<any>(null);
  const [r, setR] = useState<any>(null);
  useEffect(() => { apiPublic("/health").then(setH).catch((e) => setH({ error: String(e) })); apiPublic("/ready").then(setR).catch((e) => setR({ error: String(e) })); }, []);
  return (
    <div>
      <h1>System health</h1><div className="sub">Live probes against the backend.</div>
      <div className="grid">
        <div className="card"><div className="muted">Liveness /health</div><pre>{JSON.stringify(h, null, 2)}</pre></div>
        <div className="card"><div className="muted">Readiness /ready</div><pre>{JSON.stringify(r, null, 2)}</pre></div>
      </div>
    </div>
  );
}
