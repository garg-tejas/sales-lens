"use client";

import type { ReactNode } from "react";
import { ConnectionProvider } from "../components/connection-context";
import { AccessGate } from "../components/access-gate";
import { Header } from "../components/header";

export function ClientLayout({ children }: { children: ReactNode }) {
  return (
    <ConnectionProvider>
      <Header />
      <AccessGate />
      <div id="main-content">{children}</div>
    </ConnectionProvider>
  );
}
