"use client";
import { useEffect, useState } from "react";
import { api, apiPublic, establishSession, getKey, getProject, postPublic, setCreds } from "../lib/api";

export default function Overview() {
  const [health, setHealth] = useState<any>(null);
  const [ready, setReady] = useState<any>(null);
  const [execs, setExecs] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [key, setKey] = useState("");
  const [proj, setProj] = useState("");
  const [mode, setMode] = useState<"key" | "login" | "register">("key");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [orgName, setOrgName] = useState("");
  const [projName, setProjName] = useState("");
  const [orgProjects, setOrgProjects] = useState<any[]>([]);
  const [connMsg, setConnMsg] = useState("");
  const [showReset, setShowReset] = useState(false);
  const [resetMsg, setResetMsg] = useState("");
  const [resetToken, setResetToken] = useState("");
  const [newPw, setNewPw] = useState("");

  async function load() {
    try {
      setHealth(await apiPublic("/health"));
      setReady(await apiPublic("/ready"));
    } catch (e: any) { setErr(String(e.message || e)); }
    if (getKey() && getProject()) {
      try {
        const d = await api(`/v1/projects/${getProject()}/executions?limit=20`);
        setExecs(d.executions || []);
        setConnMsg(`Connected — ${d.total} execution${d.total === 1 ? "" : "s"} in this project.`);
      } catch (e: any) { setErr(String(e.message || e)); setConnMsg(""); }
      try {
        const me = await api(`/v1/projects/${getProject()}`);
        const org = await api(`/v1/organizations/${me.org_id}/projects`);
        setOrgProjects(org.projects || []);
      } catch { setOrgProjects([]); }
    }
  }
  useEffect(() => {
    // Purge any legacy long-lived keys persisted by older builds.
    try { localStorage.removeItem("loop_project_keys"); } catch { /* private mode */ }
    // One-click connect link: /?loop_key=lp_...&loop_project=<uuid>
    try {
      const q = new URLSearchParams(window.location.search);
      const lk = q.get("loop_key"), lp = q.get("loop_project");
      if (lk && lp) {
        setCreds(lk, lp);
        setProj(lp); // never display the credential in the form
        window.history.replaceState({}, "", window.location.pathname);
        void establishSession(lk).then(() => load());
      } else {
        // Intentionally do NOT prefill the key field: getKey() may return a
        // live ls_ session token, which must never be shown on screen.
        setProj(getProject());
      }
    } catch { setProj(getProject()); }
    load();
  }, []);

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
        <div className="section-head"><div><div className="section-title">Connection</div><div className="section-desc">Connect with an API key, or sign in with your account. Credentials are stored only in this browser.</div></div></div>
        <div className="box box-pad" style={{ maxWidth: 860 }}>
          {orgProjects.length > 1 && (
            <div className="field" style={{ marginBottom: 16 }}>
              <label htmlFor="proj-switch">Project (organization)</label>
              <select id="proj-switch" value={proj} onChange={(e) => {
                const pid = e.target.value;
                let keys: Record<string, string> = {};
                // Per-project keys live ONLY in sessionStorage (tab-scoped,
                // cleared when the tab closes) — never in localStorage, so a
                // long-lived key does not persist in the browser indefinitely.
                try { keys = JSON.parse(sessionStorage.getItem("loop_project_keys") || "{}"); } catch { keys = {}; }
                localStorage.removeItem("loop_project_keys"); // drop any legacy persisted copy
                setProj(pid);
                setCreds(keys[pid] || key, pid);
                void establishSession(keys[pid] || key).then(() => load());
              }}>
                {orgProjects.map((p) => <option key={p.id} value={p.id}>{p.name} — {p.execution_count} executions</option>)}
              </select>
              <div className="help">Keys are project-scoped; switching uses the per-project key minted at sign-in.</div>
            </div>
          )}
          <div className="row" style={{ marginBottom: 16 }} role="tablist" aria-label="Connection method">
            <button className={`btn sm ${mode === "key" ? "" : "secondary"}`} onClick={() => setMode("key")}>API key</button>
            <button className={`btn sm ${mode === "login" ? "" : "secondary"}`} onClick={() => setMode("login")}>Sign in</button>
            <button className={`btn sm ${mode === "register" ? "" : "secondary"}`} onClick={() => setMode("register")}>Create account</button>
          </div>

          {mode === "key" && (<>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
              <div className="field" style={{ marginBottom: 0 }}>
                <label htmlFor="k">API key</label>
                <input id="k" type="password" className="mono" value={key} onChange={(e) => setKey(e.target.value)} placeholder="lp_…" autoComplete="off" spellCheck={false} />
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                <label htmlFor="p">Project ID</label>
                <input id="p" className="mono" value={proj} onChange={(e) => setProj(e.target.value)} placeholder="Project UUID" spellCheck={false} />
              </div>
            </div>
            <div className="row" style={{ marginTop: 14 }}>
              <button className="btn" onClick={async () => {
                if (!key.trim() || !proj.trim()) { setConnMsg("Enter both your API key and project ID first."); return; }
                setCreds(key.trim(), proj.trim());
                setConnMsg("Connecting…");
                if (await establishSession(key.trim())) setKey(""); // hide the credential once connected
                load();
              }}>Connect</button>
              <span className="small muted">Masked while typing and never shown after connecting. First run: POST <code>/v1/auth/bootstrap</code>, or create an account.</span>
            </div>
            {connMsg && <p className="small" role="status" style={{ marginTop: 10, fontWeight: connMsg.startsWith("Connected") ? 600 : 400 }}>{connMsg}</p>}
          </>)}

          {mode === "login" && (<>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
              <div className="field" style={{ marginBottom: 0 }}><label htmlFor="le">Email</label><input id="le" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" /></div>
              <div className="field" style={{ marginBottom: 0 }}><label htmlFor="lp">Password</label><input id="lp" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></div>
            </div>
            <div className="row" style={{ marginTop: 14 }}>
              <button className="btn" onClick={async () => {
                try {
                  const d = await postPublic("/v1/auth/login", { email, password });
                  if (Array.isArray(d.projects)) {
                    // Tab-scoped sessionStorage only: these long-lived keys are
                    // used solely to (re)establish short-lived ls_ sessions for
                    // project switching, and must not persist in localStorage.
                    sessionStorage.setItem("loop_project_keys", JSON.stringify(Object.fromEntries(d.projects.map((p: any) => [p.project_id, p.api_key]))));
                    localStorage.removeItem("loop_project_keys");
                  }
                  setCreds(d.api_key, d.project_id); await establishSession(d.api_key); setErr(""); load();
                }
                catch (e: any) { setErr(String(e.message || e)); }
              }}>Sign in</button>
              <button className="btn secondary" onClick={() => setShowReset(!showReset)}>Forgot password?</button>
              <span className="small muted">Mints a 30-day project key for your account.</span>
            </div>
            {showReset && (
              <div style={{ marginTop: 16, borderTop: "1px solid var(--border)", paddingTop: 14 }}>
                <div className="field" style={{ maxWidth: 420 }}>
                  <label htmlFor="fr-email">Email</label>
                  <input id="fr-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" />
                </div>
                <button className="btn secondary" onClick={async () => {
                  try {
                    const d = await postPublic("/v1/auth/forgot-password", { email });
                    if (d.reset_token) setResetToken(d.reset_token);
                    setResetMsg(d.reset_token
                      ? "Dev mode: your reset code is shown below (no email configured on this server)."
                      : "If an account exists for this email, a reset code is on its way to your inbox.");
                  } catch (e: any) { setResetMsg(`Error: ${e.message}`); }
                }}>Send reset code</button>
                {resetToken && (
                  <div style={{ marginTop: 12 }}>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, maxWidth: 640 }}>
                      <div className="field" style={{ marginBottom: 0 }}><label htmlFor="fr-tok">Reset code</label><input id="fr-tok" className="mono" value={resetToken} onChange={(e) => setResetToken(e.target.value)} /></div>
                      <div className="field" style={{ marginBottom: 0 }}><label htmlFor="fr-pw">New password (8+ characters)</label><input id="fr-pw" type="password" value={newPw} onChange={(e) => setNewPw(e.target.value)} autoComplete="new-password" /></div>
                    </div>
                    <div style={{ marginTop: 10 }}>
                      <button className="btn" onClick={async () => {
                        try {
                          await postPublic("/v1/auth/reset-password", { token: resetToken, new_password: newPw });
                          setResetMsg("Password updated. Sign in with your new password.");
                          setShowReset(false); setPassword("");
                        } catch (e: any) { setResetMsg(`Error: ${e.message}`); }
                      }}>Set new password</button>
                    </div>
                  </div>
                )}
                {resetMsg && <p className="small muted" role="status" style={{ marginTop: 10 }}>{resetMsg}</p>}
              </div>
            )}
          </>)}

          {mode === "register" && (<>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
              <div className="field" style={{ marginBottom: 0 }}><label htmlFor="re">Email</label><input id="re" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" /></div>
              <div className="field" style={{ marginBottom: 0 }}><label htmlFor="rp">Password (8+ characters)</label><input id="rp" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" /></div>
              <div className="field" style={{ marginBottom: 0 }}><label htmlFor="ro">Organization name</label><input id="ro" value={orgName} onChange={(e) => setOrgName(e.target.value)} placeholder="Acme Inc" /></div>
              <div className="field" style={{ marginBottom: 0 }}><label htmlFor="rpn">First project name</label><input id="rpn" value={projName} onChange={(e) => setProjName(e.target.value)} placeholder="support-agent" /></div>
            </div>
            <div className="row" style={{ marginTop: 14 }}>
              <button className="btn" onClick={async () => {
                try {
                  const d = await postPublic("/v1/auth/register", { email, password, org_name: orgName || "My Organization", project_name: projName || "my-agent-project" });
                  setCreds(d.api_key, d.project.id); await establishSession(d.api_key); setErr(""); load();
                } catch (e: any) { setErr(String(e.message || e)); }
              }}>Create account & project</button>
              <span className="small muted">Requires LOOP_ALLOW_REGISTRATION=true on the server.</span>
            </div>
          </>)}
        </div>
      </section>

      <section className="section">
        <div className="section-head"><div><div className="section-title">How Loop works</div><div className="section-desc">Three steps — no engineering knowledge needed to follow along.</div></div></div>
        <div className="statstrip" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
          <div><div className="stat-label">Step 1 — Record</div><div style={{ fontWeight: 600, marginTop: 4 }}>Your agent runs</div><div className="stat-note">The SDK quietly saves everything the agent did — questions, answers, tools, errors.</div></div>
          <div><div className="stat-label">Step 2 — Inspect</div><div style={{ fontWeight: 600, marginTop: 4 }}>See exactly what happened</div><div className="stat-note">Open any execution to replay its timeline step by step, in order.</div></div>
          <div><div className="stat-label">Step 3 — Prevent regressions</div><div style={{ fontWeight: 600, marginTop: 4 }}>Turn failures into tests</div><div className="stat-note">Promote any execution to a dataset case in one click. Quality gates then block bad changes automatically.</div></div>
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
