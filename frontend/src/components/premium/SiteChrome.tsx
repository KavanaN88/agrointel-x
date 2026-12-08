import { useEffect, useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { useAuth } from "../../auth";
import { useT } from "../../i18n";
import { LangSwitch, Logo } from "../common";
import { BellButton, SearchButton } from "./HeaderTools";

export const PUBLIC_NAV: { key: string; id: string }[] = [
  { key: "nav.overview", id: "overview" }, { key: "nav.maps", id: "maps" }, { key: "nav.health", id: "health" }, { key: "nav.soil", id: "soil" },
  { key: "nav.weather", id: "weather" }, { key: "nav.yield", id: "yield" }, { key: "nav.assistant", id: "assistant" },
];

/** Sticky glass header for the public page: scroll-spy active item, becomes more opaque while scrolling, mobile drawer. */
export function SiteHeader() {
  const { t } = useT(); const { user, signOut } = useAuth();
  const [solid, setSolid] = useState(false); const [open, setOpen] = useState(false); const [active, setActive] = useState("overview"); const [menu, setMenu] = useState(false);
  useEffect(() => {
    const f = () => setSolid(window.scrollY > 24); f(); window.addEventListener("scroll", f, { passive: true });
    const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && setActive(e.target.id)), { rootMargin: "-45% 0px -50% 0px" });
    PUBLIC_NAV.forEach((n) => { const el = document.getElementById(n.id); if (el) io.observe(el); }); const mc = document.getElementById("platform"); if (mc) io.observe(mc);
    return () => { window.removeEventListener("scroll", f); io.disconnect(); };
  }, []);
  useEffect(() => { if (!open) return; const k = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [open]);
  const jump = (id: string) => (e: React.MouseEvent) => { e.preventDefault(); setOpen(false); document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" }); history.replaceState(null, "", `#${id}`); };
  const pages = PUBLIC_NAV.map((n) => ({ label: t(n.key), to: `#${n.id}` })).concat(user ? [{ label: t("nav.dashboard"), to: "/app" }] : [{ label: t("w.login"), to: "/login" }, { label: t("auth.register"), to: "/register" }]);
  return (
    <header className={`pf-header ${solid ? "solid" : ""}`}>
      <div className="pf-header-in">
        <Link to="/" className="pf-brand" aria-label="AgriAgent Cloud"><Logo /></Link>
        <nav className="pf-nav" aria-label="Main">{PUBLIC_NAV.map((n) => <a key={n.id} href={`#${n.id}`} className={active === n.id ? "on" : ""} aria-current={active === n.id ? "true" : undefined} onClick={jump(n.id)}>{t(n.key)}</a>)}</nav>
        <div className="pf-tools">
          <SearchButton pages={pages} />
          <BellButton />
          <span className="pf-lang"><LangSwitch /></span>
          {user ? (
            <div className="pf-pop">
              <button type="button" className="pf-avatar" onClick={() => setMenu(!menu)} aria-expanded={menu} aria-label={user.full_name}>{user.full_name.slice(0, 1).toUpperCase()} ▾</button>
              {menu && <div className="pf-popbox small" onMouseLeave={() => setMenu(false)}><Link to="/app" onClick={() => setMenu(false)}>{t("nav.dashboard")}</Link><Link to="/app/settings" onClick={() => setMenu(false)}>{t("nav.settings")}</Link><button type="button" onClick={() => { setMenu(false); signOut(); }}>{t("nav.logout")}</button></div>}
            </div>
          ) : <Link className="pf-link-btn" to="/login">{t("w.login")}</Link>}
          <Link className="pf-btn primary pf-cta" to={user ? "/app/farms/new" : "/register"}>{t("pf.analyze")} <span aria-hidden>→</span></Link>
          <button type="button" className="pf-burger" onClick={() => setOpen(!open)} aria-expanded={open} aria-label="Menu">{open ? "✕" : "☰"}</button>
        </div>
      </div>
      {open && (
        <div className="pf-drawer">
          {PUBLIC_NAV.map((n) => <a key={n.id} href={`#${n.id}`} className={active === n.id ? "on" : ""} onClick={jump(n.id)}>{t(n.key)}</a>)}
          <span className="pf-lang m"><LangSwitch /></span>
          <Link className="pf-btn primary" to={user ? "/app/farms/new" : "/register"} onClick={() => setOpen(false)}>{t("pf.analyze")} →</Link>
        </div>
      )}
    </header>
  );
}

const CONTACT = (import.meta.env.VITE_CONTACT_EMAIL as string | undefined) || "";
export function SiteFooter() {
  const { t } = useT(); const { user } = useAuth();
  return (
    <footer className="pf-footer">
      <div className="pf-footer-line" aria-hidden />
      <div className="pf-footer-in">
        <div className="pf-fcol wide"><Logo /><p>{t("pf.f.desc")}</p>
          <svg className="pf-motif" viewBox="0 0 120 24" aria-hidden><path d="M0 20 C 20 4, 40 4, 60 14 S 100 22, 120 6" fill="none" stroke="#22C55E" strokeWidth="1.5" /><circle className="pf-motif-dot" cx="60" cy="14" r="3" fill="#A3FF75" /></svg></div>
        <div className="pf-fcol"><h4>{t("pf.f.platform")}</h4>{user
          ? <><NavLink to="/app/maps">{t("nav.maps")}</NavLink><NavLink to="/app/health">{t("nav.health")}</NavLink><NavLink to="/app/soil">{t("nav.soil")}</NavLink><NavLink to="/app/weather">{t("nav.weather")}</NavLink><NavLink to="/app/yield">{t("nav.yield")}</NavLink><NavLink to="/app/assistant">{t("nav.assistant")}</NavLink></>
          : PUBLIC_NAV.slice(1).map((n) => <a key={n.id} href={`#${n.id}`} onClick={(e) => { e.preventDefault(); document.getElementById(n.id)?.scrollIntoView({ behavior: "smooth" }); }}>{t(n.key)}</a>)}</div>
        <div className="pf-fcol"><h4>{t("pf.f.resources")}</h4>
          <a href="https://dataspace.copernicus.eu" target="_blank" rel="noopener noreferrer">Copernicus Data Space</a>
          <a href="https://sentinels.copernicus.eu/web/sentinel/missions/sentinel-2" target="_blank" rel="noopener noreferrer">Sentinel-2 mission</a>
          <a href="https://open-meteo.com" target="_blank" rel="noopener noreferrer">Open-Meteo</a>
          <a href="https://soilgrids.org" target="_blank" rel="noopener noreferrer">ISRIC SoilGrids</a></div>
        <div className="pf-fcol"><h4>{t("pf.f.legal")}</h4><Link to="/privacy">{t("pf.f.privacy")}</Link><Link to="/terms">{t("pf.f.terms")}</Link>{CONTACT && <a href={`mailto:${CONTACT}`}>{CONTACT}</a>}</div>
      </div>
      <p className="pf-copy">© {new Date().getFullYear()} AgriAgent Cloud · {t("w.honest")}</p>
    </footer>
  );
}
