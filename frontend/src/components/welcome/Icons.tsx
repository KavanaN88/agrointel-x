import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../auth";
import { useT } from "../../i18n";

/** Hand-drawn line icons (24x24, no external icon library). Decorative: the visible label names each tile. */
const S = { fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round" } as const;
const ICONS: Record<string, ReactNode> = {
  map: <><path {...S} d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0113 0c0 5.4-6.5 11-6.5 11z" /><circle {...S} cx="12" cy="10" r="2.4" /></>,
  crop: <><path {...S} d="M12 21V9" /><path {...S} d="M12 13c-4 0-6-2-6-6 4 0 6 2 6 6z" /><path {...S} d="M12 16c4 0 6-2 6-6-4 0-6 2-6 6z" /></>,
  soil: <><path {...S} d="M3 15c3-2 6 2 9 0s6 2 9 0" /><path {...S} d="M3 20c3-2 6 2 9 0s6 2 9 0" /><path {...S} d="M12 11V5" /><path {...S} d="M12 8c-2 0-3-1-3-3 2 0 3 1 3 3z" /></>,
  weather: <><circle {...S} cx="8" cy="9" r="3" /><path {...S} d="M8 3.5V2M2.5 9H1M3.6 4.6l-1-1M12.4 4.6l1-1" /><path {...S} d="M8 19h9a3.5 3.5 0 000-7 5 5 0 00-9.6 1.4A3 3 0 008 19z" /></>,
  water: <><path {...S} d="M12 3s6 6.2 6 10.5A6 6 0 016 13.5C6 9.2 12 3 12 3z" /><path {...S} d="M9.5 14.5a2.6 2.6 0 002.5 2" /></>,
  advisor: <><path {...S} d="M4 5h16v11H9l-5 4z" /><path {...S} d="M8 9.5h8M8 12.5h5" /></>,
  voice: <><rect {...S} x="9" y="3" width="6" height="11" rx="3" /><path {...S} d="M5.5 11a6.5 6.5 0 0013 0M12 17.5V21M9 21h6" /></>,
  report: <><path {...S} d="M6 3h8l4 4v14H6z" /><path {...S} d="M14 3v4h4M9 12h6M9 15.5h6M9 18.5h3" /></>,
};
const TILES: { icon: string; key: string; to: string; c: string }[] = [
  { icon: "map", key: "nav.maps", to: "/app/maps", c: "#8CCB5E" }, { icon: "crop", key: "nav.health", to: "/app/health", c: "#5FD39A" },
  { icon: "soil", key: "nav.soil", to: "/app/soil", c: "#D9A35B" }, { icon: "weather", key: "nav.weather", to: "/app/weather", c: "#7CC4F0" },
  { icon: "water", key: "hero.t_irr", to: "/app/advisor", c: "#5BB8E8" }, { icon: "advisor", key: "nav.advisor", to: "/app/advisor", c: "#F5A524" },
  { icon: "voice", key: "nav.assistant", to: "/app/assistant", c: "#C79BF2" }, { icon: "report", key: "nav.reports", to: "/app/reports", c: "#F28B82" },
];

export default function IconRow() {
  const { t } = useT(); const { user } = useAuth();
  return (
    <ul className="gf-tiles" aria-label={t("hero.tiles")}>
      {TILES.map((x) => (
        <li key={x.key}>
          <Link to={user ? x.to : "/login"} className="gf-tile" style={{ ["--c" as string]: x.c }}>
            <span className="ic" aria-hidden="true"><svg viewBox="0 0 24 24" width="30" height="30">{ICONS[x.icon]}</svg></span>
            <span className="lb">{t(x.key)}</span>
          </Link>
        </li>))}
    </ul>
  );
}
