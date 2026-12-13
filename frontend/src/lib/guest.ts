import { useSyncExternalStore } from "react";
import { z } from "zod";
import { dayOf, dateFromDay } from "./dates";
import { translator, type Locale } from "./i18n";
import type { Entry, Mood, Question, Score } from "./types";

const guestSchema = z.object({
  name: z.string().max(100).default(""),
  entries: z.array(z.object({
    id: z.number(), question_id: z.number(), text: z.string(),
    created_at: z.iso.datetime(), updated_at: z.iso.datetime(), prompt: z.string().optional(),
  })).default([]),
  mood: z.array(z.object({
    id: z.number(), score: z.union([z.literal(1), z.literal(2), z.literal(3), z.literal(4), z.literal(5)]),
    day: z.iso.date(), created_at: z.iso.datetime(),
  })).default([]),
});
const key = "olea.local-journal.v1";
const change = "olea:local-journal";
type Guest = z.infer<typeof guestSchema>;
const empty = guestSchema.parse({});
let cached: string | null = null;
let snapshot: Guest = empty;

function read() {
  try {
    const stored = localStorage.getItem(key);
    if (stored !== cached) {
      cached = stored;
      const parsed = guestSchema.safeParse(stored ? JSON.parse(stored) : {});
      snapshot = parsed.success ? parsed.data : empty;
    }
  } catch {
    return empty;
  }
  return snapshot;
}

function subscribe(listener: () => void) {
  window.addEventListener("storage", listener);
  window.addEventListener(change, listener);
  return () => {
    window.removeEventListener("storage", listener);
    window.removeEventListener(change, listener);
  };
}

export function useGuest() {
  return useSyncExternalStore(subscribe, read, () => empty);
}

export function updateGuest(update: (current: Guest) => Guest) {
  const next = update(read());
  try {
    localStorage.setItem(key, JSON.stringify(next));
  } catch {
    throw new Error("Olea could not save on this device. Check your browser storage settings.");
  }
  window.dispatchEvent(new Event(change));
}

export function eraseGuest() {
  updateGuest(() => empty);
}

const prompts = [
  "What is something you have been carrying that you are ready to set down?",
  "When did you feel most like yourself today?",
  "What would change if you gave yourself a little more patience?",
  "What are you making room for in this season of your life?",
  "What did you need today, and how did you respond to that need?",
  "Which ordinary moment from today would you like to remember?",
  "Where are you choosing the familiar over what feels right?",
  "What have you learned about the way you handle uncertainty?",
  "What is one small thing that helped you feel grounded?",
  "What would you tell a friend who was feeling the way you do now?",
  "What did you give your attention to today, and what did that make possible?",
  "What have you changed your mind about lately?",
  "Which part of your day gave you energy?",
  "What are you learning to accept about yourself?",
  "When did you ask for what you needed?",
  "What deserves a little more of your attention tomorrow?",
  "What expectation could you loosen your grip on?",
  "Which of your values showed up in a choice you made today?",
  "Where did you make a choice that felt true to you?",
  "How did you notice a feeling before you had words for it?",
  "Which thought are you returning to, and what does it need from you?",
  "What is one small thing you would like to do differently tomorrow?",
  "When did you last feel genuinely listened to?",
  "What would taking care of yourself look like this evening?",
  "What are you proud of that nobody else might have noticed?",
  "What is something you wish you had said today?",
  "Where did you find a little ease today?",
  "What is something you are still learning how to name?",
  "What would you like to approach with more curiosity?",
  "What has become easier since you last paused to notice?",
] as const;

export function guestPrompt(id: number, locale: Locale) {
  return translator(locale)(prompts[((id % prompts.length) + prompts.length) % prompts.length]);
}

export function guestQuestion(day: string, locale: Locale): Question {
  const id = Math.floor(dateFromDay(day).getTime() / 86_400_000);
  return { id, question: guestPrompt(id, locale), for_day: day };
}

export function writeGuestEntry(text: string, question?: Question, id?: number) {
  const now = new Date().toISOString();
  const current = read();
  const existing = current.entries.find(entry => id ? entry.id === id : entry.question_id === question?.id);
  if (id && !existing) throw new Error("This reflection could not be found.");
  let saved: Entry;
  if (existing) {
    saved = { ...existing, text, updated_at: now };
  } else {
    if (!question) throw new Error("The question could not be found.");
    saved = {
      id: Date.now(), question_id: question.id, prompt: question.question,
      text, created_at: now, updated_at: now,
    };
  }
  updateGuest(guest => ({ ...guest, entries: [saved, ...guest.entries.filter(entry => entry.id !== saved.id)] }));
  return saved;
}

export function writeGuestMood(score: Score, id?: number) {
  const now = new Date().toISOString();
  const day = dayOf(now);
  updateGuest(current => {
    const existing = current.mood.find(log => id ? log.id === id : log.day === day);
    if (id && !existing) throw new Error("This check-in could not be found.");
    const saved: Mood = existing ? { ...existing, score } : { id: Date.now(), day, score, created_at: now };
    return { ...current, mood: [saved, ...current.mood.filter(log => log.id !== saved.id)] };
  });
}
