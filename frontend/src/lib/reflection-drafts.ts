import { useSyncExternalStore } from "react";

type Owner = number | "guest";
export type Submission = { text: string; key: string; expectedQuestionId?: number };
export type ReflectionDraft = { text: string; submission?: Submission };

const prefix = "olea.reflection-draft.v1:";
const changeEvent = "olea:reflection-draft";
const memory = new Map<string, ReflectionDraft | undefined>();

function ownerPrefix(owner: Owner) {
  return prefix + owner + ":";
}

export function reflectionDraftKey(owner: Owner, subject: "question" | "entry", id: number) {
  return ownerPrefix(owner) + subject + ":" + id;
}

export function readReflectionDraft(key: string): { draft?: ReflectionDraft; stored: boolean } {
  if (memory.has(key)) return { draft: memory.get(key), stored: false };
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) return { stored: true };
    const draft = JSON.parse(raw) as Partial<ReflectionDraft> | null;
    if (typeof draft?.text !== "string") return { stored: true };
    const submission = draft.submission;
    return {
      stored: true,
      draft: {
        text: draft.text,
        submission: typeof submission?.text === "string" && typeof submission?.key === "string"
          ? {
            text: submission.text,
            key: submission.key,
            expectedQuestionId: Number.isSafeInteger(submission.expectedQuestionId)
              ? submission.expectedQuestionId
              : undefined,
          }
          : undefined,
      },
    };
  } catch {
    return { stored: false };
  }
}

export function writeReflectionDraft(key: string, draft?: ReflectionDraft) {
  let stored = true;
  try {
    if (draft) sessionStorage.setItem(key, JSON.stringify(draft));
    else sessionStorage.removeItem(key);
    memory.delete(key);
  } catch {
    memory.set(key, draft);
    stored = false;
  }
  window.dispatchEvent(new Event(changeEvent));
  return stored;
}

function draftKeys(owner: Owner) {
  const start = ownerPrefix(owner);
  const keys = new Set([...memory.keys()].filter(key => key.startsWith(start)));
  try {
    for (let index = 0; index < sessionStorage.length; index += 1) {
      const key = sessionStorage.key(index);
      if (key?.startsWith(start)) keys.add(key);
    }
  } catch {
    // A browser can disable storage in its embedded webview.
  }
  return [...keys];
}

export function clearReflectionDrafts(owner: Owner) {
  draftKeys(owner).forEach(key => writeReflectionDraft(key));
}

function subscribe(listener: () => void) {
  window.addEventListener(changeEvent, listener);
  return () => window.removeEventListener(changeEvent, listener);
}

export function useReflectionDraftText(key: string | undefined) {
  return useSyncExternalStore(subscribe, () => key ? readReflectionDraft(key).draft?.text : undefined, () => undefined);
}

export function useHasReflectionDrafts(owner: Owner) {
  return useSyncExternalStore(subscribe, () => draftKeys(owner).some(key => !!readReflectionDraft(key).draft), () => false);
}
