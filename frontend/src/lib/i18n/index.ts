import languages from "./locales.json";
import translations from "./messages.json";
import plurals from "./plurals.json";

export { languages };
export type Locale = keyof typeof languages;
export const locales = Object.keys(languages) as Locale[];
export const defaultLocale = "en" satisfies Locale;
export const localeCookie = "olea_locale";

export type LocalizedText = Record<Locale, string>;
export type Message = keyof typeof translations;
type Variables = Record<string, string | number>;
type Plural = keyof typeof plurals;
const pluralMessages: Record<Plural, Record<Locale, Partial<Record<Intl.LDMLPluralRule, string>> & { other: string }>> = plurals;

export function resolveLocale(value?: string | null): Locale {
  return value && Object.hasOwn(languages, value) ? value as Locale : defaultLocale;
}

export function isMessage(value: string): value is Message {
  return Object.hasOwn(translations, value);
}

function interpolate(template: string, locale: Locale, variables?: Variables) {
  return template.replace(/\{(\w+)\}/g, (placeholder, key) => {
    const value = variables?.[key];
    return typeof value === "number" ? value.toLocaleString(locale) : value ?? placeholder;
  });
}

export function translator(locale: Locale) {
  return (message: Message, variables?: Variables) => interpolate(translations[message][locale], locale, variables);
}

export function pluralTranslator(locale: Locale) {
  const rules = new Intl.PluralRules(locale);
  return (message: Plural, count: number, variables?: Variables) => {
    const forms = pluralMessages[message][locale];
    return interpolate(forms[rules.select(count)] ?? forms.other, locale, { ...variables, count });
  };
}
