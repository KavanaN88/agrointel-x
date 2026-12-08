import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { streamTurn } from "./stream";
import type { Lang, Msg } from "./types";

const KEY = "agri.as.cid";
const rd = () => { try { return sessionStorage.getItem(KEY); } catch { return null; } };
const wr = (v: string | null) => { try { v ? sessionStorage.setItem(KEY, v) : sessionStorage.removeItem(KEY); } catch { /* storage unavailable */ } };

export interface SendOpts { source?: "text" | "voice"; images?: File[]; kind?: string; regenerate?: boolean }
export interface Reply { id: string; text: string; lang: Lang; mode: string }

/** One conversation: loads history, streams an answer, supports stop / regenerate / feedback. Every message shown is either typed by the farmer,
 *  streamed from the server, or an explicit error; nothing is made up in the browser. */
export function useChat(farmId: string, lang: Lang, onReply?: (r: Reply) => void) {
  const [cid, setCid] = useState<string | null>(rd);
  const [msgs, setMsgs] = useState<Msg[]>([]); const [busy, setBusy] = useState(false); const [loading, setLoading] = useState(false);
  const ctl = useRef<AbortController | null>(null); const last = useRef<{ text: string; o: SendOpts } | null>(null);
  const reply = useRef(onReply); reply.current = onReply;

  const load = useCallback(async (id: string) => {
    setLoading(true);
    try {
      const c = await api<{ messages: { id: string; role: "user" | "assistant"; content: string; meta: Record<string, unknown>; feedback: number | null; created_at: string }[] }>(`/chatbot/conversations/${id}`);
      setMsgs(c.messages.map((m) => ({ id: m.id, role: m.role, content: m.content, at: m.created_at, feedback: m.feedback, mode: m.meta?.mode as Msg["mode"], grounded: m.meta?.grounded as boolean,
        used: m.meta?.used as Msg["used"], stopped: m.meta?.stopped as boolean, source: m.meta?.input as Msg["source"], lang: m.meta?.lang as Lang })));
      setCid(id); wr(id);
    } catch { setCid(null); wr(null); setMsgs([]); } finally { setLoading(false); }
  }, []);
  useEffect(() => { const id = rd(); if (id) void load(id); }, [load]);

  const reset = useCallback(() => { ctl.current?.abort(); setCid(null); setMsgs([]); setBusy(false); wr(null); last.current = null; }, []);
  const stop = useCallback(() => ctl.current?.abort(), []);

  const send = useCallback(async (text: string, o: SendOpts = {}) => {
    const v = text.trim(); if (!v || busy) return;
    last.current = { text: v, o }; const ac = new AbortController(); ctl.current = ac; setBusy(true);
    const stamp = new Date().toISOString();
    setMsgs((m) => [...m.filter((x) => !x.err), ...(o.regenerate ? [] : [{ role: "user" as const, content: v, at: stamp, source: o.source, images: o.images?.length }]),
      { role: "assistant" as const, content: "", streaming: true, at: stamp }]);
    let acc = ""; let finished = false;
    const patch = (p: Partial<Msg>) => setMsgs((m) => { const c = [...m]; c[c.length - 1] = { ...c[c.length - 1], ...p }; return c; });
    try {
      await streamTurn({ message: v, conversation_id: cid, farm_id: farmId || null, lang, source: o.source ?? "text", kind: o.kind, regenerate: o.regenerate, images: o.images }, {
        onMeta: (m) => { setCid(m.conversation_id); wr(m.conversation_id); patch({ used: m.used, grounded: m.grounded, lang: m.language }); },
        onDelta: (d) => { acc += d; patch({ content: acc }); },
        onDone: (d) => { finished = true; patch({ id: d.message_id ?? undefined, streaming: false, mode: d.mode as Msg["mode"], used: d.used, grounded: d.grounded, suggestions: d.suggestions, lang: d.language });
          if (d.message_id) reply.current?.({ id: d.message_id, text: acc, lang: d.language, mode: d.mode }); },
      }, ac.signal);
    } catch (e) {
      const aborted = (e as Error).name === "AbortError";
      if (aborted) patch({ streaming: false, stopped: true });          // keep exactly what was shown; the server also keeps it
      else if (!finished) {
        const msg = (e as Error).message || "";
        setMsgs((m) => { const c = [...m]; const lastM = c[c.length - 1]; if (lastM?.streaming && !lastM.content) c.pop(); else if (lastM) c[c.length - 1] = { ...lastM, streaming: false, stopped: true }; return [...c, { role: "assistant", content: msg, err: true }]; });
      }
    } finally { setBusy(false); ctl.current = null; }
  }, [busy, cid, farmId, lang, load]);

  const retry = useCallback(() => { if (last.current) void send(last.current.text, { ...last.current.o, regenerate: false }); }, [send]);
  const regenerate = useCallback(() => { const lu = [...msgs].reverse().find((m) => m.role === "user"); if (lu && cid) { setMsgs((m) => { const c = [...m]; if (c[c.length - 1]?.role === "assistant") c.pop(); return c; }); void send(lu.content, { regenerate: true }); } }, [msgs, cid, send]);
  const rate = useCallback(async (m: Msg, value: 1 | -1) => {
    if (!m.id) return;
    await api("/chatbot/feedback", { json: { message_id: m.id, value } }); setMsgs((l) => l.map((x) => (x.id === m.id ? { ...x, feedback: value } : x)));
  }, []);
  return { cid, msgs, busy, loading, send, stop, retry, regenerate, rate, load, reset };
}
