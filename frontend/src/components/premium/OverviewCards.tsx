import { Link } from "react-router-dom";
import { useLoad } from "../../hooks";
import { useT } from "../../i18n";
import type { FarmDetail, Insights, MonStatus, Observation } from "../../types";
import { AreaChart, BarChart, Distribution } from "./charts";
import Reveal from "./Reveal";
import { WxIcon, wxLabel } from "./wx";
import type { Forecast, YieldRec } from "./types";

const ago = (s?: string | null, lang = "en") => (s ? new Date(s).toLocaleString(lang === "kn" ? "kn-IN" : "en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");

/** The seven overview cards. With a farm they show only stored/real values and say so when a value is missing.
 *  Without one (public landing page) they show clearly labelled DEMONSTRATION data. */
export default function OverviewCards({ farmId, demo = false }: { farmId?: string; demo?: boolean }) {
  const real = !demo && !!farmId;
  const farm = useLoad<FarmDetail>(real ? `/farms/${farmId}` : null);
  const obs = useLoad<Observation[]>(real ? `/farms/${farmId}/observations?limit=12` : null, { validate: Array.isArray });
  const fc = useLoad<Forecast>(real ? `/farms/${farmId}/weather/forecast` : null);
  const yl = useLoad<YieldRec[]>(real ? `/yield-records?farm_id=${farmId}` : null, { validate: Array.isArray });
  const st = useLoad<MonStatus>(real ? `/monitoring/farms/${farmId}/status` : null);
  const ins = useLoad<Insights>(real ? `/insights/farms/${farmId}` : null);
  return <CardsView demo={demo || !farmId} farm={farm.data} obs={obs.data} fc={fc.data} fcErr={fc.error} yields={yl.data} st={st.data} ins={ins.data} loading={real && (farm.loading || obs.loading)} farmId={farmId} />;
}

const DEMO_FC: Forecast = { status: "ok", source: "demo", fetched_at: "", timezone: "", location: { lat: 0, lng: 0 }, farm: { id: "", name: "Demo", crop_type: "" },
  current: { time: null, temp_c: 28, feels_c: 30, humidity: 62, rain_mm: 0, wind_kmh: 12, code: 2 }, hourly: [], alerts: [], coverage: { official_warnings: false, nowcast: false, forecast_step: "hourly" }, insights: [],
  daily: [["Today", 31, 10, 3.1, 4.6, 0], ["Tomorrow", 32, 20, 4.2, 4.8, 1], ["Day 3", 30, 55, 11, 4.0, 61]].map(([d, hi, p, r, e, c], i) => ({ date: String(d), tmax_c: hi as number, tmin_c: 21, rain_mm: r as number, rain_prob: p as number, wind_kmh: 12, et0_mm: e as number, code: c as number, i })) as never,
  water_balance: { days: 7, rain_mm: 18, et0_mm: 30, balance_mm: -12 } };

function Head({ icon, title, to, demo }: { icon: string; title: string; to?: string; demo?: boolean }) {
  const { t } = useT();
  return <header className="pf-card-head"><span className="pf-ico" aria-hidden>{icon}</span><h3>{title}</h3>{demo && <em className="pf-demo">{t("pf.demo_tag")}</em>}{to && <Link to={to} className="pf-arrow" aria-label={`${title} →`}>→</Link>}</header>;
}
const Missing = ({ children }: { children: string }) => <p className="pf-missing">{children}</p>;

function CardsView({ demo, farm, obs, fc, fcErr, yields, st, ins, loading, farmId }: { demo: boolean; farm: FarmDetail | null; obs: Observation[] | null; fc: Forecast | null; fcErr: string; yields: YieldRec[] | null; st: MonStatus | null; ins: Insights | null; loading: boolean; farmId?: string }) {
  const { t, lang, pick } = useT();
  const F = demo ? DEMO_FC : fc;
  const usable = (obs ?? []).filter((o) => o.usable && o.ndvi_mean != null).slice().reverse();
  const latest = demo ? null : usable[usable.length - 1] ?? null;
  const series = demo ? [0.52, 0.58, 0.61, 0.66, 0.71, 0.78].map((y, i) => ({ x: `2026-0${i + 1}-15`, y })) : usable.map((o) => ({ x: o.acquired_at, y: o.ndvi_mean }));
  const ndvi = demo ? 0.78 : latest?.ndvi_mean ?? null;
  const change = demo ? 12 : latest?.change_pct ?? null;
  const dist = demo ? { h: 72, m: 20, s: 8 } : latest ? { h: latest.pct_healthy ?? 0, m: latest.pct_moderate ?? 0, s: latest.pct_stress ?? 0 } : null;
  const ndmi = demo ? [0.31, 0.33, 0.36, 0.34, 0.38].map((y, i) => ({ x: `2026-0${i + 2}-10`, y })) : usable.map((o) => ({ x: o.acquired_at, y: o.ndmi_mean }));
  const sm = demo ? 32 : farm?.soil_moisture_pct ?? null;
  const yrs = demo ? [["2021", 3.6], ["2022", 3.9], ["2023", 4.1], ["2024", 4.4], ["2025", 4.8]] as [string, number][] : (yields ?? []).slice().reverse().map((y) => [y.season, y.yield_t_ha] as [string, number]);
  const lastY = demo ? { y: 4.8, prod: 12.0 } : yields?.length ? { y: yields[0].yield_t_ha, prod: yields[0].production_kg / 1000 } : null;
  const wb = F?.status === "ok" ? F.water_balance : null;
  const next3 = F?.status === "ok" ? F.daily.slice(0, 3).reduce((s, d) => s + (d.rain_mm ?? 0), 0) : 0;
  const irr = !wb ? null : wb.balance_mm <= -15 && next3 < 5 ? "demand" : next3 >= 15 ? "delay" : "ok";
  const recs = demo ? ["Investigate areas with declining vegetation", "Review irrigation needs against soil moisture", "Monitor weather-related crop risks"] : (ins?.recommendations ?? []).slice(0, 4).map((r) => pick(r.action));
  const conn = !demo && st ? st : null;
  const ok = (v: unknown) => v !== null && v !== undefined;

  if (loading) return <div className="pf-grid-cards" aria-busy="true">{Array.from({ length: 7 }, (_, i) => <div key={i} className="pf-card pf-skel" />)}</div>;
  return (
    <div className="pf-grid-cards">
      {demo && <p className="pf-banner" role="note">{t("pf.demo_banner")}</p>}

      <Reveal className="pf-card c-health"><Head icon="🌿" title={t("pf.c.health")} to={farmId ? "/app/health" : undefined} demo={demo} />
        {ok(ndvi) ? <>
          <div className="pf-big">{(ndvi as number).toFixed(2)}{ok(change) && <span className={`pf-delta ${(change as number) >= 0 ? "up" : "down"}`}>{(change as number) >= 0 ? "↑" : "↓"} {Math.abs(change as number).toFixed(0)}%</span>}</div>
          <p className="pf-sub">{demo ? "Good vegetation" : t(`h.${farm?.health_status ?? "none"}`)} · NDVI{!demo && farm?.anomaly_state ? ` · ${t(`state.${farm.anomaly_state}`)}` : ""}</p>
          <AreaChart points={series} label="NDVI history" min={0} max={1} height={110} />
          {dist && <Distribution parts={[{ label: t("h.healthy"), pct: dist.h, color: "#22C55E" }, { label: t("h.moderate"), pct: dist.m, color: "#F5C84B" }, { label: t("h.stress"), pct: dist.s, color: "#FF646B" }]} />}
        </> : <Missing>{t("pf.no_obs")}</Missing>}
      </Reveal>

      <Reveal className="pf-card c-soil" delay={80}><Head icon="💧" title={t("pf.c.soil")} to={farmId ? "/app/soil" : undefined} demo={demo} />
        {ok(sm) ? <div className="pf-big">{(sm as number).toFixed(0)}%<span className="pf-pill">{demo ? "Optimal" : t("pf.entered")}</span></div> : <Missing>{t("pf.no_sm")}</Missing>}
        {ndmi.filter((p) => p.y != null).length >= 2 && <><AreaChart points={ndmi} color="#8CCB5E" label="NDMI trend" height={90} /><p className="pf-note">{t("pf.ndmi_note")}</p></>}
        <p className="pf-sub">{t("pf.updated")}: {demo ? "—" : ago(latest?.acquired_at, lang)}</p>
      </Reveal>

      <Reveal className="pf-card c-wx" delay={160}><Head icon="⛅" title={t("pf.c.weather")} to={farmId ? "/app/weather" : undefined} demo={demo} />
        {F?.status === "ok" ? <>
          <div className="pf-wx"><WxIcon code={F.current.code} size={52} /><div><div className="pf-big">{F.current.temp_c?.toFixed(0)}°C</div><p className="pf-sub">{wxLabel(F.current.code)}</p></div></div>
          <ul className="pf-kv"><li><span>{t("pf.humidity")}</span><b>{F.current.humidity ?? "—"}%</b></li><li><span>{t("pf.rain_prob")}</span><b>{F.daily[0]?.rain_prob ?? "—"}%</b></li><li><span>{t("pf.wind")}</span><b>{F.current.wind_kmh?.toFixed(0) ?? "—"} km/h</b></li></ul>
          <div className="pf-mini">{F.daily.slice(0, 3).map((d) => <div key={d.date}><small>{demo ? d.date : new Date(d.date).toLocaleDateString(undefined, { weekday: "short" })}</small><WxIcon code={d.code} size={26} /><b>{d.tmax_c?.toFixed(0)}°</b><em>{d.rain_prob ?? 0}%</em></div>)}</div>
        </> : <Missing>{fcErr || (F && "detail" in F ? F.detail : t("pf.wx_unavail"))}</Missing>}
      </Reveal>

      <Reveal className="pf-card c-yield" delay={240}><Head icon="🌾" title={t("pf.c.yield")} to={farmId ? "/app/yield" : undefined} demo={demo} />
        {lastY ? <>
          <div className="pf-big">{lastY.y.toFixed(1)}<small> t/ha</small></div><p className="pf-sub">{t("pf.recorded")} · {lastY.prod.toFixed(1)} t</p>
          <BarChart bars={yrs.map(([label, value]) => ({ label, value }))} label="Recorded yield by season" unit=" t/ha" height={100} />
        </> : <Missing>{t("pf.no_yield")}</Missing>}
        <p className="pf-note">{t("pf.yield_note")}</p>
      </Reveal>

      <Reveal className="pf-card c-sat" delay={0}><Head icon="🛰" title={t("pf.c.sat")} demo={demo} />
        <ul className="pf-kv">
          <li><span>{t("pf.sat_source")}</span><b>{demo ? "Sentinel-2 L2A" : latest ? (latest.source === "synthetic" ? "SYNTHETIC DEMO" : "Sentinel-2 L2A") : "—"}</b></li>
          <li><span>{t("pf.sat_latest")}</span><b>{demo ? "—" : ago(latest?.acquired_at, lang)}</b></li>
          <li><span>{t("pf.sat_proc")}</span><b>{demo ? "Completed" : conn?.current_job ? t(`job.${conn.current_job.status}`) : "—"}</b></li>
          <li><span>{t("pf.sat_lastok")}</span><b>{demo ? "—" : ago(conn?.last_successful_run?.finished_at, lang)}</b></li>
          <li><span>{t("pf.sat_avail")}</span><b>{demo ? "—" : conn ? (conn.scheduler.live_configured ? t("pf.live_on") : t("pf.live_off")) : "—"}</b></li>
        </ul>
      </Reveal>

      <Reveal className="pf-card c-irr" delay={80}><Head icon="🚿" title={t("pf.c.irr")} to={farmId ? "/app/weather" : undefined} demo={demo} />
        {wb ? <>
          <ul className="pf-kv"><li><span>{t("pf.rain7")}</span><b>{wb.rain_mm} mm</b></li><li><span>ET₀ (7 d)</span><b>{wb.et0_mm} mm</b></li><li><span>{t("pf.balance")}</span><b className={wb.balance_mm < 0 ? "neg" : "pos"}>{wb.balance_mm > 0 ? "+" : ""}{wb.balance_mm} mm</b></li></ul>
          {irr && <p className={`pf-advice ${irr}`}>{t(`pf.irr.${irr}`)}</p>}
          <p className="pf-note">{t("pf.irr_note")}</p>
        </> : <Missing>{t("pf.wx_unavail")}</Missing>}
      </Reveal>

      <Reveal className="pf-card c-ai wide" delay={160}><Head icon="✦" title={t("pf.c.ai")} to={farmId ? "/app/assistant" : undefined} demo={demo} />
        {recs.length ? <ul className="pf-recs">{recs.map((r) => <li key={r}><i aria-hidden>›</i>{r}</li>)}</ul> : <Missing>{t("pf.no_recs")}</Missing>}
        <p className="pf-note">{demo ? t("pf.recs_demo") : t("pf.recs_note")}</p>
      </Reveal>
    </div>
  );
}
