import { useCallback, useState } from "react";
import { useT } from "../i18n";
import { AgentCenter, Overview } from "../components/intel/Overview";
import { FarmIntel } from "../components/intel/FarmIntel";
import { RunHistory } from "../components/intel/RunHistory";

const REFRESH_MS = 20000;   // light polling, only while the tab is visible

/** Technical monitoring: agent execution records, run history, evidence quality. Real stored records only; the server limits who may open it. */
export default function AgentMonitor() {
  const { t } = useT();
  const [farmId, setFarmId] = useState("");
  const [tick, setTick] = useState(0);
  const onFarm = useCallback((id: string) => setFarmId(id), []);
  const changed = useCallback(() => setTick((x) => x + 1), []);
  return (
    <>
      <div className="row-between"><div><h1>{t("nav.tech")}</h1><p className="muted">{t("tech.sub")}</p></div></div>
      <Overview key={`o${tick}`} refresh={REFRESH_MS} />
      <AgentCenter key={`a${tick}`} refresh={REFRESH_MS} />
      <div id="farm-intel"><FarmIntel farmId={farmId} onFarm={onFarm} onChanged={changed} /></div>
      <RunHistory refresh={REFRESH_MS} tick={tick} onFarm={onFarm} />
    </>
  );
}
