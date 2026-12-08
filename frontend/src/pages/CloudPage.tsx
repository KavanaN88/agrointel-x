import { useState } from "react";
import { api, ApiError } from "../api";
import { useLoad } from "../hooks";
import { useT } from "../i18n";
import { Card, ErrorNote, Spinner } from "../components/common";
import OverviewTab, { MonitoringTab } from "../components/cloudcenter/OverviewTab";
import StorageTab from "../components/cloudcenter/StorageTab";
import JobsTab from "../components/cloudcenter/JobsTab";
import BackupTab from "../components/cloudcenter/BackupTab";
import { PipelineTab, ExplorerTab, IntegrationsTab, DatabaseTab, SecurityTab, SettingsTab } from "../components/cloudcenter/Round2Tabs";
import { useC } from "../components/cloudcenter/shared";

interface Svc { name: string; aws_equivalent: string; active: boolean; state: string; detail: string }
interface Status {
  mode: "local" | "aws"; environment: string; region: string | null; using_aws: string[]; services: Svc[]; note: string;
  your_data: { satellite_artifacts: Record<string, number>; soil_photos: Record<string, number>; jobs: Record<string, number> };
  recent_jobs: { id: string; farm: string; status: string; mode: string; trigger: string; attempts: number; created_at: string; finished_at: string | null }[];
}
interface Sat { provider: string | null; provider_label: string | null; live_available: boolean; setting: string; needs_account: boolean; real_observations: number; synthetic_observations: number; latest_real: string | null }
interface SatTest { ok: boolean; provider: string | null; provider_label?: string; stage: string; message: string; hint?: string; scenes_found?: number; search_ms?: number; image_read_ms?: number; days?: number;
  newest_scene?: { date: string; cloud_cover: number | null }; clearest_scene?: { date: string; cloud_cover: number | null } }
const sum = (o: Record<string, number>) => Object.values(o).reduce((a, b) => a + b, 0);

function SatelliteCard() {
  const { t, lang } = useT();
  const sat = useLoad<Sat>("/cloud/satellite");
  const [res, setRes] = useState<SatTest | null>(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const run = async () => {
    setBusy(true); setErr(""); setRes(null);
    try { setRes(await api<SatTest>("/cloud/satellite-test", { json: {} })); sat.reload(); } catch (e) { setErr(e instanceof ApiError ? e.message : String(e)); }
    setBusy(false);
  };
  const d = sat.data; const fmt = (x: string | null) => (x ? new Date(x).toLocaleString(lang === "kn" ? "kn-IN" : "en-IN") : "—");
  return (
    <Card title={t("cl.sat_title")}>
      {sat.loading && !d ? <Spinner /> : d && (
        <div className="cl-sat">
          <div className={`cl-sat-badge ${d.live_available ? "on" : "off"}`}>{d.live_available ? t("cl.sat_on") : t("cl.sat_off")}</div>
          <dl className="ai-meta">
            <dt>{t("cl.sat_provider")}</dt><dd>{d.provider_label ?? "—"}</dd>
            <dt>{t("cl.sat_account")}</dt><dd>{d.needs_account ? t("cl.sat_acc_yes") : t("cl.sat_acc_no")}</dd>
            <dt>{t("cl.sat_real")}</dt><dd>{d.real_observations} · {t("cl.sat_latest")}: {fmt(d.latest_real)}</dd>
            <dt>{t("cl.sat_demo")}</dt><dd>{d.synthetic_observations}</dd>
          </dl>
          <div className="sc-row"><button className="btn primary" onClick={run} disabled={busy}>{busy ? t("cl.sat_testing") : t("cl.sat_test")}</button></div>
          <small className="cl-note">{t("cl.sat_note")}</small>
        </div>)}
      <ErrorNote msg={err} />
      {res && (
        <div className={`note ${res.ok ? "ok" : "error"}`} role="status">
          <b>{res.ok ? t("cl.sat_pass") : t("cl.sat_fail")}</b> · {res.message}
          {res.hint && <div>{res.hint}</div>}
          {res.scenes_found !== undefined && <ul>
            <li>{t("cl.sat_found", { n: res.scenes_found, d: res.days ?? 30 })} ({res.search_ms} ms)</li>
            {res.newest_scene && <li>{t("cl.sat_newest")}: {fmt(res.newest_scene.date)} · {res.newest_scene.cloud_cover ?? "?"}% {t("cl.sat_cloud")}</li>}
            {res.clearest_scene && <li>{t("cl.sat_clearest")}: {fmt(res.clearest_scene.date)} · {res.clearest_scene.cloud_cover ?? "?"}% {t("cl.sat_cloud")}</li>}
            {res.image_read_ms !== undefined && <li>{t("cl.sat_img")} ({res.image_read_ms} ms)</li>}
          </ul>}
        </div>)}
    </Card>
  );
}

function ServicesTab() {
  const { t, lang } = useT();
  const s = useLoad<Status>("/cloud/status", { refreshMs: 15000 });
  if (s.loading && !s.data) return <Spinner />;
  if (!s.data) return <ErrorNote msg={s.error || "Cloud status is unavailable."} />;
  const d = s.data; const aws = d.mode === "aws";
  return (
    <div className="cl-page">
      <div className="cl-hero">
        <div><p>{t("cl.sub")}</p></div>
        <span className={`cl-mode ${aws ? "aws" : "local"}`}>{aws ? t("cl.mode_aws") : t("cl.mode_local")}</span>
      </div>
      <div className={`note ${aws ? "ok" : "info"}`}>{aws ? t("cl.aws_note", { s: d.using_aws.join(", ") }) : t("cl.local_note")}</div>

      <SatelliteCard />

      <Card title={t("cl.arch")}>
        <div className="cl-flow" role="list">
          {[{ n: t("cl.browser"), a: "CloudFront + S3" , on: false }, { n: "API", a: "ECS Fargate + ALB", on: false }, ...d.services.slice(0, 3).map((x) => ({ n: x.name, a: x.aws_equivalent, on: x.active }))].map((b, i, arr) => (
            <div key={b.n} className="cl-node-wrap" role="listitem">
              <div className={`cl-node ${b.on ? "on" : ""}`}><b>{b.n}</b><small>{t("cl.aws_equiv")}: {b.a}</small><em>{b.on ? t("cl.using_aws") : t("cl.not_aws")}</em></div>
              {i < arr.length - 1 && <span className="cl-arrow" aria-hidden="true">→</span>}
            </div>))}
        </div>
        <small className="cl-note">{t("cl.arch_note")}</small>
      </Card>

      <div className="cl-grid">
        {d.services.map((x) => (
          <article key={x.name} className={`cl-svc ${x.state === "ok" || x.state === "running" || x.state === "configured" ? "ok" : x.state === "not configured" || x.state === "off" ? "off" : "bad"}`}>
            <header><h3>{x.name}</h3><span className="cl-state">{x.state}</span></header>
            <p>{x.detail}</p>
            <small>{t("cl.aws_equiv")}: {x.aws_equivalent} · {x.active ? t("cl.using_aws") : t("cl.not_aws")}</small>
          </article>))}
      </div>

      <Card title={t("cl.your_data")}>
        <div className="cl-stats">
          <div><b>{sum(d.your_data.satellite_artifacts)}</b><span>{t("cl.obs")}</span><small>{Object.entries(d.your_data.satellite_artifacts).map(([k, v]) => `${k}: ${v}`).join(" · ") || "—"}</small></div>
          <div><b>{sum(d.your_data.soil_photos)}</b><span>{t("cl.soil_photos")}</span><small>{Object.entries(d.your_data.soil_photos).map(([k, v]) => `${k}: ${v}`).join(" · ") || "—"}</small></div>
          <div><b>{sum(d.your_data.jobs)}</b><span>{t("cl.jobs")}</span><small>{Object.entries(d.your_data.jobs).map(([k, v]) => `${k}: ${v}`).join(" · ") || "—"}</small></div>
          <div><b>{d.environment}</b><span>{t("cl.env")}</span><small>{d.region ? `AWS region ${d.region}` : t("cl.no_region")}</small></div>
        </div>
      </Card>

      <Card title={t("cl.recent")}>
        {d.recent_jobs.length === 0 ? <p className="muted">{t("cl.no_jobs")}</p> : (
          <div className="table-wrap"><table><thead><tr><th>{t("cl.farm")}</th><th>{t("cl.status")}</th><th>{t("cl.mode")}</th><th>{t("cl.trigger")}</th><th>{t("cl.attempts")}</th><th>{t("cl.created")}</th></tr></thead>
            <tbody>{d.recent_jobs.map((j) => <tr key={j.id}><td>{j.farm}</td><td><span className={`cl-j ${j.status}`}>{j.status}</span></td><td>{j.mode === "synthetic" ? "SYNTHETIC DEMO" : j.mode}</td><td>{j.trigger}</td><td>{j.attempts}</td><td>{new Date(j.created_at).toLocaleString(lang === "kn" ? "kn-IN" : "en-IN")}</td></tr>)}</tbody></table></div>)}
      </Card>
      <small className="cl-note">{d.note}</small>
    </div>
  );
}

type Tab = "overview" | "storage" | "jobs" | "backup" | "monitoring" | "pipeline" | "explorer" | "integrations" | "database" | "security" | "settings" | "services";

export default function CloudPage() {
  const { t } = useT(); const { c } = useC();
  const me = useLoad<{ admin: boolean; environment: string }>("/cloud-center/me");
  const admin = !!me.data?.admin;
  const [tab, setTab] = useState<Tab>(() => { try { return (sessionStorage.getItem("cc.tab") as Tab) || "storage"; } catch { return "storage"; } });
  if (me.loading && !me.data) return <Spinner />;
  const tabs: [Tab, string][] = [...(admin ? [["overview", c("cc.tab.overview", "Overview")] as [Tab, string]] : []), ["storage", c("cc.tab.storage", "Storage")], ["jobs", c("cc.tab.jobs", "Jobs")],
    ...(admin ? [["backup", c("cc.tab.backup", "Backup & Recovery")] as [Tab, string], ["monitoring", c("cc.tab.monitoring", "Monitoring")] as [Tab, string], ["pipeline", c("cc.tab.pipeline", "AI Pipeline")] as [Tab, string], ["explorer", c("cc.tab.explorer", "Farm Data")] as [Tab, string], ["integrations", c("cc.tab.integrations", "Integrations")] as [Tab, string], ["database", c("cc.tab.database", "Database")] as [Tab, string], ["security", c("cc.tab.security", "Security & Audit")] as [Tab, string], ["settings", c("cc.tab.settings", "Settings")] as [Tab, string]] : []), ["services", c("cc.tab.services", "Services")]];
  const cur: Tab = tabs.some(([k]) => k === tab) ? tab : tabs[0][0];
  const pick = (k: Tab) => { setTab(k); try { sessionStorage.setItem("cc.tab", k); } catch { /* ignore */ } };
  return (
    <div className="cl-page">
      <div className="cl-hero"><div><h1>{t("nav.cloud")}</h1><p>{c("cc.sub", "Your farm data, files, jobs and backups. This runs on your own computer; nothing here is on AWS.")}</p></div>
        <span className="cl-mode local">{me.data?.environment ?? "LOCAL"}</span></div>
      <div className="cc-tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={cur === k} className={cur === k ? "on" : ""} onClick={() => pick(k)}>{l}</button>)}</div>
      {cur === "overview" && admin && <OverviewTab />}
      {cur === "storage" && <StorageTab admin={admin} />}
      {cur === "jobs" && <JobsTab admin={admin} />}
      {cur === "backup" && admin && <BackupTab />}
      {cur === "monitoring" && admin && <MonitoringTab />}
      {cur === "pipeline" && admin && <PipelineTab />}
      {cur === "explorer" && admin && <ExplorerTab />}
      {cur === "integrations" && admin && <IntegrationsTab />}
      {cur === "database" && admin && <DatabaseTab />}
      {cur === "security" && admin && <SecurityTab />}
      {cur === "settings" && admin && <SettingsTab />}
      {cur === "services" && <ServicesTab />}
    </div>
  );
}
