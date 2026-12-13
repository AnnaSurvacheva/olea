"use client";

import Link from "next/link";
import { ArrowLeft, ArrowUpRight, ArrowDownAZ, ArrowUpZA, BookOpen, ChevronRight, CloudSun, Compass, Flower2, Search, Sprout, Trees, Waves } from "lucide-react";
import { type Locale } from "@/lib/i18n";
import { useLocale } from "@/lib/i18n/provider";
import type { Question, SearchPage, Topic } from "./catalog";
import { QuestionList } from "./question-list";

const art = { family: Trees, relationships: Flower2, "mental-health": CloudSun, emotions: Waves, "self-discovery": Compass, childhood: Sprout };
const sortOptions = [["az", "A–Z", ArrowDownAZ], ["za", "Z–A", ArrowUpZA]] as const;
const root = "/library";

function CategoryCard({ topic, locale }: { topic: Topic; locale: Locale }) {
  const Mark = art[topic.slug as keyof typeof art] ?? BookOpen;
  return <Link className="card library-category" data-art={topic.slug} href={root + "/" + topic.slug}>
    <div className="library-illustration"><Mark size={48} strokeWidth={1.15} aria-hidden /></div>
    <div className="library-card-copy"><h2>{topic.title[locale]}</h2><p>{topic.description[locale]}</p></div><ArrowUpRight size={17} aria-hidden />
  </Link>;
}

export function LibraryView({ topics, category, children, section, listing, query: q, results, sort, selected }: {
  topics: Topic[]; category?: Topic; children: Topic[]; section?: Topic; listing: Question[];
  query: string; results?: { locale: Locale; page: SearchPage }; sort: string; selected: string;
}) {
  const { locale, t, plural } = useLocale();
  const parent = category ? root + "/" + category.slug : root;
  const here = section ? parent + "/" + section.slug : parent;
  const direction = sort === "az" ? 1 : sort === "za" ? -1 : 0;
  const collator = new Intl.Collator(locale);
  const compare = (a: Topic | Question, b: Topic | Question) => direction * collator.compare(a.title[locale], b.title[locale]);
  const sortedChildren = direction ? [...children].sort(compare) : children;
  const sortedListing = direction ? [...listing].sort(compare) : listing;
  const result = results?.locale === locale ? results.page : undefined;
  const pageHref = (n: number) => root + "?" + new URLSearchParams({ q, page: String(n) });
  const title = q ? t("Search results") : section?.title[locale] ?? category?.title[locale] ?? t("Library");
  return <div className="reading wide library-page">
    <nav className="library-crumb" aria-label={t("Breadcrumb")}>
      {category || q ? <Link href={root}>{t("Library")}</Link> : <span aria-current="page">{t("Library")}</span>}
      {category && <><ChevronRight size={13} aria-hidden />{section ? <Link href={parent}>{category.title[locale]}</Link> : <span aria-current="page">{category.title[locale]}</span>}</>}
      {(section || q) && <><ChevronRight size={13} aria-hidden /><span aria-current="page">{q ? t("Search") : section?.title[locale]}</span></>}
    </nav>
    <header className="page-heading">
      {(category || q) && <Link className="back-link" href={section ? parent : root}><ArrowLeft size={15} aria-hidden />{section && category
        ? t("Back to {title}", { title: category.title[locale] }) : t("Back to Library")}</Link>}
      <h1>{title}</h1>
      {q ? <p role="status">{result ? plural("searchMatches", result.total, { query: q }) : t("Loading")}</p>
        : <p>{section?.description[locale] ?? category?.description[locale] ?? t("Explore the experiences that shape your inner life.")}</p>}
    </header>
    <form action={root} role="search" className="library-search" key={q}>
      <Search size={19} aria-hidden /><input type="search" name="q" aria-label={t("Search the entire library")} maxLength={160} placeholder={t("Search the entire library")} defaultValue={q} />
      <button className="button button-primary" type="submit">{t("Search submit")}</button>
    </form>
    {result ? <>
      {!result.total && <div className="card empty"><h2>{t("No matching questions")}</h2><p>{t("Try a shorter phrase, a feeling, or a family role.")}</p><Link className="text-link" href={root}>{t("Browse categories")}</Link></div>}
      <div className="library-results">{result.items.map(hit => <Link className="card library-row" key={hit.category + "/" + hit.section + "/" + hit.slug}
        href={root + "/" + hit.category + "/" + hit.section + "?open=" + hit.slug + "#" + hit.slug}>
        <div><small>{hit.categoryTitle} / {hit.sectionTitle}</small><h2>{hit.title}</h2></div><ChevronRight size={18} aria-hidden />
      </Link>)}</div>
      {result.pages > 1 && <nav className="library-pager" aria-label={t("Search result pages")}>
        {result.page > 1 && <Link href={pageHref(result.page - 1)}>{t("Previous")}</Link>}
        <span>{t("Page {page} of {pages}", { page: result.page, pages: result.pages })}</span>
        {result.page < result.pages && <Link href={pageHref(result.page + 1)}>{t("Next")}</Link>}
      </nav>}
    </> : q ? null : !category ? <div className="library-grid">{topics.map(topic => <CategoryCard key={topic.slug} topic={topic} locale={locale} />)}</div> : <>
      <div className="library-toolbar"><span>{section ? plural("questions", listing.length) : plural("collections", children.length)}</span>
        <nav aria-label={t("Alphabetical order")}>{sortOptions.map(([key, label, SortIcon]) =>
          <Link key={key} aria-current={key === sort ? "true" : undefined} href={here + "?sort=" + key} scroll={false}><SortIcon size={14} aria-hidden />{t(label)}</Link>
        )}</nav>
      </div>
      {section ? <QuestionList key={here + selected} items={sortedListing} selected={selected} /> : <div className="library-grid">{sortedChildren.map(item =>
        <Link key={item.slug} className="card library-row" href={parent + "/" + item.slug}><div><h2>{item.title[locale]}</h2><p>{item.description[locale]}</p></div><ChevronRight size={18} aria-hidden /></Link>)}</div>}
      {category.slug === "mental-health" && <p className="library-source">{t("Further reading")} · <a href="https://www.nhs.uk/every-mind-matters/mental-health-issues/stress/">{t("NHS guide to stress")}</a></p>}
    </>}
  </div>;
}
