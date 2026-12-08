import { Link } from "react-router-dom";
import { useT } from "../i18n";
import Cinematic from "../components/welcome/Cinematic";
import MissionControl from "../components/welcome/MissionControl";
import { SiteHeader } from "../components/premium/SiteChrome";

/** Public landing page: header, globe hero, platform overview, one-line footer. Everything else lives inside the app after sign-in. */
export default function Welcome() {
  const { t } = useT();
  return (
    <div className="pf-site">
      <a className="pf-skip" href="#main">{t("pf.skip")}</a>
      <SiteHeader />
      <main id="main"><Cinematic /><MissionControl /></main>
      <footer className="gf-foot"><span>{t("foot.note")}</span><Link to="/privacy">{t("pf.f.privacy")}</Link><Link to="/terms">{t("pf.f.terms")}</Link></footer>
    </div>
  );
}
