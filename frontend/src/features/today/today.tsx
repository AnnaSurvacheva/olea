"use client";

import Link from "next/link";
import { ArrowUpRight, ArrowRight, BookOpen, CalendarDays, Check, Circle, Clock3, Feather, LockKeyhole, Smile } from "lucide-react";
import { ActionLink, Card, Empty, ErrorState, PageHeading, Skeleton, TextLink } from "@/components/ui";
import { dayOf, weekOf } from "@/lib/dates";
import { useCalendar, useEntries, useEntryCalendar, useMood, useQuestion, useTodayEntry } from "@/lib/journal";
import { useGuest } from "@/lib/guest";
import { reflectionDraftKey, useReflectionDraftText } from "@/lib/reflection-drafts";
import { useSession } from "@/lib/session";
import type { Entry, Question } from "@/lib/types";
import { MoodCheckIn } from "@/features/mood/mood-controls";
import { ReflectionPreview } from "@/features/journal/reflection-preview";
import { useLocale } from "@/lib/i18n/provider";

function QuestionCard({ day, question, entry, draft, pending, error, retry }: {
  day: string; question: Question | null | undefined; entry?: Entry; draft: boolean;
  pending: boolean; error: unknown; retry: () => void;
}) {
  const { t } = useLocale();
  const action = draft ? t("Continue reflection") : entry ? t("Read reflection") : t("Write a reflection");
  const destination = entry && !draft ? "/journal/" + entry.id : "/today/answer";
  return <div className={`question-card ${(question?.question.length ?? 0) > 75 ? "question-long" : ""}`}>
    <div className="question-content">
      <div className="question-label"><Feather size={15} strokeWidth={1.6} aria-hidden />{" "}{t("Today’s question")}</div>
      {pending ? <Skeleton lines={3} /> : error ? <ErrorState error={error} retry={retry} /> :
        question?.for_day === day ? <>
          <h2>{question.question}</h2>
          <p>{draft ? t("Pick up where you left off.") : entry ? t("Your reflection for today is saved.") : t("Take a breath. Write whatever comes to mind.")}</p>
          <div className="question-actions">
            <ActionLink variant="light" href={destination}>{action}<ArrowRight size={17} aria-hidden /></ActionLink>
            {!entry && !draft && <span><Clock3 size={15} aria-hidden />{" "}{t("3–5 min")}</span>}
          </div>
        </> : <>
          <h2>{t("A quiet day in your journal.")}</h2>
          <p>{t("There’s no question scheduled for today. You can revisit a past reflection whenever you like.")}</p>
          <ActionLink variant="light" href="/journal">{t("Open journal")}{" "} <ArrowRight size={17} aria-hidden /></ActionLink>
        </>}
    </div>
  </div>;
}

function Week({ day, dates }: { day: string; dates: ReadonlyMap<string, number> }) {
  const { t, plural, date: formatDay } = useLocale();
  const days = weekOf(day);
  const count = days.filter(date => dates.has(date)).length;
  return <>
    <div className="week-days" aria-label={plural("daysThisWeek", count)}>
      {days.map(date => {
        const written = dates.has(date);
        const weekday = formatDay(date, { weekday: "long" });
        return <div key={date} className={`week-day ${written ? "written" : ""} ${date === day ? "current" : ""}`}
          aria-current={date === day ? "date" : undefined} aria-label={written ? t("{date}, reflection saved", { date: weekday }) : date === day ? t("{date}, today", { date: weekday }) : weekday}>
          <span>{formatDay(date, { weekday: "short" }).slice(0, 1)}</span>
          <span className="day-dot">{written ? <Check size={15} aria-hidden /> : <Circle size={6} fill="currentColor" aria-hidden />}</span>
        </div>;
      })}
    </div>
    <p className="week-caption">{count === 0 ? t("Every reflection starts with a moment.") : plural("daysThisWeek", count)}</p>
  </>;
}

export function Today({ questionOnly = false }: { questionOnly?: boolean }) {
  const { t, date: formatDay } = useLocale();
  const { profile } = useSession();
  const guest = useGuest();
  const { day, zone } = useCalendar();
  const question = useQuestion(day);
  const journal = useTodayEntry(day, zone, question.question?.id);
  const week = useEntryCalendar(weekOf(day)[0], day, zone, !questionOnly);
  const mood = useMood(day, day);
  const recent = useEntries("", undefined, !questionOnly);
  const todayEntry = journal.entry;
  const draft = useReflectionDraftText(question.question
    ? reflectionDraftKey(profile?.id ?? "guest", "question", question.question.id)
    : undefined);
  const hasDraft = !!draft && draft !== todayEntry?.text;
  const name = profile ? profile.display_name : guest.name;
  const hero = <QuestionCard day={day} question={question.question} entry={todayEntry} draft={hasDraft} pending={question.pending || journal.pending} error={question.error || journal.error}
    retry={() => { void question.retry(); if (journal.error) void journal.retry(); }} />;

  if (questionOnly) return <div className="reading">
    <PageHeading title={t("Today’s question")} back={{ href: "/", label: t("Today") }} intro={formatDay(day, { weekday: "long", month: "long", day: "numeric" })} />
    {hero}
  </div>;

  return <div className="today-page">
    <header className="today-heading grove-heading">
      <div className="today-date"><CalendarDays size={15} strokeWidth={1.65} aria-hidden /> {formatDay(day, { weekday: "long", month: "long", day: "numeric" })}</div>
      <h1>{name ? <>{t("A moment for you,")}{" "} <em>{name.split(/\s+/)[0]}.</em></> : <>{t("A moment")}{" "} <em>{t("for you.")}</em></>}</h1>

    </header>
    <div className="today-grid">
      <div className="today-primary">{hero}</div>
      <section className="practice-section" aria-labelledby="practice-title">
        <div className="section-title"><h2 id="practice-title">{t("Your daily practice")}</h2></div>
        <div className="today-side">
        <Card className="checkin-card">
          <div className="section-heading"><span className="section-icon"><Smile size={19} strokeWidth={1.6} aria-hidden /></span><h2>{t("Mood check-in")}</h2></div>
          <p>{t("How are you feeling right now?")}</p>
          {mood.pending ? <Skeleton lines={2} /> : mood.error && !mood.logs.length ? <ErrorState error={mood.error} retry={() => void mood.refetch()} /> :
            <MoodCheckIn log={mood.logs[0]} />}
        </Card>
        <Card className="rhythm-card">
          <div className="section-heading"><span className="section-icon"><CalendarDays size={18} strokeWidth={1.6} aria-hidden /></span><h2>{t("Your rhythm")}</h2>
            <Link href="/progress" className="icon-button section-action" aria-label={t("View progress")}><ArrowUpRight size={18} aria-hidden /></Link>
          </div>
          {week.pending ? <Skeleton lines={2} /> : week.error ? <ErrorState error={week.error} retry={() => void week.retry()} /> :
            <Week day={day} dates={week.counts} />}
        </Card>
      </div>
      </section>
      <section className="recent-section" aria-labelledby="recent-title">
        <div className="section-title"><h2 id="recent-title">{t("Recent reflections")}</h2><TextLink href="/journal">{t("View journal")}</TextLink></div>
        <Card className="recent-card">
          {recent.pending ? <Skeleton /> : recent.error ? <ErrorState error={recent.error} retry={() => void recent.refetch()} /> :
            recent.entries.length ? recent.entries.slice(0, 3).map(entry => <ReflectionPreview key={entry.id} entry={entry}
              caption={formatDay(dayOf(entry.created_at, zone), { month: "long", day: "numeric" })} />) :
              <Empty icon={<BookOpen size={19} strokeWidth={1.55} />} title={t("Your story starts here")} description={t("Your reflections will appear here after you write them.")} />}
        </Card>
      </section>
    </div>
    <div className="privacy-note"><LockKeyhole size={13} strokeWidth={1.7} aria-hidden />{profile ? t("Your journal is private.") : t("Your journal is stored on this device.")}</div>
  </div>;
}
