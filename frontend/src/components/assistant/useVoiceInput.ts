import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "../../api";
import type { Lang, VoiceState } from "./types";

/** Microphone input with honest states. "listening"/"recording" are only reported after the browser confirms audio capture started.
 *  Engines: "server" = MediaRecorder -> /chatbot/voice/transcribe (when the server has speech-to-text configured);
 *           "browser" = the browser's own SpeechRecognition (accuracy for Kannada depends on browser and OS).
 *  The microphone is released on stop, cancel, error, unmount and when the tab is hidden. Nothing is recorded until start() is called by a user action. */
type SR = { lang: string; interimResults: boolean; continuous: boolean; maxAlternatives: number; start(): void; stop(): void; abort(): void;
  onaudiostart: (() => void) | null; onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null; onend: (() => void) | null };
const Rec = (): (new () => SR) | null => { const w = window as unknown as { SpeechRecognition?: new () => SR; webkitSpeechRecognition?: new () => SR }; return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null; };
export const browserCanListen = () => typeof window !== "undefined" && !!Rec();
export const canRecord = () => typeof window !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";
const MAX_SECONDS = 60;
export type VoiceErr = "denied" | "nomic" | "nospeech" | "lang" | "net" | "generic" | "insecure";

export interface Opts { lang: Lang; engine: "server" | "browser" | "none"; autoStop?: boolean; silenceMs?: number; onText: (text: string) => void }

export function useVoiceInput({ lang, engine, autoStop = false, silenceMs = 1700, onText }: Opts) {
  const [state, setState] = useState<VoiceState>("idle"); const [error, setError] = useState<VoiceErr | null>(null);
  const [seconds, setSeconds] = useState(0); const [interim, setInterim] = useState(""); const [analyser, setAnalyser] = useState<AnalyserNode | null>(null);
  const r = useRef<{ stream?: MediaStream; rec?: MediaRecorder; sr?: SR; ctx?: AudioContext; chunks: Blob[]; cancelled: boolean; t0: number; timer?: number; raf?: number; heard: boolean; lastVoice: number; got: boolean }>(
    { chunks: [], cancelled: false, t0: 0, heard: false, lastVoice: 0, got: false });
  const cb = useRef(onText); cb.current = onText;

  const release = useCallback(() => {
    const x = r.current;
    if (x.raf) cancelAnimationFrame(x.raf); if (x.timer) clearInterval(x.timer);
    x.stream?.getTracks().forEach((t) => t.stop()); x.stream = undefined;
    x.ctx?.close().catch(() => undefined); x.ctx = undefined; x.raf = undefined; x.timer = undefined;
    setAnalyser(null);
  }, []);
  const fail = useCallback((e: VoiceErr) => { release(); setError(e); setState("error"); }, [release]);

  const meter = useCallback((stream: MediaStream, stopFn?: () => void) => {
    try {
      const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AC(); const src = ctx.createMediaStreamSource(stream); const an = ctx.createAnalyser(); an.fftSize = 256; src.connect(an);
      r.current.ctx = ctx; setAnalyser(an);
      const buf = new Uint8Array(an.fftSize);
      const tick = () => {
        an.getByteTimeDomainData(buf);
        let s = 0; for (const v of buf) { const d = (v - 128) / 128; s += d * d; }
        const rms = Math.sqrt(s / buf.length); const now = performance.now();
        if (rms > 0.03) { r.current.heard = true; r.current.lastVoice = now; }
        if (stopFn && autoStop && r.current.heard && now - r.current.lastVoice > silenceMs) { stopFn(); return; }
        r.current.raf = requestAnimationFrame(tick);
      };
      r.current.raf = requestAnimationFrame(tick);
    } catch { /* the meter is cosmetic; recording still works without it */ }
  }, [autoStop, silenceMs]);

  const startTimer = () => { const x = r.current; x.t0 = Date.now(); setSeconds(0); x.timer = window.setInterval(() => { const s = Math.floor((Date.now() - x.t0) / 1000); setSeconds(s); if (s >= MAX_SECONDS) stop(); }, 250); };

  const stop = useCallback(() => {
    const x = r.current;
    if (x.rec && x.rec.state !== "inactive") x.rec.stop();
    else if (x.sr) x.sr.stop();
  }, []);

  const cancel = useCallback(() => {
    const x = r.current; x.cancelled = true;
    try { if (x.rec && x.rec.state !== "inactive") x.rec.stop(); } catch { /* already stopped */ }
    try { x.sr?.abort(); } catch { /* already stopped */ }
    release(); setInterim(""); setState("cancelled"); setTimeout(() => setState((s) => (s === "cancelled" ? "idle" : s)), 900);
  }, [release]);

  const startServer = async () => {
    const x = r.current;
    let stream: MediaStream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch (e) { const n = (e as DOMException).name; return fail(n === "NotAllowedError" || n === "SecurityError" ? "denied" : n === "NotFoundError" ? "nomic" : "generic"); }
    if (x.cancelled) { stream.getTracks().forEach((t) => t.stop()); return; }
    x.stream = stream; x.chunks = [];
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"].find((m) => MediaRecorder.isTypeSupported?.(m));
    let rec: MediaRecorder;
    try { rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined); } catch { return fail("generic"); }
    x.rec = rec;
    rec.ondataavailable = (e) => { if (e.data.size) x.chunks.push(e.data); };
    rec.onstart = () => { setState("recording"); startTimer(); meter(stream, () => stop()); };
    rec.onerror = () => fail("generic");
    rec.onstop = async () => {
      const blob = new Blob(x.chunks, { type: rec.mimeType || "audio/webm" }); release();
      if (x.cancelled) return;
      setState("processing");
      try {
        const f = new FormData(); f.set("audio", blob, "speech." + (blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm")); f.set("lang", lang);
        const res = await apiFetch("/chatbot/voice/transcribe", { method: "POST", body: f });
        if (res.ok) { const j = await res.json(); setState("idle"); if (j.text) cb.current(j.text); else fail("nospeech"); return; }
        const j = await res.json().catch(() => null); const code = j?.detail?.code;
        fail(code === "no_speech" || code === "too_short" ? "nospeech" : "net");
      } catch { fail("net"); }
    };
    rec.start();
  };

  const startBrowser = () => {
    const R = Rec(); const x = r.current; if (!R) return fail("lang");
    const sr = new R(); x.sr = sr; sr.lang = lang === "kn" ? "kn-IN" : "en-IN"; sr.interimResults = true; sr.continuous = false; sr.maxAlternatives = 1;
    let finalText = ""; let errored = false;
    const guard = window.setTimeout(() => { if (x.sr === sr && !x.cancelled) { errored = true; try { sr.abort(); } catch { /* */ } fail("net"); } }, 8000);   // the recogniser never started (offline / blocked): do not hang on 'requesting'
    sr.onaudiostart = () => {
      clearTimeout(guard); setState("listening"); startTimer();
      navigator.mediaDevices?.getUserMedia?.({ audio: true }).then((s) => { if (x.sr === sr && !x.cancelled) { x.stream = s; meter(s); } else s.getTracks().forEach((t) => t.stop()); }).catch(() => undefined);
    };
    sr.onresult = (e) => {
      let fin = "", inter = "";
      for (let i = 0; i < e.results.length; i++) { const a = e.results[i]; (a.isFinal ? (fin += a[0].transcript) : (inter += a[0].transcript)); }
      if (fin) finalText = fin; setInterim(fin || inter);
    };
    sr.onerror = (e) => { clearTimeout(guard); errored = true; fail(e.error === "not-allowed" || e.error === "service-not-allowed" ? "denied" : e.error === "no-speech" ? "nospeech" : e.error === "language-not-supported" ? "lang" : e.error === "audio-capture" ? "nomic" : e.error === "network" ? "net" : e.error === "aborted" ? "generic" : "generic"); };
    sr.onend = () => {
      clearTimeout(guard);
      if (x.cancelled || errored) return;
      release(); setInterim("");
      if (finalText.trim()) { setState("idle"); cb.current(finalText.trim()); } else fail("nospeech");
    };
    try { sr.start(); } catch { fail("generic"); }
  };

  const start = useCallback(() => {
    if (state === "requesting" || state === "listening" || state === "recording" || state === "processing") return;
    if (engine === "none") return fail("lang");
    if (!window.isSecureContext) return fail("insecure");
    const x = r.current; x.cancelled = false; x.heard = false; x.got = false; x.sr = undefined; x.rec = undefined;
    setError(null); setInterim(""); setSeconds(0); setState("requesting");
    if (engine === "server") void startServer(); else startBrowser();
  }, [state, engine, lang]);   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const hide = () => { if (document.hidden && (r.current.rec || r.current.sr)) cancel(); };
    document.addEventListener("visibilitychange", hide);
    return () => { document.removeEventListener("visibilitychange", hide); r.current.cancelled = true; try { r.current.sr?.abort(); } catch { /* */ } try { if (r.current.rec?.state !== "inactive") r.current.rec?.stop(); } catch { /* */ } release(); };
  }, [cancel, release]);

  return { state, error, seconds, interim, analyser, start, stop, cancel, active: state === "requesting" || state === "listening" || state === "recording" || state === "processing", reset: () => { setError(null); setState("idle"); } };
}
