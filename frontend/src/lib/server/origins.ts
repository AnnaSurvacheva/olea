export function telegramOrigin(host: string | null) {
  const configured = process.env.OLEA_TELEGRAM_ORIGIN;
  if (!configured || !host) return undefined;
  const parsed = new URL(configured);
  const localDevelopment = process.env.NODE_ENV !== "production" && parsed.protocol === "http:";
  if (parsed.origin !== configured || (parsed.protocol !== "https:" && !localDevelopment)) {
    throw new Error("OLEA_TELEGRAM_ORIGIN must be an origin without a trailing slash.");
  }
  return parsed.host === host ? parsed.origin : undefined;
}
