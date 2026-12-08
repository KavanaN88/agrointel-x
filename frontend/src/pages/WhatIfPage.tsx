import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useT } from "../i18n";
import type { FarmSummary } from "../types";
import { Card, Spinner } from "../components/common";
import WhatIf from "../components/WhatIf";

export default function WhatIfPage() {
  const { t } = useT();
  const [farms, setFarms] = useState<FarmSummary[] | null>(null); const [id, setId] = useState("");
  useEffect(() => { api<FarmSummary[]>("/farms").then((f) => { setFarms(f); setId(f[0]?.id ?? ""); }); }, []);
  if (!farms) return <Spinner />;
  return (
    <>
      <h1>{t("nav.whatif")}</h1>
      {farms.length === 0 ? <Card><div className="empty"><b>🌱</b>{t("dash.no_farms")}</div><div style={{ textAlign: "center" }}><Link className="btn primary" to="/app/farms/new">{t("dash.add_farm")}</Link></div></Card> : <>
        {farms.length > 1 && <select value={id} onChange={(e) => setId(e.target.value)}>{farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>}
        {id && <WhatIf farmId={id} />}</>}
    </>
  );
}
