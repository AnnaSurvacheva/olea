import Link from "next/link";
import { ArrowRight, Feather } from "lucide-react";
import type { Entry } from "@/lib/types";

export function ReflectionPreview({ entry, caption }: { entry: Entry; caption: string }) {
  return <Link href={`/journal/${entry.id}`} className="entry-preview" prefetch={false}>
    <span className="row-icon"><Feather size={17} aria-hidden /></span>
    <span><small>{caption}</small><strong>{entry.text}</strong></span>
    <ArrowRight size={17} aria-hidden />
  </Link>;
}
