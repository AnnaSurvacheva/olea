"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, Smile } from "lucide-react";
import { Button, Card, DateField, Dialog, Empty, ErrorState, Notice, PageHeading, SegmentedControl, Skeleton } from "@/components/ui";
import { api } from "@/lib/api";
import { shiftDay } from "@/lib/dates";
import { updateGuest } from "@/lib/guest";
import { memberKey, useCalendar, useMood, useMoodAggregate } from "@/lib/journal";
import { useSession } from "@/lib/session";
import type { Mood } from "@/lib/types";
import { MoodCheckIn, MoodChoices, moods, useSaveMood } from "./mood-controls";
import { MoodTrend } from "./mood-trend";
import { useLocale } from "@/lib/i18n/provider";

const periods = [
  { value: 7, label: "7 days" },
  { value: 30, label: "30 days" },
  { value: 90, label: "90 days" },
  { value: "custom", label: "Custom" },
] as const;
type Period = typeof periods[number]["value"];

export function MoodDistribution({ start, end }: { start: string; end: string }) {
  const { t, locale, plural } = useLocale();
  const aggregate = useMoodAggregate(start, end);
  return <Card className="metric-card">
    <div className="section-title compact"><h2>{t("Mood distribution")}</h2>{aggregate.data?.count ? <span>{plural("checkIns", aggregate.data.count)}</span> : null}</div>
    {aggregate.pending ? <Skeleton /> : aggregate.error ? <ErrorState error={aggregate.error} retry={() => void aggregate.refetch()} /> :
      !aggregate.data?.count ? <Empty icon={<Smile size={19} />} title={t("No check-ins in this period")} description={t("Each check-in gives you a little more context for how you feel over time.")} /> :
        <div className="distribution">
          {moods.map(({ score, label }) => {
            const count = aggregate.data?.distribution[score] ?? 0;
            const total = aggregate.data?.count ?? 1;
            return <div key={score} className="distribution-row">
              <span>{t(label)}</span><div className="bar-track" aria-hidden>
                {count > 0 && <span className={`mood-${score}`} style={{ width: (count / total * 100) + "%" }} />}
              </div><strong>{count}</strong>
            </div>;
          })}
          <p className="mood-caption">{t("Average check-in score")}{" "}{aggregate.data.average?.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} {" "}{t("out of 5")}</p>
        </div>}
  </Card>;
}

function EditMood({ log, close }: { log: Mood; close: () => void }) {
  const { t, errorText, date: formatDay } = useLocale();
  const { profile } = useSession();
  const client = useQueryClient();
  const save = useSaveMood(log);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const remove = useMutation({
    mutationFn: async () => {
      if (profile) return api("mood/" + log.id, { method: "DELETE" });
      updateGuest(guest => ({ ...guest, mood: guest.mood.filter(item => item.id !== log.id) }));
    },
    onSuccess: () => { void client.invalidateQueries({ queryKey: memberKey(profile?.id, "mood") }); close(); },
  });
  const busy = save.isPending || remove.isPending;
  return <Dialog open close={() => { if (!busy) close(); }} title={confirmDelete ? t("Delete this check-in?") : t("Edit check-in")} sheet>
    {confirmDelete ? <>
      <p>{t("This check-in will be removed from your mood history.")}</p>
      <div className="form-actions"><Button variant="secondary" disabled={busy} onClick={() => setConfirmDelete(false)}>{t("Keep check-in")}</Button><Button variant="danger" busy={remove.isPending} onClick={() => remove.mutate()}>{t("Delete check-in")}</Button></div>
    </> : <>
      <p>{formatDay(log.day, { weekday: "long", month: "long", day: "numeric" })}</p>
      <MoodChoices value={save.variables ?? log.score} busy={busy} onChoose={score => save.mutate(score, { onSuccess: close })} />
      <div className="form-actions"><Button variant="secondary" className="subtle-danger" disabled={busy} onClick={() => setConfirmDelete(true)}>{t("Delete check-in")}</Button></div>
    </>}
    {(save.error || remove.error) && <Notice error>{errorText(save.error || remove.error)}</Notice>}
  </Dialog>;
}

export function MoodPage() {
  const { t, errorText, date: formatDay } = useLocale();
  const { day } = useCalendar();
  const [period, setPeriod] = useState<Period>(30);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [editing, setEditing] = useState<Mood>();
  const from = period === "custom" ? start : shiftDay(day, 1 - period);
  const to = period === "custom" ? end : day;
  const valid = /^\d{4}-\d{2}-\d{2}$/.test(from) && /^\d{4}-\d{2}-\d{2}$/.test(to)
    && from <= to && to <= day && from >= shiftDay(to, -364);
  const history = useMood(valid ? from : day, valid ? to : day);
  const today = useMood(day, day);

  function choosePeriod(value: Period) {
    if (value === "custom" && period !== "custom") {
      setStart(from);
      setEnd(to);
    }
    setPeriod(value);
  }
  return <div className="reading wide">
    <PageHeading title={t("Mood history")} intro={t("Check in with how you feel and see how it changes over time.")} />
    <div className="content-stack">
      <Card className="checkin-card mood-main-checkin">
        <div className="section-heading"><span className="section-icon"><Smile size={19} aria-hidden /></span><h2>{t("How do you feel today?")}</h2></div>
        {today.pending ? <Skeleton lines={2} /> : today.error ? <ErrorState error={today.error} retry={() => void today.refetch()} /> : <MoodCheckIn log={today.logs[0]} />}
      </Card>
      <div className="mood-period">
        <SegmentedControl label={t("Mood history period")} value={period} options={periods.map(option => ({ ...option, label: t(option.label) }))} onChange={choosePeriod} />
        {period === "custom" && <div className="date-controls">
          <DateField label={t("From")} value={from} max={to || day} onChange={setStart} />
          <DateField label={t("Through")} value={to} min={from || undefined} max={day} onChange={setEnd} />
        </div>}
      </div>
      {!valid ? <Notice error>{t("Choose a date range of up to 365 days ending today or earlier.")}</Notice> : <>
        {history.logs.length > 0 && <MoodTrend start={from} end={to} />}
        <MoodDistribution start={from} end={to} />
        <Card className="history-card">
          {history.pending ? <Skeleton /> : history.error && !history.logs.length ? <ErrorState error={history.error} retry={() => void history.refetch()} /> :
            !history.logs.length ? <Empty icon={<Smile size={20} />} title={t("No check-ins to show")} description={t("Choose a different date range or add today’s check-in above.")} /> :
              history.logs.map(log => {
                const { label, icon: Icon } = moods[log.score - 1];
                return <button key={log.id} type="button" className="history-row" onClick={() => setEditing(log)}>
                  <span className={`row-icon mood-${log.score}`}><Icon size={22} strokeWidth={1.5} aria-hidden /></span>
                  <span className="history-text"><small>{formatDay(log.day, { month: "long", day: "numeric", year: "numeric" })}</small><strong>{t(label)}</strong></span><ChevronRight size={17} aria-hidden />
                </button>;
              })}
          {history.hasNextPage && <div className="load-more">
            {history.isFetchNextPageError && <Notice error>{errorText(history.error)}</Notice>}
            <Button variant="secondary" busy={history.isFetchingNextPage} onClick={() => void history.fetchNextPage()}>{t("Load earlier check-ins")}</Button>
          </div>}
        </Card>
      </>}
    </div>
    {editing && <EditMood log={editing} close={() => setEditing(undefined)} />}
  </div>;
}
