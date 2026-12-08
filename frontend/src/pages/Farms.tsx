import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useT } from "../i18n";
import { CROPS, IRRIGATION, type FarmDetail, type FarmSummary } from "../types";
import { Card, ErrorNote, Field, HealthBadge, Spinner, StateBadge, fmtDate } from "../components/common";
import MapDraw from "../components/MapDraw";
import { fromGeoJSON, validateBoundary, type Pt } from "../geo/geometry";
import { buildFarmBody } from "../geo/farmBody";

const HC = { healthy: "#22C55E", moderate: "#FBBF24", stress: "#F87171" } as const;
const centre = (b: GeoJSON.Polygon) => { const r = b.coordinates[0]; return `${(r.reduce((s, p) => s + p[1], 0) / r.length).toFixed(3)}°N, ${(r.reduce((s, p) => s + p[0], 0) / r.length).toFixed(3)}°E`; };
/** The farm's real boundary drawn as a small outline (not imagery), tinted by its stored health status. */
function FarmThumb({ b, health, label }: { b: GeoJSON.Polygon; health: FarmSummary["health_status"]; label: string }) {
  const r = b.coordinates[0]; const xs = r.map((p) => p[0]), ys = r.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const k = 100 / Math.max(x1 - x0, y1 - y0, 1e-9), c = health ? HC[health] : "#7E93AD";
  const pts = r.map((p) => `${(10 + (p[0] - x0) * k * 0.8).toFixed(1)},${(10 + (y1 - p[1]) * k * 0.8).toFixed(1)}`).join(" ");
  return <svg className="fc-thumb" viewBox="0 0 100 100" role="img" aria-label={label}><polygon points={pts} fill={c} fillOpacity=".28" stroke={c} strokeWidth="2" strokeLinejoin="round" /></svg>;
}
/** Subtle hover depth: tilts toward the pointer. Disabled for reduced motion in CSS. */
const tilt = (e: React.PointerEvent<HTMLElement>) => { const el = e.currentTarget, r = el.getBoundingClientRect(); el.style.setProperty("--rx", `${(((e.clientY - r.top) / r.height) - 0.5) * -6}deg`); el.style.setProperty("--ry", `${(((e.clientX - r.left) / r.width) - 0.5) * 6}deg`); };
const untilt = (e: React.PointerEvent<HTMLElement>) => { e.currentTarget.style.setProperty("--rx", "0deg"); e.currentTarget.style.setProperty("--ry", "0deg"); };

export function FarmList() {
  const { t, lang } = useT();
  const [farms, setFarms] = useState<FarmSummary[] | null>(null);
  useEffect(() => { api<FarmSummary[]>("/farms").then(setFarms); }, []);
  if (!farms) return <Spinner />;
  return (
    <>
      <div className="row-between"><h1>{t("nav.farms")}</h1><Link className="btn primary" to="/app/farms/new">+ {t("farm.add")}</Link></div>
      {farms.length === 0 && <Card><p>{t("dash.no_farms")}</p></Card>}
      <div className="farm-grid">{farms.map((f) => (
        <Link key={f.id} to={`/app/farms/${f.id}`} className="card farm-card tilt" onPointerMove={tilt} onPointerLeave={untilt}>
          <FarmThumb b={f.boundary} health={f.health_status} label={t("fc.thumb_alt", { name: f.name })} />
          <div className="fc-body">
            <h3>{f.name}</h3>
            <p className="fc-id">ID {f.id.slice(0, 8)} · {centre(f.boundary)}</p>
            <p className="muted">{t(`crop.${f.crop_type}`)} · {f.area_ha.toFixed(1)} {t("common.ha")} · {t(`irr.${f.irrigation_type}`)}</p>
            <div className="rt"><HealthBadge status={f.health_status} /><StateBadge state={f.anomaly_state && f.anomaly_state !== "NONE" ? f.anomaly_state : null} />{f.current_ndvi != null && <span className="chip">NDVI {f.current_ndvi.toFixed(2)}</span>}</div>
            <p className="small muted">{t(`farm.status.${f.monitoring_status}`)} · {t("res.date")}: {f.last_observation_at ? fmtDate(f.last_observation_at, lang) : t("pf.none_yet")}</p>
          </div>
        </Link>))}</div>
    </>
  );
}

const today = () => new Date().toISOString().slice(0, 10);
const NUM = ["soil_ph", "organic_carbon_pct", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "sand_pct", "silt_pct", "clay_pct", "soil_moisture_pct"] as const;
const NUM_LABEL: Record<(typeof NUM)[number], string> = { soil_ph: "farm.ph", organic_carbon_pct: "farm.oc", nitrogen_kg_ha: "farm.n", phosphorus_kg_ha: "farm.p", potassium_kg_ha: "farm.k", sand_pct: "farm.sand", silt_pct: "farm.silt", clay_pct: "farm.clay", soil_moisture_pct: "farm.moisture" };

export function FarmEditor() {
  const { id } = useParams(); const nav = useNavigate(); const { t } = useT();
  const [sp] = useSearchParams();
  const start = ((): Pt | undefined => { const la = Number(sp.get("lat")), lo = Number(sp.get("lng")); return sp.get("lat") && sp.get("lng") && Math.abs(la) <= 90 && Math.abs(lo) <= 180 ? [la, lo] : undefined; })();
  const [step, setStep] = useState(1);
  const [pts, setPts] = useState<Pt[]>([]);
  // Thresholds are kept in state only so an existing farm keeps its stored values on save; farmers never see them.
  const [f, setF] = useState({ name: "", crop_type: "rice", planting_date: today(), expected_harvest_date: "", irrigation_type: "canal", healthy_threshold: 0.8, moderate_threshold: 0.55 });
  const [soil, setSoil] = useState<Record<string, string>>({});
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false); const [loading, setLoading] = useState(!!id);

  useEffect(() => {
    if (!id) return;
    api<FarmDetail>(`/farms/${id}`).then((d) => {
      setPts(fromGeoJSON(d.boundary));
      setF({ name: d.name, crop_type: d.crop_type, planting_date: d.planting_date, expected_harvest_date: d.expected_harvest_date ?? "", irrigation_type: d.irrigation_type, healthy_threshold: d.healthy_threshold, moderate_threshold: d.moderate_threshold });
      setSoil(Object.fromEntries(NUM.map((k) => [k, d[k] == null ? "" : String(d[k])])));
    }).finally(() => setLoading(false));
  }, [id]);

  function next() {
    setErr("");
    if (step === 1) { const v = validateBoundary(pts); if (!v.ok) { setErr(t(`boundary.${v.status}`)); return; } }
    if (step === 2) { if (!f.name.trim()) { setErr(t("wz.need_name")); return; } try { buildFarmBody(f, pts, soil); } catch (x) { setErr(t((x as Error).message)); return; } }
    setStep(step + 1);
  }
  async function submit(e: FormEvent) {
    e.preventDefault(); if (step < 3) { next(); return; }
    setErr("");
    let body: Record<string, unknown>;
    try { body = buildFarmBody(f, pts, soil); } catch (x) { setErr(t((x as Error).message)); return; }
    setBusy(true);
    try {
      const r = await api<{ id: string }>(id ? `/farms/${id}` : "/farms", { method: id ? "PUT" : "POST", json: body });
      // New farms: switch monitoring on so the existing satellite pipeline picks the farm up. A failure here is not fatal.
      if (!id) { try { await api(`/farms/${r.id}/activate`, { method: "POST" }); } catch { /* farm is saved; can be started from its page */ } }
      nav(`/app/farms/${r.id}`);
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  if (loading) return <Spinner />;
  const steps = ["wz.s1", "wz.s2", "wz.s3"];
  const area = validateBoundary(pts);
  return (
    <form onSubmit={submit} className="editor wz">
      <h1>{id ? t("wz.title_edit") : t("wz.title")}</h1>
      <ol className="wz-steps" aria-label={t("wz.progress", { n: step })}>
        {steps.map((k, i) => <li key={k} className={i + 1 === step ? "on" : i + 1 < step ? "done" : ""} aria-current={i + 1 === step ? "step" : undefined}><b>{i + 1 < step ? "✓" : i + 1}</b><span>{t(k)}</span></li>)}
      </ol>

      {step === 1 && <Card title={t("wz.s1")}>
        <p className="muted wz-hint">{t("wz.s1_hint")}</p>
        <MapDraw value={pts} onChange={setPts} farmId={id} startCenter={start} />
      </Card>}

      {step === 2 && <Card title={t("wz.s2")}>
        <div className="form-grid wz-grid">
          <Field label={t("farm.name")}><input required value={f.name} placeholder={t("wz.name_ph")} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label={t("wz.crop_q")}><select value={f.crop_type} onChange={(e) => setF({ ...f, crop_type: e.target.value })}>{CROPS.map((c) => <option key={c} value={c}>{t(`crop.${c}`)}</option>)}</select></Field>
          <Field label={t("wz.plant_q")} hint={t("wz.plant_hint")}><input type="date" required min="2000-01-01" max="2100-12-31" value={f.planting_date} onChange={(e) => setF({ ...f, planting_date: e.target.value })} /></Field>
          <Field label={t("wz.water_q")}><select value={f.irrigation_type} onChange={(e) => setF({ ...f, irrigation_type: e.target.value })}>{IRRIGATION.map((c) => <option key={c} value={c}>{t(`irr.${c}`)}</option>)}</select></Field>
        </div>
        <details className="wz-more">
          <summary>{t("wz.more")}</summary>
          <div className="form-grid wz-grid">
            <Field label={`${t("farm.harvest")} (${t("common.optional")})`} hint={t("wz.harvest_hint")}><input type="date" min="2000-01-01" max="2100-12-31" value={f.expected_harvest_date} onChange={(e) => setF({ ...f, expected_harvest_date: e.target.value })} /></Field>
          </div>
        </details>
        <details className="wz-more">
          <summary>{t("wz.soil_sum")}</summary>
          <p className="muted wz-hint">{t("wz.soil_note")}</p>
          <div className="form-grid">{NUM.map((k) => <Field key={k} label={t(NUM_LABEL[k])}><input type="number" step="any" value={soil[k] ?? ""} onChange={(e) => setSoil({ ...soil, [k]: e.target.value })} /></Field>)}</div>
        </details>
      </Card>}

      {step === 3 && <Card title={t("wz.s3")}>
        <dl className="wz-review">
          <div><dt>{t("farm.name")}</dt><dd>{f.name}</dd></div>
          <div><dt>{t("farm.boundary")}</dt><dd>{t("wz.selected")}{area.ok ? ` · ${area.areaHa.toFixed(2)} ${t("common.ha")}` : ""}</dd></div>
          <div><dt>{t("farm.crop")}</dt><dd>{t(`crop.${f.crop_type}`)}</dd></div>
          <div><dt>{t("farm.planting")}</dt><dd>{f.planting_date}</dd></div>
          <div><dt>{t("farm.irrigation")}</dt><dd>{t(`irr.${f.irrigation_type}`)}</dd></div>
          <div><dt>{t("wz.soil_report")}</dt><dd>{NUM.some((k) => soil[k]) ? t("wz.soil_entered") : t("wz.not_required")}</dd></div>
        </dl>
        <div className="note info">{t("wz.auto_note")}</div>
      </Card>}

      <ErrorNote msg={err} />
      <div className="actions wz-actions">
        {step > 1 && <button type="button" className="btn ghost" onClick={() => { setErr(""); setStep(step - 1); }}>← {t("common.back")}</button>}
        {step < 3 ? <button key="next" type="button" className="btn primary" onClick={next}>{t("wz.next")} →</button>
                  : <button key="go" type="submit" className="btn primary" disabled={busy}>{id ? t("common.save") : t("pf.analyze")} {!id && "→"}</button>}
        <button type="button" className="btn ghost" onClick={() => nav(-1)}>{t("common.cancel")}</button>
      </div>
    </form>
  );
}
