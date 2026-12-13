"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation } from "@tanstack/react-query";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm, type UseFormRegister } from "react-hook-form";
import { z } from "zod";
import { ArrowLeft, ArrowRight, Check, Leaf, Mail, Send } from "lucide-react";
import { ActionLink, Button, Card, Notice, PageHeading } from "@/components/ui";
import { Wordmark } from "@/components/shell";
import { ApiError, publicApi } from "@/lib/api";
import { localZone } from "@/lib/dates";
import { useSession } from "@/lib/session";
import { useTelegram } from "@/lib/telegram";
import { LanguageSelector, useLocale } from "@/lib/i18n/provider";

const email = z.email("Enter a valid email address.").max(254, "Use no more than 254 characters.");
const newPassword = z.string().min(8, "Use at least eight characters.").max(128, "Use no more than 128 characters.")
  .regex(/^[!-~]+$/, "Use letters, numbers, or symbols without spaces.");
const fields = { email, password: z.string().min(1, "Enter your password.").max(128, "Use no more than 128 characters."), name: z.string().trim().max(100, "Use no more than 100 characters.") };
const signInSchema = z.object(fields);
type Credentials = z.infer<typeof signInSchema>;

function AuthLayout({ children }: { children: ReactNode }) {
  const { t } = useLocale();
  const { saveLocale } = useSession();
  return <div className="auth-layout">
    <div className="auth-panel">
      <div className="auth-brand"><Wordmark /><LanguageSelector onSelect={saveLocale} /></div>
      <Link href="/" className="back-link"><ArrowLeft size={16} aria-hidden />{" "}{t("Back to Today")}</Link>
      {children}
    </div>
    <div className="auth-image" aria-hidden><Leaf size={25} strokeWidth={1.4} /><p>{t("A little space")}<br />{t("for yourself.")}</p></div>
  </div>;
}

function CredentialFields({ register, errors, signup }: {
  register: UseFormRegister<Credentials>; errors: Partial<Record<keyof Credentials, { message?: string }>>; signup: boolean;
}) {
  const { t, validationText } = useLocale();
  return <>
    {signup && <label className="field"><span>{t("Name")}{" "} <small>{t("(optional)")}</small></span><input {...register("name")} maxLength={100} autoComplete="given-name" />
      {errors.name && <small className="field-error">{validationText(errors.name.message)}</small>}</label>}
    <label className="field"><span>{t("Email address")}</span><input type="email" {...register("email")} maxLength={254} autoComplete="email" required />
      {errors.email && <small className="field-error">{validationText(errors.email.message)}</small>}</label>
    <label className="field"><span>{t("Password")}</span><input type="password" {...register("password")} maxLength={128} autoComplete={signup ? "new-password" : "current-password"} required />
      {errors.password && <small className="field-error">{validationText(errors.password.message)}</small>}</label>
  </>;
}

export function AuthPage({ signup = false }: { signup?: boolean }) {
  const { t, locale, errorText } = useLocale();
  const router = useRouter();
  const { profile, signedIn } = useSession();
  const telegram = useTelegram();
  const [created, setCreated] = useState(false);
  const { register, handleSubmit, formState: { errors } } = useForm<Credentials>({
    resolver: zodResolver(signup ? z.object({ ...fields, password: newPassword }) : signInSchema),
    defaultValues: { email: "", password: "", name: "" },
  });
  const signIn = useMutation({
    mutationFn: async ({ email, password, name }: Credentials) => {
      if (signup && !created) {
        await publicApi("auth/register", { method: "POST", body: { email, password, display_name: name || null, timezone: localZone(), locale } });
        setCreated(true);
      }
      await publicApi("auth/login", { method: "POST", body: { email, password } });
      await signedIn();
    },
    onSuccess: () => router.replace(signup ? "/onboarding" : telegram ? "/settings/telegram" : "/"),
  });
  const telegramSignIn = useMutation({
    mutationFn: async () => {
      if (!telegram) return;
      await publicApi("auth/telegram/login", { method: "POST", body: { init_data: telegram.initData } });
      await signedIn();
    },
    onSuccess: () => router.replace("/"),
  });
  const telegramError = telegramSignIn.error;
  return <AuthLayout>
    <PageHeading title={profile ? t("You’re signed in") : signup ? t("Create your account") : t("Welcome back")}
      intro={profile ? undefined : signup ? t("Keep future reflections and check-ins together in your Olea account.") : t("Open the journal saved to your Olea account.")} />
    {profile ? <ActionLink href="/">{t("Return to Today")}<ArrowRight size={16} /></ActionLink> : <>
      {telegram && !signup && <Button variant="secondary" className="telegram-auth" busy={telegramSignIn.isPending} disabled={signIn.isPending} onClick={() => telegramSignIn.mutate()}><Send size={17} aria-hidden />{t("Continue with Telegram")}</Button>}
      {telegramError && <Notice error>{telegramError instanceof ApiError && telegramError.status === 404 ? t("Sign in with email first to connect this Telegram account.") : errorText(telegramError)}</Notice>}
      <form className="form-stack" noValidate onSubmit={handleSubmit(values => signIn.mutate(values))}>
        <CredentialFields register={register} errors={errors} signup={signup} />
        {!signup && <Link className="inline-link forgot" href="/auth/forgot">{t("Forgot password?")}</Link>}
        {signIn.error && <Notice error>{errorText(signIn.error)}</Notice>}
        <Button type="submit" busy={signIn.isPending} disabled={telegramSignIn.isPending}>{signup ? (created ? t("Sign in") : t("Create account")) : t("Sign in with email")}<ArrowRight size={16} /></Button>
      </form>
      <p className="auth-switch">{signup ? t("Already have an account?") : t("New to Olea?")} <Link className="inline-link" href={signup ? "/auth" : "/auth/register"}>{signup ? t("Sign in") : t("Create an account")}</Link></p>
      <p className="form-help">{t("Reflections written on this device before signing in stay in its local journal.")}</p>
    </>}
  </AuthLayout>;
}

export function PasswordPage({ token }: { token?: string }) {
  const { t, errorText, validationText } = useLocale();
  const [sent, setSent] = useState(false);
  const resetting = token !== undefined;
  const schema = resetting ? z.object({ value: newPassword }) : z.object({ value: email });
  const { register, handleSubmit, formState: { errors } } = useForm<{ value: string }>({ resolver: zodResolver(schema), defaultValues: { value: "" } });
  const submit = useMutation({
    mutationFn: ({ value }: { value: string }) => resetting
      ? publicApi("auth/password-reset/confirm", { method: "POST", body: { token, new_password: value } })
      : publicApi("auth/password-reset/request", { method: "POST", body: { email: value } }),
    onSuccess: () => setSent(true),
  });
  return <AuthLayout>
    <PageHeading title={sent ? (resetting ? t("Password updated") : t("Check your inbox")) : resetting ? t("Choose a new password") : t("Reset your password")}
      intro={sent ? (resetting ? t("You can now sign in with your new password.") : t("If an account exists for that address, we’ll send a reset link.")) :
        resetting ? t("Choose a password you haven’t used for Olea before.") : t("Enter the email address associated with your account.")} />
    {sent ? <ActionLink href="/auth">{resetting ? <Check size={16} /> : <Mail size={16} />} {" "}{t("Back to sign in")}</ActionLink> :
      resetting && !token ? <Notice error>{t("This password reset link is incomplete. Request a fresh link from the sign-in page.")}</Notice> :
        <form className="form-stack" noValidate onSubmit={handleSubmit(values => submit.mutate(values))}>
          <label className="field"><span>{resetting ? t("New password") : t("Email address")}</span><input type={resetting ? "password" : "email"}
            maxLength={resetting ? 128 : 254} autoComplete={resetting ? "new-password" : "email"} required {...register("value")} />
            {errors.value && <small className="field-error">{validationText(errors.value.message)}</small>}</label>
          {submit.error && <Notice error>{errorText(submit.error)}</Notice>}
          <Button type="submit" busy={submit.isPending}>{resetting ? t("Set new password") : t("Send reset link")}<ArrowRight size={16} /></Button>
        </form>}
  </AuthLayout>;
}

export function Onboarding() {
  const { t } = useLocale();
  const { profile } = useSession();
  const telegram = useTelegram();
  return <AuthLayout>
    <PageHeading title={profile?.display_name ? t("Welcome, {name}.", { name: profile.display_name }) : t("Welcome to Olea.")} intro={t("A few minutes with one question can help you notice what mattered today.")} />
    <Card className="onboarding-card">
      <span className="empty-icon"><Leaf size={23} aria-hidden /></span>
      <div><h2>{t("Make it yours")}</h2><p>{t("Write a few honest lines. Check in with how you feel. Come back when you’re ready.")}</p></div>
    </Card>
    <div className="form-actions">
      <ActionLink href="/today">{t("See today’s question")}<ArrowRight size={16} /></ActionLink>
      {profile && <ActionLink variant="secondary" href={telegram ? "/settings/telegram" : "/settings/notifications"}>{telegram ? t("Connect Telegram") : t("Set a reminder")}</ActionLink>}
    </div>
  </AuthLayout>;
}
