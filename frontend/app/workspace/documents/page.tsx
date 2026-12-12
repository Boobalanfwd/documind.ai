"use client";

import {
  FileText,
  Filter,
  LoaderCircle,
  Search,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { toast } from "@/components/ui/toaster";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { StatusPill } from "@/components/documents/status-pill";
import { useAuth } from "@/features/auth/auth-provider";
import { api, errorMessage, type DocumentRecord } from "@/lib/api";
import { usePdfPreview } from "@/features/documents/use-pdf-preview";

export default function DocumentsPage() {
  const { activeWorkspace } = useAuth();
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [selected, setSelected] = useState<DocumentRecord | null>(null);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [pending, setPending] = useState<string[]>([]);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const statusKey = documents.map((item) => `${item.id}:${item.status}`).join(",");
  const activeDocumentKey = documents
    .filter((item) => !["INDEXED", "FAILED"].includes(item.status))
    .map((item) => item.id)
    .join(",");
  const preview = usePdfPreview(
    selected?.media_type === "application/pdf" ? selected.id : undefined,
  );

  const load = useCallback(async () => {
    const response = await api<{ items: DocumentRecord[] }>(
      "/documents?limit=100&offset=0",
    );
    setDocuments(response.items);
    setError("");
    setSelected(
      (current) => response.items.find((item) => item.id === current?.id) ?? null,
    );
  }, []);
  useEffect(() => {
    setLoading(true);
    setLoadError("");
    void load()
      .catch((reason: unknown) => setLoadError(errorMessage(reason)))
      .finally(() => setLoading(false));
  }, [load, activeWorkspace?.id, attempt]);

  useEffect(() => {
    const activeIds = activeDocumentKey ? activeDocumentKey.split(",") : [];
    if (!activeIds.length) return;
    const sources: EventSource[] = [];
    for (const documentId of activeIds) {
      const source = new EventSource(
        `/api/backend/api/v1/documents/${documentId}/events`,
        { withCredentials: true },
      );
      source.addEventListener("progress", (event) => {
        const update = JSON.parse((event as MessageEvent<string>).data) as Pick<
          DocumentRecord,
          "status" | "progress" | "error_code"
        > & { document_id: string };
        if (["INDEXED", "FAILED"].includes(update.status)) source.close();
        setDocuments((items) =>
          items.map((item) =>
            item.id === update.document_id
              ? {
                  ...item,
                  status: update.status,
                  progress: update.progress,
                  error_code: update.error_code,
                }
              : item,
          ),
        );
      });
      // Polling remains available if the stream closes or authentication expires.
      source.onerror = () => source.close();
      source.addEventListener("deleted", () => {
        setDocuments((items) => items.filter((item) => item.id !== documentId));
        source.close();
      });
      sources.push(source);
    }
    return () => sources.forEach((source) => source.close());
  }, [activeDocumentKey]);

  useEffect(() => {
    const activeIds = documents
      .filter((item) => !["INDEXED", "FAILED"].includes(item.status))
      .map((item) => item.id);
    if (!activeIds.length) return;
    let live = true;
    const poll = async () => {
      try {
        const response = await api<{ items: DocumentRecord[] }>(
          "/documents?limit=100&offset=0",
        );
        if (!live) return;
        setDocuments(response.items);
        setSelected(
          (current) => response.items.find((item) => item.id === current?.id) ?? null,
        );
      } catch {
        // Keep the last known state during a transient connection failure.
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 1500);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, [statusKey]);

  function upload(file: File) {
    if (uploadProgress !== null) return;
    setError("");
    setUploadProgress(0);
    const request = new XMLHttpRequest();
    request.open("POST", "/api/backend/api/v1/documents");
    request.withCredentials = true;
    request.timeout = 180_000;
    request.ontimeout = () => {
      setUploadProgress(null);
      setError("Upload timed out. Refresh the library before trying again.");
      toast("error", "Upload timed out.");
    };
    request.upload.onprogress = (event) => {
      if (event.lengthComputable)
        setUploadProgress(Math.round((event.loaded / event.total) * 100));
    };
    request.onload = () => {
      setUploadProgress(null);
      if (request.status >= 200 && request.status < 300) {
        const record = JSON.parse(request.responseText) as DocumentRecord;
        setDocuments((items) => [
          record,
          ...items.filter((item) => item.id !== record.id),
        ]);
        setSelected(record);
        toast("success", "Document uploaded. Processing will continue in the background.");
      } else {
        let detail = `upload_failed_${request.status}`;
        try {
          const body = JSON.parse(request.responseText || "{}") as {
            error?: { code?: string };
            detail?: string;
          };
          detail = body.error?.code ?? body.detail ?? detail;
        } catch {
          // A proxy may return an HTML error instead of API JSON.
        }
        setError(errorMessage(new Error(detail)));
        toast("error", errorMessage(new Error(detail)));
      }
    };
    request.onerror = () => {
      setUploadProgress(null);
      toast("error", "Upload failed. Check your connection.");
      setError(
        "The upload could not reach the service. Check your connection and retry.",
      );
    };
    const body = new FormData();
    body.append("file", file);
    request.send(body);
  }
  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files[0];
    if (file) upload(file);
  }
  const filtered = useMemo(
    () =>
      documents.filter(
        (item) =>
          item.filename.toLowerCase().includes(query.toLowerCase()) &&
          (status === "all" || item.status === status),
      ),
    [documents, query, status],
  );

  if (loading) return <LoadingState label="Loading documents…" />;
  if (loadError)
    return <ErrorState message={loadError} retry={() => setAttempt((n) => n + 1)} />;

  return (
    <div className="page-content">
      <div className="page-heading">
        <div>
          <p className="eyebrow">KNOWLEDGE LIBRARY</p>
          <h1>Documents</h1>
          <p className="muted">
            Upload and manage the files your workspace can answer from.
          </p>
        </div>
        <Button onClick={() => fileInput.current?.click()} variant="primary">
          <UploadCloud size={17} /> Upload files
        </Button>
      </div>
      <input
        accept=".pdf,.txt,.md,.csv,.docx,.pptx,.xlsx,.png,.jpg,.jpeg,.tif,.tiff"
        className="visually-hidden"
        multiple={false}
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) upload(file);
          event.target.value = "";
        }}
        ref={fileInput}
        type="file"
      />
      <div
        aria-label="Drop a document to upload"
        className={`drop-zone ${dragging ? "dragging" : ""}`}
        onDragEnter={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDragOver={(event) => event.preventDefault()}
        onDrop={onDrop}
      >
        <span className="drop-icon">
          <UploadCloud size={22} />
        </span>
        <div>
          <strong>Drag a file here to upload</strong>
          <span>
            PDF, DOCX, PPTX, XLSX, CSV, TXT, Markdown, and text images · up to 50 MB
          </span>
        </div>
      </div>
      {uploadProgress !== null && (
        <Card className="upload-progress-card">
          <div className="upload-progress-header">
            <span>
              <LoaderCircle className="spin" size={16} /> Uploading your document…
            </span>
            <strong>{uploadProgress}%</strong>
          </div>
          <div className="progress-track">
            <span style={{ width: `${uploadProgress}%` }} />
          </div>
        </Card>
      )}
      {error && (
        <div className="inline-error" role="alert">
          {error}
          <button
            onClick={() =>
              void load().catch((reason: unknown) => {
                          setError(errorMessage(reason));
                          toast("error", errorMessage(reason));
                        })
            }
            type="button"
          >
            Retry
          </button>
        </div>
      )}
      <div className="library-toolbar">
        <div>
          <h2>
            All documents <span>{documents.length}</span>
          </h2>
          <p>Files and processing status</p>
        </div>
        <div className="library-filters">
          <label className="search-field">
            <Search size={16} />
            <input
              aria-label="Search documents"
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search documents"
              value={query}
            />
          </label>
          <label className="select-field">
            <Filter size={15} />
            <select
              aria-label="Filter by status"
              onChange={(event) => setStatus(event.target.value)}
              value={status}
            >
              <option value="all">All statuses</option>
              <option value="INDEXED">Ready</option>
              <option value="QUEUED">Queued</option>
              <option value="FAILED">Failed</option>
            </select>
          </label>
        </div>
      </div>
      <div className="documents-layout">
        <Card className="document-table-card">
          <div className="document-table-head">
            <span>Name</span>
            <span>Status</span>
            <span>Size</span>
            <span>Added</span>
            <span />
          </div>
          {filtered.map((document) => (
            <div
              className={`document-row ${selected?.id === document.id ? "selected" : ""}`}
              key={document.id}
            >
              <button
                className="document-name"
                onClick={() => setSelected(document)}
                type="button"
              >
                <span className="file-icon">
                  <FileText size={17} />
                </span>
                <span>
                  <strong>{document.filename}</strong>
                  <small>
                    {document.chunk_count
                      ? `${document.chunk_count} indexed sections`
                      : document.media_type}
                  </small>
                </span>
              </button>
              <div className="document-state">
                <StatusPill status={document.status} />
                {document.error_code && (
                  <small>{errorMessage(new Error(document.error_code))}</small>
                )}
                {!["INDEXED", "FAILED", "DELETING"].includes(document.status) && (
                  <span className="row-progress">{document.progress ?? 0}%</span>
                )}
                {document.status === "FAILED" && (
                  <Button
                    disabled={pending.includes(document.id)}
                    onClick={() => {
                      setPending((ids) => [...ids, document.id]);
                      setError("");
                      void api<DocumentRecord>(`/documents/${document.id}/retry`, {
                        method: "POST",
                        body: "{}",
                      })
                        .then((value) => {
                          setDocuments((items) =>
                            items.map((item) => (item.id === value.id ? value : item)),
                          );
                          toast("info", "Document processing restarted.");
                        })
                        .catch((reason: unknown) => {
                          setError(errorMessage(reason));
                          toast("error", errorMessage(reason));
                        })
                        .finally(() =>
                          setPending((ids) => ids.filter((id) => id !== document.id)),
                        );
                    }}
                    size="sm"
                  >
                    {pending.includes(document.id) ? "Retrying…" : "Retry"}
                  </Button>
                )}
              </div>
              <span className="document-size">
                {(document.byte_size / 1024 / 1024).toFixed(1)} MB
              </span>
              <span className="document-date">
                {new Date(document.created_at).toLocaleDateString()}
              </span>
              <Button
                aria-label={`Delete ${document.filename}`}
                disabled={pending.includes(document.id) || document.status === "DELETING"}
                onClick={() => {
                  setPending((ids) => [...ids, document.id]);
                  setError("");
                  void api(`/documents/${document.id}`, { method: "DELETE" })
                    .then(() => {
                      toast("info", "Document deletion requested.");
                      setDocuments((items) =>
                        items.map((item) =>
                          item.id === document.id
                            ? { ...item, status: "DELETING" }
                            : item,
                        ),
                      );
                    })
                    .catch((reason: unknown) => {
                          setError(errorMessage(reason));
                          toast("error", errorMessage(reason));
                        })
                    .finally(() =>
                      setPending((ids) => ids.filter((id) => id !== document.id)),
                    );
                }}
                size="icon"
                variant="ghost"
              >
                {pending.includes(document.id) || document.status === "DELETING" ? (
                  <LoaderCircle className="spin" size={16} />
                ) : (
                  <Trash2 size={16} />
                )}
              </Button>
            </div>
          ))}
          {filtered.length === 0 && (
            <div className="empty-state">
              <span className="empty-icon">
                <FileText size={23} />
              </span>
              <strong>
                {documents.length ? "No matching documents" : "Your library is empty"}
              </strong>
              <span>
                {documents.length
                  ? "Try a different search or status."
                  : "Upload a document to make it searchable."}
              </span>
            </div>
          )}
        </Card>
        {selected && (
          <Card className="preview-card">
            <div className="preview-header">
              <div>
                <span className="file-icon">
                  <FileText size={17} />
                </span>
                <div>
                  <strong>{selected.filename}</strong>
                  <small>Document preview</small>
                </div>
              </div>
              <button
                aria-label="Close preview"
                className="icon-button"
                onClick={() => setSelected(null)}
                type="button"
              >
                <X size={17} />
              </button>
            </div>
            <div className="preview-body">
              {selected.media_type === "application/pdf" ? (
                preview.url ? (
                  <iframe
                    aria-label={`Preview of ${selected.filename}`}
                    src={preview.url}
                    title={selected.filename}
                  />
                ) : (
                  <div className="preview-placeholder" role="status">
                    <FileText size={30} />
                    <strong>
                      {preview.error ? "Preview unavailable" : "Loading secure preview…"}
                    </strong>
                  </div>
                )
              ) : (
                <div className="preview-placeholder">
                  <FileText size={36} />
                  <strong>Preview available after download</strong>
                  <a href={`/api/backend/api/v1/documents/${selected.id}/download`}>
                    Download original file
                  </a>
                </div>
              )}
            </div>
            <div className="preview-footer">
              <span>
                <span className="online-dot" /> Workspace-private
              </span>
              <span>
                {selected.status === "INDEXED"
                  ? `${selected.chunk_count ?? 0} sections indexed`
                  : selected.status.toLowerCase()}
              </span>
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}
