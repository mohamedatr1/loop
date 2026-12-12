"use client";
// Section pages: Datasets, Evaluations, Replays, Quality gates, Settings, System health.
// Flat sections with hairline borders — no floating cards.
import { useEffect, useState } from "react";
import { api, apiPublic, getProject } from "../lib/api";

function Head({ title, desc, action }: { title: string; desc: string; action?: React.ReactNode }) {
  return (
    <div className="page-head">
      <div><h1 className="page-title">{title}</h1><p className="page-desc">{desc}</p></div>
      {action && <div className="page-actions">{action}</div>}
    </div>
  );
}

function Notice({ msg }: { msg: string }) {
  return msg ? <div className="notice"><strong>Error.</strong> {msg}</div> : null;
}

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
      <Head title="Datasets" desc="Versioned test-case sets. Edits create new versions — prior evaluation results never change." />
      <Notice msg={err} />
      <div className="inline-form" style={{ marginBottom: 18 }}>
        <div className="field"><label htmlFor="ds-name">New dataset name</label><input id="ds-name" placeholder="e.g. regression-suite" value={name} onChange={(e) => setName(e.target.value)} style={{ width: 280 }} /></div>
        <button className="btn" onClick={create} disabled={!name.trim()}>Create dataset</button>
      </div>
      {data.length > 0 && <AddCaseForm datasets={data} reload={load} />}
      {data.length === 0 ? (
        <div className="box"><div className="empty"><strong>No datasets yet.</strong>Create one above, then add your first test case below.</div></div>
      ) : data.map((d) => (
        <section className="section" key={d.id} style={{ marginTop: 18 }}>
          <div className="section-head"><div className="section-title">{d.name}</div><span className="mono muted small">{d.id}</span></div>
          <div className="box box-flush">
            {(d.versions || []).length === 0 ? (
              <div className="empty">No versions yet — add cases via the API.</div>
            ) : (
              <div className="tablewrap"><table>
                <thead><tr><th>Version</th><th>Cases</th></tr></thead>
                <tbody>{d.versions.map((v: any) => <tr key={v.id}><td>v{v.version_no}</td><td>{v.case_count}</td></tr>)}</tbody>
              </table></div>
            )}
          </div>
        </section>
      ))}
    </div>
  );
}

function AddCaseForm({ datasets, reload }: { datasets: any[]; reload: () => void }) {
  const [dsId, setDsId] = useState("");
  const [caseKey, setCaseKey] = useState("");
  const [expected, setExpected] = useState("");
  const [reqTool, setReqTool] = useState("");
  const [msg, setMsg] = useState("");
  const target = datasets.find((d) => d.id === dsId) || datasets[0];
  async function submit() {
    const p = getProject();
    if (!target) return;
    try {
      const newCase: any = { case_key: caseKey.trim(), input: {}, context: {}, expected: {}, tags: ["dashboard"], criteria: {} };
      if (expected.trim()) newCase.expected.output = expected.trim();
      if (reqTool.trim()) newCase.expected.required_tool = reqTool.trim();
      let cases: any[] = [newCase];
      const latest = (target.versions || [])[0];
      if (latest) {
        const ver = await api(`/v1/projects/${p}/datasets/${target.id}/versions/${latest.id}`);
        const prev = (ver.cases || []).map((c: any) => ({ case_key: c.case_key, input: c.input, context: c.context, expected: c.expected, tags: c.tags, criteria: c.criteria }));
        if (prev.some((c: any) => c.case_key === newCase.case_key)) { setMsg(`Case "${newCase.case_key}" already exists in the latest version.`); return; }
        cases = [...prev, newCase];
      }
      const r = await api(`/v1/projects/${p}/datasets/${target.id}/versions`, {
        method: "POST", body: JSON.stringify({ cases, provenance: { source: "dashboard-editor" } }) });
      setMsg(`Case "${newCase.case_key}" added — dataset v${r.version_no} created with ${r.case_count} cases.`);
      setCaseKey(""); setExpected(""); setReqTool("");
      reload();
    } catch (e: any) { setMsg(`Error: ${e.message}`); }
  }
  return (
    <section className="section" style={{ marginTop: 6, marginBottom: 22 }}>
      <div className="section-head"><div><div className="section-title">Add a test case</div>
      <div className="section-desc">Describe a correct run once — evaluations and gates will check every future run against it. Saving creates a new dataset version; old results never change.</div></div></div>
      <div className="box box-pad" style={{ maxWidth: 860 }}>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
          <div className="field" style={{ marginBottom: 0 }}><label htmlFor="ac-ds">Dataset</label>
            <select id="ac-ds" style={{ width: "100%" }} value={target?.id || ""} onChange={(e) => setDsId(e.target.value)}>
              {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select></div>
          <div className="field" style={{ marginBottom: 0 }}><label htmlFor="ac-key">Case name</label><input id="ac-key" value={caseKey} onChange={(e) => setCaseKey(e.target.value)} placeholder="e.g. refund-happy-path" /></div>
          <div className="field" style={{ marginBottom: 0 }}><label htmlFor="ac-exp">Expected output (exact text a correct run produces)</label><input id="ac-exp" value={expected} onChange={(e) => setExpected(e.target.value)} placeholder="e.g. Order A-1042 has been shipped via DHL." /></div>
          <div className="field" style={{ marginBottom: 0 }}><label htmlFor="ac-tool">Required tool (optional)</label><input id="ac-tool" className="mono" value={reqTool} onChange={(e) => setReqTool(e.target.value)} placeholder="e.g. get_order_status" /></div>
        </div>
        <div style={{ marginTop: 12 }}><button className="btn" onClick={submit} disabled={!target || !caseKey.trim() || (!expected.trim() && !reqTool.trim())}>Add case</button></div>
        {msg && <p className="small muted" style={{ marginTop: 10 }} role="status">{msg}</p>}
      </div>
    </section>
  );
}

function ReviewList({ runId }: { runId: string }) {
  const [results, setResults] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  async function load() {
    const p = getProject();
    try { setResults((await api(`/v1/projects/${p}/evaluations/${runId}`)).results || []); } catch { /* metrics already shown */ }
  }
  useEffect(() => { load(); }, []);
  async function review(rid: string, verdict: string) {
    const p = getProject();
    try {
      await api(`/v1/projects/${p}/evaluations/${runId}/results/${rid}/review`, {
        method: "POST", body: JSON.stringify({ verdict, note: "Reviewed in Loop console" }),
      });
      setMsg(`Result marked ${verdict}. The automated verdict is preserved alongside it.`);
      load();
    } catch (e: any) { setMsg(`Review failed: ${e.message}`); }
  }
  if (!results.length) return null;
  return (
    <div style={{ marginTop: 18 }}>
      <div className="section-title">Results — human review</div>
      <p className="section-desc" style={{ marginBottom: 10 }}>Original evaluator verdicts are preserved. Reviews are recorded separately — required for indeterminate judge results.</p>
      {msg && <p className="small muted">{msg}</p>}
      <div className="box box-flush"><div className="tablewrap">
        <table>
          <thead><tr><th>Evaluator</th><th>Automated</th><th>Human review</th><th style={{ width: 270 }}>Action</th></tr></thead>
          <tbody>{results.map((r) => (
            <tr key={r.id}>
              <td>{r.evaluator_type}</td>
              <td>{r.passed === null ? <span className="badge plain">indeterminate</span> : r.passed ? <span className="badge solid">pass</span> : <span className="badge strong">fail</span>}</td>
              <td>{r.details?.human_review ? r.details.human_review.verdict : <span className="muted">—</span>}</td>
              <td><span className="row">
                <button className="btn secondary sm" onClick={() => review(r.id, "pass")}>Pass</button>
                <button className="btn secondary sm" onClick={() => review(r.id, "fail")}>Fail</button>
                <button className="btn secondary sm" onClick={() => review(r.id, "uncertain")}>Uncertain</button>
              </span></td>
            </tr>))}</tbody>
        </table>
      </div></div>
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
      <Head title="Evaluations" desc="Deterministic evaluator runs with full provenance. Indeterminate results are shown as such — never counted as passes." />
      <Notice msg={err} />
      {runs.length === 0 ? (
        <div className="box"><div className="empty"><strong>No evaluation runs yet.</strong>Run one via CLI: <code>loop eval run …</code></div></div>
      ) : (
        <div className="box box-flush"><div className="tablewrap">
          <table>
            <thead><tr><th>Run</th><th>Samples</th><th>Pass rate</th><th>Error rate</th><th>Evaluators</th></tr></thead>
            <tbody>{runs.map((r) => (
              <tr key={r.id} className="clickable" onClick={() => setSel(r)}>
                <td><span className="mono">{r.id.slice(0, 8)}</span></td>
                <td>{r.metrics?.sample_count ?? "—"}</td>
                <td>{r.metrics?.deterministic_pass_rate != null ? `${Math.round(r.metrics.deterministic_pass_rate * 100)}% · ${r.metrics.passed_count}/${r.metrics.determined_count} determined` : "—"}</td>
                <td>{r.metrics?.error_rate != null ? `${Math.round(r.metrics.error_rate * 100)}%` : "—"}</td>
                <td>{(r.evaluators || []).map((e: any) => e.type).join(", ")}</td>
              </tr>))}</tbody>
          </table>
        </div></div>
      )}
      <SchedulesBlock />

      {sel && (
        <section className="section">
          <div className="section-head"><div className="section-title">Run <span className="mono">{sel.id.slice(0, 8)}</span></div></div>
          <dl className="kv">
            <dt>Samples</dt><dd>{sel.metrics?.sample_count ?? "—"}</dd>
            <dt>Deterministic pass rate</dt><dd>{sel.metrics?.deterministic_pass_rate != null ? `${sel.metrics.deterministic_pass_rate} (${sel.metrics.passed_count}/${sel.metrics.determined_count} determined)` : "—"}</dd>
            <dt>Error rate</dt><dd>{sel.metrics?.error_rate ?? "—"}</dd>
            <dt>Avg latency</dt><dd>{sel.metrics?.avg_latency_ms != null ? `${Math.round(sel.metrics.avg_latency_ms)} ms` : "—"}</dd>
            <dt>Total cost</dt><dd>{sel.metrics?.total_cost_usd != null ? `$${Number(sel.metrics.total_cost_usd).toFixed(4)}` : "—"}</dd>
            <dt>Evaluators</dt><dd>{(sel.evaluators || []).map((e: any) => e.type).join(", ") || "—"}</dd>
          </dl>
          <ReviewList runId={sel.id} />
        </section>
      )}
    </div>
  );
}

function SchedulesBlock() {
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  const [name, setName] = useState("");
  const [dvid, setDvid] = useState("");
  const [execIds, setExecIds] = useState("");
  const [evals, setEvals] = useState('[{"type":"exact_match","config":{}}]');
  async function load() {
    const p = getProject(); if (!p) return;
    try { setRows((await api(`/v1/projects/${p}/schedules`)).schedules || []); } catch { /* schedules optional */ }
  }
  useEffect(() => { load(); }, []);
  async function create() {
    const p = getProject();
    try {
      await api(`/v1/projects/${p}/schedules`, { method: "POST", body: JSON.stringify({
        name, dataset_version_id: dvid || null,
        execution_ids: execIds.split(",").map((s) => s.trim()).filter(Boolean),
        evaluators: JSON.parse(evals || "[]") }) });
      setMsg("Schedule created."); load();
    } catch (e: any) { setMsg(`Error: ${e.message}`); }
  }
  async function runDue() {
    const p = getProject();
    try {
      const r = await api(`/v1/projects/${p}/schedules/run-due`, { method: "POST", body: "{}" });
      setMsg(`Ran ${r.ran} schedule(s).`);
    } catch (e: any) { setMsg(`Error: ${e.message}`); }
  }
  async function del(id: string) {
    const p = getProject();
    try { await fetch(`${process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000"}/v1/projects/${p}/schedules/${id}`, { method: "DELETE", headers: { Authorization: `Bearer ${localStorage.getItem("loop_api_key")}` } }); load(); }
    catch { /* refresh below */ }
  }
  return (
    <section className="section">
      <div className="section-head">
        <div><div className="section-title">Scheduled evaluations</div>
        <div className="section-desc">Call “Run due” from cron/CI, or create schedules here and trigger them on your cadence.</div></div>
        <button className="btn secondary sm" onClick={runDue}>Run due schedules</button>
      </div>
      {msg && <p className="small muted">{msg}</p>}
      <div className="box box-flush" style={{ marginBottom: 12 }}>
        {rows.length === 0 ? <div className="empty">No schedules yet.</div> : (
          <div className="tablewrap"><table>
            <thead><tr><th>Name</th><th>Enabled</th><th>Evaluators</th><th>Last run</th><th style={{ width: 90 }}>Action</th></tr></thead>
            <tbody>{rows.map((s) => (
              <tr key={s.id}><td>{s.name}</td><td>{s.enabled ? "yes" : "no"}</td>
              <td>{(s.evaluators || []).map((e: any) => e.type).join(", ")}</td>
              <td className="mono muted">{s.last_run_id ? s.last_run_id.slice(0, 8) : "—"}</td>
              <td><button className="btn secondary sm" onClick={() => del(s.id)}>Delete</button></td></tr>))}
            </tbody>
          </table></div>
        )}
      </div>
      <div className="box box-pad" style={{ maxWidth: 860 }}>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
          <div className="field" style={{ marginBottom: 0 }}><label htmlFor="sch-n">Schedule name</label><input id="sch-n" value={name} onChange={(e) => setName(e.target.value)} placeholder="nightly-regression" /></div>
          <div className="field" style={{ marginBottom: 0 }}><label htmlFor="sch-d">Dataset version ID (optional)</label><input id="sch-d" className="mono" value={dvid} onChange={(e) => setDvid(e.target.value)} /></div>
          <div className="field" style={{ marginBottom: 0 }}><label htmlFor="sch-e">Execution IDs (comma-separated)</label><input id="sch-e" className="mono" value={execIds} onChange={(e) => setExecIds(e.target.value)} placeholder="uuid, uuid" /></div>
          <div className="field" style={{ marginBottom: 0 }}><label htmlFor="sch-v">Evaluators (JSON)</label><input id="sch-v" className="mono" value={evals} onChange={(e) => setEvals(e.target.value)} /></div>
        </div>
        <div style={{ marginTop: 12 }}><button className="btn" onClick={create} disabled={!name.trim()}>Create schedule</button></div>
      </div>
    </section>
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
      <Head title="Replays" desc="Recorded replay reconstructs from stored events with zero external side effects. Live rerun is an approved simulation with mocked or allowlisted tools." />
      <Notice msg={err} />
      {rows.length === 0 ? (
        <div className="box"><div className="empty"><strong>No replays yet.</strong>Start one from an execution&apos;s detail page.</div></div>
      ) : (
        <div className="box box-flush"><div className="tablewrap">
          <table>
            <thead><tr><th>Replay</th><th>Mode</th><th>Status</th><th>Execution</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id} className="clickable" onClick={() => open(r.id)}>
                <td><span className="mono">{r.id.slice(0, 8)}</span></td>
                <td><span className="badge solid">{r.mode}</span></td>
                <td>{r.status}</td>
                <td className="mono muted">{r.execution_id.slice(0, 8)}</td>
              </tr>))}</tbody>
          </table>
        </div></div>
      )}
      {detail && (
        <section className="section">
          <div className="section-head"><div className="section-title">{detail.mode} replay — detail</div></div>
          <pre>{JSON.stringify(detail.result, null, 2)}</pre>
        </section>
      )}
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
      <Head title="Quality gates" desc="Thresholds evaluated against a candidate run. Missing results fail closed — a gate cannot pass when evaluation did not run. Same config in CI: loop gate run --config loop-gate.yaml" />
      <div className="box box-pad" style={{ maxWidth: 760 }}>
        <div className="field">
          <label htmlFor="cfg">Gate configuration (JSON)</label>
          <textarea id="cfg" className="mono" rows={6} value={cfg} onChange={(e) => setCfg(e.target.value)} spellCheck={false} />
          <div className="help">Supported: min_pass_rate, max_regression_rate, max_error_rate, max_latency_ms, max_cost_usd, min_samples, required_evaluators.</div>
        </div>
        <div className="field">
          <label htmlFor="cand">Candidate evaluation run ID</label>
          <input id="cand" className="mono" value={cand} onChange={(e) => setCand(e.target.value)} placeholder="Evaluation run UUID" spellCheck={false} />
        </div>
        <div className="field">
          <label htmlFor="base">Baseline run ID (optional)</label>
          <input id="base" className="mono" value={base} onChange={(e) => setBase(e.target.value)} placeholder="Optional — required for regression checks" spellCheck={false} />
        </div>
        <button className="btn" onClick={run}>Run gate</button>
        {out && <div style={{ marginTop: 16 }}><pre>{out}</pre></div>}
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
    if (!confirm("Permanently delete this project and all its executions, datasets, and keys? This cannot be undone.")) return;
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
    try {
      await fetch(`${process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000"}/v1/projects/${p}/api-keys/${id}`, {
        method: "DELETE", headers: { Authorization: `Bearer ${localStorage.getItem("loop_api_key")}` },
      });
      load();
    } catch (e: any) { setErr(String(e.message || e)); }
  }
  return (
    <div>
      <Head title="Settings & API keys" desc="Keys are shown once at creation and stored hashed. Revocation takes effect immediately." />
      <Notice msg={err} />

      {proj && (
        <section className="section" style={{ marginTop: 0 }}>
          <div className="section-head"><div className="section-title">Project</div></div>
          <dl className="kv">
            <dt>Name</dt><dd>{proj.name}</dd>
            <dt>Project ID</dt><dd className="mono">{proj.id}</dd>
            <dt>Capture policy</dt><dd>{proj.capture_policy}</dd>
            <dt>Retention</dt><dd>{proj.retention_days} days</dd>
          </dl>
        </section>
      )}

      <section className="section">
        <div className="section-head"><div><div className="section-title">Create API key</div><div className="section-desc">Scoped to this project. Roles: viewer (read), member (ingest/evaluate), admin, owner.</div></div></div>
        <div className="inline-form">
          <div className="field"><label htmlFor="kn">Name</label><input id="kn" placeholder="e.g. ci-runner" value={name} onChange={(e) => setName(e.target.value)} style={{ width: 240 }} /></div>
          <div className="field"><label htmlFor="kr">Role</label>
            <select id="kr" value={role} onChange={(e) => setRole(e.target.value)}>
              <option>viewer</option><option>member</option><option>admin</option><option>owner</option>
            </select>
          </div>
          <button className="btn" onClick={create} disabled={!name.trim()}>Create key</button>
        </div>
        {minted && (
          <div style={{ marginTop: 14, maxWidth: 760 }}>
            <div className="notice" style={{ marginBottom: 0 }}><strong>New key — copy it now, it is shown once.</strong>
              <div className="mono" style={{ marginTop: 6, overflowWrap: "anywhere" }}>{minted}</div>
            </div>
          </div>
        )}
      </section>

      <section className="section">
        <div className="section-head"><div className="section-title">Existing keys</div></div>
        <div className="box box-flush">
          {keys.length === 0 ? (
            <div className="empty">No keys listed. Listing requires an owner or admin key.</div>
          ) : (
            <div className="tablewrap"><table>
              <thead><tr><th>Name</th><th>Prefix</th><th>Role</th><th>Status</th><th style={{ width: 120 }}>Action</th></tr></thead>
              <tbody>{keys.map((k) => (
                <tr key={k.id}>
                  <td>{k.name}</td><td className="mono muted">{k.prefix}…</td><td>{k.role}</td>
                  <td>{k.revoked ? <span className="badge strong">revoked</span> : <span className="badge solid">active</span>}</td>
                  <td>{!k.revoked && <button className="btn secondary sm" onClick={() => revoke(k.id)}>Revoke</button>}</td>
                </tr>))}</tbody>
            </table></div>
          )}
        </div>
      </section>

      <AuditBlock />

      <QuotaWebhookForms proj={proj} reload={load} />

      <section className="section">
        <div className="section-head"><div><div className="section-title">Danger zone</div><div className="section-desc">Permanently removes executions, events, datasets, evaluations, replays, and keys. Requires the project owner key.</div></div></div>
        <button className="btn danger" onClick={deleteProject}>Delete project</button>
      </section>
    </div>
  );
}

function AuditBlock() {
  const [rows, setRows] = useState<any[] | null>(null);
  useEffect(() => {
    const p = getProject(); if (!p) return;
    api(`/v1/projects/${p}/audit?limit=25`).then((d) => setRows(d.audit || [])).catch(() => setRows([]));
  }, []);
  if (rows === null) return null;
  return (
    <section className="section">
      <div className="section-head"><div><div className="section-title">Audit activity</div><div className="section-desc">Administrative actions in this project (keys, gates, datasets, logins).</div></div></div>
      <div className="box box-flush">
        {rows.length === 0 ? <div className="empty">No audit events, or your key cannot read them (owner/admin required).</div> : (
          <div className="tablewrap"><table>
            <thead><tr><th>Action</th><th>Target</th><th>When</th></tr></thead>
            <tbody>{rows.map((a) => (
              <tr key={a.id}><td>{a.action}</td><td className="mono muted">{a.target ? String(a.target).slice(0, 24) : "—"}</td>
              <td className="muted">{a.created_at ? new Date(a.created_at).toLocaleString() : "—"}</td></tr>))}
            </tbody>
          </table></div>
        )}
      </div>
    </section>
  );
}

function QuotaWebhookForms({ proj, reload }: { proj: any; reload: () => void }) {
  const [quota, setQuota] = useState("");
  const [whUrl, setWhUrl] = useState("");
  const [whSecret, setWhSecret] = useState("");
  const [whEvents, setWhEvents] = useState("gate.completed");
  const [msg, setMsg] = useState("");
  if (!proj) return null;
  async function saveQuota() {
    const p = getProject();
    try {
      await api(`/v1/projects/${p}/quota`, { method: "PUT", body: JSON.stringify({ monthly_quota: quota.trim() === "" ? null : Number(quota) }) });
      setMsg("Quota saved."); reload();
    } catch (e: any) { setMsg(`Error: ${e.message}`); }
  }
  async function saveWebhook() {
    const p = getProject();
    try {
      await api(`/v1/projects/${p}/webhook`, { method: "PUT", body: JSON.stringify({
        url: whUrl, secret: whSecret || null,
        events: whEvents.split(",").map((s) => s.trim()).filter(Boolean) }) });
      setMsg("Webhook saved.");
    } catch (e: any) { setMsg(`Error: ${e.message}`); }
  }
  return (
    <>
      <section className="section">
        <div className="section-head"><div><div className="section-title">Usage quota</div><div className="section-desc">Maximum new executions per calendar month. Leave empty for unlimited. Ingestion returns 429 once reached.</div></div></div>
        <div className="inline-form">
          <div className="field"><label htmlFor="quota">Monthly execution quota</label><input id="quota" type="number" min="0" value={quota} onChange={(e) => setQuota(e.target.value)} placeholder="Unlimited" style={{ width: 180 }} /></div>
          <button className="btn" onClick={saveQuota}>Save quota</button>
        </div>
      </section>
      <section className="section">
        <div className="section-head"><div><div className="section-title">Webhook notifications</div><div className="section-desc">Signed (HMAC-SHA256) JSON POSTs — compatible with Slack incoming webhooks. Events: gate.completed, evaluation.completed.</div></div></div>
        <div className="box box-pad" style={{ maxWidth: 860 }}>
          <div className="field"><label htmlFor="wh-url">Webhook URL</label><input id="wh-url" className="mono" value={whUrl} onChange={(e) => setWhUrl(e.target.value)} placeholder="https://hooks.slack.com/…" /></div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
            <div className="field" style={{ marginBottom: 0 }}><label htmlFor="wh-secret">Signing secret (optional)</label><input id="wh-secret" className="mono" type="password" value={whSecret} onChange={(e) => setWhSecret(e.target.value)} /></div>
            <div className="field" style={{ marginBottom: 0 }}><label htmlFor="wh-ev">Events (comma-separated)</label><input id="wh-ev" className="mono" value={whEvents} onChange={(e) => setWhEvents(e.target.value)} /></div>
          </div>
          <div style={{ marginTop: 12 }}><button className="btn" onClick={saveWebhook}>Save webhook</button></div>
          {msg && <p className="small muted" style={{ marginTop: 10 }}>{msg}</p>}
        </div>
      </section>
    </>
  );
}

export function HealthSection() {
  const [h, setH] = useState<any>(null);
  const [r, setR] = useState<any>(null);
  useEffect(() => {
    apiPublic("/health").then(setH).catch((e) => setH({ error: String(e) }));
    apiPublic("/ready").then(setR).catch((e) => setR({ error: String(e) }));
  }, []);
  return (
    <div>
      <Head title="System health" desc="Live probes against the Loop backend. Refreshed when this page loads." />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 16 }}>
        <div>
          <div className="section-title" style={{ marginBottom: 10 }}>Liveness — <span className="mono">GET /health</span></div>
          {h ? <pre>{JSON.stringify(h, null, 2)}</pre> : <p className="muted">Probing…</p>}
        </div>
        <div>
          <div className="section-title" style={{ marginBottom: 10 }}>Readiness — <span className="mono">GET /ready</span></div>
          {r ? <pre>{JSON.stringify(r, null, 2)}</pre> : <p className="muted">Probing…</p>}
        </div>
      </div>
    </div>
  );
}
