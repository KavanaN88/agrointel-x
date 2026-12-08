import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useLoad } from "../../hooks";
import { useT } from "../../i18n";
import type { FarmSummary } from "../../types";
import { Spinner } from "../common";

/** Loads the user's farms and keeps the selected farm in the URL (?farm=) so pages can be linked and reloaded. */
export function useFarmPick() {
  const farms = useLoad<FarmSummary[]>("/farms", { validate: Array.isArray });
  const [sp, setSp] = useSearchParams();
  const [sel, setSel] = useState<string>(sp.get("farm") ?? "");
  useEffect(() => { const list = farms.data; if (list?.length && !list.some((f) => f.id === sel)) setSel(list[0].id); }, [farms.data, sel]);
  const pick = (id: string) => { setSel(id); const n = new URLSearchParams(sp); n.set("farm", id); setSp(n, { replace: true }); };
  return { farms: farms.data, loading: farms.loading, error: farms.error, sel, pick, farm: farms.data?.find((f) => f.id === sel) ?? null, reload: farms.reload };
}

export function FarmSelect({ farms, sel, pick }: { farms: FarmSummary[]; sel: string; pick: (id: string) => void }) {
  const { t } = useT();
  return farms.length > 1 ? <select className="pf-select" value={sel} onChange={(e) => pick(e.target.value)} aria-label={t("dash.pick_farm")}>{farms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select> : null;
}

/** Page frame: heading, farm selector and the "no farm yet" / error states shared by every data page. */
export function FarmPage({ title, sub, p, children, actions }: { title: string; sub?: string; p: ReturnType<typeof useFarmPick>; children: (farm: FarmSummary) => React.ReactNode; actions?: React.ReactNode }) {
  const { t } = useT();
  return (
    <div className="pf-page">
      <div className="pf-page-head"><div><h1>{title}</h1>{sub && <p className="pf-sub">{sub}</p>}</div><div className="pf-page-tools">{p.farms && <FarmSelect farms={p.farms} sel={p.sel} pick={p.pick} />}{actions}</div></div>
      {p.loading && <Spinner />}
      {p.error && <div className="note error" role="alert">{p.error}</div>}
      {p.farms && p.farms.length === 0 && <div className="pf-empty"><b>🌱</b><p>{t("dash.no_farms")}</p><Link className="btn primary" to="/app/farms/new">{t("dash.add_farm")}</Link></div>}
      {p.farm && children(p.farm)}
    </div>
  );
}
