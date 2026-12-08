import { useEffect, useRef } from "react";
import * as THREE from "three";

/** Real-time 3D Earth (three.js): day/night shader, clouds, atmosphere, orbiting satellites and links to Indian
 *  agricultural regions. Purely illustrative: the markers are regions, not measurements of any farm.
 *  Performance: capped pixel ratio, "lite" mode (fewer vertices/stars/satellites, no clouds), pauses when the tab is
 *  hidden or the hero is off screen, renders a single still frame when the user prefers reduced motion. */
export function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch { return false; }
}

interface Region { name: string; lat: number; lon: number }
export const REGIONS: Region[] = [
  { name: "Punjab · wheat belt", lat: 30.9, lon: 75.85 },
  { name: "Maharashtra · cotton, soy", lat: 20.7, lon: 77.0 },
  { name: "Karnataka · ragi, rice", lat: 12.5, lon: 76.9 },
  { name: "Andhra Pradesh · rice", lat: 16.3, lon: 80.45 },
  { name: "West Bengal · rice, jute", lat: 23.2, lon: 87.9 },
  { name: "Gujarat · groundnut", lat: 22.3, lon: 71.2 },
];

const ll = (lat: number, lon: number, r = 1) => {
  const phi = ((90 - lat) * Math.PI) / 180, th = ((lon + 180) * Math.PI) / 180;
  return new THREE.Vector3(-r * Math.sin(phi) * Math.cos(th), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(th));
};

function glowTexture(color: string): THREE.CanvasTexture {
  const c = document.createElement("canvas"); c.width = c.height = 64;
  const g = c.getContext("2d")!; const grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grd.addColorStop(0, color); grd.addColorStop(0.25, color + "aa"); grd.addColorStop(1, color + "00");
  g.fillStyle = grd; g.fillRect(0, 0, 64, 64);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

const EARTH_VS = `varying vec2 vUv; varying vec3 vN; varying vec3 vV;
void main(){ vUv=uv; vN=normalize(mat3(modelMatrix)*normal); vec4 wp=modelMatrix*vec4(position,1.0); vV=normalize(cameraPosition-wp.xyz); gl_Position=projectionMatrix*viewMatrix*wp; }`;
const EARTH_FS = `uniform sampler2D dayMap; uniform sampler2D nightMap; uniform sampler2D specMap; uniform vec3 sunDir;
varying vec2 vUv; varying vec3 vN; varying vec3 vV;
void main(){
  vec3 n=normalize(vN); float ndl=dot(n,sunDir);
  vec3 day=texture2D(dayMap,vUv).rgb; vec3 night=texture2D(nightMap,vUv).rgb; float sp=texture2D(specMap,vUv).r;
  float lit=smoothstep(-0.12,0.28,ndl);
  vec3 dayCol=day*(0.18+0.95*max(ndl,0.0))*vec3(1.0,0.985,0.93);
  vec3 nightCol=day*0.035+night*vec3(1.0,0.78,0.45)*1.35;
  vec3 col=mix(nightCol,dayCol,lit);
  vec3 h=normalize(sunDir+vV); col+=vec3(1.0,0.95,0.85)*pow(max(dot(n,h),0.0),70.0)*sp*0.55*lit;
  float rim=pow(1.0-max(dot(n,vV),0.0),3.0); col+=vec3(0.28,0.85,1.0)*rim*0.35*(0.35+0.65*lit);
  gl_FragColor=vec4(col,1.0);
  #include <colorspace_fragment>
}`;
const ATMO_VS = `varying vec3 vN; varying vec3 vV; void main(){ vN=normalize(mat3(modelMatrix)*normal); vec4 wp=modelMatrix*vec4(position,1.0); vV=normalize(cameraPosition-wp.xyz); gl_Position=projectionMatrix*viewMatrix*wp; }`;
const ATMO_FS = `varying vec3 vN; varying vec3 vV; uniform vec3 sunDir;
void main(){ float f=pow(0.72-dot(normalize(vN),vV),2.4); f=clamp(f,0.0,1.0); float l=0.35+0.65*smoothstep(-0.4,0.6,dot(normalize(vN),sunDir));
  gl_FragColor=vec4(0.28,0.85,1.0,1.0)*f*1.25*l; }`;

export interface GlobePick { type: "region" | "satellite" | "farm"; index: number }
/** A real farm location (from the user's own farms). Colour follows the stored health status. */
export interface FarmPoint { lat: number; lon: number; color: string; name: string }
export const SATELLITES = ["Sentinel-2 · orbit A", "Sentinel-2 · orbit B", "Sentinel-2 · orbit C", "Sentinel-2 · orbit D", "Sentinel-2 · orbit E"];
export interface GlobeProps { lite: boolean; reducedMotion: boolean; onReady?: () => void; onFail?: () => void; showLabels?: boolean;
  onPick?: (p: GlobePick | null) => void; focus?: GlobePick | null; farmPoints?: FarmPoint[]; hideRegions?: boolean }

export default function Globe3D({ lite, reducedMotion, onReady, onFail, showLabels = true, onPick, focus, farmPoints, hideRegions }: GlobeProps) {
  const host = useRef<HTMLDivElement>(null);
  const cb = useRef({ onReady, onFail, onPick, focus, farmPoints }); cb.current = { onReady, onFail, onPick, focus, farmPoints };

  useEffect(() => {
    const el = host.current; if (!el) return;
    const root: HTMLDivElement = el;
    if (!webglAvailable()) { cb.current.onFail?.(); return; }
    let renderer: THREE.WebGLRenderer;
    try { renderer = new THREE.WebGLRenderer({ antialias: !lite, alpha: true, powerPreference: lite ? "low-power" : "high-performance" }); }
    catch { cb.current.onFail?.(); return; }
    renderer.debug.onShaderError = (_gl, _p, vs, fs) => { console.error("Globe shader error", _gl.getShaderInfoLog(vs), _gl.getShaderInfoLog(fs), _gl.getProgramInfoLog(_p)); };
    const dprCap = lite ? 1 : 1.75;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, dprCap));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.setClearColor(0x000000, 0);
    renderer.domElement.setAttribute("aria-hidden", "true");
    renderer.domElement.className = "globe-canvas";
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 50);
    const disposables: { dispose: () => void }[] = [];
    const track = <T extends { dispose: () => void }>(x: T): T => { disposables.push(x); return x; };

    const sunDir = new THREE.Vector3(-0.9, 0.35, 0.8).normalize();
    scene.add(new THREE.AmbientLight(0x6a8fa0, 0.35));
    const sun = new THREE.DirectionalLight(0xfff1d6, 2.2); sun.position.copy(sunDir.clone().multiplyScalar(10)); scene.add(sun);

    // ---- stars
    const starN = lite ? 350 : 1400;
    const sp = new Float32Array(starN * 3);
    for (let i = 0; i < starN; i++) { const v = new THREE.Vector3().randomDirection().multiplyScalar(18 + Math.random() * 10); sp.set([v.x, v.y, v.z], i * 3); }
    const starGeo = track(new THREE.BufferGeometry()); starGeo.setAttribute("position", new THREE.BufferAttribute(sp, 3));
    const starMat = track(new THREE.PointsMaterial({ color: 0xcfe9ff, size: lite ? 0.05 : 0.04, sizeAttenuation: true, transparent: true, opacity: 0.8, depthWrite: false }));
    scene.add(new THREE.Points(starGeo, starMat));

    // ---- earth
    const world = new THREE.Group(); scene.add(world);
    const earthGroup = new THREE.Group(); world.add(earthGroup);
    const seg = lite ? 56 : 112;
    const manager = new THREE.LoadingManager();
    const loader = new THREE.TextureLoader(manager);
    const tex = (f: string, srgb = true) => { const t = loader.load(`/textures/${f}`); if (srgb) t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = lite ? 2 : 8; return track(t); };
    const day = tex("earth_atmos_2048.jpg"), night = tex("earth_lights_2048.png"), spec = tex("earth_specular_2048.jpg", false);
    const clouds = lite ? null : tex("earth_clouds_1024.png");
    const earthMat = track(new THREE.ShaderMaterial({ vertexShader: EARTH_VS, fragmentShader: EARTH_FS, uniforms: { dayMap: { value: day }, nightMap: { value: night }, specMap: { value: spec }, sunDir: { value: sunDir } } }));
    const earthGeo = track(new THREE.SphereGeometry(1, seg, seg));
    earthGroup.add(new THREE.Mesh(earthGeo, earthMat));
    let cloudMesh: THREE.Mesh | null = null;
    if (clouds) {
      const cm = track(new THREE.MeshLambertMaterial({ map: clouds, transparent: true, opacity: 0.55, depthWrite: false }));
      cloudMesh = new THREE.Mesh(track(new THREE.SphereGeometry(1.014, seg, seg)), cm); earthGroup.add(cloudMesh);
    }
    const atmoMat = track(new THREE.ShaderMaterial({ vertexShader: ATMO_VS, fragmentShader: ATMO_FS, uniforms: { sunDir: { value: sunDir } }, side: THREE.BackSide, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false }));
    world.add(new THREE.Mesh(track(new THREE.SphereGeometry(1.12, 64, 64)), atmoMat));

    // ---- regional markers (illustrative: they show where Indian farmland is, not any measured value)
    const glow = track(glowTexture("#A3FF75"));
    const markers = REGIONS.map((r) => {
      const p = ll(r.lat, r.lon, 1.003); const g = new THREE.Group(); g.position.copy(p);
      g.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), p.clone().normalize());
      const core = new THREE.Mesh(track(new THREE.SphereGeometry(0.009, 12, 12)), track(new THREE.MeshBasicMaterial({ color: 0xa3ff75 })));
      const sprite = new THREE.Sprite(track(new THREE.SpriteMaterial({ map: glow, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }))); sprite.scale.setScalar(0.07);
      const ringMat = track(new THREE.MeshBasicMaterial({ color: 0xa3ff75, transparent: true, side: THREE.DoubleSide, depthWrite: false }));
      const ring = new THREE.Mesh(track(new THREE.RingGeometry(0.012, 0.016, 32)), ringMat);
      const hit = new THREE.Mesh(track(new THREE.SphereGeometry(0.035, 8, 8)), track(new THREE.MeshBasicMaterial({ visible: false }))); hit.userData = { type: "region", index: REGIONS.indexOf(r) };
      g.add(core, sprite, ring, hit); earthGroup.add(g);
      return { r, g, ring, ringMat, normal: p.clone().normalize() };
    });

    if (hideRegions) markers.forEach((m) => { m.g.visible = false; });

    // ---- real farm markers (rebuilt only when the farm list changes)
    const farmGroup = new THREE.Group(); earthGroup.add(farmGroup);
    const farmMk: { g: THREE.Group; sprite: THREE.Sprite; normal: THREE.Vector3 }[] = [];
    const farmCoreGeo = track(new THREE.SphereGeometry(0.011, 12, 12)); const farmHitGeo = track(new THREE.SphereGeometry(0.04, 8, 8));
    const farmGlow = track(glowTexture("#FFFFFF")); let farmKey = ""; let farmPts: FarmPoint[] = [];
    const syncFarms = () => {
      const fp = cb.current.farmPoints ?? []; const key = fp.map((f) => `${f.lat},${f.lon},${f.color}`).join("|");
      if (key === farmKey) return; farmKey = key; farmPts = fp;
      farmMk.length = 0; while (farmGroup.children.length) farmGroup.remove(farmGroup.children[0]);
      fp.forEach((f, i) => {
        const pos = ll(f.lat, f.lon, 1.004); const g = new THREE.Group(); g.position.copy(pos);
        const col = new THREE.Color(f.color);
        const core = new THREE.Mesh(farmCoreGeo, track(new THREE.MeshBasicMaterial({ color: col })));
        const sprite = new THREE.Sprite(track(new THREE.SpriteMaterial({ map: farmGlow, color: col, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }))); sprite.scale.setScalar(0.09);
        const hit = new THREE.Mesh(farmHitGeo, track(new THREE.MeshBasicMaterial({ visible: false }))); hit.userData = { type: "farm", index: i };
        g.add(core, sprite, hit); farmGroup.add(g); farmMk.push({ g, sprite, normal: pos.clone().normalize() });
      });
    };

    // ---- satellites on tilted orbits + orbit rings
    const satN = lite ? 3 : 5;
    const sats = Array.from({ length: satN }, (_, i) => {
      const radius = 1.32 + (i % 3) * 0.1, tilt = THREE.MathUtils.degToRad([62, 28, 78, 45, 12][i]), node = THREE.MathUtils.degToRad(i * 70);
      const pivot = new THREE.Group(); pivot.rotation.set(tilt, node, 0); world.add(pivot);
      const pts = Array.from({ length: 129 }, (_, k) => { const a = (k / 128) * Math.PI * 2; return new THREE.Vector3(Math.cos(a) * radius, 0, Math.sin(a) * radius); });
      const ringGeo = track(new THREE.BufferGeometry().setFromPoints(pts));
      pivot.add(new THREE.Line(ringGeo, track(new THREE.LineBasicMaterial({ color: 0x48d9ff, transparent: true, opacity: 0.22, depthWrite: false }))));
      const sat = new THREE.Group();
      const body = new THREE.Mesh(track(new THREE.BoxGeometry(0.03, 0.03, 0.044)), track(new THREE.MeshStandardMaterial({ color: 0xc9d4da, metalness: 0.8, roughness: 0.35 })));
      const panelMat = track(new THREE.MeshStandardMaterial({ color: 0x1b4f9c, emissive: 0x0a2a55, metalness: 0.5, roughness: 0.4 }));
      const pg = track(new THREE.BoxGeometry(0.075, 0.002, 0.032));
      const p1 = new THREE.Mesh(pg, panelMat); p1.position.x = 0.056; const p2 = new THREE.Mesh(pg, panelMat); p2.position.x = -0.056;
      const dish = new THREE.Mesh(track(new THREE.ConeGeometry(0.011, 0.014, 12)), track(new THREE.MeshStandardMaterial({ color: 0xe8eef2, metalness: 0.6, roughness: 0.4 }))); dish.position.set(0, 0.02, 0.02); dish.rotation.x = -0.5;
      const satHit = new THREE.Mesh(track(new THREE.SphereGeometry(0.07, 8, 8)), track(new THREE.MeshBasicMaterial({ visible: false }))); satHit.userData = { type: "satellite", index: i };
      sat.add(body, p1, p2, dish, satHit); sat.scale.setScalar(1.25); pivot.add(sat);
      return { pivot, sat, radius, speed: 0.05 + i * 0.011 + (i % 2 ? 0.02 : 0), phase: i * 1.4 };
    });

    // ---- links satellite -> region (each marker links to its nearest satellite)
    const LINK_N = 28;
    const links = markers.map((_, i) => {
      const geo = track(new THREE.BufferGeometry()); geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(LINK_N * 3), 3));
      const mat = track(new THREE.LineBasicMaterial({ color: i % 2 ? 0x48d9ff : 0xa3ff75, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending }));
      const line = new THREE.Line(geo, mat); line.frustumCulled = false; world.add(line);
      const dot = new THREE.Sprite(track(new THREE.SpriteMaterial({ map: glow, color: i % 2 ? 0x48d9ff : 0xa3ff75, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }))); dot.scale.setScalar(0.045); world.add(dot);
      return { geo, mat, line, dot };
    });

    // ---- HTML labels (region names only)
    const labels: HTMLDivElement[] = [];
    if (showLabels && !lite) markers.slice(0, 4).forEach((m) => { const d = document.createElement("div"); d.className = "globe-label"; d.textContent = m.r.name; el.appendChild(d); labels.push(d); });

    // ---- layout / sizing
    const start = ll(21, 78); const baseY = -Math.atan2(start.x, start.z);
    let yaw = baseY - 0.25, vel = 0, dragging = false, lastX = 0;
    const tgt = { x: 0, y: 0 }, cur = { x: 0, y: 0 };
    const size = () => {
      const w = el.clientWidth || 1, h = el.clientHeight || 1;
      renderer.setSize(w, h, false); camera.aspect = w / h;
      const wide = w / h > 1.15;
      camera.position.set(0, 0.28, wide ? 4.9 : 6.2); camera.lookAt(0, 0, 0);
      world.position.set(wide ? 0.95 : 0, wide ? 0 : 0.55, 0);
      world.scale.setScalar(wide ? 1 : 0.95);
      camera.updateProjectionMatrix();
    };
    size();
    const ro = new ResizeObserver(() => { size(); if (still) draw(0); }); ro.observe(el);

    // ---- interaction: restrained parallax + horizontal drag
    const onMove = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      tgt.x = ((e.clientX - r.left) / r.width - 0.5) * 2; tgt.y = ((e.clientY - r.top) / r.height - 0.5) * 2;
      if (dragging) { vel = (e.clientX - lastX) * 0.004; yaw += vel; lastX = e.clientX; }
    };
    const onDown = (e: PointerEvent) => { downX = e.clientX; downY = e.clientY; if ((e.target as HTMLElement).closest("a,button,input")) return; dragging = true; lastX = e.clientX; };
    const ray = new THREE.Raycaster(); const ndc = new THREE.Vector2(); let downX = 0, downY = 0;
    const pickAt = (cx: number, cy: number): GlobePick | null => {
      const r = renderer.domElement.getBoundingClientRect();
      ndc.set(((cx - r.left) / r.width) * 2 - 1, -((cy - r.top) / r.height) * 2 + 1); ray.setFromCamera(ndc, camera);
      const hits = ray.intersectObjects(world.children, true).filter((h) => h.object.userData?.type);
      const h = hits[0]; if (!h) return null;
      if (h.object.userData.type === "region") { const m = markers[h.object.userData.index] ?? markers.find((q) => q.r === REGIONS[h.object.userData.index]); if (m) { const nrm = tmpB.copy(m.normal).transformDirection(earthGroup.matrixWorld); m.g.getWorldPosition(tmpA); if (nrm.dot(tmpC.copy(cam).sub(tmpA).normalize()) < 0.05) return null; } }
      if (h.object.userData.type === "farm") { const m = farmMk[h.object.userData.index]; if (m) { const nrm = tmpB.copy(m.normal).transformDirection(earthGroup.matrixWorld); m.g.getWorldPosition(tmpA); if (nrm.dot(tmpC.copy(cam).sub(tmpA).normalize()) < 0.05) return null; } }
      return { type: h.object.userData.type, index: h.object.userData.index };
    };
    const onClick = (e: PointerEvent) => { if (Math.hypot(e.clientX - downX, e.clientY - downY) > 6) return; if (!(e.target as HTMLElement).closest("canvas")) return; cb.current.onPick?.(pickAt(e.clientX, e.clientY)); };
    const onHover = (e: PointerEvent) => { if (dragging) return; renderer.domElement.style.cursor = (e.target as HTMLElement).closest("canvas") && cb.current.onPick && pickAt(e.clientX, e.clientY) ? "pointer" : ""; };
    const onUp = (e: PointerEvent) => { dragging = false; onClick(e); };
    window.addEventListener("pointermove", onMove, { passive: true }); if (!reducedMotion) window.addEventListener("pointermove", onHover, { passive: true }); window.addEventListener("pointerdown", onDown, { passive: true }); window.addEventListener("pointerup", onUp, { passive: true });

    // ---- render loop
    const clock = new THREE.Clock(); let raf = 0, running = false, visible = true;
    const still = reducedMotion;
    const tmpA = new THREE.Vector3(), tmpB = new THREE.Vector3(), tmpC = new THREE.Vector3(), cam = new THREE.Vector3();
    let fails = 0, dead = false;
    function draw(dt: number) {
      if (dead) return;
      const t = clock.elapsedTime;
      const fc = cb.current.focus;
      syncFarms();
      const fTarget = fc && !dragging ? (fc.type === "region" ? REGIONS[fc.index] : fc.type === "farm" ? farmPts[fc.index] && { lat: farmPts[fc.index].lat, lon: farmPts[fc.index].lon } : null) : null;
      farmMk.forEach((m, i) => { const sel = fc?.type === "farm" && fc.index === i; m.sprite.scale.setScalar((sel ? 0.16 : 0.09) * (still ? 1 : 1 + Math.sin(t * 2.4 + i) * 0.12)); });
      if (fTarget) { const q = ll(fTarget.lat, fTarget.lon); let d = (-Math.atan2(q.x, q.z) - 0.1) - yaw; d = Math.atan2(Math.sin(d), Math.cos(d)); yaw += d * (still ? 1 : 0.05); vel = 0; }
      else if (!still) { if (!dragging) { yaw += dt * 0.045 + vel; vel *= 0.94; } }
      earthGroup.rotation.y = yaw; earthGroup.rotation.x = 0.32;
      if (cloudMesh) cloudMesh.rotation.y += still ? 0 : dt * 0.006;
      cur.x += (tgt.x - cur.x) * 0.04; cur.y += (tgt.y - cur.y) * 0.04;
      if (!still) { camera.position.x = cur.x * 0.18; camera.position.y = 0.28 - cur.y * 0.1; camera.lookAt(world.position.x * 0.4, 0, 0); }
      sats.forEach((s) => { const a = s.phase + (still ? 0 : t * s.speed * 2.2); s.sat.position.set(Math.cos(a) * s.radius, 0, Math.sin(a) * s.radius); s.sat.lookAt(s.pivot.localToWorld(tmpA.set(0, 0, 0))); });
      world.updateMatrixWorld(true);
      camera.getWorldPosition(cam);
      markers.forEach((m, i) => {
        m.g.getWorldPosition(tmpA);
        const nrm = tmpB.copy(m.normal).transformDirection(earthGroup.matrixWorld);
        const facing = nrm.dot(tmpC.copy(cam).sub(tmpA).normalize());
        const k = (still ? 0.5 : (t * 0.7 + i * 0.37) % 1);
        m.ring.scale.setScalar(1 + k * 3.2); m.ringMat.opacity = Math.max(0, 1 - k) * 0.7 * Math.max(0, facing);
        // nearest satellite
        let best = sats[0], bd = 1e9;
        sats.forEach((s) => { s.sat.getWorldPosition(tmpC); const d = tmpC.distanceTo(tmpA); if (d < bd) { bd = d; best = s; } });
        const L = links[i]; const visibleLink = !hideRegions && facing > 0.08 && bd < 0.95;
        L.mat.opacity += ((visibleLink ? 0.75 * Math.min(1, (0.95 - bd) * 3.5) * Math.min(1, facing * 4) : 0) - L.mat.opacity) * 0.12;
        L.line.visible = L.dot.visible = L.mat.opacity > 0.01;
        if (L.line.visible) {
          best.sat.getWorldPosition(tmpC);
          const mid = tmpB.copy(tmpA).add(tmpC).multiplyScalar(0.5); mid.add(tmpA.clone().normalize().multiplyScalar(0.16 + bd * 0.12));
          const arr = L.geo.attributes.position as THREE.BufferAttribute;
          for (let k2 = 0; k2 < LINK_N; k2++) { const u = k2 / (LINK_N - 1), a = 1 - u; arr.setXYZ(k2, a * a * tmpA.x + 2 * a * u * mid.x + u * u * tmpC.x, a * a * tmpA.y + 2 * a * u * mid.y + u * u * tmpC.y, a * a * tmpA.z + 2 * a * u * mid.z + u * u * tmpC.z); }
          arr.needsUpdate = true;
          const u = still ? 0.5 : (t * 0.45 + i * 0.21) % 1, a = 1 - u;
          L.dot.position.set(a * a * tmpA.x + 2 * a * u * mid.x + u * u * tmpC.x, a * a * tmpA.y + 2 * a * u * mid.y + u * u * tmpC.y, a * a * tmpA.z + 2 * a * u * mid.z + u * u * tmpC.z);
        }
      });
      // labels
      labels.forEach((d, i) => {
        const m = markers[i]; m.g.getWorldPosition(tmpA); const p = tmpA.clone().project(camera);
        const nrm = tmpB.copy(m.normal).transformDirection(earthGroup.matrixWorld); const facing = nrm.dot(tmpC.copy(cam).sub(tmpA).normalize());
        const w = root.clientWidth, h = root.clientHeight;
        d.style.opacity = String(Math.max(0, Math.min(1, (facing - 0.25) * 3)));
        d.style.transform = `translate(${(p.x * 0.5 + 0.5) * w + 10}px, ${(-p.y * 0.5 + 0.5) * h - 8}px)`;
      });
      try { renderer.render(scene, camera); fails = 0; } catch (e) { if (fails === 0) console.error("Globe render error", e); if (++fails >= 5) { stopLoop(); onFail?.(); } }
    }
    const loop = () => { raf = requestAnimationFrame(loop); const dt = Math.min(clock.getDelta(), 0.05); draw(dt); };
    const startLoop = () => { if (running || still) return; running = true; clock.start(); raf = requestAnimationFrame(loop); };
    const stopLoop = () => { running = false; cancelAnimationFrame(raf); };
    const sync = () => { if (!document.hidden && visible) startLoop(); else stopLoop(); };
    const vis = () => sync();
    document.addEventListener("visibilitychange", vis);
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; sync(); }, { threshold: 0.01 }); io.observe(el);

    let failed = false;
    manager.onLoad = () => { if (failed || dead) return; draw(0); cb.current.onReady?.(); sync(); };
    manager.onError = () => { if (dead) return; failed = true; cb.current.onFail?.(); };

    return () => {
      dead = true; stopLoop(); io.disconnect(); ro.disconnect();
      document.removeEventListener("visibilitychange", vis);
      window.removeEventListener("pointermove", onMove); window.removeEventListener("pointermove", onHover); window.removeEventListener("pointerdown", onDown); window.removeEventListener("pointerup", onUp);
      disposables.forEach((d) => d.dispose());
      renderer.dispose(); renderer.forceContextLoss();
      renderer.domElement.remove(); labels.forEach((d) => d.remove());
    };
  }, [lite, reducedMotion, showLabels]);

  return <div ref={host} className="globe-host" />;
}
