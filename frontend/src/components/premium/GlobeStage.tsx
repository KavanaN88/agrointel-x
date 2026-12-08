import { lazy, Suspense, useEffect, useState } from "react";
import { useT } from "../../i18n";
import { webglAvailable, type FarmPoint, type GlobePick } from "../Globe3D";
import { useGlobeMode, useReducedMotion, type GlobeSetting } from "./prefs";

const Globe3D = lazy(() => import("../Globe3D"));   // three.js is only downloaded when the hero is shown

/** Static, light-weight stand-in used when 3D is off, unsupported or fails to load. The site stays fully usable. */
export function GlobeFallback({ reason }: { reason: "off" | "unsupported" | "failed" }) {
  const { t } = useT();
  return (
    <div className="pf-globe-fallback" role="img" aria-label={t("pf.globe.alt")}>
      <div className="pf-orb"><i className="ring r1" /><i className="ring r2" /><i className="sat s1" /><i className="sat s2" /></div>
      <p className="pf-fallback-note">{t(`pf.globe.${reason}`)}</p>
    </div>
  );
}

/** Real-time 3D Earth with a fade-in, a visible "3D: auto/full/lite/off" switch and a WebGL fallback. */
export default function GlobeStage({ onPick, focus, farmPoints, hideRegions }: { onPick?: (p: GlobePick | null) => void; focus?: GlobePick | null; farmPoints?: FarmPoint[]; hideRegions?: boolean } = {}) {
  const { t } = useT();
  const [mode, setting, set] = useGlobeMode(); const reduced = useReducedMotion();
  const [ready, setReady] = useState(false); const [failed, setFailed] = useState(false); const [gl] = useState(webglAvailable);
  useEffect(() => { setReady(false); setFailed(false); }, [mode]);
  const show3d = mode !== "off" && gl && !failed;
  return (
    <div className={`pf-globe ${ready ? "ready" : ""}`}>
      {show3d
        ? <Suspense fallback={null}><Globe3D key={`${mode}-${reduced}`} lite={mode === "lite"} reducedMotion={reduced} onPick={onPick} focus={focus} farmPoints={farmPoints} hideRegions={hideRegions} onReady={() => setReady(true)} onFail={() => setFailed(true)} /></Suspense>
        : <GlobeFallback reason={mode === "off" ? "off" : !gl ? "unsupported" : "failed"} />}
      {show3d && !ready && <div className="pf-globe-loading" aria-hidden>{t("pf.globe.loading")}</div>}
      <label className="pf-3dswitch"><span>3D</span>
        <select value={setting} onChange={(e) => set(e.target.value as GlobeSetting)} aria-label={t("pf.globe.quality")}>
          <option value="auto">{t("pf.q.auto")}</option><option value="full">{t("pf.q.full")}</option><option value="lite">{t("pf.q.lite")}</option><option value="off">{t("pf.q.off")}</option></select></label>
    </div>
  );
}
