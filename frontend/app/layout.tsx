import "./globals.css";
import type { ReactNode } from "react";

export const metadata = { title: "Loop — Agent Testing & Replay", description: "Record, inspect, reproduce, evaluate, compare, gate AI agent executions." };

const LINKS: Array<[string, string]> = [
  ["/", "Overview"], ["/executions", "Executions"], ["/datasets", "Datasets"],
  ["/evaluations", "Evaluations"], ["/replays", "Replays"], ["/gates", "Quality gates"],
  ["/settings", "Settings & API keys"], ["/health", "System health"],
];

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="layout">
          <nav className="nav" aria-label="Primary">
            <div className="brand">LOOP<span>.</span></div>
            {LINKS.map(([href, label]) => (
              <a key={href} href={href}>{label}</a>
            ))}
            <div style={{ marginTop: "auto" }} className="muted">
              Record → Inspect → Reproduce → Evaluate → Compare → Gate
            </div>
          </nav>
          <main className="main">{children}</main>
        </div>
      </body>
    </html>
  );
}
