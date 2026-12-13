export function localZone() {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

export function dayOf(instant: Date | string = new Date(), timeZone = localZone()) {
  const parts = new Intl.DateTimeFormat("en", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(new Date(instant));
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find(value => value.type === type)?.value;
  return [part("year"), part("month"), part("day")].join("-");
}

export function dateFromDay(day: string) {
  return new Date(day + "T12:00:00Z");
}

export function shiftDay(day: string, amount: number) {
  const date = dateFromDay(day);
  date.setUTCDate(date.getUTCDate() + amount);
  return date.toISOString().slice(0, 10);
}

export function formatDay(day: string, options: Intl.DateTimeFormatOptions, locale: string) {
  return dateFromDay(day).toLocaleDateString(locale, { ...options, timeZone: "UTC" });
}

export function daysThrough(day: string, count: number) {
  return Array.from({ length: count }, (_, index) => shiftDay(day, index + 1 - count));
}

export function weekOf(day: string) {
  const weekday = (dateFromDay(day).getUTCDay() + 6) % 7;
  return daysThrough(shiftDay(day, 6 - weekday), 7);
}
