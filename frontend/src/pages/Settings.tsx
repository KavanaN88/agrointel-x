import { useEffect, useState } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { useT } from "../i18n";
import type { Prefs, Session, User } from "../types";
import { Card, ErrorNote, Field, fmtDateTime } from "../components/common";

export default function Settings() {
  const { t, lang } = useT(); const { user, setUser } = useAuth();
  const [p, setP] = useState({ full_name: user?.full_name ?? "", mobile: user?.mobile ?? "", address: user?.address ?? "", preferred_language: user?.preferred_language ?? "en" });
  const [prefs, setPrefs] = useState<Prefs | null>(null); const [sessions, setSessions] = useState<Session[]>([]);
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  const loadS = () => api<Session[]>("/auth/sessions").then(setSessions);
  useEffect(() => { api<Prefs>("/notification-preferences").then(setPrefs); loadS(); }, []);
  const run = async (fn: () => Promise<unknown>) => { setErr(""); setMsg(""); try { await fn(); setMsg(t("set.saved")); } catch (e) { setErr((e as Error).message); } };
  if (!prefs) return null;
  const hhmm = (v: string | null) => (v ? v.slice(0, 5) : "");
  return (
    <>
      <h1>{t("nav.settings")}</h1>
      {msg && <div className="note ok">{msg}</div>}<ErrorNote msg={err} />
      <Card title={t("set.profile")}>
        <div className="form-grid">
          <Field label={t("auth.name")}><input value={p.full_name} onChange={(e) => setP({ ...p, full_name: e.target.value })} /></Field>
          <Field label={t("auth.mobile")}><input value={p.mobile} onChange={(e) => setP({ ...p, mobile: e.target.value })} /></Field>
          <Field label={t("auth.address")}><input value={p.address} onChange={(e) => setP({ ...p, address: e.target.value })} /></Field>
          <Field label={t("common.language")}><select value={p.preferred_language} onChange={(e) => setP({ ...p, preferred_language: e.target.value as "en" | "kn" })}><option value="en">English</option><option value="kn">ಕನ್ನಡ</option></select></Field>
        </div>
        <button className="btn primary" onClick={() => run(async () => setUser(await api<User>("/auth/me", { method: "PATCH", json: p })))}>{t("common.save")}</button>
      </Card>
      <Card title={t("set.notifications")}>
        <div className="checks">{(["inapp", "email", "sms", "push"] as const).map((k) => <label key={k} className="check"><input type="checkbox" checked={prefs[k]} onChange={(e) => setPrefs({ ...prefs, [k]: e.target.checked })} />{t(`ch.${k}`)}</label>)}</div>
        <p className="small muted">{t("set.sms_note")}</p>
        <div className="form-grid">
          <Field label={t("set.min_sev")}><select value={prefs.min_severity} onChange={(e) => setPrefs({ ...prefs, min_severity: Number(e.target.value) })}>{[0, 1, 2, 3].map((s) => <option key={s} value={s}>{t(`sev.${s}`)}</option>)}</select></Field>
          <Field label={`${t("set.quiet")} · ${t("set.from")}`}><input type="time" value={hhmm(prefs.quiet_start)} onChange={(e) => setPrefs({ ...prefs, quiet_start: e.target.value || null })} /></Field>
          <Field label={t("set.to")}><input type="time" value={hhmm(prefs.quiet_end)} onChange={(e) => setPrefs({ ...prefs, quiet_end: e.target.value || null })} /></Field>
        </div>
        <button className="btn primary" onClick={() => run(() => api("/notification-preferences", { method: "PUT", json: prefs }))}>{t("common.save")}</button>
      </Card>
      <Card title={t("set.password")}>
        <div className="form-grid">
          <Field label={t("set.current")}><input type="password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} autoComplete="current-password" /></Field>
          <Field label={t("auth.new_password")} hint={t("auth.pw_rules")}><input type="password" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} autoComplete="new-password" /></Field>
        </div>
        <button className="btn primary" onClick={() => run(async () => { await api("/auth/change-password", { json: pw }); setPw({ current_password: "", new_password: "" }); loadS(); })}>{t("common.save")}</button>
      </Card>
      <Card title={t("set.sessions")} actions={<button className="btn ghost sm" onClick={() => run(async () => { await api("/auth/sessions/revoke-others", { method: "POST" }); loadS(); })}>{t("set.revoke_others")}</button>}>
        <ul className="rows">{sessions.map((s) => <li key={s.id}><div><b>{s.current ? t("set.current_device") : (s.user_agent ?? "").slice(0, 60) || "device"}</b><small>{s.ip_address} · {fmtDateTime(s.last_used_at, lang)}</small></div>
          {!s.current && <button className="btn ghost sm" onClick={() => run(async () => { await api(`/auth/sessions/${s.id}`, { method: "DELETE" }); loadS(); })}>{t("set.revoke")}</button>}</li>)}</ul>
      </Card>
    </>
  );
}
