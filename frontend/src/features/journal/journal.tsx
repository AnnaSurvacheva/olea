"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { ArrowRight, BookOpen, CheckCircle2, Feather, LockKeyhole, Trash2 } from "lucide-react";
import { ActionLink, Badge, Button, Card, Dialog, Empty, ErrorState, Notice, PageHeading, Skeleton } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { dayOf } from "@/lib/dates";
import { guestPrompt, updateGuest, useGuest, writeGuestEntry } from "@/lib/guest";
import { memberKey, useCalendar, useQuestion, useTodayEntry } from "@/lib/journal";
import { readReflectionDraft, reflectionDraftKey, writeReflectionDraft, type ReflectionDraft, type Submission } from "@/lib/reflection-drafts";
import { useSession } from "@/lib/session";
import { useCloseGuard, useTelegram } from "@/lib/telegram";
import type { Entry, Question } from "@/lib/types";
import { useLocale } from "@/lib/i18n/provider";

const fullDate = { weekday: "long", month: "long", day: "numeric", year: "numeric" } as const;

function useEntry(id: number) {
  const { locale } = useLocale();
  const { profile, pending } = useSession();
  const guest = useGuest();
  const query = useQuery({
    queryKey: [...memberKey(profile?.id, "entries"), "detail", id],
    enabled: !!profile,
    queryFn: ({ signal }) => api<Entry>("entries/" + id, { signal }),
  });
  const local = guest.entries.find(entry => entry.id === id);
  return { entry: profile ? query.data : local && { ...local, prompt: guestPrompt(local.question_id, locale) }, pending: pending || (!!profile && query.isPending), error: query.error, retry: query.refetch };
}

export function EntryDetail({ id, edit = false }: { id: number; edit?: boolean }) {
  const { t, errorText, date: formatDay } = useLocale();
  const { profile } = useSession();
  const { zone } = useCalendar();
  const router = useRouter();
  const client = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const record = useEntry(id);
  const remove = useMutation({
    mutationFn: async () => {
      if (profile) return api("entries/" + id, { method: "DELETE" });
      updateGuest(guest => ({ ...guest, entries: guest.entries.filter(entry => entry.id !== id) }));
    },
    onSuccess: () => {
      const owner = profile?.id ?? "guest";
      writeReflectionDraft(reflectionDraftKey(owner, "entry", id));
      if (record.entry) {
        writeReflectionDraft(reflectionDraftKey(owner, "question", record.entry.question_id));
      }
      void client.invalidateQueries({ queryKey: memberKey(profile?.id, "entries") });
      router.replace("/journal");
    },
  });
  if (record.pending) return <div className="reading"><Skeleton /></div>;
  if (!record.entry) return <div className="reading">
    <PageHeading title={t("Reflection")} back={{ href: "/journal", label: t("Your journal") }} />
    {record.error && !(record.error instanceof ApiError && record.error.status === 404) ? <ErrorState error={record.error} retry={() => void record.retry()} /> :
      <Card><Empty icon={<BookOpen size={20} />} title={t("Reflection unavailable")} description={t("You can browse your other reflections in your journal.")} action={<ActionLink href="/journal">{t("Back to journal")}</ActionLink>} /></Card>}
  </div>;
  const entry = record.entry;
  if (edit) {
    const draftKey = reflectionDraftKey(profile?.id ?? "guest", "entry", id);
    return <Editor key={draftKey} draftKey={draftKey} entry={entry} back={`/journal/${id}`} />;
  }

  return <div className="reading">
    <PageHeading title={t("Your reflection")} intro={formatDay(dayOf(entry.created_at, zone), fullDate)} back={{ href: "/journal", label: t("Your journal") }} />
    <Card className="entry-detail">
      {entry.prompt && <h2>{entry.prompt}</h2>}
      <div className="entry-body">{entry.text}</div>
      <div className="form-actions">
        <ActionLink href={`/journal/${id}/edit`} variant="secondary">{t("Edit reflection")}</ActionLink>
        <Button variant="secondary" className="subtle-danger" onClick={() => setConfirm(true)}><Trash2 size={16} aria-hidden />{" "}{t("Delete")}</Button>
      </div>
    </Card>
    <Dialog open={confirm} close={() => { if (!remove.isPending) setConfirm(false); }} title={t("Delete this reflection?")} sheet>
      <p>{t("This reflection will be permanently removed from your journal.")}</p>
      {remove.error && <Notice error>{errorText(remove.error)}</Notice>}
      <div className="form-actions"><Button variant="secondary" disabled={remove.isPending} onClick={() => setConfirm(false)}>{t("Keep reflection")}</Button><Button variant="danger" busy={remove.isPending} onClick={() => remove.mutate()}>{t("Delete reflection")}</Button></div>
    </Dialog>
  </div>;
}

const maxReflectionLength = 10_000;
const characterCount = (value: string) => Array.from(value).length;
const reflection = z.object({
  text: z.string()
    .refine(text => text.trim() && !text.includes("\0"), "Write a few words before saving.")
    .refine(text => characterCount(text) <= maxReflectionLength, "Use 10,000 characters or fewer."),
});
type ReflectionInput = z.infer<typeof reflection>;

export function WriteReflection() {
  const { t } = useLocale();
  const { profile } = useSession();
  const { day, zone } = useCalendar();
  const question = useQuestion(day);
  const today = useTodayEntry(day, zone, question.question?.id);
  const entry = today.entry;
  if (question.pending || today.pending) return <div className="reading"><Skeleton /></div>;
  if (question.error || today.error) return <div className="reading"><ErrorState error={question.error || today.error} retry={() => { if (question.error) void question.retry(); if (today.error) void today.retry(); }} /></div>;
  if (question.question?.for_day !== day) return <div className="reading">
    <PageHeading title={t("Write a reflection")} back={{ href: "/", label: t("Today") }} />
    <Card><Empty icon={<Feather size={21} />} title={t("No question scheduled today")} description={t("You can still read and edit your past reflections.")} action={<ActionLink href="/journal">{t("Open journal")}</ActionLink>} /></Card>
  </div>;
  const draftKey = reflectionDraftKey(profile?.id ?? "guest", "question", question.question.id);
  return <Editor key={draftKey} draftKey={draftKey} question={question.question} entry={entry} back="/today" />;
}

function Editor({ draftKey, entry, question, back }: { draftKey: string; entry?: Entry; question?: Question; back: string }) {
  const { t, errorText, validationText } = useLocale();
  const { profile } = useSession();
  const client = useQueryClient();
  const router = useRouter();
  const telegram = useTelegram();
  const [exit, setExit] = useState(false);
  const [done, setDone] = useState<Entry>();
  const [originalText] = useState(entry?.text ?? "");
  const [recovered] = useState(() => readReflectionDraft(draftKey));
  const [stored, setStored] = useState(recovered.stored);
  const [showRestored, setShowRestored] = useState(recovered.draft?.text !== undefined && recovered.draft.text !== originalText);
  const draft = useRef(recovered.draft);
  const { register, handleSubmit, control, formState } = useForm<ReflectionInput>({
    resolver: zodResolver(reflection), defaultValues: { text: recovered.draft?.text ?? originalText },
  });
  const text = useWatch({ control, name: "text" });
  const dirty = !done && text !== originalText;
  const count = characterCount(text);
  let draftStatus = t("Private reflection");
  if (dirty) {
    draftStatus = stored ? t("Draft saved in this tab") : t("Draft available while Olea stays open");
    if (showRestored && stored) draftStatus = t("Draft restored");
  }

  function store(next?: ReflectionDraft) {
    draft.current = next;
    setStored(writeReflectionDraft(draftKey, next));
  }

  useEffect(() => {
    if (recovered.draft?.text === originalText) {
      draft.current = undefined;
      writeReflectionDraft(draftKey);
    }
  }, [draftKey, recovered, originalText]);

  const save = useMutation({
    mutationFn: async ({ text }: ReflectionInput) => {
      if (!profile) return writeGuestEntry(text, question, entry?.id);
      if (entry) return api<Entry>("entries/" + entry.id, {
        method: "PATCH", body: { text, expected_updated_at: entry.updated_at },
      });

      // If the response was lost, replay the same body before applying newer edits.
      const submission: Submission = draft.current?.submission ?? {
        text, key: crypto.randomUUID(), expectedQuestionId: question?.id,
      };
      store({ text, submission });
      let saved: Entry;
      try {
        saved = await api<Entry>("entries", {
          method: "POST", body: { text: submission.text, expected_question_id: submission.expectedQuestionId },
          headers: { "Idempotency-Key": submission.key },
        });
      } catch (error) {
        if (error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408) {
          store({ text });
        }
        throw error;
      }
      return saved.text === text ? saved : api<Entry>("entries/" + saved.id, {
        method: "PATCH", body: { text, expected_updated_at: saved.updated_at },
      });
    },
    onSuccess: result => {
      store();
      client.setQueryData([...memberKey(profile?.id, "entries"), "detail", result.id], result);
      void client.invalidateQueries({ queryKey: memberKey(profile?.id, "entries") });
      if (telegram?.isVersionAtLeast("6.1")) telegram.HapticFeedback?.notificationOccurred("success");
      setDone(result);
    },
  });
  const requestExit = useCallback(() => {
    if (!save.isPending) setExit(true);
  }, [save.isPending]);
  useCloseGuard(dirty, stored, dirty && !exit ? requestExit : undefined);

  if (done) return <div className="reading"><Card className="success-card">
    <Empty icon={<CheckCircle2 size={26} />} title={t("Reflection saved")} description={t("You made a little time for yourself today.")}
      action={<div className="form-actions"><ActionLink variant="secondary" href="/">{t("Back to Today")}</ActionLink><ActionLink href={`/journal/${done.id}`}>{t("Read reflection")}<ArrowRight size={16} /></ActionLink></div>} />
  </Card></div>;
  return <div className="reading editor-page">
    <PageHeading title={entry ? t("Edit reflection") : t("Write a reflection")} />
    <form onSubmit={handleSubmit(data => save.mutate(data))}>
      <Card className="editor-card">
        {(question?.question || entry?.prompt) && <div className="editor-prompt"><Badge><Feather size={13} aria-hidden />{question ? t("Today’s question") : t("Reflection prompt")}</Badge><h2>{question?.question || entry?.prompt}</h2></div>}
        <label className="field"><span>{t("Your reflection")}</span>
          <textarea rows={9} placeholder={t("Start anywhere…")} maxLength={maxReflectionLength * 2}
            readOnly={save.isPending} aria-invalid={!!formState.errors.text}
            aria-describedby={formState.errors.text ? "entry-error" : "draft-status"}
            {...register("text", { onChange: event => {
              const value: string = event.target.value;
              setShowRestored(false);
              store(value === originalText && !draft.current?.submission
                ? undefined
                : { text: value, submission: draft.current?.submission });
            } })} />
        </label>
        {formState.errors.text && <p id="entry-error" className="field-error">{validationText(formState.errors.text.message)}</p>}
        <div className="editor-footer">
          <span id="draft-status" role="status">
            {dirty && stored ? <CheckCircle2 size={14} aria-hidden /> : <LockKeyhole size={14} aria-hidden />}
            {draftStatus}
          </span>
          <span className={count > maxReflectionLength ? "field-error" : undefined}>{t("{current} / {maximum}", { current: count, maximum: maxReflectionLength })}</span>
        </div>
        {save.error && <Notice error>{errorText(save.error)}</Notice>}
        <div className="form-actions">
          <Button variant="secondary" disabled={save.isPending} onClick={() => dirty ? requestExit() : router.push(back)}>{t("Back")}</Button>
          <Button type="submit" busy={save.isPending}>{t("Save reflection")}<ArrowRight size={16} /></Button>
        </div>
      </Card>
    </form>
    <Dialog open={exit} close={() => setExit(false)} title={t("Leave this reflection?")} sheet>
      <p>{stored ? t("You can pick up where you left off in this tab.") : t("Your draft is available while Olea stays open.")}</p>
      <div className="form-actions">
        <Button variant="secondary" className="subtle-danger" onClick={() => { store(); router.push(back); }}>{t("Discard draft")}</Button>
        <Button variant="secondary" onClick={() => router.push(back)}>{t("Leave for now")}</Button>
        <Button onClick={() => setExit(false)}>{t("Keep writing")}</Button>
      </div>
    </Dialog>
  </div>;
}
