import { apiFetch, ApiError } from "../../api";
import type { Lang, Used } from "./types";

export interface Turn {
  message: string; conversation_id?: string | null; farm_id?: string | null; lang: Lang; source: "text" | "voice"; kind?: string; regenerate?: boolean; images?: File[];
}
export interface Handlers {
  onMeta: (m: { conversation_id: string; user_message_id: string | null; language: Lang; grounded: boolean; intent: string | null; used: Used[]; llm: boolean }) => void;
  onDelta: (t: string) => void;
  onDone: (d: { message_id: string | null; mode: string; used: Used[]; grounded: boolean; suggestions: string[]; llm_error: string | null; language: Lang }) => void;
}

/** POST /chatbot/message/stream and read server-sent events. Rejects with ApiError (HTTP problem) or Error (stream problem).
 *  Aborting through `signal` stops the request; the server keeps whatever text had already been shown. */
export async function streamTurn(t: Turn, h: Handlers, signal: AbortSignal): Promise<void> {
  const f = new FormData();
  f.set("message", t.message); f.set("lang", t.lang); f.set("source", t.source); f.set("kind", t.kind ?? "crop"); f.set("regenerate", t.regenerate ? "true" : "false");
  if (t.conversation_id) f.set("conversation_id", t.conversation_id);
  if (t.farm_id) f.set("farm_id", t.farm_id);
  (t.images ?? []).forEach((x) => f.append("images", x, x.name));
  const res = await apiFetch("/chatbot/message/stream", { method: "POST", body: f, signal });
  if (!res.ok) {
    const b = await res.json().catch(() => null);
    const d = b?.detail; throw new ApiError(res.status, typeof d === "string" ? d : Array.isArray(d) ? d.map((x: { msg?: string }) => x.msg).join("; ") : `Request failed (${res.status})`);
  }
  if (!res.body) throw new Error("This browser cannot read streamed answers.");
  const rd = res.body.getReader(); const dec = new TextDecoder(); let buf = ""; let finished = false;
  for (;;) {
    const { value, done } = await rd.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let k: number;
    while ((k = buf.indexOf("\n\n")) >= 0) {
      const blk = buf.slice(0, k); buf = buf.slice(k + 2);
      const ev = /^event: (.*)$/m.exec(blk)?.[1]; const dt = /^data: (.*)$/m.exec(blk)?.[1];
      if (!ev || !dt) continue;
      const d = JSON.parse(dt);
      if (ev === "meta") h.onMeta(d); else if (ev === "delta") h.onDelta(d.text); else if (ev === "done") { finished = true; h.onDone(d); } else if (ev === "error") throw new Error(d.message);
    }
  }
  if (!finished) throw new Error("The answer was cut off.");
}
