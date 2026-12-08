import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useA } from "./strings";
import Ico from "./Ico";
import { plain } from "./markdown";
import Waveform from "./Waveform";
import type { Lang } from "./types";
import type { Reply } from "./useChat";
import { useVoiceInput } from "./useVoiceInput";
import type { useSpeech } from "./useSpeech";

interface Props {
  lang: Lang; engine: "server" | "browser" | "none"; busy: boolean; speech: ReturnType<typeof useSpeech>; lastBotText: string;
  send: (t: string) => void; stopChat: () => void; onClose: () => void; registerReply: (fn: ((r: Reply) => void) | null) => void;
}

/** Explicit, stoppable hands-free loop: listen -> send -> read the reply aloud -> listen again. It starts only when the farmer taps the orb, never
 *  on page load. Closing the panel (button, Esc, or the tab being hidden) turns the microphone off and stops the audio. After 3 empty
 *  listens in a row it goes back to idle instead of listening forever. */
export default function VoiceConversationMode({ lang, engine, busy, speech, lastBotText, send, stopChat, onClose, registerReply }: Props) {
  const a = useA(); const [on, setOn] = useState(false); const [note, setNote] = useState(""); const [heard, setHeard] = useState("");
  const alive = useRef(true); const empties = useRef(0); const onRef = useRef(false); onRef.current = on;
  const voice = useVoiceInput({ lang, engine, autoStop: true, onText: (t) => { empties.current = 0; setHeard(t); setNote(""); send(t); } });
  const startRef = useRef(voice.start); startRef.current = voice.start;

  const listenSoon = useCallback(() => { setTimeout(() => { if (alive.current && onRef.current) startRef.current(); }, 350); }, []);
  useEffect(() => {
    registerReply((r) => {
      if (!alive.current || !onRef.current) return;
      const res = speech.speak(r.id, r.text, r.lang, listenSoon);
      if (res === "no_voice") { setNote(a("noVoice")); listenSoon(); } else if (res === "unsupported") { setNote(a("noTts")); listenSoon(); }
    });
    return () => registerReply(null);
  });   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    if (voice.state === "error" && on) {
      if (voice.error === "nospeech") { empties.current++; if (empties.current < 3) { voice.reset(); listenSoon(); return; } }
      setOn(false);                                          // any other problem (or repeated silence): stop, show why, do not retry on its own
    }
  }, [voice.state]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (voice.state === "cancelled" && onRef.current) setOn(false); }, [voice.state]);   // tab hidden etc.: stop the loop, do not resume by itself
  const close = useCallback(() => { setOn(false); voice.cancel(); speech.stop(); stopChat(); onClose(); }, [voice, speech, stopChat, onClose]);
  useEffect(() => { const k = (e: KeyboardEvent) => { if (e.key === "Escape") close(); }; window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [close]);

  const speaking = speech.now.status !== "idle";
  const phase = voice.state === "requesting" ? "st_requesting" : voice.state === "listening" || voice.state === "recording" ? "st_listening" : voice.state === "processing" ? "st_processing"
    : busy ? "st_generating" : speaking ? "st_speaking" : "st_idle";
  const tap = () => {
    if (speaking) { speech.stop(); empties.current = 0; setOn(true); voice.start(); return; }
    if (voice.active) { voice.stop(); return; }
    if (busy) return;
    empties.current = 0; setNote(""); setOn(true); voice.start();
  };
  return createPortal(
    <div className="as-hf" role="dialog" aria-modal="true" aria-label={a("hfTitle")}>
      <button type="button" className="as-hf-x" onClick={close}><Ico n="x" s={16} /> {a("hfEnd")}</button>
      <h2>{a("hfTitle")}</h2>
      <button type="button" className={`as-orb ${voice.state === "listening" || voice.state === "recording" ? "live" : ""} ${speaking ? "talk" : ""}`} onClick={tap} aria-label={speaking ? a("hfInterrupt") : a("hfStart")} disabled={engine === "none"}>
        <Ico n="mic" s={44} /></button>
      <p className="as-hf-st" aria-live="polite">{a(phase as "st_idle")}{(voice.state === "listening" || voice.state === "recording") ? ` · ${voice.seconds}s` : ""}</p>
      <Waveform analyser={voice.analyser} bars={36} />
      {!on && !voice.active && !busy && !speaking && <p className="as-hf-h">{speaking ? a("hfInterrupt") : a("hfStart")}</p>}
      {(voice.interim || heard) && <p className="as-hf-t">“{voice.interim || heard}”</p>}
      {lastBotText && !busy && <p className="as-hf-r">{plain(lastBotText).slice(0, 400)}</p>}
      {voice.error && <p className="as-err" role="alert">{a(({ denied: "e_denied", nomic: "e_nomic", nospeech: "e_nospeech", lang: "e_lang", net: "e_net", generic: "e_generic", insecure: "e_insecure" } as const)[voice.error])}</p>}
      {note && <p className="as-err" role="status">{note}</p>}
      <small className="as-hf-n">{a("hfNote")} {a("sttNote")}</small>
    </div>, document.body);
}
