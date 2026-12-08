import { useState } from "react";
import { useT } from "../../i18n";
import { useA, type SKey } from "./strings";
import Ico from "./Ico";
import { Markdown } from "./markdown";
import type { Msg } from "./types";
import type { SpeakStatus } from "./useSpeech";

interface Props {
  m: Msg; last: boolean; busy: boolean; speakState: SpeakStatus; ttsOk: boolean; ttsNote: string;
  onListen: () => void; onPause: () => void; onResume: () => void; onStopAudio: () => void;
  onRegen: () => void; onRate: (v: 1 | -1) => void; onSuggest: (q: string) => void; onRetry: () => void;
}

export default function ChatMessage({ m, last, busy, speakState, ttsOk, ttsNote, onListen, onPause, onResume, onStopAudio, onRegen, onRate, onSuggest, onRetry }: Props) {
  const a = useA(); const { lang } = useT(); const [copied, setCopied] = useState(false);
  const time = m.at ? new Date(m.at).toLocaleTimeString(lang === "kn" ? "kn-IN" : "en-IN", { hour: "2-digit", minute: "2-digit" }) : "";
  const copy = async () => { try { await navigator.clipboard.writeText(m.content); setCopied(true); setTimeout(() => setCopied(false), 1400); } catch { /* clipboard blocked */ } };
  if (m.role === "user") return (
    <div className="as-msg user"><div className="as-bub"><p>{m.content}</p>{!!m.images && <small>{m.images} {a("photo").toLowerCase()}</small>}</div>
      <time>{m.source === "voice" ? "🎙 " : ""}{time}</time></div>);
  const mode = m.mode as string | undefined;
  return (
    <div className={`as-msg bot ${m.err ? "err" : ""}`}>
      <div className="as-bub">
        {!m.err && mode && !m.streaming && <span className={`as-badge ${mode}`}>{a(`m_${mode}` as SKey)}</span>}
        {m.err ? <p role="alert">{m.content || a("fail")}</p>
          : m.streaming && !m.content ? <p className="as-typing" aria-label={a("st_generating")}><i /><i /><i /></p>
          : <Markdown text={m.content} />}
        {m.streaming && m.content && <span className="as-caret" aria-hidden />}
        {m.stopped && !m.streaming && <small className="as-stopped">{a("stopped")}</small>}
        {!m.err && m.used && m.used.length > 0 && !m.streaming && (
          <details className="as-used"><summary>{a("used")} ({m.used.length})</summary>
            <ul>{m.used.map((u) => <li key={u.key} className={u.missing ? "miss" : ""}><span>{u.label[lang]}</span><em className={`k-${u.kind}`}>{u.missing ? a("missing") : a(`k_${u.kind}` as SKey)}</em></li>)}</ul>
          </details>)}
      </div>
      <time>{time}</time>
      {m.err && <div className="as-tools"><button type="button" onClick={onRetry}><Ico n="redo" s={15} />{a("retry")}</button></div>}
      {!m.err && !m.streaming && m.content && (
        <div className="as-tools">
          <button type="button" onClick={copy} title={a("copy")}><Ico n="copy" s={15} />{copied ? a("copied") : a("copy")}</button>
          {speakState === "idle" ? <button type="button" onClick={onListen} disabled={!ttsOk} title={ttsOk ? a("listen") : ttsNote}><Ico n="spk" s={15} />{a("listen")}</button>
            : <>{speakState === "speaking" ? <button type="button" onClick={onPause}><Ico n="pause" s={15} />{a("pause")}</button> : <button type="button" onClick={onResume}><Ico n="play" s={15} />{a("resume")}</button>}
              <button type="button" onClick={onStopAudio}><Ico n="stop" s={15} />{a("stopSpeak")}</button></>}
          {last && !busy && <button type="button" onClick={onRegen}><Ico n="redo" s={15} />{a("regen")}</button>}
          {m.id && <><button type="button" className={m.feedback === 1 ? "on" : ""} onClick={() => onRate(1)} aria-pressed={m.feedback === 1} aria-label={a("up")} title={a("up")}><Ico n="up" s={15} /></button>
            <button type="button" className={m.feedback === -1 ? "on" : ""} onClick={() => onRate(-1)} aria-pressed={m.feedback === -1} aria-label={a("down2")} title={a("down2")}><Ico n="down" s={15} /></button></>}
        </div>)}
      {last && !busy && !m.err && m.suggestions && m.suggestions.length > 0 && <div className="as-follow">{m.suggestions.map((s) => <button key={s} type="button" onClick={() => onSuggest(s)}>{s}</button>)}</div>}
    </div>
  );
}
