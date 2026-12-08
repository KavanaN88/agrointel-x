import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ImageOverlay, MapContainer, Polygon, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import { blobUrl } from "../api";
import { useLoad, useMonitorJob } from "../hooks";
import { useT } from "../i18n";
import type { AnomalyEvent, Dashboard, FarmSummary, Observation } from "../types";
import { Card, HealthBadge, StateBadge, fmtDate } from "../components/common";
import { FarmPage, useFarmPick } from "../components/premium/FarmPicker";
import { AreaChart, Distribution } from "../components/premium/charts";
import { layerById } from "../components/mapLayers";
import { speak, stopSpeaking } from "../voice";

const ring = (b: GeoJSON.Polygon): [number, number][] => b.coordinates[0].map(([x, y]) => [y, x]);
function Fit({ b }: { b: L.LatLngBoundsExpression }) { const m = useMap(); useEffect(() => { m.fitBounds(b, { padding: [20, 20], maxZoom: 18 }); }, [b, m]); return null; }

export default function HealthPage() {
  const { t, lang } = useT(); const p = useFarmPick();
  return <FarmPage title={t("nav.health")} sub={t("pf.health.page_sub")} p={p}>{(farm) => <HealthBody key={farm.id} farm={farm} all={p.farms ?? []} />}</FarmPage>;
}

function HealthBody({ farm, all }: { farm: FarmSummary; all: FarmSummary[] }) {
  const { t, lang } = useT();
  const obsL = useLoad<Observation[]>(`/farms/${farm.id}/observations?limit=120`, { validate: Array.isArray });
  const anoms = useLoad<AnomalyEvent[]>(`/farms/${farm.id}/anomaly-history?limit=15`, { validate: Array.isArray });
  const dash = useLoad<Dashboard>("/dashboard");
  const [from, setFrom] = useState(""); const [to, setTo] = useState("");
  const [selId, setSelId] = useState<string | null>(null);
  const [showStress, setShowStress] = useState(false); const [showNdvi, setShowNdvi] = useState(true);
  const [imgs, setImgs] = useState<{ ndvi?: string; stress?: string }>({}); const [imgErr, setImgErr] = useState("");

  const isPre = (o: { acquired_at: string }) => o.acquired_at.slice(0, 10) < farm.planting_date;   // captured before the recorded planting date
  const usable = useMemo(() => (obsL.data ?? []).filter((o) => o.usable && o.ndvi_mean != null).slice().reverse(), [obsL.data]);  // eslint-disable-line react-hooks/exhaustive-deps
  const inRange = useMemo(() => usable.filter((o) => (!from || o.acquired_at.slice(0, 10) >= from) && (!to || o.acquired_at.slice(0, 10) <= to)), [usable, from, to]);
  const withImg = inRange.filter((o) => o.has_image && o.ndvi_bounds);
  const cur = withImg.find((o) => o.id === selId) ?? withImg[withImg.length - 1] ?? null;
  useEffect(() => {
    setImgs({}); setImgErr("");
    if (!cur) return;
    let live = true; const urls: string[] = [];
    (async () => {
      try { const u = await blobUrl(`/observations/${cur.id}/ndvi.png`); urls.push(u); if (live) setImgs((m) => ({ ...m, ndvi: u })); } catch { if (live) setImgErr(t("mp.analysis.error")); }
      try { const u = await blobUrl(`/observations/${cur.id}/stress.png`); urls.push(u); if (live) setImgs((m) => ({ ...m, stress: u })); } catch { /* stress overlay may not exist */ }
    })();
    return () => { live = false; urls.forEach((u) => URL.revokeObjectURL(u)); };
  }, [cur?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  const cap = dash.data?.capabilities;
  const { job, err: jerr, start, busy } = useMonitorJob(farm.id, () => { obsL.reload(); anoms.reload(); dash.reload(); });
  const poly = ring(farm.boundary);
  const post = inRange.filter((o) => !isPre(o));                       // observations that count as crop health
  const preOnly = post.length === 0 && inRange.some(isPre);
  const last = post[post.length - 1] ?? null;                           // latest valid crop-health observation
  const first = post[0];
  const delta = first && last && first !== last ? ((last.ndvi_mean! - first.ndvi_mean!) / Math.max(first.ndvi_mean!, 0.01)) * 100 : null;
  const trend = delta == null ? null : delta > 5 ? "up" : delta < -5 ? "down" : "flat";
  const curPre = cur ? isPre(cur) : false;
  const status = last?.health_status ?? null;
  const sat = layerById("satellite");
  const [say, setSay] = useState(false); const [voiceMsg, setVoiceMsg] = useState("");
  const todo = status ? ["a", "b", "c"].map((k) => t(`todo.${status}.${k}`)) : [];
  const stressAnoms = (anoms.data ?? []).filter((a) => (a.acquired_at ?? a.created_at).slice(0, 10) >= farm.planting_date && a.to_state !== "RESOLVED" && (a.severity ?? 0) > 0);
  function listen() {
    if (say) { stopSpeaking(); setSay(false); return; }
    const text = [t("hp.title"), status ? t(`hp.msg.${status}`) : t("fh.none"), ...todo].join(". ");
    const r = speak(text, lang === "kn" ? "kn-IN" : "en-IN");
    setVoiceMsg(r === "ok" ? "" : t(r === "no_voice" ? "adv.no_voice" : "adv.no_speech"));
    if (r === "ok") { setSay(true); const iv = window.setInterval(() => { if (!window.speechSynthesis.speaking) { setSay(false); window.clearInterval(iv); } }, 500); }
  }
  const icon = status === "healthy" ? "✔" : status === "moderate" ? "!" : status === "stress" ? "▲" : "…";

  return (
    <div className="hp">
      <div className="pf-toolrow">
        <span className="hp-period">{t("hp.period")}: <b>{from || to ? `${from || "…"} → ${to || "…"}` : t("hp.latest")}</b></span>
        <details className="hp-dates"><summary>{t("hp.choose")}</summary>
          <label className="pf-lbl">{t("pf.from")}<input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="pf-lbl">{t("pf.to")}<input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></label>
          {(from || to) && <button className="btn ghost sm" onClick={() => { setFrom(""); setTo(""); }}>{t("pf.reset")}</button>}
        </details>
        <span className="grow" />
        {cap && <button className="btn primary" disabled={busy} onClick={() => start(cap.live_satellite ? "live" : "synthetic", "healthy")}>{busy ? t("hp.checking") : t("hp.check")}</button>}
      </div>
      {cap && !cap.live_satellite && <div className="note info">{t("dash.live_off")}</div>}
      {(job || jerr) && <div className={`note ${job?.status === "failed" || job?.status === "dead" || jerr ? "error" : "info"}`}>{jerr || (job && (job.status === "succeeded" && job.result?.decision ? t(`dec.${job.result.decision}`) : t(`job.${job.status}`)))}{job?.error && ` — ${job.error}`}</div>}

      {(preOnly || curPre) && <div className="note warn" role="status"><b>{t("pre.title")}</b><br />{t("hp.pre_body", { date: fmtDate(cur?.acquired_at ?? inRange[inRange.length - 1]?.acquired_at, lang), plant: fmtDate(farm.planting_date, lang) })}{preOnly && <><br /><b>{t("pre.wait")}</b></>}</div>}

      <Card title={t("hp.title")} actions={<button className="btn ghost sm" onClick={listen}>{say ? `■ ${t("adv.stop")}` : `🔊 ${t("adv.listen")}`}</button>}>
        <p className="hp-meta">{farm.name} · {t(`crop.${farm.crop_type}`)} · {farm.area_ha.toFixed(2)} {t("common.ha")} · {t("farm.planting")}: {fmtDate(farm.planting_date, lang)} · {t(`farm.status.${farm.monitoring_status}`)}</p>
        {!last ? <p className="hp-pending">{preOnly ? t("pre.wait") : t("hp.none")}</p> : (
          <>
            <div className={`hp-status ${status}`}><span className="hp-ico" aria-hidden>{icon}</span><div><small>{t("hp.condition")}</small><b>{t(`hp.cond.${status}`)}</b></div></div>
            <p className="hp-msg">{t(`hp.msg.${status}`)}</p>
            <Distribution parts={[{ label: t("fh.healthy"), pct: last.pct_healthy ?? 0, color: "#22C55E" }, { label: t("fh.attention"), pct: last.pct_moderate ?? 0, color: "#F5C84B" }, { label: t("fh.severe"), pct: last.pct_stress ?? 0, color: "#FF646B" }]} />
            <p className="pf-note">{t("hp.obs_date")}: {fmtDate(last.acquired_at, lang)} · {last.source === "synthetic" ? <b className="syn">SYNTHETIC DEMO</b> : "Sentinel-2 L2A"}{last.area_stress_ha != null && <> · {t("pf.stress_area")}: <b>{last.area_stress_ha.toFixed(2)} {t("common.ha")}</b></>}</p>
          </>)}
        {voiceMsg && <p className="small warn-t">{voiceMsg}</p>}
      </Card>

      <div className="pf-two">
        <Card title={t("hp.map")} actions={<span className="pf-toggles"><label><input type="checkbox" checked={showNdvi} onChange={(e) => setShowNdvi(e.target.checked)} /> {t("hp.layer")}</label><label><input type="checkbox" checked={showStress} onChange={(e) => setShowStress(e.target.checked)} disabled={!imgs.stress} /> {t("mp.analysis.stress")}</label></span>}>
          <div className="pf-minimap hp-map">
            <MapContainer center={poly[0]} zoom={16} scrollWheelZoom={false} className="pf-minimap-c">
              <TileLayer {...sat.tiles} />
              <Polygon positions={poly} pathOptions={{ color: "#A3FF75", weight: 3, fillOpacity: 0 }} />
              {cur?.ndvi_bounds && imgs.ndvi && showNdvi && <ImageOverlay url={imgs.ndvi} bounds={cur.ndvi_bounds} opacity={0.88} />}
              {cur?.ndvi_bounds && imgs.stress && showStress && <ImageOverlay url={imgs.stress} bounds={cur.ndvi_bounds} opacity={0.9} />}
              <Fit b={L.latLngBounds(poly)} />
            </MapContainer>
            {!cur && !obsL.loading && <div className="pf-maptoast warn">{t("mp.analysis.none")}</div>}
            {imgErr && <div className="pf-maptoast err">{imgErr}</div>}
          </div>
          <div className="hp-legend"><span><i style={{ background: "#22C55E" }} />{t("hp.c_green")}</span><span><i style={{ background: "#F5C84B" }} />{t("hp.c_yellow")}</span><span><i style={{ background: "#FF646B" }} />{t("hp.c_red")}</span></div>
          {cur && <p className="pf-note">{t("res.date")}: {fmtDate(cur.acquired_at, lang)} · {cur.source === "synthetic" ? <b className="syn">SYNTHETIC DEMO</b> : "Sentinel-2 L2A"} · {t("pf.cloud")}: {cur.cloud_cover_farm != null ? `${(cur.cloud_cover_farm * 100).toFixed(0)}%` : "—"}{curPre && <> · <b className="warn-t">{t("pre.tag")}</b></>}</p>}
          {withImg.length > 1 && <label className="pf-lbl">{t("pf.hist_imagery")}<select value={cur?.id ?? ""} onChange={(e) => setSelId(e.target.value)}>{withImg.slice().reverse().map((o) => <option key={o.id} value={o.id}>{fmtDate(o.acquired_at, lang)}{isPre(o) ? ` · ${t("pre.tag")}` : ""}{o.source === "synthetic" ? " · DEMO" : ""}</option>)}</select></label>}
          <p className="pf-note">{t("hp.map_note")}</p>
        </Card>

        <div>
          <Card title={t("todo.title")}>
            {!status ? <p className="pf-missing">{t("todo.none")}</p> : <><ol className="fh-todo">{todo.map((x) => <li key={x}>{x}</li>)}</ol><p className="pf-note">{t("todo.caveat")}</p></>}
          </Card>
          <Card title={t("hp.colours")}>
            <ul className="pf-points tight"><li><b>{t("fh.healthy")}:</b> {t("hp.c_green_d")}</li><li><b>{t("fh.attention")}:</b> {t("hp.c_yellow_d")}</li><li><b>{t("fh.severe")}:</b> {t("hp.c_red_d")}</li></ul>
          </Card>
        </div>
      </div>

      <Card title={t("hp.history")} actions={trend && <span className={`pf-delta ${trend === "down" ? "down" : "up"}`}>{t(`hp.trend.${trend}`)}</span>}>
        {post.length < 2 ? (
          <div className="hp-empty"><b>{t("hp.journey")}</b><p>{t("hp.journey_d")}</p>{post.length === 1 && <p className="pf-note">{t("hp.one_obs")}</p>}</div>
        ) : <AreaChart label={t("hp.reading")} min={0} max={1} height={200} points={post.map((o) => ({ x: o.acquired_at, y: o.ndvi_mean }))} />}
      </Card>

      <div className="pf-two">
        <Card title={t("pf.stress_detect")}>
          {anoms.loading ? <p className="pf-sub">…</p> : stressAnoms.length === 0 ? (!last ? <><b>{t("pre.wait")}</b><p className="pf-note">{t("hp.cant_see")}</p></> : <><b>{t("hp.nostress")}</b><p className="pf-note">{t("hp.nostress_d")}</p></>) :
            <table className="pf-table"><thead><tr><th>{t("res.date")}</th><th>{t("pf.state")}</th><th>{t("pf.likelihood")}</th><th>{t("pf.conf")}</th></tr></thead><tbody>
              {stressAnoms.map((a) => <tr key={a.id}><td>{fmtDate(a.acquired_at ?? a.created_at, lang)}</td><td>{a.from_state ? `${t(`state.${a.from_state}`)} → ` : ""}<StateBadge state={a.to_state} /></td><td>{a.stress_probability != null ? `${(a.stress_probability * 100).toFixed(0)}%` : "—"}</td><td>{a.evidence_confidence != null ? `${(a.evidence_confidence * 100).toFixed(0)}%` : "—"}</td></tr>)}</tbody></table>}
          <p className="pf-note">{t("pf.likelihood_note")} {t("hp.cant_see")}</p>
        </Card>
        {all.length > 1 ? (
          <Card title={t("pf.compare")}>
            <div className="pf-scroll"><table className="pf-table"><thead><tr><th>{t("farm.name")}</th><th>{t("farm.crop")}</th><th>{t("pf.c.health")}</th><th>{t("res.date")}</th></tr></thead><tbody>
              {all.map((f) => { const fpre = f.last_observation_at != null && f.last_observation_at.slice(0, 10) < f.planting_date; return <tr key={f.id} className={f.id === farm.id ? "sel" : ""}><td><Link to={`/app/health?farm=${f.id}`}>{f.name}</Link></td><td>{t(`crop.${f.crop_type}`)}</td><td>{fpre ? <span className="chip">{t("pre.tag")}</span> : <HealthBadge status={f.health_status} />}</td><td>{f.last_observation_at ? fmtDate(f.last_observation_at, lang) : "—"}</td></tr>; })}</tbody></table></div>
            <p className="pf-note">{t("hp.cmp_note")}</p>
          </Card>
        ) : (
          <Card title={t("hp.updates")}>
            {post.length === 0 ? <p className="pf-missing">{preOnly ? t("pre.wait") : t("hp.none")}</p> :
              <ul className="fc-hist">{post.slice(-5).reverse().map((o) => <li key={o.id}><b>{fmtDate(o.acquired_at, lang)}</b> <HealthBadge status={o.health_status} /><br /><small className="muted">{t("fh.healthy")} {(o.pct_healthy ?? 0).toFixed(0)}% · {t("fh.severe")} {(o.pct_stress ?? 0).toFixed(0)}%</small></li>)}</ul>}
          </Card>
        )}
      </div>

      <details className="fh-more">
        <summary>{t("hp.adv")}</summary>
        <p className="pf-note">{t("hp.ndvi_what")}</p>
        {last ? <>
          <div className="pf-bigrow"><div><small>NDVI</small><b>{last.ndvi_mean?.toFixed(2)}</b></div><div><small>{t("pf.expected")}</small><b>{last.expected_ndvi?.toFixed(2) ?? "—"}</b></div><div><small>{t("pf.change")}</small><b>{last.change_pct != null ? `${last.change_pct > 0 ? "+" : ""}${last.change_pct.toFixed(0)}%` : "—"}</b></div></div>
          <p className="pf-note">{t("hp.expected_note")}</p>
          <AreaChart label="Expected NDVI" color="#8CCB5E" min={0} max={1} height={110} points={post.map((o) => ({ x: o.acquired_at, y: o.expected_ndvi }))} />
        </> : <p className="pf-missing">{t("hp.no_adv")}</p>}
        <ul className="pf-points tight"><li>{t("pf.nd1")}</li><li>{t("pf.nd2")}</li><li>{t("pf.nd3")}</li><li>{t("pf.nd4")}</li></ul>
      </details>
    </div>
  );
}
