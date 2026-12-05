import {
  CircleAlert,
  CircleCheck,
  CircleHelp,
  ShieldAlert,
  TriangleAlert,
} from "lucide-react";
import type { AnswerStatus } from "@/lib/api";

export const answerStatusCopy: Record<AnswerStatus, { title: string; body: string }> = {
  ANSWERED: {
    title: "Supported answer",
    body: "This answer is supported by the selected documents.",
  },
  PARTIALLY_ANSWERED: {
    title: "Partially supported",
    body: "Some parts are supported. The rest could not be confirmed from these documents.",
  },
  CONFLICTING_EVIDENCE: {
    title: "Conflicting sources",
    body: "The selected documents contain different information. Review both sources before deciding.",
  },
  INSUFFICIENT_EVIDENCE: {
    title: "Not enough information",
    body: "The selected documents do not contain enough evidence to answer this question.",
  },
  VALIDATION_FAILED: {
    title: "Answer could not be verified",
    body: "We could not validate a reliable answer from the available sources.",
  },
};

const icons = {
  ANSWERED: CircleCheck,
  PARTIALLY_ANSWERED: CircleAlert,
  CONFLICTING_EVIDENCE: TriangleAlert,
  INSUFFICIENT_EVIDENCE: CircleHelp,
  VALIDATION_FAILED: ShieldAlert,
};

export function AnswerStatusBanner({ status }: { status: AnswerStatus }) {
  const Icon = icons[status];
  const copy = answerStatusCopy[status];
  return (
    <div
      aria-label={copy.title}
      className={`answer-status answer-${status.toLowerCase()}`}
      role="status"
    >
      <Icon aria-hidden="true" size={16} />
      <div>
        <strong>{copy.title}</strong>
        <span>{copy.body}</span>
      </div>
    </div>
  );
}
