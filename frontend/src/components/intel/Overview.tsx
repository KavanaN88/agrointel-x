import { useT } from "../../i18n";
import { useLoad } from "../../hooks";
import type { AgentCard, IntelOverview } from "../../types";
import { fmtDate, fmtDateTime } from "../common";
import { Panel, Skeleton } from "./ui";

const isObj = (x: unknown) => !!x && typeof x === "object" && !Array.isArray(x);

export function Overview({ refresh }: { refresh: number }) {
  const { t, lang } = useT();
  const { data: o, error, loading, reload } = useLoad<IntelOverview>("/intelligence/overview", { refreshMs: refresh, validate: isObj });
  return (
    <Panel title={t("intel.overview")} loading={loading} error={error} onRetry={reload}>
      {o && <>
        <div className="ov-grid">
          <div className="ov"><small>{t("intel.ov.status")}</small><b className={`ms-${o.monitoring.state}`}>{t(`intel.ms.${o.monitoring.state}`)}</b>
            <em>{o.monitoring.next_scheduled_run ? `${t("agents.next")}: ${fmtDateTime(o.monitoring.next_scheduled_run, lang)}` : t(`intel.sched.${o.monitoring.live_configured ? "none" : "needs_creds"}`)}</em></div>
          <div className="ov"><small>{t("intel.ov.farms")}</small><b>{o.farms_monitored} / {o.farms_total}</b><em>{t("intel.ov.farms_d")}</em></div>
          <div className="ov"><small>{t("intel.ov.latest")}</small><b>{o.latest_analysis ? fmtDate(o.latest_analysis.acquired_at, lang) : "–"}</b>
            <em>{o.latest_analysis ? `${o.latest_analysis.farm_name}${o.latest_analysis.source === "synthetic" ? ` · ${t("hist.synthetic")}` : ""}` : t("intel.ov.none")}</em></div>
          <div className={`ov ${o.active_anomalies ? "warn" : ""}`}><small>{t("intel.ov.anom")}</small><b>{o.active_anomalies}</b><em>{t("intel.ov.anom_d")}</em></div>
          <div className={`ov ${o.awaiting_evidence ? "warn" : ""}`}><small>{t("intel.ov.await")}</small><b>{o.awaiting_evidence}</b><em>{t("intel.ov.await_d")}</em></div>
          <div className="ov"><small>{t("intel.ov.lastok")}</small><b>{o.latest_successful_run ? fmtDateTime(o.latest_successful_run.finished_at, lang) : "–"}</b><em>{o.latest_successful_run?.farm_name ?? t("intel.ov.none")}</em></div>
        </div>
        {o.jobs.failed_recent > 0 && <div className="note warn">{t("intel.failed_jobs", { n: o.jobs.failed_recent })}</div>}
        {!o.monitoring.worker_enabled && <div className="note warn">{t("intel.worker_off")}</div>}
      </>}
    </Panel>
  );
}

function summary(r: Record<string, unknown> | null): string {
  if (!r) return "";
  return Object.entries(r).filter(([, v]) => ["string", "number", "boolean"].includes(typeof v)).slice(0, 3)
    .map(([k, v]) => `${k}: ${typeof v === "number" ? Math.round(v * 100) / 100 : String(v)}`).join(" · ");
}
const ICON: Record<string, string> = { monitoring: "🛰", satellite: "🗺", stress_detection: "📉", weather: "⛅", soil_context: "🌱", uncertainty: "⚖", investigation: "🔎", farmer_interaction: "💬", decision_support: "🧭", alert: "🔔" };

export function AgentCenter({ refresh }: { refresh: number }) {
  const { t, lang } = useT();
  const { data, error, loading, reload } = useLoad<AgentCard[]>("/intelligence/agents", { refreshMs: refresh, validate: Array.isArray });
  return (
    <Panel title={t("intel.agents")} loading={loading} error={error} onRetry={reload} actions={<button className="btn ghost sm" onClick={reload}>↻</button>}>
      <p className="small muted">{t("intel.agents_note")}</p>
      {loading ? <Skeleton /> : <div className="agent-grid">
        {(data ?? []).map((a) => (
          <article key={a.agent} className={`acard s-${a.state}`}>
            <header><span>{ICON[a.agent]}</span><b>{t(`ag.${a.agent}`)}</b><em className={`pill-${a.state}`}>{t(`as.${a.state}`)}</em></header>
            <small className="muted">{t("intel.last_run")}: {a.last_run_at ? fmtDateTime(a.last_run_at, lang) : t("agents.never")}</small>
            {a.last_event && <p className="small">{t("intel.last_result")}: <code>{a.last_event}</code>{a.last_status && <> · <span className={`st-${a.last_status}`}>{t(`agst.${a.last_status}`)}</span></>}</p>}
            {a.last_result && <small className="muted res">{summary(a.last_result)}</small>}
            {a.error && <div className="note error small">{a.error}</div>}
          </article>))}
      </div>}
    </Panel>
  );
}
