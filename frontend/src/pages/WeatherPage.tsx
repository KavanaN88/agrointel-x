import { useState } from "react";
import { api } from "../api";
import { speak, stopSpeaking } from "../voice";
import { useT } from "../i18n";
import { useLoad } from "../hooks";
import type { AlertItem, FarmSummary } from "../types";
import { Card, SevBadge, Spinner, fmtDateTime } from "../components/common";
import { FarmPage, useFarmPick } from "../components/premium/FarmPicker";
import { BarChart } from "../components/premium/charts";
import { WxIcon, compass, wxLabel } from "../components/premium/wx";
import type { Forecast } from "../components/premium/types";

export default function WeatherPage() {
  const { t } = useT(); const p = useFarmPick();
  return <FarmPage title={t("nav.weather")} sub={t("pf.wx.page_sub")} p={p}>{(f) => <WeatherBody key={f.id} farm={f} />}</FarmPage>;
}

function WeatherBody({ farm }: { farm: FarmSummary }) {
  const { t, lang } = useT();
  const fc = useLoad<Forecast>(`/farms/${farm.id}/weather/forecast`, { refreshMs: 600000 });
  const past = useLoad<AlertItem[]>(`/alerts?farm_id=${farm.id}&state=resolved&limit=30`, { validate: Array.isArray });
  const [say, setSay] = useState(false); const [voiceMsg, setVoiceMsg] = useState(""); const [ackErr, setAckErr] = useState("");
  if (fc.loading) return <Spinner />;
  if (fc.error) return <div className="note error" role="alert">{fc.error} <button className="btn ghost sm" onClick={fc.reload}>{t("pf.retry")}</button></div>;
  const d = fc.data;
  if (!d || d.status !== "ok") return <div className="note warn" role="status">{t("pf.wx_unavail")}{d && "detail" in d ? ` — ${d.detail}` : ""} <button className="btn ghost sm" onClick={fc.reload}>{t("pf.retry")}</button></div>;
  const c = d.current; const L = lang === "kn" ? "kn" : "en";
  const loc = (n: string) => new Date(n).toLocaleTimeString(lang === "kn" ? "kn-IN" : undefined, { hour: "numeric" });
  const day = (s: string) => new Date(s).toLocaleDateString(lang === "kn" ? "kn-IN" : undefined, { weekday: "short", day: "numeric", month: "short" });
  const wb = d.water_balance;
  const weatherPast = (past.data ?? []).filter((a) => a.alert_type === "weather");
  async function ack(id: string) { setAckErr(""); try { await api(`/alerts/${id}/acknowledge`, { method: "PATCH" }); fc.reload(); } catch (e) { setAckErr((e as Error).message); } }
  function listen() {
    if (say) { stopSpeaking(); setSay(false); return; }
    const text = d && d.status === "ok" ? (d.alerts.length ? d.alerts.map((a) => `${a.title[L]}. ${a.message[L]}`).join(" ") : t("wg.none")) : "";
    const r = speak(text, lang === "kn" ? "kn-IN" : "en-IN");
    setVoiceMsg(r === "ok" ? "" : t(r === "no_voice" ? "adv.no_voice" : "adv.no_speech"));
    if (r === "ok") { setSay(true); const iv = window.setInterval(() => { if (!window.speechSynthesis.speaking) { setSay(false); window.clearInterval(iv); } }, 500); }
  }
  return (
    <div className="wg">
      <p className="pf-note">{t("wg.monitoring")}: <b>{farm.name}</b> · {t("pf.updated")}: {new Date(d.fetched_at).toLocaleString()} · {d.source}
        <details className="wg-coords"><summary>{t("wg.coords")}</summary>{d.location.lat.toFixed(4)}, {d.location.lng.toFixed(4)} · {t("pf.wx.period")}</details></p>

      <Card title={t("wg.alerts")} actions={<button className="btn ghost sm" onClick={listen}>{say ? `■ ${t("adv.stop")}` : `🔊 ${t("adv.listen")}`}</button>}>
        {d.alerts.length === 0 ? <p className="wg-none">✔ {t("wg.none")}</p> : (
          <ul className="wg-list">{d.alerts.map((a) => (
            <li key={a.id} className={`wg-alert s${a.severity}`}>
              <div className="rt wrap"><SevBadge severity={a.severity} /><b>{a.title[L]}</b></div>
              <p>{a.message[L]}</p>
              <small className="muted">{t("wg.source")}: {t("wg.src_model")} · {fmtDateTime(a.created_at, lang)}</small>
              <div className="actions">{a.acknowledged_at ? <span className="chip">{t("wg.seen")}</span> : <button className="btn ghost sm" onClick={() => ack(a.id)}>{t("wg.ack")}</button>}</div>
            </li>))}</ul>)}
        {ackErr && <p className="small warn-t">{ackErr}</p>}{voiceMsg && <p className="small warn-t">{voiceMsg}</p>}
        <div className="note info">{!d.coverage.official_warnings && t("wg.no_official")} {!d.coverage.nowcast && t("wg.no_nowcast")}</div>
      </Card>

      <div className="pf-two">
        <Card title={t("pf.wx.now")}>
          <div className="pf-wxnow"><WxIcon code={c.code} size={64} /><div><b className="pf-bigtemp">{c.temp_c != null ? `${c.temp_c.toFixed(0)}°C` : "—"}</b><span>{wxLabel(c.code)}</span>{c.feels_c != null && <small>{t("pf.feels")} {c.feels_c.toFixed(0)}°C</small>}</div></div>
          <dl className="pf-kv"><dt>{t("pf.humidity")}</dt><dd>{c.humidity ?? "—"}%</dd><dt>{t("pf.wind")}</dt><dd>{c.wind_kmh ?? "—"} km/h</dd><dt>{t("pf.rain_now")}</dt><dd>{c.rain_mm ?? 0} mm</dd></dl>
        </Card>
        <Card title={t("wg.advice")}>
          {d.insights.length === 0 ? <p className="pf-sub">{t("pf.wx.no_insights")}</p> : <ul className="pf-points">{d.insights.map((i, k) => <li key={k} className={i.severity}>{t(`pf.ins.${i.code}`)}{i.date ? ` (${day(i.date)})` : ""}: <b>{i.value}</b>{i.code === "dry_week" && <><br /><small className="muted">{t("wg.dry_hint")}</small></>}</li>)}</ul>}
          {wb && <p className="pf-sub">{t("wg.wb", { days: wb.days })}: {t("pf.rain7")} <b>{wb.rain_mm} mm</b> · {t("wg.loss")} <b>{wb.et0_mm} mm</b><br /><small className="muted">{t("wg.wb_note")}</small></p>}
        </Card>
      </div>

      <Card title={t("pf.wx.hourly")}><div className="pf-hours" tabIndex={0} aria-label={t("pf.wx.hourly")}>{d.hourly.map((h, i) => <div key={h.time} className={`pf-hour${i === 0 ? " now" : ""}`}><small>{i === 0 ? t("wg.now") : loc(h.time)}</small><WxIcon code={h.code} size={26} /><b>{h.temp_c != null ? `${h.temp_c.toFixed(0)}°` : "—"}</b><small>{h.rain_prob != null ? `${h.rain_prob}%` : "—"}</small></div>)}</div><p className="pf-note">{t("wg.hour_note")}</p></Card>

      <Card title={t("pf.wx.daily")}>
        <div className="pf-scroll"><table className="pf-table"><thead><tr><th></th><th>{t("obs.date")}</th><th>{t("pf.hi_lo")}</th><th>{t("pf.rain_mm")}</th><th>{t("pf.rain_prob")}</th><th>{t("pf.wind")}</th><th>{t("wg.loss")}</th></tr></thead><tbody>
          {d.daily.map((x) => <tr key={x.date}><td><WxIcon code={x.code} size={24} /></td><td>{day(x.date)}</td><td>{x.tmax_c?.toFixed(0) ?? "—"}° / {x.tmin_c?.toFixed(0) ?? "—"}°</td><td>{x.rain_mm ?? "—"}</td><td>{x.rain_prob ?? "—"}%</td><td>{x.wind_kmh ?? "—"} km/h</td><td>{x.et0_mm ?? "—"}</td></tr>)}</tbody></table></div>
        <BarChart label={t("pf.rain_mm")} color="#8CCB5E" unit=" mm" bars={d.daily.map((x) => ({ label: new Date(x.date).toLocaleDateString(lang === "kn" ? "kn-IN" : undefined, { weekday: "short" }), value: x.rain_mm ?? 0 }))} />
        <p className="pf-note">{t("wg.loss_note")}</p>
      </Card>

      <details className="fh-more"><summary>{t("wg.history")}</summary>
        {weatherPast.length === 0 ? <p className="pf-missing">{t("wg.no_history")}</p> :
          <ul className="fc-hist">{weatherPast.map((a) => <li key={a.id}><SevBadge severity={a.severity} /> <b>{(a.title as unknown as { en: string; kn: string })[L]}</b><br /><small className="muted">{fmtDateTime(a.created_at, lang)}{a.resolved_at ? ` → ${fmtDateTime(a.resolved_at, lang)}` : ""}</small></li>)}</ul>}
      </details>
    </div>
  );
}
