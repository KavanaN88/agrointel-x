import { useEffect, useState } from "react";
import { api, ApiError, blobUrl, download } from "../api";
import { useT } from "../i18n";
import { Card, ErrorNote, Spinner, fmtDateTime } from "./common";

interface View { kind: string; label: string; note: string }
interface Receipt {
  observation_id: string; message: string; synthetic: boolean; usable: boolean; unusable_reason: string | null; platform: string; provider: string | null; product: string | null;
  scene_id: string; acquired_at: string; received_at: string; cloud_cover_scene_pct: number | null; cloud_cover_farm_pct: number | null; observable_pct: number | null;
  grid: number[] | null; pixel_size_m: number | null; bands: string[]; geotiff_bytes: number | null; processing_version: string | null; views: View[]; not_available: string;
}

/** "Satellite image received": the delivery message, the picture(s) rendered from the stored bands, and the facts about the delivery. */
export default function SatelliteReceipt({ obsId }: { obsId: string | null }) {
  const { t, lang } = useT();
  const [r, setR] = useState<Receipt | null>(null); const [err, setErr] = useState(""); const [kind, setKind] = useState("ndvi");
  const [img, setImg] = useState(""); const [imgErr, setImgErr] = useState(false);

  useEffect(() => {
    setR(null); setErr("");
    if (!obsId) return;
    api<Receipt>(`/observations/${obsId}/receipt`).then(setR).catch((e) => setErr(e instanceof ApiError ? e.message : String(e)));
  }, [obsId]);
  useEffect(() => {
    let u = ""; setImg(""); setImgErr(false);
    if (!obsId) return;
    const path = kind === "ndvi" ? `/observations/${obsId}/ndvi.png` : `/observations/${obsId}/composite.png?kind=${kind}`;
    blobUrl(path).then((x) => { u = x; setImg(x); }).catch(() => setImgErr(true));
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [obsId, kind]);

  if (!obsId) return <Card title={t("rcv.title")}><p className="muted">{t("rcv.none")}</p></Card>;
  if (err) return <Card title={t("rcv.title")}><ErrorNote msg={err} /></Card>;
  if (!r) return <Card title={t("rcv.title")}><Spinner /></Card>;
  const view = r.views.find((v) => v.kind === kind);
  const kb = r.geotiff_bytes ? `${(r.geotiff_bytes / 1024).toFixed(0)} KB` : "—";
  return (
    <Card title={t("rcv.title")}>
      <div className={`rcv-msg ${r.synthetic ? "syn" : r.usable ? "ok" : "warn"}`} role="status">
        <span className="rcv-ico" aria-hidden="true">📡</span>
        <div><b>{r.synthetic ? t("rcv.demo_head") : r.usable ? t("rcv.ok_head") : t("rcv.skip_head")}</b><p>{r.message}</p><small>{t("rcv.received")}: {fmtDateTime(r.received_at, lang)}</small></div>
      </div>
      <div className="rcv-grid">
        <div>
          <div className="ai-tabs" role="tablist">{r.views.map((v) => <button key={v.kind} role="tab" aria-selected={kind === v.kind} className={kind === v.kind ? "on" : ""} onClick={() => setKind(v.kind)}>{v.label.split(" (")[0]}</button>)}</div>
          <div className="rcv-img">{img ? <img src={img} alt={view?.label ?? ""} /> : imgErr ? <p className="muted">{t("rcv.no_img")}</p> : <Spinner />}</div>
          {view && <small className="ai-note"><b>{view.label}.</b> {view.note}</small>}
          <small className="ai-note">{r.not_available}</small>
        </div>
        <dl className="ai-meta">
          <dt>{t("rcv.satellite")}</dt><dd>{r.synthetic ? <b className="syn">SYNTHETIC DEMO</b> : r.platform}</dd>
          <dt>{t("rcv.product")}</dt><dd>{r.product ?? t("rcv.not_real")}</dd>
          <dt>{t("rcv.via")}</dt><dd>{r.provider ?? "—"}</dd>
          <dt>{t("rcv.scene")}</dt><dd>{r.scene_id}</dd>
          <dt>{t("rcv.captured")}</dt><dd>{fmtDateTime(r.acquired_at, lang)}</dd>
          <dt>{t("rcv.cloud_scene")}</dt><dd>{r.cloud_cover_scene_pct ?? "—"}%</dd>
          <dt>{t("rcv.cloud_farm")}</dt><dd>{r.cloud_cover_farm_pct ?? "—"}%</dd>
          <dt>{t("rcv.observable")}</dt><dd>{r.observable_pct ?? "—"}%</dd>
          <dt>{t("rcv.resolution")}</dt><dd>{r.pixel_size_m ? `${r.pixel_size_m} m` : "—"}{r.grid ? ` · ${r.grid[1]}×${r.grid[0]} px` : ""}</dd>
          <dt>{t("rcv.bands")}</dt><dd>{r.bands.join(", ")}</dd>
          <dt>{t("rcv.size")}</dt><dd>{kb}</dd>
        </dl>
      </div>
      <div className="sc-row"><button className="btn" onClick={() => download(`/observations/${r.observation_id}/geotiff`, `observation-${r.observation_id}.tif`)}>{t("rcv.download")}</button></div>
    </Card>
  );
}
