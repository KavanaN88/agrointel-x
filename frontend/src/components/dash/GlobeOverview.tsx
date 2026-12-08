import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import GlobeStage from "../premium/GlobeStage";
import type { FarmPoint, GlobePick } from "../Globe3D";
import { useT } from "../../i18n";
import type { FarmSummary } from "../../types";

export const HEALTH_COLOR = { healthy: "#22C55E", moderate: "#FBBF24", stress: "#F87171", none: "#7E93AD" } as const;
const centroid = (b: GeoJSON.Polygon) => { const r = b.coordinates[0]; return { lat: r.reduce((s, p) => s + p[1], 0) / r.length, lon: r.reduce((s, p) => s + p[0], 0) / r.length }; };
const KEY = "agri.dash.globe";
const read = () => { try { return localStorage.getItem(KEY) !== "off"; } catch { return true; } };

/** Dashboard globe: the user's own farms as markers (colour = stored health status), fly-to on selection. Collapsible. */
export default function GlobeOverview({ farms, selected, onSelect }: { farms: FarmSummary[]; selected: string | null; onSelect: (id: string) => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(read);
  useEffect(() => { try { localStorage.setItem(KEY, open ? "on" : "off"); } catch { /* storage unavailable */ } }, [open]);
  const points: FarmPoint[] = useMemo(() => farms.map((f) => ({ ...centroid(f.boundary), color: HEALTH_COLOR[f.health_status ?? "none"], name: f.name })), [farms]);
  const idx = farms.findIndex((f) => f.id === selected);
  const sel = idx >= 0 ? farms[idx] : null;
  const pick = (p: GlobePick | null) => { if (p?.type === "farm" && farms[p.index]) onSelect(farms[p.index].id); };
  return (
    <section className="dgo card" aria-label={t("dgo.title")}>
      <header className="dgo-head"><h3>{t("dgo.title")}</h3>
        <button type="button" className="btn ghost sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? t("dgo.hide") : t("dgo.show")}</button></header>
      {open ? (
        <div className="dgo-body">
          <div className="dgo-globe"><GlobeStage farmPoints={points} hideRegions={farms.length > 0} onPick={pick} focus={idx >= 0 ? { type: "farm", index: idx } : null} /></div>
          <div className="dgo-legend" role="group" aria-label={t("dgo.legend")}>
            <b>{t("dgo.legend")}</b>
            <span><i style={{ background: HEALTH_COLOR.healthy }} />{t("h.healthy")}</span>
            <span><i style={{ background: HEALTH_COLOR.moderate }} />{t("h.moderate")}</span>
            <span><i style={{ background: HEALTH_COLOR.stress }} />{t("h.stress")}</span>
            <span><i style={{ background: HEALTH_COLOR.none }} />{t("pf.no_data")}</span>
          </div>
          {sel && <div className="dgo-sel"><b>{sel.name}</b><small>{t(`crop.${sel.crop_type}`)} · {sel.area_ha.toFixed(1)} {t("common.ha")}{sel.current_ndvi != null && ` · NDVI ${sel.current_ndvi.toFixed(2)}`}</small>
            <Link className="btn primary sm" to={`/app/farms/${sel.id}`}>{t("dash.view")}</Link></div>}
          {!farms.length && <p className="dgo-note">{t("dgo.none")}</p>}
          <p className="dgo-note">{t("dgo.note")}</p>
        </div>
      ) : <p className="dgo-note">{t("dgo.collapsed")}</p>}
    </section>
  );
}
