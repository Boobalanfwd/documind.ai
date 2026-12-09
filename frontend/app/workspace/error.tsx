"use client";

import { ErrorState } from "@/components/ui/async-state";

export default function WorkspaceError({
  reset,
}: {
  error: Error;
  reset: () => void;
}) {
  return (
    <ErrorState message="This workspace section could not be opened." retry={reset} />
  );
}
