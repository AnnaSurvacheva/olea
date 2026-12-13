"use client";

import { ErrorState } from "@/components/ui";

export default function RouteError({ reset }: { reset: () => void }) {
  return <ErrorState error={new Error("This part of Olea could not load. You can try opening it again.")} retry={reset} />;
}
