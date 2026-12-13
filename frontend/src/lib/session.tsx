"use client";

import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { MotionConfig } from "framer-motion";
import { api, ApiError, publicApi } from "./api";
import type { Locale } from "./i18n";
import { clearReflectionDrafts } from "./reflection-drafts";
import { TelegramProvider, useTelegram } from "./telegram";
import type { Profile } from "./types";

const sessionKey = ["session"] as const;
const sessionSignal = "olea.session-changed";

function launchMarker(initData: string) {
  return new URLSearchParams(initData).get("hash")?.slice(-16) ?? null;
}

function notifyOtherTabs(signedOutId?: number) {
  const signal = signedOutId === undefined ? "signed-in" : "signed-out:" + signedOutId;
  try { localStorage.setItem(sessionSignal, signal + ":" + crypto.randomUUID()); }
  catch { /* Session cookies still work when browser storage is unavailable. */ }
}
type Session = {
  profile: Profile | null;
  pending: boolean;
  error: Error | null;
  expired: boolean;
  reload: () => void;
  signedIn: () => Promise<void>;
  signedOut: () => void;
  saveLocale: (locale: Locale) => void;
};
const SessionContext = createContext<Session | null>(null);

function SessionProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const initData = useTelegram()?.initData;
  const [expired, setExpired] = useState(false);
  const [telegramPending, setTelegramPending] = useState(false);
  const attemptedLaunch = useRef<string | null>(null);
  const localeUpdates = useRef(Promise.resolve());
  const session = useQuery({
    queryKey: sessionKey,
    queryFn: async () => {
      const state = await publicApi<{ active: boolean }>("session");
      return state.active ? api<Profile>("users/me") : null;
    },
    staleTime: Infinity,
    retry: false,
  });

  useEffect(() => {
    const expire = () => {
      const account = client.getQueryData<Profile>(sessionKey);
      if (account) clearReflectionDrafts(account.id);
      client.removeQueries({ queryKey: ["member"] });
      client.setQueryData(sessionKey, null);
      setExpired(true);
    };
    const syncSession = (event: StorageEvent) => {
      if (event.key !== sessionSignal) return;
      const signedOut = /^signed-out:([0-9]+):/.exec(event.newValue ?? "");
      if (signedOut) clearReflectionDrafts(Number(signedOut[1]));
      if (initData) attemptedLaunch.current = launchMarker(initData);
      setExpired(false);
      void client.cancelQueries({ queryKey: sessionKey });
      client.removeQueries({ queryKey: ["member"] });
      client.resetQueries({ queryKey: sessionKey }).catch(() => undefined);
    };
    window.addEventListener("olea:session-expired", expire);
    window.addEventListener("storage", syncSession);
    return () => {
      window.removeEventListener("olea:session-expired", expire);
      window.removeEventListener("storage", syncSession);
    };
  }, [client, initData]);

  const profile = session.data ?? null;
  const authPending = session.isPending && !session.error;
  useEffect(() => {
    if (!initData || authPending || session.error || profile || expired
      || window.location.pathname.startsWith("/auth")) return;
    const launch = launchMarker(initData);
    if (!launch || attemptedLaunch.current === launch) return;
    attemptedLaunch.current = launch;
    try {
      if (sessionStorage.getItem("olea.telegram-attempted") === launch) return;
      sessionStorage.setItem("olea.telegram-attempted", launch);
    } catch {
      // Browsers can deny storage access to embedded Mini Apps.
    }
    setTelegramPending(true);
    publicApi("auth/telegram/login", { method: "POST", body: { init_data: initData } })
      .then(() => {
        notifyOtherTabs();
        return client.invalidateQueries({ queryKey: sessionKey });
      })
      .catch(() => { /* Email sign-in remains available when automatic login cannot complete. */ })
      .finally(() => setTelegramPending(false));
  }, [initData, authPending, session.error, profile, client, expired]);

  const saveLocale = useCallback((locale: Locale) => {
    const accountId = client.getQueryData<Profile | null>(sessionKey)?.id;
    if (!accountId) return;
    localeUpdates.current = localeUpdates.current.then(async () => {
      const account = client.getQueryData<Profile | null>(sessionKey);
      if (account?.id !== accountId || account.locale === locale) return;
      const updated = await api<Profile>("users/me", { method: "PATCH", body: { locale } });
      client.setQueryData<Profile | null>(sessionKey, current =>
        current?.id === accountId && updated.id === accountId ? { ...current, locale: updated.locale } : current);
    }).catch(() => { /* The selected language remains saved on this device. */ });
  }, [client]);

  return <SessionContext.Provider value={{
    profile, pending: authPending || telegramPending,
    error: session.error instanceof ApiError && session.error.status === 401 ? null : session.error,
    expired, saveLocale,
    reload: () => { void session.refetch(); },
    signedIn: async () => {
      const user = await api<Profile>("users/me");
      client.removeQueries({ queryKey: ["member"] });
      client.setQueryData(sessionKey, user);
      setExpired(false);
      notifyOtherTabs();
    },
    signedOut: () => {
      if (profile) clearReflectionDrafts(profile.id);
      if (initData) {
        const launch = launchMarker(initData);
        attemptedLaunch.current = launch;
        try { if (launch) sessionStorage.setItem("olea.telegram-attempted", launch); }
        catch { /* The in-memory marker is enough for this page. */ }
      }
      client.removeQueries({ queryKey: ["member"] });
      client.setQueryData(sessionKey, null);
      setExpired(false);
      notifyOtherTabs(profile?.id);
    },
  }}>{children}</SessionContext.Provider>;
}

export function useSession() {
  const session = useContext(SessionContext);
  if (!session) throw new Error("Session provider is missing");
  return session;
}

export function Providers({ children, telegram }: {
  children: ReactNode; telegram: { origin?: string; nonce?: string };
}) {
  const [client] = useState(() => new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 25_000,
        networkMode: "always",
        retry: (count, error) => count < 1 && error instanceof ApiError && error.status >= 500,
      },
      mutations: { networkMode: "always" },
    },
  }));
  return <QueryClientProvider client={client}>
    <MotionConfig reducedMotion="user">
      <TelegramProvider {...telegram}><SessionProvider>{children}</SessionProvider></TelegramProvider>
    </MotionConfig>
  </QueryClientProvider>;
}
