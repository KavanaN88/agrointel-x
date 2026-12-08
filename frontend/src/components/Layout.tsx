import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import ErrorBoundary from "./ErrorBoundary";
import AppBackground from "./AppBackground";
import { api } from "../api";
import { useAuth } from "../auth";
import { useT } from "../i18n";
import { LangSwitch, Logo } from "./common";
import ChatWidget from "./ChatWidget";
import { APP_PAGES, BellButton, SearchButton } from "./premium/HeaderTools";

type Item = { to: string; key: string; icon: string; end?: boolean };
const GROUPS: { key: string; items: Item[] }[] = [
  { key: "nav.g.monitor", items: [
    { to: "/app", key: "nav.overview", icon: "▦", end: true }, { to: "/app/maps", key: "nav.maps", icon: "◎" }, { to: "/app/health", key: "nav.health", icon: "🌿" }, { to: "/app/weather", key: "nav.weather", icon: "☁" } ] },
  { key: "nav.g.soil", items: [
    { to: "/app/soil", key: "nav.soil", icon: "◍" }, { to: "/app/soil-color", key: "nav.soilcolor", icon: "◐" }, { to: "/app/yield", key: "nav.yield", icon: "▥" } ] },
  { key: "nav.g.ai", items: [
    { to: "/app/advisor", key: "nav.advisor", icon: "🧑‍🌾" }, { to: "/app/assistant", key: "nav.assistant", icon: "🤖" }, { to: "/app/intelligence", key: "nav.intel", icon: "✦" }, { to: "/app/whatif", key: "nav.whatif", icon: "⇄" } ] },
  { key: "nav.g.manage", items: [
    { to: "/app/farms", key: "nav.farms", icon: "⌖" }, { to: "/app/alerts", key: "nav.alerts", icon: "🔔" }, { to: "/app/reports", key: "nav.reports", icon: "⬇" }, { to: "/app/cloud", key: "nav.cloud", icon: "☁" }, { to: "/app/settings", key: "nav.settings", icon: "⚙" } ] },
];

export default function Layout() {
  const { t } = useT(); const { user, signOut } = useAuth(); const loc = useLocation();
  const [unread, setUnread] = useState(0);
  const [tech, setTech] = useState(false);
  useEffect(() => { api<{ technical_monitoring: boolean }>("/farm-intel/access").then((r) => setTech(r.technical_monitoring)).catch(() => setTech(false)); }, []);
  const [openG, setOpenG] = useState<string | null>(null);
  const [sheet, setSheet] = useState(false);
  const bar = useRef<HTMLElement>(null);
  useEffect(() => {
    const load = () => api<{ count: number }>("/alerts/unread-count").then((r) => setUnread(r.count)).catch(() => {});
    load(); const id = setInterval(load, 60000); return () => clearInterval(id);
  }, []);
  useEffect(() => { setOpenG(null); setSheet(false); }, [loc.pathname]);
  useEffect(() => {
    const off = (e: MouseEvent) => { if (bar.current && !bar.current.contains(e.target as Node)) setOpenG(null); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpenG(null); setSheet(false); } };
    document.addEventListener("mousedown", off); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, []);
  const link = (i: Item) => (
    <NavLink key={i.to} to={i.to} end={i.end}><span className="ni" aria-hidden="true">{i.icon}</span>{t(i.key)}{i.key === "nav.alerts" && unread > 0 && <span className="count">{unread}</span>}</NavLink>
  );
  const groups = GROUPS.map((g) => (g.key === "nav.g.manage" && tech ? { ...g, items: [...g.items.slice(0, 4), { to: "/app/agents", key: "nav.tech", icon: "⌘" }, ...g.items.slice(4)] } : g));
  const activeGroup = groups.find((g) => g.items.some((i) => (i.end ? loc.pathname === i.to : loc.pathname.startsWith(i.to))))?.key;
  return (
    <div className="shell tn-shell">
      <AppBackground />
      <header className="tn" ref={bar}>
        <div className="tn-in">
          <NavLink to="/app" className="tn-logo" aria-label="AgriAgent Cloud"><Logo small /></NavLink>
          <nav className="tn-nav" aria-label="Main">
            {groups.map((g) => (
              <div key={g.key} className={`tn-g ${openG === g.key ? "open" : ""} ${activeGroup === g.key ? "act" : ""}`}>
                <button className="tn-b" aria-haspopup="true" aria-expanded={openG === g.key} onClick={() => setOpenG(openG === g.key ? null : g.key)}>
                  {t(g.key)}{g.key === "nav.g.manage" && unread > 0 && <i className="dot" />}<span className="car" aria-hidden="true">▾</span>
                </button>
                <div className="tn-menu" role="menu">{g.items.map(link)}</div>
              </div>))}
          </nav>
          <div className="tn-tools">
            <SearchButton pages={APP_PAGES.map((p) => ({ label: t(p.key), to: p.to }))} /><BellButton />
            <div className="tn-lang"><LangSwitch /></div>
            <div className="who"><span className="avatar">{(user?.full_name ?? "?").slice(0, 1).toUpperCase()}</span><span className="name">{user?.full_name}</span><button className="btn ghost sm" onClick={signOut}>{t("nav.logout")}</button></div>
            <button className="tn-burger" aria-label="menu" aria-expanded={sheet} onClick={() => setSheet(!sheet)}>{sheet ? "✕" : "☰"}</button>
          </div>
        </div>
        {sheet && (
          <div className="tn-sheet">
            {groups.map((g) => <div key={g.key}><h6>{t(g.key)}</h6><div className="tn-grid">{g.items.map(link)}</div></div>)}
            <div className="tn-sheet-foot"><LangSwitch /><button className="btn ghost sm" onClick={signOut}>{t("nav.logout")}</button></div>
          </div>)}
      </header>
      <div className="main">
        <main className="page"><ErrorBoundary key={loc.pathname}><Outlet /></ErrorBoundary></main>
        <ChatWidget />
        <footer className="page-foot">{t("foot.note")}</footer>
      </div>
    </div>
  );
}
