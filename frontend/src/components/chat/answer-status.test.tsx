import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AnswerStatusBanner } from "@/components/chat/answer-status";

describe("AnswerStatusBanner", () => {
  it.each([
    ["ANSWERED", "Supported answer"],
    ["PARTIALLY_ANSWERED", "Partially supported"],
    ["CONFLICTING_EVIDENCE", "Conflicting sources"],
    ["INSUFFICIENT_EVIDENCE", "Not enough information"],
    ["VALIDATION_FAILED", "Answer could not be verified"],
  ] as const)("explains %s distinctly", (status, title) => {
    const markup = renderToStaticMarkup(<AnswerStatusBanner status={status} />);
    expect(markup).toContain(`aria-label="${title}"`);
    expect(markup).toContain(title);
    expect(markup).toContain('role="status"');
  });
});
