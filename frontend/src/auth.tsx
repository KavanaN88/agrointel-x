import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, setLogoutHandler, tokens } from "./api";
import { useT } from "./i18n";
import type { User } from "./types";

interface Ctx {
  user: User | null; ready: boolean;
  signIn: (path: "login" | "register", body: unknown) => Promise<void>;
  signOut: () => Promise<void>; setUser: (u: User) => void;
}
const Auth = createContext<Ctx>(null as unknown as Ctx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const { setLang } = useT();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  const adopt = useCallback((u: User) => { setUser(u); setLang(u.preferred_language); }, [setLang]);
  useEffect(() => {
    setLogoutHandler(() => setUser(null));
    if (!tokens.has()) { setReady(true); return; }
    api<User>("/auth/me").then(adopt).catch(() => tokens.clear()).finally(() => setReady(true));
  }, [adopt]);

  const signIn: Ctx["signIn"] = async (path, body) => {
    const r = await api<{ access_token: string; refresh_token: string; user: User }>(`/auth/${path}`, { json: body });
    tokens.save(r.access_token, r.refresh_token);
    adopt(r.user);
  };
  const signOut = async () => { try { await api("/auth/logout", { method: "POST" }); } catch { /* already signed out */ } tokens.clear(); setUser(null); };
  return <Auth.Provider value={{ user, ready, signIn, signOut, setUser: adopt }}>{children}</Auth.Provider>;
}
export const useAuth = () => useContext(Auth);
