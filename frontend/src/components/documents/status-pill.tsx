import type { DocumentRecord } from "@/lib/api";

export function StatusPill({ status }: { status: DocumentRecord["status"] }) {
  return (
    <span className={`status-pill status-${status.toLowerCase()}`}>
      <span />
      {status === "INDEXED" ? "Ready" : status.charAt(0) + status.slice(1).toLowerCase()}
    </span>
  );
}
