import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { categories, questions, searchLibrary, sections, type SearchPage } from "@/features/library/catalog";
import { LibraryView } from "@/features/library/library-view";
import { locales, translator, type Locale } from "@/lib/i18n";
import { requestLocale } from "@/lib/i18n/server";
import "./library.css";

const value = (v?: string | string[]) => typeof v === "string" ? v : "";

function resolvePath(path: string[]) {
  const topics = categories();
  const category = topics.find(item => item.slug === path[0]);
  if (path.length > 2 || (path.length && !category)) notFound();
  const children = category ? sections(category.slug) : [];
  const section = children.find(item => item.slug === path[1]);
  if (path[1] && !section) notFound();
  return { topics, category, children, section };
}

export async function generateMetadata({ params, searchParams }: PageProps<"/library/[[...path]]">): Promise<Metadata> {
  const [{ path = [] }, query, locale] = await Promise.all([params, searchParams, requestLocale()]);
  const { category, section } = resolvePath(path);
  const t = translator(locale);
  const topic = section ?? category;
  return {
    title: value(query.q).trim() ? t("Search results") : topic?.title[locale] ?? t("Library"),
    description: topic?.description[locale] ?? t("Explore the experiences that shape your inner life."),
  };
}

export default async function LibraryPage({ params, searchParams }: PageProps<"/library/[[...path]]">) {
  const [{ path = [] }, query] = await Promise.all([params, searchParams]);
  const { topics, category, children, section } = resolvePath(path);
  const q = value(query.q).trim().slice(0, 160);
  const requestedPage = Number.parseInt(value(query.page), 10) || 1;
  const results = q ? Object.fromEntries(locales.map(locale => [locale, searchLibrary(q, locale, requestedPage)])) as Record<Locale, SearchPage> : undefined;
  return <LibraryView topics={topics} category={category} children={children} section={section}
    listing={section && category && !q ? questions(category.slug, section.slug) : []}
    query={q} results={results} sort={value(query.sort)} selected={value(query.open)} />;
}
