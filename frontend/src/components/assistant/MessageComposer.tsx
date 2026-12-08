import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useA } from "./strings";
import Ico from "./Ico";
import Waveform from "./Waveform";
import type { Attach } from "./types";
import { KINDS } from "./types";
import type { useVoiceInput } from "./useVoiceInput";

const MAX = 800;
type Voice = ReturnType<typeof useVoiceInput>;
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

export interface Props {
  value: string; setValue: (v: string) => void; busy: boolean; disabled: boolean; voice: Voice; engine: "server" | "browser" | "none"; voiceNote: string | null;
  attach: Attach[]; setAttach: (a: Attach[]) => void; kind: string; setKind: (k: string) => void; maxImages: number;
  onSend: () => void; onStop: () => void; onHandsFree: () => void; focusKey: number;
}

export default function MessageComposer(p: Props) {
  const a = useA(); const ta = useRef<HTMLTextAreaElement>(null); const file = useRef<HTMLInputElement>(null); const cam = useRef<HTMLInputElement>(null);
  const [menu, setMenu] = useState(false); const v = p.voice;
  useEffect(() => { ta.current?.focus(); }, [p.focusKey]);
  useEffect(() => { const t = ta.current; if (t) { t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 160) + "px"; } }, [p.value]);
  const addFiles = (fl: FileList | null) => {
    if (!fl) return;
    const room = p.maxImages - p.attach.length;
    const add = [...fl].filter((f) => f.type.startsWith("image/")).slice(0, Math.max(0, room)).map((f) => ({ id: crypto.randomUUID(), file: f, url: URL.createObjectURL(f) }));
    p.setAttach([...p.attach, ...add]); setMenu(false);
  };
  const rm = (id: string) => { const x = p.attach.find((q) => q.id === id); if (x) URL.revokeObjectURL(x.url); p.setAttach(p.attach.filter((q) => q.id !== id)); };
  const recording = v.state === "requesting" || v.state === "listening" || v.state === "recording" || v.state === "processing";
  const canSend = !p.disabled && !p.busy && (p.value.trim().length > 0 || p.attach.length > 0) && p.value.length <= MAX;
  const errKey = v.error ? ({ denied: "e_denied", nomic: "e_nomic", nospeech: "e_nospeech", lang: "e_lang", net: "e_net", generic: "e_generic", insecure: "e_insecure" } as const)[v.error] : null;
  const stateKey = ({ requesting: "st_requesting", listening: "st_listening", recording: "st_recording", processing: "st_processing", idle: "st_idle", cancelled: "st_cancelled", error: "st_error" } as const)[v.state];

  return (
    <form className="as-comp" onSubmit={(e) => { e.preventDefault(); if (canSend) p.onSend(); }}>
      {p.attach.length > 0 && (
        <div className="as-att">
          {p.attach.map((x) => <figure key={x.id}><img src={x.url} alt="" /><button type="button" onClick={() => rm(x.id)} aria-label={a("remove")}><Ico n="x" s={14} /></button></figure>)}
          <label className="as-kind"><span>{a("kind")}</span><select value={p.kind} onChange={(e) => p.setKind(e.target.value)}>{KINDS.map((k) => <option key={k} value={k}>{a(`k_${k}` as "k_crop")}</option>)}</select></label>
          <small>{a("photoNote")}</small>
        </div>)}
      {recording ? (
        <div className="as-rec" role="status" aria-live="polite">
          <span className={`as-dot ${v.state === "listening" || v.state === "recording" ? "on" : ""}`} aria-hidden />
          <div className="as-rec-main">
            <b>{a(stateKey)}{(v.state === "recording" || v.state === "listening") && ` · ${mmss(v.seconds)}`}</b>
            <Waveform analyser={v.analyser} />
            {v.interim && <em>{v.interim}</em>}
          </div>
          <button type="button" className="as-ib" onClick={v.cancel} aria-label={a("micCancel")} title={a("micCancel")}><Ico n="x" /></button>
          {v.state !== "processing" && v.state !== "requesting" && <button type="button" className="as-ib pri" onClick={v.stop} aria-label={a("micStop")} title={a("micStop")}><Ico n="stop" /></button>}
        </div>
      ) : (
        <div className="as-row">
          <div className="as-plus">
            <button type="button" className="as-ib" onClick={() => setMenu(!menu)} aria-expanded={menu} aria-label={a("photo")} title={a("photo")} disabled={p.disabled}><Ico n="clip" /></button>
            {menu && <div className="as-menu" role="menu">
              <button type="button" role="menuitem" onClick={() => file.current?.click()}><Ico n="clip" s={16} />{a("photo")}</button>
              <button type="button" role="menuitem" onClick={() => cam.current?.click()}><Ico n="cam" s={16} />{a("camera")}</button>
              <Link role="menuitem" to="/app/soil" title={a("reportHelp")}><Ico n="doc" s={16} />{a("report")}</Link>
            </div>}
            <input ref={file} type="file" accept="image/jpeg,image/png,image/webp" multiple hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
            <input ref={cam} type="file" accept="image/*" capture="environment" hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
          </div>
          <textarea ref={ta} rows={1} value={p.value} placeholder={a("ph")} aria-label={a("ph")} disabled={p.disabled}
            onChange={(e) => p.setValue(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); if (canSend) p.onSend(); } }} />
          <button type="button" className="as-ib" onClick={v.start} disabled={p.disabled || p.engine === "none" || p.busy} aria-label={a("mic")} title={p.engine === "none" ? a("sttNone") : a("mic")}><Ico n="mic" /></button>
          <button type="button" className="as-ib" onClick={p.onHandsFree} disabled={p.disabled || p.engine === "none"} aria-label={a("handsfree")} title={a("handsfree")}><Ico n="wave" /></button>
          {p.busy ? <button type="button" className="as-ib pri" onClick={p.onStop} aria-label={a("stop")} title={a("stop")}><Ico n="stop" /></button>
            : <button type="submit" className="as-ib pri" disabled={!canSend} aria-label={a("send")} title={a("send")}><Ico n="send" /></button>}
        </div>)}
      {errKey && <div className="as-err" role="alert">{a(errKey)} <button type="button" onClick={() => { v.reset(); v.start(); }}>{a("retry")}</button></div>}
      <div className="as-hint"><span>{p.voiceNote ?? ""}</span>{p.value.length > MAX * 0.8 && <span className={p.value.length > MAX ? "bad" : ""}>{p.value.length}/{MAX}</span>}</div>
    </form>
  );
}
