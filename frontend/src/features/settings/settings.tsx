"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { ArrowRight, Bell, BookOpen, CalendarDays, ChevronRight, CircleUserRound, Gem, Globe2, LockKeyhole, LogOut, Mail, Send, Settings as Cog, ShieldCheck, Trash2 } from "lucide-react";
import { ActionLink, Badge, Button, Card, Dialog, ErrorState, Notice, PageHeading, Skeleton, Switch } from "@/components/ui";
import { api, ApiError, publicApi } from "@/lib/api";
import { localZone } from "@/lib/dates";
import { eraseGuest, updateGuest, useGuest } from "@/lib/guest";
import { memberKey } from "@/lib/journal";
import { clearReflectionDrafts, useHasReflectionDrafts } from "@/lib/reflection-drafts";
import { useSession } from "@/lib/session";
import { useTelegram } from "@/lib/telegram";
import type { NotificationSettings, Profile as ProfileData } from "@/lib/types";
import { useLocale } from "@/lib/i18n/provider";

function Row({ icon, title, description, href }: { icon: ReactNode; title: string; description?: string; href?: string }) {
  const content = <>
    <span className="row-icon">{icon}</span>
    <span className="history-text"><strong>{title}</strong>{description && <p>{description}</p>}</span>
    {href && <ChevronRight size={17} aria-hidden />}
  </>;
  return href ? <Link className="history-row" href={href}>{content}</Link> : <div className="history-row">{content}</div>;
}

function RequireAccount({ children }: { children: ReactNode }) {
  const { t } = useLocale();
  const { profile, pending } = useSession();
  if (pending) return <Card><Skeleton /></Card>;
  if (profile) return children;
  return <Card className="metric-card"><p className="form-help">{t("Sign in to manage settings for your Olea account.")}</p><ActionLink href="/auth">{t("Sign in")}<ArrowRight size={16} /></ActionLink></Card>;
}

const profileSchema = z.object({
  name: z.string().trim().max(100, "Use no more than 100 characters."),
  timezone: z.string().trim().refine(zone => {
    try { new Intl.DateTimeFormat(undefined, { timeZone: zone }); return zone.length <= 64; }
    catch { return false; }
  }, "Enter a valid time zone, such as Europe/Moscow."),
});

function ProfileForm({ profile }: { profile: ProfileData | null }) {
  const { t, errorText, validationText } = useLocale();
  const local = useGuest();
  const session = useSession();
  const { register, handleSubmit, setValue, reset, formState } = useForm<z.infer<typeof profileSchema>>({
    resolver: zodResolver(profileSchema),
    defaultValues: { name: profile?.display_name || (!profile ? local.name : ""), timezone: profile?.timezone ?? localZone() },
  });
  const save = useMutation({
    mutationFn: async ({ name, timezone }: z.infer<typeof profileSchema>) => {
      if (!profile) { updateGuest(guest => ({ ...guest, name })); return; }
      await api("users/me", { method: "PATCH", body: { display_name: name || null, timezone } });
      await session.signedIn();
    },
    onSuccess: (_, values) => reset(values),
  });
  return <Card className="metric-card">
    <form className="form-stack" onSubmit={handleSubmit(values => save.mutate(values))}>
      <label className="field"><span>{t("Display name")}</span><input {...register("name")} autoComplete="given-name" maxLength={100} />
        {formState.errors.name && <small className="field-error">{validationText(formState.errors.name.message)}</small>}</label>
      {profile && <>
        <label className="field"><span>{t("Time zone")}</span><input {...register("timezone")} spellCheck={false} maxLength={64} />
          <small>{t("Sets when your daily question and journal day change.")}</small>
          {formState.errors.timezone && <small className="field-error">{validationText(formState.errors.timezone.message)}</small>}</label>
        <Button className="timezone-button" variant="secondary" onClick={() => setValue("timezone", localZone(), { shouldDirty: true, shouldValidate: true })}><Globe2 size={16} />{t("Use device time zone")}</Button>
      </>}
      {save.error && <Notice error>{errorText(save.error)}</Notice>}
      {save.isSuccess && !formState.isDirty && <Notice>{t("Profile saved.")}</Notice>}
      <div className="form-actions"><Button type="submit" busy={save.isPending} disabled={!formState.isDirty}>{t("Save profile")}</Button></div>
    </form>
  </Card>;
}

export function Profile() {
  const { t } = useLocale();
  const { profile, pending } = useSession();
  const guest = useGuest();
  const name = profile ? profile.display_name : guest.name;
  return <div className="reading">
    <PageHeading title={t("Your profile")} intro={t("Make your space feel like yours.")} />
    <div className="content-stack">
      <Card className="profile-intro"><span className="avatar large">{name ? name.slice(0, 1).toUpperCase() : <CircleUserRound size={27} strokeWidth={1.5} />}</span>
        <div><h2>{name || (profile ? t("Your Olea account") : t("Your journal"))}</h2><p>{profile?.email || t("Local journal · On this device")}</p></div>
        {!profile && !pending && <ActionLink variant="secondary" href="/auth">{t("Sign in")}</ActionLink>}
      </Card>
      {pending ? <Skeleton /> : <ProfileForm key={profile?.id ?? "local"} profile={profile} />}
      <Card className="history-card">
        <Row icon={<Cog size={19} />} title={t("Settings")} description={t("Reminders, Telegram, and your account")} href="/settings" />
        <Row icon={<Gem size={19} />} title={t("Your plan")} description={t("See what’s included in Olea")} href="/premium" />
      </Card>
    </div>
  </div>;
}

const settingsPath = "/settings";

function CurrentPasswordField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { t } = useLocale();
  return <label className="field">
    <span>{t("Current password")}</span>
    <input type="password" value={value} onChange={event => onChange(event.target.value)} autoComplete="current-password" maxLength={128} />
  </label>;
}

export function Settings() {
  const { t } = useLocale();
  return <div className="reading">
    <PageHeading title={t("Settings")} intro={t("Choose how Olea fits into your day.")} back={{ href: "/profile", label: t("Profile") }} />
    <Card className="history-card">
      <Row icon={<Bell size={19} />} title={t("Notifications")} description={t("Daily reflection reminders")} href="/settings/notifications" />
      <Row icon={<Mail size={19} />} title={t("Email")} description={t("Your email address and password recovery")} href="/settings/email" />
      <Row icon={<Send size={19} />} title="Telegram" description={t("Manage sign-in from the Mini App")} href="/settings/telegram" />
      <Row icon={<ShieldCheck size={19} />} title={t("Account")} description={t("Sign out or manage your journal data")} href="/settings/account" />
    </Card>
  </div>;
}

function NotificationForm() {
  const { t, errorText } = useLocale();
  const { profile } = useSession();
  const client = useQueryClient();
  const key = memberKey(profile?.id, "notifications");
  const [time, setTime] = useState<string>();
  const settings = useQuery({ queryKey: key, queryFn: () => api<NotificationSettings>("users/me/notification-settings") });
  const save = useMutation({
    mutationFn: (body: { enabled?: boolean; reminder_time?: string | null }) => api<NotificationSettings>("users/me/notification-settings", { method: "PATCH", body }),
    onSuccess: data => { client.setQueryData(key, data); setTime(undefined); },
  });
  if (settings.isPending) return <Card><Skeleton /></Card>;
  if (settings.error) return <ErrorState error={settings.error} retry={() => void settings.refetch()} />;
  const preferences = settings.data;
  return <Card className="metric-card">
    <div className="switch-row"><div><h2>{t("Daily reminder")}</h2><p>{t("Get an email when it’s time to reflect.")}</p></div>
      <Switch label={t("Daily reminder")} checked={preferences.enabled} disabled={save.isPending} onChange={enabled => save.mutate({ enabled })} /></div>
    {preferences.enabled && <form className="form-stack" onSubmit={event => {
      event.preventDefault();
      if (time) save.mutate({ reminder_time: time });
    }}>
      <label className="field"><span>{t("Reminder time")}</span><input type="time" required value={time ?? preferences.reminder_time} onChange={event => setTime(event.target.value)} />
        <small>{profile?.timezone ? t("Time zone: {timeZone}.", { timeZone: profile.timezone }) : t("Times use your account time zone.")}</small></label>
      <div className="form-actions"><Button type="submit" busy={save.isPending} disabled={!time || time === preferences.reminder_time}>{t("Save time")}</Button>
        {!preferences.uses_default_time && <Button variant="secondary" disabled={save.isPending} onClick={() => save.mutate({ reminder_time: null })}>{t("Use default time")}</Button>}</div>
    </form>}
    {save.error && <Notice error>{errorText(save.error)}</Notice>}
    {save.isSuccess && <Notice>{t("Reminder preferences saved.")}</Notice>}
  </Card>;
}

export function Notifications() {
  const { t } = useLocale();
  return <div className="reading"><PageHeading title={t("Notifications")} intro={t("Set a time for a gentle daily reminder.")} back={{ href: settingsPath, label: t("Settings") }} />
    <RequireAccount><NotificationForm /></RequireAccount></div>;
}

export function EmailSettings() {
  const { t, errorText } = useLocale();
  const { profile } = useSession();
  const reset = useMutation({ mutationFn: () => publicApi("auth/password-reset/request", { method: "POST", body: { email: profile?.email } }) });
  return <div className="reading"><PageHeading title={t("Email settings")} back={{ href: settingsPath, label: t("Settings") }} />
    <RequireAccount><div className="content-stack">
      <Card className="history-card"><Row icon={<Mail size={19} />} title={t("Account email")} description={profile?.email} />
        <Row icon={<Bell size={19} />} title={t("Email reminders")} description={t("Manage when you receive reflection reminders")} href="/settings/notifications" /></Card>
      <Card className="metric-card"><h2>{t("Change your password")}</h2><p className="form-help">{t("Send a password reset link to your account email.")}</p>
        <Button variant="secondary" busy={reset.isPending} onClick={() => reset.mutate()}>{t("Send password reset link")}</Button>
        {reset.error && <Notice error>{errorText(reset.error)}</Notice>}
        {reset.isSuccess && <Notice>{t("Check your inbox for the reset link.")}</Notice>}
      </Card>
    </div></RequireAccount>
  </div>;
}

function TelegramForm() {
  const { t, errorText } = useLocale();
  const { profile } = useSession();
  const telegram = useTelegram();
  const client = useQueryClient();
  const key = memberKey(profile?.id, "telegram");
  const query = useQuery({ queryKey: key, queryFn: () => api<{ linked: boolean; available: boolean }>("auth/telegram/link") });
  const [confirm, setConfirm] = useState<"connect" | "disconnect" | null>(null);
  const [password, setPassword] = useState("");
  const link = useMutation({
    mutationFn: (action: "connect" | "disconnect") => api<{ linked: boolean; available: boolean }>("auth/telegram/link", {
      method: action === "connect" ? "POST" : "DELETE",
      body: action === "connect" ? { init_data: telegram?.initData, password } : { password },
    }),
    onSettled: () => setPassword(""),
    onSuccess: data => { client.setQueryData(key, data); setConfirm(null); },
  });
  const open = (action: "connect" | "disconnect") => { link.reset(); setPassword(""); setConfirm(action); };
  const close = () => { if (!link.isPending) { setPassword(""); setConfirm(null); } };
  if (query.isPending) return <Card><Skeleton /></Card>;
  if (query.error) return <ErrorState error={query.error} retry={() => void query.refetch()} />;
  return <Card className="metric-card">
    <div className="section-title compact"><h2>{t("Telegram sign-in")}</h2><Badge>{query.data.linked ? t("Connected") : t("Disconnected")}</Badge></div>
    <p className="form-help">{query.data.linked ? t("This Olea account can sign in from Telegram.") :
      !query.data.available ? t("Telegram sign-in is currently unavailable on this server.") :
        telegram ? t("Connect the Telegram account you’re using now for future sign-ins.") : t("Open Olea inside Telegram to connect your account.")}</p>
    {query.data.linked ? <Button variant="secondary" onClick={() => open("disconnect")}>{t("Disconnect Telegram")}</Button> :
      telegram && query.data.available && <Button onClick={() => open("connect")}><Send size={16} />{t("Connect Telegram")}</Button>}
    <Dialog open={!!confirm} close={close} title={confirm === "connect" ? t("Connect Telegram") : t("Disconnect Telegram?")} sheet>
      {confirm === "disconnect" && <p>{t("You’ll use your email and password to sign in until you connect Telegram again.")}</p>}
      <form className="form-stack" onSubmit={event => { event.preventDefault(); if (confirm && password) link.mutate(confirm); }}>
        <CurrentPasswordField value={password} onChange={setPassword} />
        {link.error && <Notice error>{errorText(link.error)}</Notice>}
        <div className="form-actions">
          <Button variant="secondary" onClick={close} disabled={link.isPending}>{t("Cancel")}</Button>
          <Button type="submit" variant={confirm === "disconnect" ? "danger" : undefined} disabled={!password} busy={link.isPending}>
            {confirm === "disconnect" ? t("Disconnect") : t("Connect Telegram")}
          </Button>
        </div>
      </form>
    </Dialog>
  </Card>;
}

export function TelegramSettings() {
  const { t } = useLocale();
  const telegram = useTelegram();
  return <div className="reading"><PageHeading title={t("Telegram settings")} back={{ href: settingsPath, label: t("Settings") }} />
    <div className="content-stack"><RequireAccount><TelegramForm /></RequireAccount>
      {telegram && <Card className="metric-card"><h2>{t("Mini App")}</h2><p className="form-help">{t("Olea follows your Telegram appearance settings.")}</p>
        <Button variant="secondary" onClick={() => telegram.close()}>{t("Close Mini App")}</Button></Card>}
    </div>
  </div>;
}

export function AccountSettings() {
  const { t, errorText } = useLocale();
  const session = useSession();
  const guest = useGuest();
  const hasGuestDraft = useHasReflectionDrafts("guest");
  const router = useRouter();
  const [confirm, setConfirm] = useState<"account" | "local" | null>(null);
  const [phrase, setPhrase] = useState("");
  const [password, setPassword] = useState("");
  const logout = useMutation({
    mutationFn: () => publicApi("auth/logout", { method: "POST" }),
    onSuccess: () => { session.signedOut(); router.replace("/"); },
  });
  const destroy = useMutation({
    mutationFn: async (mode: "account" | "local") => {
      if (mode === "local") {
        eraseGuest();
        clearReflectionDrafts("guest");
        return;
      }
      await api("users/me", { method: "DELETE", body: { password } });
    },
    onSuccess: (_, mode) => {
      setConfirm(null);
      if (mode === "account") { session.signedOut(); router.replace("/"); }
    },
    onSettled: () => setPassword(""),
  });
  const open = (mode: "account" | "local") => { destroy.reset(); setPhrase(""); setPassword(""); setConfirm(mode); };
  const close = () => { if (!destroy.isPending) { setPassword(""); setConfirm(null); } };
  return <div className="reading"><PageHeading title={t("Account settings")} back={{ href: settingsPath, label: t("Settings") }} />
    <div className="content-stack">
      {session.pending ? <Card><Skeleton /></Card> : session.profile ? <Card className="metric-card">
        <div className="section-heading"><span className="section-icon"><ShieldCheck size={19} /></span><h2>{t("Your account")}</h2></div>
        <p className="form-help">{session.profile.email}</p>
        <div className="form-actions"><Button variant="secondary" busy={logout.isPending} onClick={() => logout.mutate()}><LogOut size={16} />{t("Sign out")}</Button>
          <Button variant="secondary" className="subtle-danger" onClick={() => open("account")}><Trash2 size={16} />{t("Delete account")}</Button></div>
        {logout.error && <Notice error>{logout.error instanceof ApiError && logout.error.status === 401 ? t("Your session has ended. Refresh to return to your local journal.") : errorText(logout.error)}</Notice>}
      </Card> : <RequireAccount>{null}</RequireAccount>}
      <Card className="metric-card"><div className="section-heading"><span className="section-icon"><LockKeyhole size={19} /></span><h2>{t("Journal on this device")}</h2></div>
        <p className="form-help">{t("This journal lives in this browser’s storage. Clearing browser data removes it from this device.")}</p>
        {(guest.entries.length > 0 || guest.mood.length > 0 || guest.name || hasGuestDraft) && <Button variant="secondary" className="subtle-danger" onClick={() => open("local")}>{t("Clear local journal")}</Button>}
      </Card>
    </div>
    <Dialog open={!!confirm} close={close} title={confirm === "account" ? t("Delete your Olea account?") : t("Clear your local journal?")} sheet>
      <p>{confirm === "account" ? t("Your account and its reflections and check-ins will be permanently deleted.") : t("Local reflections, saved check-ins, and drafts from this tab will be permanently deleted.")}</p>
      <label className="field"><span>{t("Type DELETE to confirm")}</span><input value={phrase} onChange={event => setPhrase(event.target.value)} autoComplete="off" /></label>
      {confirm === "account" && <CurrentPasswordField value={password} onChange={setPassword} />}
      {destroy.error && <Notice error>{errorText(destroy.error)}</Notice>}
      <div className="form-actions"><Button variant="secondary" disabled={destroy.isPending} onClick={close}>{t("Cancel")}</Button>
        <Button variant="danger" busy={destroy.isPending} disabled={phrase !== "DELETE" || !confirm || (confirm === "account" && !password)} onClick={() => { if (confirm) destroy.mutate(confirm); }}>{t("Delete permanently")}</Button></div>
    </Dialog>
  </div>;
}

export function Premium() {
  const { t } = useLocale();
  return <div className="reading">
    <PageHeading title={t("Your plan")} back={{ href: "/profile", label: t("Profile") }} />
    <Card className="plan-card"><div className="section-title"><h2>{t("Olea Essentials")}</h2><Badge>{t("Included")}</Badge></div><p className="form-help">{t("The tools for your daily reflection practice.")}</p>
      <div className="plan-list">
        <Row icon={<BookOpen size={19} />} title={t("Daily reflection")} description={t("A thoughtful question and a private journal")} />
        <Row icon={<CalendarDays size={19} />} title={t("Mood and progress")} description={t("Check-ins, history, and personal milestones")} />
      </div>
      <p className="plan-note">{t("Paid plans are currently unavailable.")}</p>
    </Card>
  </div>;
}
