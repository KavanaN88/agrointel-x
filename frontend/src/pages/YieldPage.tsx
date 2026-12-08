import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";
import { useT } from "../i18n";
import { CROPS, type FarmSummary } from "../types";
import { Card, ErrorNote, Spinner, fmtDate } from "../components/common";
import { FarmPage, useFarmPick } from "../components/premium/FarmPicker";
import { AreaChart, BarChart } from "../components/premium/charts";
import type { YieldBaseline } from "../components/premium/types";
import { insightText, useY, type YKey } from "../components/yield/strings";
import { ACRE_PER_HA, SEASONS, fmtArea, fmtN, fmtQty, kgHaFor, seasonName, seasonType, seasonYear, suggestSeason, toCsv, toKg, type HarvestRow, type SeasonType, type Unit } from "../components/yield/util";

interface Rec extends HarvestRow { id: string; farm_id: string }
interface Grp { key: string; name?: string; records: number; total_kg: number; area_ha: number; yield_kg_ha: number | null }
interface Summary { records: number; total_kg: number; avg_yield_kg_ha: number | null; by_season: Grp[]; by_crop: Grp[]; by_farm: Grp[]; timeline: { date: string; yield_kg_ha: number; crop: string; farm: string }[]; insights: Record<string, unknown>[]; model: { status: string; detail: string } }

export default function YieldPage() {
  const { y } = useY(); const p = useFarmPick();
  return <FarmPage title={y("title")} sub={y("sub")} p={p}>{(f) => <Body key={f.id} farm={f} farms={p.farms ?? []} />}</FarmPage>;
}

const todayIso = () => new Date().toISOString().slice(0, 10);

function Body({ farm, farms }: { farm: FarmSummary; farms: FarmSummary[] }) {
  const { t } = useT(); const { y, lang } = useY();
  const [fFarm, setFFarm] = useState(""); const [fCrop, setFCrop] = useState(""); const [fSeason, setFSeason] = useState(""); const [fYear, setFYear] = useState("");
  const [perAcre, setPerAcre] = useState(false); const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  const qs = new URLSearchParams(); if (fFarm) qs.set("farm_id", fFarm); if (fCrop) qs.set("crop", fCrop); if (fSeason) qs.set("season", fSeason);
  if (/^\d{4}$/.test(fYear)) { qs.set("year_from", fYear); qs.set("year_to", fYear); }
  const recs = useLoad<Rec[]>(`/yield-records?${qs}`, { validate: Array.isArray });
  const sum = useLoad<Summary>(`/analytics/yield-summary?${qs}`);
  const base = useLoad<YieldBaseline>("/analytics/yield-baseline");
  const reload = () => { recs.reload(); sum.reload(); base.reload(); };
  const rows = recs.data ?? []; const s = sum.data;
  const cropName = (c: string) => t(`crop.${c}`);
  const seasonLbl = (k: string) => y(k as YKey);
  const val = (kgHa: number | null | undefined) => kgHa == null ? null : perAcre ? kgHa / ACRE_PER_HA : kgHa;
  const unitLbl = `${y("kg")} ${perAcre ? y("perAcre") : y("perHa")}`;
  const area = fmtArea(farm.area_ha);
  const filtered = !!(fFarm || fCrop || fSeason || fYear);

  /* ---- editing ---- */
  const [editing, setEditing] = useState<Rec | null>(null);
  const formRef = useRef<HTMLDivElement>(null);
  const startEdit = (r: Rec) => { setEditing(r); setMsg(""); setErr(""); formRef.current?.scrollIntoView({ behavior: "smooth", block: "center" }); };
  const del = async (id: string) => {
    if (!window.confirm(y("confirmDel"))) return; setErr("");
    try { await api(`/yield-records/${id}`, { method: "DELETE" }); if (editing?.id === id) setEditing(null); setMsg(y("deleted")); reload(); } catch (e) { setErr((e as Error).message); }
  };
  const csv = () => {
    const blob = new Blob(["﻿" + toCsv(rows)], { type: "text/csv;charset=utf-8" }); const u = URL.createObjectURL(blob);
    const a = document.createElement("a"); a.href = u; a.download = "harvest-records.csv"; a.click(); setTimeout(() => URL.revokeObjectURL(u), 4000);
  };

  const q = fmtQty(s?.total_kg ?? 0); const avg = val(s?.avg_yield_kg_ha);
  const b = base.data?.by_crop[editing?.crop_type ?? farm.crop_type];

  return <>
    <div className="note info hy-honest">{y("honest")}</div>
    {(msg || err) && <div className={"note " + (err ? "error" : "ok")} role={err ? "alert" : "status"}>{err || msg}</div>}

    <div className="hy-cards">
      <div className="hy-card"><span aria-hidden>🌾</span><small>{y("cTotal")}</small>{s && s.records ? <><b>{q.n} <i>{q.unit === "tonne" ? y("tonne") : y("kg")}</i></b><em>≈ {q.sub} {y("quintal")}</em></> : <><b>—</b><em>{y("noRec")}</em></>}</div>
      <div className="hy-card"><span aria-hidden>📐</span><small>{y("cArea")}</small><b>{area.ha} <i>{y("ha")}</i></b><em>{area.acre} {y("acres")} · {farm.name}</em></div>
      <div className="hy-card"><span aria-hidden>📈</span><small>{y("cAvg")}</small>{avg != null ? <><b>{fmtN(avg)} <i>{unitLbl}</i></b><em>{y("avgHelp")}</em></> : <><b>—</b><em>{y("awaiting")}</em></>}</div>
      <div className="hy-card"><span aria-hidden>🗂️</span><small>{y("cRec")}</small><b>{s ? s.records : "—"}</b><em>{s && s.records ? (filtered ? "" : "") : y("noRec")}</em></div>
    </div>

    <div className="hy-two">
      <div ref={formRef}><HarvestForm key={editing?.id ?? "new"} farm={farm} editing={editing} onDone={(m) => { setEditing(null); setErr(""); setMsg(m); reload(); }} onCancel={() => setEditing(null)} /></div>
      <div className="hy-side">
        <Card title={<>{y("aiT")} <span className="pf-tag amber">{y("notForecast")}</span></>}>
          <p>{y("aiN")}</p><p className="pf-sub">{y("aiMore")}</p>
        </Card>
        <Card title={<>{y("baseT")} — {cropName(editing?.crop_type ?? farm.crop_type)} <span className="pf-tag amber">{y("notForecast")}</span></>}>
          {base.loading ? <Spinner /> : !b || b.status !== "ok" ? <p className="pf-missing">{y("baseNeed")}{b?.n ? ` (${b.n}/2)` : ""}</p> :
            <><div className="pf-bigrow"><div><small>{perAcre ? y("perAcre") : y("perHa")}</small><b>{fmtN(val((b.mean_t_ha ?? 0) * 1000) ?? 0)}</b></div><div><small>{y("range")}</small><b>{fmtN(val((b.min_t_ha ?? 0) * 1000) ?? 0)}–{fmtN(val((b.max_t_ha ?? 0) * 1000) ?? 0)}</b></div><div><small>{y("from")}</small><b>{b.n}</b></div></div></>}
          <p className="pf-sub">{y("baseNote")}</p>
        </Card>
        <Card title={y("insT")}>
          {sum.loading ? <Spinner /> : s && s.records > 0 ? <ul className="hy-ins">{s.insights.map((i, k) => <li key={k} className={String(i.code)}>{insightText(i, lang, cropName)}</li>)}</ul> : <p className="pf-missing">{y("emptyD")}</p>}
        </Card>
      </div>
    </div>

    <Card title={y("chartsT")} actions={<div className="hy-seg" role="group" aria-label={y("basis")}><button className={!perAcre ? "on" : ""} aria-pressed={!perAcre} onClick={() => setPerAcre(false)}>{y("perHa")}</button><button className={perAcre ? "on" : ""} aria-pressed={perAcre} onClick={() => setPerAcre(true)}>{y("perAcre")}</button></div>}>
      <p className="pf-sub">{y("actual")} ({unitLbl})</p>
      {sum.loading ? <Spinner /> : !s || s.records === 0 ? <p className="pf-missing">{y("emptyD")}</p> : <div className="hy-charts">
        <div><h3>{y("chTime")}</h3>{s.timeline.length < 2 ? <p className="pf-missing">{y("needTwoTime")}</p> : <AreaChart label={y("chTime")} unit={` ${unitLbl}`} points={s.timeline.map((p) => ({ x: fmtDate(p.date, lang), y: val(p.yield_kg_ha) }))} />}</div>
        <ChartBars title={y("chSeason")} g={s.by_season} name={(g) => seasonLbl(g.key)} val={val} unit={unitLbl} two={y("needTwo")} one={y("onlyOne")} />
        <ChartBars title={y("chCrop")} g={s.by_crop} name={(g) => cropName(g.key)} val={val} unit={unitLbl} two={y("needTwo")} one={y("onlyOne")} />
        {(farms.length > 1 || s.by_farm.length > 1) && <ChartBars title={y("chFarm")} g={s.by_farm} name={(g) => g.name ?? ""} val={val} unit={unitLbl} two={y("needTwo")} one={y("onlyOne")} />}
      </div>}
    </Card>

    <Card title={y("histT")} actions={<button className="btn ghost sm" disabled={!rows.length} onClick={csv}>⬇ {y("csv")}</button>}>
      <div className="hy-filters">
        <label className="pf-lbl">{y("fFarm")}<select value={fFarm} onChange={(e) => setFFarm(e.target.value)}><option value="">{y("allFarms")}</option>{farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
        <label className="pf-lbl">{y("fCrop")}<select value={fCrop} onChange={(e) => setFCrop(e.target.value)}><option value="">{y("all")}</option>{CROPS.map((c) => <option key={c} value={c}>{cropName(c)}</option>)}</select></label>
        <label className="pf-lbl">{y("fSeason")}<select value={fSeason} onChange={(e) => setFSeason(e.target.value)}><option value="">{y("all")}</option>{[...SEASONS, "other" as const].map((k) => <option key={k} value={k}>{seasonLbl(k)}</option>)}</select></label>
        <label className="pf-lbl">{y("year")}<input inputMode="numeric" maxLength={4} placeholder="2025" value={fYear} onChange={(e) => setFYear(e.target.value.replace(/\D/g, ""))} /></label>
      </div>
      {recs.loading ? <Spinner /> : recs.error ? <div className="note error" role="alert">{recs.error} <button className="btn ghost sm" onClick={reload}>{y("retry")}</button></div> :
        rows.length === 0 ? (filtered ? <p className="pf-missing">{y("nofilter")}</p> : <div className="pf-empty"><b>🌱</b><h3>{y("emptyT")}</h3><p>{y("emptyD")}</p></div>) :
        <ul className="hy-hist">{rows.map((r) => {
          const st = seasonType(r.season); const qty = r.entered_quantity != null ? `${fmtN(r.entered_quantity, 2)} ${y((r.entered_unit ?? "kg") as YKey)}` : `${fmtN(r.production_kg, 1)} ${y("kg")}`;
          const prod = perAcre ? r.yield_kg_acre : r.yield_kg_ha;
          return <li key={r.id} className="hy-rec">
            <div className="hy-rec-h"><b>{cropName(r.crop_type)}</b><span className="pf-tag">{st === "other" ? r.season : `${seasonLbl(st)}${seasonYear(r.season) ? " " + seasonYear(r.season) : ""}`}</span></div>
            <div className="hy-rec-q">{qty}</div>
            <div className="hy-rec-p">{fmtN(prod)} <small>{unitLbl}</small></div>
            <dl><dt>{y("fFarm")}</dt><dd>{r.farm_name}</dd><dt>{y("fDate")}</dt><dd>{fmtDate(r.harvest_date, lang)}</dd><dt>{y("area")}</dt><dd>{fmtArea(r.area_ha).ha} {y("ha")}</dd>{r.notes && <><dt>{y("notes")}</dt><dd>{r.notes}</dd></>}</dl>
            <div className="hy-rec-a"><button className="btn ghost sm" onClick={() => startEdit(r)}>✎ {y("edit")}</button><button className="btn ghost sm" onClick={() => del(r.id)}>✕ {y("del")}</button></div>
          </li>; })}</ul>}
      <p className="pf-sub">{y("entered")}</p>
    </Card>
  </>;
}

function ChartBars({ title, g, name, val, unit, two, one }: { title: string; g: Grp[]; name: (g: Grp) => string; val: (v: number | null) => number | null; unit: string; two: string; one: string }) {
  const bars = g.filter((x) => x.yield_kg_ha != null).map((x) => ({ label: name(x), value: val(x.yield_kg_ha) ?? 0, note: `${x.records}` }));
  return <div><h3>{title}</h3>{bars.length >= 2 ? <BarChart label={title} unit={` ${unit}`} bars={bars} /> : <p className="pf-missing">{two}{bars.length === 1 ? ` (${one}: ${bars[0].label} – ${fmtN(bars[0].value)})` : ""}</p>}</div>;
}

function HarvestForm({ farm, editing, onDone, onCancel }: { farm: FarmSummary; editing: Rec | null; onDone: (m: string) => void; onCancel: () => void }) {
  const { t } = useT(); const { y } = useY();
  const init = useMemo(() => {
    if (editing) { const st = seasonType(editing.season); return { crop: editing.crop_type, qty: String(editing.entered_quantity ?? editing.production_kg), unit: (editing.entered_unit ?? "kg") as Unit, date: editing.harvest_date, st, yr: String(seasonYear(editing.season) ?? editing.harvest_date.slice(0, 4)), legacy: st === "other" ? editing.season : "", notes: editing.notes ?? "" }; }
    return { crop: farm.crop_type, qty: "", unit: "quintal" as Unit, date: todayIso(), st: suggestSeason(farm.planting_date) as SeasonType, yr: String(new Date().getFullYear()), legacy: "", notes: "" };
  }, [editing, farm]);
  const [f, setF] = useState(init); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false); const lock = useRef(false);
  useEffect(() => setF(init), [init]);
  const areaHa = editing ? editing.area_ha : farm.area_ha; const area = fmtArea(areaHa);
  const kg = toKg(Number(f.qty), f.unit); const kgHa = kg != null ? kgHaFor(kg, areaHa) : null;
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); if (lock.current) return;
    const yr = Number(f.yr);
    const v = kg == null ? y("errQty") : !f.date || f.date > todayIso() ? y("errDate") : !f.legacy && !(yr >= 1990 && yr <= new Date().getFullYear() + 1) ? y("errYear") : "";
    setErr(v); if (v) return;
    lock.current = true; setBusy(true);
    const body = { farm_id: farm.id, crop_type: f.crop, season: f.legacy || `${seasonName(f.st)} ${yr}`, harvest_date: f.date, quantity: Number(f.qty), unit: f.unit, notes: f.notes.trim() || null };
    try { await (editing ? api(`/yield-records/${editing.id}`, { method: "PUT", json: body }) : api("/yield-records", { json: body })); onDone(editing ? y("updated") : y("saved")); if (!editing) setF({ ...init, qty: "", notes: "" }); }
    catch (x) { const m = (x as Error).message; setErr(/already (recorded|exists)/i.test(m) ? y("dup") : m); } finally { lock.current = false; setBusy(false); }
  };
  return <Card title={editing ? y("editTitle") : y("formTitle")}>
    <form onSubmit={submit} noValidate className="hy-form">
      <p className="pf-sub">{y("formSub")}</p>
      <div className="pf-row">
        <label className="pf-lbl">{y("fFarm")}<input value={farm.name} readOnly aria-readonly /></label>
        <label className="pf-lbl">{y("fArea")}<input value={`${area.ha} ${y("ha")} · ${area.acre} ${y("acres")}`} readOnly aria-readonly /><small>{y("fAreaHelp")}</small></label>
      </div>
      <label className="pf-lbl">{y("fCrop")}<select value={f.crop} onChange={(e) => setF({ ...f, crop: e.target.value })}>{CROPS.map((c) => <option key={c} value={c}>{t(`crop.${c}`)}</option>)}</select><small>{y("fCropHelp")}</small></label>
      <div className="pf-row hy-qty">
        <label className="pf-lbl">{y("fQty")}<input type="number" inputMode="decimal" min="0" step="any" placeholder="25" value={f.qty} onChange={(e) => setF({ ...f, qty: e.target.value })} /></label>
        <div className="pf-lbl"><span>{y("fUnit")}</span><div className="hy-chips" role="radiogroup" aria-label={y("fUnit")}>{(["kg", "quintal", "tonne"] as Unit[]).map((u) => <button key={u} type="button" role="radio" aria-checked={f.unit === u} className={"hy-chip" + (f.unit === u ? " on" : "")} onClick={() => setF({ ...f, unit: u })}>{y(u)}</button>)}</div></div>
      </div>
      {kg != null && kgHa != null && <div className="hy-calc" role="status"><b>{y("calc")}:</b> {fmtN(kgHa)} {y("kg")} {y("perHa")} · {fmtN(kgHa / ACRE_PER_HA)} {y("kg")} {y("perAcre")} <small>({fmtN(kg, 1)} {y("kg")} ÷ {area.ha} {y("ha")}). {y("calcNote")}</small></div>}
      <div className="pf-row">
        <label className="pf-lbl">{y("fDate")}<input type="date" max={todayIso()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} /></label>
        <label className="pf-lbl">{y("fYear")}<input inputMode="numeric" maxLength={4} value={f.legacy ? "" : f.yr} disabled={!!f.legacy} onChange={(e) => setF({ ...f, yr: e.target.value.replace(/\D/g, "") })} /></label>
      </div>
      <div className="pf-lbl"><span>{y("fSeason")}</span><div className="hy-chips" role="radiogroup" aria-label={y("fSeason")}>{SEASONS.map((k) => <button key={k} type="button" role="radio" aria-checked={!f.legacy && f.st === k} className={"hy-chip" + (!f.legacy && f.st === k ? " on" : "")} onClick={() => setF({ ...f, st: k, legacy: "" })}>{y(k)}</button>)}</div><small>{f.legacy ? `${f.legacy}` : y("fSeasonHelp")}</small></div>
      <label className="pf-lbl">{y("fNotes")}<input maxLength={300} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></label>
      <ErrorNote msg={err} />
      <div className="hy-actions"><button className="btn primary" disabled={busy}>{busy ? "…" : editing ? y("update") : y("save")}</button>{editing && <button type="button" className="btn ghost" onClick={onCancel}>{y("cancel")}</button>}</div>
    </form>
  </Card>;
}
