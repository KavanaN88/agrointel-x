import { useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import { Link } from "react-router-dom";
import { useLoad } from "../../hooks";
import { useT } from "../../i18n";
import type { AlertItem, FarmSummary, Observation } from "../../types";

interface Run { id: string; farm_id: string; farm_name: string; trigger: string; status: string | null; decision: string | null; error: string | null; created_at: string }
type Item = { id: string; at: string; icon: string; title: string; sub: string; to: string; tone: "ok" | "warn" | "bad" | "info" };
const when = (s: string, lang: string) => new Date(s).toLocaleString(lang === "kn" ? "kn-IN" : "en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** Recent activity built only from stored records: monitoring runs and alerts. Nothing is generated. */
export default function RecentActivity({ alerts, farms = [] }: { alerts: AlertItem[]; farms?: FarmSummary[] }) {
  const { t, lang, pick } = useT();
  const runs = useLoad<Run[]>("/agents/runs?limit=8", { validate: Array.isArray });
  const [obs, setObs] = useState<{ farm: FarmSummary; o: Observation }[]>([]);
  const farmKey = farms.map((f) => f.id).join(",");
  useEffect(() => {   // latest stored observation of up to 5 farms
    let live = true;
    Promise.all(farms.slice(0, 5).map((f) => api<Observation[]>(`/farms/${f.id}/observations?limit=1`).then((r) => (r[0] ? { farm: f, o: r[0] } : null)).catch(() => null)))
      .then((x) => live && setObs(x.filter((v): v is { farm: FarmSummary; o: Observation } => !!v)));
    return () => { live = false; };
  }, [farmKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  const items = useMemo<Item[]>(() => {
    const a: Item[] = alerts.map((x) => ({ id: `a${x.id}`, at: x.created_at, icon: "🔔", title: pick(x.title), sub: x.farm_name, to: "/app/alerts", tone: x.severity >= 3 ? "bad" : "warn" }));
    const r: Item[] = (runs.data ?? []).map((x) => ({ id: `r${x.id}`, at: x.created_at,
      icon: x.status === "failed" ? "⚠" : "🛰", title: x.status === "failed" ? t("ra.run_failed") : t("ra.run_done"), sub: `${x.farm_name} · ${t(`ra.trig.${x.trigger}`) }`, to: `/app/farms/${x.farm_id}`, tone: x.status === "failed" ? "bad" : "ok" }));
    const o: Item[] = obs.map(({ farm, o: x }) => ({ id: `o${x.id}`, at: x.acquired_at, icon: "🛰", title: x.usable ? t("ra.obs_ok") : t("ra.obs_unusable"),
      sub: `${farm.name} · ${x.source === "synthetic" ? "SYNTHETIC DEMO" : "Sentinel-2"}${x.usable && x.ndvi_mean != null ? ` · NDVI ${x.ndvi_mean.toFixed(2)}` : ""}`, to: `/app/farms/${farm.id}`, tone: x.usable ? "ok" : "warn" }));
    return [...a, ...r, ...o].sort((p, q) => +new Date(q.at) - +new Date(p.at)).slice(0, 7);
  }, [alerts, runs.data, obs, lang]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <section className="ra card" aria-label={t("ra.title")}>
      <header className="dgo-head"><h3>{t("ra.title")}</h3><Link className="btn ghost sm" to="/app/intelligence">{t("ra.all")}</Link></header>
      {runs.loading && !items.length && <div className="ra-skel" aria-busy="true"><i /><i /><i /></div>}
      {!runs.loading && !items.length && <p className="dgo-note">{t("ra.none")}</p>}
      <ul>{items.map((i) => <li key={i.id} className={i.tone}><span className="ic" aria-hidden>{i.icon}</span><Link to={i.to}><b>{i.title}</b><small>{i.sub}</small></Link><time>{when(i.at, lang)}</time></li>)}</ul>
    </section>
  );
}
