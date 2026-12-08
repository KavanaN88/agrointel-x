import { useState } from "react";
import FieldMapView from "../components/premium/FieldMapView";
import { useFarmPick } from "../components/premium/FarmPicker";
import { useT } from "../i18n";
import { Spinner } from "../components/common";

export default function Maps() {
  const { t } = useT(); const p = useFarmPick(); const [sel, setSel] = useState<string | null>(null);
  return (
    <div className="pf-page">
      <div className="pf-page-head"><div><h1>{t("nav.maps")}</h1><p className="pf-sub">{t("pf.maps.page_sub")}</p></div></div>
      {p.loading && <Spinner />}
      {p.error && <div className="note error" role="alert">{p.error}</div>}
      {p.farms && <FieldMapView farms={p.farms.map((f) => ({ ...f }))} selectedId={sel} onSelect={setSel} height="calc(100vh - 220px)" />}
      <p className="pf-note">{t("mp.basemap_note")}</p>
    </div>
  );
}
