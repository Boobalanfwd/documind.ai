import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { StatusPill } from "@/components/documents/status-pill";

describe("StatusPill", () => {
  it("presents indexed documents as ready", () => {
    const markup = renderToStaticMarkup(<StatusPill status="INDEXED" />);
    expect(markup).toContain("status-indexed");
    expect(markup).toContain(">Ready</span>");
  });

  it("preserves an active processing state for screen readers", () => {
    const markup = renderToStaticMarkup(<StatusPill status="EMBEDDING" />);
    expect(markup).toContain("status-embedding");
    expect(markup).toContain(">Embedding</span>");
  });

  it("clearly labels failed processing", () => {
    const markup = renderToStaticMarkup(<StatusPill status="FAILED" />);
    expect(markup).toContain("status-failed");
    expect(markup).toContain(">Failed</span>");
  });
});
