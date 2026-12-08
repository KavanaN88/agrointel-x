import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { useLoad } from "../../hooks";
import { canSpeak, speak, stopSpeaking } from "../../voice";
import { Card, ErrorNote, Spinner, fmtDate } from "../common";
import { FIELD_TESTS, useS, type SKey } from "./strings";

type Bi = { en: string; kn: string };
interface Item { code: string; category: string; text: Bi; check?: Bi | null; level?: string | null }
interface Report { suitable?: boolean; retake?: boolean; summary: Bi; observed: Item[]; possible: Item[]; next_steps: Bi[]; not_determined: { key: string; en: string; kn: string }[]; disclosure?: Bi;
  quality_warnings?: { code: string; text: string }[]; farmer_reported?: Item[]; note?: Bi; unanswered?: string[] }
interface ScanResult { saved: boolean; observation_id: string | null; report: Report }
interface Status { state: string; label?: string; label_kn?: string; hex?: string; value?: number; date?: string; source?: string; note?: string; visible?: string[]; values?: Record<string, { value: number; date: string; source: string }>; count?: number }
interface Overview { farm: { id: string; name: string; crop: string; area_ha: number }; status: Record<string, Status>; next_actions: { code: string; en: string; kn: string }[]; recent: Obs[] }
interface Obs { id: string; kind: "photo" | "field_questions"; observed_on: string; sampling_spot: string | null; quality_level: string | null; thumbnail?: string; analysis: { report?: { summary?: Bi }; note?: Bi } }
interface Cmp { earlier: Obs; later: Obs; comparable: boolean; caveats: { code: string; en: string; kn: string }[]; changes: { feature: string; en: string; kn: string }[]; suggest_field_check: boolean; note: Bi }

const today = () => new Date().toISOString().slice(0, 10);
const SRC: Record<string, Bi> = { laboratory: { en: "laboratory", kn: "ಪ್ರಯೋಗಾಲಯ" }, sensor: { en: "sensor", kn: "ಸೆನ್ಸರ್" }, field_observation: { en: "entered by you", kn: "ನೀವು ನಮೂದಿಸಿದ್ದು" }, photo: { en: "photo", kn: "ಫೋಟೋ" }, farmer_reported: { en: "reported by you", kn: "ನೀವು ತಿಳಿಸಿದ್ದು" } };

/** Reads a result aloud, in the page language. Says so when the device has no voice instead of staying silent. */
function Listen({ text }: { text: string }) {
  const { s, lang } = useS(); const [on, setOn] = useState(false); const [msg, setMsg] = useState("");
  useEffect(() => () => stopSpeaking(), []);
  if (!canSpeak()) return null;
  const go = () => { if (on) { stopSpeaking(); setOn(false); return; } const r = speak(text, lang); if (r === "ok") { setOn(true); setMsg(""); setTimeout(() => setOn(false), Math.min(60000, text.length * 90)); } else setMsg(s("noVoice")); };
  return <span><button type="button" className="btn ghost sm" onClick={go} aria-pressed={on}>{on ? "■ " + s("stop") : "🔊 " + s("listen")}</button>{msg && <small role="status"> {msg}</small>}</span>;
}

/* ---------------------------------------------------------------- Overview */
export function Overview({ farmId, go, setExpert }: { farmId: string; go: (tab: string) => void; setExpert: () => void }) {
  const { s, lang } = useS(); const o = useLoad<Overview>(`/soil/overview?farm_id=${farmId}`);
  if (o.loading) return <Spinner />;
  if (o.error || !o.data) return <div className="note error" role="alert">{o.error} <button className="btn ghost sm" onClick={o.reload}>{s("retry")}</button></div>;
  const d = o.data;
  const row = (k: string, label: SKey): React.ReactNode => {
    const st = d.status[k]; const state = st?.state ?? "not_measured";
    let val: React.ReactNode = null;
    if (k === "soil_colour" && st.label) val = <><i className="sl-sw" style={{ background: st.hex }} />{lang === "kn" ? st.label_kn || st.label : st.label}</>;
    else if (k === "surface" && st.visible) val = st.visible.length ? st.visible.map((v) => s(("f_" + v) as SKey)).join(", ") : s("st_observed");
    else if (k === "nutrients" && st.values) val = Object.entries(st.values).map(([n, v]) => `${n} ${v.value}`).join(" · ");
    else if (st?.value != null) val = String(st.value);
    else if (k === "soil_tests") val = String(st.count ?? 0);
    const NOTE: Record<string, SKey> = { visual_condition: "n_visual", moisture: "n_moisture", ph: "n_ph", nutrients: "n_nutrients", salinity: "n_salinity" };
    const note = state === "not_measured" ? (k === "visual_condition" || k === "soil_colour" || k === "surface" ? s("n_scan") : NOTE[k] ? s(NOTE[k]) : "") : k === "salinity" ? s("n_salt_reported") : k === "visual_condition" ? s("n_visual") : "";
    const src = st?.source ? SRC[st.source]?.[lang] : null;
    return <li key={k} className={"sl-st " + state}><div><b>{s(label)}</b><span className={"sl-badge " + state}>{s(("st_" + state) as SKey)}</span></div>
      <p>{val ?? note}{val != null && (src || st?.date) ? <small> · {[src, st?.date && fmtDate(st.date, lang)].filter(Boolean).join(" · ")}</small> : null}</p></li>;
  };
  const acts: { k: string; icon: string; t: SKey; dd: SKey; on: () => void; to?: string }[] = [
    { k: "scan", icon: "📷", t: "aScan", dd: "aScanD", on: () => go("scan") }, { k: "test", icon: "🧪", t: "aTest", dd: "aTestD", on: () => go("test") },
    { k: "crops", icon: "🌾", t: "aCrops", dd: "aCropsD", on: () => 0, to: "/app/soil-color" }, { k: "ask", icon: "💬", t: "aAsk", dd: "aAskD", on: () => 0, to: "/app/assistant" }];
  return <>
    <Card title={s("farm")}><dl className="pf-kv"><dt>{s("farm")}</dt><dd>{d.farm.name}</dd><dt>{s("crop")}</dt><dd>{d.farm.crop}</dd><dt>{s("area")}</dt><dd>{Number(d.farm.area_ha).toFixed(1)} ha</dd></dl></Card>
    <h2 className="sl-h">{s("what")}</h2>
    <div className="sl-actions">{acts.map((a) => a.to
      ? <Link key={a.k} to={a.to} className="sl-act"><span aria-hidden>{a.icon}</span><b>{s(a.t)}</b><small>{s(a.dd)}</small></Link>
      : <button key={a.k} type="button" className="sl-act" onClick={a.on}><span aria-hidden>{a.icon}</span><b>{s(a.t)}</b><small>{s(a.dd)}</small></button>)}</div>
    <Card title={s("summary")}><ul className="sl-grid">{row("visual_condition", "visual")}{row("soil_colour", "colour")}{row("surface", "surface")}{row("moisture", "moisture")}{row("ph", "ph")}{row("nutrients", "nutrients")}{row("salinity", "salinity")}{row("soil_tests", "tests")}</ul>
      <p className="pf-sub">{s("neverZero")}</p></Card>
    <div className="pf-two">
      <Card title={s("next")}>{d.next_actions.length ? <ol className="sl-next">{d.next_actions.map((a) => <li key={a.code}>{a[lang]}</li>)}</ol> : <p className="pf-missing">{s("none")}</p>}</Card>
      <Card title={s("recent")}>{d.recent.length ? <ul className="sl-recent">{d.recent.map((r) => <li key={r.id}><b>{fmtDate(r.observed_on, lang)}</b> · {r.kind === "photo" ? s("photoKind") : s("qKind")}<p>{(r.analysis.report?.summary ?? r.analysis.note)?.[lang]}</p></li>)}</ul> : <p className="pf-missing">{s("none")}</p>}
        <button type="button" className="btn ghost sm" onClick={() => go("monitor")}>{s("tMonitor")} →</button></Card>
    </div>
    <p className="pf-sub"><button type="button" className="btn ghost sm" onClick={setExpert}>{s("expert")}</button></p>
  </>;
}

/* ---------------------------------------------------------------- Report (shared by scan + questions) */
export function ReportView({ r, expert }: { r: Report; expert?: boolean }) {
  const { s, lang } = useS();
  const read = [r.summary[lang], ...r.next_steps.map((x) => x[lang])].join(". ");
  return <div className="sl-report">
    <div className="sl-summary"><p>{r.summary[lang]}</p><Listen text={read} /></div>
    {r.observed.length > 0 && <section><h3 className="sl-b observed">{s("observed")}</h3><ul>{r.observed.map((i) => <li key={i.code}>{i.text[lang]}</li>)}</ul></section>}
    {(r.farmer_reported?.length ?? 0) > 0 && <section><h3 className="sl-b">{s("yourAnswers")}</h3><ul>{r.farmer_reported!.map((i) => <li key={i.code}>{i.text[lang]}</li>)}</ul></section>}
    {r.possible.length > 0 && <section><h3 className="sl-b possible">{s("possible")}</h3><ul>{r.possible.map((i) => <li key={i.code}>{i.text[lang]}{i.check && <small className="sl-check"> {s("check")} {i.check[lang]}</small>}</li>)}</ul></section>}
    <section><h3 className="sl-b measured">{s("measured")}</h3><p className="pf-sub">{s("noMeasured")}</p></section>
    <section><h3>{s("cannot")}</h3><ul className="sl-cannot">{r.not_determined.map((n) => <li key={n.key}>{n[lang]}</li>)}</ul></section>
    {r.next_steps.length > 0 && <section><h3>{s("next")}</h3><ol>{r.next_steps.map((x, i) => <li key={i}>{x[lang]}</li>)}</ol></section>}
    {expert && r.quality_warnings && r.quality_warnings.length > 0 && <section><ul>{r.quality_warnings.map((w) => <li key={w.code}><small>{w.text}</small></li>)}</ul></section>}
    <p className="pf-sub sl-proto">{r.disclosure ? r.disclosure[lang] : s("prototype")}</p>
  </div>;
}

/* ---------------------------------------------------------------- Scanner */
export function Scanner({ farmId, expert, onSaved }: { farmId: string; expert: boolean; onSaved: () => void }) {
  const { s } = useS();
  const [file, setFile] = useState<File | null>(null); const [url, setUrl] = useState(""); const [spot, setSpot] = useState(""); const [date, setDate] = useState(today()); const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(""); const [res, setRes] = useState<ScanResult | null>(null);
  const lock = useRef(false); const pick = useRef<HTMLInputElement>(null); const cam = useRef<HTMLInputElement>(null);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  const choose = (f?: File) => { if (!f) return; setRes(null); setErr(""); setFile(f); setUrl(URL.createObjectURL(f)); };
  const reset = () => { setFile(null); setUrl(""); setRes(null); setErr(""); if (pick.current) pick.current.value = ""; if (cam.current) cam.current.value = ""; };
  const run = async () => {
    if (!file || lock.current) return; lock.current = true; setBusy(true); setErr(""); setRes(null);
    const fd = new FormData(); fd.append("file", file); fd.append("farm_id", farmId); fd.append("sample_date", date); if (spot.trim()) fd.append("sampling_spot", spot.trim()); if (notes.trim()) fd.append("notes", notes.trim());
    try { const r = await api<ScanResult>("/soil/scan", { method: "POST", body: fd }); setRes(r); if (r.saved) onSaved(); } catch (e) { setErr((e as Error).message); } finally { lock.current = false; setBusy(false); }
  };
  return <>
    <Card title={s("guide")}><ul className="sl-guide"><li>{s("g1")}</li><li>{s("g2")}</li><li>{s("g3")}</li><li>{s("g4")}</li></ul></Card>
    <Card title={s("tScan")}>
      <div className="sl-cap">
        {url ? <img className="sl-prev" src={url} alt="" /> : <div className="sl-drop"><span aria-hidden>📷</span></div>}
        <div className="sl-capbtn">
          <label className="btn primary">{s("take")}<input ref={cam} type="file" accept="image/jpeg,image/png,image/webp" capture="environment" hidden onChange={(e) => choose(e.target.files?.[0])} /></label>
          <label className="btn">{s("choose")}<input ref={pick} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={(e) => choose(e.target.files?.[0])} /></label>
          {file && <button type="button" className="btn ghost" onClick={reset}>{s("retake")}</button>}
          <small>JPG, PNG, WebP</small>
        </div>
      </div>
      <div className="pf-row"><label className="pf-lbl">{s("date")}<input type="date" max={today()} value={date} onChange={(e) => setDate(e.target.value)} /></label><label className="pf-lbl">{s("spot")}<input maxLength={120} value={spot} onChange={(e) => setSpot(e.target.value)} /></label></div>
      <label className="pf-lbl">{s("notes")}<input maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      <ErrorNote msg={err} />
      <button type="button" className="btn primary" disabled={!file || busy} onClick={run}>{busy ? s("busy") : s("analyse")}</button>
    </Card>
    {res && <Card title={res.report.retake ? s("notSaved") : s("tScan")}>
      {res.report.retake
        ? <div className="note error" role="alert"><LangText b={res.report.summary} />{res.report.quality_warnings && <ul>{res.report.quality_warnings.map((w) => <li key={w.code}>{w.text}</li>)}</ul>}</div>
        : <><div className="note ok" role="status">{s("saved")}</div><ReportView r={res.report} expert={expert} /></>}
    </Card>}
  </>;
}
function LangText({ b }: { b: Bi }) { const { lang } = useS(); return <p>{b[lang]}</p>; }

/* ---------------------------------------------------------------- Soil testing (paths A, B, C) */
interface Qs { questions: { key: string; en: string; kn: string }[] }
export function Testing({ farmId, goAdvanced, onSaved }: { farmId: string; goAdvanced: () => void; onSaved: () => void }) {
  const { s, lang } = useS(); const qs = useLoad<Qs>("/soil/questions");
  const [a, setA] = useState<Record<string, string>>({}); const [busy, setBusy] = useState(false); const [err, setErr] = useState(""); const [rep, setRep] = useState<Report | null>(null); const lock = useRef(false);
  const save = async () => {
    if (lock.current) return; lock.current = true; setBusy(true); setErr("");
    try { const r = await api<{ report: Report }>("/soil/field-assessment", { json: { farm_id: farmId, answers: a } }); setRep(r.report); onSaved(); } catch (e) { setErr((e as Error).message); } finally { lock.current = false; setBusy(false); }
  };
  const chips = (k: string, opts: [string, SKey][]) => <div className="sl-chips" role="radiogroup">{opts.map(([v, l]) => <button key={v} type="button" role="radio" aria-checked={a[k] === v} className={"sl-chip" + (a[k] === v ? " on" : "")} onClick={() => setA({ ...a, [k]: v })}>{s(l)}</button>)}</div>;
  return <>
    <Card title={s("qTitle")}>
      <p className="pf-sub">{s("qSub")}</p>
      {qs.loading && <Spinner />}
      {qs.data?.questions.map((q) => <div key={q.key} className="sl-q"><p><b>{q[lang as "en" | "kn"]}</b> <Listen text={q[lang as "en" | "kn"]} /></p>{chips(q.key, [["yes", "yes"], ["no", "no"], ["unsure", "unsure"]])}</div>)}
      <div className="sl-q"><p><b>{s("feel")}</b></p>{chips("texture_feel", [["sandy", "sandy"], ["sticky", "sticky"], ["neither", "neither"], ["unsure", "unsure"]])}</div>
      <ErrorNote msg={err} />
      <button type="button" className="btn primary" disabled={busy || Object.keys(a).length === 0} onClick={save}>{busy ? "…" : s("submitQ")}</button>
      {rep && <div className="sl-after"><div className="note ok" role="status">{s("saved")}</div><ReportView r={{ ...rep, summary: rep.note as Bi, observed: [] }} /></div>}
    </Card>
    <Card title={s("pathB")}><p className="pf-sub">{s("pathBsub")}</p>
      {FIELD_TESTS.map((t) => <details key={t.id} className="sl-test"><summary>{t.title[lang]}</summary><p><b>{s("need")}:</b> {t.need[lang]}</p><ol>{t.steps.map((x, i) => <li key={i}>{x[lang]}</li>)}</ol><p><b>{s("limits")}:</b> {t.limits[lang]}</p><Listen text={[t.title[lang], t.need[lang], ...t.steps.map((x) => x[lang]), t.limits[lang]].join(". ")} /></details>)}
    </Card>
    <Card title={s("pathC")}><p>{s("pathCtxt")}</p><button type="button" className="btn" onClick={goAdvanced}>{s("openAdv")}</button></Card>
  </>;
}

/* ---------------------------------------------------------------- Monitoring */
export function Monitor({ farmId, reloadKey }: { farmId: string; reloadKey: number }) {
  const { s, lang } = useS(); const o = useLoad<Obs[]>(`/soil/observations?farm_id=${farmId}&k=${reloadKey}`, { validate: Array.isArray });
  const [sel, setSel] = useState<string[]>([]); const [cmp, setCmp] = useState<Cmp | null>(null); const [err, setErr] = useState("");
  const toggle = (id: string) => { setCmp(null); setSel((p) => p.includes(id) ? p.filter((x) => x !== id) : p.length >= 2 ? [p[1], id] : [...p, id]); };
  const run = async () => { setErr(""); try { setCmp(await api<Cmp>(`/soil/observations/compare?a=${sel[0]}&b=${sel[1]}`)); } catch (e) { setErr((e as Error).message); } };
  const del = async (id: string) => { if (!window.confirm(s("confirmDel"))) return; try { await api(`/soil/observations/${id}`, { method: "DELETE" }); setSel((p) => p.filter((x) => x !== id)); setCmp(null); o.reload(); } catch (e) { setErr((e as Error).message); } };
  if (o.loading) return <Spinner />;
  if (o.error) return <div className="note error" role="alert">{o.error}</div>;
  const photos = (o.data ?? []).filter((x) => x.kind === "photo");
  return <>
    <Card title={s("history")}>
      {!o.data?.length ? <p className="pf-missing">{s("none")}</p> : <ul className="sl-hist">{o.data.map((r) => <li key={r.id}>
        {r.kind === "photo" && <input type="checkbox" checked={sel.includes(r.id)} onChange={() => toggle(r.id)} aria-label={fmtDate(r.observed_on, lang)} />}
        {r.thumbnail ? <img src={r.thumbnail} alt="" /> : <span className="sl-nothumb" aria-hidden>?</span>}
        <div><b>{fmtDate(r.observed_on, lang)}</b> · {r.kind === "photo" ? s("photoKind") : s("qKind")}{r.sampling_spot ? ` · ${r.sampling_spot}` : ""}<p>{(r.analysis.report?.summary ?? r.analysis.note)?.[lang]}</p></div>
        <button type="button" className="btn ghost sm" onClick={() => del(r.id)} aria-label={s("del")}>✕</button></li>)}</ul>}
      {photos.length >= 2 && <div className="pf-row"><span className="pf-sub">{s("pickTwo")}</span><button type="button" className="btn primary" disabled={sel.length !== 2} onClick={run}>{s("compare")}</button></div>}
      <ErrorNote msg={err} />
    </Card>
    {cmp && <Card title={s("compare")}>
      <div className="sl-pair">{[cmp.earlier, cmp.later].map((r) => <figure key={r.id}>{r.thumbnail && <img src={r.thumbnail} alt="" />}<figcaption>{fmtDate(r.observed_on, lang)}</figcaption></figure>)}</div>
      {cmp.caveats.length > 0 && <div className="note warn"><b>{s("caveats")}</b><ul>{cmp.caveats.map((c) => <li key={c.code}>{c[lang]}</li>)}</ul></div>}
      <h3>{s("changes")}</h3>{cmp.changes.length ? <ul>{cmp.changes.map((c) => <li key={c.feature}>{c[lang]}</li>)}</ul> : <p>{s("noChange")}</p>}
      {cmp.suggest_field_check && <div className="note info">{s("fieldCheck")}</div>}
      <p className="pf-sub">{cmp.note[lang]}</p></Card>}
  </>;
}
