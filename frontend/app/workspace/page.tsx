"use client";

import Link from "next/link";
import { ArrowRight, Bot, Clock3, FileText, UploadCloud } from "lucide-react";
import { useEffect, useState } from "react";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { Card } from "@/components/ui/card";
import { StatusPill } from "@/components/documents/status-pill";
import { useAuth } from "@/features/auth/auth-provider";
import { api, errorMessage, type Conversation, type DocumentRecord } from "@/lib/api";

export default function WorkspaceHome() {
  const { user, activeWorkspace } = useAuth();
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError("");
    void Promise.all([
      api<{ items: DocumentRecord[] }>("/documents?limit=100"),
      api<{ items: Conversation[] }>("/conversations?limit=5"),
    ])
      .then(([docs, chats]) => {
        if (!alive) return;
        setDocuments(docs.items);
        setConversations(chats.items);
      })
      .catch((reason: unknown) => {
        if (alive) setError(errorMessage(reason));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [activeWorkspace?.id, attempt]);
  if (loading) return <LoadingState label="Loading overview…" />;
  if (error) return <ErrorState message={error} retry={() => setAttempt((n) => n + 1)} />;
  const indexed = documents.filter((item) => item.status === "INDEXED").length;
  return (
    <div className="page-content">
      <div className="page-heading">
        <div>
          <p className="eyebrow">YOUR KNOWLEDGE, IN ONE PLACE</p>
          <h1>Good to see you, {user?.email.split("@")[0]}</h1>
          <p className="muted">A clear view of what your workspace knows.</p>
        </div>
        <Link className="button button-primary" href="/workspace/documents">
          <UploadCloud size={17} /> Add documents
        </Link>
      </div>
      {error && (
        <div className="inline-error" role="alert">
          {error}{" "}
          <button onClick={() => location.reload()} type="button">
            Retry
          </button>
        </div>
      )}
      <div className="stats-grid">
        <Card className="stat-card">
          <div className="stat-icon teal">
            <FileText size={19} />
          </div>
          <p>Documents</p>
          <strong>{documents.length}</strong>
          <span>{indexed} ready to search</span>
        </Card>
        <Card className="stat-card">
          <div className="stat-icon blue">
            <Bot size={19} />
          </div>
          <p>Conversations</p>
          <strong>{conversations.length}</strong>
          <span>Recent saved chats</span>
        </Card>
        <Card className="stat-card">
          <div className="stat-icon amber">
            <Clock3 size={19} />
          </div>
          <p>In progress</p>
          <strong>
            {
              documents.filter(
                (item) => !["INDEXED", "FAILED", "DELETING"].includes(item.status),
              ).length
            }
          </strong>
          <span>Documents being prepared</span>
        </Card>
      </div>
      <div className="dashboard-grid">
        <Card className="welcome-card">
          <span className="welcome-glow" />
          <div className="welcome-content">
            <span className="welcome-icon">
              <Bot size={21} />
            </span>
            <p className="eyebrow">ASK YOUR DOCUMENTS</p>
            <h2>
              Find the answer,
              <br />
              with the source to prove it.
            </h2>
            <p>
              Choose a few documents and ask a question. DocuMind will show the evidence
              behind every supported answer.
            </p>
            <Link className="button button-primary" href="/workspace/chat">
              Open AI workspace <ArrowRight size={16} />
            </Link>
          </div>
          <div className="welcome-art">
            <span className="art-file">
              <FileText size={42} />
            </span>
            <span className="art-orbit one" />
            <span className="art-orbit two" />
            <span className="art-spark">✳</span>
          </div>
        </Card>
        <Card className="recent-card">
          <div className="card-heading">
            <div>
              <h2>Recent documents</h2>
              <p>Files from your workspace</p>
            </div>
            <Link href="/workspace/documents">
              View all <ArrowRight size={14} />
            </Link>
          </div>
          {documents.slice(0, 4).map((document) => (
            <div className="recent-document" key={document.id}>
              <span className="file-icon">
                <FileText size={17} />
              </span>
              <div>
                <strong>{document.filename}</strong>
                <small>
                  {document.status.toLowerCase()} ·{" "}
                  {Math.max(0, Math.round(document.byte_size / 1024))} KB
                </small>
              </div>
              <StatusPill status={document.status} />
            </div>
          ))}
          {documents.length === 0 && (
            <div className="empty-state small-empty">
              <span className="empty-icon">
                <UploadCloud size={21} />
              </span>
              <strong>No documents yet</strong>
              <span>Add a PDF or text file to start asking questions.</span>
              <Link href="/workspace/documents">Upload a document</Link>
            </div>
          )}
        </Card>
      </div>
      <Card className="recent-conversations">
        <div className="card-heading">
          <div>
            <h2>Recent conversations</h2>
            <p>Your questions, saved automatically</p>
          </div>
          <Link href="/workspace/chat">
            Open chat <ArrowRight size={14} />
          </Link>
        </div>
        {conversations.length ? (
          conversations.map((conversation) => (
            <Link
              className="conversation-row"
              href={`/workspace/chat?conversation=${conversation.id}`}
              key={conversation.id}
            >
              <span className="conversation-icon">
                <Bot size={17} />
              </span>
              <strong>{conversation.title || "New conversation"}</strong>
              <time>{new Date(conversation.updated_at).toLocaleDateString()}</time>
              <ArrowRight size={15} />
            </Link>
          ))
        ) : (
          <p className="muted empty-inline">
            Your saved conversations will show up here.
          </p>
        )}
      </Card>
    </div>
  );
}
