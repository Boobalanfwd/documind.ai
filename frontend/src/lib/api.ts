export type ApiError = { error?: { code?: string; request_id?: string } };

export type User = { id: string; email: string; is_active: boolean };
export type Workspace = { id: string; name: string; role?: string };
export type DocumentStatus =
  | "UPLOADED"
  | "QUEUED"
  | "EXTRACTING"
  | "CHUNKING"
  | "EMBEDDING"
  | "INDEXING"
  | "INDEXED"
  | "FAILED"
  | "DELETING";
export type DocumentRecord = {
  id: string;
  filename: string;
  media_type: string;
  byte_size: number;
  sha256: string;
  status: DocumentStatus;
  progress: number;
  error_code?: string | null;
  chunk_count?: number | null;
  created_at: string;
};
export type Citation = {
  citation_id?: string | null;
  document_id: string;
  chunk_id: string;
  filename: string;
  page_number?: number | null;
  location?: Record<string, unknown> | null;
  text?: string;
};
export type Claim = { text: string; citations: Citation[] };
export type AnswerStatus =
  | "ANSWERED"
  | "PARTIALLY_ANSWERED"
  | "INSUFFICIENT_EVIDENCE"
  | "CONFLICTING_EVIDENCE"
  | "VALIDATION_FAILED";
export type Answer = {
  answer: string;
  status: AnswerStatus;
  abstained: boolean;
  conversation_id?: string | null;
  message_id?: string | null;
  claims: Claim[];
  citations: Citation[];
};
export type MessageRecord = {
  id: string;
  role: "user" | "assistant";
  content: string;
  status?: AnswerStatus | null;
  citations?: Array<{ citation_id: string; document_id: string; chunk_id: string }>;
  created_at: string;
};
export type Conversation = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages?: MessageRecord[];
};
export type UsageSummary = {
  request_count: number;
  input_tokens: number;
  output_tokens: number;
  embedding_tokens: number;
  estimated_cost_usd: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  p99_latency_ms: number | null;
};

const API_ROOT = "/api/backend/api/v1";

async function wait(ms: number) {
  await new Promise((resolve) => setTimeout(resolve, ms));
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const retryable = method === "GET" || method === "HEAD";
  let lastError: unknown;
  for (let attempt = 0; attempt < (retryable ? 3 : 1); attempt += 1) {
    try {
      const response = await fetch(`${API_ROOT}${path}`, {
        ...init,
        credentials: "same-origin",
        headers: {
          ...(init.body instanceof FormData
            ? {}
            : { "content-type": "application/json" }),
          ...init.headers,
        },
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}) as ApiError);
        const code =
          (body as ApiError).error?.code ?? `request_failed_${response.status}`;
        throw new Error(code);
      }
      if (response.status === 204) return undefined as T;
      return (await response.json()) as T;
    } catch (error) {
      lastError = error;
      if (!retryable || attempt === 2 || !(error instanceof TypeError)) {
        throw error;
      }
      await wait(250 * 2 ** attempt);
    }
  }
  throw lastError instanceof Error ? lastError : new Error("request_failed");
}

export async function setWorkspace(workspaceId: string): Promise<void> {
  const response = await fetch("/api/session/workspace", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ workspace_id: workspaceId }),
    credentials: "same-origin",
  });
  if (!response.ok) throw new Error("workspace_selection_failed");
}

export async function streamAnswer(
  body: { question: string; document_ids: string[]; conversation_id: string },
  onAnswer: (answer: Answer) => void,
  signal?: AbortSignal,
): Promise<void> {
  // This POST persists a message; replaying it after a broken stream could duplicate answers.
  // The client consumes the complete validation event once and exposes a manual retry on error.
  const response = await fetch(`${API_ROOT}/rag/answer/stream`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok || !response.body) {
    const payload = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(payload.error?.code ?? `answer_request_failed_${response.status}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const events = buffer.split(/\r?\n\r?\n/);
    buffer = events.pop() ?? "";
    for (const event of events) {
      const data = event
        .split("\n")
        .find((line) => line.startsWith("data: "))
        ?.slice(6);
      if (data && /^event: answer\r?\n/.test(event)) {
        onAnswer(JSON.parse(data) as Answer);
        await reader.cancel().catch(() => undefined);
        return;
      }
    }
  }
  throw new Error("answer_stream_interrupted");
}

export function errorMessage(error: unknown): string {
  const code = error instanceof Error ? error.message : "unknown_error";
  const messages: Record<string, string> = {
    backend_unavailable: "The server is temporarily unavailable. Please try again shortly.",
    vector_store_search_failed:
      "Document search is temporarily unavailable. Please try again.",
    vector_store_scroll_failed:
      "Document search could not be completed. Please try again.",
    vector_store_unavailable:
      "Document search is temporarily unavailable. Please try again.",
    provider_rate_limited: "The AI provider is busy. Please try again shortly.",
    invalid_credentials: "Incorrect email or password.",
    answer_stream_interrupted:
      "The connection ended before an answer arrived. Check the chat before sending your question again.",
    incomplete_response:
      "The AI provider stopped before completing the answer. Try a more focused question.",
    provider_unavailable: "The AI provider is temporarily unavailable. Please try again shortly.",
    provider_timeout: "The AI provider took too long to respond. Please try again.",
    authentication_required: "Please sign in to continue.",
    provider_quota_exhausted:
      "Processing is blocked because the embedding API has no remaining credits. Restore API credits, then retry this document.",
    provider_authentication:
      "The embedding API rejected the configured key. Update the server API key before retrying.",
    object_storage_read_failed:
      "The stored file could not be read. Upload the original file again to restore it.",
    object_storage_write_failed:
      "The file could not be saved. Check the storage service and upload it again.",
    docling_extra_required:
      "This file needs the optional document parser/OCR package installed on the server.",
    document_not_found: "This document is no longer available in this workspace.",
    document_not_indexed:
      "This document is still processing. Try again when indexing is complete.",
    embedding_provider_not_configured:
      "Document processing is not configured. Add an embedding API key to the server environment and restart DocuMind.",
    rate_limit_exceeded: "Too many requests. Please wait a moment and try again.",
    rate_limiter_unavailable:
      "The service is temporarily unavailable. Try again shortly.",
    insufficient_evidence:
      "The selected sources do not contain enough information to answer that.",
    workspace_not_found: "You no longer have access to this workspace.",
  };
  return messages[code] ?? code.replaceAll("_", " ");
}
