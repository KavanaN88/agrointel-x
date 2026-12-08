import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, blobUrl } from "../../api";
import { useAuth } from "../../auth";
import { useT } from "../../i18n";
import type { FarmSummary, Observation } from "../../types";
import { REGIONS, SATELLITES, type GlobePick } from "../Globe3D";
import GlobeStage from "../premium/GlobeStage";
import { fmtDate } from "../common";

const HIGHLIGHTS: [string, string][] = [["🛰", "wc.f1"], ["✦", "wc.f2"], ["◎", "wc.f3"], ["🌱", "wc.f4"]];
const HEALTH_COLOR: Record<string, string> = { healthy: "#22C55E", moderate: "#FBBF24", stress: "#F87171" };

type Sel = { kind: "none" } | { kind: "region" | "satellite" | "farm"; index: number };

/** Full-screen cinematic first impression: Earth, orbits, links, floating glass panel. Everything on the panel is real
 *  data for signed-in users with a farm, otherwise clearly labelled demonstration content or illustrative markers. */
export default function Cinematic() {
  const { t, lang } = useT(); const { user } = useAuth();
  const [farms, setFarms] = useState<FarmSummary[] | null>(null);
  const [sel, setSel] = useState<Sel>({ kind: "none" });
  const [thumb, setThumb] = useState<{ url: string; obs: Observation } | null>(null);
  const [thumbState, setThumbState] = useState<"idle" | "loading" | "none" | "error">("idle");

  useEffect(() => {
    if (!user) { setFarms(null); return; }
    let live = true;
    api<FarmSummary[]>("/farms").then((f) => { if (live) { setFarms(f); if (f.length) setSel({ kind: "farm", index: 0 }); } }).catch(() => live && setFarms([]));
    return () => { live = false; };
  }, [user]);

  const farm = sel.kind === "farm" ? farms?.[sel.index] ?? null : null;
  useEffect(() => {
    setThumb(null); setThumbState("idle");
    if (!farm) return;
    let live = true; let url = "";
    setThumbState("loading");
    (async () => {
      try {
        const obs = await api<Observation[]>(`/farms/${farm.id}/observations?limit=5`);
        const o = obs.find((x) => x.usable && x.has_image);
        if (!o) { if (live) setThumbState("none"); return; }
        url = await blobUrl(`/observations/${o.id}/ndvi.png`);
        if (live) { setThumb({ url, obs: o }); setThumbState("idle"); } else URL.revokeObjectURL(url);
      } catch { if (live) setThumbState("error"); }
    })();
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [farm?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  const onPick = (p: GlobePick | null) => setSel(p ? { kind: p.type, index: p.index } : farms?.length ? { kind: "farm", index: 0 } : { kind: "none" });
  const focus: GlobePick | null = sel.kind === "region" ? { type: "region", index: sel.index } : null;
  const go = useMemo(() => document.getElementById("platform"), []);   // eslint-disable-line react-hooks/exhaustive-deps
  void go;
  const explore = (e: React.MouseEvent) => { e.preventDefault(); document.getElementById("platform")?.scrollIntoView({ behavior: "smooth" }); };

  return (
    <section id="overview" className="wc-hero" aria-labelledby="wc-title">
      <div className="wc-bg" aria-hidden><i className="wc-stars" /><i className="wc-stars s2" /><i className="wc-fields" /><i className="wc-vignette" /></div>
      <GlobeStage onPick={onPick} focus={focus} />

      <div className="wc-text">
        <p className="wc-eyebrow rise" style={{ animationDelay: ".1s" }}>{t("wc.eyebrow")}</p>
        <h1 id="wc-title" className="rise" style={{ animationDelay: ".22s" }}>{t("wc.title")}</h1>
        <p className="wc-sub rise" style={{ animationDelay: ".36s" }}>{t("wc.sub1")} <span className="wc-grad">{t("wc.sub2")}</span></p>
        <p className="wc-desc rise" style={{ animationDelay: ".5s" }}>{t("wc.desc")}</p>
        <div className="wc-cta rise" style={{ animationDelay: ".64s" }}>
          <Link className="wc-btn primary" to={user ? "/app" : "/register"}>{user ? t("nav.dashboard") : t("pf.get_started")} <span aria-hidden>→</span></Link>
          <a className="wc-btn ghost" href="#platform" onClick={explore}>{t("pf.explore")}</a>
        </div>
        <ul className="wc-feats">{HIGHLIGHTS.map(([i, k], n) => <li key={k} className="rise" style={{ animationDelay: `${0.8 + n * 0.12}s` }}><span aria-hidden>{i}</span>{t(k)}</li>)}</ul>
      </div>

      <aside className="wc-panel rise" style={{ animationDelay: ".7s" }} aria-live="polite" aria-label={t("wc.panel")}>
        {sel.kind === "satellite" && <SatPanel index={sel.index} onClose={() => setSel({ kind: "none" })} />}
        {sel.kind === "region" && <RegionPanel index={sel.index} signed={!!user} onClose={() => setSel(farms?.length ? { kind: "farm", index: 0 } : { kind: "none" })} />}
        {farm && sel.kind === "farm" && <FarmPanel farm={farm} thumb={thumb} state={thumbState} lang={lang} />}
        {sel.kind === "none" && <DemoPanel />}
      </aside>

      <div className="wc-picker" role="group" aria-label={t("wc.explore_globe")}>
        <span>{t("wc.explore_globe")}</span>
        {farms?.slice(0, 3).map((f, i) => <button key={f.id} type="button" className={sel.kind === "farm" && sel.index === i ? "on farm" : "farm"} aria-pressed={sel.kind === "farm" && sel.index === i} onClick={() => setSel({ kind: "farm", index: i })}>🌾 {f.name}</button>)}
        {REGIONS.slice(0, 4).map((r, i) => <button key={r.name} type="button" className={sel.kind === "region" && sel.index === i ? "on" : ""} aria-pressed={sel.kind === "region" && sel.index === i} onClick={() => setSel({ kind: "region", index: i })}>◉ {r.name.split(" · ")[0]}</button>)}
        {SATELLITES.slice(0, 2).map((s, i) => <button key={s} type="button" className={sel.kind === "satellite" && sel.index === i ? "on sat" : "sat"} aria-pressed={sel.kind === "satellite" && sel.index === i} onClick={() => setSel({ kind: "satellite", index: i })}>🛰 {t("wc.sat")} {i + 1}</button>)}
      </div>

      <div className="wc-ticks" aria-hidden>
        {["wc.tick1", "wc.tick2", "wc.tick3"].map((k, i) => <span key={k} style={{ animationDelay: `${i * 0.6}s` }}><i />{t(k)}</span>)}
      </div>
      <a className="wc-scroll" href="#platform" onClick={explore} aria-label={t("pf.explore")}><i /></a>
    </section>
  );
}

function Head({ title, onClose, tag }: { title: string; onClose?: () => void; tag?: string }) {
  const { t } = useT();
  return <header><i className="wc-pulse" aria-hidden /><b>{title}</b>{tag && <em className="wc-demo">{tag}</em>}{onClose && <button type="button" onClick={onClose} aria-label={t("common.cancel")}>×</button>}</header>;
}

function Rows({ rows }: { rows: [string, React.ReactNode][] }) {
  return <dl>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

function DemoPanel() {
  const { t } = useT();
  return (
    <>
      <Head title={t("pf.lp.title")} tag={t("pf.demo_tag")} />
      <div className="wc-thumb demo" role="img" aria-label={t("wc.thumb_demo")}><span>{t("wc.thumb_demo")}</span></div>
      <Rows rows={[[t("wc.sel_loc"), "Mandya, Karnataka"], [t("pf.lp.index"), "NDVI 0.74"], [t("pf.c.soil"), "31%"], [t("pf.lp.monitor"), t("pf.lp.active")]]} />
      <p className="wc-note">{t("wc.hint")}</p>
    </>
  );
}

function SatPanel({ index, onClose }: { index: number; onClose: () => void }) {
  const { t } = useT();
  return (
    <>
      <Head title={SATELLITES[index]} onClose={onClose} />
      <p className="wc-note strong">{t("wc.sat_intro")}</p>
      <Rows rows={[[t("wc.sat_mission"), "Copernicus Sentinel-2"], [t("wc.sat_res"), "10 m (B04 red, B08 NIR)"], [t("wc.sat_rev"), t("wc.sat_rev_v")], [t("wc.sat_use"), "NDVI · NDMI"]]} />
      <p className="wc-note">{t("wc.sat_illus")}</p>
    </>
  );
}

function RegionPanel({ index, signed, onClose }: { index: number; signed: boolean; onClose: () => void }) {
  const { t } = useT(); const r = REGIONS[index];
  return (
    <>
      <Head title={r.name} onClose={onClose} />
      <Rows rows={[[t("wc.coords"), `${r.lat.toFixed(1)}°N, ${r.lon.toFixed(1)}°E`], [t("wc.kind"), t("wc.kind_v")]]} />
      <p className="wc-note">{t("wc.region_note")}</p>
      <Link className="wc-btn primary sm" to={signed ? "/app/farms/new" : "/register"}>{signed ? t("dash.add_farm") : t("pf.get_started")} →</Link>
    </>
  );
}

function FarmPanel({ farm, thumb, state, lang }: { farm: FarmSummary; thumb: { url: string; obs: Observation } | null; state: string; lang: string }) {
  const { t } = useT();
  const hc = HEALTH_COLOR[farm.health_status ?? ""] ?? "#93C5FD";
  return (
    <>
      <Head title={farm.name} />
      <div className="wc-thumb">
        {thumb ? <><img src={thumb.url} alt={t("wc.thumb_alt")} /><span>{thumb.obs.source === "synthetic" ? "SYNTHETIC DEMO · " : "Sentinel-2 · "}{fmtDate(thumb.obs.acquired_at, lang as "en" | "kn")}</span></>
          : <span>{state === "loading" ? "…" : state === "error" ? t("mp.analysis.error") : t("pf.no_obs")}</span>}
      </div>
      <Rows rows={[
        [t("farm.crop"), t(`crop.${farm.crop_type}`)], [t("farm.area"), `${farm.area_ha.toFixed(2)} ha`],
        [t("pf.lp.index"), farm.current_ndvi != null ? `NDVI ${farm.current_ndvi.toFixed(2)}` : t("pf.no_data")],
        [t("pf.c.health"), <b style={{ color: hc }}>{farm.health_status ? t(`h.${farm.health_status}`) : t("pf.no_data")}</b>],
        [t("pf.lp.update"), farm.last_observation_at ? fmtDate(farm.last_observation_at, lang as "en" | "kn") : "—"], [t("pf.lp.monitor"), t(`pf.mon.${farm.monitoring_status}`)],
      ]} />
      <div className="wc-actions"><Link className="wc-btn primary sm" to={`/app/health?farm=${farm.id}`}>{t("pf.c.health")} →</Link><Link className="wc-btn ghost sm" to={`/app/maps?farm=${farm.id}`}>{t("nav.maps")}</Link></div>
    </>
  );
}
