"use client";

import { useState } from "react";
import { Award, CalendarDays, Check, Feather, Leaf, LineChart, LockKeyhole, Sprout } from "lucide-react";
import { Badge, Card, ErrorState, PageHeading, SegmentedControl, Skeleton, TextLink } from "@/components/ui";
import { shiftDay } from "@/lib/dates";
import { useCalendar, useEntryCalendar } from "@/lib/journal";
import { MoodDistribution } from "@/features/mood/mood";
import { ReflectionCalendar } from "./reflection-calendar";
import { useLocale } from "@/lib/i18n/provider";

const ranges = [7, 30, 90] as const;
type Range = typeof ranges[number];

function longestRun(all: string[]) {
  let longest = 0;
  let length = 0;
  let previous: string | undefined;
  for (const day of all) {
    length = previous && day === shiftDay(previous, 1) ? length + 1 : 1;
    longest = Math.max(longest, length);
    previous = day;
  }
  return longest;
}

const milestones = [
  { threshold: 1, name: "First reflection", description: "Write your first reflection.", icon: Feather },
  { threshold: 7, name: "Making time", description: "Reflect on seven different days.", icon: Sprout },
  { threshold: 30, name: "Making space", description: "Reflect on thirty different days.", icon: Leaf },
] as const;

export function Progress({ view = "overview" }: { view?: "overview" | "statistics" | "achievements" }) {
  const { t, plural } = useLocale();
  const { day, zone } = useCalendar();
  const [range, setRange] = useState<Range>(30);
  const start = shiftDay(day, 1 - (view === "achievements" ? 365 : range));
  const journal = useEntryCalendar(start, day, zone);
  const entriesByDay = journal.counts;
  const count = [...entriesByDay.values()].reduce((total, entries) => total + entries, 0);
  const title = view === "statistics" ? t("Statistics") : view === "achievements" ? t("Achievements") : t("Your progress");
  return <div className="reading wide">
    <PageHeading title={title}
      back={view !== "overview" ? { href: "/progress", label: t("Progress") } : undefined}
      intro={view === "achievements" ? t("Personal milestones from the past year of reflections.") : t("See how often you make time to reflect and how you’ve felt along the way.")} />
    {view === "achievements" ? <Card className="history-card">
      {journal.pending ? <Skeleton /> : journal.error ? <ErrorState error={journal.error} retry={() => void journal.retry()} /> :
        milestones.map(({ threshold, name, description, icon: Icon }) => <div className="history-row milestone" key={threshold}>
          <span className="row-icon"><Icon size={21} strokeWidth={1.55} aria-hidden /></span>
          <span className="history-text"><strong>{t(name)}</strong><p>{t(description)}</p></span>
          <Badge>{entriesByDay.size >= threshold ? <><Check size={14} />{" "}{t("Reached")}</> : <><LockKeyhole size={13} /> {entriesByDay.size} / {threshold}</>}</Badge>
        </div>)}
    </Card> : <div className="content-stack">
      <SegmentedControl label={t("Progress period")} value={range} options={ranges.map(value => ({ value, label: plural("days", value) }))} onChange={setRange} />
      {journal.pending ? <Card><Skeleton /></Card> : journal.error ? <ErrorState error={journal.error} retry={() => void journal.retry()} /> :
        <>
          <div className="stat-grid">
            {[{ value: count, name: t("Reflections"), icon: Feather },
              { value: entriesByDay.size, name: t("Days reflected"), icon: CalendarDays },
              { value: longestRun([...entriesByDay.keys()].sort()), name: t("Longest run (days)"), icon: LineChart }].map(({ value, name, icon: Icon }) =>
              <Card key={name} className="stat-card"><Icon size={19} strokeWidth={1.5} aria-hidden /><strong>{value}</strong><span>{name}</span></Card>)}
          </div>
          <ReflectionCalendar day={day} range={range} entries={entriesByDay} zone={zone} />
        </>}
      {view === "statistics" ? <MoodDistribution start={start} end={day} /> : <div className="progress-links">
        <Card><LineChart size={19} aria-hidden /><TextLink href="/progress/statistics">{t("View statistics")}</TextLink></Card>
        <Card><Award size={19} aria-hidden /><TextLink href="/progress/achievements">{t("View achievements")}</TextLink></Card>
      </div>}
    </div>}
  </div>;
}
