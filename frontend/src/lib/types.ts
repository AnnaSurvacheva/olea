export type Profile = {
  id: number;
  email: string;
  display_name: string | null;
  timezone: string;
  created_at: string;
  locale?: string;
};

export type Question = { id: number; question: string; for_day: string; translations?: Record<string, string> };
export type Entry = {
  id: number;
  question_id: number;
  text: string;
  created_at: string;
  updated_at: string;
  prompt?: string;
};
export type Score = 1 | 2 | 3 | 4 | 5;
export type Mood = { id: number; score: Score; day: string; created_at: string };
export type Page<T> = { items: T[]; next_cursor: string | null };
export type MoodAggregate = {
  start_date: string;
  end_date: string;
  count: number;
  average: number | null;
  distribution: Record<Score, number>;
};
export type NotificationSettings = {
  enabled: boolean;
  reminder_time: string;
  uses_default_time: boolean;
};
