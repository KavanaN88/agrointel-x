import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ImageOverlay, MapContainer, Polygon, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import { api, blobUrl, download } from "../api";
import { useT } from "../i18n";
import type { AgentRun, AnomalyEvent, Capabilities, FarmDetail as FD, Insights, Observation } from "../types";
import { useMonitorJob } from "../hooks";
import InvestigationPanel from "../components/InvestigationPanel";
import { Card, ErrorNote, Field, fmtDate, fmtDateTime, HealthBadge, pct, SevBadge, Spinner, StateBadge } from "../components/common";
import NdviChart from "../components/NdviChart";
import SatelliteReceipt from "../components/SatelliteReceipt";
import { fromGeoJSON } from "../components/MapDraw";
import { EarlyCare, ReportCard } from "../components/FarmCare";

function Fit({ b }: { b: L.LatLngBoundsExpression }) { const m = useMap(); useEffect(() => { m.fitBounds(b, { padding: [20, 20] }); }, [b, m]); return null; }

interface Early { establishment_probability: number; overall_risk: number; overall_level: string; water_risk: number; heat_risk: number; model_confidence: number; levels: Record<string, string>; weather_source: string }

export default function FarmDetail() {
  const { id } = useParams(); const nav = useNavigate(); const { t, lang } = useT();
  const [farm, setFarm] = useState<FD | null>(null);
  const [obs, setObs] = useState<Observation[]>([]);
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [img, setImg] = useState<string | null>(null);
  const [show, setShow] = useState(true);
  const [mode, setMode] = useState<"live" | "synthetic">("synthetic");
  const [scenario, setScenario] = useState("healthy");
  const [ins, setIns] = useState<Insights | null>(null);
  const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  const [early, setEarly] = useState<Early | null>(null); const [rain, setRain] = useState(0);
  const [hist, setHist] = useState<AnomalyEvent[]>([]);
  const [wi, setWi] = useState<{ baseline: Early; scenario: Early } | null>(null);
  const [wiBusy, setWiBusy] = useState(false);
  const [rev, setRev] = useState(0);

  const load = useCallback(async () => {
    const [f, o, r] = await Promise.all([api<FD>(`/farms/${id}`), api<Observation[]>(`/farms/${id}/observations`), api<AgentRun[]>(`/farms/${id}/agent-runs`)]);
    setFarm(f); setObs(o); setRuns(r);
    api<AnomalyEvent[]>(`/farms/${id}/anomaly-history`).then(setHist).catch(() => {});
    setSel((cur) => cur ?? o.find((x) => x.has_image)?.id ?? null);
  }, [id]);
  useEffect(() => {
    load().catch((e) => setErr(e.message));
    api<{ capabilities: Capabilities }>("/dashboard").then((d) => { setCaps(d.capabilities); setMode(d.capabilities.live_satellite ? "live" : "synthetic"); });
    api<Insights>(`/insights/farms/${id}`).then(setIns).catch(() => {});
    api<{ results: Early } | null>(`/farms/${id}/early-risk`).then((r) => r && setEarly(r.results)).catch(() => {});
  }, [id, load]);
  useEffect(() => {
    let url: string | null = null; setImg(null);
    if (sel) blobUrl(`/observations/${sel}/ndvi.png`).then((u) => { url = u; setImg(u); }).catch(() => {});
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [sel]);

  const { job, err: jerr, start, busy } = useMonitorJob(id, () => { load().catch(() => {}); api<Insights>(`/insights/farms/${id}`).then(setIns).catch(() => {}); });
  useEffect(() => { if (job?.status === "succeeded") { setMsg(t(`dec.${job.result?.decision ?? "new_observation"}`)); if (job.result?.observation_id) setSel(job.result.observation_id); } }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  const run = () => start(mode, mode === "synthetic" ? scenario : undefined);
  async function whatIf(preset: "rain" | "water" | "both") {
    setWiBusy(true); setErr("");
    try { setWi(await api<{ baseline: Early; scenario: Early }>(`/farms/${id}/what-if`, { json: { preset } })); }
    catch (e) { setErr((e as Error).message); } finally { setWiBusy(false); }
  }
  async function act(path: string, done?: string) { setErr(""); try { await api(path, { method: "POST" }); if (done) setMsg(done); await load(); } catch (e) { setErr((e as Error).message); } }

  if (err && !farm) return <div className="note error">{err}</div>;
  if (!farm) return <Spinner />;
  const poly = fromGeoJSON(farm.boundary);
  const cur = obs.find((o) => o.id === sel);
  const V = farm.latest_valid;                       // latest observation captured on/after the planting date
  const pre = (d: string) => d.slice(0, 10) < farm.planting_date;
  const preOnly = !V && obs.some((o) => pre(o.acquired_at));
  const post = obs.filter((o) => !pre(o.acquired_at)).sort((a, b) => a.acquired_at.localeCompare(b.acquired_at));
  const status = V?.health_status ?? null;           // healthy | moderate | stress
  const todo = status === "stress" ? ["a", "b", "c"].map((k) => t(`todo.stress.${k}`)) : status === "moderate" ? ["a", "b", "c"].map((k) => t(`todo.moderate.${k}`)) : status === "healthy" ? ["a", "b", "c"].map((k) => t(`todo.healthy.${k}`)) : [];
  const topFactor = V?.factors && (V.severity ?? 0) > 0 ? Object.entries(V.factors).sort((a, b) => b[1] - a[1])[0][0] : null;
  return (
    <>
      <div className="row-between">
        <div><Link to="/app/farms" className="muted small">← {t("nav.farms")}</Link><h1>{farm.name}</h1>
          <p className="muted">{t(`crop.${farm.crop_type}`)} · {farm.area_ha.toFixed(2)} {t("common.ha")} · {t("farm.stage")}: {t(`stage.${farm.growth_stage}`)} · {t("farm.days")}: {Math.max(farm.days_after_planting, 0)} · {t("farm.planting")}: {fmtDate(farm.planting_date, lang)}</p></div>
        <div className="actions">
          {farm.monitoring_status === "active" ? <button className="btn ghost" onClick={() => act(`/farms/${id}/pause`)}>{t("farm.pause")}</button> : <button className="btn primary" onClick={() => act(`/farms/${id}/activate`)}>{t("farm.activate")}</button>}
          <Link className="btn ghost" to={`/app/farms/${id}/edit`}>{t("common.edit")}</Link>
          <button className="btn danger" onClick={async () => { if (confirm(t("farm.confirm_delete"))) { await api(`/farms/${id}`, { method: "DELETE" }); nav("/app/farms"); } }}>{t("common.delete")}</button>
        </div>
      </div>
      {msg && <div className="note ok">{msg}</div>}<ErrorNote msg={err || jerr} />
      {job && <div className={`note ${job.status === "failed" || job.status === "dead" ? "error" : "info"}`}>{t(`job.${job.status}`)}{job.error && ` — ${job.error}`}</div>}

      {preOnly && <div className="note warn fh-pre" role="status"><b>{t("pre.title")}</b><br />{t("pre.body", { date: fmtDate(farm.latest?.acquired_at, lang), plant: fmtDate(farm.planting_date, lang) })}<br /><b>{t("pre.wait")}</b></div>}

      <Card title={t("fh.title")}>
        {!V ? <p className="muted">{preOnly ? t("pre.wait") : t("fh.none")}</p> : (
          <>
            <div className="fh-top"><HealthBadge status={V.health_status} /><span className="fh-msg">{t(`fh.msg.${status}`)}</span></div>
            <div className="fh-grid">
              <div className="fh-c ok"><small>{t("fh.healthy")}</small><b>{(V.pct_healthy ?? 0).toFixed(0)}%</b></div>
              <div className="fh-c warn"><small>{t("fh.attention")}</small><b>{(V.pct_moderate ?? 0).toFixed(0)}%</b></div>
              <div className="fh-c bad"><small>{t("fh.severe")}</small><b>{(V.pct_stress ?? 0).toFixed(0)}%</b></div>
              <div className="fh-c"><small>{t("fh.latest")}</small><b>{fmtDate(V.acquired_at, lang)}</b></div>
            </div>
            <p className="small muted">{V.source === "synthetic" ? <b className="syn">SYNTHETIC DEMO</b> : "Sentinel-2"} · {t("fh.basis")}</p>
          </>)}
      </Card>

      <div className="grid2 wide-left">
        <Card title={t("map.title")} actions={img && <label className="check"><input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} />{t("map.overlay")}</label>}>
          <MapContainer center={poly[0]} zoom={16} className="map" scrollWheelZoom>
            <TileLayer attribution="Tiles © Esri" url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}" maxZoom={19} />
            <Polygon positions={poly} pathOptions={{ color: "#a3e635", weight: 2, fillOpacity: 0 }} />
            {show && img && cur?.ndvi_bounds && <ImageOverlay url={img} bounds={cur.ndvi_bounds} opacity={0.85} />}
            <Fit b={L.latLngBounds(poly)} />
          </MapContainer>
          <div className="legend"><span>{t("map.low")}</span><i className="ramp" /><span>{t("map.high")}</span><small>{t("map.legend")} · {t("map.cloud")}</small></div>
          {cur && <p className="small muted">{t("res.date")}: {fmtDateTime(cur.acquired_at, lang)} · {t("res.source")}: {cur.source === "synthetic" ? <b className="syn">SYNTHETIC DEMO</b> : "Sentinel-2 L2A"}{pre(cur.acquired_at) && <> · <b className="warn-t">{t("pre.tag")}</b></>}</p>}
          <p className="small muted">{t("map.ndvi_note")}</p>
        </Card>

        <div className="stack">
          <Card title={t("todo.title")}>
            {!V ? <p className="muted">{t("todo.none")}</p> : (
              <>
                <ol className="fh-todo">{todo.map((x) => <li key={x}>{x}</li>)}</ol>
                {topFactor && <div className="action-box"><b>{t("res.action")}</b><p>{t(`act.${topFactor}`)}</p></div>}
                <p className="small muted">{t("todo.caveat")}</p>
              </>)}
          </Card>
          <Card title={t("mon.title")}>
            <div className="form-grid">
              <Field label={t("mon.mode")}><select value={mode} onChange={(e) => setMode(e.target.value as "live" | "synthetic")}>
                <option value="live">{t("mon.live")}</option>{caps?.synthetic_demo && <option value="synthetic">{t("mon.synthetic")}</option>}</select></Field>
              {mode === "synthetic" && <Field label={t("mon.scenario")}><select value={scenario} onChange={(e) => setScenario(e.target.value)}>{caps?.scenarios.map((s) => <option key={s} value={s}>{t(`sc.${s}`)}</option>)}</select></Field>}
            </div>
            {mode === "synthetic" ? <p className="small muted">{t("mon.synthetic_note")}</p> : !caps?.live_satellite && <p className="small warn-t">{t("mon.live_missing")}</p>}
            <div className="actions"><button className="btn primary" disabled={busy} onClick={run}>{busy ? t("mon.running") : t("mon.run")}</button>
              {caps?.synthetic_demo && <button className="btn ghost" disabled={busy} onClick={() => act(`/farms/${id}/demo-history`, t("mon.history_done"))}>{t("mon.history")}</button>}</div>
          </Card>
        </div>
      </div>

      <div className="grid2">
        <Card title={t("early.title")}>
          <p className="muted small">{t("early.intro")}</p>
          <EarlyCare farmId={id!} onSaved={() => setRev((x) => x + 1)} />
          {early && <p className="small muted fc-model">{t("early.model")}: {t(`risk.${early.overall_level}`)} ({t("early.estimate")})</p>}
        </Card>
        <ReportCard farmId={id!} refresh={rev} />
      </div>

      <Card title={t("tl.title")}>
        <p className="muted small">{t("tl.intro")}</p>
        <ol className="timeline fh-tl">
          {obs.slice().sort((a, b) => a.acquired_at.localeCompare(b.acquired_at)).map((o) => (
            <li key={o.id}>
              <div className="rt wrap"><b>{fmtDate(o.acquired_at, lang)}</b>{pre(o.acquired_at) ? <span className="chip">{t("pre.tag")}</span> : o.usable ? <HealthBadge status={o.health_status} /> : <span className="chip">{t("tl.unusable")}</span>}{o.source === "synthetic" && <span className="syn">synthetic</span>}</div>
              <small className="muted">{pre(o.acquired_at) ? t("tl.pre") : o.usable ? `NDVI ${o.ndvi_mean?.toFixed(2)} · ${t("fh.healthy")} ${(o.pct_healthy ?? 0).toFixed(0)}% · ${t("fh.severe")} ${(o.pct_stress ?? 0).toFixed(0)}%` : o.unusable_reason}</small>
            </li>))}
          {post.length === 0 && <li className="fh-wait"><b>{t("tl.next")}</b><br /><small className="muted">{t("pre.wait")}</small></li>}
        </ol>
        {post.length >= 2 ? <NdviChart obs={post} /> : <p className="small muted">{t("tl.empty")}</p>}
        {hist.length > 0 && <details><summary>{t("hist.title")}</summary><ol className="timeline">{hist.map((e) => (
          <li key={e.id}><div className="rt wrap"><StateBadge state={e.to_state} />{e.severity > 0 && <SevBadge severity={e.severity} />}{e.source === "synthetic" && <span className="syn">{t("hist.synthetic")}</span>}</div>
            <small className="muted">{fmtDateTime(e.acquired_at ?? e.created_at, lang)}{e.detail?.ndvi != null ? ` · NDVI ${e.detail.ndvi.toFixed(2)}` : ""}</small></li>))}</ol></details>}
      </Card>

      <details className="fh-more">
        <summary>{t("sat.explore")}</summary>
        <p className="small muted">{t("sat.intro")}</p>
        <SatelliteReceipt obsId={sel} />
        <Card title={t("obs.title")}>
          {obs.length === 0 ? <p className="muted">{t("obs.none")}</p> : (
            <div className="table-wrap"><table>
              <thead><tr><th>{t("obs.date")}</th><th>{t("res.source")}</th><th>{t("res.ndvi")}</th><th>{t("h.healthy")}</th><th>{t("obs.cloud")}</th><th>{t("obs.quality")}</th><th /></tr></thead>
              <tbody>{obs.map((o) => (
                <tr key={o.id} className={o.id === sel ? "sel" : ""} onClick={() => o.has_image && setSel(o.id)}>
                  <td>{fmtDate(o.acquired_at, lang)}{pre(o.acquired_at) && <small className="warn-t"> · {t("pre.tag")}</small>}</td><td>{o.source === "synthetic" ? <span className="syn">synthetic</span> : "S2"}</td>
                  <td>{o.usable ? o.ndvi_mean?.toFixed(2) : <span className="muted">{o.unusable_reason}</span>}</td>
                  <td>{o.usable && !pre(o.acquired_at) ? <HealthBadge status={o.health_status} /> : "–"}</td><td>{pct(o.cloud_cover_farm)}</td><td>{pct(o.quality_score)}</td>
                  <td><button className="btn ghost sm" onClick={(e) => { e.stopPropagation(); download(`/observations/${o.id}/geotiff`, `ndvi-${o.id}.tif`); }}>{t("obs.download")}</button></td></tr>))}</tbody>
            </table></div>)}
        </Card>
      </details>

      <details className="fh-more">
        <summary>{t("exp.title")}</summary>
        <p className="small muted">{t("exp.intro")}</p>
        {ins && id && <InvestigationPanel farmId={id} ins={ins} />}
        <div className="grid2">
          <Card title={t("whatif.title")}>
            <p className="small muted">{t("whatif.desc")}</p>
            <div className="form-grid"><Field label={t("early.rain_add")}><input type="number" min="0" value={rain} onChange={(e) => setRain(Number(e.target.value))} /></Field></div>
            <button className="btn ghost" onClick={async () => setEarly(await api<Early>(`/farms/${id}/early-risk`, { json: { rain_add: rain, water_full: false } }))}>{t("early.run")}</button>
            {early && <dl className="kv">
              <div><dt>{t("early.estab")}</dt><dd>{pct(early.establishment_probability)}</dd></div>
              <div><dt>{t("early.overall")}</dt><dd>{t(`risk.${early.overall_level}`)}</dd></div>
              <div><dt>{t("early.water")}</dt><dd>{pct(early.water_risk)}</dd></div>
              <div><dt>{t("early.heat")}</dt><dd>{pct(early.heat_risk)}</dd></div>
              <div><dt>{t("early.conf")}</dt><dd>{pct(early.model_confidence)}</dd></div></dl>}
            <div className="actions">{(["rain", "water", "both"] as const).map((k) => <button key={k} className="btn ghost sm" disabled={wiBusy} onClick={() => whatIf(k)}>{t(`whatif.${k}`)}</button>)}</div>
            {wi && <div className="cmp">
              <div><h4>{t("whatif.baseline")}</h4><dl className="kv"><div><dt>{t("whatif.estab")}</dt><dd>{pct(wi.baseline.establishment_probability)}</dd></div><div><dt>{t("whatif.overall")}</dt><dd>{pct(wi.baseline.overall_risk)}</dd></div><div><dt>{t("whatif.water_risk")}</dt><dd>{pct(wi.baseline.water_risk)}</dd></div></dl></div>
              <div><h4>{t("whatif.scenario")}</h4><dl className="kv"><div><dt>{t("whatif.estab")}</dt><dd>{pct(wi.scenario.establishment_probability)}</dd></div><div><dt>{t("whatif.overall")}</dt><dd>{pct(wi.scenario.overall_risk)}</dd></div><div><dt>{t("whatif.water_risk")}</dt><dd>{pct(wi.scenario.water_risk)}</dd></div></dl></div>
            </div>}
            <p className="small muted">{t("whatif.note")} {t("early.disclaimer")}</p>
          </Card>
          <Card title={t("agent.title")}>
            <p className="small muted">{t("agent.note")}</p>
            {runs.slice(0, 3).map((r) => (
              <details key={r.id}><summary>{fmtDateTime(r.created_at, lang)} · {t(`dec.${r.decision}`)}</summary>
                <ol className="steps-log">{r.steps.map((s, i) => <li key={i}><code>{s.tool}</code> <small>{JSON.stringify(s.result)}</small>{s.note && <em> — {s.note}</em>}</li>)}</ol></details>))}
          </Card>
        </div>
      </details>
    </>
  );
}
