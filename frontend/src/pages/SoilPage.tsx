import { Fragment, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useLoad } from "../hooks";
import { useT } from "../i18n";
import type { FarmSummary } from "../types";
import { Card, Spinner, fmtDate } from "../components/common";
import AiSoilAnalysis, { type Applied } from "../components/AiSoilAnalysis";

/** API parameter -> field of the manual soil-test form below (EC, texture and drainage have no field here; they are saved by "Confirm and save"). */
const FORM_KEY: Record<string, string> = { soil_ph: "ph", organic_carbon: "organic_carbon_pct", available_nitrogen: "nitrogen_kg_ha", available_phosphorus: "phosphorus_kg_ha", available_potassium: "potassium_kg_ha", sand_percentage: "sand_pct", silt_percentage: "silt_pct", clay_percentage: "clay_pct", soil_moisture: "moisture_pct" };
import { FarmPage, useFarmPick } from "../components/premium/FarmPicker";
import { AreaChart } from "../components/premium/charts";
import type { Forecast, SoilOverview, SoilTest } from "../components/premium/types";
import { Monitor, Overview, Scanner, Testing } from "../components/soil/SoilHub";
import { useS, type SKey } from "../components/soil/strings";

const MODE_KEY = "agri.soilmode";
const readMode = (): "farmer" | "expert" => { try { return localStorage.getItem(MODE_KEY) === "expert" ? "expert" : "farmer"; } catch { return "farmer"; } };

/** Soil Intelligence 2.0: farmer-first hub. Farmer mode is the default; Expert mode adds the detailed measurement tools (SoilBody, unchanged). Data lives on the server, so switching mode loses nothing. */
export default function SoilPage() {
  const { s } = useS(); const p = useFarmPick();
  return <FarmPage title={s("title")} sub={s("sub")} p={p}>{(f) => <Hub key={f.id} farm={f} />}</FarmPage>;
}

function Hub({ farm }: { farm: FarmSummary }) {
  const { s } = useS(); const [sp, setSp] = useSearchParams();
  const [mode, setModeS] = useState<"farmer" | "expert">(readMode); const [bump, setBump] = useState(0);
  const setMode = (m: "farmer" | "expert") => { setModeS(m); try { localStorage.setItem(MODE_KEY, m); } catch { /* storage unavailable */ } };
  const tabs: [string, SKey][] = [["overview", "tOverview"], ["scan", "tScan"], ["test", "tTest"], ["monitor", "tMonitor"], ["advanced", "tAdv"]];
  let tab = sp.get("tab") ?? "overview"; if (!tabs.some(([k]) => k === tab)) tab = "overview";
  const go = (t: string) => { if (t === "advanced") setMode("expert"); const n = new URLSearchParams(sp); n.set("tab", t); setSp(n, { replace: true }); window.scrollTo({ top: 0 }); };
  const shown = tabs.filter(([k]) => k !== "advanced" || mode === "expert" || tab === "advanced");
  return <>
    <div className="sl-bar">
      <div className="sl-tabs" role="tablist">{shown.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={"sl-tab" + (tab === k ? " on" : "")} onClick={() => go(k)}>{s(l)}</button>)}</div>
      <div className="sl-mode" role="group" aria-label="mode"><button className={mode === "farmer" ? "on" : ""} aria-pressed={mode === "farmer"} onClick={() => setMode("farmer")}>{s("farmer")}</button><button className={mode === "expert" ? "on" : ""} aria-pressed={mode === "expert"} onClick={() => setMode("expert")}>{s("expert")}</button></div>
    </div>
    {tab === "overview" && <Overview key={bump} farmId={farm.id} go={go} setExpert={() => setMode("expert")} />}
    {tab === "scan" && <Scanner farmId={farm.id} expert={mode === "expert"} onSaved={() => setBump((b) => b + 1)} />}
    {tab === "test" && <Testing farmId={farm.id} goAdvanced={() => go("advanced")} onSaved={() => setBump((b) => b + 1)} />}
    {tab === "monitor" && <Monitor farmId={farm.id} reloadKey={bump} />}
    {tab === "advanced" && <SoilBody farm={farm} />}
  </>;
}

const FIELDS: { k: keyof SoilTest; label: string; min: number; max: number; step: number }[] = [
  { k: "ph", label: "pH", min: 3, max: 10, step: 0.1 }, { k: "organic_carbon_pct", label: "Organic C %", min: 0, max: 100, step: 0.01 },
  { k: "nitrogen_kg_ha", label: "N kg/ha", min: 0, max: 5000, step: 1 }, { k: "phosphorus_kg_ha", label: "P kg/ha", min: 0, max: 5000, step: 1 },
  { k: "potassium_kg_ha", label: "K kg/ha", min: 0, max: 5000, step: 1 }, { k: "sand_pct", label: "Sand %", min: 0, max: 100, step: 1 },
  { k: "silt_pct", label: "Silt %", min: 0, max: 100, step: 1 }, { k: "clay_pct", label: "Clay %", min: 0, max: 100, step: 1 },
  { k: "moisture_pct", label: "Moisture %", min: 0, max: 100, step: 1 }, { k: "soil_temp_c", label: "Soil °C", min: -20, max: 70, step: 0.1 },
];
const today = () => new Date().toISOString().slice(0, 10);

function SoilBody({ farm }: { farm: FarmSummary }) {
  const { t, lang } = useT();
  const ov = useLoad<SoilOverview>(`/farms/${farm.id}/soil`);
  const fc = useLoad<Forecast>(`/farms/${farm.id}/weather/forecast`);
  const [form, setForm] = useState<Record<string, string>>({ tested_on: today(), source_type: "laboratory" });
  const [err, setErr] = useState(""); const [ok, setOk] = useState(""); const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));

  const validate = (): string => {
    if (!form.tested_on || form.tested_on > today()) return t("pf.soil.err_date");
    let any = false;
    for (const f of FIELDS) { const v = form[f.k as string]; if (v === undefined || v === "") continue; any = true; const n = Number(v); if (!Number.isFinite(n) || n < f.min || n > f.max) return `${f.label}: ${f.min}–${f.max}`; }
    if (!any) return t("pf.soil.err_empty");
    const s = Number(form.sand_pct || 0) + Number(form.silt_pct || 0) + Number(form.clay_pct || 0);
    if (s > 100.5) return t("pf.soil.err_texture");
    return "";
  };
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setOk(""); const v = validate(); setErr(v); if (v) return;
    const body: Record<string, unknown> = { tested_on: form.tested_on, source_type: form.source_type, lab_name: form.lab_name || null, notes: form.notes || null };
    FIELDS.forEach((f) => { const x = form[f.k as string]; body[f.k as string] = x === undefined || x === "" ? null : Number(x); });
    setBusy(true);
    try { await api(`/farms/${farm.id}/soil-tests`, { json: body }); setOk(t("pf.saved")); setForm({ tested_on: today(), source_type: form.source_type }); ov.reload(); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  const del = async (id: string) => { if (!window.confirm(t("pf.confirm_del"))) return; try { await api(`/soil-tests/${id}`, { method: "DELETE" }); ov.reload(); } catch (x) { setErr((x as Error).message); } };

  const upload = async (f: File | undefined) => {
    if (!f) return; setErr(""); setOk("");
    if (f.size > 500_000) { setErr(t("pf.soil.csv_big")); return; }
    const rows = (await f.text()).split(/\r?\n/).filter((r) => r.trim());
    if (rows.length < 2) { setErr(t("pf.soil.csv_bad")); return; }
    const head = rows[0].split(",").map((h) => h.trim().toLowerCase());
    if (!head.includes("tested_on")) { setErr(t("pf.soil.csv_bad")); return; }
    let n = 0; const bad: string[] = [];
    for (const [i, r] of rows.slice(1, 101).entries()) {
      const c = r.split(","); const o: Record<string, unknown> = { source_type: "laboratory" };
      head.forEach((h, j) => { const v = (c[j] ?? "").trim(); if (v === "") return; o[h] = ["tested_on", "source_type", "lab_name", "notes"].includes(h) ? v : Number(v); });
      try { await api(`/farms/${farm.id}/soil-tests`, { json: o }); n++; } catch (x) { bad.push(`#${i + 2}: ${(x as Error).message}`); }
    }
    setOk(`${t("pf.soil.csv_done")}: ${n}`); if (bad.length) setErr(bad.slice(0, 3).join(" · ")); ov.reload();
    if (file.current) file.current.value = "";
  };

  if (ov.loading) return <Spinner />;
  if (ov.error || !ov.data) return <div className="note error" role="alert">{ov.error} <button className="btn ghost sm" onClick={ov.reload}>{t("pf.retry")}</button></div>;
  const s = ov.data;
  const lab = s.tests.filter((x) => x.source_type === "laboratory");
  const tr = (k: keyof SoilTest) => s.tests.slice().reverse().map((x) => ({ x: x.tested_on, y: x[k] as number | null }));
  const bal = fc.data && fc.data.status === "ok" ? fc.data.water_balance : null;
  const entered = Object.entries(s.farm_entered);

  return (
    <>
      <div className="note info">{t("pf.soil.honest")}</div>
      <div className="pf-grid-cards">
        <Card title={<>{t("pf.prov.entered")} <span className="pf-tag">{t("pf.prov.farmer")}</span></>}>
          {entered.length ? <dl className="pf-kv">{entered.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl> : <p className="pf-missing">{t("pf.none_yet")}</p>}
        </Card>
        <Card title={<>{t("pf.prov.sat")} <span className="pf-tag cyan">{t("pf.prov.satellite")}</span></>}>
          {s.satellite.ndmi.length ? <>
            <AreaChart label="NDMI" color="#8CCB5E" height={110} points={s.satellite.ndmi.slice().reverse().map((n) => ({ x: n.acquired_at, y: n.ndmi_mean }))} />
            <p className="pf-sub">{s.satellite.ndmi.some((n) => n.source === "synthetic") && <b className="syn">SYNTHETIC DEMO · </b>}{t("pf.ndmi_note")}</p></> : <p className="pf-missing">{t("pf.no_obs")}</p>}
        </Card>
        <Card title={<>{t("pf.prov.wx")} <span className="pf-tag">{t("pf.prov.weather")}</span></>}>
          {s.weather_based.has_data ? <dl className="pf-kv"><dt>{t("pf.soil.rain14")}</dt><dd>{s.weather_based.rain14_mm} mm</dd><dt>{t("pf.soil.rain30")}</dt><dd>{s.weather_based.rain30_mm} mm</dd><dt>{t("pf.soil.dry")}</dt><dd>{s.weather_based.longest_dry_days} d</dd></dl> : <p className="pf-missing">{t("pf.no_data")}</p>}
          <p className="pf-sub">{s.weather_based.note}</p>
        </Card>
        <Card title={<>{t("pf.prov.model")} <span className="pf-tag amber">{t("pf.prov.modelled")}</span></>}>
          {Object.keys(s.modelled.values).length ? <dl className="pf-kv">{Object.entries(s.modelled.values).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl> : <p className="pf-missing">{t("pf.not_measured")}</p>}
          <p className="pf-sub">{s.modelled.note}</p>
        </Card>
        <Card title={<>{t("pf.prov.sensor")} <span className="pf-tag">{t("pf.prov.sensor_tag")}</span></>}><p className="pf-missing">{t("pf.soil.no_sensor")}</p><p className="pf-sub">{s.sensor_measurements.note}</p></Card>
        <Card title={t("pf.soil.irr")}>
          {bal ? <p>{bal.balance_mm < -10 ? t("pf.irr.demand") : bal.balance_mm > 10 ? t("pf.irr.delay") : t("pf.irr.ok")} <small>({bal.balance_mm} mm / {bal.days} d)</small></p> : <p className="pf-missing">{t("pf.wx_unavail")}</p>}
          <p className="pf-sub">{t("pf.irr_note")}</p>
        </Card>
      </div>

      <AiSoilAnalysis farmId={farm.id}
        current={Object.fromEntries(Object.entries(FORM_KEY).filter(([, k]) => (form[k] ?? "") !== "").map(([a, k]) => [a, { value: form[k] }]))}
        onApply={(list: Applied[]) => { setForm((f) => { const n = { ...f }; for (const a of list) { const k = FORM_KEY[a.parameter]; if (k) n[k] = a.value; } return n; }); }}
        onSaved={() => ov.reload()} />

      <div className="pf-two">
        <Card title={t("pf.soil.add")}>
          <form onSubmit={submit} noValidate className="pf-form">
            <div className="pf-row"><label className="pf-lbl">{t("res.date")}<input type="date" max={today()} value={form.tested_on} onChange={(e) => set("tested_on", e.target.value)} required /></label>
              <label className="pf-lbl">{t("pf.source")}<select value={form.source_type} onChange={(e) => set("source_type", e.target.value)}><option value="laboratory">{t("pf.prov.lab")}</option><option value="sensor">{t("pf.prov.sensor_tag")}</option><option value="field_observation">{t("pf.prov.field")}</option></select></label></div>
            {form.source_type === "laboratory" && <label className="pf-lbl">{t("pf.lab_name")}<input maxLength={120} value={form.lab_name ?? ""} onChange={(e) => set("lab_name", e.target.value)} /></label>}
            <div className="pf-fields">{FIELDS.map((f) => <label className="pf-lbl" key={f.k}>{f.label}<input type="number" inputMode="decimal" min={f.min} max={f.max} step={f.step} value={form[f.k as string] ?? ""} onChange={(e) => set(f.k as string, e.target.value)} /></label>)}</div>
            <label className="pf-lbl">{t("pf.notes")}<input maxLength={500} value={form.notes ?? ""} onChange={(e) => set("notes", e.target.value)} /></label>
            {err && <div className="note error" role="alert">{err}</div>}{ok && <div className="note ok" role="status">{ok}</div>}
            <div className="pf-row"><button className="btn primary" disabled={busy}>{busy ? "…" : t("pf.save")}</button>
              <button type="button" className="btn ghost" onClick={() => file.current?.click()}>{t("pf.soil.csv")}</button><input ref={file} type="file" accept=".csv,text/csv" hidden onChange={(e) => upload(e.target.files?.[0])} /></div>
            <p className="pf-note">{t("pf.soil.csv_help")}</p>
          </form>
        </Card>
        <Card title={t("pf.soil.history")}>
          {s.tests.length === 0 ? <p className="pf-missing">{t("pf.none_yet")}</p> : <>
            {lab.length > 1 && <AreaChart label="pH" color="#A3FF75" height={110} points={tr("ph").filter((p) => p.y != null)} />}
            <div className="pf-scroll"><table className="pf-table"><thead><tr><th>{t("res.date")}</th><th>{t("pf.source")}</th><th>pH</th><th>OC %</th><th>N/P/K</th><th></th></tr></thead><tbody>
              {s.tests.map((x) => <tr key={x.id}><td>{fmtDate(x.tested_on, lang)}</td><td>{x.source_type}</td><td>{x.ph ?? "—"}</td><td>{x.organic_carbon_pct ?? "—"}</td><td>{[x.nitrogen_kg_ha, x.phosphorus_kg_ha, x.potassium_kg_ha].map((v) => v ?? "–").join("/")}</td><td><button className="btn ghost sm" onClick={() => del(x.id)} aria-label={t("pf.delete")}>✕</button></td></tr>)}</tbody></table></div></>}
        </Card>
      </div>
    </>
  );
}
