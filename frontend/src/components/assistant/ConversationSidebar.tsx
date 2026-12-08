import { useEffect, useState } from "react";
import { api, download } from "../../api";
import { useT } from "../../i18n";
import { fmtDate } from "../common";
import { useA } from "./strings";
import Ico from "./Ico";
import type { Conv } from "./types";

interface Props { cid: string | null; farmId: string; refreshKey: string; open: boolean; onClose: () => void; onOpen: (id: string) => void; onNew: () => void; onDeleted: (id: string) => void }

/** History for the signed-in farmer only (the API filters by user). Search, rename, delete with confirmation, export. */
export default function ConversationSidebar({ cid, farmId, refreshKey, open, onClose, onOpen, onNew, onDeleted }: Props) {
  const a = useA(); const { lang } = useT();
  const [list, setList] = useState<Conv[] | null>(null); const [q, setQ] = useState(""); const [scope, setScope] = useState(false);
  const [edit, setEdit] = useState(""); const [title, setTitle] = useState(""); const [del, setDel] = useState(""); const [err, setErr] = useState("");
  useEffect(() => {
    const t = setTimeout(() => {
      const p = new URLSearchParams(); if (q.trim()) p.set("q", q.trim()); if (scope && farmId) p.set("farm_id", farmId);
      api<Conv[]>(`/chatbot/conversations${p.size ? "?" + p : ""}`).then((r) => { setList(r); setErr(""); }).catch((e) => { setList([]); setErr((e as Error).message); });
    }, q ? 250 : 0);
    return () => clearTimeout(t);
  }, [q, scope, farmId, refreshKey]);
  const rename = async (id: string) => {
    const v = title.trim(); if (!v) return setEdit("");
    try { await api(`/chatbot/conversations/${id}`, { method: "PATCH", json: { title: v } }); setList((l) => l && l.map((c) => (c.id === id ? { ...c, title: v } : c))); } catch (e) { setErr((e as Error).message); }
    setEdit("");
  };
  const remove = async (id: string) => {
    try { await api(`/chatbot/conversations/${id}`, { method: "DELETE" }); setList((l) => l && l.filter((c) => c.id !== id)); onDeleted(id); } catch (e) { setErr((e as Error).message); }
    setDel("");
  };
  return (
    <aside className={`as-side ${open ? "open" : ""}`} aria-label={a("history")}>
      <div className="as-side-h"><b>{a("history")}</b><button type="button" className="as-ib sm" onClick={onClose} aria-label={a("cancel")}><Ico n="x" s={16} /></button></div>
      <button type="button" className="as-new" onClick={() => { onNew(); onClose(); }}><Ico n="plus" s={16} />{a("newChat")}</button>
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={a("search")} aria-label={a("search")} maxLength={80} />
      {farmId && <label className="as-scope"><input type="checkbox" checked={scope} onChange={(e) => setScope(e.target.checked)} />{a("thisFarm")}</label>}
      {err && <p className="as-err" role="alert">{err}</p>}
      <ul>
        {list === null && <li className="as-empty">…</li>}
        {list?.length === 0 && !err && <li className="as-empty">{a("noHist")}</li>}
        {list?.map((c) => (
          <li key={c.id} className={c.id === cid ? "on" : ""}>
            {edit === c.id
              ? <form onSubmit={(e) => { e.preventDefault(); void rename(c.id); }}><input autoFocus value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} aria-label={a("rename")} /><button className="as-ib sm" aria-label={a("save")}>✓</button></form>
              : <button type="button" className="as-ci" onClick={() => { onOpen(c.id); onClose(); }}><b>{c.title}</b><small>{fmtDate(c.updated_at, lang)} · {c.messages}</small></button>}
            {edit !== c.id && (del === c.id
              ? <span className="as-cf"><button type="button" onClick={() => void remove(c.id)}>{a("del")}</button><button type="button" onClick={() => setDel("")}>{a("cancel")}</button></span>
              : <span className="as-ca">
                <button type="button" className="as-ib sm" onClick={() => { setEdit(c.id); setTitle(c.title); }} aria-label={a("rename")} title={a("rename")}><Ico n="edit" s={14} /></button>
                <button type="button" className="as-ib sm" onClick={() => void download(`/chatbot/conversations/${c.id}/export`, "agriagent-chat.md").catch((e) => setErr((e as Error).message))} aria-label={a("export")} title={a("export")}><Ico n="dl" s={14} /></button>
                <button type="button" className="as-ib sm" onClick={() => setDel(c.id)} aria-label={a("del")} title={a("del")}><Ico n="trash" s={14} /></button></span>)}
          </li>))}
      </ul>
    </aside>
  );
}
