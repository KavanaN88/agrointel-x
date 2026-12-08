/** Place search through OSM Nominatim, following its usage policy (operations.osmfoundation.org/policies/nominatim):
 *  at most 1 request/second, NO search-as-you-type (a request is only made when the user submits), results cached,
 *  the browser's Referer identifies the app. Coordinates typed into the box never hit the network. */
import { parseCoordinates, type Pt } from "./geometry.js";

export interface Place { name: string; lat: number; lng: number; type: string; bbox: [number, number, number, number] | null }   // bbox = [south, west, north, east]
export type SearchResult =
  | { status: "ok"; places: Place[]; cached?: boolean }
  | { status: "coords"; places: Place[] }
  | { status: "empty"; places: [] }
  | { status: "error"; code: "rate_limited" | "network" | "http" | "bad_response" | "blocked"; places: [] };

export interface Deps { fetch: typeof fetch; now: () => number; sleep: (ms: number) => Promise<void>; url: string }
const defaults = (): Deps => ({ fetch: (...a) => fetch(...a), now: () => Date.now(), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), url: "https://nominatim.openstreetmap.org/search" });

const cache = new Map<string, Place[]>();
let last = 0;
export const _reset = () => { cache.clear(); last = 0; };
const MIN_GAP_MS = 1100;

export async function searchPlaces(query: string, lang: "en" | "kn", signal?: AbortSignal, deps: Deps = defaults()): Promise<SearchResult> {
  const q = query.trim();
  if (q.length < 2) return { status: "empty", places: [] };
  const c = parseCoordinates(q);
  if (c) return { status: "coords", places: [{ name: `${c[0].toFixed(5)}, ${c[1].toFixed(5)}`, lat: c[0], lng: c[1], type: "coordinates", bbox: null }] };
  const key = `${lang}|${q.toLowerCase()}`;
  const hit = cache.get(key);
  if (hit) return hit.length ? { status: "ok", places: hit, cached: true } : { status: "empty", places: [] };
  const wait = last + MIN_GAP_MS - deps.now();
  if (wait > 0) await deps.sleep(wait);                              // never faster than 1 request per second
  last = deps.now();
  try {
    const u = new URL(deps.url);
    u.search = new URLSearchParams({ format: "jsonv2", limit: "5", q, "accept-language": lang, addressdetails: "0" }).toString();
    const r = await deps.fetch(u.toString(), { signal, headers: { Accept: "application/json" } });
    if (r.status === 429) return { status: "error", code: "rate_limited", places: [] };
    if (r.status === 403) return { status: "error", code: "blocked", places: [] };
    if (!r.ok) return { status: "error", code: "http", places: [] };
    const j: unknown = await r.json();
    if (!Array.isArray(j)) return { status: "error", code: "bad_response", places: [] };
    const places: Place[] = j.flatMap((x: Record<string, string | string[]>) => {
      const lat = parseFloat(x.lat as string), lng = parseFloat(x.lon as string);
      if (!Number.isFinite(lat) || !Number.isFinite(lng)) return [];
      const b = Array.isArray(x.boundingbox) ? x.boundingbox.map(parseFloat) : null;
      return [{ name: String(x.display_name ?? q), lat, lng, type: String(x.type ?? ""), bbox: b && b.length === 4 && b.every(Number.isFinite) ? ([b[0], b[2], b[1], b[3]] as Place["bbox"]) : null }];
    });
    cache.set(key, places);
    return places.length ? { status: "ok", places } : { status: "empty", places: [] };
  } catch (e) {
    if ((e as Error).name === "AbortError") return { status: "empty", places: [] };
    return { status: "error", code: "network", places: [] };
  }
}
export type { Pt };
