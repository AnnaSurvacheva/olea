"use client";

import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Check, ChevronLeft, ChevronRight } from "lucide-react";
import { ActionLink, Button, Card, ErrorState, Skeleton } from "@/components/ui";
import { ReflectionPreview } from "@/features/journal/reflection-preview";
import { dateFromDay, daysThrough, shiftDay } from "@/lib/dates";
import { useEntries } from "@/lib/journal";
import { useLocale } from "@/lib/i18n/provider";

const week = daysThrough("2024-01-07", 7);
const dateLabel = { weekday: "long", month: "long", day: "numeric", year: "numeric" } as const;

function initialSelection(days: string[], entries: ReadonlyMap<string, number>) {
  return days.findLast(date => entries.has(date)) ?? days[days.length - 1];
}

export function ReflectionCalendar({ day, range, entries, zone }: {
  day: string; range: number; entries: ReadonlyMap<string, number>; zone: string;
}) {
  const { t, plural, locale, date: formatDay } = useLocale();
  const [chosen, choose] = useState<string>();
  const focusDate = useRef<string | null>(null);
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  const days = useMemo(() => daysThrough(day, range), [day, range]);
  const months = [...new Set(days.map(date => date.slice(0, 7)))];
  const selected = chosen && chosen >= days[0] && chosen <= day ? chosen : initialSelection(days, entries);
  const month = selected.slice(0, 7);
  const monthIndex = months.indexOf(month);
  const monthDays = days.filter(date => date.startsWith(month));
  const offset = (dateFromDay(monthDays[0]).getUTCDay() + 6) % 7;
  const countForSelection = entries.get(selected) ?? 0;
  const details = useEntries("", { start: selected, end: selected, zone }, countForSelection > 0);
  const time = new Intl.DateTimeFormat(locale, { timeZone: zone, hour: "numeric", minute: "2-digit" });

  useEffect(() => {
    if (focusDate.current !== selected) return;
    buttons.current.get(selected)?.focus();
    focusDate.current = null;
  }, [selected]);

  function selectMonth(index: number) {
    const visible = days.filter(date => date.startsWith(months[index]));
    if (visible.length) choose(initialSelection(visible, entries));
  }

  function handleKey(event: KeyboardEvent<HTMLButtonElement>, date: string) {
    let target: string;
    switch (event.key) {
      case "ArrowLeft": target = shiftDay(date, -1); break;
      case "ArrowRight": target = shiftDay(date, 1); break;
      case "ArrowUp": target = shiftDay(date, -7); break;
      case "ArrowDown": target = shiftDay(date, 7); break;
      case "Home": target = monthDays[0]; break;
      case "End": target = monthDays[monthDays.length - 1]; break;
      default: return;
    }
    event.preventDefault();
    const bounded = target < days[0] ? days[0] : target > day ? day : target;
    if (bounded === selected) return;
    focusDate.current = bounded;
    choose(bounded);
  }

  return <Card className="metric-card reflection-calendar">
    <div className="section-title compact"><h2>{t("Reflection calendar")}</h2><span>{t("{count} of {days} days", { count: entries.size, days: range })}</span></div>
    <div className="reflection-calendar-layout">
      <div className="calendar-panel">
        <div className="calendar-month">
          <button type="button" className="icon-button" aria-label={t("Previous month")} disabled={monthIndex === 0}
            onClick={() => selectMonth(monthIndex - 1)}><ChevronLeft size={19} aria-hidden /></button>
          <h3 aria-live="polite">{formatDay(monthDays[0], { month: "long", year: "numeric" })}</h3>
          <button type="button" className="icon-button" aria-label={t("Next month")} disabled={monthIndex === months.length - 1}
            onClick={() => selectMonth(monthIndex + 1)}><ChevronRight size={19} aria-hidden /></button>
        </div>
        <div className="calendar-weekdays" aria-hidden>{week.map(day => <span key={day}>{formatDay(day, { weekday: "short" })}</span>)}</div>
        <div className="calendar-days" role="group" aria-label={t("Select a reflection date")}>
          {monthDays.map((date, index) => {
            const count = entries.get(date) ?? 0;
            return <button key={date} type="button" className={`calendar-day ${count ? "has-reflection" : ""}`}
              style={index === 0 ? { gridColumnStart: offset + 1 } : undefined}
              ref={element => { if (element) buttons.current.set(date, element); else buttons.current.delete(date); }}
              aria-pressed={selected === date} aria-current={date === day ? "date" : undefined}
              aria-label={formatDay(date, dateLabel) + ", " + (count ? plural("reflections", count) : t("no reflections"))}
              tabIndex={selected === date ? 0 : -1}
              onClick={() => choose(date)} onKeyDown={event => handleKey(event, date)}>
              <span aria-hidden>{Number(date.slice(-2))}</span>
              {count > 0 && <Check size={11} strokeWidth={2.3} aria-hidden />}
            </button>;
          })}
        </div>
        <p className="calendar-legend"><Check size={13} aria-hidden />{" "}{t("Reflection saved")}</p>
      </div>
      <section className="calendar-selection" aria-label={t("Selected day")}>
        <div className="calendar-selection-heading" role="status">
          <h3><time dateTime={selected}>{formatDay(selected, { weekday: "long", month: "long", day: "numeric" })}</time></h3>
          <p>{countForSelection ? plural("reflections", countForSelection) : t("No reflections saved for this date.")}</p>
        </div>
        {countForSelection > 0 ? <div className="calendar-entries">
          {details.pending ? <Skeleton /> : details.error ? <ErrorState error={details.error} retry={() => void details.refetch()} /> :
            details.entries.map(entry => <ReflectionPreview key={entry.id} entry={entry} caption={time.format(new Date(entry.created_at))} />)}
          {details.hasNextPage && <Button variant="secondary" busy={details.isFetchingNextPage} onClick={() => void details.fetchNextPage()}>{t("Load earlier reflections")}</Button>}
        </div> : selected === day && <ActionLink href="/today" variant="secondary">{t("See today’s question")}</ActionLink>}
      </section>
    </div>
  </Card>;
}
