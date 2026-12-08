import { useState } from "react";
import type { FarmSummary } from "../../types";
import { useA } from "./strings";
import Ico from "./Ico";
import type { AiStatus, Lang, Prefs } from "./types";

interface Props {
  status: AiStatus | null | false; farms: FarmSummary[]; farmId: string; setFarmId: (v: string) => void; lang: Lang; setLang: (l: Lang) => void;
  engine: "server" | "browser" | "none"; prefs: Prefs; setPrefs: (p: Partial<Prefs>) => void; voiceNames: string[]; onNew: () => void; onHistory: () => void; ttsOk: boolean;
}

export default function AssistantHeader({ status, farms, farmId, setFarmId, lang, setLang, engine, prefs, setPrefs, voiceNames, onNew, onHistory, ttsOk }: Props) {
  const a = useA(); const [set, setSet] = useState(false);
  return (
    <header className="as-head">
      <button type="button" className="as-ib sm hist" onClick={onHistory} aria-label={a("history")}><Ico n="menu" /></button>
      <div className="as-title"><span className="logo-ai" aria-hidden>✦</span><div><h1>{a("title")}</h1>
        <div className="as-chips" aria-live="polite">
          {status === false ? <span className="chip bad">{a("down")}</span> : status === null ? <span className="chip">…</span> : <>
            <span className={`chip ${status.llm.configured ? "ok" : "warn"}`}>{status.llm.configured ? a("llmOn") : a("llmOff")}</span>
            <span className={`chip ${engine === "none" ? "warn" : "ok"}`}>{engine === "server" ? a("sttServer") : engine === "browser" ? a("sttBrowser") : a("sttNone")}</span></>}
        </div></div></div>
      <div className="as-tools-h">
        <label className="as-sel"><span>{a("farm")}</span><select value={farmId} onChange={(e) => setFarmId(e.target.value)}><option value="">{a("noFarm")}</option>{farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
        <div className="as-lang" role="group" aria-label={a("lang")}>{(["en", "kn"] as const).map((l) => <button key={l} type="button" className={lang === l ? "on" : ""} aria-pressed={lang === l} onClick={() => setLang(l)}>{l === "en" ? "English" : "ಕನ್ನಡ"}</button>)}</div>
        <button type="button" className="as-ib" onClick={onNew} aria-label={a("newChat")} title={a("newChat")}><Ico n="plus" /></button>
        <div className="as-setw"><button type="button" className="as-ib" onClick={() => setSet(!set)} aria-expanded={set} aria-label={a("voice")} title={a("voice")}><Ico n="spk" /></button>
          {set && <div className="as-pop" role="dialog" aria-label={a("voice")}>
            <label className="as-chk"><input type="checkbox" checked={prefs.speak_replies} disabled={!ttsOk} onChange={(e) => setPrefs({ speak_replies: e.target.checked })} />{a("autoSpeak")}</label>
            {!ttsOk && <small>{a("noTts")}</small>}
            <label className="as-sel"><span>{a("voice")}</span><select value={prefs.voice_name ?? ""} onChange={(e) => setPrefs({ voice_name: e.target.value })} disabled={!voiceNames.length}>
              <option value="">{a("defaultVoice")}</option>{voiceNames.map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
            <small>{a("fixLang")}</small>
            {status && <small>{status.stt.note}</small>}
          </div>}</div>
      </div>
    </header>
  );
}
