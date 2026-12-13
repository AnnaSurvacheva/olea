"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, BookOpen, Search, X } from "lucide-react";
import { ActionLink, Button, Card, Empty, ErrorState, Notice, PageHeading, SegmentedControl, Skeleton } from "@/components/ui";
import { dayOf, shiftDay } from "@/lib/dates";
import { useCalendar, useEntries } from "@/lib/journal";
import type { Entry } from "@/lib/types";
import { useLocale } from "@/lib/i18n/provider";

const periodOptions = [
  { value: "all", label: "All time" },
  { value: 7, label: "7 days" },
  { value: 30, label: "30 days" },
] as const;
type Period = typeof periodOptions[number]["value"];
type DatedEntry = { entry: Entry; day: string };

function groupByMonth(entries: Entry[], zone: string) {
  const months = new Map<string, DatedEntry[]>();
  for (const entry of entries) {
    const day = dayOf(entry.created_at, zone);
    const month = day.slice(0, 7);
    const group = months.get(month);
    if (group) group.push({ entry, day });
    else months.set(month, [{ entry, day }]);
  }
  return [...months];
}

function JournalRow({ entry, day }: DatedEntry) {
  const { date: formatDay } = useLocale();
  return <Link className="history-row journal-row" href={`/journal/${entry.id}`}>
    <time className="journal-date" dateTime={day}>
      <span className="sr-only">{formatDay(day, { weekday: "long", month: "long", day: "numeric", year: "numeric" })}</span>
      <span aria-hidden="true">{day.slice(-2)}</span>
      <small aria-hidden="true">{formatDay(day, { weekday: "short" })}</small>
    </time>
    <span className="journal-preview">
      <span className="journal-preview-title">{entry.prompt || entry.text}</span>
      {entry.prompt && <span className="journal-preview-excerpt">{entry.text}</span>}
    </span>
    <ArrowRight size={16} aria-hidden />
  </Link>;
}

export function Journal() {
  const { t, errorText, date: formatDay } = useLocale();
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [period, setPeriod] = useState<Period>("all");
  const searchInput = useRef<HTMLInputElement>(null);
  const { day, zone } = useCalendar();
  const cutoff = period === "all" ? undefined : { start: shiftDay(day, 1 - period), zone };
  const journal = useEntries(query, cutoff);
  const months = useMemo(() => groupByMonth(journal.entries, zone), [journal.entries, zone]);
  const busy = journal.pending || search.trim() !== query;
  const filtered = Boolean(query) || period !== "all";

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 220);
    return () => window.clearTimeout(timer);
  }, [search]);

  function clearSearch() {
    setSearch("");
    setQuery("");
  }

  return <div className="reading wide journal-page">
    <PageHeading title={t("Your journal")} intro={t("A record of what you’ve noticed, felt, and come to understand.")} />
    <div className="journal-filters">
      <div className="search-field journal-search" role="search">
        <Search size={19} aria-hidden />
        <input ref={searchInput} type="search" aria-label={t("Search reflections")} placeholder={t("Search your reflections")}
          value={search} maxLength={200} onChange={event => setSearch(event.target.value)}
          onKeyDown={event => {
            if (event.key === "Escape" && search) {
              event.preventDefault();
              clearSearch();
            }
          }} />
        {search && <button type="button" className="icon-button" aria-label={t("Clear search")} onClick={() => {
          clearSearch();
          searchInput.current?.focus();
        }}><X size={18} aria-hidden /></button>}
      </div>
      <SegmentedControl label={t("Reflection period")} value={period} options={periodOptions.map(option => ({ ...option, label: t(option.label) }))} onChange={setPeriod} />
    </div>

    <div role="region" aria-label={t("Saved reflections")} aria-busy={busy || journal.isFetchingNextPage} className="journal-results">
      {busy ? <Card className="history-card"><Skeleton lines={4} /></Card> :
        journal.error && !journal.entries.length ? <ErrorState error={journal.error} retry={() => void journal.refetch()} /> :
          !journal.entries.length ? <Card>
            <Empty icon={<BookOpen size={21} />}
              title={query ? t("No matching reflections") : filtered ? t("No reflections in this period") : t("A place for your first reflection")}
              description={filtered ? t("Choose a longer period or try another search.") : t("Today’s question is a good place to begin.")}
              action={filtered
                ? <Button variant="secondary" onClick={() => { setPeriod("all"); clearSearch(); }}>{t("Clear filters")}</Button>
                : <ActionLink href="/today">{t("See today’s question")}<ArrowRight size={16} /></ActionLink>} />
          </Card> :
            months.map(([month, entries]) => <section className="journal-month" key={month} aria-labelledby={`journal-month-${month}`}>
              <h2 id={`journal-month-${month}`}>{formatDay(month + "-01", { month: "long", year: "numeric" })}</h2>
              <Card className="history-card journal-month-card">
                {entries.map(dated => <JournalRow key={dated.entry.id} {...dated} />)}
              </Card>
            </section>)}
      {!busy && journal.hasNextPage && <div className="load-more journal-more">
        {journal.isFetchNextPageError && <Notice error>{errorText(journal.error)}</Notice>}
        <Button variant="secondary" busy={journal.isFetchingNextPage} onClick={() => void journal.fetchNextPage()}>
          {journal.isFetchNextPageError ? t("Try loading again") : t("Load earlier reflections")}
        </Button>
      </div>}
    </div>
  </div>;
}
