"use client";

import {
  ArrowDown,
  ArrowUp,
  Bot,
  Check,
  ChevronDown,
  Copy,
  CircleAlert,
  FileText,
  LoaderCircle,
  MessageSquarePlus,
  PanelRightClose,
  Plus,
  Search,
  ShieldCheck,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
} from "react";
import { Button } from "@/components/ui/button";
import { AnswerStatusBanner } from "@/components/chat/answer-status";
import { useAuth } from "@/features/auth/auth-provider";
import { usePdfPreview } from "@/features/documents/use-pdf-preview";
import {
  api,
  errorMessage,
  streamAnswer,
  type Answer,
  type Citation,
  type Conversation,
  type DocumentRecord,
  type MessageRecord,
} from "@/lib/api";

type ChatItem = {
  id: string;
  role: "user" | "assistant";
  content: string;
  status?: Answer["status"];
  citations: Citation[];
  messageId?: string;
  pending?: boolean;
};
function linkedCitation(citation: Citation, onSelect: (citation: Citation) => void) {
  const location = citation.page_number ? ` · page ${citation.page_number}` : "";
  return (
    <button
      className="citation-link"
      key={`${citation.document_id}-${citation.chunk_id}`}
      onClick={() => onSelect(citation)}
      type="button"
    >
      <FileText size={14} />
      <span>
        {citation.filename}
        {location}
      </span>
      <ArrowDown size={13} />
    </button>
  );
}

function fromMessage(message: MessageRecord): ChatItem {
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    status: message.status ?? undefined,
    citations: [],
    messageId: message.id,
  };
}

function sourceHighlight(location: Citation["location"]): CSSProperties | null {
  if (!location) return null;
  const box = location.bbox ?? location.bounding_box;
  let coordinates: number[] | null = null;
  if (
    Array.isArray(box) &&
    box.length === 4 &&
    box.every((value) => typeof value === "number")
  ) {
    coordinates = box as number[];
  } else if (box && typeof box === "object") {
    const candidate = box as Record<string, unknown>;
    const values = [
      candidate.x0 ?? candidate.left,
      candidate.y0 ?? candidate.top,
      candidate.x1 ?? candidate.right,
      candidate.y1 ?? candidate.bottom,
    ];
    if (values.every((value) => typeof value === "number"))
      coordinates = values as number[];
  }
  if (!coordinates) return null;
  const [x0, y0, x1, y1] = coordinates;
  const pageSize = location.page_size as { width?: number; height?: number } | undefined;
  const width =
    typeof location.page_width === "number" ? location.page_width : pageSize?.width;
  const height =
    typeof location.page_height === "number" ? location.page_height : pageSize?.height;
  const normalized = coordinates.every((value) => value >= 0 && value <= 1);
  if (!normalized && (!width || !height)) return null;
  const left = normalized ? x0 * 100 : (x0 / width!) * 100;
  const top = normalized ? y0 * 100 : (y0 / height!) * 100;
  const boxWidth = normalized ? (x1 - x0) * 100 : ((x1 - x0) / width!) * 100;
  const boxHeight = normalized ? (y1 - y0) * 100 : ((y1 - y0) / height!) * 100;
  if (
    [left, top, boxWidth, boxHeight].some(
      (value) => !Number.isFinite(value) || value < 0 || value > 100,
    )
  )
    return null;
  return {
    left: `${left}%`,
    top: `${top}%`,
    width: `${boxWidth}%`,
    height: `${boxHeight}%`,
  };
}

function SourceDocumentPreview({ citation }: { citation: Citation }) {
  const bounds = sourceHighlight(citation.location);
  const preview = usePdfPreview(citation.document_id, citation.page_number ?? 1);
  return (
    <div className="source-document-preview">
      {preview.url ? (
        <iframe
          aria-label={`Page ${citation.page_number} of ${citation.filename}`}
          src={preview.url}
          title={`Source: ${citation.filename}`}
        />
      ) : (
        <div className="source-preview-loading" role="status">
          {preview.error ? "Source preview unavailable" : "Loading source page…"}
        </div>
      )}
      {bounds && (
        <div
          aria-label="Cited source coordinates"
          className="source-highlight"
          style={bounds}
        />
      )}
    </div>
  );
}

export default function ChatPage() {
  const { activeWorkspace } = useAuth();
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState("");
  const [messages, setMessages] = useState<ChatItem[]>([]);
  const [question, setQuestion] = useState("");
  const [answering, setAnswering] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [activeCitation, setActiveCitation] = useState<Citation | null>(null);
  const [copiedId, setCopiedId] = useState("");
  const [docsOpen, setDocsOpen] = useState(true);
  const [search, setSearch] = useState("");
  const [sourceSearch, setSourceSearch] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const indexedDocuments = documents.filter((item) => item.status === "INDEXED");

  const load = useCallback(async () => {
    const [docResult, chatResult] = await Promise.all([
      api<{ items: DocumentRecord[] }>("/documents?limit=100"),
      api<{ items: Conversation[] }>("/conversations?limit=100"),
    ]);
    setDocuments(docResult.items);
    setConversations(chatResult.items);
    const selected = new URLSearchParams(window.location.search).get("conversation");
    if (selected && chatResult.items.some((item) => item.id === selected))
      await loadConversation(selected);
    else if (!selected && docResult.items.some((item) => item.status === "INDEXED")) {
      setSelectedIds(
        docResult.items
          .filter((item) => item.status === "INDEXED")
          .slice(0, 2)
          .map((item) => item.id),
      );
    }
  }, []);

  const loadConversation = useCallback(async (id: string) => {
    const chat = await api<Conversation & { messages: MessageRecord[] }>(
      `/conversations/${id}`,
    );
    setConversationId(id);
    window.history.replaceState(null, "", `/workspace/chat?conversation=${id}`);
    const restored = chat.messages.map(fromMessage);
    const citations = await Promise.all(
      chat.messages.flatMap((message, index) =>
        (message.citations ?? []).map(async (item) => {
          try {
            const citation = await api<Citation>(`/rag/citations/${item.citation_id}`);
            const savedPage = Number(citation.location?.page_number);
            const pageNumber =
              citation.page_number ??
              (Number.isFinite(savedPage) && savedPage > 0 ? savedPage : null);
            return { index, citation: { ...citation, page_number: pageNumber } };
          } catch {
            return null;
          }
        }),
      ),
    );
    for (const resolved of citations)
      if (resolved) restored[resolved.index].citations.push(resolved.citation);
    setMessages(restored);
  }, []);

  useEffect(() => {
    setLoading(true);
    void load()
      .catch((reason: unknown) => setError(errorMessage(reason)))
      .finally(() => setLoading(false));
  }, [load, activeWorkspace?.id]);
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function newConversation() {
    try {
      const created = await api<Conversation>("/conversations", {
        method: "POST",
        body: JSON.stringify({ title: "New conversation" }),
      });
      setConversations((items) => [created, ...items]);
      setConversationId(created.id);
      setMessages([]);
      setError("");
      window.history.replaceState(null, "", `/workspace/chat?conversation=${created.id}`);
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const prompt = question.trim();
    if (!prompt || answering) return;
    if (!selectedIds.length) {
      setError("Select at least one indexed document to ask a question.");
      return;
    }
    setError("");
    setQuestion("");
    setAnswering(true);
    try {
      let currentConversation = conversationId;
      if (!currentConversation) {
        const created = await api<Conversation>("/conversations", {
          method: "POST",
          body: JSON.stringify({ title: prompt.slice(0, 100) }),
        });
        currentConversation = created.id;
        setConversationId(created.id);
        setConversations((items) => [created, ...items]);
        window.history.replaceState(
          null,
          "",
          `/workspace/chat?conversation=${created.id}`,
        );
      }
      const userTurn: ChatItem = {
        id: crypto.randomUUID(),
        role: "user",
        content: prompt,
        citations: [],
      };
      const pending: ChatItem = {
        id: crypto.randomUUID(),
        role: "assistant",
        content: "",
        citations: [],
        pending: true,
      };
      setMessages((items) => [...items, userTurn, pending]);
      await streamAnswer(
        {
          question: prompt,
          document_ids: selectedIds,
          conversation_id: currentConversation,
        },
        (result) => {
          const item: ChatItem = {
            id: result.message_id ?? crypto.randomUUID(),
            role: "assistant",
            content: result.answer,
            status: result.status ?? "ANSWERED",
            citations: result.citations,
            messageId: result.message_id ?? undefined,
          };
          setMessages((items) => [...items.filter((entry) => !entry.pending), item]);
        },
      );
      const latest = await api<{ items: Conversation[] }>("/conversations?limit=100");
      setConversations(latest.items);
    } catch (reason) {
      setMessages((items) => items.filter((item) => !item.pending));
      setQuestion(prompt);
      setError(errorMessage(reason));
    } finally {
      setAnswering(false);
    }
  }

  async function copyAnswer(message: ChatItem) {
    await navigator.clipboard.writeText(message.content);
    setCopiedId(message.id);
    window.setTimeout(() => setCopiedId(""), 1600);
  }

  async function feedback(message: ChatItem, rating: -1 | 1) {
    if (!message.messageId) return;
    try {
      await api<void>(`/messages/${message.messageId}/feedback`, {
        method: "POST",
        body: JSON.stringify({ rating }),
      });
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  const visibleDocuments = indexedDocuments.filter((item) =>
    item.filename.toLowerCase().includes(sourceSearch.toLowerCase()),
  );
  return (
    <div className="page-content chat-page">
      <div className="page-heading chat-heading">
        <div>
          <p className="eyebrow">DOCUMENT-GROUNDED AI</p>
          <h1>AI workspace</h1>
          <p className="muted">
            Ask questions and inspect the sources behind each answer.
          </p>
        </div>
        <Button onClick={() => void newConversation()} variant="secondary">
          <MessageSquarePlus size={17} /> New chat
        </Button>
      </div>
      <div className={`chat-split ${activeCitation ? "with-source-preview" : ""}`}>
        <aside className="chat-history">
          <div className="chat-history-header">
            <div>
              <p className="eyebrow">ACTIVITY</p>
              <h2>Conversation history</h2>
            </div>
            <button
              aria-label="Start a new chat"
              className="icon-button"
              onClick={() => void newConversation()}
              type="button"
            >
              <Plus size={17} />
            </button>
          </div>
          <label className="search-field history-search">
            <Search size={15} />
            <input
              aria-label="Search conversation history"
              placeholder="Search chats"
              onChange={(event) => setSearch(event.target.value)}
              value={search}
            />
          </label>
          <div className="history-list">
            {conversations
              .filter((item) => item.title.toLowerCase().includes(search.toLowerCase()))
              .map((chat) => (
                <button
                  aria-current={conversationId === chat.id ? "page" : undefined}
                  className={conversationId === chat.id ? "selected" : ""}
                  key={chat.id}
                  onClick={() =>
                    void loadConversation(chat.id).catch((reason: unknown) =>
                      setError(errorMessage(reason)),
                    )
                  }
                  type="button"
                >
                  <span>
                    <MessageSquarePlus size={15} />
                  </span>
                  <span className="history-item-copy">
                    <strong>{chat.title || "New conversation"}</strong>
                    <small>{new Date(chat.updated_at).toLocaleDateString()}</small>
                  </span>
                </button>
              ))}
            {!conversations.length && (
              <span className="muted history-empty">No conversations yet.</span>
            )}
          </div>
          <div className="source-picker">
            <button
              aria-expanded={docsOpen}
              className="source-picker-title"
              onClick={() => setDocsOpen(!docsOpen)}
              type="button"
            >
              <span>
                <FileText size={16} /> Sources <b>{selectedIds.length}</b>
              </span>
              <ChevronDown className={docsOpen ? "" : "rotated"} size={16} />
            </button>
            {docsOpen && (
              <>
                <label className="search-field source-search">
                  <Search size={14} />
                  <input
                    aria-label="Search source documents"
                    placeholder="Find a document"
                    onChange={(event) => setSourceSearch(event.target.value)}
                    value={sourceSearch}
                  />
                </label>
                <div className="source-list">
                  {visibleDocuments.map((document) => (
                    <label className="source-option" key={document.id}>
                      <input
                        checked={selectedIds.includes(document.id)}
                        onChange={(event) =>
                          setSelectedIds((ids) =>
                            event.target.checked
                              ? [...ids, document.id]
                              : ids.filter((id) => id !== document.id),
                          )
                        }
                        type="checkbox"
                      />
                      <span className="file-icon">
                        <FileText size={14} />
                      </span>
                      <span>
                        <strong>{document.filename}</strong>
                        <small>{document.chunk_count ?? 0} sections</small>
                      </span>
                    </label>
                  ))}
                  {visibleDocuments.length === 0 && (
                    <p className="source-empty">
                      No indexed files yet. Add them from Documents.
                    </p>
                  )}
                </div>
              </>
            )}
          </div>
        </aside>
        <section aria-label="AI conversation" className="chat-panel">
          <div className="conversation-topline">
            <div>
              <span className="online-dot" />
              <span>
                Grounded in {selectedIds.length} selected{" "}
                {selectedIds.length === 1 ? "document" : "documents"}
              </span>
            </div>
            <span className="conversation-id">
              {conversationId ? "Saved conversation" : "New conversation"}
            </span>
          </div>
          {error && (
            <div className="chat-failure" role="alert">
              <CircleAlert size={20} aria-hidden="true" />
              <div>
                <strong>Something went wrong</strong>
                <span>{error}</span>
              </div>
              {question && !answering && (
                <button
                  onClick={() => document.getElementById("question")?.focus()}
                  type="button"
                >
                  Review question
                </button>
              )}
              <button onClick={() => setError("")} type="button">
                Dismiss
              </button>
            </div>
          )}
          <div className="message-list">
            {loading && (
              <div className="chat-loading" role="status" aria-live="polite">
                <span className="chat-loading-mark">
                  <Bot size={25} />
                </span>
                <strong>Opening your workspace</strong>
                <span>Loading conversations and available documents…</span>
                <span className="loading-dots" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
              </div>
            )}
            {!loading && messages.length === 0 && (
              <div className="chat-empty">
                <span className="chat-empty-icon">
                  <Bot size={26} />
                </span>
                <p className="eyebrow">A BETTER WAY TO FIND IT</p>
                <h2>
                  What would you like
                  <br />
                  to understand?
                </h2>
                <p>
                  Choose one or more indexed documents, then ask a question. Answers
                  include evidence links when the source supports them.
                </p>
                <div className="suggestion-chips">
                  <button
                    onClick={() => setQuestion("What are the key requirements?")}
                    type="button"
                  >
                    What are the key requirements?
                  </button>
                  <button
                    onClick={() => setQuestion("Summarize the main points")}
                    type="button"
                  >
                    Summarize the main points
                  </button>
                </div>
              </div>
            )}
            {messages.map((message) =>
              message.role === "user" ? (
                <div className="user-message" key={message.id}>
                  <div className="user-bubble">{message.content}</div>
                </div>
              ) : (
                <article className="assistant-message" key={message.id}>
                  <div className="assistant-avatar">
                    <span className="brand-mark">D</span>
                    <strong>AI Assistant</strong>
                    <span className="answer-label">ANSWER</span>
                  </div>
                  {message.pending ? (
                    <div className="chat-thinking" role="status" aria-live="polite">
                      <span className="loading-dots" aria-hidden="true">
                        <i />
                        <i />
                        <i />
                      </span>
                      <div>
                        <strong>Reviewing your sources</strong>
                        <span>Finding relevant passages and checking the answer…</span>
                      </div>
                    </div>
                  ) : (
                    <>
                      <AnswerStatusBanner status={message.status ?? "ANSWERED"} />
                      <div className="answer-content">
                        {message.content ||
                          "The selected sources do not provide enough evidence to answer this question."}
                      </div>
                      {message.citations.length > 0 && (
                        <div className="answer-sources">
                          <strong>Sources</strong>
                          <div>
                            {message.citations.map((citation) =>
                              linkedCitation(citation, setActiveCitation),
                            )}
                          </div>
                        </div>
                      )}
                      <div className="answer-actions">
                        <button onClick={() => void copyAnswer(message)} type="button">
                          {copiedId === message.id ? (
                            <Check size={15} />
                          ) : (
                            <Copy size={15} />
                          )}
                          {copiedId === message.id ? "Copied" : "Copy"}
                        </button>
                        <span className="action-divider" />
                        <button
                          aria-label="Helpful answer"
                          onClick={() => void feedback(message, 1)}
                          type="button"
                        >
                          <ThumbsUp size={15} />
                        </button>
                        <button
                          aria-label="Unhelpful answer"
                          onClick={() => void feedback(message, -1)}
                          type="button"
                        >
                          <ThumbsDown size={15} />
                        </button>
                      </div>
                    </>
                  )}
                </article>
              ),
            )}
            <div ref={bottom} />
          </div>
          <form className="chat-composer" onSubmit={submitQuestion}>
            <label className="visually-hidden" htmlFor="question">
              Ask your documents
            </label>
            <textarea
              id="question"
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder="Ask a question about your documents…"
              rows={2}
              value={question}
            />
            <div className="composer-footer">
              <span>
                <ShieldCheck size={14} /> Answers are checked against selected sources
              </span>
              <Button
                disabled={answering || !question.trim()}
                size="sm"
                type="submit"
                variant="primary"
              >
                {answering ? (
                  <LoaderCircle className="spin" size={15} />
                ) : (
                  <ArrowUp size={16} />
                )}{" "}
                Ask
              </Button>
            </div>
          </form>
        </section>
        {activeCitation && (
          <aside className="source-preview">
            <div className="source-preview-header">
              <div>
                <p className="eyebrow">SOURCE PREVIEW</p>
                <h2>{activeCitation?.filename ?? "Your document"}</h2>
              </div>
              {activeCitation && (
                <button
                  aria-label="Close source preview"
                  className="icon-button"
                  onClick={() => setActiveCitation(null)}
                  type="button"
                >
                  <PanelRightClose size={17} />
                </button>
              )}
            </div>
            {activeCitation ? (
              <>
                <div className="source-location">
                  <FileText size={15} />
                  {activeCitation.page_number
                    ? `Page ${activeCitation.page_number}`
                    : "Source passage"}
                  <span>·</span>
                  {activeCitation.document_id.slice(0, 8)}
                </div>
                {activeCitation.page_number ? (
                  <SourceDocumentPreview citation={activeCitation} />
                ) : (
                  <div className="evidence-preview">{activeCitation.text}</div>
                )}
                <div className="evidence-card">
                  <div>
                    <ShieldCheck size={15} />
                    <strong>Source evidence</strong>
                  </div>
                  <p>
                    {activeCitation.text ??
                      "Evidence is saved with the cited answer. Open the document to review this location."}
                  </p>
                  {activeCitation.page_number && (
                    <a
                      href={`/api/backend/api/v1/documents/${activeCitation.document_id}/download#page=${activeCitation.page_number}`}
                      rel="noreferrer"
                      target="_blank"
                    >
                      Open source at page {activeCitation.page_number}{" "}
                      <ArrowDown size={13} />
                    </a>
                  )}
                </div>
                <div className="preview-note">
                  A coordinate highlight appears when the source metadata includes a page
                  bounding box.
                </div>
              </>
            ) : (
              <div className="preview-empty">
                <span>
                  <FileText size={24} />
                </span>
                <strong>Evidence appears here</strong>
                <p>
                  Select a source citation in an answer to preview the matching document
                  page and passage.
                </p>
              </div>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}
