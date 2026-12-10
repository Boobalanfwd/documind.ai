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
  PanelRightClose,
  Plus,
  PanelLeft,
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
import Link from "next/link";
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

const MAX_SELECTED_SOURCES = 20;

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
  if (!activeWorkspace) return null;
  return <WorkspaceChat key={activeWorkspace.id} />;
}

function WorkspaceChat() {
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState("");
  const [messages, setMessages] = useState<ChatItem[]>([]);
  const [question, setQuestion] = useState("");
  const [answering, setAnswering] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [switching, setSwitching] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [historyCollapsed, setHistoryCollapsed] = useState(false);
  const [ratings, setRatings] = useState<Record<string, -1 | 1>>({});
  const [error, setError] = useState("");
  const [activeCitation, setActiveCitation] = useState<Citation | null>(null);
  const [copiedId, setCopiedId] = useState("");
  const [docsOpen, setDocsOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [sourceSearch, setSourceSearch] = useState("");
  const messageList = useRef<HTMLDivElement>(null);
  const busy = loading || switching || answering || loadFailed;
  const indexedDocuments = documents.filter((item) => item.status === "INDEXED");

  const loadConversation = useCallback(async (id: string) => {
    const chat = await api<Conversation & { messages: MessageRecord[] }>(
      `/conversations/${id}`,
    );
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
    setConversationId(id);
    setActiveCitation(null);
    setQuestion("");
    window.history.replaceState(null, "", `/workspace/chat?conversation=${id}`);
    setMessages(restored);
  }, []);

  const load = useCallback(async () => {
    const [docResult, chatResult] = await Promise.all([
      api<{ items: DocumentRecord[] }>("/documents?limit=100"),
      api<{ items: Conversation[] }>("/conversations?limit=100"),
    ]);
    setDocuments(docResult.items);
    setConversations(chatResult.items);
    const selected = new URLSearchParams(window.location.search).get("conversation");
    setSelectedIds(
      docResult.items
        .filter((item) => item.status === "INDEXED")
        .slice(0, 2)
        .map((item) => item.id),
    );
    if (selected && chatResult.items.some((item) => item.id === selected))
      await loadConversation(selected);
  }, [loadConversation]);

  useEffect(() => {
    setLoading(true);
    setLoadFailed(false);
    setError("");
    void load()
      .catch((reason: unknown) => {
        setLoadFailed(true);
        setError(errorMessage(reason));
      })
      .finally(() => setLoading(false));
  }, [load, loadAttempt]);
  useEffect(() => {
    const list = messageList.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages]);

  async function openConversation(id: string) {
    if (busy || id === conversationId) return;
    setSwitching(true);
    setError("");
    try {
      await loadConversation(id);
      setSidebarOpen(false);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setSwitching(false);
    }
  }

  function newConversation() {
    if (busy) return;
    setConversationId("");
    setMessages([]);
    setQuestion("");
    setActiveCitation(null);
    setSidebarOpen(false);
    setError("");
    window.history.replaceState(null, "", "/workspace/chat");
  }

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const prompt = question.trim();
    if (!prompt || busy) return;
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
      setConversations((items) =>
        items
          .map((item) =>
            item.id === currentConversation
              ? { ...item, updated_at: new Date().toISOString() }
              : item,
          )
          .sort((left, right) => right.updated_at.localeCompare(left.updated_at)),
      );
    } catch (reason) {
      setMessages((items) => items.filter((item) => !item.pending));
      setQuestion((draft) => draft || prompt);
      setError(errorMessage(reason));
    } finally {
      setAnswering(false);
    }
  }

  async function copyAnswer(message: ChatItem) {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopiedId(message.id);
      window.setTimeout(
        () => setCopiedId((current) => (current === message.id ? "" : current)),
        1600,
      );
    } catch {
      setError("Could not copy the answer.");
    }
  }

  async function feedback(message: ChatItem, rating: -1 | 1) {
    if (!message.messageId) return;
    try {
      await api<void>(`/messages/${message.messageId}/feedback`, {
        method: "POST",
        body: JSON.stringify({ rating }),
      });
      setRatings((current) => ({ ...current, [message.id]: rating }));
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  const visibleConversations = [...conversations]
    .sort((left, right) => right.updated_at.localeCompare(left.updated_at))
    .filter((item) =>
      (item.title || "New conversation").toLowerCase().includes(search.trim().toLowerCase()),
    );
  const visibleDocuments = indexedDocuments.filter((item) =>
    item.filename.toLowerCase().includes(sourceSearch.trim().toLowerCase()),
  );
  return (
    <div className="page-content chat-page">
      <div
        className={`chat-split ${activeCitation ? "with-source-preview" : ""} ${historyCollapsed ? "history-collapsed" : ""}`}
      >
        <button
          aria-controls="chat-history"
          aria-expanded={sidebarOpen}
          className="chat-sidebar-toggle"
          onClick={() => setSidebarOpen((open) => !open)}
          type="button"
        >
          <PanelLeft size={18} /> Chats and sources <ChevronDown size={16} />
        </button>
        <aside
          className={`chat-history ${sidebarOpen ? "chat-history-open" : ""}`}
          id="chat-history"
        >
          <div className="chat-history-header">
            <h2>Your chats</h2>
            <button
              aria-label="Collapse conversation history"
              className="icon-button history-collapse"
              onClick={() => setHistoryCollapsed(true)}
              type="button"
            >
              <PanelLeft size={17} />
            </button>
            <button
              aria-label="Start a new chat"
              className="icon-button"
              disabled={busy}
              onClick={newConversation}
              type="button"
            >
              <Plus size={17} />
            </button>
          </div>
          <button
            className="history-new-chat"
            disabled={busy}
            onClick={newConversation}
            type="button"
          >
            <Plus size={18} /> New chat
          </button>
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
            {visibleConversations.map((chat) => (
              <button
                aria-current={conversationId === chat.id ? "page" : undefined}
                className={conversationId === chat.id ? "selected" : ""}
                key={chat.id}
                disabled={busy}
                onClick={() => void openConversation(chat.id)}
                type="button"
              >
                <span className="history-item-copy">
                  <strong title={chat.title || "New conversation"}>
                    {chat.title || "New conversation"}
                  </strong>
                </span>
              </button>
            ))}
            {!loading && !visibleConversations.length && (
              <span className="muted history-empty">
                {conversations.length ? "No matching chats." : "No conversations yet."}
              </span>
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
                {selectedIds.length >= MAX_SELECTED_SOURCES && (
                  <p className="source-empty">You can select up to 20 sources.</p>
                )}
                <div className="source-list">
                  {visibleDocuments.map((document) => (
                    <label className="source-option" key={document.id}>
                      <input
                        checked={selectedIds.includes(document.id)}
                        disabled={
                          busy ||
                          (selectedIds.length >= MAX_SELECTED_SOURCES &&
                            !selectedIds.includes(document.id))
                        }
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
                  {!loading && visibleDocuments.length === 0 && (
                    <p className="source-empty">
                      {indexedDocuments.length ? (
                        "No matching documents."
                      ) : (
                        <>
                          No indexed files yet.{" "}
                          <Link href="/workspace/documents">Open Documents</Link>
                        </>
                      )}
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
              {historyCollapsed && (
                <button
                  aria-label="Show conversation history"
                  className="icon-button history-expand"
                  onClick={() => setHistoryCollapsed(false)}
                  type="button"
                >
                  <PanelLeft size={18} />
                </button>
              )}
              <span className="online-dot" />
              <span>
                Grounded in {selectedIds.length} selected{" "}
                {selectedIds.length === 1 ? "document" : "documents"}
              </span>
            </div>
            <span className="conversation-id">
              {conversations.find((chat) => chat.id === conversationId)?.title ||
                "New conversation"}
            </span>
          </div>
          {(error || loadFailed) && (
            <div className="chat-failure" role="alert">
              <CircleAlert size={20} aria-hidden="true" />
              <div>
                <strong>Something went wrong</strong>
                <span>{error || "Could not load your workspace."}</span>
              </div>
              {question && !answering && (
                <button
                  onClick={() => document.getElementById("question")?.focus()}
                  type="button"
                >
                  Review question
                </button>
              )}
              {loadFailed ? (
                <button onClick={() => setLoadAttempt((n) => n + 1)} type="button">
                  Try again
                </button>
              ) : (
                <button onClick={() => setError("")} type="button">
                  Dismiss
                </button>
              )}
            </div>
          )}
          <div
            aria-busy={loading || switching}
            className="message-list"
            ref={messageList}
          >
            {(loading || switching) && (
              <div className="chat-loading" role="status" aria-live="polite">
                <span className="chat-loading-mark">
                  <Bot size={25} />
                </span>
                <strong>
                  {switching ? "Opening conversation" : "Opening your workspace"}
                </strong>
                <span>Loading conversations and available documents…</span>
                <span className="loading-dots" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
              </div>
            )}
            {!loading && !loadFailed && !switching && messages.length === 0 && (
              <div className="chat-empty">
                <span className="chat-empty-icon">
                  <Bot size={26} />
                </span>
                <h2>
                  What can I help you understand?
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
                    <strong>DocuMind</strong>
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
                          aria-pressed={ratings[message.id] === 1}
                          disabled={!message.messageId}
                          onClick={() => void feedback(message, 1)}
                          type="button"
                        >
                          <ThumbsUp size={15} />
                        </button>
                        <button
                          aria-label="Unhelpful answer"
                          aria-pressed={ratings[message.id] === -1}
                          disabled={!message.messageId}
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
          </div>
          <form className="chat-composer" onSubmit={submitQuestion}>
            <label className="visually-hidden" htmlFor="question">
              Ask your documents
            </label>
            <textarea
              id="question"
              maxLength={6000}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (
                  event.key === "Enter" &&
                  !event.shiftKey &&
                  !event.nativeEvent.isComposing
                ) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder="Ask a question about your documents…"
              rows={2}
              value={question}
            />
            <div className="composer-footer">
              <button
                className="composer-sources"
                type="button"
                onClick={() => {
                  setDocsOpen(true);
                  setHistoryCollapsed(false);
                  setSidebarOpen(true);
                }}
              >
                <FileText size={16} /> {selectedIds.length} sources
              </button>
              <Button
                disabled={busy || !question.trim() || !selectedIds.length}
                aria-label="Send question"
                size="sm"
                type="submit"
                variant="primary"
              >
                {answering ? (
                  <LoaderCircle className="spin" size={15} />
                ) : (
                  <ArrowUp size={16} />
                )}
              </Button>
            </div>
          </form>
          <p className="chat-disclaimer">
            DocuMind can make mistakes. Check the cited sources.
          </p>
        </section>
        {activeCitation && (
          <aside aria-label="Source preview" className="source-preview">
            <div className="source-preview-header">
              <h2 title={activeCitation.filename}>{activeCitation.filename}</h2>
              <button
                aria-label="Close source preview"
                className="icon-button"
                onClick={() => setActiveCitation(null)}
                type="button"
              >
                <PanelRightClose size={17} />
              </button>
            </div>
            {activeCitation.page_number && (
              <>
                <div className="source-location">
                  <FileText size={15} />
                  Page {activeCitation.page_number}
                </div>
                <SourceDocumentPreview citation={activeCitation} />
              </>
            )}
            <div className="evidence-card">
              <div>
                <ShieldCheck size={15} />
                <strong>Source evidence</strong>
              </div>
              <p>{activeCitation.text ?? "No excerpt available for this citation."}</p>
              {activeCitation.page_number && (
                <a
                  href={`/api/backend/api/v1/documents/${activeCitation.document_id}/download#page=${activeCitation.page_number}`}
                  rel="noreferrer"
                  target="_blank"
                >
                  Open source at page {activeCitation.page_number} <ArrowDown size={13} />
                </a>
              )}
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
