"use client";

import { ErrorState } from "@/components/ui/async-state";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <ErrorState message="This page could not be opened. Please try again." retry={reset} />
  );
}
