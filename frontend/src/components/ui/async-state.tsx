"use client";

import { CircleAlert, LoaderCircle, RefreshCw } from "lucide-react";

export function LoadingState({
  label = "Loading your workspace…",
}: {
  label?: string;
}) {
  return (
    <div className="empty-state" role="status" aria-live="polite" aria-busy="true">
      <span className="empty-icon">
        <LoaderCircle className="spin" size={24} />
      </span>
      <strong>{label}</strong>
      <span>Getting everything ready.</span>
    </div>
  );
}

export function ErrorState({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div className="empty-state" role="alert">
      <span className="empty-icon">
        <CircleAlert size={24} />
      </span>
      <strong>Something went wrong</strong>
      <span>{message}</span>
      <button className="button button-primary" type="button" onClick={retry}>
        <RefreshCw size={16} /> Try again
      </button>
    </div>
  );
}
