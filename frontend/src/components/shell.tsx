"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion, useReducedMotion } from "framer-motion";
import { BookOpen, ChevronDown, CircleUserRound, House, LibraryBig, Leaf, LineChart, Smile, WifiOff } from "lucide-react";
import { useSyncExternalStore, type ReactNode } from "react";
import { useGuest } from "@/lib/guest";
import { useSession } from "@/lib/session";
import { ActionLink, ErrorState } from "./ui";
import { LanguageSelector, useLocale } from "@/lib/i18n/provider";

const navigation = [
  { href: "/", label: "Today", icon: House },
  { href: "/journal", label: "Journal", icon: BookOpen },
  { href: "/mood", label: "Mood", icon: Smile },
  { href: "/progress", label: "Progress", icon: LineChart },
  { href: "/library", label: "Library", icon: LibraryBig },
  { href: "/profile", label: "Profile", icon: CircleUserRound },
] as const;

function subscribeOnline(listener: () => void) {
  window.addEventListener("online", listener);
  window.addEventListener("offline", listener);
  return () => {
    window.removeEventListener("online", listener);
    window.removeEventListener("offline", listener);
  };
}

export function Wordmark() {
  const { t } = useLocale();
  return <Link href="/" className="brand" aria-label={t("Olea home")}><span className="brand-mark"><Leaf size={18} strokeWidth={1.5} /></span><span>olea<span>.</span></span></Link>;
}

function NavItems({ pathname }: { pathname: string }) {
  const { t } = useLocale();
  return navigation.map(({ href, label, icon: Icon }) => {
    const active = pathname === href || (href === "/" ? pathname.startsWith("/today") : pathname.startsWith(href + "/"))
      || (href === "/profile" && (pathname.startsWith("/settings") || pathname === "/premium"));
    return <Link key={href} href={href} className={`nav-item ${active ? "active" : ""}`} aria-current={active ? "page" : undefined}>
      <Icon size={19} strokeWidth={1.65} aria-hidden /><span>{t(label)}</span>
    </Link>;
  });
}

export function Shell({ children }: { children: ReactNode }) {
  const { t } = useLocale();
  const pathname = usePathname();
  const reduceMotion = useReducedMotion();
  const { profile, error, reload, expired, saveLocale } = useSession();
  const guest = useGuest();
  const online = useSyncExternalStore(subscribeOnline, () => navigator.onLine, () => true);
  const name = profile ? profile.display_name : guest.name;
  const fullPage = pathname.startsWith("/auth") || pathname === "/reset-password" || pathname === "/onboarding";
  const editing = pathname === "/today/answer" || pathname.endsWith("/edit");
  const readingLibrary = pathname === "/library" || pathname.startsWith("/library/");
  const profileLink = profile ? "/profile" : "/auth";
  return <div className={`app-frame ${fullPage ? "app-focus" : ""} ${editing ? "app-editing" : ""}`}>
    <a href="#content" className="skip-link">{t("Skip to content")}</a>
    {!fullPage && <>
      <header className="topbar">
        <div className="topbar-inner">
          <Wordmark />
          <nav className="desktop-nav" aria-label={t("Main navigation")}><NavItems pathname={pathname} /></nav>
          <div className="topbar-account">
            <LanguageSelector onSelect={saveLocale} />
            {!profile && <Link href="/auth" className="topbar-signin">{t("Sign in")}</Link>}
            <Link href={profileLink} className="header-profile" aria-label={profile ? t("Open profile") : t("Sign in to Olea")}>
              <span className="avatar">{name ? name.slice(0, 1).toLocaleUpperCase() : <CircleUserRound size={19} strokeWidth={1.5} />}</span>
              <ChevronDown size={13} aria-hidden />
            </Link>
          </div>
        </div>
      </header>
      <nav className="bottom-nav" aria-label={t("Main navigation")}><NavItems pathname={pathname} /></nav>
    </>}
    <main id="content" className="main" tabIndex={-1}>
      {!online && <div className="offline" role="status"><WifiOff size={16} aria-hidden />{" "}{t("You’re offline.")}{" "}{profile ? t("Reconnect to save changes to your account.") : t("This device’s journal is still available.")}</div>}
      {error && !fullPage && !readingLibrary ? <ErrorState error={error} retry={reload} /> : expired && !fullPage ? <div className="notice session-notice" role="status">
        {t("Your session expired.")}{" "} <ActionLink href="/auth" variant="secondary">{t("Sign in again")}</ActionLink>
      </div> : null}
      {(!error || fullPage || readingLibrary) && <motion.div className="scene" key={pathname} initial={reduceMotion ? false : { opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }}>
        {children}
      </motion.div>}
    </main>
  </div>;
}
