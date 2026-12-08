import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { useLoad } from "../../hooks";
import { useT } from "../../i18n";
import type { IntelFarm } from "../../types";
import { Card } from "../common";
import ErrorBoundary from "../ErrorBoundary";

interface Msg { who: "me" | "bot"; text: string; ask?: string[] }

export function Bot({ farmId }: { farmId: string }) {
  const { t, lang } = useT();
  const farms = useLoad<IntelFarm[]>("/intelligence/farms", { validate: Array.isArray });
  const [msgs, setMsgs] = useState<Msg[]>([]); const [q, setQ] = useState(""); const [busy, setBusy] = useState(false); const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs]);
  const ask = async (text: string) => {
    if (!text.trim()) return; setBusy(true); setQ(""); setMsgs((m) => [...m, { who: "me", text }]);
    try { const r = await api<{ answer: string; ask: string[] }>("/assistant/ask", { json: { question: text, farm_id: farmId || undefined, lang } }); setMsgs((m) => [...m, { who: "bot", text: r.answer, ask: r.ask }]); }
    catch (e) { setMsgs((m) => [...m, { who: "bot", text: (e as Error).message }]); } finally { setBusy(false); }
  };
  const name = farms.data?.find((f) => f.id === farmId)?.name;
  return (
    <Card title={<>🤖 AgriBot{name && <small className="muted"> · {name}</small>}</>}>
      <ErrorBoundary compact label="AgriBot">
        <p className="small muted">{t("bot.note")}</p>
        <div className="chat" aria-live="polite">
          {msgs.length === 0 && <div className="sugg">{[t("bot.s1"), t("bot.s2"), t("bot.s3")].map((s) => <button key={s} className="btn ghost sm" onClick={() => ask(s)}>{s}</button>)}</div>}
          {msgs.map((m, i) => <div key={i} className={`msg ${m.who}`}><p>{m.text}</p>{m.ask && m.ask.length > 0 && <ul className="small">{m.ask.map((a) => <li key={a}>{a}</li>)}</ul>}</div>)}
          {busy && <div className="msg bot"><p>…</p></div>}<div ref={end} />
        </div>
        <form className="chat-in" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
          <input value={q} maxLength={500} onChange={(e) => setQ(e.target.value)} placeholder={t("bot.ph")} /><button className="btn primary" disabled={busy}>{t("bot.send")}</button>
        </form>
      </ErrorBoundary>
    </Card>
  );
}
