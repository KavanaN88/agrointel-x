import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { useT } from "../../i18n";
import type { FarmSummary, Observation } from "../../types";
import { fmtDate } from "../common";
import Reveal from "../premium/Reveal";

const COL: Record<string, string> = { healthy: "#22C55E", moderate: "#FBBF24", stress: "#F87171" };
interface Rec { id: string; priority: number; action: Record<string, string> | string }

const DEMO_FARMS = [
  { id: "d1", name: "Farm Alpha", crop_type: "rice", area_ha: 5, health_status: "healthy", current_ndvi: 0.72, trend: 1 },
  { id: "d2", name: "Farm Beta", crop_type: "maize", area_ha: 3.2, health_status: "moderate", current_ndvi: 0.51, trend: -1 },
  { id: "d3", name: "Farm Gamma", crop_type: "ragi", area_ha: 2.1, health_status: "stress", current_ndvi: 0.33, trend: -1 },
] as const;
const DEMO_OBS = [0.52, 0.58, 0.63, 0.66, 0.72].map((v, i) => ({ id: `o${i}`, date: new Date(2026, 5 + i, 14).toISOString(), ndvi: v, cloud: [12, 4, 25, 8, 3][i] }));

function trendOf(f: FarmSummary): number { return f.anomaly_state === "WORSENING" || f.anomaly_state === "NEW" ? -1 : f.anomaly_state === "IMPROVING" ? 1 : 0; }

/** "Mission control" band: AI crop insights, selected farm, observation radar, timeline and health distribution.
 *  Signed in: stored data only. Signed out: clearly labelled demonstration data. */
export default function MissionControl() {
  const { t, lang, pick } = useT(); const { user } = useAuth();
  const [farms, setFarms] = useState<FarmSummary[] | null>(null);
  const [err, setErr] = useState("");
  const [selId, setSelId] = useState<string>("");
  const [obs, setObs] = useState<Observation[] | null>(null);
  const [recs, setRecs] = useState<Rec[] | null>(null);
  const demo = !user;

  useEffect(() => {
    if (!user) { setFarms(null); return; }
    let live = true;
    api<FarmSummary[]>("/farms").then((f) => { if (live) { setFarms(f); setSelId((s) => s || f[0]?.id || ""); } }).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [user]);
  const farm = farms?.find((f) => f.id === selId) ?? null;
  useEffect(() => {
    setObs(null); setRecs(null);
    if (!farm) return;
    let live = true;
    api<Observation[]>(`/farms/${farm.id}/observations?limit=24`).then((o) => live && setObs(o)).catch(() => live && setObs([]));
    api<{ recommendations: Rec[] }>(`/insights/farms/${farm.id}`).then((r) => live && setRecs(r.recommendations ?? [])).catch(() => live && setRecs([]));
    return () => { live = false; };
  }, [farm?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  const counts = useMemo(() => {
    const c = { healthy: 0, moderate: 0, stress: 0, none: 0 };
    if (demo) { DEMO_FARMS.forEach((f) => { c[f.health_status as "healthy"]++; }); return c; }
    (farms ?? []).forEach((f) => { if (f.health_status) c[f.health_status]++; else c.none++; });
    return c;
  }, [farms, demo]);
  const total = counts.healthy + counts.moderate + counts.stress + counts.none;
  const ask = (q: string) => window.dispatchEvent(new CustomEvent("agriagent:ask", { detail: { question: q, farmId: farm?.id } }));
  const usable = (obs ?? []).filter((o) => o.usable);
  const series = (obs ?? []).slice().reverse();

  return (
    <section id="platform" className="wc-mc" aria-labelledby="mc-title">
      <Reveal className="wc-mc-head">
        <p className="wc-eyebrow">{t("wc.mc.eyebrow")}</p>
        <h2 id="mc-title">{t("wc.mc.title")}</h2>
        <p className="wc-desc">{demo ? t("wc.mc.demo") : farms?.length ? t("wc.mc.real") : t("wc.mc.none")}</p>
        {demo && <p className="wc-banner" role="note">{t("pf.demo_banner")}</p>}
        {err && <p className="wc-banner err" role="alert">{err}</p>}
      </Reveal>

      <div className="wc-mc-grid">
        {/* left: AI crop insights */}
        <Reveal className="wc-glass wc-insights">
          <h3>{t("wc.ins.title")}</h3>
          <h4>{t("wc.ins.pred")}</h4>
          {(demo ? DEMO_FARMS.map((f) => ({ ...f, id: f.id, trend: f.trend })) : (farms ?? []).map((f) => ({ ...f, trend: trendOf(f) }))).slice(0, 5).map((f) => (
            <button key={f.id} type="button" className={`wc-farm ${f.id === selId ? "on" : ""}`} onClick={() => !demo && setSelId(f.id)} disabled={demo} aria-pressed={f.id === selId}>
              <span className="dot" style={{ background: COL[f.health_status ?? ""] ?? "#74839A" }} />
              <span className="nm"><b>{f.name}</b><small>{t(`crop.${f.crop_type}`)} · {f.health_status ? t(`h.${f.health_status}`) : t("pf.no_obs").split(" — ")[0]}</small></span>
              <span className={`tr ${f.trend > 0 ? "up" : f.trend < 0 ? "down" : ""}`} aria-label={f.trend > 0 ? t("state.IMPROVING") : f.trend < 0 ? t("state.WORSENING") : ""}>{f.trend > 0 ? "↗" : f.trend < 0 ? "↘" : "→"}</span>
            </button>
          ))}
          {!demo && farms?.length === 0 && <p className="wc-empty">{t("dash.no_farms")} <Link to="/app/farms/new" className="wc-link">{t("dash.add_farm")}</Link></p>}

          <h4>{t("wc.ins.stress")}</h4>
          {(demo ? [{ id: "x", name: "Farm Beta", state: "NEW" }] : (farms ?? []).filter((f) => f.anomaly_state && !["NONE", "RESOLVED", "IMPROVING"].includes(f.anomaly_state)).map((f) => ({ id: f.id, name: f.name, state: f.anomaly_state as string }))).map((f) => (
            <div key={f.id} className="wc-stress"><b>{f.name}</b><span>{t(`state.${f.state}`)}</span>{!demo && <Link to={`/app/health?farm=${f.id}`} className="wc-link">{t("wc.inspect")}</Link>}</div>
          ))}
          {!demo && (farms ?? []).length > 0 && !(farms ?? []).some((f) => f.anomaly_state && !["NONE", "RESOLVED", "IMPROVING"].includes(f.anomaly_state)) && <p className="wc-empty">{t("wc.ins.no_stress")}</p>}
          <p className="wc-note">{t("wc.ins.stress_note")}</p>

          <h4>{t("pf.c.ai")}</h4>
          {demo ? <p className="wc-empty">{t("pf.recs_demo")}: {t("wc.ins.demo_rec")}</p>
            : recs === null ? <p className="wc-empty">…</p> : recs.length === 0 ? <p className="wc-empty">{t("pf.no_recs")}</p>
            : <ul className="wc-recs">{recs.slice(0, 3).map((r) => <li key={r.id}><i>›</i>{typeof r.action === "string" ? r.action : pick(r.action as { en: string; kn: string })}</li>)}</ul>}
        </Reveal>

        {/* centre: timeline + distribution */}
        <div className="wc-centre">
          <Reveal className="wc-glass" delay={80}>
            <h3>{t("wc.tl.title")}</h3>
            <div className="wc-timeline" role="list" tabIndex={0}>
              {demo ? DEMO_OBS.map((o) => <div key={o.id} role="listitem" className="wc-obs"><time>{fmtDate(o.date, lang)}</time><b>NDVI {o.ndvi.toFixed(2)}</b><small>Sentinel-2 · {t("pf.cloud")} {o.cloud}%</small><em className="wc-demo">{t("pf.demo_tag")}</em></div>)
                : !farm ? <p className="wc-empty">{t("wc.tl.pick")}</p>
                : obs === null ? <p className="wc-empty">…</p>
                : series.length === 0 ? <p className="wc-empty">{t("wc.tl.none")} <Link className="wc-link" to={`/app/health?farm=${farm.id}`}>{t("mon.run")}</Link></p>
                : series.map((o) => <Link role="listitem" key={o.id} className={`wc-obs ${o.usable ? "" : "bad"}`} to={`/app/health?farm=${farm.id}`}><time>{fmtDate(o.acquired_at, lang)}</time><b>{o.usable && o.ndvi_mean != null ? `NDVI ${o.ndvi_mean.toFixed(2)}` : t("wc.tl.unusable")}</b><small>{o.source === "synthetic" ? "SYNTHETIC DEMO" : "Sentinel-2"} · {t("pf.cloud")} {o.cloud_cover_farm != null ? `${(o.cloud_cover_farm * 100).toFixed(0)}%` : "—"}</small></Link>)}
            </div>
            <i className="wc-timeline-line" aria-hidden />
          </Reveal>
          <Reveal className="wc-glass" delay={140}>
            <h3>{t("wc.dist.title")}</h3>
            {total === 0 && !demo ? <p className="wc-empty">{t("wc.dist.none")}</p> : (
              <ul className="wc-bars">{([["healthy", "h.healthy"], ["moderate", "h.moderate"], ["stress", "h.stress"], ["none", "wc.dist.na"]] as const).map(([k, lab]) => (
                <li key={k}><span>{t(lab)}</span><div className="bar"><i style={{ width: `${total ? (counts[k] / total) * 100 : 0}%`, background: COL[k] ?? "#74839A" }} /></div><b>{counts[k]}</b></li>))}</ul>)}
            {demo && <p className="wc-note">{t("pf.demo_tag")}</p>}
          </Reveal>
        </div>

        {/* right: selected farm + radar */}
        <div className="wc-right">
          <Reveal className="wc-glass" delay={100}>
            <h3>{t("wc.sf.title")}</h3>
            {demo ? <Metrics rows={[["Farm ID", "FARM-001"], [t("farm.area"), "5.0 ha"], [t("farm.crop"), t("crop.rice")], ["NDVI", "0.72"], [t("pf.c.health"), t("h.healthy")], [t("pf.lp.monitor"), t("pf.lp.active")]]} demo />
              : farm ? <Metrics rows={[[t("farm.name"), farm.name], [t("farm.area"), `${farm.area_ha.toFixed(2)} ha`], [t("farm.crop"), t(`crop.${farm.crop_type}`)], ["NDVI", farm.current_ndvi != null ? farm.current_ndvi.toFixed(2) : "—"], [t("pf.c.health"), farm.health_status ? t(`h.${farm.health_status}`) : t("pf.no_data")], [t("pf.lp.monitor"), t(`pf.mon.${farm.monitoring_status}`)]]} />
              : <p className="wc-empty">{t("wc.tl.pick")}</p>}
            {farm && <div className="wc-actions"><Link to={`/app/farms/${farm.id}`} className="wc-btn primary sm">{t("dash.view")}</Link><Link to={`/app/farms/${farm.id}/3d`} className="wc-btn ghost sm">3D</Link></div>}
          </Reveal>
          <Reveal className="wc-glass" delay={160}>
            <h3>{t("wc.radar.title")}</h3>
            <Radar items={demo ? DEMO_OBS.map((o) => ({ d: o.date, c: o.cloud / 100, ok: true })) : usable.map((o) => ({ d: o.acquired_at, c: o.cloud_cover_farm ?? o.cloud_cover_scene ?? 0, ok: true }))} />
            <p className="wc-note">{t("wc.radar.note")}</p>
          </Reveal>
        </div>
      </div>

      <Reveal className="wc-ask" delay={80}>
        <form onSubmit={(e) => { e.preventDefault(); const v = new FormData(e.currentTarget).get("q") as string; if (v && v.trim().length >= 2) { if (!user) { window.location.assign("/login"); return; } ask(v.trim()); (e.currentTarget as HTMLFormElement).reset(); } }}>
          <span aria-hidden>✦</span><input name="q" maxLength={500} placeholder={t("wc.ask.ph")} aria-label={t("wc.ask.ph")} /><button type="submit">{user ? t("bot.send") : t("w.login")}</button>
        </form>
        <div className="wc-chips">{["pf.ai.s1", "pf.ai.s2", "pf.ai.s4"].map((k) => <button key={k} type="button" onClick={() => user ? ask(t(k)) : window.location.assign("/login")}>{t(k)}</button>)}</div>
      </Reveal>
    </section>
  );
}

function Metrics({ rows, demo }: { rows: [string, string][]; demo?: boolean }) {
  const { t } = useT();
  return <>{demo && <em className="wc-demo">{t("pf.demo_tag")}</em>}<dl className="wc-metrics">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl></>;
}

/** Observation radar: angle = acquisition date over the shown span, distance from the centre = cloud cover (closer is clearer). */
function Radar({ items }: { items: { d: string; c: number; ok: boolean }[] }) {
  const { t } = useT();
  const ts = items.map((i) => +new Date(i.d)); const lo = Math.min(...ts), hi = Math.max(...ts); const span = hi - lo || 1;
  const R = 80;
  return (
    <svg className="wc-radar" viewBox="-100 -100 200 200" role="img" aria-label={t("wc.radar.title")}>
      {[0.25, 0.5, 0.75, 1].map((r) => <circle key={r} r={R * r} className="ring" />)}
      <line x1={-R} x2={R} className="ring" /><line y1={-R} y2={R} className="ring" />
      <g className="sweep"><path d={`M0 0 L${R} 0 A${R} ${R} 0 0 0 ${R * Math.cos(-0.6)} ${R * Math.sin(-0.6)} Z`} /></g>
      {items.map((i, k) => { const a = ((+new Date(i.d) - lo) / span) * Math.PI * 1.7 - Math.PI / 2; const r = 12 + Math.min(1, Math.max(0, i.c)) * (R - 18);
        return <circle key={k} cx={Math.cos(a) * r} cy={Math.sin(a) * r} r="4" className="pt"><title>{`${new Date(i.d).toLocaleDateString()} · ${t("pf.cloud")} ${(i.c * 100).toFixed(0)}%`}</title></circle>; })}
      <circle r="3" className="core" />
      {items.length === 0 && <text y="4" textAnchor="middle" className="empty">{t("wc.tl.none")}</text>}
    </svg>
  );
}
