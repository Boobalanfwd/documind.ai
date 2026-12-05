"use client";

import { useEffect, useState } from "react";

export function usePdfPreview(documentId: string | undefined, pageNumber = 1) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    if (!documentId) {
      setUrl("");
      setError("");
      return;
    }
    const controller = new AbortController();
    let objectUrl = "";
    setUrl("");
    setError("");
    void fetch(`/api/backend/api/v1/documents/${documentId}/download`, {
      credentials: "same-origin",
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("document_preview_unavailable");
        const pdf = new Blob([await response.arrayBuffer()], { type: "application/pdf" });
        objectUrl = URL.createObjectURL(pdf);
        setUrl(`${objectUrl}#page=${pageNumber}`);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(
            reason instanceof Error ? reason.message : "document_preview_unavailable",
          );
        }
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [documentId, pageNumber]);
  return { url, error };
}
