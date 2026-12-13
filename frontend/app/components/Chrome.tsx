"use client";
import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { api, apiPublic, getProject } from "../../lib/api";

const IC = {
  stroke: { fill: "none", stroke: "currentColor", strokeWidth: 1.6, strokeLinecap: "round" as const, strokeLinejoin: "round" as const },
};

export function Icon({ name }: { name: string }) {
  const p: Record<string, React.ReactNode> = {
    grid: (<><rect x="3.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="3.5" y="13.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="13.5" width="7" height="7" rx="1.5" /></>),
    list: (<><line x1="8.5" y1="6" x2="20" y2="6" /><line x1="8.5" y1="12" x2="20" y2="12" /><line x1="8.5" y1="18" x2="20" y2="18" /><line x1="4" y1="6" x2="4.01" y2="6" /><line x1="4" y1="12" x2="4.01" y2="12" /><line x1="4" y1="18" x2="4.01" y2="18" /></>),
    pulse: (<polyline points="3 12 8 12 11 5 14.5 19 17 12 21 12" />),
    db: (<><ellipse cx="12" cy="5.5" rx="8" ry="3" /><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13" /><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3" /></>),
    check: (<><circle cx="12" cy="12" r="8.5" /><polyline points="8.3 12.4 11 15 15.8 9.6" /></>),
    replay: (<><path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1L3.5 8.5" /><polyline points="3.5 3.5 3.5 8.5 8.5 8.5" /></>),
    shield: (<><path d="M12 3l7 2.8V11c0 4.6-3 8.1-7 10-4-1.9-7-5.4-7-10V5.8z" /><polyline points="9 11.5 11.2 13.7 15 9.8" /></>),
    sliders: (<><line x1="4" y1="8" x2="13.5" y2="8" /><circle cx="16.5" cy="8" r="2.2" /><line x1="18.7" y1="8" x2="20" y2="8" /><line x1="4" y1="16" x2="6.8" y2="16" /><circle cx="9.8" cy="16" r="2.2" /><line x1="12" y1="16" x2="20" y2="16" /></>),
  };
  return (<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" {...IC.stroke}>{p[name]}</svg>);
}

const GROUPS: Array<{ label: string; links: Array<[string, string, string]> }> = [
  { label: "Observe", links: [["/", "Overview", "grid"], ["/executions", "Executions", "list"], ["/health", "System health", "pulse"]] },
  { label: "Evaluate", links: [["/datasets", "Datasets", "db"], ["/evaluations", "Evaluations", "check"], ["/replays", "Replays", "replay"], ["/gates", "Quality gates", "shield"]] },
  { label: "Configure", links: [["/settings", "Settings & API keys", "sliders"]] },
];

export function Sidebar() {
  const path = usePathname() || "/";
  const isActive = (href: string) => (href === "/" ? path === "/" : path === href || path.startsWith(href + "/"));
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">L</span>
        <span>
          <span className="brand-name">Loop</span>
          <span className="brand-sub" style={{ display: "block" }}>Agent reliability</span>
        </span>
      </div>
      <div className="nav-groups">
        {GROUPS.map((g) => (
          <div className="nav-group" key={g.label}>
            <div className="nav-group-label">{g.label}</div>
            {g.links.map(([href, label, icon]) => (
              <a key={href} href={href} className={`nav-item${isActive(href) ? " active" : ""}`} aria-current={isActive(href) ? "page" : undefined}>
                <Icon name={icon} />{label}
              </a>
            ))}
          </div>
        ))}
      </div>
      <div className="sidebar-foot">
        <div className="user-row">
          <span className="avatar" aria-hidden="true">OP</span>
          <span>
            <span className="user-name">Operator</span>
            <span className="user-role" style={{ display: "block" }}>Project owner</span>
          </span>
        </div>
        <div className="foot-note">
          Record → Inspect → Reproduce<br />Evaluate → Compare → Gate
        </div>
      </div>
    </aside>
  );
}

const CRUMB: Record<string, string> = {
  "/": "Overview", "/executions": "Executions", "/datasets": "Datasets", "/evaluations": "Evaluations",
  "/replays": "Replays", "/gates": "Quality gates", "/settings": "Settings & API keys", "/health": "System health",
};

export function TopBar() {
  const path = usePathname() || "/";
  const [up, setUp] = useState<boolean | null>(null);
  const [isDemo, setIsDemo] = useState(false);
  useEffect(() => {
    let cancelled = false;
    const attempt = (n: number) => {
      if (cancelled) return;
      const pid = getProject();
      if (!pid) {
        // Connect-link credentials are stored by the page effect; retry while
        // hydration completes (slow machines / heavy load can take seconds).
        if (n < 30) setTimeout(() => attempt(n + 1), 1000);
        return;
      }
      api(`/v1/projects/${pid}`)
        .then((p) => { if (!cancelled && String(p.name || "").toLowerCase().includes("demo")) setIsDemo(true); })
        .catch(() => { /* not connected yet */ });
    };
    attempt(0);
    return () => { cancelled = true; };
  }, [path]);
  useEffect(() => {
    let alive = true;
    const probe = () => apiPublic("/health").then(() => alive && setUp(true)).catch(() => alive && setUp(false));
    probe();
    const id = setInterval(probe, 30000);
    return () => { alive = false; clearInterval(id); };
  }, []);
  const here = CRUMB[path] || (path.startsWith("/executions/") ? "Execution detail" : "Loop");
  return (
    <header className="topbar">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href="/">Loop</a>
        <span className="sep" aria-hidden="true">/</span>
        <span className="here" aria-current="page">{here}</span>
        {isDemo && <span className="badge strong" role="status">Demo · synthetic data</span>}
      </nav>
      <div className="topbar-right">
        <span className="health-pill" role="status">
          <span className={`health-sq${up === false ? " down" : ""}`} aria-hidden="true" />
          {up === null ? "Checking backend…" : up ? "Backend operational" : "Backend unreachable"}
        </span>
        <a href="http://localhost:8000/docs" target="_blank" rel="noreferrer">API docs</a>
      </div>
    </header>
  );
}
