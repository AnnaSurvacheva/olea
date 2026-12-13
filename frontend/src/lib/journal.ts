"use client";

import { useEffect, useMemo, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api, ApiError } from "./api";
import { dayOf, localZone } from "./dates";
import { useLocale } from "./i18n/provider";
import { guestPrompt, guestQuestion, useGuest } from "./guest";
import { useSession } from "./session";
import type { Entry, Mood, MoodAggregate, Page, Question, Score } from "./types";

export const memberKey = (id: number | undefined, resource: string) => ["member", id, resource] as const;

export function useCalendar() {
  const { profile } = useSession();
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const tick = () => setNow(new Date());
    const timer = window.setInterval(tick, 20_000);
    document.addEventListener("visibilitychange", tick);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", tick); };
  }, []);
  const zone = profile?.timezone ?? localZone();
  return { day: dayOf(now, zone), zone };
}

export function useQuestion(day: string) {
  const { locale } = useLocale();
  const { profile, pending } = useSession();
  const query = useQuery({
    queryKey: [...memberKey(profile?.id, "question"), day],
    enabled: !!profile,
    queryFn: async ({ signal }) => {
      try { return await api<Question>("questions/today", { signal }); }
      catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
  });
  const scheduled = query.data;
  const question = profile ? scheduled && { ...scheduled, question: scheduled.translations?.[locale] ?? scheduled.question }
    : guestQuestion(day, locale);
  return { question, pending: pending || (!!profile && query.isPending), error: query.error, retry: query.refetch };
}

function pageQuery(route: string, cursor: string | null, params: Record<string, string> = {}, limit = "20") {
  const query = new URLSearchParams({ limit, ...params });
  if (cursor) query.set("cursor", cursor);
  return route + "?" + query.toString();
}

type EntryPeriod = { start: string; zone: string; end?: string };

function withinPeriod(entry: Entry, period: EntryPeriod) {
  const day = dayOf(entry.created_at, period.zone);
  return day >= period.start && (!period.end || day <= period.end);
}

export function useEntries(search = "", period?: EntryPeriod, enabled = true) {
  const { locale } = useLocale();
  const { profile, pending } = useSession();
  const { entries: guestEntries } = useGuest();
  const { start, end, zone } = period ?? {};
  const query = useInfiniteQuery({
    queryKey: [...memberKey(profile?.id, "entries"), "list", search, start, end, zone],
    enabled: !!profile && enabled,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam, signal }) => {
      const params: Record<string, string> = search ? { q: search } : {};
      if (start && end) Object.assign(params, { start_date: start, end_date: end });
      const page = await api<Page<Entry>>(pageQuery("entries", pageParam, params), { signal });
      if (!period) return page;

      // The API returns newest entries first. Once this page crosses the cutoff,
      // every subsequent cursor would lead to entries outside the selected period.
      const items = page.items.filter(entry => withinPeriod(entry, period));
      return { items, next_cursor: items.length === page.items.length ? page.next_cursor : null };
    },
    getNextPageParam: page => page.next_cursor ?? undefined,
  });
  const entries = useMemo(() => {
    if (profile) return query.data?.pages.flatMap(page => page.items) ?? [];
    const term = search.toLowerCase();
    const range = start && zone ? { start, end, zone } : undefined;
    return guestEntries
      .filter(entry => entry.text.toLowerCase().includes(term) && (!range || withinPeriod(entry, range)))
      .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id)
      .map(entry => ({ ...entry, prompt: guestPrompt(entry.question_id, locale) }));
  }, [profile, query.data, guestEntries, search, start, end, zone, locale]);

  return { ...query, entries, pending: pending || (!!profile && enabled && query.isPending) };
}

export function useTodayEntry(day: string, zone: string, questionId?: number) {
  const { locale } = useLocale();
  const { profile, pending } = useSession();
  const guest = useGuest();
  const query = useQuery({
    enabled: !!profile && questionId !== undefined,
    queryKey: [...memberKey(profile?.id, "entries"), "today", day, zone, questionId],
    queryFn: async ({ signal }) => {
      const page = await api<Page<Entry>>(pageQuery("entries", null, {
        start_date: day, end_date: day, question_id: String(questionId),
      }, "1"), { signal });
      return page.items[0] ?? null;
    },
  });
  const guestEntry = guest.entries.find(entry => entry.question_id === questionId && dayOf(entry.created_at, zone) === day);
  return {
    entry: profile ? query.data ?? undefined : guestEntry && { ...guestEntry, prompt: guestPrompt(guestEntry.question_id, locale) },
    pending: pending || (!!profile && questionId !== undefined && query.isPending), error: query.error, retry: query.refetch,
  };
}

export function useEntryCalendar(start: string, end: string, zone: string, enabled = true) {
  const { profile, pending } = useSession();
  const { entries } = useGuest();
  const query = useQuery({
    enabled: !!profile && enabled,
    queryKey: [...memberKey(profile?.id, "entries"), "calendar", start, end, zone],
    queryFn: ({ signal }) => api<Record<string, number>>("entries/calendar?" + new URLSearchParams({
      start_date: start, end_date: end,
    }), { signal }),
  });
  const counts = useMemo(() => {
    if (profile) return new Map(Object.entries(query.data ?? {}));
    const local = new Map<string, number>();
    for (const entry of entries) {
      const day = dayOf(entry.created_at, zone);
      if (day >= start && day <= end) local.set(day, (local.get(day) ?? 0) + 1);
    }
    return local;
  }, [profile, query.data, entries, start, end, zone]);
  return {
    counts,
    pending: pending || (!!profile && enabled && query.isPending), error: query.error, retry: query.refetch,
  };
}

export function useMood(start: string, end: string) {
  const { profile, pending } = useSession();
  const guest = useGuest();
  const range: Record<string, string> = {};
  if (start) range.start_date = start;
  if (end) range.end_date = end;
  const query = useInfiniteQuery({
    queryKey: [...memberKey(profile?.id, "mood"), start, end],
    enabled: !!profile,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) => api<Page<Mood>>(pageQuery("mood", pageParam, range), { signal }),
    getNextPageParam: page => page.next_cursor ?? undefined,
  });
  return {
    ...query,
    logs: profile ? query.data?.pages.flatMap(page => page.items) ?? [] : guest.mood
      .filter(log => (!start || log.day >= start) && (!end || log.day <= end))
      .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    pending: pending || (!!profile && query.isPending),
  };
}

export type MoodDayTotals = Record<string, { sum: number; count: number }>;

function addMoodDay(totals: MoodDayTotals, log: Mood) {
  const day = totals[log.day] ??= { sum: 0, count: 0 };
  day.sum += log.score;
  day.count += 1;
}

export function useMoodTimeline(start: string, end: string) {
  const { profile, pending } = useSession();
  const { mood } = useGuest();
  const query = useQuery({
    queryKey: [...memberKey(profile?.id, "mood"), "timeline", start, end],
    enabled: !!profile,
    queryFn: ({ signal }) => api<MoodDayTotals>("mood/timeline?" + new URLSearchParams({
      start_date: start, end_date: end,
    }), { signal }),
  });

  const totals = useMemo(() => {
    if (profile) return query.data;
    const local: MoodDayTotals = {};
    for (const log of mood) {
      if (log.day >= start && log.day <= end) addMoodDay(local, log);
    }
    return local;
  }, [profile, query.data, mood, start, end]);

  return { totals, pending: pending || (!!profile && query.isPending), error: query.error, retry: query.refetch };
}

export function useMoodAggregate(start: string, end: string) {
  const { profile, pending } = useSession();
  const guest = useGuest();
  const query = useQuery({
    queryKey: [...memberKey(profile?.id, "mood"), "aggregate", start, end],
    enabled: !!profile,
    queryFn: ({ signal }) => api<MoodAggregate>("mood/aggregate?" + new URLSearchParams({ start_date: start, end_date: end }), { signal }),
  });
  if (profile) return { ...query, pending: query.isPending };
  const logs = guest.mood.filter(log => log.day >= start && log.day <= end);
  const distribution: Record<Score, number> = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
  logs.forEach(log => { distribution[log.score] += 1; });
  return { ...query, pending, data: {
    start_date: start, end_date: end, count: logs.length, distribution,
    average: logs.length ? logs.reduce((sum, log) => sum + log.score, 0) / logs.length : null,
  } };
}
