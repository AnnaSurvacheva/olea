import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { AuthPage, Onboarding, PasswordPage } from "@/features/auth/auth";
import { Journal } from "@/features/journal/history";
import { EntryDetail, WriteReflection } from "@/features/journal/journal";
import { MoodPage } from "@/features/mood/mood";
import { Progress } from "@/features/progress/progress";
import { AccountSettings, EmailSettings, Notifications, Premium, Profile, Settings, TelegramSettings } from "@/features/settings/settings";
import { Today } from "@/features/today/today";

import { translator, type Message } from "@/lib/i18n";
import { requestLocale } from "@/lib/i18n/server";

const titles: Partial<Record<string, Message>> = {
  today: "Today’s question",
  "today/answer": "Write a reflection",
  journal: "Your journal",
  mood: "Mood history",
  progress: "Your progress",
  "progress/statistics": "Statistics",
  "progress/achievements": "Achievements",
  profile: "Your profile",
  settings: "Settings",
  "settings/notifications": "Notifications",
  "settings/email": "Email settings",
  "settings/telegram": "Telegram settings",
  "settings/account": "Account settings",
  premium: "Your plan",
  auth: "Sign in",
  "auth/register": "Create your account",
  "auth/forgot": "Reset your password",
  "auth/reset": "Choose a new password",
  "reset-password": "Choose a new password",
  onboarding: "Welcome to Olea.",
};

export async function generateMetadata({ params }: PageProps<"/[[...screen]]">): Promise<Metadata> {
  const [{ screen = [] }, locale] = await Promise.all([params, requestLocale()]);
  const route = screen.join("/");
  const message = titles[route] ?? (/^journal\/[1-9][0-9]*(?:\/edit)?$/.test(route)
    ? route.endsWith("/edit") ? "Edit reflection" : "Your reflection" : undefined);
  return message ? { title: translator(locale)(message) } : {};
}

export default async function Page({ params, searchParams }: PageProps<"/[[...screen]]">) {
  const { screen = [] } = await params;
  switch (screen.join("/")) {
    case "": return <Today />;
    case "today": return <Today questionOnly />;
    case "today/answer": return <WriteReflection />;
    case "journal": return <Journal />;
    case "mood": return <MoodPage />;
    case "progress": return <Progress />;
    case "progress/statistics": return <Progress view="statistics" />;
    case "progress/achievements": return <Progress view="achievements" />;
    case "profile": return <Profile />;
    case "settings": return <Settings />;
    case "settings/notifications": return <Notifications />;
    case "settings/email": return <EmailSettings />;
    case "settings/telegram": return <TelegramSettings />;
    case "settings/account": return <AccountSettings />;
    case "premium": return <Premium />;
    case "auth": return <AuthPage />;
    case "auth/register": return <AuthPage signup />;
    case "auth/forgot": return <PasswordPage />;
    case "auth/reset":
    case "reset-password": {
      const { token } = await searchParams;
      return <PasswordPage token={typeof token === "string" ? token : ""} />;
    }
    case "onboarding": return <Onboarding />;
    default: {
      const [group, id, action] = screen;
      if (group === "journal" && /^[1-9][0-9]{0,15}$/.test(id ?? "") &&
          Number.isSafeInteger(Number(id)) && (screen.length === 2 || (screen.length === 3 && action === "edit"))) {
        return <EntryDetail id={Number(id)} edit={action === "edit"} />;
      }
      return notFound();
    }
  }
}
