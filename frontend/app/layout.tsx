import "./globals.css";
import type { ReactNode } from "react";
import { Sidebar, TopBar } from "./components/Chrome";

export const metadata = {
  title: "Loop — Agent Testing & Replay",
  description: "Record, inspect, reproduce, evaluate, compare, and gate AI agent executions.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="shell">
          <Sidebar />
          <div className="workspace">
            <TopBar />
            <main className="main">{children}</main>
          </div>
        </div>
      </body>
    </html>
  );
}
