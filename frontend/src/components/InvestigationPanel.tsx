import { useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import type { Insights } from "../types";
import { Card, fmtDateTime } from "./common";
import Gauge from "./Gauge";

/** Shows the latest investigation: separate likelihood/confidence, hypotheses with evidence for and against, next steps. */
export default function InvestigationPanel({ farmId, ins, showRecs = true }: { farmId: string; ins: Pick<Insights, "investigation" | "recommendations">; showRecs?: boolean }) {
  const { t, lang, pick } = useT();
  const inv = ins.investigation;
  const [sent, setSent] = useState<Record<string, string>>({});
  const feedback = async (hyp: string, verdict: string) => {
    try { await api("/farmer-feedback", { json: { farm_id: farmId, investigation_id: inv?.id, hypothesis: hyp, verdict } }); setSent((s) => ({ ...s, [hyp]: verdict })); } catch { /* shown as unsent */ }
  };
  if (!inv) return <Card title={t("inv.title")}><div className="empty"><b>🔎</b>{t("inv.none")}</div></Card>;
  const insufficient = inv.assessment_status === "INSUFFICIENT_EVIDENCE";
  return (
    <Card title={t("inv.title")} actions={<small className="muted">{fmtDateTime(inv.acquired_at, lang)}{inv.source === "synthetic" && <> · <b className="syn">{t("hist.synthetic")}</b></>}</small>}>
      {insufficient
        ? <div className="note warn"><b>{t("inv.insufficient")}</b> {t("inv.insufficient_d")}</div>
        : <p className="inv-head">{t(`state.${inv.anomaly_state ?? "NONE"}`)}</p>}
      <div className="gauges">
        <Gauge value={inv.stress_likelihood} label={t("res.prob")} tone="risk" />
        <Gauge value={inv.evidence_confidence} label={t("res.conf")} tone="trust" />
      </div>
      <p className="small muted">{inv.context.note ? pick(inv.context.note) : ""}</p>
      {inv.limiting_factors.length > 0 && <div className="limits"><h4>{t("inv.limits")}</h4><ul>{inv.limiting_factors.map((l, i) => <li key={i}>{pick(l)}</li>)}</ul></div>}
      {inv.hypotheses.length > 0 && <>
        <h4>{t("inv.hyps")}</h4>
        {inv.hypotheses.slice(0, 4).map((h) => (
          <details key={h.key} className="hyp" open={h === inv.hypotheses[0]}>
            <summary><span>{pick(h.title)}</span><i><u style={{ width: `${h.share_pct}%` }} /></i><b>{h.share_pct}%</b></summary>
            <div className="hyp-body">
              {h.supporting.length > 0 && <><h5 className="for">{t("inv.for")}</h5><ul>{h.supporting.map((x, i) => <li key={i}>{pick(x)}</li>)}</ul></>}
              {h.contradicting.length > 0 && <><h5 className="against">{t("inv.against")}</h5><ul>{h.contradicting.map((x, i) => <li key={i}>{pick(x)}</li>)}</ul></>}
              {h.missing.length > 0 && <><h5 className="miss">{t("inv.missing")}</h5><ul>{h.missing.map((x, i) => <li key={i}>{pick(x)}</li>)}</ul></>}
              <p className="verify"><b>{t("inv.verify")}:</b> {pick(h.verify)}</p>
              <div className="fb">{sent[h.key] ? <small className="muted">{t("inv.thanks")}</small> : <>
                <small>{t("inv.fb_q")}</small>
                <button className="btn ghost sm" onClick={() => feedback(h.key, "confirmed")}>{t("inv.fb_yes")}</button>
                <button className="btn ghost sm" onClick={() => feedback(h.key, "not_observed")}>{t("inv.fb_no")}</button></>}</div>
            </div>
          </details>))}
        <p className="small muted">{inv.context.caution ? pick(inv.context.caution) : ""}</p></>}
      {showRecs && ins.recommendations.length > 0 && <>
        <h4>{t("inv.recs")}</h4>
        <ol className="recs">{ins.recommendations.map((r) => <li key={r.id}>{pick(r.action)}</li>)}</ol>
        <p className="small muted">{t("inv.no_auto")}</p></>}
    </Card>
  );
}
