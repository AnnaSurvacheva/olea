import { DatabaseSync } from "node:sqlite";
import { join } from "node:path";
import type { LocalizedText, Locale } from "@/lib/i18n";
import { normalizeSearchText } from "./search-text.mjs";

let connection: DatabaseSync;
function catalog() {
  return connection ??= new DatabaseSync(join(process.cwd(), ".olea", "library.sqlite"), { readOnly: true });
}

export type Topic = { slug: string; title: LocalizedText; description: LocalizedText };
export type Question = {
  slug: string; title: LocalizedText; explanation: LocalizedText; causes: LocalizedText;
  daily: LocalizedText; action: LocalizedText; reflection: LocalizedText;
};
export type Hit = { category: string; section: string; categoryTitle: string; sectionTitle: string; slug: string; title: string };
export type SearchPage = { items: Hit[]; total: number; page: number; pages: number };

type Encoded<T> = Record<keyof T, string>;

function readTopic(row: Encoded<Topic>): Topic {
  return { slug: row.slug, title: JSON.parse(row.title), description: JSON.parse(row.description) };
}

export function categories() {
  return (catalog().prepare("SELECT slug, title, description FROM category ORDER BY rowid").all() as Encoded<Topic>[])
    .map(readTopic);
}

export function sections(category: string) {
  return (catalog().prepare("SELECT slug, title, description FROM section WHERE category=? ORDER BY rowid")
    .all(category) as Encoded<Topic>[]).map(readTopic);
}

export function questions(category: string, section: string): Question[] {
  return (catalog().prepare("SELECT * FROM question WHERE category=? AND section=? ORDER BY rowid")
    .all(category, section) as Encoded<Question>[]).map(row => ({
    slug: row.slug, title: JSON.parse(row.title), explanation: JSON.parse(row.explanation),
    causes: JSON.parse(row.causes), daily: JSON.parse(row.daily), action: JSON.parse(row.action),
    reflection: JSON.parse(row.reflection),
  }));
}

export function searchLibrary(query: string, locale: Locale, requestedPage: number): SearchPage {
  const normalized = normalizeSearchText(query, locale);
  const words = normalized.split(/\s+/).filter(Boolean);
  const containsAll = words.map(() => "instr(haystack, ?) > 0").join(" AND ");
  const matches = catalog().prepare(`
    SELECT category, section, slug, title, category_title categoryTitle, section_title sectionTitle,
      instr(normalized_title, ?) > 0 AS titleMatch
    FROM question_search WHERE locale = ? AND ${containsAll}
  `).all(normalized, locale, ...words) as (Hit & { titleMatch: number })[];
  const compare = new Intl.Collator(locale).compare;
  matches.sort((a, b) => b.titleMatch - a.titleMatch || compare(a.categoryTitle, b.categoryTitle)
    || compare(a.sectionTitle, b.sectionTitle) || compare(a.title, b.title));
  const pageSize = 24;
  const pages = Math.max(1, Math.ceil(matches.length / pageSize));
  const page = Math.max(1, Math.min(pages, requestedPage));
  const items = matches.slice((page - 1) * pageSize, page * pageSize)
    .map(({ category, section, slug, title, categoryTitle, sectionTitle }) =>
      ({ category, section, slug, title, categoryTitle, sectionTitle }));
  return { items, total: matches.length, pages, page };
}
