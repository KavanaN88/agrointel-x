import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api";
import AssistantHeader from "../components/assistant/AssistantHeader";
import ChatMessage from "../components/assistant/ChatMessage";
import ConversationSidebar from "../components/assistant/ConversationSidebar";
import MessageComposer from "../components/assistant/MessageComposer";
import { useA, sOf, type SKey } from "../components/assistant/strings";
import type { AiStatus, Attach, Lang, Prefs } from "../components/assistant/types";
import { useChat, type Reply } from "../components/assistant/useChat";
import { useSpeech } from "../components/assistant/useSpeech";
import { browserCanListen, canRecord, useVoiceInput } from "../components/assistant/useVoiceInput";
import VoiceConversationMode from "../components/assistant/VoiceConversationMode";
import { useT } from "../i18n";
import type { FarmSummary } from "../types";
import "../components/assistant/assistant.css";

const FARM_KEY = "agri.as.farm";
const rd = (k: string) => { try { return localStorage.getItem(k) ?? ""; } catch { return ""; } };
const wr = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } };
const SUGG: SKey[] = ["q1", "q2", "q3", "q4", "q5", "q6"];

/** Voice-first, multilingual assistant. Every answer is labelled: from your farm records, general knowledge from an AI model, or "no model connected". */
export default function AssistantPage() {
  const a = useA(); const { lang, setLang } = useT(); const loc = useLocation(); const nav = useNavigate();
  const [status, setStatus] = useState<AiStatus | null | false>(null); const [farms, setFarms] = useState<FarmSummary[]>([]);
  const [farmId, setFarmId] = useState(() => new URLSearchParams(window.location.search).get("farm") ?? rd(FARM_KEY));
  const [prefs, setPrefsS] = useState<Prefs>({ speak_replies: false, voice_name: null, language: lang });
  const [value, setValue] = useState(""); const [attach, setAttach] = useState<Attach[]>([]); const [kind, setKind] = useState("crop");
  const [side, setSide] = useState(false); const [hf, setHf] = useState(() => new URLSearchParams(window.location.search).get("voice") === "1"); const [notice, setNotice] = useState("");
  const [focusKey, setFocusKey] = useState(0); const [syncKey, setSyncKey] = useState("0"); const fromVoice = useRef(false);
  const hfReply = useRef<((r: Reply) => void) | null>(null); const speech = useSpeech(prefs.voice_name);
  const log = useRef<HTMLDivElement>(null); const stick = useRef(true);

  const onReply = useCallback((r: Reply) => {
    setSyncKey(String(Date.now()));
    if (hfReply.current) return hfReply.current(r);
    if (prefs.speak_replies) { const res = speech.speak(r.id, r.text, r.lang); if (res === "no_voice") setNotice(a("noVoice")); }
  }, [prefs.speak_replies, speech, a]);
  const chat = useChat(farmId, lang, onReply);

  useEffect(() => {
    api<AiStatus>("/chatbot/ai/status").then(setStatus).catch(() => setStatus(false));
    api<FarmSummary[]>("/farms").then((f) => { setFarms(f); setFarmId((cur) => (cur && f.some((x) => x.id === cur) ? cur : f.length === 1 ? f[0].id : "")); }).catch(() => setFarms([]));
    api<Prefs>("/chatbot/prefs").then((p) => setPrefsS(p)).catch(() => undefined);
  }, []);
  useEffect(() => { wr(FARM_KEY, farmId); }, [farmId]);
  useEffect(() => { const c = new URLSearchParams(loc.search).get("c"); if (c) { void chat.load(c); nav("/app/assistant", { replace: true }); } }, [loc.search]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const el = log.current; if (el && stick.current && chat.msgs.length) el.scrollTop = el.scrollHeight; }, [chat.msgs]);

  const engine: "server" | "browser" | "none" = status && status.stt.configured && canRecord() ? "server" : browserCanListen() ? "browser" : "none";
  const voice = useVoiceInput({ lang, engine, onText: (t) => { fromVoice.current = true; setValue((v) => (v ? v + " " : "") + t); setFocusKey((k) => k + 1); } });

  const setPrefs = (p: Partial<Prefs>) => { setPrefsS((c) => ({ ...c, ...p })); api("/chatbot/prefs", { method: "PUT", json: p }).catch(() => setNotice(a("fail"))); };
  const changeLang = (l: Lang) => { setLang(l); setPrefs({ language: l }); };
  const send = (text?: string) => {
    const t = (text ?? value).trim() || (attach.length ? sOf("photo", lang) : ""); if (!t || chat.busy) return;
    speech.stop(); setNotice(""); stick.current = true;
    const files = attach.map((x) => x.file); attach.forEach((x) => URL.revokeObjectURL(x.url));
    void chat.send(t, { source: fromVoice.current && !text ? "voice" : "text", images: files, kind }); fromVoice.current = false; setValue(""); setAttach([]); setSyncKey(String(Date.now()));
  };
  const listen = (id: string, text: string, l: Lang) => { setNotice(""); const r = speech.speak(id, text, l); if (r === "no_voice") setNotice(a("noVoice")); else if (r === "unsupported") setNotice(a("noTts")); };
  const lastBot = [...chat.msgs].reverse().find((m) => m.role === "assistant" && !m.err && m.content)?.content ?? "";
  const voiceNote = useMemo(() => (engine === "none" ? a("sttNone") : a("sttNote")), [engine, a]);
  const ttsNote = lang === "kn" && !speech.pick("kn") ? a("noVoice") : a("noTts");
  const empty = chat.msgs.length === 0 && !chat.loading;

  return (
    <div className="as-page">
      <AssistantHeader status={status} farms={farms} farmId={farmId} setFarmId={setFarmId} lang={lang} setLang={changeLang} engine={engine} prefs={prefs} setPrefs={setPrefs}
        voiceNames={speech.forLang(lang).map((v) => v.name)} onNew={() => { chat.reset(); speech.stop(); setFocusKey((k) => k + 1); }} onHistory={() => setSide(!side)} ttsOk={speech.can} />
      <div className="as-body">
        <ConversationSidebar cid={chat.cid} farmId={farmId} refreshKey={syncKey + (chat.cid ?? "")} open={side} onClose={() => setSide(false)}
          onOpen={(id) => { speech.stop(); void chat.load(id); }} onNew={() => { chat.reset(); speech.stop(); }} onDeleted={(id) => { if (id === chat.cid) chat.reset(); }} />
        <section className="as-chat" aria-label={a("title")}>
          <div className="as-log" ref={log} role="log" aria-live="polite" onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; }}>
            {empty && (
              <div className="as-welcome"><span className="logo-ai big" aria-hidden>✦</span><h2>{a("welcome")}</h2><p>{a("welcome2")}</p>
                <small>{a("suggestions")}</small>
                <div className="as-cards">{SUGG.map((k) => <button key={k} type="button" onClick={() => send(a(k))} disabled={chat.busy || status === false}>{a(k)}</button>)}</div>
                <button type="button" className="as-talk" onClick={() => setHf(true)} disabled={engine === "none"}>{a("talk")}</button></div>)}
            {chat.loading && <p className="as-empty">…</p>}
            {chat.msgs.map((m, i) => (
              <ChatMessage key={m.id ?? `t${i}`} m={m} last={i === chat.msgs.length - 1} busy={chat.busy} speakState={m.id && speech.now.id === m.id ? speech.now.status : "idle"}
                ttsOk={speech.can && (m.lang ?? lang) !== "kn" ? true : speech.can && !!speech.pick("kn")} ttsNote={ttsNote}
                onListen={() => listen(m.id ?? String(i), m.content, m.lang ?? lang)} onPause={speech.pause} onResume={speech.resume} onStopAudio={speech.stop}
                onRegen={chat.regenerate} onRate={(v) => void chat.rate(m, v).catch(() => setNotice(a("fail")))} onSuggest={(q) => send(q)} onRetry={chat.retry} />))}
          </div>
          {notice && <div className="as-notice" role="status">{notice}<button type="button" onClick={() => setNotice("")} aria-label={a("cancel")}>×</button></div>}
          <MessageComposer value={value} setValue={(v) => { fromVoice.current = fromVoice.current && v.length > 0; setValue(v); }} busy={chat.busy} disabled={status === false} voice={voice} engine={engine} voiceNote={voiceNote}
            attach={attach} setAttach={setAttach} kind={kind} setKind={setKind} maxImages={status ? status.images.max : 3}
            onSend={() => send()} onStop={chat.stop} onHandsFree={() => setHf(true)} focusKey={focusKey} />
        </section>
      </div>
      {hf && <VoiceConversationMode lang={lang} engine={engine} busy={chat.busy} speech={speech} lastBotText={lastBot} send={(t) => { void chat.send(t, { source: "voice" }); }} stopChat={chat.stop}
        onClose={() => { setHf(false); nav("/app/assistant", { replace: true }); }} registerReply={(fn) => { hfReply.current = fn; }} />}
    </div>
  );
}
