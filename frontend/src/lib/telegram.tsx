"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import Script from "next/script";
import { usePathname, useRouter } from "next/navigation";

type Insets = { top: number; right: number; bottom: number; left: number };
type Telegram = {
  initData: string;
  colorScheme: "light" | "dark";
  viewportStableHeight: number;
  safeAreaInset?: Insets;
  contentSafeAreaInset?: Insets;
  ready(): void;
  expand(): void;
  close(): void;
  isVersionAtLeast(version: string): boolean;
  setHeaderColor(color: string): void;
  setBackgroundColor(color: string): void;
  setBottomBarColor?(color: string): void;
  enableClosingConfirmation(): void;
  disableClosingConfirmation(): void;
  HapticFeedback?: { selectionChanged(): void; notificationOccurred(kind: "success" | "error"): void };
  BackButton: { show(): void; hide(): void; onClick(listener: () => void): void; offClick(listener: () => void): void };
  onEvent(event: string, listener: () => void): void;
  offEvent(event: string, listener: () => void): void;
};

declare global {
  interface Window { Telegram?: { WebApp?: Telegram } }
}

const Context = createContext<Telegram | null>(null);
const rootPages = new Set(["/", "/journal", "/mood", "/progress", "/library", "/profile"]);
export function parentPath(path: string) {
  if (/^\/journal\/\d+\/edit$/.test(path)) return path.slice(0, -5);
  if (path.startsWith("/journal/")) return "/journal";
  if (path.startsWith("/library/")) return path.slice(0, path.lastIndexOf("/"));
  if (path.startsWith("/progress/")) return "/progress";
  if (path.startsWith("/settings/")) return "/settings";
  if (path === "/settings" || path === "/premium") return "/profile";
  if (path.startsWith("/auth/")) return "/auth";
  if (path === "/onboarding") return "/profile";
  if (path.startsWith("/today/")) return "/today";
  return "/";
}

export function TelegramProvider({ children, origin, nonce }: {
  children: ReactNode; origin?: string; nonce?: string;
}) {
  const [app, setApp] = useState<Telegram | null>(null);
  const [loadSdk, setLoadSdk] = useState(false);
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (origin !== window.location.origin) return;
    const launch = new URLSearchParams(window.location.hash.slice(1));
    if (launch.has("tgWebAppData")) setLoadSdk(true);
  }, [origin]);

  useEffect(() => {
    const root = document.documentElement;
    if (!app) {
      const preference = window.matchMedia("(prefers-color-scheme: dark)");
      const syncTheme = () => { root.dataset.theme = preference.matches ? "dark" : "light"; };
      syncTheme();
      preference.addEventListener("change", syncTheme);
      return () => preference.removeEventListener("change", syncTheme);
    }
    const setTheme = () => {
      const dark = app.colorScheme === "dark";
      root.dataset.theme = dark ? "dark" : "light";
      const surface = dark ? "#18211c" : "#f4f5ed";
      if (app.isVersionAtLeast("6.1")) {
        app.setHeaderColor(app.isVersionAtLeast("6.9") ? surface : "bg_color");
        app.setBackgroundColor(surface);
      }
      if (app.isVersionAtLeast("7.10")) app.setBottomBarColor?.(surface);
    };
    const setViewport = () => {
      for (const edge of ["top", "bottom", "left", "right"] as const) {
        root.style.setProperty("--tg-" + edge, ((app.safeAreaInset?.[edge] ?? 0) + (app.contentSafeAreaInset?.[edge] ?? 0)) + "px");
      }
      if (app.viewportStableHeight > 0) root.style.setProperty("--app-height", app.viewportStableHeight + "px");
    };
    const viewportEvents = ["viewportChanged", "safeAreaChanged", "contentSafeAreaChanged"];
    setTheme();
    setViewport();
    app.expand();
    app.ready();
    app.onEvent("themeChanged", setTheme);
    viewportEvents.forEach(event => app.onEvent(event, setViewport));
    return () => {
      app.offEvent("themeChanged", setTheme);
      viewportEvents.forEach(event => app.offEvent(event, setViewport));
    };
  }, [app]);

  useEffect(() => {
    if (!app?.isVersionAtLeast("6.1")) return;
    const back = () => {
      if (window.dispatchEvent(new Event("olea:back", { cancelable: true }))) router.push(parentPath(pathname));
    };
    if (rootPages.has(pathname)) app.BackButton.hide();
    else app.BackButton.show();
    app.BackButton.onClick(back);
    return () => app.BackButton.offClick(back);
  }, [app, pathname, router]);

  const connect = () => {
    const current = window.Telegram?.WebApp;
    if (current?.initData) setApp(current);
  };

  return <Context.Provider value={app}>
    {loadSdk && <Script id="telegram-sdk" src="https://telegram.org/js/telegram-web-app.js?62" strategy="afterInteractive" nonce={nonce} onReady={connect} />}
    {children}
  </Context.Provider>;
}

export const useTelegram = () => useContext(Context);

export function useCloseGuard(dirty: boolean, stored: boolean, onBack?: () => void) {
  const app = useTelegram();
  useEffect(() => {
    if (!dirty || stored) return;
    const close = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", close);
    return () => window.removeEventListener("beforeunload", close);
  }, [dirty, stored]);

  useEffect(() => {
    if (!dirty || !app?.isVersionAtLeast("6.2")) return;
    app.enableClosingConfirmation();
    return () => app.disableClosingConfirmation();
  }, [app, dirty]);

  useEffect(() => {
    if (!onBack) return;
    const back = (event: Event) => { event.preventDefault(); onBack(); };
    window.addEventListener("olea:back", back);
    return () => window.removeEventListener("olea:back", back);
  }, [onBack]);
}
