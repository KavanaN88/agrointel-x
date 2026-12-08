import { Link } from "react-router-dom";
import { useAuth } from "../../auth";
import { useT } from "../../i18n";
import IconRow from "./Icons";

/** Simple landing: photo, one promise, two buttons, a row of icon shortcuts. No numbers or claims about results. */
export default function Hero() {
  const { t } = useT(); const { user } = useAuth();
  return (
    <section id="overview" className="gf-hero" aria-labelledby="gf-h1">
      <div className="gf-hero-bg" aria-hidden="true" />
      <div className="gf-wrap center">
        <span className="gf-tag"><i aria-hidden="true" />{t("hero.tag")}</span>
        <h1 id="gf-h1" className="gf-h1">{t("hero.h1a")} <b>{t("hero.h1b")}</b></h1>
        <p className="gf-sub">{t("hero.sub")}</p>
        <div className="gf-cta">
          <Link className="gf-btn" to={user ? "/app/advisor" : "/register"}>{user ? t("hero.cta_advisor") : t("hero.cta_start")}<span className="gf-arrow" aria-hidden="true">→</span></Link>
          {!user && <Link className="gf-btn alt" to="/login">{t("w.login")}<span className="gf-arrow" aria-hidden="true">→</span></Link>}
        </div>
        <IconRow />
      </div>
    </section>
  );
}
