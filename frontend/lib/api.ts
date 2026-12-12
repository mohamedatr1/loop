const BASE = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

export function getKey(): string {
  if (typeof window === "undefined") return "";
  return localStorage.getItem("loop_api_key") || "";
}
export function getProject(): string {
  if (typeof window === "undefined") return "";
  return localStorage.getItem("loop_project_id") || "";
}
export function setCreds(key: string, project: string) {
  localStorage.setItem("loop_api_key", key);
  localStorage.setItem("loop_project_id", project);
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
