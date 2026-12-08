import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { useLoad, useMonitorJob } from "../../hooks";
import { useT } from "../../i18n";
import type { Assessment, Dashboard, IntelFarm } from "../../types";
import { fmtDate, fmtDateTime, HealthBadge, pct, SevBadge, StateBadge } from "../common";
import InvestigationPanel from "../InvestigationPanel";
import TrendChart from "../TrendChart";
import { Panel } from "./ui";

export function FarmIntel({ farmId, onFarm, onChanged }: { farmId: string; onFarm: (id: string) => void; onChanged: () => void }) {
  const { t, lang, pick } = useT();
  const farms = useLoad<IntelFarm[]>("/intelligence/farms", { validate: Array.isArray });
  const list = farms.data ?? [];
  useEffect(() => { if (list.length && !list.some((f) => f.id === farmId)) onFarm(list[0].id); }, [list, farmId, onFarm]);
  const sel = list.some((f) => f.id === farmId) ? farmId : null;
  const a = useLoad<Assessment>(sel ? `/intelligence/farms/${sel}/assessment` : null, { refreshMs: 30000, validate: (x) => !!x && typeof x === "object" && "farm" in (x as object) });
  const caps = useLoad<Dashboard>("/dashboard");
  const live = !!caps.data?.capabilities.live_satellite;
  const [scen, setScen] = useState("stress");
  const endpoint = useCallback((id: string) => `/intelligence/farms/${id}/investigate`, []);
  const done = useCallback(() => { a.reload(); onChanged(); }, [a, onChanged]);
  const { job, err: jerr, start, busy } = useMonitorJob(sel ?? undefined, done, endpoint);
  const askBody = async () => {
    // start() posts {mode, scenario}; for live mode no scenario is sent
    await start(live ? "live" : "synthetic", live ? undefined : scen);
  };
  const d = a.data;
  const L = d?.latest;
  const series = d ? [{ farm_id: d.farm.id, name: d.farm.name, points: d.timeline.map((p) => ({ t: p.acquired_at, ndvi: p.ndvi_mean, expected: p.expected_ndvi ?? 0, source: p.source })) }] : [];

  return (
    <>
      <Panel title={t("intel.farm")} loading={farms.loading} error={farms.error} onRetry={farms.reload}
             empty={list.length === 0 ? <><b>🌱</b>{t("dash.no_farms")} <Link className="btn primary sm" to="/app/farms/new">{t("dash.add_farm")}</Link></> : undefined}
             actions={list.length > 0 && <span className="runbar">
               {list.length > 1 && <select value={sel ?? ""} onChange={(e) => onFarm(e.target.value)} aria-label={t("dash.pick_farm")}>{list.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>}
               {!live && <select value={scen} onChange={(e) => setScen(e.target.value)} aria-label={t("mon.scenario")}>{(caps.data?.capabilities.scenarios ?? ["healthy", "stress"]).map((s) => <option key={s} value={s}>{t(`sc.${s}`)}</option>)}</select>}
               <button className="btn primary sm" disabled={busy || !sel} onClick={askBody}>{busy ? t("mon.running") : t("intel.analyse")}</button></span>}>
        {(job || jerr) && <div className={`note ${job?.status === "failed" || job?.status === "dead" || jerr ? "error" : "info"}`}>{jerr || (job && t(`job.${job.status}`))}{job?.error && ` — ${job.error}`}</div>}
        {!live && <p className="small muted">{t("mon.synthetic_note")}</p>}
        {a.loading ? <div className="skel"><i style={{ width: "80%" }} /><i style={{ width: "60%" }} /></div> : a.error ? <div className="note error">{a.error} <button className="btn ghost sm" onClick={a.reload}>{t("common.retry")}</button></div> : d && <>
          <p className="muted">{t(`crop.${d.farm.crop_type}`)} · {t("farm.stage")}: {t(`stage.${d.farm.growth_stage}`)} · {t("farm.days")}: {d.farm.days_after_planting} · {t(`irr.${d.farm.irrigation_type}`)}</p>
          {!L ? <div className="empty"><b>🛰</b>{t("intel.no_obs")}</div> : <>
            <div className="rt wrap"><HealthBadge status={L.health_status} /><StateBadge state={L.anomaly_state} />{(L.severity ?? 0) > 0 && <SevBadge severity={L.severity ?? 0} />}
              <small className="muted">{fmtDateTime(L.acquired_at, lang)} · {L.source === "synthetic" ? <b className="syn">SYNTHETIC DEMO</b> : "Sentinel-2 L2A"}</small></div>
            <div className="idx">{([["NDVI", L.current_ndvi], ["NDRE", L.ndre_mean], ["NDMI", L.ndmi_mean], ["EVI", L.evi_mean]] as const).map(([k, v]) => <div key={k}><small>{k}</small><b>{v == null ? "–" : v.toFixed(2)}</b></div>)}
              <div><small>{t("res.change")}</small><b>{L.change_pct == null ? "–" : `${L.change_pct.toFixed(0)}%`}</b></div></div></>}
          <div className="grid2">
            <div><h4>{t("intel.history")}</h4>{d.timeline.length < 2 ? <p className="muted small">{t("intel.history_few")}</p> : <TrendChart series={series} />}
              <h4>{t("hist.title")}</h4>{d.anomaly_events.length === 0 ? <p className="muted small">{t("hist.none")}</p> : <ol className="timeline">{d.anomaly_events.slice(0, 5).map((e) => (
                <li key={e.id}><div className="rt wrap"><StateBadge state={e.to_state} />{e.severity > 0 && <SevBadge severity={e.severity} />}</div><small className="muted">{fmtDate(e.created_at, lang)}{e.detail?.ndvi != null ? ` · NDVI ${e.detail.ndvi.toFixed(2)}` : ""}</small></li>))}</ol>}</div>
            <div>
              <h4>{t("intel.quality")}</h4>
              <dl className="kv">
                <div><dt>{t("obs.quality")}</dt><dd>{pct(d.evidence.quality)}</dd></div>
                <div><dt>{t("obs.cloud")}</dt><dd>{pct(d.evidence.cloud)}</dd></div>
                <div><dt>{t("intel.obs_used")}</dt><dd>{d.evidence.observations_used}</dd></div></dl>
              <h4>{t("wx.title")}</h4>
              {d.weather.status !== "ok" ? <p className="muted small">{t("wx.none")}</p> : <p className="small">{t("wx.rain")}: {Math.round(d.weather.rain30 ?? 0)} mm · {t("wx.tmax")}: {(d.weather.tmax7 ?? 0).toFixed(1)}°C · {t("wx.heat")}: {d.weather.heat_days14}<br /><span className="muted">{t("wx.src")}: {d.weather.sources?.join(", ")}{d.weather.synthetic && ` (${t("hist.synthetic")})`} · {t("wx.observed")} · {t("wx.noforecast")}</span></p>}
              <h4>{t("soil.title")}</h4>
              {d.soil.status === "missing" ? <p className="muted small">{t("soil.none")}</p> : <p className="small">{Object.entries(d.soil.values).map(([k, v]) => `${t(`soilf.${k}`)} ${v} (${d.soil.origin[k] === "farmer" ? t("soil.farmer") : t("soil.modelled")})`).join(" · ")}</p>}
              {d.soil.missing.length > 0 && <p className="small muted">{t("soil.missing")}: {d.soil.missing.map((m) => pick(m.label)).join(", ")}</p>}
              {d.soil.disclosure && <p className="small muted">{pick(d.soil.disclosure)}</p>}
            </div>
          </div>
          <p className="small"><Link to={`/app/farms/${d.farm.id}`}>{t("intel.open_farm")} →</Link></p>
        </>}
      </Panel>

      {d && <>
        <InvestigationPanel farmId={d.farm.id} ins={{ investigation: d.investigation, recommendations: [] } as never} showRecs={false} />
        <Recommendations a={d} />
      </>}
    </>
  );
}

function Recommendations({ a }: { a: Assessment }) {
  const { t, lang, pick } = useT();
  const inv = a.investigation;
  return (
    <Panel title={t("intel.recs")} empty={a.recommendations.length === 0 ? <><b>🧭</b>{t("intel.recs_none")}</> : undefined}>
      <ul className="rec-list">
        {a.recommendations.map((r) => {
          const hyp = inv?.hypotheses.find((h) => h.key === r.rationale?.hypothesis);
          return (
            <li key={r.id} className={`p${r.priority}`}>
              <header><span className="prio">{t(`prio.${r.priority}`)}</span><b>{pick(r.action)}</b></header>
              <dl>
                <dt>{t("intel.why")}</dt><dd>{t(`rec.why.${r.kind}`)}{hyp && ` ${t("intel.top_hyp", { h: pick(hyp.title), p: hyp.share_pct })}`}</dd>
                <dt>{t("inv.for")}</dt><dd>{hyp && hyp.supporting.length > 0 ? hyp.supporting.map((s) => pick(s)).join("; ") : inv && inv.limiting_factors.length ? inv.limiting_factors.map((s) => pick(s)).join("; ") : t("intel.none_listed")}</dd>
                <dt>{t("intel.limits")}</dt><dd>{inv?.assessment_status === "INSUFFICIENT_EVIDENCE" ? t("inv.insufficient_d") : hyp ? t(`unc.${hyp.uncertainty}`) : t("intel.sat_only")}</dd>
              </dl>
              <small className="muted">{t("intel.generated")}: {fmtDateTime(r.created_at, lang)} · {t("inv.no_auto")}</small>
            </li>);
        })}
      </ul>
    </Panel>
  );
}
