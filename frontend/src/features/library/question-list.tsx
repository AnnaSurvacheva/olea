"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { useLocale } from "@/lib/i18n/provider";
import type { Question } from "./catalog";

const parts = [
  ["explanation", "Explanation"], ["causes", "Possible causes"], ["daily", "How it can affect everyday life"],
  ["action", "What you can do"], ["reflection", "Questions for self-reflection"],
] as const;

export function QuestionList({ items, selected }: { items: Question[]; selected: string }) {
  const { locale, t } = useLocale();
  const [open, setOpen] = useState(selected);
  const initial = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (initial.current) {
      initial.current.scrollIntoView({ block: "start" });
      initial.current.focus({ preventScroll: true });
    }
  }, [selected]);
  return <div className="library-questions">{items.map(item => {
    const expanded = open === item.slug;
    return <article className="card library-question" key={item.slug}>
      <h2><button ref={item.slug === selected ? initial : undefined} id={item.slug} aria-expanded={expanded}
        aria-controls={item.slug + "-answer"} onClick={() => setOpen(expanded ? "" : item.slug)}>
        {item.title[locale]}<ChevronDown aria-hidden size={18} />
      </button></h2>
      <div className="library-reveal" data-open={expanded} id={item.slug + "-answer"} inert={!expanded} aria-hidden={!expanded}>
        <div><div className="library-answer">{parts.map(([key, heading]) => <section key={key}>
          <h3>{t(heading)}</h3><p>{item[key][locale]}</p>
        </section>)}</div></div>
      </div>
    </article>;
  })}</div>;
}
