import { useState } from "react";
import { download } from "../api";
import { useT } from "../i18n";
import { Card } from "../components/common";

const KINDS = ["farms", "observations", "anomalies", "yield", "soil-tests"] as const;

export default function ReportsPage() {
  const { t } = useT();
  const [busy, setBusy] = useState<string>(""); const [err, setErr] = useState(""); const [ok, setOk] = useState("");
  const get = async (k: string) => { setBusy(k); setErr(""); setOk(""); try { await download(`/reports/${k}.csv`, `agriagent-${k}.csv`); setOk(`${k}.csv`); } catch (e) { setErr((e as Error).message); } finally { setBusy(""); } };
  return (
    <div className="pf-page">
      <div className="pf-page-head"><div><h1>{t("nav.reports")}</h1><p className="pf-sub">{t("pf.rep.sub")}</p></div><button className="btn ghost" onClick={() => window.print()}>🖨 {t("pf.rep.print")}</button></div>
      {err && <div className="note error" role="alert">{err}</div>}{ok && <div className="note ok" role="status">✓ {ok}</div>}
      <div className="pf-grid-cards">
        {KINDS.map((k) => <Card key={k} title={t(`pf.rep.${k}`)}><p className="pf-sub">{t(`pf.rep.${k}_d`)}</p><button className="btn primary sm" disabled={busy === k} onClick={() => get(k)}>{busy === k ? "…" : `⬇ CSV`}</button></Card>)}
      </div>
      <p className="pf-note">{t("pf.rep.note")}</p>
    </div>
  );
}
