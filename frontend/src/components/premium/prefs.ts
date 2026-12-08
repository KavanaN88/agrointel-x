import { useEffect, useState } from "react";

/** True when the user asked the OS/browser for reduced motion. */
export function useReducedMotion(): boolean {
  const q = typeof window !== "undefined" ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  const [v, setV] = useState(!!q?.matches);
  useEffect(() => { if (!q) return; const f = () => setV(q.matches); q.addEventListener("change", f); return () => q.removeEventListener("change", f); }, [q]);
  return v;
}

export type GlobeSetting = "auto" | "full" | "lite" | "off";
export type GlobeMode = "full" | "lite" | "off";
const KEY = "agri.3d";
const read = (): GlobeSetting => { try { const v = localStorage.getItem(KEY); return v === "full" || v === "lite" || v === "off" ? v : "auto"; } catch { return "auto"; } };
declare global { interface Navigator { connection?: { saveData?: boolean }; deviceMemory?: number } }

/** Lightweight mode is chosen automatically on small screens, low-memory/low-core devices and data-saver; the user can override. */
export function autoMode(): GlobeMode {
  if (typeof window === "undefined") return "full";
  const weak = (navigator.hardwareConcurrency ?? 8) <= 4 || (navigator.deviceMemory ?? 8) <= 4 || navigator.connection?.saveData === true;
  return window.innerWidth < 760 || weak ? "lite" : "full";
}
export function useGlobeMode(): [GlobeMode, GlobeSetting, (s: GlobeSetting) => void] {
  const [s, setS] = useState<GlobeSetting>(read);
  const set = (v: GlobeSetting) => { setS(v); try { localStorage.setItem(KEY, v); } catch { /* storage unavailable */ } };
  return [s === "auto" ? autoMode() : s, s, set];
}
