"use client";

import { Leaf } from "lucide-react";
import { ActionLink, Card, Empty } from "@/components/ui";
import { useLocale } from "@/lib/i18n/provider";

export default function NotFound() {
  const { t } = useLocale();
  return <Card><Empty icon={<Leaf size={22} />} title={t("This page has moved")} description={t("Return to Today to continue your reflection.")} action={<ActionLink href="/">{t("Go to Today")}</ActionLink>} /></Card>;
}
