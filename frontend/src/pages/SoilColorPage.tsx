import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, blobUrl } from "../api";
import { useLoad } from "../hooks";
import { useT } from "../i18n";
import type { FarmSummary } from "../types";
import { Card, ErrorNote, Spinner } from "../components/common";
import AiSoilAnalysis, { type Applied } from "../components/AiSoilAnalysis";

const API_KEY: Record<string, string> = { soil_ph: "ph", salinity_ec: "ec", organic_carbon: "organic_carbon", available_nitrogen: "nitrogen", available_phosphorus: "phosphorus", available_potassium: "potassium", soil_moisture: "moisture", sand_percentage: "sand", silt_percentage: "silt", clay_percentage: "clay", texture_class: "texture", drainage: "drainage" };
const SRC_ENGINE: Record<string, string> = { laboratory_report: "lab_tested", calibrated_sensor: "sensor_measured", sensor_measurement: "sensor_measured", validated_ml_prediction: "model_estimated", external_database: "verified_dataset", manual_entry: "user_entered" };

/* ---- types (mirror the API) ---- */
interface Warn { code: string; severity: string; text: string }
interface Sample {
  id: string; sample_date: string; has_image: boolean; image_width: number | null; image_height: number | null; storage_backend: string;
  detected_color: null | { category: string; label: { en: string; kn: string }; hex: string; rgb: number[]; hsv: { h: number; s: number; v: number }; lab: number[]; interpretation: string; reliable: boolean; munsell: { status: string; reason: string } };
  color_features: null | { clusters: { hex: string; fraction: number; category?: string }[]; mean_luminance: number; mean_saturation: number; sharpness: number };
  image_quality: null | { level: string; warnings: Warn[] }; analysis_version: string | null;
}
interface Prefill { property: string; value?: number; text?: string; source: string; origin: string }
interface Ctx {
  season_suggested: string; seasons: string[]; farm: null | { irrigation: string }; prefill: Prefill[];
  weather: null | { mean_temp_c: number; rain_last_30d_mm: number; days: number; source: string; note: string };
  units: Record<string, { canonical: string; allowed: string[] }>; textures: string[]; drainage: string[]; sources: string[]; rule_version: string; rule_review_status: string;
}
interface Factor { key: string; label: string; status: string; detail: string; source: string | null }
interface Crop {
  crop: string; name: { en: string; kn: string }; emoji: string; group: string; category: string; relative_score: number; evidence_coverage: number; evidence_label: string;
  factors: Factor[]; reasons: string[]; limitations: string[]; missing: string[]; next_action: string; requirements: Record<string, unknown>; rank: number;
}
interface Reco {
  id: string; created_at: string; season: string; farm_name: string | null; sample: Sample; context: Record<string, string | number | null>;
  measurements: { property: string; value: number | null; text: string | null; unit: string | null; original_value: number | null; original_unit: string | null; source: string }[];
  rule_version: { version: string; title: string; review_status: string };
  recommendation: { results: Crop[]; missing: { label: string; how: string }[]; completeness: { count: number; of: number; level: string; note: string }; guidance: { topic: string; text: string }[];
    color_use: { used: boolean; note: string }; score_note: string; disclaimers: string[] };
}
interface HistRow { id: string; created_at: string; season: string; farm_name: string | null; sample_date: string; color_category: string | null; has_image: boolean; top: { name: { en: string; kn: string }; emoji: string }[] }

const CATS = ["potentially_suitable", "suitable_with_management", "requires_testing", "not_recommended"];
const PROPS: { k: string; label: string; textual?: boolean; step?: string; hint: string }[] = [
  { k: "ph", label: "Soil pH", step: "0.1", hint: "0–14 scale, no unit. Most crops prefer roughly 6–7.5." },
  { k: "ec", label: "Salinity (EC)", step: "0.01", hint: "Electrical conductivity; dS/m is the same as mS/cm." },
  { k: "organic_carbon", label: "Organic carbon", step: "0.01", hint: "Percent of soil. Organic matter % × 0.58 = organic carbon %." },
  { k: "nitrogen", label: "Available nitrogen", step: "1", hint: "kg/ha (lab report). mg/kg or ppm is converted ×2.24." },
  { k: "phosphorus", label: "Available phosphorus", step: "0.1", hint: "kg/ha (lab report). mg/kg or ppm is converted ×2.24." },
  { k: "potassium", label: "Available potassium", step: "1", hint: "kg/ha (lab report). mg/kg or ppm is converted ×2.24." },
  { k: "moisture", label: "Soil moisture", step: "1", hint: "Percent at sampling time. Changes with the weather." },
  { k: "sand", label: "Sand", step: "1", hint: "% by weight, from a lab or texture test." },
  { k: "silt", label: "Silt", step: "1", hint: "% by weight." },
  { k: "clay", label: "Clay", step: "1", hint: "% by weight. Sand + silt + clay should be about 100." },
  { k: "texture", label: "Texture class", textual: true, hint: "Used only when sand/silt/clay are not given." },
  { k: "drainage", label: "Drainage", textual: true, hint: "How fast water leaves after heavy rain." },
];
const MAX = 8 * 1024 * 1024;
const today = () => new Date().toISOString().slice(0, 10);
const nice = (s: string) => s.replace(/_/g, " ");

export default function SoilColorPage() {
  const { t, lang, pick } = useT();
  const farms = useLoad<FarmSummary[]>("/farms");
  const [farmId, setFarmId] = useState("");
  const ctx = useLoad<Ctx>(`/soil-color/context${farmId ? `?farm_id=${farmId}` : ""}`);
  const hist = useLoad<HistRow[]>("/crop-recommendations/history");
  const [sample, setSample] = useState<Sample | null>(null);
  const [aiSample, setAiSample] = useState("");
  const [reco, setReco] = useState<Reco | null>(null);
  const [err, setErr] = useState(""); const [busy, setBusy] = useState("");
  const result = useRef<HTMLDivElement>(null);

  /* ---- photo ---- */
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState("");
  const [date, setDate] = useState(today());
  const [label, setLabel] = useState(""); const [notes, setNotes] = useState("");
  const [crop, setCrop] = useState<null | { x: number; y: number; w: number; h: number }>(null);
  const [photoErr, setPhotoErr] = useState("");
  const drag = useRef<{ x: number; y: number } | null>(null);
  const imgBox = useRef<HTMLDivElement>(null);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  const pick1 = (f: File | undefined) => {
    setPhotoErr(""); setCrop(null);
    if (!f) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(f.type)) return setPhotoErr(t("sc.err_type"));
    if (f.size > MAX) return setPhotoErr(t("sc.err_size"));
    if (f.size < 2000) return setPhotoErr(t("sc.err_tiny"));
    setFile(f); setPreview(URL.createObjectURL(f)); setSample(null);
  };
  const rel = (e: React.PointerEvent) => { const b = imgBox.current!.getBoundingClientRect(); return { x: Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)), y: Math.min(1, Math.max(0, (e.clientY - b.top) / b.height)) }; };
  const down = (e: React.PointerEvent) => { (e.target as HTMLElement).setPointerCapture?.(e.pointerId); drag.current = rel(e); setCrop(null); };
  const move = (e: React.PointerEvent) => { if (!drag.current) return; const p = rel(e), s = drag.current; setCrop({ x: Math.min(s.x, p.x), y: Math.min(s.y, p.y), w: Math.abs(p.x - s.x), h: Math.abs(p.y - s.y) }); };
  const up = () => { drag.current = null; setCrop((c) => (c && (c.w < 0.08 || c.h < 0.08) ? null : c)); };

  const analyse = async () => {
    if (!file) return setPhotoErr(t("sc.err_nofile"));
    setErr(""); setBusy("photo");
    try {
      const fd = new FormData();
      fd.append("file", file); fd.append("sample_date", date);
      if (farmId) fd.append("farm_id", farmId);
      if (label) fd.append("label", label); if (notes) fd.append("notes", notes);
      if (crop) { fd.append("crop_x", String(crop.x)); fd.append("crop_y", String(crop.y)); fd.append("crop_w", String(crop.w)); fd.append("crop_h", String(crop.h)); }
      setSample(await api<Sample>("/soil-color/analyze", { method: "POST", body: fd })); setReco(null);
    } catch (e) { setErr(e instanceof ApiError ? e.message : String(e)); }
    setBusy("");
  };
  const reset = () => { setFile(null); setPreview(""); setSample(null); setCrop(null); setPhotoErr(""); };

  /* ---- measurements ---- */
  const [vals, setVals] = useState<Record<string, { v: string; unit: string; src: string }>>({});
  const [season, setSeason] = useState(""); const [irr, setIrr] = useState(""); const [rain, setRain] = useState(""); const [temp, setTemp] = useState("");
  const [useWx, setUseWx] = useState(true);
  const filledFor = useRef("");
  useEffect(() => {  // prefill only from values the platform already holds, each with its own source
    if (!ctx.data || filledFor.current === farmId + ctx.data.rule_version) return;
    filledFor.current = farmId + ctx.data.rule_version;
    const next: typeof vals = {};
    for (const p of ctx.data.prefill) next[p.property] = { v: p.text ?? String(p.value), unit: ctx.data.units[p.property]?.canonical ?? "", src: p.source };
    setVals(next); setSeason(ctx.data.season_suggested); setIrr(ctx.data.farm?.irrigation ?? "");
  }, [ctx.data, farmId]);
  const setV = (k: string, patch: Partial<{ v: string; unit: string; src: string }>) =>
    setVals((o) => { const base = { v: "", unit: ctx.data?.units[k]?.canonical ?? "", src: "user_entered" }; return { ...o, [k]: { ...base, ...o[k], ...patch } }; });

  const submit = async () => {
    setErr(""); setBusy("reco");
    try {
      const measurements = PROPS.flatMap((p) => {
        const m = vals[p.k]; if (!m) return [];
        if (m.src === "unknown" || m.v === "") return m.src === "unknown" ? [{ property: p.k, source: "unknown" }] : [];
        return [{ property: p.k, source: m.src, unit: p.textual ? undefined : m.unit || undefined, ...(p.textual ? { text: m.v } : { value: Number(m.v) }) }];
      });
      const body = { sample_id: sample?.id ?? (aiSample || undefined), farm_id: farmId || undefined, sample_date: sample ? undefined : date, season: season || undefined, irrigation: irr || undefined,
        rainfall_mm: rain === "" ? undefined : Number(rain), rainfall_source: rain === "" ? undefined : "user_entered", mean_temp_c: temp === "" ? undefined : Number(temp), use_recent_weather: useWx, measurements };
      const r = await api<Reco>("/crop-recommendations", { method: "POST", json: body });
      setReco(r); hist.reload?.();
      setTimeout(() => result.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
    } catch (e) { setErr(e instanceof ApiError ? e.message : String(e)); }
    setBusy("");
  };
  const openHist = async (id: string) => { setBusy("open"); setErr(""); try { const r = await api<Reco>(`/crop-recommendations/${id}`); setReco(r); setSample(r.sample); setTimeout(() => result.current?.scrollIntoView({ behavior: "smooth" }), 50); } catch (e) { setErr(String(e instanceof ApiError ? e.message : e)); } setBusy(""); };
  const del = async (id: string, sampleId?: string) => {
    if (!window.confirm(t("sc.confirm_delete"))) return;
    try { await api(sampleId ? `/soil-color/samples/${sampleId}` : `/crop-recommendations/${id}`, { method: "DELETE" }); if (reco?.id === id) setReco(null); hist.reload?.(); } catch (e) { setErr(String(e instanceof ApiError ? e.message : e)); }
  };

  const catLabel = (c: string) => t(`sc.cat.${c}`);
  return (
    <div className="sc-page">
      <div className="sc-hero">
        <div><h1>{t("nav.soilcolor")}</h1><p>{t("sc.sub")}</p></div>
        <div className="sc-layers" aria-hidden="true"><i /><i /><i /><i /></div>
      </div>
      <div className="sc-warn" role="note"><b>{t("sc.warn_title")}</b> {t("sc.warn_text")}</div>
      <ErrorNote msg={err} />

      <AiSoilAnalysis farmId={farmId}
        current={Object.fromEntries(Object.entries(API_KEY).filter(([, k]) => vals[k] && vals[k].v !== "" && vals[k].src !== "unknown").map(([a, k]) => [a, { value: vals[k].v, unit: vals[k].unit, source: vals[k].src }]))}
        onApply={(list: Applied[]) => { for (const a of list) { const k = API_KEY[a.parameter]; setV(k, { v: a.value, unit: a.unit || (ctx.data?.units[k]?.canonical ?? ""), src: SRC_ENGINE[a.source] ?? "user_entered" }); } }}
        onSaved={(r) => { if (r.soil_sample_id) setAiSample(r.soil_sample_id); ctx.reload?.(); }} />

      {/* 1 — photo (colour-only crop tool) */}
      <Card title={`1. ${t("sc.step_photo")}`}>
        <ul className="sc-tips">{["tip1", "tip2", "tip3", "tip4"].map((k) => <li key={k}>{t(`sc.${k}`)}</li>)}</ul>
        <div className="sc-grid">
          <div>
            {!preview ? (
              <div className="sc-drop">
                <p>{t("sc.drop")}</p>
                <label className="btn primary">{t("sc.choose")}<input type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={(e) => pick1(e.target.files?.[0])} /></label>
                <label className="btn">{t("sc.camera")}<input type="file" accept="image/*" capture="environment" hidden onChange={(e) => pick1(e.target.files?.[0])} /></label>
                <small>{t("sc.formats")}</small>
              </div>
            ) : (
              <>
                <div className="sc-prev" ref={imgBox} onPointerDown={down} onPointerMove={move} onPointerUp={up} role="img" aria-label={t("sc.preview_alt")}>
                  <img src={preview} alt="" draggable={false} />
                  {crop && <div className="sc-crop" style={{ left: `${crop.x * 100}%`, top: `${crop.y * 100}%`, width: `${crop.w * 100}%`, height: `${crop.h * 100}%` }} />}
                </div>
                <small>{crop ? t("sc.crop_set") : t("sc.crop_hint")}</small>
                <div className="sc-row">
                  <button className="btn" onClick={() => setCrop(null)} disabled={!crop}>{t("sc.crop_clear")}</button>
                  <label className="btn">{t("sc.replace")}<input type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={(e) => pick1(e.target.files?.[0])} /></label>
                  <label className="btn">{t("sc.retake")}<input type="file" accept="image/*" capture="environment" hidden onChange={(e) => pick1(e.target.files?.[0])} /></label>
                  <button className="btn" onClick={reset}>{t("sc.remove")}</button>
                </div>
              </>
            )}
            <ErrorNote msg={photoErr} />
          </div>
          <div className="sc-form">
            <label>{t("sc.farm")}<select value={farmId} onChange={(e) => setFarmId(e.target.value)}><option value="">{t("sc.no_farm")}</option>{farms.data?.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
            <label>{t("sc.date")}<input type="date" value={date} max={today()} onChange={(e) => setDate(e.target.value)} /></label>
            <label>{t("sc.location")}<input value={label} maxLength={120} onChange={(e) => setLabel(e.target.value)} placeholder={t("sc.location_ph")} /></label>
            <label>{t("sc.notes")}<input value={notes} maxLength={500} onChange={(e) => setNotes(e.target.value)} /></label>
            <button className="btn primary" disabled={!file || busy === "photo"} onClick={analyse}>{busy === "photo" ? t("sc.analysing") : t("sc.analyse")}</button>
            <small>{t("sc.photo_optional")}</small>
          </div>
        </div>
      </Card>

      {/* 2 — colour result */}
      {sample?.detected_color && <ColourResult s={sample} lang={lang} t={t} pick={pick} />}

      {/* 3 — measurements */}
      <Card title={`2. ${t("sc.step_meas")}`}>
        <p className="sc-note">{t("sc.meas_intro")}</p>
        {ctx.loading && <Spinner />}
        {ctx.data && <>
          <div className="sc-meas">
            {PROPS.map((p) => {
              const m = vals[p.k] ?? { v: "", unit: ctx.data!.units[p.k]?.canonical ?? "", src: "user_entered" };
              const unk = m.src === "unknown";
              return (
                <div key={p.k} className={`sc-m ${unk ? "unk" : ""}`}>
                  <b>{p.label}</b>
                  <div className="sc-mrow">
                    {p.textual ? (
                      <select value={unk ? "" : m.v} disabled={unk} onChange={(e) => setV(p.k, { v: e.target.value, src: m.src === "unknown" ? "user_entered" : m.src })}>
                        <option value="">—</option>{(p.k === "texture" ? ctx.data!.textures : ctx.data!.drainage).map((x) => <option key={x} value={x}>{nice(x)}</option>)}
                      </select>
                    ) : (
                      <input type="number" inputMode="decimal" step={p.step} value={unk ? "" : m.v} disabled={unk} onChange={(e) => setV(p.k, { v: e.target.value, src: m.src === "unknown" ? "user_entered" : m.src })} placeholder={t("sc.unknown")} />
                    )}
                    {!p.textual && (ctx.data!.units[p.k]?.allowed.length ?? 0) > 1
                      ? <select value={m.unit} disabled={unk} onChange={(e) => setV(p.k, { unit: e.target.value })} aria-label="unit">{ctx.data!.units[p.k].allowed.map((u) => <option key={u}>{u}</option>)}</select>
                      : <span className="sc-unit">{p.textual ? "" : ctx.data!.units[p.k]?.canonical}</span>}
                  </div>
                  <select className="sc-src" value={m.src} onChange={(e) => setV(p.k, { src: e.target.value })} aria-label={t("sc.source")}>
                    {ctx.data!.sources.map((s) => <option key={s} value={s}>{t(`sc.src.${s}`)}</option>)}
                  </select>
                  <small>{p.hint}</small>
                </div>
              );
            })}
          </div>
          {ctx.data.prefill.length > 0 && <small className="sc-note">{t("sc.prefilled")}: {ctx.data.prefill.map((p) => `${p.property} — ${p.origin}`).join("; ")}</small>}
        </>}
      </Card>

      <Card title={`3. ${t("sc.step_ctx")}`}>
        <div className="sc-form two">
          <label>{t("sc.season")}<select value={season} onChange={(e) => setSeason(e.target.value)}>{ctx.data?.seasons.map((s) => <option key={s} value={s}>{t(`sc.season.${s}`)}</option>)}</select></label>
          <label>{t("sc.irrigation")}<select value={irr} onChange={(e) => setIrr(e.target.value)}><option value="">{t("sc.unknown")}</option>{["rainfed", "canal", "borewell", "drip", "sprinkler", "tank"].map((x) => <option key={x} value={x}>{x}</option>)}</select></label>
          <label>{t("sc.rain")}<input type="number" min="0" max="6000" value={rain} onChange={(e) => setRain(e.target.value)} placeholder={t("sc.unknown")} /></label>
          <label>{t("sc.temp")}<input type="number" min="-10" max="50" step="0.1" value={temp} onChange={(e) => setTemp(e.target.value)} placeholder={t("sc.unknown")} /></label>
        </div>
        {ctx.data?.weather
          ? <label className="sc-check"><input type="checkbox" checked={useWx} onChange={(e) => setUseWx(e.target.checked)} /> {t("sc.use_wx", { t: ctx.data.weather.mean_temp_c, d: ctx.data.weather.days, s: ctx.data.weather.source })}</label>
          : farmId && <small className="sc-note">{t("sc.no_wx")}</small>}
        <div className="sc-row"><button className="btn primary" disabled={busy === "reco"} onClick={submit}>{busy === "reco" ? t("sc.working") : t("sc.recommend")}</button></div>
        <small className="sc-note">{t("sc.rules_note", { v: ctx.data?.rule_version ?? "…" })}</small>
      </Card>

      {/* 4 — result */}
      <div ref={result} />
      {reco && <Results r={reco} t={t} pick={pick} catLabel={catLabel} onDelete={() => del(reco.id, reco.sample.id)} />}

      {/* history */}
      <Card title={t("sc.history")}>
        {hist.loading ? <Spinner /> : !hist.data?.length ? <p className="sc-note">{t("sc.no_history")}</p> : (
          <ul className="sc-hist">{hist.data.map((h) => (
            <li key={h.id}>
              <div><b>{new Date(h.created_at).toLocaleString(lang === "kn" ? "kn-IN" : "en-IN")}</b> · {h.farm_name ?? t("sc.no_farm")} · {t(`sc.season.${h.season}`)} · {h.has_image ? nice(h.color_category ?? "") : t("sc.no_photo")}</div>
              <div className="sc-top">{h.top.length ? h.top.map((x) => <span key={x.name.en}>{x.emoji} {pick(x.name)}</span>) : <em>{t("sc.none_suitable")}</em>}</div>
              <div className="sc-row"><button className="btn" onClick={() => openHist(h.id)}>{t("sc.open")}</button><button className="btn" onClick={() => del(h.id)}>{t("sc.delete")}</button></div>
            </li>))}</ul>
        )}
      </Card>
    </div>
  );
}

function ColourResult({ s, t, pick }: { s: Sample; lang: string; t: (k: string, v?: Record<string, string | number>) => string; pick: (b: { en: string; kn: string }) => string }) {
  const d = s.detected_color!, q = s.image_quality!;
  const [src, setSrc] = useState("");
  useEffect(() => { let u = ""; blobUrl(`/soil-color/samples/${s.id}/image?thumb=1`).then((x) => { u = x; setSrc(x); }).catch(() => setSrc("")); return () => { if (u) URL.revokeObjectURL(u); }; }, [s.id]);
  return (
    <Card title={t("sc.step_color")}>
      <div className="sc-grid">
        <div className="sc-colour">
          {src && <img src={src} alt={t("sc.saved_photo")} />}
          <div className="sc-sw" style={{ background: d.hex }} aria-label={d.hex} />
        </div>
        <div>
          <h3>{pick(d.label)} <span className={`sc-q ${q.level}`}>{t("sc.quality")}: {q.level}</span></h3>
          <p>{d.interpretation}</p>
          <div className="sc-scroll"><table className="sc-tab"><tbody>
            <tr><th>RGB</th><td>{d.rgb.join(", ")}</td><th>HEX</th><td>{d.hex}</td></tr>
            <tr><th>HSV</th><td>{d.hsv.h}°, {d.hsv.s}, {d.hsv.v}</td><th>CIELAB</th><td>{d.lab.join(", ")}</td></tr>
            {s.color_features && <tr><th>{t("sc.brightness")}</th><td>{s.color_features.mean_luminance}</td><th>{t("sc.saturation")}</th><td>{s.color_features.mean_saturation}</td></tr>}
          </tbody></table></div>
          {s.color_features && <div className="sc-clusters">{s.color_features.clusters.filter((c) => c.fraction > 0.01).map((c, i) => <span key={i} title={`${c.hex} ${(c.fraction * 100).toFixed(0)}%`} style={{ background: c.hex, flexGrow: c.fraction }} />)}</div>}
          <ul className="sc-warns">{q.warnings.map((w) => <li key={w.code} className={w.severity}>{w.text}</li>)}</ul>
          <p className="sc-note"><b>Munsell:</b> {t("sc.munsell_na")}</p>
          {!d.reliable && <div className="note error">{t("sc.unreliable")}</div>}
        </div>
      </div>
    </Card>
  );
}

function Results({ r, t, pick, catLabel, onDelete }: { r: Reco; t: (k: string, v?: Record<string, string | number>) => string; pick: (b: { en: string; kn: string }) => string; catLabel: (c: string) => string; onDelete: () => void }) {
  const rec = r.recommendation;
  const groups = useMemo(() => CATS.map((c) => ({ c, items: rec.results.filter((x) => x.category === c) })).filter((g) => g.items.length), [rec]);
  const top = rec.results.filter((x) => x.category === "potentially_suitable" || x.category === "suitable_with_management").slice(0, 3);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section className="sc-results" id="sc-report">
      <div className="sc-rhead">
        <h2>{t("sc.results")}</h2>
        <div className="sc-row no-print"><button className="btn primary" onClick={() => window.print()}>{t("sc.print")}</button><button className="btn" onClick={onDelete}>{t("sc.delete")}</button></div>
      </div>
      <div className="sc-meta">
        <span>{new Date(r.created_at).toLocaleString()}</span><span>{r.farm_name ?? t("sc.no_farm")}</span><span>{t(`sc.season.${r.season}`)}</span>
        <span>{t("sc.completeness")}: {r.recommendation.completeness.count}/{r.recommendation.completeness.of} ({r.recommendation.completeness.level})</span>
        <span>{t("sc.rules")}: {r.rule_version.version} — {nice(r.rule_version.review_status)}</span>
      </div>
      <div className="sc-banner">{rec.score_note}</div>
      <div className="sc-prov"><b>{t("sc.what_based")}</b> {r.measurements.length ? r.measurements.map((m) => `${m.property}: ${m.source === "unknown" ? t("sc.unknown") : m.text ?? `${m.value} ${m.unit ?? ""}`} (${t(`sc.src.${m.source}`)})`).join(" · ") : t("sc.nothing_entered")} · {rec.color_use.note}</div>

      {groups.map((g) => (
        <div key={g.c} className="sc-group">
          <h3 className={`cat ${g.c}`}>{catLabel(g.c)} <small>({g.items.length})</small></h3>
          <div className="sc-cards">
            {g.items.map((x) => (
              <article key={x.crop} className={`sc-card ${g.c}`}>
                <header><span className="sc-emoji" aria-hidden="true">{x.emoji}</span><div><h4>#{x.rank} {pick(x.name)}</h4><small>{t("sc.relative")}: {x.relative_score}/100 · {t("sc.evidence")}: {x.evidence_label} ({Math.round(x.evidence_coverage * 100)}%)</small></div></header>
                {x.reasons.length > 0 && <><h5>{t("sc.why")}</h5><ul>{x.reasons.slice(0, 4).map((s) => <li key={s}>{s}</li>)}</ul></>}
                {x.limitations.length > 0 && <><h5>{t("sc.limits")}</h5><ul className="lim">{x.limitations.map((s) => <li key={s}>{s}</li>)}</ul></>}
                {x.missing.length > 0 && <><h5>{t("sc.missing")}</h5><ul className="mis">{x.missing.slice(0, 4).map((s) => <li key={s}>{s}</li>)}</ul></>}
                <p className="next"><b>{t("sc.next")}:</b> {x.next_action}</p>
                <button className="btn no-print" onClick={() => setOpen(open === x.crop ? null : x.crop)}>{open === x.crop ? t("sc.hide") : t("sc.details")}</button>
                {open === x.crop && <div className="sc-det">
                  <table className="sc-tab"><tbody>{x.factors.map((f) => <tr key={f.key}><th>{f.label}</th><td><span className={`st ${f.status}`}>{f.status}</span></td><td>{f.detail} {f.source && <em>({t(`sc.src.${f.source}`) === `sc.src.${f.source}` ? f.source : t(`sc.src.${f.source}`)})</em>}</td></tr>)}</tbody></table>
                  <small>{t("sc.source_line", { v: r.rule_version.version })}</small>
                </div>}
              </article>))}
          </div>
        </div>))}

      {top.length > 1 && (
        <Card title={t("sc.compare")}>
          <div className="sc-scroll"><table className="sc-tab cmp"><thead><tr><th />{top.map((x) => <th key={x.crop}>{x.emoji} {pick(x.name)}</th>)}</tr></thead>
            <tbody>
              <tr><th>{t("sc.category")}</th>{top.map((x) => <td key={x.crop}>{catLabel(x.category)}</td>)}</tr>
              <tr><th>{t("sc.relative")}</th>{top.map((x) => <td key={x.crop}>{x.relative_score}</td>)}</tr>
              <tr><th>{t("sc.evidence")}</th>{top.map((x) => <td key={x.crop}>{x.evidence_label}</td>)}</tr>
              {["ph", "texture", "drainage", "water", "season", "temperature"].map((k) => <tr key={k}><th>{top[0].factors.find((f) => f.key === k)?.label ?? k}</th>{top.map((x) => { const f = x.factors.find((y) => y.key === k); return <td key={x.crop}>{f ? <span className={`st ${f.status}`}>{f.status}</span> : "–"}</td>; })}</tr>)}
              <tr><th>{t("sc.water")}</th>{top.map((x) => <td key={x.crop}>{(x.requirements.water_mm_season as number[] | undefined)?.join("–")} mm</td>)}</tr>
              <tr><th>{t("sc.climate")}</th>{top.map((x) => <td key={x.crop}>{(x.requirements.temp_opt_c as number[] | undefined)?.join("–")} °C</td>)}</tr>
            </tbody></table></div>
        </Card>)}

      <Card title={t("sc.improve")}>
        <ul className="sc-guid">{rec.guidance.map((g) => <li key={g.topic}><b>{g.topic}.</b> {g.text}</li>)}</ul>
      </Card>
      {rec.missing.length > 0 && <Card title={t("sc.missing_all")}><ul>{rec.missing.map((m) => <li key={m.label}><b>{m.label}</b> — {m.how}</li>)}</ul></Card>}
      <div className="sc-disc">{rec.disclaimers.map((d) => <p key={d}>{d}</p>)}<p>{t("sc.demo_note")}</p></div>
    </section>
  );
}
