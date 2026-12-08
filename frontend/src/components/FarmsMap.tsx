import { useEffect } from "react";
import { MapContainer, Polygon, TileLayer, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import { useNavigate } from "react-router-dom";
import { useT } from "../i18n";
import type { FarmSummary } from "../types";

const COLOR: Record<string, string> = { healthy: "#4ade80", moderate: "#fbbf24", stress: "#f87171" };
const ring = (b: GeoJSON.Polygon): [number, number][] => b.coordinates[0].map(([x, y]) => [y, x]);
function Fit({ farms }: { farms: FarmSummary[] }) {
  const m = useMap();
  useEffect(() => { const pts = farms.flatMap((f) => ring(f.boundary)); if (pts.length) m.fitBounds(L.latLngBounds(pts), { padding: [24, 24], maxZoom: 17 }); }, [farms, m]);
  return null;
}
/** All farm boundaries (PostGIS polygons), coloured by their latest stored health status. Grey = not assessed yet. */
export default function FarmsMap({ farms, selected, onSelect }: { farms: FarmSummary[]; selected?: string; onSelect?: (id: string) => void }) {
  const { t } = useT(); const nav = useNavigate();
  return (
    <>
      <MapContainer center={[12.3, 76.6]} zoom={12} className="map" scrollWheelZoom>
        <TileLayer attribution="Tiles © Esri" url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}" maxZoom={19} />
        {farms.map((f) => (
          <Polygon key={f.id} positions={ring(f.boundary)} pathOptions={{ color: COLOR[f.health_status ?? ""] ?? "#9bb3a5", weight: f.id === selected ? 4 : 2, fillOpacity: .18 }}
                   eventHandlers={{ click: () => (onSelect ? onSelect(f.id) : nav(`/app/farms/${f.id}`)) }}>
            <Tooltip sticky>{f.name} · {t(`crop.${f.crop_type}`)} · {f.area_ha.toFixed(1)} {t("common.ha")}</Tooltip>
          </Polygon>))}
        <Fit farms={farms} />
      </MapContainer>
      <div className="legend"><span className="dot" style={{ background: COLOR.healthy }} />{t("h.healthy")}<span className="dot" style={{ background: COLOR.moderate }} />{t("h.moderate")}<span className="dot" style={{ background: COLOR.stress }} />{t("h.stress")}<span className="dot" style={{ background: "#9bb3a5" }} />{t("h.none")}</div>
    </>
  );
}
