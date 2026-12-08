import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { useT } from "../i18n";
import type { FarmSummary } from "../types";
import { fmtDate } from "./common";

interface Msg { id?: string; role: "user" | "assistant"; content: string; feedback?: number | null; err?: boolean; ask?: string[] }
interface Conv { id: string; title: string; updated_at: string; messages: number }
const SUGG = ["wc.ai.q1", "wc.ai.q2", "wc.ai.q3", "wc.ai.q4", "wc.ai.q5", "wc.ai.q6", "wc.ai.q7", "wc.ai.q8"];
const KEY = "agri.chat.conv";
const MAX = 500;

/** AgriAgent AI: floating assistant for signed-in users. Conversations are stored per user in PostgreSQL. Answers come from the
 *  server's rule-based assistant over the user's own farm data (no language model unless the server configures one). */
export default function ChatWidget() {
  const { t, lang } = useT(); const { user } = useAuth(); const loc = useLocation();
  const [open, setOpen] = useState(false); const [hist, setHist] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]); const [cid, setCid] = useState<string | null>(() => { try { return sessionStorage.getItem(KEY); } catch { return null; } });
  const [q, setQ] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const [convs, setConvs] = useState<Conv[] | null>(null); const [farms, setFarms] = useState<FarmSummary[]>([]); const [farmId, setFarmId] = useState("");
  const [status, setStatus] = useState<{ llm_rephrase: boolean } | null | false>(null);
  const [copied, setCopied] = useState(""); const end = useRef<HTMLDivElement>(null); const last = useRef(""); const input = useRef<HTMLTextAreaElement>(null);
  const [confirmDel, setConfirmDel] = useState("");

  // page context: farm in the URL (?farm= or /app/farms/:id)
  useEffect(() => {
    const m = loc.pathname.match(/\/app\/farms\/([0-9a-f-]{36})/); const p = new URLSearchParams(loc.search).get("farm");
    const id = m?.[1] ?? p ?? ""; if (id) setFarmId(id);
  }, [loc.pathname, loc.search]);
  useEffect(() => {
    if (!user || !open) return;
    api<FarmSummary[]>("/farms").then(setFarms).catch(() => setFarms([]));
    api<{ llm_rephrase: boolean }>("/chatbot/status").then(setStatus).catch(() => setStatus(false));
  }, [user, open]);
  useEffect(() => {
    if (!open || !cid || msgs.length) return;
    api<{ messages: Msg[] }>(`/chatbot/conversations/${cid}`).then((c) => setMsgs(c.messages)).catch(() => { setCid(null); try { sessionStorage.removeItem(KEY); } catch { /* ignore */ } });
  }, [open, cid]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs, busy]);
  useEffect(() => { if (open) setTimeout(() => input.current?.focus(), 60); }, [open]);

  useEffect(() => { if (!farmId && farms.length === 1) setFarmId(farms[0].id); }, [farms, farmId]);
  const farm = farms.find((f) => f.id === farmId) ?? null;
  const send = useCallback(async (text: string, retry = false) => {
    const v = text.trim(); if (v.length < 2 || busy) return;
    setErr(""); setBusy(true); last.current = v; setHist(false);
    setMsgs((m) => (retry ? m.filter((x) => !x.err) : [...m, { role: "user", content: v }]));
    try {
      const r = await api<{ conversation_id: string; message_id: string; answer: string; ask?: string[] }>("/chatbot/chat", { json: { message: v, conversation_id: cid, farm_id: farmId || null, lang } });
      setCid(r.conversation_id); try { sessionStorage.setItem(KEY, r.conversation_id); } catch { /* ignore */ }
      setMsgs((m) => [...m, { id: r.message_id, role: "assistant", content: r.answer, ask: r.ask }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", content: (e as Error).message || t("pf.ai.err"), err: true }]);
    } finally { setBusy(false); }
  }, [busy, cid, farmId, lang, t]);

  // other parts of the site (the welcome page input, chips) can ask a question
  useEffect(() => {
    const h = (e: Event) => { const d = (e as CustomEvent<{ question: string; farmId?: string }>).detail; if (!d?.question) return; if (d.farmId) setFarmId(d.farmId); setOpen(true); setTimeout(() => send(d.question), 150); };
    window.addEventListener("agriagent:ask", h); return () => window.removeEventListener("agriagent:ask", h);
  }, [send]);

  const newChat = () => { setCid(null); setMsgs([]); setErr(""); setHist(false); try { sessionStorage.removeItem(KEY); } catch { /* ignore */ } };
  const loadHist = () => { setHist(!hist); if (!hist) api<Conv[]>("/chatbot/conversations").then(setConvs).catch((e) => setErr(e.message)); };
  const openConv = (id: string) => { setCid(id); setMsgs([]); setHist(false); try { sessionStorage.setItem(KEY, id); } catch { /* ignore */ } };
  const del = async (id: string) => { try { await api(`/chatbot/conversations/${id}`, { method: "DELETE" }); setConvs((c) => c && c.filter((x) => x.id !== id)); if (id === cid) newChat(); } catch (e) { setErr((e as Error).message); } setConfirmDel(""); };
  const rate = async (m: Msg, v: 1 | -1) => { if (!m.id) return; try { await api("/chatbot/feedback", { json: { message_id: m.id, value: v } }); setMsgs((l) => l.map((x) => (x === m ? { ...x, feedback: v } : x))); } catch (e) { setErr((e as Error).message); } };
  const copy = async (m: Msg) => { try { await navigator.clipboard.writeText(m.content); setCopied(m.id ?? m.content); setTimeout(() => setCopied(""), 1500); } catch { setErr(t("wc.ai.copy_fail")); } };

  if (!user || loc.pathname.startsWith("/app/assistant")) return null;       // the full assistant page replaces the floating one
  return (
    <>
      {!open && <button type="button" className="wc-fab" onClick={() => setOpen(true)} aria-label={t("wc.ai.open")} title={t("wc.ai.open")}><span aria-hidden>✦</span><i /></button>}
      {open && (
        <section className="wc-chat" role="dialog" aria-label="AgriAgent AI">
          <header>
            <span className="logo-ai" aria-hidden>✦</span>
            <div><b>AgriAgent AI</b><small><i className={status === false ? "off" : "on"} />{status === false ? t("pf.ai.down") : status ? (status.llm_rephrase ? t("wc.ai.llm") : t("wc.ai.rules")) : "…"}</small></div>
            <Link to={cid ? `/app/assistant?c=${cid}` : `/app/assistant${farmId ? `?farm=${farmId}` : ""}`} className="wc-expand" title={lang === "kn" ? "ಪೂರ್ಣ ಸಹಾಯಕ ತೆರೆಯಿರಿ (ಧ್ವನಿ, ಫೋಟೋ)" : "Open the full assistant (voice, photos)"} aria-label={lang === "kn" ? "ಪೂರ್ಣ ಸಹಾಯಕ ತೆರೆಯಿರಿ" : "Open full assistant"} onClick={() => setOpen(false)}>⤢</Link>
            <button type="button" onClick={newChat} title={t("wc.ai.new")} aria-label={t("wc.ai.new")}>＋</button>
            <button type="button" onClick={loadHist} aria-pressed={hist} title={t("wc.ai.history")} aria-label={t("wc.ai.history")}>☰</button>
            <button type="button" onClick={() => setOpen(false)} title={t("wc.ai.min")} aria-label={t("wc.ai.min")}>–</button>
          </header>

          {hist ? (
            <div className="wc-hist">
              <h4>{t("wc.ai.history")}</h4>
              {convs === null && !err && <p className="wc-empty">…</p>}
              {convs?.length === 0 && <p className="wc-empty">{t("wc.ai.no_hist")}</p>}
              {convs?.map((c) => (
                <div key={c.id} className={`row ${c.id === cid ? "on" : ""}`}>
                  <button type="button" onClick={() => openConv(c.id)}><b>{c.title}</b><small>{fmtDate(c.updated_at, lang)} · {c.messages}</small></button>
                  {confirmDel === c.id ? <span className="cf"><button type="button" onClick={() => del(c.id)}>{t("common.delete")}</button><button type="button" onClick={() => setConfirmDel("")}>{t("common.cancel")}</button></span>
                    : <button type="button" className="x" onClick={() => setConfirmDel(c.id)} aria-label={t("pf.delete")}>✕</button>}
                </div>))}
            </div>
          ) : (
            <div className="wc-log" role="log" aria-live="polite">
              {msgs.length === 0 && (
                <div className="wc-welcome"><p>{t("wc.ai.hello1")}</p><p>{t("wc.ai.hello2")}</p>
                  <div className="wc-sugg">{SUGG.map((k) => <button key={k} type="button" onClick={() => send(t(k))} disabled={busy}>{t(k)}</button>)}</div></div>)}
              {msgs.map((m, i) => (
                <div key={m.id ?? i} className={`wc-msg ${m.role} ${m.err ? "err" : ""}`}>
                  <p>{m.content}</p>
                  {m.ask && m.ask.length > 0 && <ul>{m.ask.map((a) => <li key={a}>{a}</li>)}</ul>}
                  {m.role === "assistant" && !m.err && <div className="tools"><button type="button" onClick={() => copy(m)}>{copied === (m.id ?? m.content) ? "✓" : t("wc.ai.copy")}</button>
                    {m.id && <><button type="button" className={m.feedback === 1 ? "on" : ""} onClick={() => rate(m, 1)} aria-label={t("wc.ai.up")}>👍</button><button type="button" className={m.feedback === -1 ? "on" : ""} onClick={() => rate(m, -1)} aria-label={t("wc.ai.down")}>👎</button></>}</div>}
                  {m.err && <div className="tools"><button type="button" onClick={() => send(last.current, true)}>{t("pf.retry")}</button></div>}
                </div>))}
              {busy && <div className="wc-msg assistant"><p className="wc-typing" aria-label={t("pf.ai.thinking")}>{t("wc.ai.analyzing")} <i /><i /><i /></p></div>}
              <div ref={end} />
            </div>
          )}

          {err && <p className="wc-err" role="alert">{err}</p>}
          <div className="wc-ctx">
            <span>{t("wc.ai.context")}: {farm ? <b>{farm.name} · {t(`crop.${farm.crop_type}`)}{farm.last_observation_at ? ` · ${fmtDate(farm.last_observation_at, lang)}` : ""}</b> : <b>{t("wc.ai.no_ctx")}</b>}</span>
            <select value={farmId} onChange={(e) => setFarmId(e.target.value)} aria-label={t("pf.ai.pick")}><option value="">{t("wc.ai.no_ctx")}</option>{farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>
          </div>
          <form className="wc-input" onSubmit={(e) => { e.preventDefault(); const v = q; setQ(""); send(v); }}>
            <textarea ref={input} rows={1} value={q} maxLength={MAX} placeholder={t("wc.ask.ph")} aria-label={t("wc.ask.ph")} disabled={status === false}
              onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); const v = q; setQ(""); send(v); } }} />
            <button disabled={busy || q.trim().length < 2 || status === false} aria-label={t("bot.send")}>➤</button>
            <small>{q.length}/{MAX}</small>
          </form>
        </section>
      )}
    </>
  );
}
