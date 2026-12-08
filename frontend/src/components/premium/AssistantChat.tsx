import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { useT } from "../../i18n";
import type { FarmSummary } from "../../types";
import { canListen, canSpeak, listen, speak } from "../../voice";

interface Msg { who: "me" | "bot"; text: string; ask?: string[]; err?: boolean }
interface Status { mode: string; llm_rephrase: boolean; note: string }
const SUGG = ["pf.ai.s1", "pf.ai.s2", "pf.ai.s3", "pf.ai.s4", "pf.ai.s5", "pf.ai.s6"];

/** Chat with the farmer-interaction agent (/api/assistant/ask). Answers come from the user's stored data by rules;
 *  the status line says whether an optional LLM rephrases them. If the API is down the input is disabled and says why. */
export default function AssistantChat({ farmId: fixed, compact = false }: { farmId?: string; compact?: boolean }) {
  const { t, lang } = useT(); const { user } = useAuth();
  const key = `agri.chat.${user?.id ?? "anon"}`;
  const [farms, setFarms] = useState<FarmSummary[]>([]); const [farmId, setFarmId] = useState(fixed ?? "");
  const [msgs, setMsgs] = useState<Msg[]>(() => { try { return JSON.parse(sessionStorage.getItem(key) ?? "[]"); } catch { return []; } });
  const [q, setQ] = useState(""); const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<Status | null>(null); const [down, setDown] = useState("");
  const [voiceMsg, setVoiceMsg] = useState(""); const [mic, setMic] = useState(false);
  const end = useRef<HTMLDivElement>(null); const last = useRef("");
  useEffect(() => { api<Status>("/assistant/status").then(setStatus).catch((e) => setDown((e as Error).message || "unreachable")); api<FarmSummary[]>("/farms").then((f) => { setFarms(f); if (!fixed && f.length === 1) setFarmId(f[0].id); }).catch(() => {}); }, [fixed]);
  useEffect(() => { try { sessionStorage.setItem(key, JSON.stringify(msgs.slice(-40))); } catch { /* storage unavailable */ } end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [msgs, key]);
  const ask = async (text: string) => {
    const s = text.trim(); if (s.length < 2 || busy) return;
    last.current = s; setBusy(true); setQ(""); setMsgs((m) => [...m.filter((x) => !x.err), { who: "me", text: s }]);
    try { const r = await api<{ answer: string; ask: string[] }>("/assistant/ask", { json: { question: s, farm_id: farmId || undefined, lang } }); setMsgs((m) => [...m, { who: "bot", text: r.answer, ask: r.ask }]); }
    catch (e) { setMsgs((m) => [...m, { who: "bot", text: (e as Error).message || t("pf.ai.err"), err: true }]); }
    finally { setBusy(false); }
  };
  const hear = async () => {
    setVoiceMsg(""); setMic(true);
    try { const text = await listen(lang); setQ(text); await ask(text); }
    catch (e) { const m = (e as Error).message; setVoiceMsg(m === "unsupported" || m === "language-not-supported" ? t("adv.mic_lang") : t("adv.mic_err", { e: m })); }
    finally { setMic(false); }
  };
  const say = (text: string) => { const r = speak(text, lang); setVoiceMsg(r === "ok" ? "" : t(r === "no_voice" ? "adv.no_voice" : "adv.no_speech")); };
  const name = farms.find((f) => f.id === farmId)?.name;
  return (
    <div className={`pf-chat ${compact ? "compact" : ""}`}>
      <div className="pf-chat-head">
        <span className="pf-leaf" aria-hidden>🌿</span>
        <div><b>{t("pf.ai.title")}</b><small>{down ? t("pf.ai.down") : status ? `${t("pf.ai.mode")}${status.llm_rephrase ? ` · ${t("pf.ai.llm_on")}` : ` · ${t("pf.ai.llm_off")}`}` : "…"}</small></div>
        {!fixed && farms.length > 1 && <select value={farmId} onChange={(e) => setFarmId(e.target.value)} aria-label={t("dash.pick_farm")}><option value="">{t("pf.ai.pick")}</option>{farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>}
        {msgs.length > 0 && <button type="button" className="pf-clear" onClick={() => setMsgs([])}>{t("pf.ai.clear")}</button>}
      </div>
      {down && <div className="pf-setup" role="alert"><b>{t("pf.ai.setup")}</b><p>{t("pf.ai.setup_d")}</p><code>python -m uvicorn app.main:app --port 8000</code></div>}
      {!down && status && !status.llm_rephrase && <p className="pf-note">{t("pf.ai.rules_note")}</p>}
      <div className="pf-chat-log" aria-live="polite" role="log">
        {msgs.length === 0 && <p className="pf-sub">{name ? t("pf.ai.ctx", { name }) : t("pf.ai.hello")}</p>}
        {msgs.map((m, i) => <div key={i} className={`pf-msg ${m.who} ${m.err ? "err" : ""}`}><p>{m.text}{m.who === "bot" && !m.err && canSpeak() && <button type="button" className="pf-spk" onClick={() => say(m.text)} aria-label={t("adv.speak_answer")} title={t("adv.speak_answer")}>🔊</button>}</p>{m.ask && m.ask.length > 0 && <ul>{m.ask.map((a) => <li key={a}>{a}</li>)}</ul>}{m.err && <button type="button" onClick={() => ask(last.current)}>{t("pf.retry")}</button>}</div>)}
        {busy && <div className="pf-msg bot" aria-label={t("pf.ai.thinking")}><p className="pf-dots"><i /><i /><i /></p></div>}
        <div ref={end} />
      </div>
      <div className="pf-chips">{SUGG.map((k) => <button key={k} type="button" disabled={busy || !!down} onClick={() => ask(t(k))}>{t(k)}</button>)}</div>
      <form className="pf-chat-in" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <input value={q} maxLength={500} onChange={(e) => setQ(e.target.value)} placeholder={t("bot.ph")} aria-label={t("bot.ph")} disabled={!!down} />
        {canListen() && <button type="button" className={`pf-mic ${mic ? "on" : ""}`} onClick={hear} disabled={mic || busy || !!down} aria-label={t("adv.mic")} title={mic ? t("adv.mic_listening") : t("adv.mic")}>🎤</button>}
        <button className="pf-btn primary" disabled={busy || !!down || q.trim().length < 2}>{t("bot.send")}</button>
      </form>
      {voiceMsg && <p className="pf-note" role="status">{voiceMsg}</p>}
      {farms.length === 0 && !down && <p className="pf-note"><Link to="/app/farms/new" className="pf-link">{t("dash.add_farm")}</Link> — {t("pf.ai.need_farm")}</p>}
    </div>
  );
}
