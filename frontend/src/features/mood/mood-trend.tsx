"use client";

import { useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Card, ErrorState, Skeleton } from "@/components/ui";
import { dateFromDay, daysThrough } from "@/lib/dates";
import { useMoodTimeline, type MoodDayTotals } from "@/lib/journal";
import { useLocale } from "@/lib/i18n/provider";

const axisScores = [5, 4, 3, 2, 1];

type MoodInterval = {
  start: string;
  end: string;
  count: number;
  average: number | null;
};

function summarize(start: string, end: string, totals: MoodDayTotals) {
  const dayCount = Math.round((dateFromDay(end).getTime() - dateFromDay(start).getTime()) / 86_400_000) + 1;
  const span = dayCount <= 14 ? 1 : dayCount <= 91 ? 7 : 30;
  const days = daysThrough(end, dayCount);
  const intervals: MoodInterval[] = [];
  for (let index = 0; index < days.length; index += span) {
    const dates = days.slice(index, index + span);
    let sum = 0;
    let count = 0;
    for (const date of dates) {
      const item = totals[date];
      if (!item) continue;
      sum += item.sum;
      count += item.count;
    }
    intervals.push({
      start: dates[0],
      end: dates[dates.length - 1],
      count,
      average: count ? sum / count : null,
    });
  }
  return { intervals, span };
}

const shortDate = { month: "short", day: "numeric" } as const;
const fullDate = { month: "long", day: "numeric", year: "numeric" } as const;

function intervalLabel(interval: MoodInterval, formatDay: ReturnType<typeof useLocale>["date"]) {
  if (interval.start === interval.end) return formatDay(interval.start, fullDate);
  const sameYear = interval.start.slice(0, 4) === interval.end.slice(0, 4);
  return formatDay(interval.start, sameYear ? shortDate : fullDate) + " – " + formatDay(interval.end, fullDate);
}

function TrendPlot({ intervals }: { intervals: MoodInterval[] }) {
  const { t, locale, plural, date: formatDay } = useLocale();
  const number = new Intl.NumberFormat(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const [selected, setSelected] = useState<number>();
  const columns = useRef<(HTMLButtonElement | null)[]>([]);
  const last = intervals.length - 1;
  const recent = intervals.findLastIndex(interval => interval.count > 0);
  const activeIndex = selected ?? Math.max(0, recent);
  const active = intervals[activeIndex];

  function handleKey(event: KeyboardEvent<HTMLButtonElement>) {
    let next = activeIndex;
    if (event.key === "ArrowLeft") next -= 1;
    else if (event.key === "ArrowRight") next += 1;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = last;
    else return;
    event.preventDefault();
    next = Math.max(0, Math.min(last, next));
    setSelected(next);
    columns.current[next]?.focus();
  }

  return <>
    <div className="trend-detail">
      <div className="trend-value" role="status">
        <p>{intervalLabel(active, formatDay)}</p>
        {active.average === null ? <strong className="trend-empty-value">{t("No check-ins")}</strong> :
          <div><strong>{number.format(active.average)}</strong><span> {t("out of 5")} · {plural("checkIns", active.count)}</span></div>}
      </div>
      {intervals.length > 1 && <div className="trend-steps">
        <button type="button" className="icon-button" aria-label={t("Previous date on mood chart")} disabled={activeIndex === 0}
          onClick={() => setSelected(activeIndex - 1)}><ChevronLeft size={18} aria-hidden /></button>
        <button type="button" className="icon-button" aria-label={t("Next date on mood chart")} disabled={activeIndex === last}
          onClick={() => setSelected(activeIndex + 1)}><ChevronRight size={18} aria-hidden /></button>
      </div>}
    </div>
    <div className="trend-chart">
      <div className="trend-scale" aria-hidden>
        {axisScores.map(score => <span key={score}>{score}</span>)}
      </div>
      <div className="trend-columns" role="group" aria-label={t("Select a date on the mood chart")}
        style={{ "--trend-columns": intervals.length } as CSSProperties}>
        <div className="trend-grid" aria-hidden>{axisScores.map(score => <span key={score} />)}</div>
        {intervals.map((interval, index) => <button key={interval.start} type="button"
          ref={element => { columns.current[index] = element; }}
          className={`trend-column ${interval.average === null ? "trend-column-empty" : ""}`}
          aria-label={intervalLabel(interval, formatDay) + ", " + (interval.average === null ? t("No check-ins")
            : t("{value} out of 5, {countLabel}", { value: number.format(interval.average), countLabel: plural("checkIns", interval.count) }))}
          aria-pressed={index === activeIndex} tabIndex={index === activeIndex ? 0 : -1}
          onClick={() => setSelected(index)} onKeyDown={handleKey}>
          <span className="trend-bar" style={{ height: interval.average === null ? undefined : interval.average * 20 + "%" }} aria-hidden />
        </button>)}
      </div>
      <div className="trend-dates" aria-hidden>
        <span>{formatDay(intervals[0].start, shortDate)}</span>
        {last > 0 && <span>{formatDay(intervals[last].end, shortDate)}</span>}
      </div>
    </div>
  </>;
}

export function MoodTrend({ start, end }: { start: string; end: string }) {
  const { t } = useLocale();
  const timeline = useMoodTimeline(start, end);
  const summary = timeline.totals ? summarize(start, end, timeline.totals) : null;
  return <Card className="metric-card mood-trend">
    <div className="section-title compact">
      <h2>{t("Mood over time")}</h2>
      {summary && <span>{summary.span === 1 ? t("Daily averages") : t("{days}-day averages", { days: summary.span })}</span>}
    </div>
    {timeline.pending ? <Skeleton /> : timeline.error ? <ErrorState error={timeline.error} retry={() => void timeline.retry()} /> :
      summary && <TrendPlot key={start + end} intervals={summary.intervals} />}
  </Card>;
}
