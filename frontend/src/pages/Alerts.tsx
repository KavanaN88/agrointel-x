import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useT } from "../i18n";
import type { AlertItem } from "../types";
import { Card, fmtDateTime, SevBadge, Spinner } from "../components/common";

type Filter = "all" | "crit" | "mod" | "low" | "unread";

export default function Alerts() {
  const { t, lang, pick } = useT();
  const [items, setItems] = useState<AlertItem[] | null>(null);
  const [f, setF] = useState<Filter>("all"); const [q, setQ] = useState("");
  const load = () => api<AlertItem[]>("/alerts?limit=200").then(setItems).catch(() => setItems([]));
  useEffect(() => { load(); }, []);
  const read = async (a: AlertItem) => { if (!a.is_read) { await api(`/alerts/${a.id}/read`, { method: "POST" }); load(); } };
  const shown = useMemo(() => (items ?? []).filter((a) =>
    (f === "all" || (f === "crit" && a.severity >= 3) || (f === "mod" && a.severity === 2) || (f === "low" && a.severity <= 1) || (f === "unread" && !a.is_read))
    && (!q || a.farm_name.toLowerCase().includes(q.toLowerCase()))), [items, f, q]);
  if (!items) return <Spinner />;
  const nUnread = items.filter((a) => !a.is_read).length, nCrit = items.filter((a) => a.severity >= 3).length;
  const tabs: [Filter, string][] = [["all", "al.all"], ["crit", "al.crit"], ["mod", "al.mod"], ["low", "al.low"], ["unread", "al.unread"]];
  return (
    <>
      <div className="row-between"><h1>{t("al.title")}</h1>{items.length > 0 && <button className="btn ghost" onClick={async () => { await api("/alerts/read-all", { method: "POST" }); load(); }}>{t("al.mark_all")}</button>}</div>
      <div className="stats">
        <div className="stat"><b>{items.length}</b><span>{t("al.total")}</span></div>
        <div className={`stat ${nCrit ? "warn" : ""}`}><b>{nCrit}</b><span>{t("al.critical_count")}</span></div>
        <div className="stat"><b>{nUnread}</b><span>{t("al.unread_count")}</span></div>
      </div>
      {items.length === 0 ? (
        <Card><div className="empty"><b>🌱 {t("al.caught_up")}</b>{t("al.caught_up_d")}</div><div style={{ textAlign: "center" }}><Link className="btn primary" to="/app/farms">{t("al.view_farms")}</Link></div></Card>
      ) : (
        <>
          <div className="filters">
            {tabs.map(([k, l]) => <button key={k} className={`pill ${f === k ? "on" : ""}`} onClick={() => setF(k)}>{t(l)}</button>)}
            <input placeholder={t("al.search")} value={q} onChange={(e) => setQ(e.target.value)} aria-label={t("al.search")} />
          </div>
          {shown.length === 0 && <p className="muted">{t("al.none")}</p>}
          <div className="alerts">{shown.map((a) => (
            <article key={a.id} className={`card alert sev-b-${a.severity} ${a.is_read ? "" : "unread"}`} onClick={() => read(a)}>
              <header><SevBadge severity={a.severity} /><b>{pick(a.title)}</b>{a.resolved_at && <span className="adv-pill normal" style={{ marginLeft: 8 }}>{t("adv.resolved")}</span>}<time>{fmtDateTime(a.created_at, lang)}</time></header>
              <p>{pick(a.message)}</p>
              {a.details?.action && <div className="action-box"><b>{t("al.action")}:</b> {pick(a.details.action)}</div>}
              <footer>
                <Link to={`/app/farms/${a.farm_id}`}>{a.farm_name} →</Link>
                {!a.resolved_at && <button className="btn ghost sm" onClick={(e) => { e.stopPropagation(); api(`/alerts/${a.id}/resolve`, { method: "PATCH" }).then(load); }}>{t("adv.mark_resolved")}</button>}
                <span className="deliv">{t("al.deliveries")}: {a.deliveries?.map((d) => <i key={d.channel} className={`dv dv-${d.status}`} title={d.detail}>{t(`ch.${d.channel}`)} · {t(`del.${d.status}`)}</i>)}</span>
              </footer>
            </article>))}</div>
        </>
      )}
    </>
  );
}
