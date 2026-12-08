import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, tokens } from "../api";
import { useLoad } from "../hooks";
import { useT } from "../i18n";
import { Card, ErrorNote, Spinner } from "./common";

/* ---------- API shapes ---------- */
interface Param {
  parameter: string; label: string; value: number | null; text: string | null; unit: string | null; source: string; confidence: number | null; status: string;
  explanation: string; validation_status?: string; requires_confirmation?: boolean; original_value?: number | null; original_unit?: string | null; method?: string | null;
  flags?: string[]; needs_review?: boolean;
}
interface Visual {
  detected_color: { category: string; hex: string; rgb: number[]; hsv: { h: number; s: number; v: number }; lab: number[] } | null;
  visual_category: { key: string; label: string; label_kn?: string; note?: string } | null;
  surface_texture?: { status: string; explanation?: string } | null; plant_material?: { status: string; explanation?: string } | null;
  visible_wetness?: { status: string; explanation?: string } | null; quality: { level: string; suitable_for_analysis: boolean; warnings: { code: string; text: string }[] };
  soil_type_model?: { available: boolean; reason: string };
}
interface Analysis {
  analysis_id: string; kind: "image" | "report"; parameters: Param[]; visual?: Visual; metadata?: { sample_id?: string; lab_name?: string; report_date?: { iso: string; ambiguous?: boolean } | null; sampling_date?: { iso: string } | null; notes?: string[] };
  not_equivalent?: { label: string; reason: string }[]; warnings?: string[]; disclaimers?: string[]; unsupported_from_photo?: string;
}
interface Cfg {
  limits: { image_max_mb: number; report_max_mb: number; report_max_pages: number }; image_types: string[]; report_types: string[];
  ocr: { available: boolean; reason?: string; engine?: string | null }; soil_type_model: { available: boolean; reason: string };
  parameters: { parameter: string; label: string; unit: string | null; allowed_units: string[] }[]; sources: { key: string; label: string }[]; disclaimers: string[];
}
export interface Applied { parameter: string; value: string; unit: string; source: string }
interface Row { value: string; unit: string; source: string; edited: boolean; keep: boolean }
interface Conflict { parameter: string; label: string; existing: string; incoming: string }

const TEXT_PARAMS: Record<string, string[]> = { texture_class: ["sand", "sandy_loam", "loam", "silt_loam", "clay_loam", "clay"], drainage: ["well", "moderate", "poor", "very_poor"] };
const COLOURS = ["red", "reddish_brown", "brown", "light_brown", "dark_brown", "black_very_dark", "yellowish_brown", "gray", "outside_soil_range"];
const nice = (s: string) => s.replace(/_/g, " ");
const SRC_CLASS: Record<string, string> = { laboratory_report: "lab", calibrated_sensor: "sensor", sensor_measurement: "sensor", validated_ml_prediction: "est", preliminary_image_analysis: "est", external_database: "est", manual_entry: "manual", unknown: "unk" };

/** Upload with progress (fetch cannot report upload progress). Uses the same bearer token and base URL as api(). */
function upload<T>(path: string, fd: FormData, onProgress: (p: number) => void): Promise<T> {
  const base = ((import.meta.env.VITE_API_BASE_URL ?? import.meta.env.VITE_API_URL) as string | undefined)?.replace(/\/+$/, "") ?? "";
  const send = (retry: boolean) => new Promise<T>((resolve, reject) => {
    const x = new XMLHttpRequest(); x.open("POST", `${base}/api${path}`);
    let tok: string | null = null; try { tok = localStorage.getItem("agri.access"); } catch { /* storage unavailable */ }
    if (tok) x.setRequestHeader("Authorization", `Bearer ${tok}`);
    x.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100));
    x.onerror = () => reject(new ApiError(0, "Cannot reach the server. Is the backend running on port 8000?"));
    x.ontimeout = () => reject(new ApiError(0, "The upload timed out."));
    x.timeout = 180000;
    x.onload = async () => {
      let body: { detail?: unknown } | null = null; try { body = JSON.parse(x.responseText); } catch { /* not json */ }
      if (x.status === 401 && retry) { try { await api("/auth/me"); } catch { /* handled by api() */ } if (tokens.has()) return send(false).then(resolve, reject); }
      if (x.status >= 200 && x.status < 300) return resolve(body as T);
      const d = body?.detail; reject(new ApiError(x.status, typeof d === "string" ? d : Array.isArray(d) ? d.map((i: { msg?: string }) => i.msg).join("; ") : `Request failed (${x.status})`, d));
    };
    x.send(fd);
  });
  return send(true);
}

interface Props {
  farmId: string;
  /** Values already in the page's form, keyed by API parameter name: used to detect conflicts before anything is overwritten. */
  current: Record<string, { value: string; unit?: string; source?: string }>;
  /** Called with the farmer's chosen values (never called until Apply Results is pressed and conflicts are resolved). */
  onApply: (v: Applied[], meta: { analysisId: string; colorCategory: string }) => void;
  onSaved?: (r: { soil_sample_id: string | null }) => void;
}

export default function AiSoilAnalysis({ farmId, current, onApply, onSaved }: Props) {
  const { t, lang } = useT();
  const cfg = useLoad<Cfg>("/soil/config");
  const [mode, setMode] = useState<"image" | "report">("image");
  const [file, setFile] = useState<File | null>(null); const [preview, setPreview] = useState("");
  const [drag, setDrag] = useState(false); const [keep, setKeep] = useState(false);
  const [busy, setBusy] = useState<"" | "upload" | "analyse" | "save">(""); const [prog, setProg] = useState(0);
  const [err, setErr] = useState(""); const [ok, setOk] = useState("");
  const [res, setRes] = useState<Analysis | null>(null);
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [colour, setColour] = useState(""); const [colour0, setColour0] = useState("");
  const [conflicts, setConflicts] = useState<Conflict[] | null>(null); const [choice, setChoice] = useState<Record<string, "existing" | "incoming">>({});
  const [applied, setApplied] = useState(false); const [confirm, setConfirm] = useState(false); const [saved, setSaved] = useState(false);
  const [saveDetail, setSaveDetail] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const units = useMemo(() => Object.fromEntries((cfg.data?.parameters ?? []).map((p) => [p.parameter, p])), [cfg.data]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  const maxMb = cfg.data ? (mode === "image" ? cfg.data.limits.image_max_mb : cfg.data.limits.report_max_mb) : 8;
  const types = mode === "image" ? ["image/jpeg", "image/png", "image/webp"] : ["application/pdf", "image/jpeg", "image/png", "image/webp"];
  const accept = types.join(",");

  const clearResult = () => { setRes(null); setRows({}); setConflicts(null); setApplied(false); setConfirm(false); setSaved(false); setOk(""); setSaveDetail([]); setColour(""); };
  const remove = () => { setFile(null); setPreview(""); clearResult(); setErr(""); if (input.current) input.current.value = ""; };
  const choose = (f: File | undefined) => {
    setErr(""); clearResult();
    if (!f) return;
    if (!types.includes(f.type)) return setErr(t(mode === "image" ? "ai.err_type_img" : "ai.err_type_rep"));
    if (f.size > maxMb * 1024 * 1024) return setErr(t("ai.err_size", { n: maxMb }));
    if (f.type !== "application/pdf" && f.size < 2000) return setErr(t("ai.err_tiny"));
    setFile(f); setPreview(f.type.startsWith("image/") ? URL.createObjectURL(f) : "");
  };
  const switchMode = (m: "image" | "report") => { if (m !== mode) { setMode(m); remove(); } };

  const analyse = async () => {
    if (!file) return setErr(t("ai.err_nofile"));
    setErr(""); clearResult(); setBusy("upload"); setProg(0);
    try {
      const fd = new FormData(); fd.append("file", file); if (farmId) fd.append("farm_id", farmId); if (keep) fd.append("keep_file", "true");
      const r = await upload<Analysis>(mode === "image" ? "/soil/analyze-image" : "/soil/analyze-report", fd, (p) => { setProg(p); if (p >= 100) setBusy("analyse"); });
      setRes(r);
      const o: Record<string, Row> = {};
      for (const p of r.parameters) o[p.parameter] = { value: p.text ?? (p.value === null ? "" : String(p.value)), unit: p.unit ?? units[p.parameter]?.unit ?? "", source: p.source, edited: false, keep: false };
      setRows(o); setColour(r.visual?.detected_color?.category ?? ""); setColour0(r.visual?.detected_color?.category ?? "");
    } catch (e) { setErr(e instanceof ApiError ? e.message : String(e)); }
    setBusy("");
  };

  const setRow = (k: string, patch: Partial<Row>) => setRows((o) => ({ ...o, [k]: { ...o[k], ...patch, edited: true } }));
  const entered = (k: string) => rows[k] && rows[k].value !== "";
  const srcOf = (k: string) => (rows[k].edited && res?.kind === "image" ? "manual_entry" : rows[k].value === "" ? "unknown" : rows[k].source === "unknown" || rows[k].source === "preliminary_image_analysis" ? "manual_entry" : rows[k].source);
  const toApplied = (): Applied[] => Object.keys(rows).filter(entered).map((k) => ({ parameter: k, value: rows[k].value, unit: rows[k].unit, source: srcOf(k) }));

  const applyResults = () => {
    const found: Conflict[] = [];
    for (const a of toApplied()) {
      const cur = current[a.parameter];
      if (cur && cur.value !== "" && cur.value !== a.value && Number(cur.value) !== Number(a.value)) found.push({ parameter: a.parameter, label: res!.parameters.find((p) => p.parameter === a.parameter)?.label ?? a.parameter, existing: `${cur.value} ${cur.unit ?? ""}`.trim(), incoming: `${a.value} ${a.unit}`.trim() });
    }
    if (found.length) { setConflicts(found); setChoice({}); return; }
    finish(toApplied());
  };
  const resolve = () => {
    const skip = new Set(conflicts!.filter((c) => choice[c.parameter] !== "incoming").map((c) => c.parameter));
    setRows((o) => Object.fromEntries(Object.entries(o).map(([k, r]) => [k, skip.has(k) ? { ...r, keep: true } : r])));
    setConflicts(null); finish(toApplied().filter((a) => !skip.has(a.parameter)));
  };
  const finish = (v: Applied[]) => { onApply(v, { analysisId: res!.analysis_id, colorCategory: colour }); setApplied(true); setOk(t("ai.applied", { n: v.length })); };

  const save = async () => {
    if (!res) return;
    if (!farmId) return setErr(t("ai.err_farm"));
    if (!confirm) return setErr(t("ai.err_confirm"));
    setErr(""); setBusy("save");
    try {
      const measurements = Object.keys(rows).filter((k) => entered(k) && !rows[k].keep).map((k) => {
        const text = k in TEXT_PARAMS;
        return { parameter: k, source: srcOf(k), ...(text ? { text: rows[k].value } : { value: Number(rows[k].value), unit: rows[k].unit || undefined }),
          method: res.parameters.find((p) => p.parameter === k)?.method ?? undefined };
      });
      const r = await api<{ soil_sample_id: string | null; saved_tests?: unknown[]; not_saved_as_tests?: { parameter: string; reason: string }[] }>("/soil/apply-analysis", { json: {
        farm_id: farmId, analysis_id: res.analysis_id, confirm: true, measurements, lab_name: res.metadata?.lab_name || undefined, sample_identifier: res.metadata?.sample_id || undefined,
        tested_on: res.metadata?.sampling_date?.iso || res.metadata?.report_date?.iso || undefined, color_category: res.kind === "image" && colour && colour !== colour0 ? colour : undefined } });
      setSaved(true); setOk(t("ai.saved")); setSaveDetail((r.not_saved_as_tests ?? []).map((n) => `${nice(n.parameter)}: ${n.reason}`)); onSaved?.({ soil_sample_id: r.soil_sample_id });
    } catch (e) {
      if (e instanceof ApiError && e.detail && typeof e.detail === "object") {
        const d = e.detail as { message?: string; validation?: { issues?: { parameter: string; text?: string; message?: string }[] } };
        setErr([d.message, ...(d.validation?.issues ?? []).slice(0, 4).map((i) => `${nice(i.parameter)}: ${i.text ?? i.message ?? ""}`)].filter(Boolean).join(" · "));
      } else setErr(e instanceof ApiError ? e.message : String(e));
    }
    setBusy("");
  };

  const conf = (p: Param) => (p.confidence === null || p.confidence === undefined ? null : `${Math.round(p.confidence * 100)}%`);
  const srcLabel = (s: string) => cfg.data?.sources.find((x) => x.key === s)?.label ?? nice(s);

  return (
    <Card title={t("ai.title")}>
      <p className="ai-note">{t("ai.intro")}</p>
      <div className="ai-tabs" role="tablist">
        {(["image", "report"] as const).map((m) => <button key={m} role="tab" aria-selected={mode === m} className={mode === m ? "on" : ""} onClick={() => switchMode(m)}>{t(m === "image" ? "ai.opt_photo" : "ai.opt_report")}</button>)}
      </div>
      {cfg.loading && <Spinner />}
      {cfg.data && mode === "report" && !cfg.data.ocr.available && <div className="note error">{t("ai.ocr_missing")} <small>{cfg.data.ocr.reason}</small><br /><small>{t("ai.ocr_pdf_ok")}</small></div>}

      <ul className="sc-tips">{(mode === "image" ? ["p1", "p2", "p3", "p4"] : ["r1", "r2", "r3"]).map((k) => <li key={k}>{t(`ai.tip_${k}`)}</li>)}</ul>

      {!file ? (
        <div className={`ai-drop ${drag ? "over" : ""}`} onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); choose(e.dataTransfer.files?.[0]); }}>
          <p>{t("ai.drop")}</p>
          <div className="sc-row">
            <button type="button" className="btn primary" onClick={() => input.current?.click()}>{t("ai.browse")}</button>
            <label className="btn">{t("ai.camera")}<input type="file" accept="image/*" capture="environment" hidden onChange={(e) => choose(e.target.files?.[0])} /></label>
          </div>
          <small>{mode === "image" ? "JPG, PNG, WEBP" : "PDF, JPG, PNG, WEBP"} · {t("ai.max", { n: maxMb })}</small>
        </div>
      ) : (
        <div className="ai-file">
          {preview ? <img src={preview} alt={t("ai.preview_alt")} /> : <div className="ai-pdf" aria-hidden="true">PDF</div>}
          <div><b>{file.name}</b><br /><small>{(file.size / 1024).toFixed(0)} KB</small>
            <div className="sc-row"><button className="btn" onClick={remove} disabled={!!busy}>{t("ai.remove")}</button><button className="btn" onClick={() => input.current?.click()} disabled={!!busy}>{t("ai.another")}</button></div></div>
        </div>
      )}
      <input ref={input} type="file" accept={accept} hidden onChange={(e) => choose(e.target.files?.[0])} />

      {file && <>
        <label className="sc-check"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} /> {t("ai.keep")}</label>
        <div className="sc-row"><button className="btn primary" onClick={analyse} disabled={!!busy}>{busy === "upload" ? t("ai.uploading", { p: prog }) : busy === "analyse" ? t("ai.analysing") : t("ai.analyse")}</button></div>
        {busy && <div className="ai-bar" role="progressbar" aria-valuenow={busy === "upload" ? prog : 100}><i style={{ width: `${busy === "upload" ? prog : 100}%` }} className={busy === "analyse" ? "pulse" : ""} /></div>}
      </>}
      <ErrorNote msg={err} />

      {res && <div className="ai-result">
        <h3>{t("ai.review")}</h3>
        {res.kind === "image" && res.visual && <VisualCard v={res.visual} colour={colour} setColour={setColour} t={t} lang={lang} />}
        {res.kind === "image" && <div className="note info">{res.unsupported_from_photo}</div>}
        {res.kind === "report" && res.metadata && (res.metadata.sample_id || res.metadata.lab_name || res.metadata.report_date || res.metadata.sampling_date) &&
          <dl className="ai-meta">{res.metadata.lab_name && <><dt>{t("ai.lab")}</dt><dd>{res.metadata.lab_name}</dd></>}{res.metadata.sample_id && <><dt>{t("ai.sample_id")}</dt><dd>{res.metadata.sample_id}</dd></>}
            {res.metadata.report_date && <><dt>{t("ai.report_date")}</dt><dd>{res.metadata.report_date.iso}{res.metadata.report_date.ambiguous ? " ⚠" : ""}</dd></>}{res.metadata.sampling_date && <><dt>{t("ai.sampling_date")}</dt><dd>{res.metadata.sampling_date.iso}</dd></>}</dl>}
        {(res.metadata?.notes ?? []).map((n) => <div key={n} className="note info">{n}</div>)}
        {(res.warnings ?? []).map((w) => <div key={w} className="note error">{w}</div>)}
        {(res.not_equivalent ?? []).map((n, i) => <div key={i} className="note info"><b>{n.label}</b>: {n.reason}</div>)}

        <div className="ai-params">
          {res.parameters.map((p) => {
            const r = rows[p.parameter]; if (!r) return null;
            const spec = units[p.parameter]; const textual = p.parameter in TEXT_PARAMS; const unknown = r.value === "";
            const needs = p.needs_review || (!textual && r.value !== "" && !r.unit && spec?.allowed_units.length);
            return (
              <div key={p.parameter} className={`ai-p ${unknown ? "unk" : ""} ${needs ? "rev" : ""}`}>
                <div className="ai-ph"><b>{p.label}</b>
                  <span className={`ai-badge ${SRC_CLASS[srcOf(p.parameter)] ?? ""}`}>{srcLabel(srcOf(p.parameter))}</span>
                  {conf(p) && <span className="ai-badge conf" title={t("ai.conf_tip")}>OCR {conf(p)}</span>}
                  {r.edited && <span className="ai-badge manual">{t("ai.edited")}</span>}
                  {needs && <span className="ai-badge warn">{t("ai.check")}</span>}
                </div>
                <div className="sc-mrow">
                  {textual ? <select value={r.value} onChange={(e) => setRow(p.parameter, { value: e.target.value, source: "manual_entry" })}><option value="">{t("sc.unknown")}</option>{TEXT_PARAMS[p.parameter].map((x) => <option key={x} value={x}>{nice(x)}</option>)}</select>
                    : <input type="number" inputMode="decimal" step="any" value={r.value} placeholder={t("sc.unknown")} onChange={(e) => setRow(p.parameter, { value: e.target.value })} aria-label={p.label} />}
                  {!textual && ((spec?.allowed_units.length ?? 0) > 1
                    ? <select value={r.unit} onChange={(e) => setRow(p.parameter, { unit: e.target.value })} aria-label="unit">{spec!.allowed_units.map((u) => <option key={u}>{u}</option>)}</select>
                    : <span className="sc-unit">{spec?.unit}</span>)}
                </div>
                <small>{p.explanation}{p.original_unit && p.original_value != null && p.value != null && p.original_unit !== p.unit ? ` (${t("ai.original")}: ${p.original_value} ${p.original_unit})` : ""}</small>
              </div>);
          })}
        </div>
        <small className="ai-note">{res.kind === "report" ? t("ai.report_note") : t("ai.photo_note")}</small>

        {conflicts && <div className="ai-conflict" role="alertdialog" aria-label={t("ai.conflict_title")}>
          <h4>{t("ai.conflict_title")}</h4><p>{t("ai.conflict_text")}</p>
          {conflicts.map((c) => <div key={c.parameter} className="ai-c"><b>{c.label}</b>
            <label><input type="radio" name={c.parameter} checked={choice[c.parameter] === "existing"} onChange={() => setChoice((o) => ({ ...o, [c.parameter]: "existing" }))} /> {t("ai.keep_existing")}: <b>{c.existing}</b></label>
            <label><input type="radio" name={c.parameter} checked={choice[c.parameter] === "incoming"} onChange={() => setChoice((o) => ({ ...o, [c.parameter]: "incoming" }))} /> {t("ai.use_new")}: <b>{c.incoming}</b></label></div>)}
          <div className="sc-row"><button className="btn primary" disabled={conflicts.some((c) => !choice[c.parameter])} onClick={resolve}>{t("ai.resolve")}</button><button className="btn" onClick={() => setConflicts(null)}>{t("ai.cancel")}</button></div>
        </div>}

        {!saved && <>
          <div className="sc-row">
            <button className="btn primary" onClick={applyResults} disabled={!!conflicts || !toApplied().length}>{t("ai.apply")}</button>
            <button className="btn" onClick={() => { clearResult(); setRes(null); analyse(); }} disabled={!!busy}>{t("ai.reset")}</button>
            <button className="btn" onClick={remove}>{t("ai.analyse_another")}</button>
          </div>
          <label className="sc-check"><input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} /> {t("ai.confirm_text")}</label>
          <div className="sc-row"><button className="btn primary" onClick={save} disabled={busy === "save" || !confirm || !farmId}>{busy === "save" ? t("sc.working") : t("ai.save")}</button></div>
          {!farmId && <small className="ai-note">{t("ai.err_farm")}</small>}
        </>}
        {ok && <div className="note ok" role="status">{ok}</div>}
        {saveDetail.length > 0 && <div className="note info"><b>{t("ai.not_saved")}</b><ul>{saveDetail.map((d) => <li key={d}>{d}</li>)}</ul></div>}
        {saved && <div className="sc-row"><button className="btn" onClick={remove}>{t("ai.analyse_another")}</button></div>}
        {(res.disclaimers ?? []).map((d) => <small key={d} className="ai-note">{d}</small>)}
      </div>}
    </Card>
  );
}

function VisualCard({ v, colour, setColour, t, lang }: { v: Visual; colour: string; setColour: (c: string) => void; t: (k: string, o?: Record<string, string | number>) => string; lang: string }) {
  const d = v.detected_color;
  return (
    <div className="ai-visual">
      {d && <div className="ai-sw" style={{ background: d.hex }} aria-label={d.hex} />}
      <div>
        <b>{lang === "kn" && v.visual_category?.label_kn ? v.visual_category.label_kn : v.visual_category?.label ?? "—"}</b> <span className="ai-badge est">{t("ai.visual_only")}</span>
        {d && <div className="sc-scroll"><table className="sc-tab"><tbody><tr><th>RGB</th><td>{d.rgb.join(", ")}</td><th>HEX</th><td>{d.hex}</td></tr><tr><th>HSV</th><td>{d.hsv.h}°, {d.hsv.s}, {d.hsv.v}</td><th>Lab</th><td>{d.lab.join(", ")}</td></tr></tbody></table></div>}
        <label className="ai-correct">{t("ai.correct_colour")}
          <select value={colour} onChange={(e) => setColour(e.target.value)}>{COLOURS.map((c) => <option key={c} value={c}>{nice(c)}</option>)}</select></label>
        <ul className="sc-warns">
          {[v.surface_texture?.explanation, v.plant_material?.explanation, v.visible_wetness?.explanation].filter(Boolean).map((x) => <li key={x}>{x}</li>)}
          {v.quality.warnings.map((w) => <li key={w.code} className="warn">{w.text}</li>)}
          {!v.quality.suitable_for_analysis && <li className="warn">{t("ai.unsuitable")}</li>}
        </ul>
        <small className="ai-note">{v.soil_type_model?.available ? "" : t("ai.no_model")}</small>
      </div>
    </div>
  );
}
