import { useState, type ReactNode } from "react";
import { useT } from "../i18n";
import { api, tokens } from "../api";

export function HealthBadge({ status }: { status: string | null | undefined }) {
  const { t } = useT();
  const s = status ?? "none";
  return <span className={`badge h-${s}`}>{t(`h.${s}`)}</span>;
}
export function SevBadge({ severity }: { severity: number }) {
  const { t } = useT();
  return <span className={`badge sev-${severity}`}>{t(`sev.${severity}`)}</span>;
}
export function StateBadge({ state }: { state: string | null | undefined }) {
  const { t } = useT();
  return state ? <span className={`badge st-${state}`}>{t(`state.${state}`)}</span> : null;
}
export function Card({ title, children, actions, className = "" }: { title?: ReactNode; children: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && <header className="card-head">{title && <h3>{title}</h3>}{actions}</header>}
      {children}
    </section>
  );
}
export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}
export function Spinner() { return <div className="spinner" role="status" aria-label="loading" />; }
export function ErrorNote({ msg }: { msg: string }) { return msg ? <div className="note error" role="alert">{msg}</div> : null; }
export const fmtDate = (s: string | null | undefined, lang: string) =>
  s ? new Date(s).toLocaleDateString(lang === "kn" ? "kn-IN" : "en-IN", { day: "numeric", month: "short", year: "numeric" }) : "–";
export const fmtDateTime = (s: string, lang: string) =>
  new Date(s).toLocaleString(lang === "kn" ? "kn-IN" : "en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const pct = (v: number | null | undefined, d = 0) => (v == null ? "–" : `${(v * 100).toFixed(d)}%`);

export function LangSwitch() {
  const { lang, setLang: set } = useT();
  const setLang = (l: "en" | "kn") => { set(l); if (tokens.has()) api("/auth/me", { method: "PATCH", json: { preferred_language: l } }).catch(() => {}); };
  return (
    <div className="lang" role="group" aria-label="Language">
      <button className={lang === "en" ? "on" : ""} onClick={() => setLang("en")}>EN</button>
      <button className={lang === "kn" ? "on" : ""} onClick={() => setLang("kn")}>ಕನ್ನಡ</button>
    </div>
  );
}
export function Logo({ small }: { small?: boolean }) {
  return (
    <span className={`logo ${small ? "sm" : ""}`}>
      <svg viewBox="0 0 40 32" width="38" height="30" aria-hidden><defs><linearGradient id="lgx" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#A3FF75" /><stop offset="1" stopColor="#22C55E" /></linearGradient></defs>
        <path d="M6 24C6 12 14 5 28 4c0 12-7 20-20 20z" fill="url(#lgx)" /><path d="M6 27C12 19 18 14 25 9" stroke="#061D17" strokeWidth="1.6" fill="none" strokeLinecap="round" />
        <ellipse cx="22" cy="17" rx="17" ry="5.5" transform="rotate(-24 22 17)" fill="none" stroke="#48D9FF" strokeWidth="1.3" opacity=".9" /><circle cx="35" cy="9.5" r="2.4" fill="#48D9FF" /></svg>
      <span className="lt"><b>AgriAgent<em> Cloud</em></b>{!small && <small>Crop intelligence</small>}</span>
    </span>
  );
}

export function PasswordInput({ value, onChange, autoComplete, minLength, required = true }: { value: string; onChange: (v: string) => void; autoComplete?: string; minLength?: number; required?: boolean }) {
  const { t } = useT();
  const [show, setShow] = useState(false);
  return (
    <div className="pw">
      <input type={show ? "text" : "password"} value={value} onChange={(e) => onChange(e.target.value)} autoComplete={autoComplete} minLength={minLength} required={required} />
      <button type="button" onClick={() => setShow(!show)}>{show ? t("auth.hide") : t("auth.show")}</button>
    </div>
  );
}

/** Mirrors the server's password rules so users see what is missing before they submit. */
export function PasswordStrength({ value }: { value: string }) {
  const { t } = useT();
  const rules: [string, boolean][] = [
    ["pw.len", value.length >= 8], ["pw.upper", /[A-Z]/.test(value)], ["pw.lower", /[a-z]/.test(value)],
    ["pw.digit", /[0-9]/.test(value)], ["pw.sym", /[^A-Za-z0-9]/.test(value)],
  ];
  const score = rules.filter((r) => r[1]).length;
  return (
    <>
      <div className={`meter s${value ? Math.min(4, Math.max(1, score - 1)) : 0}`}><i /><i /><i /><i /></div>
      <ul className="rules">{rules.map(([k, ok]) => <li key={k} className={ok ? "ok" : ""}>{t(k)}</li>)}</ul>
    </>
  );
}
