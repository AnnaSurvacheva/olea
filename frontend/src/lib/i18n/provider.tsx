"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { errorMessage } from "../api";
import { formatDay } from "../dates";
import { isMessage, languages, localeCookie, pluralTranslator, resolveLocale, translator, type Locale } from "./index";

const storageKey = "olea.locale";

const LocaleContext = createContext<{
  locale: Locale;
  t: ReturnType<typeof translator>;
  plural: ReturnType<typeof pluralTranslator>;
  date: (day: string, options: Intl.DateTimeFormatOptions) => string;
  errorText: (error: unknown) => string;
  validationText: (message?: string) => string;
  setLocale: (locale: Locale) => void;
} | null>(null);

export function LocaleProvider({ initialLocale, children }: { initialLocale: Locale; children: ReactNode }) {
  const router = useRouter();
  const [locale, setLocale] = useState(initialLocale);
  const serverLocaleOnMount = useRef(initialLocale);

  const selectLocale = useCallback((next: Locale) => {
    setLocale(next);
    const secure = window.location.protocol === "https:" ? "; Secure; SameSite=None; Partitioned" : "; SameSite=Lax";
    document.cookie = `${localeCookie}=${next}; Path=/; Max-Age=31536000${secure}`;
    router.refresh();
  }, [router]);

  useEffect(() => {
    try {
      const saved = localStorage.getItem(storageKey);
      if (saved && resolveLocale(saved) !== serverLocaleOnMount.current) selectLocale(resolveLocale(saved));
    } catch { /* The preference cookie can still be used when storage is unavailable. */ }

    const sync = (event: StorageEvent) => {
      if (event.key === storageKey && event.newValue) selectLocale(resolveLocale(event.newValue));
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, [selectLocale]);

  useEffect(() => { document.documentElement.lang = locale; }, [locale]);

  const value = useMemo(() => {
    const t = translator(locale);
    return {
      locale,
      t,
      plural: pluralTranslator(locale),
      date: (day: string, options: Intl.DateTimeFormatOptions) => formatDay(day, options, locale),
      errorText: (error: unknown) => errorMessage(error, locale),
      validationText: (message?: string) => message && isMessage(message) ? t(message)
        : t("Some information was invalid. Please check your entries."),
      setLocale: (next: Locale) => {
        try { localStorage.setItem(storageKey, next); }
        catch { /* The preference cookie can still be used when storage is unavailable. */ }
        selectLocale(next);
      },
    };
  }, [locale, selectLocale]);

  return <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>;
}

export function useLocale() {
  const value = useContext(LocaleContext);
  if (!value) throw new Error("Locale provider is missing");
  return value;
}

export function LanguageSelector({ onSelect }: { onSelect?: (locale: Locale) => void }) {
  const { locale, t, setLocale } = useLocale();
  return <select className="language-selector" aria-label={t("Language")} value={locale}
    onChange={event => {
      const next = resolveLocale(event.target.value);
      setLocale(next);
      onSelect?.(next);
    }}>
    {Object.entries(languages).map(([code, name]) => <option key={code} value={code} lang={code}>{name}</option>)}
  </select>;
}
