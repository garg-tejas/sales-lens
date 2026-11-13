"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ConnectionStatus } from "./connection-status";
import { useConnection } from "./connection-context";
export function Header() {
  const pathname = usePathname();
  const { status } = useConnection();
  return <><a className="skip-link" href="#main-content">Skip to workspace</a><header className="app-header"><div className="app-header-inner"><Link href="/" className="app-brand"><span className="brand-mark" aria-hidden="true">SL</span><span>SalesLens<small>Recorded conversation review</small></span></Link><nav aria-label="Main navigation"><Link href="/" aria-current={pathname === "/" ? "page" : undefined}>New recording</Link><Link href="/calls" aria-current={pathname?.startsWith("/calls") ? "page" : undefined}>Recording library</Link>{status ? <div className="header-connection"><ConnectionStatus status={status} /></div> : null}</nav></div></header></>;
}
