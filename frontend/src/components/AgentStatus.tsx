import { useT } from "../i18n";
import type { AgentLast, Job, MonStatus } from "../types";
import { Card, fmtDateTime } from "./common";

const ICON: Record<string, string> = { monitoring: "🛰", satellite: "🗺", stress_detection: "📉", weather: "⛅", soil_context: "🌱", uncertainty: "⚖", investigation: "🔎", farmer_interaction: "💬", decision_support: "🧭", alert: "🔔" };

/** Real agent status: the last recorded event of each agent for this farm. "Never run" is shown when there is none. */
export default function AgentStatus({ agents, job, status }: { agents: AgentLast[]; job: Job | { status: string } | null; status: MonStatus | null }) {
  const { t, lang } = useT();
  const jobRunning = job && (job.status === "queued" || job.status === "running");
  return (
    <Card title={t("agents.title")} actions={jobRunning ? <span className="chip run">{t("agents.running")}</span> : undefined}>
      <ul className="agents">
        {agents.map(({ agent, last }) => (
          <li key={agent}>
            <span className="ai">{ICON[agent]}</span>
            <div><b>{t(`ag.${agent}`)}</b><small>{last ? `${last.event} · ${fmtDateTime(last.created_at, lang)}` : t("agents.never")}</small></div>
            <em className={`st-${last?.status ?? "never"}`}>{last ? t(`agst.${last.status}`) : t("agents.idle")}</em>
          </li>))}
      </ul>
      {status && <p className="small muted">
        {t("agents.last_ok")}: {status.last_successful_run ? fmtDateTime(status.last_successful_run.finished_at, lang) : "–"} · {t("agents.next")}: {status.next_scheduled_run ? fmtDateTime(status.next_scheduled_run, lang) : t("agents.next_none")}
        {status.scheduler.note && <><br />{t("agents.sched_off")}</>}
      </p>}
    </Card>
  );
}
