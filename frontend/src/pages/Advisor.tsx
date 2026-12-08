import { useRef, useState } from "react";
import { api, download } from "../api";
import { useLoad } from "../hooks";
import { useT } from "../i18n";
import type { FarmSummary } from "../types";
import { Card, Spinner } from "../components/common";
import { FarmPage, useFarmPick } from "../components/premium/FarmPicker";
import { canSpeak, speak, stopSpeaking } from "../voice";

type Bi = { en: string; kn: string };
interface Evidence { type: string; confidence: string; source: string }
interface AdvCard { key: string; title: Bi; status: string; text: Bi; evidence: Evidence; action: Bi | null }
interface Irrigation { status: string; etc_mm?: number; kc?: number; et0_mm?: number; effective_rain_mm?: number; net_need_mm?: number; litres?: number | null; efficiency?: number | null; confidence: string; assumptions: Record<string, string | boolean> }
interface Advice {
  farm: { name: string; crop_type: string; stage: string; days_after_planting: number }; status: string; headline: Bi;
  summary: { where: Bi; why: Bi[]; what_to_do: Bi[]; what_next: Bi }; cards: AdvCard[]; irrigation: Irrigation; data_gaps: string[]; disclaimer: Bi;
}

export default function Advisor() {
  const { t } = useT(); const p = useFarmPick();
  return <FarmPage title={t("nav.advisor")} sub={t("adv.sub")} p={p}>{(f) => <Body key={f.id} farm={f} />}</FarmPage>;
}

function Body({ farm }: { farm: FarmSummary }) {
  const { t, lang } = useT();
  const L = lang === "kn" ? "kn" : "en";
  const a = useLoad<Advice>(`/farms/${farm.id}/advisor`, { refreshMs: 600000 });
  const [msg, setMsg] = useState(""); const [speaking, setSpeaking] = useState(false);
  if (a.loading) return <Spinner />;
  if (a.error) return <div className="note error" role="alert">{a.error} <button className="btn ghost sm" onClick={a.reload}>{t("pf.retry")}</button></div>;
  const d = a.data; if (!d) return null;
  const script = [d.headline[L], d.summary.where[L], ...d.summary.why.map((x) => x[L]), ...d.summary.what_to_do.map((x) => x[L]), d.summary.what_next[L]].join(". ");
  const toggle = () => {
    if (speaking) { stopSpeaking(); setSpeaking(false); return; }
    const r = speak(script, L); setMsg(r === "ok" ? "" : t(r === "no_voice" ? "adv.no_voice" : "adv.no_speech"));
    if (r === "ok") { setSpeaking(true); const iv = window.setInterval(() => { if (!window.speechSynthesis.speaking) { setSpeaking(false); window.clearInterval(iv); } }, 500); }
  };
  const sec = (k: string, body: React.ReactNode) => <div className="adv-sec"><h3>{t(k)}</h3>{body}</div>;
  return (
    <>
      <div className={`adv-hero ${d.status}`}>
        <div><small>{farm.name} · {d.farm.crop_type} · {d.farm.stage}</small><h2>{d.headline[L]}</h2></div>
        <div className="adv-tools">
          {canSpeak() && <button className="btn primary" onClick={toggle} aria-pressed={speaking}>🔊 {speaking ? t("adv.stop") : t("adv.listen")}</button>}
          <button className="btn ghost" onClick={() => download(`/farms/${farm.id}/report.pdf`, `farm-report-${farm.name}.pdf`).catch((e) => setMsg((e as Error).message))}>⬇ {t("adv.pdf")}</button>
          <button className="btn ghost" onClick={a.reload}>↻ {t("adv.refresh")}</button>
        </div>
      </div>
      {msg && <div className="note warn" role="status">{msg}</div>}
      <div className="adv-grid">
        {sec("adv.where", <p>{d.summary.where[L]}</p>)}
        {sec("adv.why", <ul>{d.summary.why.map((x, i) => <li key={i}>{x[L]}</li>)}</ul>)}
        {sec("adv.todo", <ul>{d.summary.what_to_do.map((x, i) => <li key={i}>{x[L]}</li>)}</ul>)}
        {sec("adv.next", <p>{d.summary.what_next[L]}</p>)}
      </div>
      <Card title={t("adv.cards")}>
        <div className="adv-cards">{d.cards.map((c) => (
          <div key={c.key} className={`adv-card ${c.status}`}>
            <div className="adv-card-h"><b>{c.title[L]}</b><span className={`adv-pill ${c.status}`}>{t(`adv.st.${c.status}`)}</span></div>
            <p>{c.text[L]}</p>
            <div className="adv-ev"><span>{t(`adv.ev.${c.evidence.type}`)}</span><span>{t("adv.conf")}: {t(`adv.conf.${c.evidence.confidence}`)}</span></div>
          </div>))}</div>
        {d.data_gaps.length > 0 && <p className="pf-note">{t("adv.gaps")}: {d.data_gaps.map((k) => t(`adv.gap.${k}`)).join(", ")}</p>}
      </Card>
      {d.irrigation.status === "ok" && (
        <Card title={t("adv.irr")}>
          <dl className="pf-kv"><dt>Kc</dt><dd>{d.irrigation.kc}</dd><dt>ET₀</dt><dd>{d.irrigation.et0_mm} mm</dd><dt>ETc (Kc × ET₀)</dt><dd>{d.irrigation.etc_mm} mm</dd>
            <dt>{t("pf.rain7")}</dt><dd>{d.irrigation.effective_rain_mm} mm</dd><dt>Net</dt><dd><b>{d.irrigation.net_need_mm} mm</b></dd>
            {d.irrigation.litres != null && <><dt>Litres</dt><dd>{d.irrigation.litres.toLocaleString()}</dd></>}</dl>
          <p className="pf-note">{String(d.irrigation.assumptions.kc)}. {String(d.irrigation.assumptions.effective_rain)}.</p>
        </Card>)}
      <div className="pf-two"><Sensors farmId={farm.id} onChange={a.reload} /><Photo farmId={farm.id} onChange={a.reload} /></div>
      <p className="pf-note">{d.disclaimer[L]}</p>
    </>
  );
}

function Sensors({ farmId, onChange }: { farmId: string; onChange: () => void }) {
  const { t, lang } = useT();
  const list = useLoad<{ id: string; name: string; last_seen_at: string | null }[]>(`/farms/${farmId}/sensors`);
  const [name, setName] = useState(""); const [token, setToken] = useState(""); const [err, setErr] = useState("");
  const add = async () => {
    setErr("");
    try { const r = await api<{ token: string }>(`/farms/${farmId}/sensors`, { json: { name } }); setToken(r.token); setName(""); list.reload(); onChange(); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <Card title={t("adv.sensors")}>
      <p className="pf-sub">{t("adv.sensor_help")}</p>
      {(list.data ?? []).length === 0 ? <p className="pf-note">{t("adv.sensor_none")}</p> :
        <ul className="pf-points">{list.data!.map((s) => <li key={s.id}>{s.name} — {t("adv.sensor_last")}: {s.last_seen_at ? new Date(s.last_seen_at).toLocaleString(lang === "kn" ? "kn-IN" : undefined) : t("adv.sensor_never")}</li>)}</ul>}
      <div className="adv-row"><input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("adv.sensor_name")} aria-label={t("adv.sensor_name")} maxLength={60} />
        <button className="btn" disabled={name.trim().length < 2} onClick={add}>{t("adv.sensor_add")}</button></div>
      {token && <div className="note info"><b>{t("adv.sensor_token")}</b><code className="adv-token">{token}</code></div>}
      {err && <div className="note error" role="alert">{err}</div>}
    </Card>
  );
}

interface PhotoRes { status: string; indicators?: { green_pct: number; yellow_pct: number; brown_pct: number; dark_spot_pct_of_image: number }; note?: { en: string; kn: string } }
function Photo({ farmId, onChange }: { farmId: string; onChange: () => void }) {
  const { t, lang } = useT(); const L = lang === "kn" ? "kn" : "en";
  const ref = useRef<HTMLInputElement>(null);
  const [res, setRes] = useState<PhotoRes | null>(null); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const send = async () => {
    const f = ref.current?.files?.[0]; if (!f) return;
    setBusy(true); setErr("");
    try { const fd = new FormData(); fd.append("file", f); setRes(await api<PhotoRes>(`/farms/${farmId}/crop-photo`, { method: "POST", body: fd })); onChange(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const i = res?.indicators;
  return (
    <Card title={t("adv.photo")}>
      <p className="pf-sub">{t("adv.photo_help")}</p>
      <div className="adv-row"><input ref={ref} type="file" accept="image/*" capture="environment" aria-label={t("adv.photo")} /><button className="btn" disabled={busy} onClick={send}>{t("adv.photo_go")}</button></div>
      {err && <div className="note error" role="alert">{err}</div>}
      {res && res.note && <div className="note info">{res.note[L]}</div>}
      {i && <dl className="pf-kv"><dt>{t("adv.photo_g")}</dt><dd>{i.green_pct}%</dd><dt>{t("adv.photo_y")}</dt><dd>{i.yellow_pct}%</dd><dt>{t("adv.photo_b")}</dt><dd>{i.brown_pct}%</dd><dt>{t("adv.photo_d")}</dt><dd>{i.dark_spot_pct_of_image}%</dd></dl>}
    </Card>
  );
}
