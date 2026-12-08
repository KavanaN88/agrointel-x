import { useEffect, useState } from "react";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { useT } from "../../i18n";
import type { Dashboard } from "../../types";

/** Floating panel beside the Earth. Signed in with a farm: real stored values. Otherwise: labelled demonstration values. */
export default function LiveInfoPanel() {
  const { t, lang } = useT(); const { user } = useAuth();
  const [d, setD] = useState<Dashboard | null>(null);
  useEffect(() => { if (user) api<Dashboard>("/dashboard").then(setD).catch(() => setD(null)); else setD(null); }, [user]);
  const f = d?.farms[0]; const lo = d?.latest_observation;
  const real = !!f;
  const when = (s?: string | null) => (s ? new Date(s).toLocaleString(lang === "kn" ? "kn-IN" : "en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
  const rows: [string, string][] = real ? [
    [t("pf.sat_source"), lo ? (lo.source === "synthetic" ? "SYNTHETIC DEMO" : "Sentinel-2 L2A") : "—"],
    [t("pf.lp.location"), f!.name],
    [t("pf.lp.index"), f!.current_ndvi != null ? `NDVI ${f!.current_ndvi.toFixed(2)}` : t("pf.no_obs")],
    [t("pf.c.soil"), f!.soil_moisture_pct != null ? `${f!.soil_moisture_pct}% (${t("pf.entered")})` : t("pf.not_measured")],
    [t("pf.lp.update"), when(lo?.acquired_at)],
    [t("pf.lp.monitor"), t(`pf.mon.${f!.monitoring_status}`)],
  ] : [
    [t("pf.sat_source"), "Sentinel-2 L2A"], [t("pf.lp.location"), "Mandya, Karnataka"], [t("pf.lp.index"), "NDVI 0.74"],
    [t("pf.c.soil"), "31%"], [t("pf.lp.update"), "—"], [t("pf.lp.monitor"), t("pf.lp.active")],
  ];
  return (
    <aside className="pf-livepanel" aria-label={t("pf.lp.title")}>
      <header><i className="pf-pulse" aria-hidden /><b>{t("pf.lp.title")}</b>{!real && <em className="pf-demo">{t("pf.demo_tag")}</em>}</header>
      <dl>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      {!real && <p className="pf-note">{t("pf.lp.demo_note")}</p>}
    </aside>
  );
}
