"use client";

import { Leaf } from "lucide-react";
import { useLocale } from "@/lib/i18n/provider";

export default function Loading() {
  const { t } = useLocale();
  return <div className="splash" role="status" aria-label={t("Opening Olea")}>
    <span className="brand-mark"><Leaf size={26} strokeWidth={1.5} /></span><span className="splash-word">olea.</span>
  </div>;
}
