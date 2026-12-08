import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { useT } from "../../i18n";
import type { AlertItem, FarmSummary } from "../../types";

export interface NavItem { key: string; to: string; anchor?: string }
/** Pages of the signed-in app. Every entry is a real route. */
export const APP_PAGES: NavItem[] = [
  { key: "nav.dashboard", to: "/app" }, { key: "nav.maps", to: "/app/maps" }, { key: "nav.health", to: "/app/health" }, { key: "nav.soil", to: "/app/soil" }, { key: "nav.soilcolor", to: "/app/soil-color" },
  { key: "nav.weather", to: "/app/weather" }, { key: "nav.yield", to: "/app/yield" }, { key: "nav.advisor", to: "/app/advisor" }, { key: "nav.assistant", to: "/app/assistant" }, { key: "nav.farms", to: "/app/farms" },
  { key: "nav.alerts", to: "/app/alerts" }, { key: "nav.reports", to: "/app/reports" }, { key: "nav.intel", to: "/app/intelligence" }, { key: "nav.tech", to: "/app/agents" }, { key: "nav.cloud", to: "/app/cloud" }, { key: "nav.settings", to: "/app/settings" },
];

/** Command-palette style search over pages and (when signed in) the user's farms. */
export function SearchButton({ pages }: { pages: { label: string; to: string }[] }) {
  const { t } = useT(); const { user } = useAuth(); const nav = useNavigate();
  const [open, setOpen] = useState(false); const [q, setQ] = useState(""); const [farms, setFarms] = useState<FarmSummary[]>([]); const [i, setI] = useState(0);
  const input = useRef<HTMLInputElement>(null); const opener = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (open && user) api<FarmSummary[]>("/farms").then(setFarms).catch(() => setFarms([])); if (open) setTimeout(() => input.current?.focus(), 20); }, [open, user]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setOpen(true); } if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, []);
  const items = useMemo(() => {
    const all = [...pages.map((p) => ({ ...p, kind: t("pf.search.page") })), ...farms.map((f) => ({ label: f.name, to: `/app/farms/${f.id}`, kind: t("pf.search.farm") }))];
    const s = q.trim().toLowerCase();
    return (s ? all.filter((x) => x.label.toLowerCase().includes(s)) : all).slice(0, 9);
  }, [q, pages, farms, t]);
  useEffect(() => setI(0), [q]);
  const go = (to: string) => { setOpen(false); setQ(""); if (to.startsWith("#")) { document.querySelector(to)?.scrollIntoView({ behavior: "smooth" }); history.replaceState(null, "", to); } else nav(to); opener.current?.focus(); };
  return (
    <>
      <button ref={opener} type="button" className="pf-iconbtn" onClick={() => setOpen(true)} aria-label={t("pf.search")} title={`${t("pf.search")} (Ctrl+K)`}>⌕</button>
      {open && (
        <div className="pf-modal" role="dialog" aria-modal="true" aria-label={t("pf.search")} onMouseDown={(e) => e.target === e.currentTarget && setOpen(false)}>
          <div className="pf-modal-box">
            <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("pf.search.ph")} aria-label={t("pf.search")}
              onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setI((x) => Math.min(x + 1, items.length - 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setI((x) => Math.max(x - 1, 0)); } else if (e.key === "Enter" && items[i]) go(items[i].to); }} />
            <ul role="listbox">{items.map((x, n) => <li key={x.to + x.label} role="option" aria-selected={n === i}><button type="button" className={n === i ? "on" : ""} onMouseEnter={() => setI(n)} onClick={() => go(x.to)}><span>{x.label}</span><em>{x.kind}</em></button></li>)}
              {!items.length && <li className="pf-none">{t("pf.search.none")}</li>}</ul>
          </div>
        </div>
      )}
    </>
  );
}

/** Notification bell for signed-in users: unread count, latest alerts, mark all read. */
export function BellButton() {
  const { t, pick } = useT(); const { user } = useAuth();
  const [n, setN] = useState(0); const [open, setOpen] = useState(false); const [items, setItems] = useState<AlertItem[] | null>(null); const [err, setErr] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (!user) return; const load = () => api<{ count: number }>("/alerts/unread-count").then((r) => setN(r.count)).catch(() => {}); load(); const id = setInterval(load, 60000); return () => clearInterval(id); }, [user]);
  useEffect(() => { if (!open) return; setErr(""); api<AlertItem[]>("/alerts?limit=6").then(setItems).catch((e) => setErr(e.message)); const out = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); }; const k = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false); document.addEventListener("mousedown", out); window.addEventListener("keydown", k); return () => { document.removeEventListener("mousedown", out); window.removeEventListener("keydown", k); }; }, [open]);
  if (!user) return null;
  const readAll = () => api("/alerts/read-all", { method: "POST" }).then(() => { setN(0); setItems((l) => l && l.map((a) => ({ ...a, is_read: true }))); }).catch((e) => setErr(e.message));
  return (
    <div className="pf-pop" ref={box}>
      <button type="button" className="pf-iconbtn" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`${t("nav.alerts")}${n ? ` (${n})` : ""}`}>🔔{n > 0 && <b className="pf-badge">{n > 9 ? "9+" : n}</b>}</button>
      {open && (
        <div className="pf-popbox" role="dialog" aria-label={t("nav.alerts")}>
          <header><b>{t("nav.alerts")}</b>{n > 0 && <button type="button" onClick={readAll}>{t("al.mark_all")}</button>}</header>
          {err && <p className="pf-missing">{err}</p>}
          {items === null && !err && <p className="pf-sub">…</p>}
          {items?.length === 0 && <p className="pf-sub">{t("al.none")}</p>}
          <ul>{items?.map((a) => <li key={a.id} className={a.is_read ? "" : "unread"}><Link to="/app/alerts" onClick={() => setOpen(false)}><b>{pick(a.title)}</b><small>{a.farm_name} · {new Date(a.created_at).toLocaleDateString()}</small></Link></li>)}</ul>
          <Link to="/app/alerts" className="pf-viewall" onClick={() => setOpen(false)}>{t("pf.view_all")}</Link>
        </div>
      )}
    </div>
  );
}
