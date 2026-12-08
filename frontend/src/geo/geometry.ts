/** Pure geometry helpers for the farm boundary (no Leaflet, no React) so they can be unit-tested.
 *  Points are [lat, lng] in WGS84 degrees. The backend (PostGIS) recomputes and validates everything on save. */
export type Pt = [number, number];

const A = 6378137.0;                        // WGS84 semi-major axis (m)
const F = 1 / 298.257223563;
const E2 = F * (2 - F);
const E = Math.sqrt(E2);
const rad = (d: number) => (d * Math.PI) / 180;

/** q(phi) of the authalic (equal-area) latitude. */
function q(phi: number): number {
  const s = Math.sin(phi);
  return (1 - E2) * (s / (1 - E2 * s * s) - (1 / (2 * E)) * Math.log((1 - E * s) / (1 + E * s)));
}
const QP = q(Math.PI / 2);
const RQ = A * Math.sqrt(QP / 2);           // authalic radius (~6371007 m)

const wrapDelta = (d: number) => { while (d > 180) d -= 360; while (d < -180) d += 360; return d; };

/** Area of the polygon on the WGS84 ellipsoid in square metres (equal-area latitude, longitude wrap handled).
 *  Not a latitude/longitude degree approximation. Edges are treated as parallels/meridian-straight segments,
 *  which differs from true geodesics by a negligible amount for farm-sized polygons. */
export function geodesicAreaM2(pts: Pt[]): number {
  if (pts.length < 3) return 0;
  let s = 0;
  for (let i = 0; i < pts.length; i++) {
    const [la1, lo1] = pts[i], [la2, lo2] = pts[(i + 1) % pts.length];
    const b1 = q(rad(la1)) / QP, b2 = q(rad(la2)) / QP;           // sin(authalic latitude)
    s += rad(wrapDelta(lo2 - lo1)) * (2 + b1 + b2);
  }
  return Math.abs((s * RQ * RQ) / 2);
}
export const areaHa = (pts: Pt[]) => geodesicAreaM2(pts) / 10000;
export const m2ToAcres = (m2: number) => m2 / 4046.8564224;

const EPS = 1e-9;                           // ~0.1 mm: points closer than this are the same point
const same = (a: Pt, b: Pt) => Math.abs(a[0] - b[0]) < EPS && Math.abs(a[1] - b[1]) < EPS;
export const distinctCount = (pts: Pt[]) => pts.reduce<Pt[]>((u, p) => (u.some((x) => same(x, p)) ? u : [...u, p]), []).length;

const orient = (a: Pt, b: Pt, c: Pt) => { const v = (b[1] - a[1]) * (c[0] - b[0]) - (b[0] - a[0]) * (c[1] - b[1]); return Math.abs(v) < 1e-15 ? 0 : v > 0 ? 1 : 2; };
const onSeg = (a: Pt, b: Pt, c: Pt) => Math.min(a[0], c[0]) <= b[0] + 1e-15 && b[0] <= Math.max(a[0], c[0]) + 1e-15 && Math.min(a[1], c[1]) <= b[1] + 1e-15 && b[1] <= Math.max(a[1], c[1]) + 1e-15;
export function segmentsIntersect(p1: Pt, q1: Pt, p2: Pt, q2: Pt): boolean {
  const o1 = orient(p1, q1, p2), o2 = orient(p1, q1, q2), o3 = orient(p2, q2, p1), o4 = orient(p2, q2, q1);
  if (o1 !== o2 && o3 !== o4) return true;
  return (o1 === 0 && onSeg(p1, p2, q1)) || (o2 === 0 && onSeg(p1, q2, q1)) || (o3 === 0 && onSeg(p2, p1, q2)) || (o4 === 0 && onSeg(p2, q1, q2));
}
/** True when any two non-adjacent edges of the closed ring touch or cross. */
export function selfIntersects(pts: Pt[]): boolean {
  const n = pts.length;
  if (n < 4) return false;
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (j === i + 1 || (i === 0 && j === n - 1)) continue;                // neighbours share a vertex
      if (segmentsIntersect(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n])) return true;
    }
  }
  return false;
}

export type BoundaryStatus = "empty" | "few" | "self_intersect" | "out_of_range" | "zero_area" | "too_small" | "too_large" | "ok";
export interface Validation { status: BoundaryStatus; ok: boolean; areaM2: number; areaHa: number; count: number }
export const MIN_HA = 0.01, MAX_HA = 5000;           // same limits as the backend

export function validateBoundary(pts: Pt[]): Validation {
  const mk = (status: BoundaryStatus, area = 0): Validation => ({ status, ok: status === "ok", areaM2: area, areaHa: area / 10000, count: pts.length });
  if (pts.length === 0) return mk("empty");
  if (pts.some(([la, lo]) => !Number.isFinite(la) || !Number.isFinite(lo) || Math.abs(la) > 90 || Math.abs(lo) > 180)) return mk("out_of_range");
  if (distinctCount(pts) < 3) return mk("few");
  if (selfIntersects(pts)) return mk("self_intersect", geodesicAreaM2(pts));
  const a = geodesicAreaM2(pts);
  if (a < 1) return mk("zero_area", a);
  if (a / 10000 < MIN_HA) return mk("too_small", a);
  if (a / 10000 > MAX_HA) return mk("too_large", a);
  return mk("ok", a);
}

export function centroid(pts: Pt[]): Pt | null {
  if (!pts.length) return null;
  const mean: Pt = [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length];
  if (pts.length < 3) return mean;
  let a = 0, cx = 0, cy = 0;                                   // planar centroid in degrees (fine at farm scale)
  for (let i = 0; i < pts.length; i++) {
    const [y1, x1] = pts[i], [y2, x2] = pts[(i + 1) % pts.length];
    const c = x1 * y2 - x2 * y1; a += c; cx += (x1 + x2) * c; cy += (y1 + y2) * c;
  }
  return Math.abs(a) < 1e-18 ? mean : [cy / (3 * a), cx / (3 * a)];
}

export const toGeoJSON = (pts: Pt[]): GeoJSON.Polygon => ({ type: "Polygon", coordinates: [[...pts, pts[0]].map(([la, lo]) => [lo, la])] });
export function fromGeoJSON(g: GeoJSON.Polygon | null | undefined): Pt[] {
  const ring = g?.coordinates?.[0];
  if (!Array.isArray(ring) || ring.length < 4) return [];
  const pts = ring.slice(0, -1).map(([lo, la]) => [la, lo] as Pt);
  return pts.every(([la, lo]) => Number.isFinite(la) && Number.isFinite(lo)) ? pts : [];
}

// ---- vertex edits
export const midpoint = (a: Pt, b: Pt): Pt => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
export const insertAfter = (pts: Pt[], i: number, p: Pt): Pt[] => [...pts.slice(0, i + 1), p, ...pts.slice(i + 1)];
export const removeAt = (pts: Pt[], i: number): Pt[] => pts.filter((_, j) => j !== i);
export const moveAt = (pts: Pt[], i: number, p: Pt): Pt[] => pts.map((v, j) => (j === i ? p : v));

// ---- undo / redo history
export interface Hist { past: Pt[][]; present: Pt[]; future: Pt[][] }
const LIMIT = 100;
export const newHist = (present: Pt[] = []): Hist => ({ past: [], present, future: [] });
export const push = (h: Hist, next: Pt[]): Hist => ({ past: [...h.past, h.present].slice(-LIMIT), present: next, future: [] });
export const undo = (h: Hist): Hist => (h.past.length ? { past: h.past.slice(0, -1), present: h.past[h.past.length - 1], future: [h.present, ...h.future] } : h);
export const redo = (h: Hist): Hist => (h.future.length ? { past: [...h.past, h.present], present: h.future[0], future: h.future.slice(1) } : h);
export const canUndo = (h: Hist) => h.past.length > 0;
export const canRedo = (h: Hist) => h.future.length > 0;

/** Accepts "12.97, 77.59", "12.97 77.59" or "12.97N 77.59E". Returns null when the text is not a coordinate pair. */
export function parseCoordinates(text: string): Pt | null {
  const m = text.trim().match(/^([+-]?\d{1,3}(?:\.\d+)?)\s*°?\s*([NSns])?\s*[,;\s]\s*([+-]?\d{1,3}(?:\.\d+)?)\s*°?\s*([EWew])?$/);
  if (!m) return null;
  let la = parseFloat(m[1]), lo = parseFloat(m[3]);
  if (m[2] && /s/i.test(m[2])) la = -Math.abs(la);
  if (m[4] && /w/i.test(m[4])) lo = -Math.abs(lo);
  if (Math.abs(la) > 90 && Math.abs(lo) <= 90) [la, lo] = [lo, la];      // entered as lng, lat
  return Math.abs(la) <= 90 && Math.abs(lo) <= 180 ? [la, lo] : null;
}
