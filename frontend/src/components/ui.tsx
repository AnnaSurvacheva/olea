"use client";

import Link from "next/link";
import { ArrowLeft, ArrowRight, Check, CircleAlert, LoaderCircle, X } from "lucide-react";
import { useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { useLocale } from "@/lib/i18n/provider";

export function Button({ children, variant = "primary", busy, className = "", disabled, ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" | "light"; busy?: boolean }) {
  return <button type="button" {...props} className={`button button-${variant} ${className}`} disabled={disabled || busy} aria-busy={busy || undefined}>
    {busy && <LoaderCircle size={16} className="spinner" aria-hidden />}
    {children}
  </button>;
}

export function ActionLink({ href, children, variant = "primary", className = "" }: {
  href: string; children: ReactNode; variant?: "primary" | "secondary" | "light"; className?: string;
}) {
  return <Link href={href} className={`button button-${variant} ${className}`}>{children}</Link>;
}

export function TextLink({ href, children }: { href: string; children: ReactNode }) {
  return <Link href={href} className="text-link">{children}<ArrowRight size={15} aria-hidden /></Link>;
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`card ${className}`}>{children}</div>;
}

export function Badge({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <span className={`badge ${className}`}>{children}</span>;
}

export function PageHeading({ title, intro, back }: { title: string; intro?: string; back?: { href: string; label: string } }) {
  return <header className="page-heading">
    {back && <Link href={back.href} className="back-link"><ArrowLeft size={16} aria-hidden />{back.label}</Link>}
    <h1>{title}</h1>
    {intro && <p>{intro}</p>}
  </header>;
}

export function Empty({ icon, title, description, action }: { icon: ReactNode; title: string; description: string; action?: ReactNode }) {
  return <div className="empty">
    <span className="empty-icon" aria-hidden>{icon}</span>
    <div><h3>{title}</h3><p>{description}</p></div>
    {action}
  </div>;
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  const { t } = useLocale();
  return <div className="skeleton-group" role="status" aria-label={t("Loading")}>
    {Array.from({ length: lines }, (_, i) => <span key={i} className="skeleton" style={{ width: (i === lines - 1 ? 58 : 100) + "%" }} />)}
  </div>;
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  const { t, errorText } = useLocale();
  return <div className="error-state" role="alert">
    <CircleAlert size={19} aria-hidden />
    <div><strong>{t("Something needs a moment")}</strong><p>{errorText(error)}</p>
      {retry && <Button variant="secondary" onClick={retry}>{t("Try again")}</Button>}
    </div>
  </div>;
}

export function Notice({ children, error = false }: { children: ReactNode; error?: boolean }) {
  const Icon = error ? CircleAlert : Check;
  return <div className={`notice ${error ? "notice-error" : ""}`} role={error ? "alert" : "status"}><Icon size={16} aria-hidden />{children}</div>;
}

export function Dialog({ open, close, title, children, sheet = false }: {
  open: boolean; close: () => void; title: string; children: ReactNode; sheet?: boolean;
}) {
  const { t } = useLocale();
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const back = (event: Event) => { event.preventDefault(); close(); };
    window.addEventListener("olea:back", back);
    return () => window.removeEventListener("olea:back", back);
  }, [open, close]);
  return <dialog ref={dialog} className={`dialog ${sheet ? "dialog-sheet" : ""}`} aria-labelledby={id}
    onCancel={event => { event.preventDefault(); close(); }}
    onClick={event => { if (event.target === event.currentTarget) close(); }}>
    <div className="dialog-inner">
      <header><h2 id={id}>{title}</h2><button type="button" className="icon-button" aria-label={t("Close dialog")} onClick={close}><X size={20} /></button></header>
      {children}
    </div>
  </dialog>;
}

export function Switch({ label, checked, onChange, disabled }: { label: string; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean }) {
  return <button type="button" className="switch" aria-label={label} role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}>
    <span />
  </button>;
}

export function SegmentedControl<T extends string | number>({ label, value, options, onChange }: {
  label: string;
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  return <div className="segmented" role="group" aria-label={label}>
    {options.map(option => <button key={option.value} type="button" aria-pressed={option.value === value}
      onClick={() => onChange(option.value)}>{option.label}</button>)}
  </div>;
}

export function DateField({ label, value, onChange, max, min }: { label: string; value: string; onChange: (value: string) => void; max?: string; min?: string }) {
  return <label className="field"><span>{label}</span><input type="date" value={value} max={max} min={min} onChange={event => onChange(event.target.value)} /></label>;
}
