import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ImageOverlay, MapContainer, Marker, Polygon, Polyline, TileLayer, useMap, useMapEvents } from "react-leaflet";
import L from "leaflet";
import { api, blobUrl } from "../api";
import { useT } from "../i18n";
import { searchPlaces, type Place, type SearchResult } from "../geo/geocode";
import { BASE_LAYERS, INDIA_CENTER, INDIA_ZOOM, layerById, type LayerId } from "./mapLayers";
import {
  areaHa, canRedo, canUndo, centroid, fromGeoJSON, insertAfter, m2ToAcres, midpoint, moveAt, newHist, push, redo, removeAt, toGeoJSON, undo,
  validateBoundary, type Hist, type Pt,
} from "../geo/geometry";

// Re-exported so other pages keep importing from here.
export { areaHa, fromGeoJSON, toGeoJSON };

const icon = (cls: string, size: number) => L.divIcon({ className: `fm-vtx ${cls}`, html: "<span></span>", iconSize: [size, size], iconAnchor: [size / 2, size / 2] });
const coarse = typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches;
const SZ = coarse ? 34 : 24;
const ICONS = { vtx: icon("", SZ), first: icon("first", SZ), sel: icon("sel", SZ), mid: icon("mid", coarse ? 26 : 18), pin: L.divIcon({ className: "fm-pin", html: "<span></span>", iconSize: [26, 26], iconAnchor: [13, 13] }) };

interface Obs { id: string; acquired_at: string; source: string; usable: boolean; has_image: boolean; ndvi_bounds: [[number, number], [number, number]] | null }

/** Map events: add points on click (with guards against drag/zoom/pinch), cursor tracking, view helpers. */
function Interaction({ drawing, onAdd, onCursor, suppress }: { drawing: boolean; onAdd: (p: Pt) => void; onCursor: (p: Pt | null) => void; suppress: React.MutableRefObject<number> }) {
  const hold = (ms = 350) => { suppress.current = Date.now() + ms; };
  const raf = useRef(0);
  useMapEvents({
    dragstart: () => hold(60000), dragend: () => hold(), zoomstart: () => hold(60000), zoomend: () => hold(), movestart: () => hold(60000), moveend: () => hold(),
    click: (e) => { if (drawing && Date.now() > suppress.current) onAdd([e.latlng.lat, e.latlng.lng]); },
    mousemove: (e) => { const p: Pt = [e.latlng.lat, e.latlng.lng]; cancelAnimationFrame(raf.current); raf.current = requestAnimationFrame(() => onCursor(p)); },
    mouseout: () => onCursor(null),
  });
  useEffect(() => () => cancelAnimationFrame(raf.current), []);
  return null;
}

function ScaleBar() {
  const map = useMap();
  useEffect(() => { const c = L.control.scale({ imperial: false, position: "bottomleft" }).addTo(map); return () => { c.remove(); }; }, [map]);
  return null;
}

/** Exposes the Leaflet map to the toolbar that lives outside the map element. */
function Expose({ target }: { target: React.MutableRefObject<L.Map | null> }) {
  const map = useMap();
  useEffect(() => { target.current = map; return () => { target.current = null; }; }, [map, target]);
  return null;
}

/** Dashed rubber-band line from the last point to the cursor while drawing. */
function Rubber({ pts, cursor, on }: { pts: Pt[]; cursor: Pt | null; on: boolean }) {
  if (!on || !cursor || pts.length === 0) return null;
  return (
    <>
      <Polyline positions={[pts[pts.length - 1], cursor]} interactive={false} pathOptions={{ color: "#20E39A", weight: 2.5, dashArray: "6 8", opacity: 0.95 }} />
      {pts.length >= 2 && <Polyline positions={[cursor, pts[0]]} interactive={false} pathOptions={{ color: "#20E39A", weight: 1.5, dashArray: "2 8", opacity: 0.55 }} />}
    </>
  );
}

function CursorReadout({ cursor, label }: { cursor: Pt | null; label: string }) {
  return <div className="fm-coords" aria-hidden="true">{cursor ? `${label}: ${cursor[0].toFixed(5)}, ${cursor[1].toFixed(5)}` : ""}</div>;
}

interface Props { value: Pt[]; onChange: (p: Pt[]) => void; farmId?: string; startCenter?: Pt }

export default function MapDraw({ value, onChange, farmId, startCenter }: Props) {
  const { t, lang } = useT();
  const wrap = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const suppress = useRef(0);
  const dragging = useRef(false);
  const emitted = useRef<Pt[]>(value);
  const [hist, setHist] = useState<Hist>(() => newHist(value));
  const [closed, setClosed] = useState(value.length >= 3);
  const [drag, setDrag] = useState<{ i: number; p: Pt } | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [cursor, setCursor] = useState<Pt | null>(null);
  const [layer, setLayer] = useState<LayerId>("satellite");
  const [fs, setFs] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [tiles, setTiles] = useState<{ loaded: number; failed: number }>({ loaded: 0, failed: 0 });

  // ---- sync with the parent (used when an existing farm is loaded asynchronously)
  useEffect(() => {
    if (value === emitted.current) return;
    emitted.current = value;
    setHist(newHist(value)); setClosed(value.length >= 3); setSel(null); setConfirmClear(false);
    if (value.length >= 3) requestAnimationFrame(() => mapRef.current?.fitBounds(L.latLngBounds(value), { padding: [40, 40], maxZoom: 18 }));
  }, [value]);

  const commit = useCallback((next: Pt[], h: Hist) => { emitted.current = next; setHist(h); onChange(next); }, [onChange]);
  const edit = useCallback((next: Pt[]) => commit(next, push(hist, next)), [commit, hist]);

  const pts = drag ? moveAt(hist.present, drag.i, drag.p) : hist.present;
  const v = useMemo(() => validateBoundary(pts), [pts]);
  const drawing = !closed;
  const ctr = useMemo(() => centroid(pts), [pts]);

  // ---- actions
  const addPoint = (p: Pt) => { setSearchPin(null); setConfirmClear(false); edit([...hist.present, p]); setSel(hist.present.length); };
  const doUndo = () => { const h = undo(hist); emitted.current = h.present; setHist(h); onChange(h.present); if (h.present.length < 3) setClosed(false); setSel(null); };
  const doRedo = () => { const h = redo(hist); emitted.current = h.present; setHist(h); onChange(h.present); setSel(null); };
  const finish = () => { if (hist.present.length >= 3) { setClosed(true); setSel(null); } };
  const clearAll = () => { setConfirmClear(false); setClosed(false); setSel(null); edit([]); };
  const removeSel = () => { if (sel === null) return; const next = removeAt(hist.present, sel); edit(next); setSel(null); if (next.length < 3) setClosed(false); };
  const addAtCentre = () => { const c = mapRef.current?.getCenter(); if (c && drawing) addPoint([c.lat, c.lng]); };
  const centreOnFarm = () => { const m = mapRef.current; if (m && pts.length) m.fitBounds(L.latLngBounds(pts), { padding: [40, 40], maxZoom: 18 }); };

  // ---- keyboard: Ctrl/Cmd+Z, Ctrl+Y, Delete, Esc
  const onKey = (e: React.KeyboardEvent) => {
    const tag = (e.target as HTMLElement).tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? doRedo() : doUndo(); }
    else if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); doRedo(); }
    else if ((e.key === "Delete" || e.key === "Backspace") && sel !== null) { e.preventDefault(); removeSel(); }
    else if (e.key === "Escape") { if (fs) setFs(false); else setSel(null); }
  };

  // ---- full screen (CSS based, works on every browser including iOS)
  useEffect(() => {
    if (!fs) return;
    const prev = document.body.style.overflow; document.body.style.overflow = "hidden";
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setFs(false); };
    window.addEventListener("keydown", esc);
    return () => { document.body.style.overflow = prev; window.removeEventListener("keydown", esc); };
  }, [fs]);
  useEffect(() => { const id = setTimeout(() => mapRef.current?.invalidateSize(), 60); return () => clearTimeout(id); }, [fs]);

  // ---- place search (Nominatim policy: only on submit, <=1 req/s, cached)
  const [q, setQ] = useState("");
  const [res, setRes] = useState<SearchResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [searchPin, setSearchPin] = useState<Place | null>(null);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const goTo = (p: Place) => {
    const m = mapRef.current; if (!m) return;
    setSearchPin(p); setRes(null);
    if (p.bbox) m.fitBounds([[p.bbox[0], p.bbox[1]], [p.bbox[2], p.bbox[3]]], { maxZoom: 17 }); else m.flyTo([p.lat, p.lng], 16);
  };
  async function submitSearch(e?: { preventDefault: () => void }) {
    e?.preventDefault();
    if (busy || q.trim().length < 2) return;
    abort.current?.abort(); abort.current = new AbortController();
    setBusy(true); setRes(null);
    const r = await searchPlaces(q, lang, abort.current.signal);
    setBusy(false); setRes(r);
    if (r.status === "coords" || (r.status === "ok" && r.places.length === 1)) goTo(r.places[0]);
  }

  // ---- analysis layers from real backend outputs (processed observations stored in PostgreSQL)
  const [obs, setObs] = useState<Obs | null | undefined>(farmId ? undefined : null);
  const [show, setShow] = useState<{ ndvi: boolean; stress: boolean }>({ ndvi: false, stress: false });
  const [imgs, setImgs] = useState<{ ndvi?: string; stress?: string }>({});
  const [imgErr, setImgErr] = useState<{ ndvi?: boolean; stress?: boolean }>({});
  useEffect(() => {
    if (!farmId) { setObs(null); return; }
    let live = true;
    api<Obs[]>(`/farms/${farmId}/observations?limit=10`).then((o) => { if (live) setObs(o.find((x) => x.usable && x.has_image && x.ndvi_bounds) ?? null); }).catch(() => { if (live) setObs(null); });
    return () => { live = false; };
  }, [farmId]);
  useEffect(() => () => { Object.values(imgs).forEach((u) => u && URL.revokeObjectURL(u)); }, [imgs]);
  const toggle = async (k: "ndvi" | "stress") => {
    const on = !show[k]; setShow((s) => ({ ...s, [k]: on }));
    if (on && obs && !imgs[k]) {
      try { const u = await blobUrl(`/observations/${obs.id}/${k === "ndvi" ? "ndvi.png" : "stress.png"}`); setImgs((m) => ({ ...m, [k]: u })); setImgErr((m) => ({ ...m, [k]: false })); }
      catch { setImgErr((m) => ({ ...m, [k]: true })); setShow((s) => ({ ...s, [k]: false })); }
    }
  };

  // ---- derived UI text
  const base = layerById(layer);
  const mode = pts.length === 0 ? "idle" : drawing ? (pts.length >= 3 ? "draw_close" : "draw") : "edit";
  const polyColor = v.status === "self_intersect" || v.status === "out_of_range" ? "#FF646B" : v.ok || pts.length < 3 ? "#20E39A" : "#FFBF47";
  const tilesDown = tiles.failed >= 3 && tiles.loaded === 0;
  const tileHandlers = { tileload: () => setTiles((s) => (s.loaded > 20 ? s : { ...s, loaded: s.loaded + 1 })), tileerror: () => setTiles((s) => ({ ...s, failed: s.failed + 1 })) };
  useEffect(() => setTiles({ loaded: 0, failed: 0 }), [layer]);
  const sdate = obs ? new Date(obs.acquired_at).toLocaleDateString(lang === "kn" ? "kn-IN" : "en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "";

  return (
    <div ref={wrap} className={`fm ${fs ? "fs" : ""}`} onKeyDown={onKey}>
      {/* ---------- toolbar ---------- */}
      <div className="fm-bar" role="toolbar" aria-label={t("farm.boundary")}>
        <div className="fm-search" role="search">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("mp.search.placeholder")} aria-label={t("mp.search.placeholder")} autoComplete="off" enterKeyHint="search" onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); submitSearch(); } }} />
          <button type="button" onClick={() => submitSearch()} className="fm-btn primary" disabled={busy || q.trim().length < 2} title={t("mp.search.hint")} aria-label={t("mp.search.go")}>{busy ? <i className="fm-spin" /> : "⌕"}<span className="fm-lbl">{t("mp.search.go")}</span></button>
          {res && res.status === "ok" && res.places.length > 1 && (
            <ul className="fm-results" role="listbox" aria-label={t("mp.search.results")}>
              {res.places.map((p, i) => <li key={i} role="option" aria-selected={false}><button type="button" onClick={() => goTo(p)}>{p.name}</button></li>)}
            </ul>
          )}
        </div>
        <div className="fm-tools">
          <button type="button" className="fm-btn" onClick={doUndo} disabled={!canUndo(hist)} title={`${t("mp.undo")} (Ctrl+Z)`} aria-label={t("mp.undo")}>↶<span className="fm-lbl">{t("mp.undo")}</span></button>
          <button type="button" className="fm-btn" onClick={doRedo} disabled={!canRedo(hist)} title={`${t("mp.redo")} (Ctrl+Y)`} aria-label={t("mp.redo")}>↷<span className="fm-lbl">{t("mp.redo")}</span></button>
          {drawing
            ? <button type="button" className="fm-btn" onClick={finish} disabled={hist.present.length < 3} title={t("mp.finish")}>✓<span className="fm-lbl">{t("mp.finish")}</span></button>
            : <button type="button" className="fm-btn" onClick={() => setClosed(false)} title={t("mp.resume")}>＋<span className="fm-lbl">{t("mp.resume")}</span></button>}
          {confirmClear ? (
            <span className="fm-confirm" role="alertdialog" aria-label={t("mp.clear.confirm")}>
              <span>{t("mp.clear.confirm")}</span>
              <button type="button" className="fm-btn danger" onClick={clearAll} autoFocus>{t("mp.clear.yes")}</button>
              <button type="button" className="fm-btn" onClick={() => setConfirmClear(false)}>{t("mp.clear.no")}</button>
            </span>
          ) : (
            <button type="button" className="fm-btn" onClick={() => setConfirmClear(true)} disabled={!hist.present.length} title={t("mp.clear")} aria-label={t("mp.clear")}>🗑<span className="fm-lbl">{t("mp.clear")}</span></button>
          )}
        </div>
        <div className="fm-chips">
          <span className={`fm-chip area ${v.areaHa > 0 && v.status !== "few" ? "on" : ""}`} aria-live="polite">{v.areaHa > 0 && v.status !== "few" && v.status !== "empty" ? t("mp.area", { v: v.areaHa.toFixed(2) }) : t("mp.area.empty")}</span>
        </div>
      </div>
      {res && (res.status === "empty" || res.status === "error") && (
        <p className="fm-note warn" role="status">{res.status === "empty" ? t("mp.search.none") : t(`mp.search.err.${res.code}`)}</p>
      )}

      {/* ---------- map ---------- */}
      <div className="fm-stage">
        <MapContainer center={pts[0] ?? startCenter ?? INDIA_CENTER} zoom={pts.length >= 3 ? 17 : startCenter ? 16 : INDIA_ZOOM} className="fm-map" scrollWheelZoom doubleClickZoom={false} zoomControl maxZoom={20}
          bounds={pts.length >= 3 ? L.latLngBounds(pts).pad(0.3) : undefined} boundsOptions={{ maxZoom: 18 }}>
          <Expose target={mapRef} />
          <ScaleBar />
          <TileLayer key={`${base.id}-base`} {...base.tiles} eventHandlers={tileHandlers} />
          {base.labels && <TileLayer key={`${base.id}-labels`} {...base.labels} />}
          <Interaction drawing={drawing} onAdd={addPoint} onCursor={setCursor} suppress={suppress} />

          {obs && imgs.ndvi && show.ndvi && obs.ndvi_bounds && <ImageOverlay url={imgs.ndvi} bounds={obs.ndvi_bounds} opacity={0.85} />}
          {obs && imgs.stress && show.stress && obs.ndvi_bounds && <ImageOverlay url={imgs.stress} bounds={obs.ndvi_bounds} opacity={0.9} />}

          {pts.length >= 3 && closed && (
            <Polygon positions={pts} interactive pathOptions={{ color: polyColor, weight: 3, fillColor: "#16C784", fillOpacity: v.ok ? 0.26 : 0.18, lineJoin: "round", className: `fm-poly ${v.ok ? "" : "bad"}` }} />
          )}
          {pts.length >= 2 && !closed && <Polyline positions={pts} interactive={false} pathOptions={{ color: polyColor, weight: 3, className: "fm-line" }} />}
          <Rubber pts={pts} cursor={cursor} on={drawing && !drag} />

          {pts.map((p, i) => (
            <Marker key={i} position={p} draggable keyboard title={t("mp.vertex", { n: i + 1 })} zIndexOffset={sel === i ? 1000 : 0}
              icon={sel === i ? ICONS.sel : i === 0 && drawing && pts.length >= 3 ? ICONS.first : ICONS.vtx}
              eventHandlers={{
                dragstart: () => { dragging.current = true; suppress.current = Date.now() + 60000; } /* no state change here that swaps the icon: replacing the icon element would cancel the drag */,
                drag: (e) => { if (!dragging.current) return; const ll = (e.target as L.Marker).getLatLng(); setDrag({ i, p: [ll.lat, ll.lng] }); },
                dragend: (e) => { dragging.current = false; const ll = (e.target as L.Marker).getLatLng(); setDrag(null); setSel(i); suppress.current = Date.now() + 350; edit(moveAt(hist.present, i, [ll.lat, ll.lng])); },
                click: () => { if (i === 0 && drawing && hist.present.length >= 3) finish(); else setSel(i); },
              }} />
          ))}
          {closed && !drag && pts.length >= 3 && pts.map((p, i) => {
            const next = pts[(i + 1) % pts.length];
            return <Marker key={`m${i}`} position={midpoint(p, next)} icon={ICONS.mid} keyboard={false} title={t("mp.mid")} zIndexOffset={-100}
              eventHandlers={{ click: () => { const m = midpoint(p, next); edit(insertAfter(hist.present, i, m)); setSel(i + 1); } }} />;
          })}
          {searchPin && <Marker position={[searchPin.lat, searchPin.lng]} icon={ICONS.pin} interactive={false} />}
          <CursorReadout cursor={cursor} label={t("mp.info.cursor")} />
        </MapContainer>

        {/* layer selector and map buttons sit outside the Leaflet element so they never create stray points */}
        <div className="fm-layers" role="radiogroup" aria-label={t("mp.layers")}>
          {BASE_LAYERS.map((l) => (
            <button key={l.id} type="button" role="radio" aria-checked={layer === l.id} className={layer === l.id ? "on" : ""} onClick={() => setLayer(l.id)}>{t(`mp.layer.${l.id}`)}</button>
          ))}
        </div>
        <div className="fm-side">
          <button type="button" className="fm-btn sq" onClick={centreOnFarm} disabled={!pts.length} title={t("mp.center")} aria-label={t("mp.center")}>◎</button>
          <button type="button" className="fm-btn sq" onClick={addAtCentre} disabled={!drawing} title={t("mp.add_center")} aria-label={t("mp.add_center")}>✚</button>
          <button type="button" className="fm-btn sq" onClick={removeSel} disabled={sel === null} title={t("mp.remove_vertex")} aria-label={t("mp.remove_vertex")}>⌫</button>
          <button type="button" className="fm-btn sq" onClick={() => setFs((x) => !x)} aria-pressed={fs} title={fs ? t("mp.exit_fullscreen") : t("mp.fullscreen")} aria-label={fs ? t("mp.exit_fullscreen") : t("mp.fullscreen")}>{fs ? "⤡" : "⤢"}</button>
        </div>
        <div className={`fm-mode ${mode}`} role="status" aria-live="polite">{t(`mp.mode.${mode}`)}</div>
        {tilesDown && <div className="fm-overlay err" role="alert">{t("mp.tiles.error")}</div>}
        {!tilesDown && tiles.loaded === 0 && <div className="fm-overlay" aria-hidden="true">{t("mp.tiles.loading")}</div>}
      </div>

      {/* ---------- validation + info + analysis ---------- */}
      <p className={`fm-status ${v.ok ? "ok" : v.status === "empty" ? "idle" : "bad"}`} role="status" aria-live="polite">{t(`boundary.${v.status}`)}</p>
      <div className="fm-panels">
        <section className="fm-card" aria-label={t("mp.info")}>
          <h4>{t("mp.info")}</h4>
          <dl>
            <dt>{t("mp.info.area")}</dt><dd>{v.areaM2 > 0 ? `${v.areaHa.toFixed(2)} ha · ${Math.round(v.areaM2).toLocaleString()} m² · ${m2ToAcres(v.areaM2).toFixed(2)} ac` : "—"}</dd>
            <dt>{t("mp.info.points")}</dt><dd>{pts.length}</dd>
            <dt>{t("mp.info.centre")}</dt><dd>{ctr ? `${ctr[0].toFixed(5)}, ${ctr[1].toFixed(5)}` : "—"}</dd>
            <dt>{t("mp.info.status")}</dt><dd className={v.ok ? "ok" : v.status === "empty" ? "" : "bad"}>{t(`boundary.${v.status}`)}</dd>
            <dt>{t("mp.info.selected")}</dt><dd>{sel !== null && pts[sel] ? `#${sel + 1} · ${pts[sel][0].toFixed(6)}, ${pts[sel][1].toFixed(6)}` : t("mp.info.none")}</dd>
          </dl>
        </section>
        <section className="fm-card" aria-label={t("mp.analysis")}>
          <h4>{t("mp.analysis")}</h4>
          {obs === undefined && <p className="muted small">…</p>}
          {obs === null && <p className="muted small">{t("mp.analysis.none")}{!farmId && <><br />{t("mp.analysis.save_first")}</>}</p>}
          {obs && (
            <>
              <p className="small muted">{t("mp.analysis.obs", { date: sdate })} · {obs.source === "synthetic" ? <b className="syn">{t("mp.analysis.synthetic")}</b> : t("mp.analysis.s2")}</p>
              <label className="fm-toggle"><input type="checkbox" checked={show.ndvi} onChange={() => toggle("ndvi")} /> {t("mp.analysis.ndvi")}{imgErr.ndvi && <em> — {t("mp.analysis.error")}</em>}</label>
              <label className="fm-toggle"><input type="checkbox" checked={show.stress} onChange={() => toggle("stress")} /> {t("mp.analysis.stress")}{imgErr.stress && <em> — {t("mp.analysis.error")}</em>}</label>
            </>
          )}
          <label className="fm-toggle off"><input type="checkbox" disabled /> {t("mp.analysis.class")} <em>— {t("mp.analysis.unavailable")}</em></label>
          <label className="fm-toggle off"><input type="checkbox" disabled /> {t("mp.analysis.anomaly")} <em>— {t("mp.analysis.unavailable")}</em></label>
        </section>
      </div>
      <p className="muted small fm-foot">{t("mp.basemap_note")}</p>
    </div>
  );
}
