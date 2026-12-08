import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import * as THREE from "three";
import { blobUrl } from "../api";
import { useLoad } from "../hooks";
import { useT } from "../i18n";
import type { FarmSummary, Observation } from "../types";
import { Card, Spinner } from "../components/common";
import { webglAvailable } from "../components/Globe3D";
import { useReducedMotion } from "../components/premium/prefs";
import type { Elevation } from "../components/premium/types";

type Mode = "2d" | "3d" | "health" | "analytics";
const MODES: Mode[] = ["2d", "3d", "health", "analytics"];

export default function Field3D() {
  const { id } = useParams(); const { t } = useT();
  const farm = useLoad<FarmSummary & { boundary: GeoJSON.Polygon }>(id ? `/farms/${id}` : null);
  const el = useLoad<Elevation>(id ? `/farms/${id}/elevation` : null);
  const obs = useLoad<Observation[]>(id ? `/farms/${id}/observations?limit=20` : null, { validate: Array.isArray });
  const [mode, setMode] = useState<Mode>("3d"); const [ex, setEx] = useState(2);
  const latest = useMemo(() => (obs.data ?? []).find((o) => o.usable && o.has_image && o.ndvi_bounds) ?? null, [obs.data]);
  const gl = useMemo(() => webglAvailable(), []);

  if (farm.loading || el.loading || obs.loading) return <div className="pf-page"><Spinner /></div>;
  if (farm.error || !farm.data) return <div className="pf-page"><div className="note error" role="alert">{farm.error || t("pf.f3d.nofarm")}</div><Link className="btn ghost" to="/app/farms">{t("nav.farms")}</Link></div>;
  const elev = el.data?.status === "ok" ? el.data : null;
  const ndviVals = elev?.grid?.flat() ?? [];

  return (
    <div className="pf-page">
      <div className="pf-page-head"><div><h1>{farm.data.name} · 3D</h1><p className="pf-sub">{t("pf.f3d.sub")}</p></div>
        <div className="pf-page-tools"><Link className="btn ghost sm" to={`/app/maps?farm=${farm.data.id}`}>{t("nav.maps")}</Link><Link className="btn ghost sm" to={`/app/farms/${farm.data.id}`}>{t("pf.f3d.back")}</Link></div></div>
      <div className="pf-toolbar static" role="tablist" aria-label="3D mode">{MODES.map((m) => <button key={m} role="tab" aria-selected={mode === m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>{t(`pf.f3d.m.${m}`)}</button>)}</div>
      {!elev && <div className="note warn" role="status">{t("pf.f3d.flat")}{el.data && el.data.status !== "ok" && el.data.detail ? ` (${el.data.detail})` : el.error ? ` (${el.error})` : ""}</div>}
      {!latest && <div className="note info">{t("pf.f3d.no_ndvi")}</div>}
      {latest?.source === "synthetic" && <div className="note warn"><b>SYNTHETIC DEMO</b> — {t("pf.f3d.syn")}</div>}
      <div className="pf-f3d">
        {gl ? <Scene boundary={farm.data.boundary} elev={elev} obsId={latest?.id ?? null} bounds={latest?.ndvi_bounds ?? null} mode={mode} exag={ex} /> : <div className="pf-globe-fallback"><p>{t("pf.globe.unsupported")}</p></div>}
        {mode !== "2d" && elev && mode !== "health" && <label className="pf-exag">{t("pf.f3d.exag")} ×{ex}<input type="range" min={1} max={6} step={1} value={ex} onChange={(e) => setEx(+e.target.value)} /></label>}
      </div>
      <div className="pf-two">
        <Card title={t("pf.f3d.about")}>
          <ul className="pf-points tight"><li>{elev ? `${elev.source} · ${elev.resolution_m} m · ${elev.rows}×${elev.cols}` : t("pf.f3d.flat_short")}</li>
            {elev && <li>{t("pf.f3d.relief")}: {Math.min(...ndviVals).toFixed(0)}–{Math.max(...ndviVals).toFixed(0)} m</li>}
            <li>{t("pf.f3d.note1")}</li><li>{t("pf.f3d.note2")}</li>{elev?.note && <li>{elev.note}</li>}</ul>
        </Card>
        <Card title={t("pf.f3d.controls")}><p className="pf-sub">{t("pf.f3d.help")}</p></Card>
      </div>
    </div>
  );
}

function Scene({ boundary, elev, obsId, bounds, mode, exag }: { boundary: GeoJSON.Polygon; elev: Elevation | null; obsId: string | null; bounds: [[number, number], [number, number]] | null; mode: Mode; exag: number }) {
  const host = useRef<HTMLDivElement>(null); const reduced = useReducedMotion();
  const api = useRef<{ update: (m: Mode, e: number) => void } | null>(null);
  const [err, setErr] = useState(""); const [tex, setTex] = useState<THREE.Texture | null>(null);
  const ring = boundary.coordinates[0];

  useEffect(() => {
    if (!obsId) { setTex(null); return; }
    let live = true; let url = "";
    blobUrl(`/observations/${obsId}/ndvi.png`).then((u) => { url = u; new THREE.TextureLoader().load(u, (t) => { if (live) { t.colorSpace = THREE.SRGBColorSpace; setTex(t); } }); }).catch(() => {});
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [obsId]);

  useEffect(() => {
    const root = host.current; if (!root) return;
    let renderer: THREE.WebGLRenderer;
    try { renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true }); } catch { setErr("webgl"); return; }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
    root.appendChild(renderer.domElement); renderer.domElement.className = "pf-f3d-canvas";
    const scene = new THREE.Scene(); scene.background = new THREE.Color(0x05070d);
    const cam = new THREE.PerspectiveCamera(45, 1, 0.1, 5000);
    scene.add(new THREE.HemisphereLight(0xf4fff8, 0x07382b, 1.1)); const sun = new THREE.DirectionalLight(0xffffff, 1.2); sun.position.set(200, 400, 150); scene.add(sun);

    // local metres around the farm centre
    const [s, w, n, e] = elev?.bbox ?? [Math.min(...ring.map((p) => p[1])), Math.min(...ring.map((p) => p[0])), Math.max(...ring.map((p) => p[1])), Math.max(...ring.map((p) => p[0]))];
    const lat0 = (s + n) / 2, lng0 = (w + e) / 2, mLat = 111320, mLng = 111320 * Math.cos((lat0 * Math.PI) / 180);
    const X = (lng: number) => (lng - lng0) * mLng, Z = (lat: number) => -(lat - lat0) * mLat;
    const W = Math.max((e - w) * mLng, 20), H = Math.max((n - s) * mLat, 20);
    const pad = 1.15, SEG = 48;
    const grid = elev?.grid; const zmin = grid ? Math.min(...grid.flat()) : 0;
    const elevAt = (u: number, v: number) => { // u west→east 0..1, v north→south 0..1, bilinear
      if (!grid) return 0; const r = grid.length - 1, c = grid[0].length - 1; const fy = Math.min(Math.max(v, 0), 1) * r, fx = Math.min(Math.max(u, 0), 1) * c;
      const y0 = Math.floor(fy), x0 = Math.floor(fx), y1 = Math.min(y0 + 1, r), x1 = Math.min(x0 + 1, c), ty = fy - y0, tx = fx - x0;
      return (grid[y0][x0] * (1 - tx) + grid[y0][x1] * tx) * (1 - ty) + (grid[y1][x0] * (1 - tx) + grid[y1][x1] * tx) * ty - zmin;
    };
    const geo = new THREE.PlaneGeometry(W * pad, H * pad, SEG, SEG); geo.rotateX(-Math.PI / 2);
    const pos = geo.attributes.position as THREE.BufferAttribute; const uv = geo.attributes.uv as THREE.BufferAttribute;
    const raw: number[] = []; const colors = new Float32Array(pos.count * 3);
    let lo = Infinity, hi = -Infinity;
    for (let i = 0; i < pos.count; i++) {
      const el0 = elevAt(pos.getX(i) / W + 0.5, pos.getZ(i) / H + 0.5); raw.push(el0); lo = Math.min(lo, el0); hi = Math.max(hi, el0);
      if (bounds) { const [[bs, bw], [bn, be]] = bounds; const lng = lng0 + pos.getX(i) / mLng, lat = lat0 - pos.getZ(i) / mLat; uv.setXY(i, (lng - bw) / (be - bw), (lat - bs) / (bn - bs)); } }
    const mat = new THREE.MeshStandardMaterial({ color: 0x16345c, roughness: 0.95, side: THREE.DoubleSide, vertexColors: false });
    const mesh = new THREE.Mesh(geo, mat); scene.add(mesh);
    // NDVI drape on a slightly lifted copy so the image keeps its transparency outside the field
    const drape = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: tex ?? null, transparent: true, side: THREE.DoubleSide, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, visible: !!tex }));
    scene.add(drape);
    const line = new THREE.LineLoop(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0x22d3ee })); scene.add(line);
    const grid2 = new THREE.GridHelper(Math.max(W, H) * pad, 12, 0x22c55e, 0x0b4a38); (grid2.material as THREE.Material).opacity = 0.25; (grid2.material as THREE.Material).transparent = true; scene.add(grid2);

    const apply = (m: Mode, k: number) => {
      const scale = m === "2d" || !elev ? 0 : m === "health" ? 1 : k;
      for (let i = 0; i < pos.count; i++) pos.setY(i, raw[i] * scale);
      pos.needsUpdate = true; geo.computeVertexNormals();
      for (let i = 0; i < pos.count; i++) { const f = hi > lo ? (raw[i] - lo) / (hi - lo) : 0.5; const c = new THREE.Color().setHSL(0.38 - 0.3 * f, 0.6, 0.25 + 0.3 * f); colors.set([c.r, c.g, c.b], i * 3); }
      if (m === "analytics" && elev) { geo.setAttribute("color", new THREE.BufferAttribute(colors, 3)); mat.vertexColors = true; mat.color.set(0xffffff); } else { geo.deleteAttribute("color"); mat.vertexColors = false; mat.color.set(0x16345c); }
      mat.needsUpdate = true;
      (drape.material as THREE.MeshBasicMaterial).visible = !!tex && (m === "health" || m === "2d");
      drape.position.y = 0.05;
      const pts = ring.slice(0, -1).map(([lng, lat]) => new THREE.Vector3(X(lng), (elev ? elevAt(X(lng) / W + 0.5, Z(lat) / H + 0.5) * scale : 0) + 0.6, Z(lat)));
      line.geometry.setFromPoints(pts);
      const R = Math.max(W, H) * 1.1;
      if (m === "2d") { cam.position.set(0, R * 1.5, 0.01); } else { cam.position.set(R * 0.6, R * 0.75, R * 0.9); }
      ctl.target.set(0, 0, 0); cam.lookAt(0, 0, 0); cam.updateProjectionMatrix();
    };
    // tiny orbit control (drag to rotate, wheel to zoom) — no extra dependency
    const ctl = { target: new THREE.Vector3(), dragging: false, lx: 0, ly: 0 };
    const rotate = (dx: number, dy: number) => { const off = cam.position.clone().sub(ctl.target); const sph = new THREE.Spherical().setFromVector3(off); sph.theta -= dx * 0.006; sph.phi = Math.min(Math.max(sph.phi - dy * 0.006, 0.05), 1.5); off.setFromSpherical(sph); cam.position.copy(ctl.target).add(off); cam.lookAt(ctl.target); };
    const cv = renderer.domElement; cv.style.touchAction = "none";
    const down = (ev: PointerEvent) => { ctl.dragging = true; ctl.lx = ev.clientX; ctl.ly = ev.clientY; cv.setPointerCapture(ev.pointerId); };
    const move = (ev: PointerEvent) => { if (!ctl.dragging) return; rotate(ev.clientX - ctl.lx, ev.clientY - ctl.ly); ctl.lx = ev.clientX; ctl.ly = ev.clientY; };
    const up = () => { ctl.dragging = false; };
    const wheel = (ev: WheelEvent) => { ev.preventDefault(); cam.position.sub(ctl.target).multiplyScalar(ev.deltaY > 0 ? 1.08 : 0.92).add(ctl.target); };
    cv.addEventListener("pointerdown", down); cv.addEventListener("pointermove", move); cv.addEventListener("pointerup", up); cv.addEventListener("wheel", wheel, { passive: false });
    const key = (ev: KeyboardEvent) => { const d = ev.key === "ArrowLeft" ? [-20, 0] : ev.key === "ArrowRight" ? [20, 0] : ev.key === "ArrowUp" ? [0, -20] : ev.key === "ArrowDown" ? [0, 20] : null; if (d) { ev.preventDefault(); rotate(d[0], d[1]); } };
    cv.tabIndex = 0; cv.setAttribute("aria-label", "3D field view"); cv.addEventListener("keydown", key);

    const size = () => { const r = root.getBoundingClientRect(); renderer.setSize(r.width, r.height, false); cam.aspect = r.width / Math.max(r.height, 1); cam.updateProjectionMatrix(); };
    const ro = new ResizeObserver(() => { size(); draw(); }); ro.observe(root); size();
    let raf = 0, live = true;
    const draw = () => renderer.render(scene, cam);
    const loop = () => { if (!live) return; if (document.visibilityState === "visible") draw(); raf = requestAnimationFrame(loop); };
    api.current = { update: apply };
    apply(modeRef.current, exagRef.current);
    if (reduced) { cv.addEventListener("pointermove", draw); draw(); } else loop();
    return () => { live = false; cancelAnimationFrame(raf); ro.disconnect(); cv.removeEventListener("pointerdown", down); cv.removeEventListener("pointermove", move); cv.removeEventListener("pointerup", up); cv.removeEventListener("wheel", wheel); cv.removeEventListener("keydown", key);
      geo.dispose(); mat.dispose(); (drape.material as THREE.Material).dispose(); line.geometry.dispose(); (line.material as THREE.Material).dispose(); grid2.geometry.dispose(); renderer.dispose(); renderer.forceContextLoss(); root.removeChild(cv); api.current = null; };
  }, [elev, tex, bounds, boundary, reduced]);   // eslint-disable-line react-hooks/exhaustive-deps

  const modeRef = useRef(mode), exagRef = useRef(exag);
  modeRef.current = mode; exagRef.current = exag;
  useEffect(() => { api.current?.update(mode, exag); }, [mode, exag]);
  if (err) return <div className="pf-globe-fallback"><p>WebGL unavailable.</p></div>;
  return <div ref={host} className="pf-f3d-host" />;
}
