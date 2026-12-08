import { Fragment, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useLoad } from "../../hooks";
import { useT } from "../../i18n";
import type { IntelFarm, RunDetailT, RunItem } from "../../types";
import { fmtDateTime } from "../common";
import { Panel, Skeleton } from "./ui";

const PAGE = 10;

function Detail({ id }: { id: string }) {
  const { t, lang } = useT();
  const { data: d, error, loading, reload } = useLoad<RunDetailT>(`/intelligence/runs/${id}`, { validate: (x) => !!x && typeof x === "object" && "events" in (x as object) });
  if (loading) return <Skeleton rows={2} />;
  if (error) return <div className="note error">{error} <button className="btn ghost sm" onClick={reload}>{t("common.retry")}</button></div>;
  if (!d) return null;
  return (
    <div className="run-detail">
      <h5>{t("intel.inputs")}</h5>
      <p className="small">{t("mon.mode")}: <b>{d.inputs.mode ?? "–"}</b>{d.inputs.scenario && <> · {t("mon.scenario")}: <b>{d.inputs.scenario}</b></>} · {t("intel.trigger")}: <b>{d.trigger}</b>
        {d.inputs.job && <> · {t("intel.attempts")}: {d.inputs.job.attempts}/{d.inputs.job.max_attempts}</>}
        {d.observation_id && <> · {t("intel.obs_ref")}: <code>{d.observation_id.slice(0, 8)}</code></>}</p>
      <h5>{t("intel.tools")}</h5>
      <p>{d.tools_invoked.length ? d.tools_invoked.map((x) => <code key={x} className="tool">{x}</code>) : <span className="muted small">{t("intel.none_listed")}</span>}</p>
      <h5>{t("intel.steps")}</h5>
      <ol className="steps-log">{d.events.map((e, i) => (
        <li key={i}><b>{t(`ag.${e.agent}`)}</b> · <code>{e.event}</code> <em className={`st-${e.status}`}>{t(`agst.${e.status}`)}</em>{e.duration_ms != null && <small> {e.duration_ms} ms</small>}
          <small className="muted"> {fmtDateTime(e.created_at, lang)}</small>
          <details><summary>{t("intel.output")}</summary><pre>{JSON.stringify(e.detail, null, 1)}</pre></details></li>))}</ol>
      {d.failures.length > 0 && <div className="note error"><b>{t("intel.failures")}</b>{d.failures.map((f, i) => <div key={i}>{f.agent}: {String((f.detail as { error?: string }).error ?? "")}</div>)}</div>}
      {d.error && <div className="note error">{d.error}</div>}
      <p className="small"><Link to={`/app/farms/${d.farm_id}`}>{t("intel.open_farm")} →</Link>{d.investigation && <> · <span>{t("inv.title")}: {d.investigation.assessment_status}</span></>}</p>
    </div>
  );
}

export function RunHistory({ refresh, tick, onFarm }: { refresh: number; tick: number; onFarm: (id: string) => void }) {
  const { t, lang } = useT();
  const [q, setQ] = useState(""); const [dq, setDq] = useState(""); const [status, setStatus] = useState(""); const [farm, setFarm] = useState(""); const [page, setPage] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => { const h = window.setTimeout(() => { setDq(q.trim()); setPage(0); }, 350); return () => window.clearTimeout(h); }, [q]);
  const farms = useLoad<IntelFarm[]>("/intelligence/farms", { validate: Array.isArray });
  const qs = new URLSearchParams({ limit: String(PAGE), offset: String(page * PAGE) });
  if (dq) qs.set("q", dq); if (status) qs.set("status", status); if (farm) qs.set("farm_id", farm);
  const { data, error, loading, reload } = useLoad<{ total: number; items: RunItem[] }>(`/intelligence/runs?${qs}&t=${tick}`, { refreshMs: refresh, validate: (x) => !!x && Array.isArray((x as { items?: unknown }).items) });
  const items = data?.items ?? []; const total = data?.total ?? 0;
  return (
    <Panel title={t("runs.title")} loading={loading && !data} error={error} onRetry={reload}>
      <div className="filters">
        <input value={q} maxLength={80} onChange={(e) => setQ(e.target.value)} placeholder={t("intel.search")} aria-label={t("intel.search")} />
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(0); }} aria-label={t("intel.status")}>
          <option value="">{t("intel.all_status")}</option>{["running", "succeeded", "failed"].map((s) => <option key={s} value={s}>{t(`job.s.${s}`)}</option>)}</select>
        {(farms.data?.length ?? 0) > 1 && <select value={farm} onChange={(e) => { setFarm(e.target.value); setPage(0); }} aria-label={t("dash.pick_farm")}><option value="">{t("bot.any_farm")}</option>{farms.data!.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>}
      </div>
      {items.length === 0 ? <div className="empty"><b>🗒</b>{dq || status || farm ? t("intel.no_match") : t("runs.none")}</div> : <>
        <div className="table-wrap"><table className="runs">
          <thead><tr><th>{t("intel.run_id")}</th><th>{t("nav.farms")}</th><th>{t("intel.started")}</th><th>{t("intel.completed")}</th><th>{t("intel.status")}</th><th>{t("intel.summary")}</th></tr></thead>
          <tbody>{items.map((r) => (
            <Fragment key={r.id}>
              <tr className={open === r.id ? "sel" : ""} onClick={() => setOpen(open === r.id ? null : r.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setOpen(open === r.id ? null : r.id)} aria-expanded={open === r.id}>
                <td><code>{r.id.slice(0, 8)}</code></td><td><a href="#farm" onClick={(e) => { e.preventDefault(); e.stopPropagation(); onFarm(r.farm_id); document.getElementById("farm-intel")?.scrollIntoView({ behavior: "smooth" }); }}>{r.farm_name}</a></td>
                <td>{fmtDateTime(r.started_at, lang)}</td><td>{r.finished_at ? fmtDateTime(r.finished_at, lang) : "–"}</td>
                <td><span className={`chip rs-${r.status}`}>{t(`job.s.${r.status}`)}</span></td>
                <td>{r.error ? <span className="st-error">{r.error}</span> : r.decision ? t(`dec.${r.decision}`) : "–"}<small className="muted"> · {r.event_count} {t("intel.events")}{r.error_count > 0 && ` · ${r.error_count} ${t("intel.errors")}`}</small></td></tr>
              {open === r.id && <tr className="detail-row"><td colSpan={6}><Detail id={r.id} /></td></tr>}
            </Fragment>))}</tbody></table></div>
        <div className="pager"><button className="btn ghost sm" disabled={page === 0} onClick={() => setPage(page - 1)}>←</button>
          <span className="small muted">{page * PAGE + 1}–{Math.min(total, page * PAGE + items.length)} / {total}</span>
          <button className="btn ghost sm" disabled={(page + 1) * PAGE >= total} onClick={() => setPage(page + 1)}>→</button></div></>}
    </Panel>
  );
}
