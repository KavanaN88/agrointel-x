import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import en from "./en.json";
import kn from "./kn.json";
import type { Bilingual, Lang } from "../types";

const dict: Record<Lang, Record<string, string>> = { en, kn };
const KEY = "agri.lang";
const read = (): Lang => { try { return localStorage.getItem(KEY) === "kn" ? "kn" : "en"; } catch { return "en"; } };

interface Ctx { lang: Lang; setLang: (l: Lang) => void; t: (key: string, vars?: Record<string, string | number>) => string; pick: (b: Bilingual) => string }
const I18n = createContext<Ctx>(null as unknown as Ctx);

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setL] = useState<Lang>(read);
  const setLang = useCallback((l: Lang) => { setL(l); try { localStorage.setItem(KEY, l); } catch { /* ignore */ } }, []);
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);
  const value = useMemo<Ctx>(() => ({
    lang, setLang,
    t: (key, vars) => {
      let s = dict[lang][key] ?? dict.en[key] ?? key;
      if (vars) for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, String(v));
      return s;
    },
    pick: (b) => b[lang] || b.en,
  }), [lang, setLang]);
  return <I18n.Provider value={value}>{children}</I18n.Provider>;
}
export const useT = () => useContext(I18n);
