import { Link } from "react-router-dom";
import { Logo } from "../components/common";
import { useT } from "../i18n";

/** Plain description of what the application actually does with data. It is not legal advice: replace with your own policy before launch. */
export default function Legal({ kind }: { kind: "privacy" | "terms" }) {
  const { t } = useT();
  const items = kind === "privacy" ? ["p1", "p2", "p3", "p4", "p5"] : ["t1", "t2", "t3", "t4"];
  return (
    <div className="pf-site pf-legal">
      <header className="pf-header solid"><div className="pf-header-in"><Link to="/" className="pf-brand"><Logo /></Link></div></header>
      <main id="main" className="pf-section narrow">
        <h1 className="pf-h2">{t(kind === "privacy" ? "pf.f.privacy" : "pf.f.terms")}</h1>
        <p className="pf-note">{t("pf.legal.draft")}</p>
        {items.map((k) => <section key={k}><h3>{t(`pf.legal.${k}.h`)}</h3><p>{t(`pf.legal.${k}.b`)}</p></section>)}
        <Link className="pf-btn ghost" to="/">← {t("pf.back_home")}</Link>
      </main>
    </div>
  );
}
