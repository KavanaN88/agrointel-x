import { useF } from "../components/farmintel/strings";
import { Dashboard } from "../components/farmintel/Dashboard";
import { FarmPage, useFarmPick } from "../components/premium/FarmPicker";

/** AI Farm Intelligence: the farmer-facing decision page. Developer diagnostics live in Technical monitoring (/app/agents). */
export default function Intelligence() {
  const { f } = useF(); const p = useFarmPick();
  return <FarmPage title={f("title")} sub={f("sub")} p={p}>{(farm) => <Dashboard key={farm.id} farm={farm} />}</FarmPage>;
}
