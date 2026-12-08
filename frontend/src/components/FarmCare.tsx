import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import { Card, ErrorNote, fmtDateTime } from "./common";

interface Saved { id: string; status: string; created_at: string }
interface Row { id: string; answers: Record<string, unknown>; status: string; created_at: string }

function Choice({ value, onChange, options, label }: { value: string; onChange: (v: string) => void; options: [string, string][]; label: string }) {
  return (
    <fieldset className="fc-q"><legend>{label}</legend>
      <div className="fc-chips">{options.map(([k, text]) => <button type="button" key={k} className={`fc-chip${value === k ? " on" : ""}`} aria-pressed={value === k} onClick={() => onChange(value === k ? "" : k)}>{text}</button>)}</div>
    </fieldset>
  );
}

/** Posts a farmer observation. The success message is shown only after the server has confirmed the save. */
function useSubmit(farmId: string, onSaved: () => void) {
  const { t } = useT();
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(""); const [saved, setSaved] = useState<Saved | null>(null);
  const lock = useRef(false);
  const send = useCallback(async (answers: Record<string, unknown>): Promise<boolean> => {
    if (lock.current) return false;               // duplicate-submission guard
    lock.current = true; setBusy(true); setErr(""); setSaved(null);
    try {
      const r = await api<Saved>(`/farms/${farmId}/ground-reports`, { json: { answers } });
      setSaved(r); onSaved(); return true;
    } catch (e) { setErr((e as Error).message || t("rep.failed")); return false; }
    finally { lock.current = false; setBusy(false); }
  }, [farmId, onSaved, t]);
  return { busy, err, saved, send, clear: () => { setSaved(null); setErr(""); } };
}

export function EarlyCare({ farmId, onSaved }: { farmId: string; onSaved: () => void }) {
  const { t } = useT();
  const [a, setA] = useState({ water: "", growth: "", rain: "" });
  const [local, setLocal] = useState("");
  const s = useSubmit(farmId, onSaved);
  async function go() {
    setLocal("");
    if (!a.water && !a.growth && !a.rain) { setLocal(t("early.answer_one")); return; }
    const body: Record<string, unknown> = { kind: "early_care" };
    (Object.keys(a) as (keyof typeof a)[]).forEach((k) => { if (a[k]) body[k] = a[k]; });
    await s.send(body);
  }
  return (
    <>
      <Choice label={t("early.q_water")} value={a.water} onChange={(v) => setA({ ...a, water: v })} options={[["enough", t("early.w_yes")], ["low", t("early.w_low")], ["too_much", t("early.w_much")], ["unsure", t("early.unsure")]]} />
      <Choice label={t("early.q_growth")} value={a.growth} onChange={(v) => setA({ ...a, growth: v })} options={[["normal", t("early.g_normal")], ["slow", t("early.g_slow")], ["yellow", t("early.g_yellow")], ["unsure", t("early.unsure")]]} />
      <Choice label={t("early.q_rain")} value={a.rain} onChange={(v) => setA({ ...a, rain: v })} options={[["yes", t("early.r_yes")], ["no", t("early.r_no")], ["unsure", t("early.unsure")]]} />
      <ErrorNote msg={local || s.err} />
      {s.saved && <div className="note ok" role="status">{t("early.saved")}</div>}
      <div className="actions"><button type="button" className="btn primary" disabled={s.busy} onClick={go}>{s.busy ? t("rep.sending") : s.err ? t("rep.retry") : t("early.save")}</button></div>
    </>
  );
}

export function ReportCard({ farmId, refresh }: { farmId: string; refresh: number }) {
  const { t, lang } = useT();
  const [f, setF] = useState({ leaf: "", wilting: false, pests: false, disease: false, area: "", note: "" });
  const [local, setLocal] = useState("");
  const [rows, setRows] = useState<Row[] | null>(null); const [loadErr, setLoadErr] = useState("");
  const load = useCallback(() => { api<Row[]>(`/farms/${farmId}/ground-reports`).then((r) => { setRows(r); setLoadErr(""); }).catch((e) => setLoadErr((e as Error).message)); }, [farmId]);
  useEffect(load, [load, refresh]);
  const s = useSubmit(farmId, load);
  async function go() {
    setLocal("");
    const something = f.leaf === "yellow" || f.leaf === "brown" || f.wilting || f.pests || f.disease || f.note.trim();
    if (!something) { setLocal(t("rep.need_something")); return; }
    const body: Record<string, unknown> = { kind: "problem", wilting: f.wilting, pests: f.pests, disease: f.disease };
    if (f.leaf) body.leaf = f.leaf; if (f.area) body.area = f.area; if (f.note.trim()) body.note = f.note.trim();
    if (await s.send(body)) setF({ leaf: "", wilting: false, pests: false, disease: false, area: "", note: "" });
  }
  const tick = (k: "wilting" | "pests" | "disease", text: string) => <button type="button" key={k} className={`fc-chip${f[k] ? " on" : ""}`} aria-pressed={f[k]} onClick={() => setF({ ...f, [k]: !f[k] })}>{text}</button>;
  const problems = (a: Record<string, unknown>) => [a.leaf === "yellow" && t("rep.p_yellow"), a.leaf === "brown" && t("rep.p_brown"), a.wilting && t("rep.p_wilt"), a.pests && t("rep.p_pest"), a.disease && t("rep.p_disease"), a.water && t("early.q_water"), a.growth && t("early.q_growth"), a.note && `“${a.note}”`].filter(Boolean).join(" · ");
  return (
    <Card title={t("rep.title")}>
      <p className="muted small">{t("rep.intro")}</p>
      <Choice label={t("rep.q_leaf")} value={f.leaf} onChange={(v) => setF({ ...f, leaf: v })} options={[["green", t("rep.l_green")], ["yellow", t("rep.l_yellow")], ["brown", t("rep.l_brown")]]} />
      <fieldset className="fc-q"><legend>{t("rep.q_seen")}</legend><div className="fc-chips">{tick("wilting", t("rep.p_wilt"))}{tick("pests", t("rep.p_pest"))}{tick("disease", t("rep.p_disease"))}</div></fieldset>
      <Choice label={t("rep.q_where")} value={f.area} onChange={(v) => setF({ ...f, area: v })} options={[["entire", t("rep.a_entire")], ["section", t("rep.a_section")], ["water", t("rep.a_water")], ["unsure", t("early.unsure")]]} />
      <label className="field"><span>{t("rep.q_note")}</span><textarea rows={3} maxLength={500} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></label>
      <ErrorNote msg={local || s.err} />
      {s.saved && <div className="note ok" role="status"><b>{t("rep.done")}</b><br />{t("rep.id")}: {s.saved.id.slice(0, 8)} · {fmtDateTime(s.saved.created_at, lang)} · {t(`rep.status.${s.saved.status}`)}</div>}
      <div className="actions"><button type="button" className="btn primary" disabled={s.busy} onClick={go}>{s.busy ? t("rep.sending") : s.err ? t("rep.retry") : `${t("rep.send")} →`}</button></div>
      <p className="small muted">{t("rep.note_photo")}</p>
      <h4>{t("rep.history")}</h4>
      {loadErr ? <p className="small warn-t">{loadErr}</p> : rows === null ? <p className="muted small">…</p> : rows.length === 0 ? <p className="muted small">{t("rep.none")}</p> :
        <ul className="fc-hist">{rows.map((r) => <li key={r.id}><b>{fmtDateTime(r.created_at, lang)}</b> <span className="chip">{t(`rep.status.${r.status}`)}</span><br /><small className="muted">{(r.answers as { kind?: string }).kind === "early_care" ? `${t("early.title")}: ` : ""}{problems(r.answers) || "–"}</small></li>)}</ul>}
    </Card>
  );
}
