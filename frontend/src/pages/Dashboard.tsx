import OverviewCards from "../components/premium/OverviewCards";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ImageOverlay, MapContainer, Polygon, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import { api, blobUrl } from "../api";
import { useAuth } from "../auth";
import { useMonitorJob } from "../hooks";
import { useT } from "../i18n";
import type { Dashboard as D, Insights, MonStatus, Observation } from "../types";
import { Card, fmtDate, fmtDateTime, HealthBadge, pct, SevBadge, Spinner, StateBadge } from "../components/common";
import TrendChart from "../components/TrendChart";
import FarmsMap from "../components/FarmsMap";
import InvestigationPanel from "../components/InvestigationPanel";
import AgentStatus from "../components/AgentStatus";
import WhatIf from "../components/WhatIf";
import GlobeOverview from "../components/dash/GlobeOverview";
import RecentActivity from "../components/dash/RecentActivity";

const ring = (b: GeoJSON.Polygon): [number, number][] => b.coordinates[0].map(([x, y]) => [y, x]);
function Fit({ b }: { b: L.LatLngBoundsExpression }) { const m = useMap(); useEffect(() => { m.fitBounds(b, { padding: [14, 14] }); }, [b, m]); return null; }

export default function Dashboard() {
  const { t, lang, pick } = useT(); const { user } = useAuth();
  const [d, setD] = useState<D | null>(null); const [err, setErr] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const [ins, setIns] = useState<Insights | null>(null); const [st, setSt] = useState<MonStatus | null>(null);
  const [scen, setScen] = useState("healthy"); const [obs, setObs] = useState<Observation[]>([]); const [img, setImg] = useState<string | null>(null);

  const loadAll = useCallback(() => { api<D>("/dashboard").then((x) => { setD(x); setSel((c) => c ?? x.farms[0]?.id ?? null); }).catch((e) => setErr(e.message)); }, []);
  useEffect(loadAll, [loadAll]);
  const loadFarm = useCallback(() => {
    if (!sel) return;
    api<Insights>(`/insights/farms/${sel}`).then(setIns).catch(() => setIns(null));
    api<MonStatus>(`/monitoring/farms/${sel}/status`).then(setSt).catch(() => setSt(null));
    api<Observation[]>(`/farms/${sel}/observations?limit=6`).then(setObs).catch(() => setObs([]));
  }, [sel]);
  useEffect(() => { setIns(null); loadFarm(); }, [loadFarm]);
  const { job, err: jerr, start, busy } = useMonitorJob(sel ?? undefined, () => { loadAll(); loadFarm(); });

  const withImg = obs.find((o) => o.has_image);
  useEffect(() => {
    let url: string | null = null; setImg(null);
    if (withImg) blobUrl(`/observations/${withImg.id}/ndvi.png`).then((u) => { url = u; setImg(u); }).catch(() => {});
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [withImg?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <div className="note error">{err}</div>;
  if (!d) return <Spinner />;
  const farm = d.farms.find((f) => f.id === sel);
  const cap = d.capabilities;
  const ndvis = d.farms.map((f) => f.current_ndvi).filter((v): v is number => v != null);
  const avg = ndvis.length ? (ndvis.reduce((a, b) => a + b, 0) / ndvis.length).toFixed(2) : "–";
  const lo = d.latest_observation;
  const stat = (icon: string, v: string | number, l: string, sub?: string, tone = "") => <div className={`stat2 ${tone}`}><span className="si">{icon}</span><div><small>{l}</small><b>{v}</b>{sub && <em>{sub}</em>}</div></div>;
  const run = () => start(cap.live_satellite ? "live" : "synthetic", scen);
  const latest = obs.find((o) => o.usable);

  return (
    <>
      <div className="hero-row">
        <div><h1>{t("dash.hello", { name: (user?.full_name ?? "").split(" ")[0] })}</h1></div>
        <div className="quick">
          {d.farms.length > 1 && <select value={sel ?? ""} onChange={(e) => setSel(e.target.value)} aria-label={t("dash.pick_farm")}>{d.farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>}
          <Link className="btn primary" to="/app/farms/new">+ {t("farm.add")}</Link>
        </div>
      </div>
      <div className={`note ${cap.live_satellite ? "ok" : "info"}`}>{cap.live_satellite ? t("dash.live_on") : t("dash.live_off")}</div>

      <div className="stats6">
        {stat("🌾", d.totals.farms, t("dash.farms"))}
        {stat("🛰", d.totals.active, t("dash.monitored"))}
        {stat("▭", `${d.totals.area_ha.toFixed(1)} ${t("common.ha")}`, t("dash.area"))}
        {stat("🔔", d.unread_alerts, t("dash.alerts_active"), undefined, d.unread_alerts ? "warn" : "")}
        {stat("📅", lo ? fmtDate(lo.acquired_at, lang) : "–", t("dash.latest_obs"), lo ? (lo.source === "synthetic" ? "SYNTHETIC DEMO" : "Sentinel-2 L2A") : t("dash.no_obs"))}
        {stat("🌿", avg, t("dash.avg_ndvi"))}
      </div>

      {d.farms.length === 0 ? (
        <Card><div className="empty"><b>🌱</b>{t("dash.no_farms")}</div><div style={{ textAlign: "center" }}><Link className="btn primary" to="/app/farms/new">{t("dash.add_farm")}</Link></div></Card>
      ) : (
        <>
          <div className="dgrow"><GlobeOverview farms={d.farms} selected={sel} onSelect={setSel} /><RecentActivity alerts={d.recent_alerts} farms={d.farms} /></div>
          <OverviewCards farmId={sel ?? undefined} />
          <div className="dg3">
            <Card title={t("dash.map")}><FarmsMap farms={d.farms} selected={sel ?? undefined} onSelect={setSel} /></Card>

            <Card title={<>{farm?.name} · {t("dash.health")}</>} actions={<span className="runbar">{!cap.live_satellite && <select value={scen} onChange={(e) => setScen(e.target.value)} aria-label={t("mon.scenario")}>{cap.scenarios.map((x) => <option key={x} value={x}>{t(`sc.${x}`)}</option>)}</select>}<button className="btn primary sm" disabled={busy || !farm} onClick={run}>{busy ? t("mon.running") : t("mon.run")}</button></span>}>
              {(job || jerr) && <div className={`note ${job?.status === "failed" || job?.status === "dead" || jerr ? "error" : "info"}`}>
                {jerr || (job && t(`job.${job.status}`))}{job?.error && ` — ${job.error}`}</div>}
              {farm && (
                <div className="mapwrap">
                  <MapContainer center={ring(farm.boundary)[0]} zoom={16} className="map sm" scrollWheelZoom={false}>
                    <TileLayer attribution="Tiles © Esri" url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}" maxZoom={19} />
                    <Polygon positions={ring(farm.boundary)} pathOptions={{ color: "#4ade80", weight: 2, fillOpacity: 0 }} />
                    {img && withImg?.ndvi_bounds && <ImageOverlay url={img} bounds={withImg.ndvi_bounds} opacity={.85} />}
                    <Fit b={L.latLngBounds(ring(farm.boundary))} />
                  </MapContainer>
                </div>)}
              {latest ? <>
                <div className="idx">
                  {([["NDVI", latest.ndvi_mean], ["NDRE", latest.ndre_mean], ["NDMI", latest.ndmi_mean], ["EVI", latest.evi_mean]] as const).map(([k, v]) => <div key={k}><small>{k}</small><b>{v == null ? "–" : v.toFixed(2)}</b></div>)}
                </div>
                <div className="rt wrap"><HealthBadge status={farm?.health_status} /><StateBadge state={farm?.anomaly_state} />{(farm?.severity ?? 0) > 0 && <SevBadge severity={farm?.severity ?? 0} />}</div>
                <div className="bar3"><i className="b-h" style={{ width: `${latest.pct_healthy ?? 0}%` }} /><i className="b-m" style={{ width: `${latest.pct_moderate ?? 0}%` }} /><i className="b-s" style={{ width: `${latest.pct_stress ?? 0}%` }} /></div>
                <p className="small muted">{t("res.date")}: {fmtDateTime(latest.acquired_at, lang)} · {latest.source === "synthetic" ? <b className="syn">SYNTHETIC DEMO</b> : "Sentinel-2 L2A"}</p>
              </> : <div className="empty"><b>🛰</b>{t("dash.no_obs")}</div>}
            </Card>

            <Card title={t("dash.trend")}><TrendChart series={d.trend} /></Card>
          </div>

          <div className="dg3">
            <div>
              <Card title={t("dash.recent_obs")} actions={farm && <Link className="btn ghost sm" to={`/app/farms/${farm.id}`}>{t("dash.view")}</Link>}>
                {obs.length === 0 ? <p className="muted">{t("obs.none")}</p> : <ul className="obs-list">{obs.slice(0, 4).map((o) => (
                  <li key={o.id}><div><b>{fmtDate(o.acquired_at, lang)}</b><small>{o.source === "synthetic" ? "synthetic" : "Sentinel-2 L2A"}</small></div>
                    <span className={`chip ${o.usable ? "ok" : "bad"}`}>{o.usable ? t("dash.usable") : t("dash.unusable")}</span>
                    <small>{t("obs.cloud")}: {pct(o.cloud_cover_farm)}</small><small>NDVI: {o.usable ? o.ndvi_mean?.toFixed(2) : "–"}</small></li>))}</ul>}
              </Card>
              {sel && <WhatIf farmId={sel} />}
            </div>
            <div>{ins && <AgentStatus agents={ins.agents} job={job ?? ins.job} status={st} />}{!ins && <Spinner />}</div>
            <div>{ins && sel && <InvestigationPanel farmId={sel} ins={ins} />}</div>
          </div>

          <div className="dg3">
            <Card title={t("dash.alerts")} actions={<Link className="btn ghost sm" to="/app/alerts">{t("dash.view_alerts")}</Link>}>
              {d.recent_alerts.length === 0 ? <div className="empty"><b>✅</b>{t("dash.allclear")}</div> : d.recent_alerts.slice(0, 3).map((a) => (
                <div key={a.id} className="al-mini"><SevBadge severity={a.severity} /><div><b>{pick(a.title)}</b><small>{fmtDate(a.created_at, lang)}</small></div></div>))}
            </Card>
            <Card title={t("wx.title")}>
              {!ins || ins.weather.status !== "ok" ? <p className="muted">{t("wx.none")}</p> : <>
                <div className="idx">
                  <div><small>{t("wx.rain")}</small><b>{Math.round(ins.weather.rain30 ?? 0)} mm</b></div>
                  <div><small>{t("wx.tmax")}</small><b>{(ins.weather.tmax7 ?? 0).toFixed(1)}°C</b></div>
                  <div><small>{t("wx.heat")}</small><b>{ins.weather.heat_days14}</b></div></div>
                <div className="bars" aria-label={t("wx.rain")}>{ins.weather.series.map((p) => <i key={p.obs_date} title={`${p.obs_date}: ${p.rain_mm ?? 0} mm`} style={{ height: `${Math.min(100, (p.rain_mm ?? 0) * 5 + 2)}%` }} />)}</div>
                <p className="small muted">{t("wx.src")}: {ins.weather.sources?.join(", ")}{ins.weather.synthetic && ` (${t("hist.synthetic")})`} · {t("wx.observed")} · {ins.weather.coverage?.days} {t("wx.days")} · {t("wx.noforecast")}</p></>}
            </Card>
            <Card title={t("soil.title")}>
              {!ins || ins.soil.status === "missing" ? <p className="muted">{t("soil.none")}</p> : <>
                <div className="soil">{Object.entries(ins.soil.values).map(([k, v]) => <div key={k}><small>{t(`soilf.${k}`)}</small><b>{v}</b><em>{ins.soil.origin[k] === "farmer" ? t("soil.farmer") : t("soil.modelled")}</em></div>)}</div></>}
              {ins && ins.soil.missing.length > 0 && <p className="small muted">{t("soil.missing")}: {ins.soil.missing.map((m) => pick(m.label)).join(", ")}</p>}
              {ins?.soil.disclosure && <p className="small muted">{pick(ins.soil.disclosure)}</p>}
            </Card>
          </div>
        </>
      )}
    </>
  );
}
