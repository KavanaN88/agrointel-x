const BASE = ((import.meta.env.VITE_API_BASE_URL ?? import.meta.env.VITE_API_URL) as string | undefined)?.replace(/\/+$/, "") ?? "";
const K = { a: "agri.access", r: "agri.refresh" };

export class ApiError extends Error {
  constructor(public status: number, message: string, public detail?: unknown) { super(message); }
}
const get = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const set = (k: string, v: string | null) => { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* storage unavailable */ } };

export const tokens = {
  save(access: string, refresh: string) { set(K.a, access); set(K.r, refresh); },
  clear() { set(K.a, null); set(K.r, null); },
  has: () => !!get(K.r),
};
let onLogout: () => void = () => {};
export const setLogoutHandler = (fn: () => void) => { onLogout = fn; };
let refreshing: Promise<boolean> | null = null;

async function refresh(): Promise<boolean> {
  const rt = get(K.r);
  if (!rt) return false;
  refreshing ??= fetch(`${BASE}/api/auth/refresh`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: rt }) })
    .then(async (r) => { if (!r.ok) return false; const j = await r.json(); tokens.save(j.access_token, j.refresh_token); return true; })
    .catch(() => false)
    .finally(() => { refreshing = null; });
  return refreshing;
}

async function raw(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  const a = get(K.a);
  if (a) headers.set("Authorization", `Bearer ${a}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  let res: Response;
  try { res = await fetch(`${BASE}/api${path}`, { ...init, headers }); }
  catch { throw new ApiError(0, "Cannot reach the server. Is the backend running on port 8000?"); }
  if (res.status === 401 && retry && !path.startsWith("/auth/login") && !path.startsWith("/auth/refresh")) {
    if (await refresh()) return raw(path, init, false);
    tokens.clear(); onLogout();
  }
  return res;
}

/** Authenticated fetch with token refresh, for streaming responses. */
export const apiFetch = raw;

function message(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => (d?.msg ? `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}` : String(d))).join("; ");
  if (detail && typeof detail === "object" && "password" in detail) return (detail as { password: string[] }).password.join(", ");
  return fallback;
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const res = await raw(path, json !== undefined ? { ...rest, body: JSON.stringify(json), method: rest.method ?? "POST" } : rest);
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, message(body?.detail, `Request failed (${res.status})`), body?.detail);
  return body as T;
}

/** Authenticated image fetch, returned as a blob URL (the NDVI images are stored in PostgreSQL). */
export async function blobUrl(path: string): Promise<string> {
  const res = await raw(path);
  if (!res.ok) throw new ApiError(res.status, "Image not available");
  return URL.createObjectURL(await res.blob());
}
export async function download(path: string, filename: string) {
  const u = await blobUrl(path);
  const a = document.createElement("a"); a.href = u; a.download = filename; a.style.display = "none"; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(u), 5000);
}
