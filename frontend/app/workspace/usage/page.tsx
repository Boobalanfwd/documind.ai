"use client";

import { Activity, Bot, FileText, ShieldCheck, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { ErrorState, LoadingState } from "@/components/ui/async-state";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/features/auth/auth-provider";
import {
  api,
  type Conversation,
  type DocumentRecord,
  type UsageSummary,
} from "@/lib/api";

export default function UsagePage() {
  const { activeWorkspace } = useAuth();
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  const [chats, setChats] = useState<Conversation[]>([]);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setLoading(true);
    setFailed(false);
    void Promise.all([
      api<{ items: DocumentRecord[] }>("/documents?limit=100"),
      api<{ items: Conversation[] }>("/conversations?limit=100"),
      api<UsageSummary>("/usage"),
    ])
      .then(([documents, conversations, totals]) => {
        if (!alive) return;
        setDocs(documents.items);
        setChats(conversations.items);
        setUsage(totals);
      })
      .catch(() => {
        if (alive) setFailed(true);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [activeWorkspace?.id, attempt]);
  if (loading) return <LoadingState label="Loading usage…" />;
  if (failed)
    return (
      <ErrorState
        message="Usage data could not be loaded."
        retry={() => setAttempt((n) => n + 1)}
      />
    );
  const statuses = [
    "INDEXED",
    "QUEUED",
    "EXTRACTING",
    "CHUNKING",
    "EMBEDDING",
    "INDEXING",
    "FAILED",
  ] as const;
  return (
    <div className="page-content">
      <div className="page-heading">
        <div>
          <p className="eyebrow">WORKSPACE INSIGHTS</p>
          <h1>Usage</h1>
          <p className="muted">A simple view of document and conversation activity.</p>
        </div>
      </div>
      {failed && (
        <div className="inline-error" role="alert">
          Usage data could not be loaded. Refresh to try again.
        </div>
      )}
      <div className="stats-grid usage-stats">
        <Card className="stat-card">
          <div className="stat-icon teal">
            <FileText size={19} />
          </div>
          <p>Documents</p>
          <strong>{docs.length}</strong>
          <span>
            {docs.filter((item) => item.status === "INDEXED").length} indexed and
            searchable
          </span>
        </Card>
        <Card className="stat-card">
          <div className="stat-icon blue">
            <Bot size={19} />
          </div>
          <p>Conversations</p>
          <strong>{chats.length}</strong>
          <span>Saved in this workspace</span>
        </Card>
        <Card className="stat-card">
          <div className="stat-icon amber">
            <Activity size={19} />
          </div>
          <p>Documents to review</p>
          <strong>{docs.filter((item) => item.status === "FAILED").length}</strong>
          <span>Failed processing jobs</span>
        </Card>
      </div>
      <div className="usage-grid">
        <Card className="usage-card">
          <div className="card-heading">
            <div>
              <h2>Document processing</h2>
              <p>Current status across your library</p>
            </div>
            <Sparkles size={18} />
          </div>
          <div className="usage-bars">
            {statuses.map((status) => {
              const count = docs.filter((document) => document.status === status).length;
              return (
                <div className="usage-bar-row" key={status}>
                  <span>
                    {status === "INDEXED"
                      ? "Ready"
                      : status.charAt(0) + status.slice(1).toLowerCase()}
                  </span>
                  <div className="usage-track">
                    <span
                      style={{
                        width: `${docs.length ? Math.max((count / docs.length) * 100, count ? 4 : 0) : 0}%`,
                      }}
                    />
                  </div>
                  <strong>{count}</strong>
                </div>
              );
            })}
          </div>
        </Card>
        <Card className="usage-card usage-note">
          <span className="usage-note-icon">
            <ShieldCheck size={20} />
          </span>
          <h2>Built for grounded answers</h2>
          <p>
            Each response is checked against the documents you select. When the evidence
            is incomplete or conflicts, DocuMind tells you instead of filling in the gaps.
          </p>
          <div className="usage-note-footer">
            {usage ? (
              <>
                <strong>RAG usage</strong>
                <br />
                {usage.request_count} requests · {usage.input_tokens.toLocaleString()}{" "}
                input · {usage.output_tokens.toLocaleString()} output ·{" "}
                {usage.embedding_tokens.toLocaleString()} embedding tokens
                <br />
                Latency p50/p95/p99: {usage.p50_latency_ms ?? "—"}/
                {usage.p95_latency_ms ?? "—"}/{usage.p99_latency_ms ?? "—"} ms
                <br />
                Estimated cost:{" "}
                {usage.estimated_cost_usd == null
                  ? "not configured"
                  : `$${usage.estimated_cost_usd.toFixed(6)}`}
              </>
            ) : (
              "Workspace-scoped usage totals are unavailable."
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
