"use client";

import { Annoyed, Frown, Laugh, Meh, Smile } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { memberKey } from "@/lib/journal";
import { writeGuestMood } from "@/lib/guest";
import { useTelegram } from "@/lib/telegram";
import type { Mood, Score } from "@/lib/types";
import { Notice } from "@/components/ui";
import { useLocale } from "@/lib/i18n/provider";

export const moods = [
  { score: 1, label: "Heavy", icon: Frown },
  { score: 2, label: "Low", icon: Annoyed },
  { score: 3, label: "Steady", icon: Meh },
  { score: 4, label: "Good", icon: Smile },
  { score: 5, label: "Bright", icon: Laugh },
] as const;

export function MoodChoices({ value, onChoose, busy }: { value?: Score; onChoose: (value: Score) => void; busy?: boolean }) {
  const { t } = useLocale();
  return <div className="mood-options" role="group" aria-label={t("Choose how you feel")}>
    {moods.map(({ score, label, icon: Icon }) => <button key={score} type="button" aria-pressed={value === score} disabled={busy} onClick={() => onChoose(score)}>
      <span className={`mood-face mood-${score}`}><Icon size={25} strokeWidth={1.45} aria-hidden /></span>
      <span>{t(label)}</span>
    </button>)}
  </div>;
}

export function useSaveMood(log?: Mood) {
  const { profile } = useSession();
  const client = useQueryClient();
  const telegram = useTelegram();
  return useMutation({
    mutationFn: async (score: Score) => {
      if (!profile) return writeGuestMood(score, log?.id);
      return api<Mood>(log ? "mood/" + log.id : "mood", { method: log ? "PATCH" : "POST", body: { score } });
    },
    onSuccess: () => {
      if (telegram?.isVersionAtLeast("6.1")) telegram.HapticFeedback?.selectionChanged();
      return client.invalidateQueries({ queryKey: memberKey(profile?.id, "mood") });
    },
  });
}

export function MoodCheckIn({ log }: { log?: Mood }) {
  const { t, errorText } = useLocale();
  const save = useSaveMood(log);
  return <>
    <MoodChoices value={save.isPending ? save.variables : log?.score} onChoose={score => {
      if (score !== log?.score) save.mutate(score);
    }} busy={save.isPending} />
    {save.error && <Notice error>{errorText(save.error)}</Notice>}
    {log && <p className="mood-caption" role="status">{t("Today’s check-in is saved.")}</p>}
  </>;
}
