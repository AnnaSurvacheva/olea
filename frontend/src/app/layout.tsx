import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/newsreader";
import "@fontsource-variable/newsreader/wght-italic.css";
import { Providers } from "@/lib/session";
import { Shell } from "@/components/shell";
import { translator } from "@/lib/i18n";
import { LocaleProvider } from "@/lib/i18n/provider";
import { requestLocale } from "@/lib/i18n/server";
import { telegramOrigin } from "@/lib/server/origins";
import "./globals.css";

export async function generateMetadata(): Promise<Metadata> {
  const t = translator(await requestLocale());
  return {
    title: { default: t("Olea — A journal for self-reflection"), template: "%s · Olea" },
    description: t("One thoughtful question a day. A private space to reflect, check in, and get to know yourself."),
  };
}

export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#f4f5ed" };

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const locale = await requestLocale();
  const request = await headers();
  const origin = telegramOrigin(request.get("host"));
  const nonce = request.get("x-olea-csp-nonce") ?? undefined;
  return <html lang={locale}><body><LocaleProvider initialLocale={locale}><Providers telegram={{ origin, nonce }}><Shell>{children}</Shell></Providers></LocaleProvider></body></html>;
}
