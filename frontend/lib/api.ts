const BASE = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

export function getKey(): string {
  if (typeof window === "undefined") return "";
  // Preferred: short-lived dashboard session token (sessionStorage, tab-scoped).
  // Fallback: raw API key kept only in sessionStorage while exchange is pending.
  return sessionStorage.getItem("loop_session")
    || sessionStorage.getItem("loop_fallback_key")
    || localStorage.getItem("loop_api_key") || "";
}
export function getProject(): string {
  if (typeof window === "undefined") return "";
  return localStorage.getItem("loop_project_id") || "";
}
export function setCreds(key: string, project: string) {
  // Never persist the long-lived API key in localStorage: keep it only as an
  // ephemeral fallback until establishSession() swaps in a session token.
  sessionStorage.setItem("loop_fallback_key", key);
  localStorage.removeItem("loop_api_key");
  localStorage.setItem("loop_project_id", project);
}

/**
 * Exchange a long-lived API key for a short-lived (8h) dashboard session
 * token. Returns true on success (browser then holds only the session).
 */
export async function establishSession(apiKey: string): Promise<boolean> {
  try {
    const r = await fetch(`${BASE}/v1/auth/session`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: apiKey }),
    });
    if (!r.ok) return false;
    const d = await r.json();
    sessionStorage.setItem("loop_session", d.session_token);
    sessionStorage.removeItem("loop_fallback_key");
    localStorage.removeItem("loop_api_key");
    return true;
  } catch {
    return false;
  }
}

export async function api(path: string, opts: RequestInit = {}): Promise<any> {
  const r = await fetch(`${BASE}${path}`, {
    ...opts,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${getKey()}`, ...(opts.headers || {}) },
  });
  const text = await r.text();
  let data: any = {};
  try { data = JSON.parse(text); } catch { data = { raw: text }; }
  if (!r.ok) throw new Error(data?.error?.message || `HTTP ${r.status}`);
  return data;
}

export async function apiPublic(path: string): Promise<any> {
  const r = await fetch(`${BASE}${path}`);
  return r.json();
}

export async function postPublic(path: string, body: unknown): Promise<any> {
  const r = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const text = await r.text();
  let data: any = {};
  try { data = JSON.parse(text); } catch { data = { raw: text }; }
  if (!r.ok) throw new Error(data?.error?.message || `HTTP ${r.status}`);
  return data;
}
