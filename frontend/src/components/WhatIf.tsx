import { useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import type { Scenario } from "../types";
import { Card, pct } from "./common";

const PRESETS = ["rain", "water", "both", "delay_irrigation", "inspect"] as const;

export default function WhatIf({ farmId }: { farmId: string }) {
  const { t, pick } = useT();
  const [out, setOut] = useState<Scenario | null>(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const run = async (preset: string) => {
    setBusy(true); setErr("");
    try { setOut(await api<Scenario>("/scenarios/analyze", { json: { farm_id: farmId, preset } })); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const col = (title: string, r: Record<string, number | string>) => (
    <div><h4>{title}</h4><dl className="kv">
      <div><dt>{t("whatif.estab")}</dt><dd>{pct(r.establishment_probability as number)}</dd></div>
      <div><dt>{t("whatif.overall")}</dt><dd>{pct(r.overall_risk as number)}</dd></div>
      <div><dt>{t("whatif.water_risk")}</dt><dd>{pct(r.water_risk as number)}</dd></div></dl></div>);
  return (
    <Card title={t("whatif.title")}>
      <p className="small muted">{t("whatif.desc")}</p>
      <div className="actions">{PRESETS.map((k) => <button key={k} className="btn ghost sm" disabled={busy} onClick={() => run(k)}>{t(`whatif.${k}`)}</button>)}</div>
      {err && <div className="note error">{err}</div>}
      {out && <>
        {out.quantitative && out.baseline && out.scenario && <div className="cmp">{col(t("whatif.baseline"), out.baseline)}{col(t("whatif.scenario"), out.scenario)}</div>}
        <p className="small">{pick(out.qualitative)}</p>
        {!out.calibrated && <p className="small muted">{t("whatif.uncal")}</p>}
        {out.missing.map((m, i) => <p key={i} className="small muted">• {pick(m)}</p>)}
      </>}
      <p className="small muted">{t("whatif.note")}</p>
    </Card>
  );
}
