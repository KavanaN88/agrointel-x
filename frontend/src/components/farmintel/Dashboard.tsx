import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { useLoad } from "../../hooks";
import { fmtDate, fmtDateTime, Spinner } from "../common";
import ErrorBoundary from "../ErrorBoundary";
import type { FarmSummary } from "../../types";
import { EV_KEY, useF, type Bi, type FKey } from "./strings";

interface Ev { type: string; source: string; observed_at: string | null; synthetic: boolean }
interface Action { key: string; code: string; category: string; kind: string; priority: "urgent" | "high" | "medium" | "low"; confidence: string; title: Bi; what: Bi; why: Bi; do: Bi; when: Bi; ignore: Bi; benefit: Bi;
  evidence: Ev[]; missing: string[]; valid_until: string | null; method: Bi | null; link: { to: string; label: Bi } | null; snoozed_until?: string }
interface Sit { status: string; label: Bi; note: Bi; confidence: string; evidence_type: string | null }
interface TlItem { when: string; kind: string; text: Bi; source: string; evidence_type: string }
interface Irr { status: string; needed: string; headline: Bi; volume_text?: Bi; conflict_note?: Bi; confidence: string; missing: string[]; assumptions: Record<string, string | boolean>; consistent: boolean;
  deficit_mm?: number; rain_mm?: number; etc_mm?: number; litres?: number | null; m3?: number | null; window?: { date: string; offset: number; hot: boolean } | null; chain: { key: string; value: number; unit: string }[]; moisture: { value: number | null; source: string | null } }
interface Data {
  generated_at: string; farm: { id: string; name: string; crop_type: string; stage: string; days_after_planting: number; area_ha: number };
  situation: { crop: Sit; weather: Sit; water: Sit; overall: Sit }; actions: Action[]; snoozed: Action[]; completed: Action[]; dismissed: { key: string; title: Bi }[]; risks: Action[]; conflicts: { reason: Bi }[];
  irrigation: Irr; timeline: { ranges: Record<string, TlItem[]>; notes: Record<string, Bi | null> };
  weather: { status: string; current?: Record<string, number | null>; hourly?: { time: string; temp_c: number | null; rain_prob: number | null; rain_mm: number | null }[];
    daily?: { date: string; tmax_c: number | null; tmin_c: number | null; rain_mm: number | null; rain_prob: number | null; wind_kmh: number | null }[]; fetched_at?: string };
  crop_health: { status: string; observed_at?: string; age_days?: number; synthetic?: boolean; stale?: boolean; quality?: number | null; cloud?: number | null; indices?: Record<string, number | null>; expected_ndvi?: number | null;
    pct_stress?: number | null; where?: { part: string; scattered: boolean } | null; change_vs_previous?: number | null; history: { date: string; ndvi: number | null; expected: number | null }[]; next_inspection?: string; observations_used?: number };
  soil: { has_any: boolean; sources: { type: string; label: string }[]; missing: string[]; limits: string[] };
  yield: { records: number; avg_yield_kg_ha: number | null; timeline: { date: string; yield_kg_ha: number; crop: string }[]; model: { status: string } };
  activity: { at: string; kind: string; title: Bi; evidence_type?: string; synthetic?: boolean; resolved?: boolean }[]; tracking: Record<string, number>;
}
const MISSING: Record<string, Bi> = { soil_moisture: { en: "soil moisture reading", kn: "ಮಣ್ಣಿನ ತೇವಾಂಶ ಅಳತೆ" }, forecast: { en: "weather forecast", kn: "ಹವಾಮಾನ ಮುನ್ಸೂಚನೆ" }, satellite_image: { en: "clear satellite image", kn: "ಸ್ಪಷ್ಟ ಉಪಗ್ರಹ ಚಿತ್ರ" }, soil_test: { en: "soil test", kn: "ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ" },
  soil_ph: { en: "soil pH", kn: "ಮಣ್ಣಿನ pH" }, organic_carbon_pct: { en: "organic carbon", kn: "ಸಾವಯವ ಕಾರ್ಬನ್" }, nitrogen_kg_ha: { en: "nitrogen", kn: "ಸಾರಜನಕ" }, phosphorus_kg_ha: { en: "phosphorus", kn: "ರಂಜಕ" }, potassium_kg_ha: { en: "potassium", kn: "ಪೊಟ್ಯಾಸಿಯಮ್" }, sand_pct: { en: "sand share", kn: "ಮರಳಿನ ಪ್ರಮಾಣ" }, silt_pct: { en: "silt share", kn: "ಹೂಳಿನ ಪ್ರಮಾಣ" }, clay_pct: { en: "clay share", kn: "ಜೇಡಿಮಣ್ಣಿನ ಪ್ರಮಾಣ" } };
const ICON: Record<string, string> = { satellite: "🛰", alert: "🔔", action: "✔", photo: "📷", soil: "◍", harvest: "▥", agent: "⚙", weather: "⛅", irrigation: "💧", crop: "🌿", stage: "🌱" };
const STAGE: Record<string, Bi> = { prePlant: { en: "before planting", kn: "ನಾಟಿಗೆ ಮುನ್ನ" }, establishment: { en: "establishment", kn: "ಆರಂಭಿಕ ಹಂತ" }, vegetative: { en: "vegetative growth", kn: "ಬೆಳವಣಿಗೆ ಹಂತ" }, reproductive: { en: "flowering and grain filling", kn: "ಹೂ ಮತ್ತು ಕಾಳು ಕಟ್ಟುವ ಹಂತ" }, ripening: { en: "ripening", kn: "ಪಕ್ವತೆಯ ಹಂತ" } };
const SEV_ICON: Record<string, string> = { healthy: "✔", attention: "!", high_risk: "⚠", insufficient: "?" };

function Sec({ id, title, children, actions }: { id?: string; title: string; children: React.ReactNode; actions?: React.ReactNode }) {
  return <section className="card fi-sec" id={id}><header className="card-head"><h3>{title}</h3>{actions}</header><ErrorBoundary compact label={title}>{children}</ErrorBoundary></section>;
}

export function Dashboard({ farm }: { farm: FarmSummary }) {
  const { f, L } = useF();
  const d = useLoad<Data>(`/farm-intel/farms/${farm.id}`, { refreshMs: 300000, validate: (x) => !!x && typeof x === "object" && "situation" in (x as object) });
  if (d.loading) return <Spinner />;
  if (d.error) return <div className="note error" role="alert">{d.error} <button className="btn ghost sm" onClick={d.reload}>{f("retry")}</button></div>;
  const x = d.data; if (!x) return null;
  return (
    <>
      <Situation x={x} reload={d.reload} />
      <Priority x={x} farmId={farm.id} reload={d.reload} />
      <div className="fi-two">
        <Timeline x={x} />
        <Irrigation x={x} />
      </div>
      <Risks x={x} farmId={farm.id} />
      <div className="fi-two">
        <CropHealth x={x} />
        <Weather x={x} />
      </div>
      <div className="fi-two">
        <Soil x={x} />
        <Yield x={x} />
      </div>
      <Chat farmId={farm.id} />
      <Activity x={x} />
      <p className="pf-note">{f("rules")}</p>
      <span className="visually-hidden" aria-hidden="true">{L}</span>
    </>
  );
}

// ------------------------------------------------------------------ A
function Situation({ x, reload }: { x: Data; reload: () => void }) {
  const { f, b, L } = useF();
  const tiles: [FKey, Sit][] = [["tCrop", x.situation.crop], ["tWeather", x.situation.weather], ["tWater", x.situation.water], ["tOverall", x.situation.overall]];
  return (
    <Sec title={f("secA")} id="fi-situation" actions={<button className="btn ghost sm" onClick={reload}>↻ {f("refresh")}</button>}>
      <div className="fi-farm"><b>{x.farm.name}</b><span>{f("crop")}: {x.farm.crop_type}</span><span>{f("stage")}: {b(STAGE[x.farm.stage])}</span><span className="muted">{f("updated")} {fmtDateTime(x.generated_at, L)}</span>
        <Link className="btn sm" style={{ marginLeft: "auto" }} to={`/app/assistant?voice=1&farm=${x.farm.id}`}>🎙 {L === "kn" ? "AgriAgent ಜೊತೆ ಮಾತನಾಡಿ" : "Talk to AgriAgent"}</Link></div>
      <div className="fi-tiles">
        {tiles.map(([k, s]) => (
          <div key={k} className={`fi-tile st-${s.status} ${k === "tOverall" ? "overall" : ""}`}>
            <small>{f(k)}</small>
            <b><i aria-hidden="true">{SEV_ICON[s.status]}</i> {f(s.status as FKey)}</b>
            <p>{b(s.note)}</p>
          </div>))}
      </div>
    </Sec>
  );
}

// ------------------------------------------------------------------ B
function EvidenceChips({ a }: { a: Action }) {
  const { f, L } = useF();
  return <div className="fi-chips">{a.evidence.map((e, i) => <span key={i} className={`fi-chip ev-${e.type}`}>{f(EV_KEY[e.type] ?? "eUnknown")}: {e.source}{e.observed_at ? ` · ${fmtDate(e.observed_at, L)}` : ""}{e.synthetic ? ` · ${f("synthetic")}` : ""}</span>)}
    <span className={`fi-chip conf-${a.confidence}`}>{f("conf")}: {f(("conf" + a.confidence[0].toUpperCase() + a.confidence.slice(1)) as FKey)}</span></div>;
}

function ActionCard({ a, farmId, reload }: { a: Action; farmId: string; reload: () => void }) {
  const { f, b, L } = useF();
  const [open, setOpen] = useState(a.priority === "urgent"); const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const act = async (status: "completed" | "snoozed" | "dismissed") => {
    if (status === "dismissed" && !window.confirm(f("confirmDismiss"))) return;
    setBusy(true); setErr("");
    try { await api(`/farm-intel/farms/${farmId}/actions`, { json: { key: a.key, status } }); reload(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const row = (k: FKey, v: string) => <div className="fi-row"><dt>{f(k)}</dt><dd>{v}</dd></div>;
  return (
    <article className={`fi-action pr-${a.priority}`}>
      <header><span className={`fi-pr pr-${a.priority}`}>{f(a.priority)}</span><h4>{b(a.title)}</h4></header>
      <p className="fi-what">{b(a.what)}</p>
      <p className="fi-do"><b>{f("do")}</b> {b(a.do)} <em>({b(a.when)})</em></p>
      {open && <dl className="fi-detail">
        {row("why", b(a.why))}{row("ignore", b(a.ignore))}{row("benefit", b(a.benefit))}
        {a.valid_until && row("validUntil", fmtDateTime(a.valid_until, L))}
        {a.missing.length > 0 && row("missing", a.missing.map((m) => b(MISSING[m]) || m).join(", "))}
        {a.method && row("method", b(a.method))}
        <div className="fi-row"><dt>{f("evid")}</dt><dd><EvidenceChips a={a} /></dd></div>
      </dl>}
      {!open && <EvidenceChips a={a} />}
      <div className="fi-btns">
        <button className="btn primary sm" disabled={busy} onClick={() => act("completed")}>✔ {f("done")}</button>
        <button className="btn ghost sm" disabled={busy} onClick={() => act("snoozed")}>⏰ {f("later")}</button>
        <button className="btn ghost sm" disabled={busy} onClick={() => act("dismissed")}>✕ {f("dismiss")}</button>
        <button className="btn ghost sm" onClick={() => setOpen(!open)} aria-expanded={open}>{open ? f("hide") : f("details")}</button>
        {a.link && <Link className="btn ghost sm" to={a.link.to}>{b(a.link.label)} →</Link>}
      </div>
      {err && <div className="note error" role="alert">{err}</div>}
    </article>
  );
}

function Priority({ x, farmId, reload }: { x: Data; farmId: string; reload: () => void }) {
  const { f, b } = useF();
  const reopen = async (key: string) => { await api(`/farm-intel/farms/${farmId}/actions`, { json: { key, status: "pending" } }).catch(() => {}); reload(); };
  const limited = x.situation.overall.status === "insufficient";
  const hist = (title: FKey, items: { key: string; title: Bi }[]) => items.length > 0 && (
    <details className="fi-hist"><summary>{f(title)} ({items.length})</summary>
      <ul>{items.map((i) => <li key={i.key}>{b(i.title)} <button className="btn ghost sm" onClick={() => reopen(i.key)}>{f("reopen")}</button></li>)}</ul></details>);
  return (
    <Sec title={f("secB")} id="fi-priority">
      {x.actions.length === 0 ? <div className={`note ${limited ? "warn" : "info"}`}>{limited ? f("nothingLimited") : f("nothing")}</div>
        : <div className="fi-actions">{x.actions.map((a) => <ActionCard key={a.key} a={a} farmId={farmId} reload={reload} />)}</div>}
      {x.conflicts.map((c, i) => <div key={i} className="note info small">⚖ {f("conflict")}: {b(c.reason)}</div>)}
      <p className="pf-note">{f("doneNote")}</p>
      {hist("completed", x.completed)}{hist("snoozed", x.snoozed)}{hist("dismissed", x.dismissed)}
    </Sec>
  );
}

// ------------------------------------------------------------------ C
function Timeline({ x }: { x: Data }) {
  const { f, b, L } = useF();
  const tabs: [string, FKey][] = [["hours", "rHours"], ["24h", "r24h"], ["3d", "r3d"], ["7d", "r7d"], ["14d", "r14d"]];
  const [t, setT] = useState("24h");
  const items = x.timeline.ranges[t] ?? []; const note = x.timeline.notes[t];
  const src = (s: string) => f(s === "forecast" ? "srcForecast" : s === "planned" ? "srcPlanned" : "srcFarm");
  return (
    <Sec title={f("secC")} id="fi-next">
      <div className="fi-tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={t === k} className={t === k ? "on" : ""} onClick={() => setT(k)}>{f(l)}</button>)}</div>
      {note && <p className="pf-note">{b(note)}</p>}
      {items.length === 0 ? <p className="muted">{f("nothingRange")}</p> :
        <ul className="fi-tl">{items.map((i, k) => <li key={k}><span className="fi-ic">{ICON[i.kind] ?? "•"}</span><div><b>{i.when.length > 10 ? fmtDateTime(i.when, L) : fmtDate(i.when, L)}</b> {b(i.text)}<small className={`src-${i.source}`}>{src(i.source)}</small></div></li>)}</ul>}
    </Sec>
  );
}

// ------------------------------------------------------------------ D
function Irrigation({ x }: { x: Data }) {
  const { f, b, L } = useF(); const i = x.irrigation;
  const label: Record<string, FKey> = { et0: "lost", kc: "kc", etc: "etc", rain: "rain7", eff_rain: "effRain", net: "netNeed", efficiency: "effic", gross: "gross", area: "area", litres: "litresL" };
  const state = { no: "healthy", wait: "healthy", check_first: "attention", plan: "attention", soon: "high_risk", rainfed: "attention", unknown: "insufficient" }[i.needed] ?? "insufficient";
  return (
    <Sec title={f("secD")} id="fi-irrigation">
      <div className={`fi-irr st-${state}`}><b>{b(i.headline)}</b></div>
      {i.status === "ok" && <>
        <div className="fi-nums">
          <div><small>{f("need")}</small><b>{i.deficit_mm?.toFixed(0)} <i>{f("mm")}</i></b></div>
          <div><small>{f("rain7")}</small><b>{i.rain_mm?.toFixed(0)} <i>{f("mm")}</i></b></div>
          <div><small>{f("cropUse")}</small><b>{i.etc_mm?.toFixed(0)} <i>{f("mm")}</i></b></div>
          {i.litres ? <div><small>{f("volume")}</small><b>{i.litres.toLocaleString(L === "kn" ? "kn-IN" : "en-IN")} <i>{f("litres")}</i></b><em>{i.m3} m³ · {f("perWeek")}</em></div> : null}
        </div>
        {i.volume_text && i.consistent && <p className="small">{b(i.volume_text)}</p>}
        {!i.consistent && <div className="note error">{f("notConsistent")}</div>}
        {i.window && ["check_first", "plan", "soon"].includes(i.needed) && <p className="small">💧 {i.window.offset === 0 ? "" : fmtDate(i.window.date, L) + " — "}{L === "kn" ? "ಸೂಚಿತ ಒಣ ದಿನ; ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ಒಣಗಿದೆ ಎಂದಾದರೆ ಮಾತ್ರ." : "suggested dry day, only if a soil check shows the soil is dry."}</p>}
        <p className="small muted">{f("moistureKnown")}: {i.moisture.value == null ? f("notKnown") : `${i.moisture.value}% (${i.moisture.source === "sensor" ? f("sensor") : f("entered")})`} · {f("conf")}: {i.confidence}</p>
        {i.missing.includes("soil_moisture") && <Link className="btn ghost sm" to="/app/advisor">{f("addMoisture")} →</Link>}
        <details className="fi-how"><summary>{f("howCalc")}</summary>
          <dl>{i.chain.map((c) => <div key={c.key} className="fi-row"><dt>{f(label[c.key])}</dt><dd>{c.key === "litres" ? c.value.toLocaleString("en-IN") : c.value} {c.unit}</dd></div>)}</dl>
          <p className="small"><b>{f("assume")}:</b> {String(i.assumptions.kc)}. {String(i.assumptions.effective_rain)}. {String(i.assumptions.efficiency)}.</p></details>
      </>}
    </Sec>
  );
}

// ------------------------------------------------------------------ Risks
function Risks({ x, farmId }: { x: Data; farmId: string }) {
  const { f, b } = useF();
  const al = useLoad<{ id: string; title: Bi; message: Bi; severity: number; created_at: string; acknowledged_at: string | null }[]>(`/alerts?farm_id=${farmId}&state=active&limit=5`, { validate: Array.isArray });
  const ack = async (id: string) => { await api(`/alerts/${id}/acknowledge`, { method: "PATCH" }).catch(() => {}); al.reload(); };
  return (
    <Sec title={f("secR")} id="fi-risk" actions={<Link className="btn ghost sm" to="/app/alerts">{f("alertsAll")} →</Link>}>
      {x.risks.length === 0 ? <p className="muted">{f("nothing")}</p> : <ul className="fi-risks">{x.risks.map((r) => <li key={r.key}><span className={`fi-pr pr-${r.priority}`}>{f(r.priority)}</span> {b(r.title)} <small className="muted">— {b(r.what)}</small></li>)}</ul>}
      <h4 className="fi-h4">{f("alerts")}</h4>
      {(al.data ?? []).length === 0 ? <p className="muted">{f("noAlerts")}</p> : <ul className="fi-risks">{al.data!.map((a) => <li key={a.id}><b>{b(a.title)}</b> <small className="muted">{b(a.message)}</small>{!a.acknowledged_at && <button className="btn ghost sm" onClick={() => ack(a.id)}>{f("ack")}</button>}</li>)}</ul>}
    </Sec>
  );
}

// ------------------------------------------------------------------ E
function Spark({ pts }: { pts: { ndvi: number | null; expected: number | null }[] }) {
  const v = pts.filter((p) => p.ndvi != null); if (v.length < 2) return null;
  const w = 320, h = 90, X = (i: number) => 8 + (i * (w - 16)) / (pts.length - 1), Y = (n: number) => h - 8 - n * (h - 16);
  const line = (k: "ndvi" | "expected") => pts.map((p, i) => (p[k] == null ? null : `${X(i).toFixed(1)},${Y(p[k] as number).toFixed(1)}`)).filter(Boolean).join(" ");
  return <svg className="fi-spark" viewBox={`0 0 ${w} ${h}`} role="img" aria-label="NDVI history"><polyline points={line("expected")} className="exp" /><polyline points={line("ndvi")} className="val" />{pts.map((p, i) => p.ndvi != null && <circle key={i} cx={X(i)} cy={Y(p.ndvi)} r="3" />)}</svg>;
}
function CropHealth({ x }: { x: Data }) {
  const { f, L } = useF(); const c = x.crop_health;
  if (c.status !== "ok") return <Sec title={f("secE")} id="fi-crop"><div className="note warn">{f("noSat")}</div></Sec>;
  const ix = c.indices ?? {}; const n = (v?: number | null) => (v == null ? "–" : v.toFixed(2));
  return (
    <Sec title={f("secE")} id="fi-crop">
      <p className="small">{f("latestSat")}: <b>{fmtDate(c.observed_at, L)}</b> ({c.age_days} d){c.synthetic && <span className="fi-chip ev-unknown"> {f("synthetic")}</span>}</p>
      {c.stale && <div className="note warn">{f("stale")}</div>}
      <div className="fi-nums">
        <div><small>{f("greenness")}</small><b>{n(ix.ndvi_mean)}</b><em>{f("expected")}: {n(c.expected_ndvi)}</em></div>
        <div><small>{f("nir")}</small><b>{n(ix.ndre_mean)}</b></div><div><small>{f("moist")}</small><b>{n(ix.ndmi_mean)}</b></div><div><small>{f("evi")}</small><b>{n(ix.evi_mean)}</b></div>
      </div>
      <Spark pts={c.history} />
      <dl className="fi-kv">
        <div><dt>{f("change")}</dt><dd>{c.change_vs_previous == null ? "–" : (c.change_vs_previous > 0 ? "+" : "") + c.change_vs_previous.toFixed(2)}</dd></div>
        {c.pct_stress ? <div><dt>{f("weakPart")}</dt><dd>{c.pct_stress.toFixed(0)}%{c.where && !c.where.scattered ? ` · ${c.where.part}` : ""}</dd></div> : null}
        <div><dt>{f("quality")}</dt><dd>{c.quality == null ? "–" : Math.round(c.quality * 100) + "%"} · {f("cloud")}: {c.cloud == null ? "–" : Math.round(c.cloud * 100) + "%"}</dd></div>
        <div><dt>{f("nextCheck")}</dt><dd>{fmtDate(c.next_inspection, L)}</dd></div>
      </dl>
      <p className="pf-note">{f("satNote")}</p>
    </Sec>
  );
}

// ------------------------------------------------------------------ F
function Weather({ x }: { x: Data }) {
  const { f, L } = useF(); const w = x.weather;
  if (w.status !== "ok") return <Sec title={f("secF")} id="fi-weather"><div className="note warn">{f("noWx")}</div></Sec>;
  const c = w.current ?? {}; const day = (s: string) => new Date(s).toLocaleDateString(L === "kn" ? "kn-IN" : "en-IN", { weekday: "short", day: "numeric" });
  return (
    <Sec title={f("secF")} id="fi-weather">
      <div className="fi-nums">
        <div><small>{f("now")} · {f("temp")}</small><b>{c.temp_c != null ? Math.round(c.temp_c) : "–"}°C</b></div>
        <div><small>{f("humidity")}</small><b>{c.humidity != null ? Math.round(c.humidity) : "–"}%</b></div>
        <div><small>{f("wind")}</small><b>{c.wind_kmh != null ? Math.round(c.wind_kmh) : "–"} km/h</b></div>
      </div>
      <h4 className="fi-h4">{f("hourly")}</h4>
      <div className="fi-hours">{(w.hourly ?? []).slice(0, 12).map((h) => <div key={h.time}><small>{h.time.slice(11, 16)}</small><b>{h.temp_c != null ? Math.round(h.temp_c) : "–"}°</b><em>{h.rain_prob != null ? Math.round(h.rain_prob) : "–"}%</em></div>)}</div>
      <h4 className="fi-h4">{f("sevenDay")}</h4>
      <div className="fi-days">{(w.daily ?? []).map((d) => <div key={d.date}><b>{day(d.date)}</b><span>{d.tmax_c != null ? Math.round(d.tmax_c) : "–"}° / {d.tmin_c != null ? Math.round(d.tmin_c) : "–"}°</span><span>💧 {(d.rain_mm ?? 0).toFixed(0)} mm · {d.rain_prob != null ? Math.round(d.rain_prob) : "–"}% </span><span>🌬 {d.wind_kmh != null ? Math.round(d.wind_kmh) : "–"} km/h</span></div>)}</div>
      <p className="pf-note">{f("fcOnly")}</p>
    </Sec>
  );
}

// ------------------------------------------------------------------ G, H
function Soil({ x }: { x: Data }) {
  const { f, b, L } = useF(); const s = x.soil;
  return (
    <Sec title={f("secG")} id="fi-soil" actions={<Link className="btn ghost sm" to="/app/soil">{f("openSoil")} →</Link>}>
      <h4 className="fi-h4">{f("soilSrc")}</h4>
      {s.sources.length === 0 ? <p className="muted">{f("soilNone")}</p> : <div className="fi-chips">{s.sources.map((r, i) => <span key={i} className={`fi-chip ev-${r.type}`}>{f(EV_KEY[r.type] ?? "eUnknown")}: {r.label}</span>)}</div>}
      {s.missing.length > 0 && <p className="small"><b>{f("soilMissing")}:</b> {s.missing.map((m) => b(MISSING[m]) || m).join(", ")}</p>}
      <p className="small">{f("soilNext")}</p>
      <h4 className="fi-h4">{f("soilLimits")}</h4>
      <ul className="small">{s.limits.map((l) => <li key={l}>{L === "kn" ? KN_LIMIT[l] ?? l : l}</li>)}</ul>
    </Sec>
  );
}
const KN_LIMIT: Record<string, string> = { "A photo cannot measure pH, nutrients or moisture.": "ಫೋಟೋದಿಂದ pH, ಪೋಷಕಾಂಶ ಅಥವಾ ತೇವಾಂಶ ಅಳೆಯಲಾಗದು.", "Modelled values are for a 250 m cell and can differ from your field.": "ಮಾದರಿ ಮೌಲ್ಯಗಳು 250 ಮೀ ಕೋಶಕ್ಕೆ; ನಿಮ್ಮ ಹೊಲಕ್ಕಿಂತ ಭಿನ್ನವಾಗಿರಬಹುದು.", "No fertiliser amount is suggested without a measured soil test.": "ಅಳತೆ ಮಾಡಿದ ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ಇಲ್ಲದೆ ಗೊಬ್ಬರದ ಪ್ರಮಾಣ ಸೂಚಿಸುವುದಿಲ್ಲ." };

function Yield({ x }: { x: Data }) {
  const { f, L } = useF(); const y = x.yield;
  return (
    <Sec title={f("secH")} id="fi-yield" actions={<Link className="btn ghost sm" to="/app/yield">{f("openYield")} →</Link>}>
      {y.records === 0 ? <p className="muted">{f("yNone")}</p> : <>
        <div className="fi-nums"><div><small>{f("yRecords")}</small><b>{y.records}</b></div><div><small>{f("yAvg")}</small><b>{y.avg_yield_kg_ha != null ? Math.round(y.avg_yield_kg_ha).toLocaleString("en-IN") : "–"} <i>{f("kgha")}</i></b></div></div>
        <ul className="small">{y.timeline.slice(-5).map((t, i) => <li key={i}>{fmtDate(t.date, L)} · {t.crop} · {Math.round(t.yield_kg_ha)} {f("kgha")}</li>)}</ul></>}
      <p className="pf-note">{f("yNoModel")}</p>
    </Sec>
  );
}

// ------------------------------------------------------------------ Chat, I
function Chat({ farmId }: { farmId: string }) {
  const { f, L } = useF();
  const [msgs, setMsgs] = useState<{ me: boolean; t: string; ask?: string[] }[]>([]); const [q, setQ] = useState(""); const [busy, setBusy] = useState(false); const end = useRef<HTMLDivElement>(null);
  useEffect(() => { setMsgs([]); }, [farmId]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [msgs]);
  const ask = async (text: string) => {
    if (text.trim().length < 2 || busy) return; setBusy(true); setQ(""); setMsgs((m) => [...m, { me: true, t: text }]);
    try { const r = await api<{ answer: string; ask: string[] }>("/assistant/ask", { json: { question: text, farm_id: farmId, lang: L } }); setMsgs((m) => [...m, { me: false, t: r.answer, ask: r.ask }]); }
    catch (e) { setMsgs((m) => [...m, { me: false, t: (e as Error).message }]); } finally { setBusy(false); }
  };
  const qs: FKey[] = ["q1", "q2", "q3", "q4", "q5"];
  return (
    <Sec title={"🤖 " + f("secChat")} id="fi-chat">
      <p className="pf-note">{f("chatNote")}</p>
      <div className="fi-chat" aria-live="polite">
        {msgs.map((m, i) => <div key={i} className={`fi-msg ${m.me ? "me" : "bot"}`}><p>{m.t}</p>{m.ask && m.ask.length > 0 && <ul className="small">{m.ask.map((a) => <li key={a}>{a}</li>)}</ul>}</div>)}
        {busy && <div className="fi-msg bot"><p>…</p></div>}<div ref={end} />
      </div>
      <div className="fi-sugg">{qs.map((k) => <button key={k} className="btn ghost sm" onClick={() => ask(f(k))}>{f(k)}</button>)}</div>
      <form className="fi-ask" onSubmit={(e) => { e.preventDefault(); ask(q); }}><input value={q} maxLength={500} onChange={(e) => setQ(e.target.value)} placeholder={f("ph")} aria-label={f("ph")} /><button className="btn primary" disabled={busy || q.trim().length < 2}>{f("send")}</button></form>
    </Sec>
  );
}

function Activity({ x }: { x: Data }) {
  const { f, b, L } = useF();
  return (
    <Sec title={f("secI")} id="fi-activity">
      {x.activity.length === 0 ? <p className="muted">{f("actNone")}</p> :
        <ul className="fi-tl">{x.activity.map((a, i) => <li key={i}><span className="fi-ic">{ICON[a.kind] ?? "•"}</span><div><b>{fmtDateTime(a.at, L)}</b> {b(a.title)}{a.resolved ? ` (${f("resolved")})` : ""}{a.synthetic && <small className="src-planned">{f("synthetic")}</small>}{a.evidence_type && <small>{f(EV_KEY[a.evidence_type] ?? "eUnknown")}</small>}</div></li>)}</ul>}
    </Sec>
  );
}
