import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ImageOverlay, MapContainer, Marker, Polygon, TileLayer, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import { api, blobUrl } from "../../api";
import { useT } from "../../i18n";
import { searchPlaces, type Place } from "../../geo/geocode";
import type { FarmSummary, Insights, Observation } from "../../types";
import { INDIA_CENTER, INDIA_ZOOM, layerById } from "../mapLayers";
import { WxIcon, wxLabel } from "./wx";
import type { Forecast } from "./types";

export interface MapFarm { id: string; name: string; crop_type: string; area_ha: number; boundary: GeoJSON.Polygon; health_status: FarmSummary["health_status"]; current_ndvi: number | null; last_observation_at: string | null; soil_moisture_pct?: number | null; demo?: boolean }

/** Three clearly labelled demonstration plots for the public page. They are not real farms. */
export const DEMO_FARMS: MapFarm[] = [
  { id: "demo-1", name: "Demo plot A", crop_type: "ragi", area_ha: 4.2, health_status: "healthy", current_ndvi: 0.74, last_observation_at: null, soil_moisture_pct: 31, demo: true,
    boundary: { type: "Polygon", coordinates: [[[76.9, 12.52], [76.9065, 12.5185], [76.9085, 12.5235], [76.902, 12.5255], [76.9, 12.52]]] } },
  { id: "demo-2", name: "Demo plot B", crop_type: "rice", area_ha: 6.8, health_status: "moderate", current_ndvi: 0.52, last_observation_at: null, soil_moisture_pct: 24, demo: true,
    boundary: { type: "Polygon", coordinates: [[[76.9105, 12.5245], [76.9175, 12.523], [76.9195, 12.5285], [76.9125, 12.5302], [76.9105, 12.5245]]] } },
  { id: "demo-3", name: "Demo plot C", crop_type: "maize", area_ha: 3.1, health_status: "stress", current_ndvi: 0.31, last_observation_at: null, soil_moisture_pct: 14, demo: true,
    boundary: { type: "Polygon", coordinates: [[[76.8985, 12.5262], [76.9035, 12.5272], [76.903, 12.5312], [76.8978, 12.5305], [76.8985, 12.5262]]] } },
];

const ring = (b: GeoJSON.Polygon): [number, number][] => b.coordinates[0].map(([x, y]) => [y, x]);
const HEALTH = { healthy: "#22C55E", moderate: "#F5C84B", stress: "#FF646B", none: "#7e948a" } as const;
const centre = (f: MapFarm): [number, number] => { const r = ring(f.boundary); return [r.reduce((s, p) => s + p[0], 0) / r.length, r.reduce((s, p) => s + p[1], 0) / r.length]; };
const moistColor = (v: number | null | undefined) => (v == null ? HEALTH.none : v >= 28 ? "#8CCB5E" : v >= 18 ? "#7fd4a8" : "#F5C84B");
const pin = (cls: string) => L.divIcon({ className: `pf-pin ${cls}`, html: "<i></i><b></b>", iconSize: [26, 26], iconAnchor: [13, 13] });
const PIN = pin(""), PIN_SEL = pin("sel");
const wxIcon = (t: number | null) => L.divIcon({ className: "pf-wxpin", html: `<span>${t == null ? "—" : `${t.toFixed(0)}°`}</span>`, iconSize: [44, 26], iconAnchor: [22, 34] });

function Fit({ farms, sel, trigger }: { farms: MapFarm[]; sel: string | null; trigger: number }) {
  const map = useMap();
  useEffect(() => {
    const f = farms.find((x) => x.id === sel);
    const list = f ? [f] : farms;
    if (!list.length) return;
    const b = L.latLngBounds(list.flatMap((x) => ring(x.boundary)));
    const target = b.pad(f ? 0.6 : 0.25);
    // animated camera: a smooth fly when moving between places, an instant fit on first load
    if (map.getZoom() <= 5 && !f) map.fitBounds(target, { maxZoom: 17, animate: false });
    else if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) map.fitBounds(target, { maxZoom: 17, animate: false });
    else map.flyToBounds(target, { maxZoom: 17, duration: 1.3 });
  }, [sel, trigger, farms.length]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}
function Exposed({ target }: { target: React.MutableRefObject<L.Map | null> }) { const m = useMap(); useEffect(() => { target.current = m; return () => { target.current = null; }; }, [m, target]); return null; }

type Layer = "boundaries" | "health" | "ndvi" | "soil" | "weather";
interface Props { farms: MapFarm[]; demo?: boolean; selectedId?: string | null; onSelect?: (id: string | null) => void; height?: number | string; showAddHint?: boolean }

export default function FieldMapView({ farms, demo = false, selectedId, onSelect, height = 560, showAddHint = true }: Props) {
  const { t, lang, pick } = useT();
  const mapRef = useRef<L.Map | null>(null);
  const [selLocal, setSelLocal] = useState<string | null>(null);
  const sel = selectedId !== undefined ? selectedId : selLocal;
  const select = useCallback((id: string | null) => { setSelLocal(id); onSelect?.(id); }, [onSelect]);
  const [base, setBase] = useState<"satellite" | "terrain">("satellite");
  const [on, setOn] = useState<Record<Layer, boolean>>({ boundaries: true, health: true, ndvi: false, soil: false, weather: false });
  const [fs, setFs] = useState(false);
  const [fitTick, setFitTick] = useState(0);
  const [tiles, setTiles] = useState({ ok: 0, bad: 0 });
  const farm = farms.find((f) => f.id === sel) ?? null;
  const bl = layerById(base);

  // ---- selected-farm details (real farms only)
  const [fc, setFc] = useState<Forecast | null>(null);
  const [recs, setRecs] = useState<string[] | null>(null);
  const [obsList, setObsList] = useState<Observation[] | undefined>(undefined);
  const [obsId, setObsId] = useState<string | null>(null);
  const obs: Observation | null | undefined = obsList === undefined ? undefined : obsList.find((o) => o.id === obsId) ?? obsList[0] ?? null;
  const [img, setImg] = useState<string | null>(null);
  const [imgErr, setImgErr] = useState(false);
  useEffect(() => {
    setFc(null); setRecs(null); setObsList(undefined); setObsId(null); setImg(null); setImgErr(false);
    if (!farm || farm.demo) return;
    let live = true;
    api<Forecast>(`/farms/${farm.id}/weather/forecast`).then((x) => live && setFc(x)).catch(() => live && setFc({ status: "unavailable", detail: t("pf.wx_unavail") }));
    api<Insights>(`/insights/farms/${farm.id}`).then((x) => live && setRecs((x.recommendations ?? []).slice(0, 3).map((r) => pick(r.action)))).catch(() => live && setRecs([]));
    api<Observation[]>(`/farms/${farm.id}/observations?limit=8`).then((o) => live && setObsList(o.filter((x) => x.usable && x.has_image && x.ndvi_bounds))).catch(() => live && setObsList([]));
    return () => { live = false; };
  }, [farm?.id]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!on.ndvi || !obs) return;
    let url: string | null = null; let live = true; setImg(null); setImgErr(false);
    blobUrl(`/observations/${obs.id}/ndvi.png`).then((u) => { url = u; if (live) setImg(u); }).catch(() => live && setImgErr(true));
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [on.ndvi, obs?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  // ---- weather layer: one forecast per farm (server caches for 15 min)
  const [wx, setWx] = useState<Record<string, number | null>>({});
  useEffect(() => {
    if (!on.weather) return;
    let live = true;
    (async () => {
      for (const f of farms.slice(0, 12)) {
        if (!live) return;
        if (f.demo) { setWx((m) => ({ ...m, [f.id]: { "demo-1": 28, "demo-2": 29, "demo-3": 31 }[f.id] ?? null })); continue; }
        try { const r = await api<Forecast>(`/farms/${f.id}/weather/forecast`); if (live) setWx((m) => ({ ...m, [f.id]: r.status === "ok" ? r.current.temp_c : null })); } catch { if (live) setWx((m) => ({ ...m, [f.id]: null })); }
      }
    })();
    return () => { live = false; };
  }, [on.weather, farms]);

  // ---- place search + locate (submit-only geocoder; geolocation only on click, with permission)
  const [q, setQ] = useState(""); const [places, setPlaces] = useState<Place[]>([]); const [msg, setMsg] = useState(""); const [busy, setBusy] = useState(false);
  const [here, setHere] = useState<[number, number] | null>(null);
  const search = async () => {
    if (busy || q.trim().length < 2) return; setBusy(true); setMsg(""); setPlaces([]);
    const r = await searchPlaces(q, lang);
    setBusy(false);
    if (r.status === "error") setMsg(t(`mp.search.err.${r.code}`)); else if (r.status === "empty") setMsg(t("mp.search.none"));
    else if (r.places.length === 1) go(r.places[0]); else setPlaces(r.places);
  };
  const go = (p: Place) => { setPlaces([]); setHere([p.lat, p.lng]); mapRef.current?.flyTo([p.lat, p.lng], 15); };
  const locate = () => {
    if (!navigator.geolocation) { setMsg(t("pf.geo_none")); return; }
    setMsg(t("pf.geo_ask"));
    navigator.geolocation.getCurrentPosition((p) => { setMsg(""); const c: [number, number] = [p.coords.latitude, p.coords.longitude]; setHere(c); mapRef.current?.flyTo(c, 16); }, () => setMsg(t("pf.geo_denied")), { timeout: 10000 });
  };

  useEffect(() => { if (!fs) return; const prev = document.body.style.overflow; document.body.style.overflow = "hidden"; const k = (e: KeyboardEvent) => e.key === "Escape" && setFs(false); window.addEventListener("keydown", k); return () => { document.body.style.overflow = prev; window.removeEventListener("keydown", k); }; }, [fs]);
  useEffect(() => { const id = setTimeout(() => mapRef.current?.invalidateSize(), 80); return () => clearTimeout(id); }, [fs, sel]);
  useEffect(() => setTiles({ ok: 0, bad: 0 }), [base]);
  const tileEvents = useMemo(() => ({ tileload: () => setTiles((s) => (s.ok > 30 ? s : { ...s, ok: s.ok + 1 })), tileerror: () => setTiles((s) => ({ ...s, bad: s.bad + 1 })) }), []);

  const fillFor = (f: MapFarm) => (on.soil ? moistColor(f.soil_moisture_pct) : on.health ? HEALTH[f.health_status ?? "none"] : "#22C55E");
  const toggle = (k: Layer) => setOn((s) => ({ ...s, [k]: !s[k] }));
  const failed = tiles.bad >= 3 && tiles.ok === 0;
  const TB = (k: Layer, label: string, extra?: string) => <button type="button" className={on[k] ? "on" : ""} aria-pressed={on[k]} onClick={() => toggle(k)} title={extra}>{label}</button>;

  return (
    <div className={`pf-map ${fs ? "fs" : ""}`} style={fs ? undefined : { height }}>
      <MapContainer center={INDIA_CENTER} zoom={INDIA_ZOOM} className="pf-map-canvas" scrollWheelZoom maxZoom={19} zoomControl>
        <Exposed target={mapRef} />
        <TileLayer key={base} {...bl.tiles} eventHandlers={tileEvents} />
        <Fit farms={farms} sel={sel} trigger={fitTick} />
        {farms.map((f) => {
          const isSel = f.id === sel;
          const pos = ring(f.boundary);
          return (
            <Polygon key={f.id} positions={pos} eventHandlers={{ click: () => select(isSel ? null : f.id) }}
              pathOptions={{ color: isSel ? "#A3FF75" : on.boundaries ? "#22C55E" : "transparent", weight: isSel ? 4 : 2.5, fillColor: fillFor(f), fillOpacity: on.health || on.soil ? (isSel ? 0.42 : 0.3) : 0.08, className: `fm-poly ${isSel ? "pf-selected" : ""}`, opacity: on.boundaries || isSel ? 1 : 0 }}>
              <Tooltip sticky>{f.name} · {f.area_ha.toFixed(1)} ha</Tooltip>
            </Polygon>
          );
        })}
        {farms.map((f) => <Marker key={`m${f.id}`} position={centre(f)} icon={f.id === sel ? PIN_SEL : PIN} eventHandlers={{ click: () => select(f.id === sel ? null : f.id) }} keyboard title={f.name} />)}
        {on.weather && farms.map((f) => wx[f.id] !== undefined && <Marker key={`w${f.id}`} position={centre(f)} icon={wxIcon(wx[f.id])} interactive={false} />)}
        {on.ndvi && img && obs?.ndvi_bounds && <ImageOverlay url={img} bounds={obs.ndvi_bounds} opacity={0.88} />}
        {here && <Marker position={here} icon={L.divIcon({ className: "pf-here", html: "<span></span>", iconSize: [18, 18], iconAnchor: [9, 9] })} interactive={false} />}
      </MapContainer>

      {/* glass toolbar */}
      <div className="pf-toolbar" role="toolbar" aria-label={t("pf.map_tools")}>
        <button type="button" className={base === "satellite" ? "on" : ""} aria-pressed={base === "satellite"} onClick={() => setBase("satellite")}>🛰 {t("pf.tb.sat")}</button>
        {TB("health", `🌿 ${t("pf.tb.health")}`)}
        {TB("ndvi", `NDVI`, t("pf.tb.ndvi_tip"))}
        {TB("soil", `💧 ${t("pf.tb.soil")}`, t("pf.tb.soil_tip"))}
        {TB("weather", `⛅ ${t("pf.tb.weather")}`)}
        {TB("boundaries", `⬡ ${t("pf.tb.bounds")}`)}
        {farm && !farm.demo && <Link className="pf-tb3d" to={`/app/farms/${farm.id}/3d`} title={t("pf.tb.3d_tip")}>◭ 3D</Link>}
        <button type="button" className={base === "terrain" ? "on" : ""} aria-pressed={base === "terrain"} onClick={() => setBase(base === "terrain" ? "satellite" : "terrain")}>⛰ {t("pf.tb.terrain")}</button>
      </div>

      <div className="pf-mapsearch">
        <input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && search()} placeholder={t("mp.search.placeholder")} aria-label={t("mp.search.placeholder")} />
        <button type="button" onClick={search} disabled={busy || q.trim().length < 2} aria-label={t("mp.search.go")}>{busy ? "…" : "⌕"}</button>
        <button type="button" onClick={locate} title={t("pf.locate")} aria-label={t("pf.locate")}>◎</button>
        {places.length > 1 && <ul role="listbox">{places.map((p, i) => <li key={i}><button type="button" onClick={() => go(p)}>{p.name}</button></li>)}</ul>}
        {(msg || here) && <div className="pf-mapmsg" role="status">{msg}{here && !demo && <Link to={`/app/farms/new?lat=${here[0].toFixed(5)}&lng=${here[1].toFixed(5)}`} className="pf-link">{t("pf.add_here")}</Link>}</div>}
      </div>

      <div className="pf-mapbtns">
        <button type="button" onClick={() => setFitTick((x) => x + 1)} disabled={!farms.length} title={t("mp.center")} aria-label={t("mp.center")}>⌖</button>
        <button type="button" onClick={() => setFs(!fs)} aria-pressed={fs} title={fs ? t("mp.exit_fullscreen") : t("mp.fullscreen")} aria-label={fs ? t("mp.exit_fullscreen") : t("mp.fullscreen")}>{fs ? "⤡" : "⤢"}</button>
      </div>

      {/* legend */}
      <div className="pf-legend" aria-label={t("pf.legend")}>
        {on.soil ? <><b>{t("pf.tb.soil")} ({t("pf.entered")})</b><span><i style={{ background: "#8CCB5E" }} />≥28%</span><span><i style={{ background: "#7fd4a8" }} />18–28%</span><span><i style={{ background: "#F5C84B" }} />&lt;18%</span><span><i style={{ background: HEALTH.none }} />{t("pf.not_measured")}</span></>
          : <><span><i style={{ background: HEALTH.healthy }} />{t("h.healthy")}</span><span><i style={{ background: HEALTH.moderate }} />{t("h.moderate")}</span><span><i style={{ background: HEALTH.stress }} />{t("h.stress")}</span><span><i style={{ background: HEALTH.none }} />{t("pf.no_data")}</span></>}
        {on.ndvi && <span className="pf-ramp"><em>NDVI</em><i /></span>}
      </div>

      {tiles.ok === 0 && !failed && <div className="pf-maptoast" aria-hidden>{t("mp.tiles.loading")}</div>}
      {failed && <div className="pf-maptoast err" role="alert">{t("mp.tiles.error")}</div>}
      {on.ndvi && farm && !farm.demo && obs === null && <div className="pf-maptoast warn" role="status">{t("mp.analysis.none")}</div>}
      {on.ndvi && imgErr && <div className="pf-maptoast err" role="alert">{t("mp.analysis.error")}</div>}
      {on.ndvi && !farm && !demo && farms.length > 0 && <div className="pf-maptoast warn" role="status">{t("pf.pick_for_ndvi")}</div>}
      {on.ndvi && demo && <div className="pf-maptoast warn" role="status">{t("pf.demo_no_raster")}</div>}
      {on.soil && farms.every((f) => f.soil_moisture_pct == null) && <div className="pf-maptoast warn" role="status">{t("pf.no_sm_layer")}</div>}
      {!farms.length && showAddHint && !demo && <div className="pf-empty-map"><b>🌱</b><p>{t("dash.no_farms")}</p><Link className="btn primary" to="/app/farms/new">{t("dash.add_farm")}</Link></div>}

      {/* selected-field panel */}
      {farm && (
        <aside className="pf-panel" aria-label={farm.name}>
          <button className="pf-x" onClick={() => select(null)} aria-label={t("common.cancel")}>×</button>
          <h3>{farm.name}{farm.demo && <em className="pf-demo">{t("pf.demo_tag")}</em>}</h3>
          <p className="pf-sub">{t(`crop.${farm.crop_type}`)} · {farm.area_ha.toFixed(2)} ha</p>
          {!farm.demo && obsList && obsList.length > 0 && (
            <label className="pf-obsdate"><span>{t("pf.obs_date")}</span>
              <select value={obs?.id ?? ""} onChange={(e) => { setObsId(e.target.value); setOn((s) => ({ ...s, ndvi: true })); }} aria-label={t("pf.obs_date")}>
                {obsList.map((o) => <option key={o.id} value={o.id}>{new Date(o.acquired_at).toLocaleDateString(lang === "kn" ? "kn-IN" : "en-IN", { day: "numeric", month: "short", year: "numeric" })} · {o.source === "synthetic" ? "SYNTHETIC DEMO" : "Sentinel-2"}{o.cloud_cover_farm != null ? ` · ☁ ${Math.round(o.cloud_cover_farm * 100)}%` : ""}</option>)}
              </select></label>)}
          <ul className="pf-kv">
            <li><span>{t("pf.c.health")}</span><b style={{ color: HEALTH[farm.health_status ?? "none"] }}>{farm.health_status ? t(`h.${farm.health_status}`) : t("pf.no_data")}{farm.current_ndvi != null && ` · NDVI ${farm.current_ndvi.toFixed(2)}`}</b></li>
            <li><span>{t("pf.c.soil")}</span><b>{farm.soil_moisture_pct != null ? `${farm.soil_moisture_pct}% (${farm.demo ? t("pf.demo_tag") : t("pf.entered")})` : t("pf.not_measured")}</b></li>
            <li><span>{t("pf.c.weather")}</span><b>{farm.demo ? "28°C · demo" : fc?.status === "ok" ? <><WxIcon code={fc.current.code} size={20} /> {fc.current.temp_c?.toFixed(0)}°C · {wxLabel(fc.current.code)} · {fc.daily[0]?.rain_prob ?? "—"}%</> : fc ? t("pf.wx_unavail") : "…"}</b></li>
            <li><span>{t("pf.last_analysis")}</span><b>{farm.last_observation_at ? new Date(farm.last_observation_at).toLocaleDateString(lang === "kn" ? "kn-IN" : "en-IN", { day: "numeric", month: "short", year: "numeric" }) : t("pf.none_yet")}</b></li>
          </ul>
          <h4>{t("pf.c.ai")}</h4>
          {farm.demo ? <p className="pf-note">{t("pf.recs_demo")}</p> : recs === null ? <p className="pf-note">…</p> : recs.length ? <ul className="pf-recs">{recs.map((r) => <li key={r}><i aria-hidden>›</i>{r}</li>)}</ul> : <p className="pf-note">{t("pf.no_recs")}</p>}
          <div className="pf-panel-actions">
            {farm.demo ? <Link className="btn primary sm" to="/register">{t("w.cta")}</Link> : <>
              <Link className="btn primary sm" to={`/app/farms/${farm.id}`}>{t("dash.view")}</Link>
              <Link className="btn ghost sm" to={`/app/farms/${farm.id}/3d`}>3D</Link>
              <Link className="btn ghost sm" to="/app/health">{t("pf.c.health")}</Link></>}
          </div>
        </aside>
      )}
    </div>
  );
}
