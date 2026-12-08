import { useCallback, useEffect, useRef, useState } from "react";
import { plain } from "./markdown";
import type { Lang } from "./types";

/** Text-to-speech with the browser's own voices (no audio leaves the device). Kannada is read only when the device really has a Kannada voice;
 *  otherwise speak() returns "no_voice" and the UI says so instead of reading Kannada with an English voice. */
export const canSpeak = () => typeof window !== "undefined" && "speechSynthesis" in window;
export type SpeakResult = "ok" | "no_voice" | "unsupported";
export type SpeakStatus = "idle" | "speaking" | "paused";

const split = (s: string): string[] => {
  const parts = s.match(/[^.!?।\n]+[.!?।]?/g) ?? [s]; const out: string[] = []; let cur = "";
  for (const p of parts) { if ((cur + p).length > 170 && cur) { out.push(cur.trim()); cur = p; } else cur += p; }
  if (cur.trim()) out.push(cur.trim());
  return out.length ? out : [s];
};

export function useSpeech(voiceName: string | null) {
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [now, setNow] = useState<{ id: string; status: SpeakStatus }>({ id: "", status: "idle" });
  const token = useRef(0); const onEnd = useRef<(() => void) | null>(null);
  useEffect(() => {
    if (!canSpeak()) return;
    const load = () => setVoices(window.speechSynthesis.getVoices());
    load(); window.speechSynthesis.addEventListener?.("voiceschanged", load);
    return () => { window.speechSynthesis.removeEventListener?.("voiceschanged", load); window.speechSynthesis.cancel(); };
  }, []);
  const forLang = useCallback((lang: Lang) => voices.filter((v) => v.lang.toLowerCase().replace("_", "-").startsWith(lang)), [voices]);
  const pick = useCallback((lang: Lang) => { const c = forLang(lang); return c.find((v) => v.name === voiceName) ?? c[0] ?? null; }, [forLang, voiceName]);

  const stop = useCallback(() => { token.current++; onEnd.current = null; if (canSpeak()) window.speechSynthesis.cancel(); setNow({ id: "", status: "idle" }); }, []);
  const speak = useCallback((id: string, text: string, lang: Lang, done?: () => void): SpeakResult => {
    if (!canSpeak()) return "unsupported";
    const v = pick(lang);
    if (lang === "kn" && !v) return "no_voice";
    window.speechSynthesis.cancel(); const my = ++token.current; onEnd.current = done ?? null;
    const chunks = split(plain(text)); let i = 0;
    const next = () => {
      if (my !== token.current) return;
      if (i >= chunks.length) { setNow({ id: "", status: "idle" }); const d = onEnd.current; onEnd.current = null; d?.(); return; }
      const u = new SpeechSynthesisUtterance(chunks[i++]); u.lang = lang === "kn" ? "kn-IN" : "en-IN"; if (v) u.voice = v; u.rate = 0.95;
      u.onend = next; u.onerror = (e) => { if (my === token.current && (e as SpeechSynthesisErrorEvent).error !== "interrupted" && (e as SpeechSynthesisErrorEvent).error !== "canceled") { setNow({ id: "", status: "idle" }); } };
      window.speechSynthesis.speak(u);
    };
    setNow({ id, status: "speaking" }); next();
    return "ok";
  }, [pick]);
  const pause = useCallback(() => { if (canSpeak()) { window.speechSynthesis.pause(); setNow((n) => ({ ...n, status: "paused" })); } }, []);
  const resume = useCallback(() => { if (canSpeak()) { window.speechSynthesis.resume(); setNow((n) => ({ ...n, status: "speaking" })); } }, []);
  return { voices, forLang, pick, speak, stop, pause, resume, now, can: canSpeak() };
}
