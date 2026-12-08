import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { useT } from "../i18n";
import { ErrorNote, Field, LangSwitch, Logo, PasswordInput, PasswordStrength } from "../components/common";

function Shell({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="auth">
      <div className="auth-bg" aria-hidden />
      <div className="auth-card">
        <div className="auth-top"><Link to="/"><Logo /></Link><LangSwitch /></div>
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  );
}

export function Login() {
  const { t } = useT(); const { signIn, user } = useAuth(); const nav = useNavigate();
  const [email, setEmail] = useState(""); const [password, setPassword] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/app" replace />;
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(""); setBusy(true);
    try { await signIn("login", { email, password }); nav("/app"); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  return (
    <Shell title={t("auth.welcome")}>
      <p className="muted small" style={{ marginTop: "-.6rem" }}>{t("auth.welcome_d")}</p>
      <form onSubmit={submit}>
        <Field label={t("auth.email")}><input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        <Field label={t("auth.password")}><PasswordInput value={password} onChange={setPassword} autoComplete="current-password" /></Field>
        <ErrorNote msg={err} />
        <button className="btn primary block" disabled={busy}>{t("auth.login")}</button>
      </form>
      <p className="alt"><Link to="/forgot">{t("auth.forgot")}</Link></p>
      <p className="alt">{t("auth.no_account")} <Link to="/register">{t("auth.register")}</Link></p>
    </Shell>
  );
}

export function Register() {
  const { t, lang } = useT(); const { signIn, user } = useAuth(); const nav = useNavigate();
  const [f, setF] = useState({ full_name: "", email: "", mobile: "", password: "", address: "" });
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/app" replace />;
  const up = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(""); setBusy(true);
    try { await signIn("register", { ...f, address: f.address || null, preferred_language: lang }); nav("/app"); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  return (
    <Shell title={t("auth.register")}>
      <p className="muted small" style={{ marginTop: "-.6rem" }}>{t("auth.create_d")}</p>
      <form onSubmit={submit}>
        <Field label={t("auth.name")}><input required minLength={2} value={f.full_name} onChange={up("full_name")} autoComplete="name" /></Field>
        <Field label={t("auth.email")}><input type="email" required value={f.email} onChange={up("email")} autoComplete="email" /></Field>
        <Field label={t("auth.mobile")}><input type="tel" required value={f.mobile} onChange={up("mobile")} autoComplete="tel" /></Field>
        <Field label={`${t("auth.address")} (${t("common.optional")})`}><input value={f.address} onChange={up("address")} /></Field>
        <Field label={t("auth.password")}><PasswordInput value={f.password} onChange={(v) => setF({ ...f, password: v })} autoComplete="new-password" minLength={8} /><PasswordStrength value={f.password} /></Field>
        <ErrorNote msg={err} />
        <button className="btn primary block" disabled={busy}>{t("auth.register")}</button>
      </form>
      <p className="alt">{t("auth.have_account")} <Link to="/login">{t("auth.login")}</Link></p>
    </Shell>
  );
}

export function Forgot() {
  const { t } = useT();
  const [email, setEmail] = useState(""); const [code, setCode] = useState(""); const [pw, setPw] = useState("");
  const [step, setStep] = useState<1 | 2 | 3>(1); const [dev, setDev] = useState(""); const [err, setErr] = useState("");
  async function send(e: FormEvent) {
    e.preventDefault(); setErr("");
    try { const r = await api<{ dev_code?: string }>("/auth/forgot-password", { json: { email } }); setDev(r.dev_code ?? ""); setStep(2); } catch (x) { setErr((x as Error).message); }
  }
  async function reset(e: FormEvent) {
    e.preventDefault(); setErr("");
    try { await api("/auth/reset-password", { json: { email, code, new_password: pw } }); setStep(3); } catch (x) { setErr((x as Error).message); }
  }
  return (
    <Shell title={t("auth.reset_title")}>
      {step === 1 && <form onSubmit={send}><Field label={t("auth.email")}><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field><ErrorNote msg={err} /><button className="btn primary block">{t("auth.send_code")}</button></form>}
      {step === 2 && <form onSubmit={reset}>
        {dev && <div className="note info">{t("auth.dev_code")}: <b>{dev}</b></div>}
        <Field label={t("auth.code")}><input required inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} /></Field>
        <Field label={t("auth.new_password")}><PasswordInput value={pw} onChange={setPw} minLength={8} autoComplete="new-password" /><PasswordStrength value={pw} /></Field>
        <ErrorNote msg={err} /><button className="btn primary block">{t("auth.reset")}</button></form>}
      {step === 3 && <div><div className="note ok">{t("auth.reset_done")}</div><Link className="btn primary block" to="/login">{t("auth.login")}</Link></div>}
      <p className="alt"><Link to="/login">{t("common.back")}</Link></p>
    </Shell>
  );
}
