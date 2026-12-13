import { defaultLocale, isMessage, translator, type Locale } from "./i18n";

export class ApiError extends Error {
  constructor(
    message: string, public readonly status: number,
    public readonly code?: string, public readonly requestId?: string,
  ) {
    super(message);
  }
}

const errorCopy: Record<string, string> = {
  invalid_credentials: "Invalid email or password",
  invalid_reset_token: "Invalid password reset token",
  incorrect_account_password: "Incorrect account password.",
  question_changed: "Today’s question has changed. You can copy your draft before returning to Today.",
  entry_version_conflict: "This reflection changed since you opened it.",
};

export function errorMessage(error: unknown, locale: Locale) {
  const t = translator(locale);
  if (!(error instanceof Error)) return t("Something went wrong. Please try again.");
  if (isMessage(error.message)) return t(error.message);
  const registered = /^Email (.+) is already registered$/.exec(error.message);
  if (registered) return t("Email {email} is already registered", { email: registered[1] });
  if (locale === defaultLocale && error instanceof ApiError) return error.message;
  return t("Something went wrong. Please try again.");
}

type RequestOptions = Omit<RequestInit, "body"> & { body?: object };
let refreshing: Promise<void> | undefined;

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, headers, ...init } = options;
  const outgoing = new Headers(headers);
  if (body) outgoing.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch("/api/olea/" + path, {
      ...init, headers: outgoing, body: body && JSON.stringify(body), cache: "no-store",
    });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ApiError("You’re offline or the connection was interrupted. Please try again.", 0);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const code = response.headers.get("x-error-code") ?? undefined;
    const issue = Array.isArray(data?.detail) ? data.detail[0]?.type : undefined;
    const fallback = typeof data?.detail === "string" ? data.detail
      : issue === "weak_password" ? "This password does not meet the requirements."
        : issue === "invalid_timezone" ? "Enter a valid time zone, such as Europe/Moscow."
          : response.status === 422 ? "Some information was invalid. Please check your entries."
            : "Something went wrong. Please try again.";
    const message = (code && Object.hasOwn(errorCopy, code) ? errorCopy[code] : fallback);
    throw new ApiError(message, response.status, code, response.headers.get("x-request-id") ?? undefined);
  }
  return data as T;
}

function refreshSession() {
  if (!refreshing) {
    refreshing = (async () => {
      if (navigator.locks) {
        await navigator.locks.request("olea-session-refresh", async () => {
          try {
            await request("users/me");
          } catch (error) {
            if (!(error instanceof ApiError && error.status === 401)) throw error;
            await request("auth/refresh", { method: "POST" });
          }
        });
      } else {
        await request("auth/refresh", { method: "POST" });
      }
    })().finally(() => { refreshing = undefined; });
  }
  return refreshing;
}

export const publicApi = request;

export async function api<T>(path: string, options?: RequestOptions): Promise<T> {
  try {
    return await request<T>(path, options);
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 401)) throw error;
    try {
      await refreshSession();
      return await request<T>(path, options);
    } catch (retryError) {
      if (retryError instanceof ApiError && retryError.status === 401) {
        window.dispatchEvent(new Event("olea:session-expired"));
      }
      throw retryError;
    }
  }
}
