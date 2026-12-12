"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  Bot,
  FileText,
  LayoutDashboard,
  LogOut,
  Settings2,
  PanelLeft,
  Plus,
  Search,
  Trash2,
  LoaderCircle,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useAuth } from "@/features/auth/auth-provider";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { AlertDialog } from "@/components/ui/alert-dialog";
import { toast } from "@/components/ui/toaster";
import { Button } from "@/components/ui/button";
import { api, errorMessage, type Conversation } from "@/lib/api";

const links = [
  { href: "/workspace", label: "Overview", icon: LayoutDashboard },
  { href: "/workspace/documents", label: "Documents", icon: FileText },
  { href: "/workspace/chat", label: "AI workspace", icon: Bot },
  { href: "/workspace/usage", label: "Usage", icon: Activity },
  { href: "/workspace/settings", label: "Settings", icon: Settings2 },
];

export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const isChat = pathname === "/workspace/chat";
  const { user, activeWorkspace, signOut } = useAuth();
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState("");
  const [confirmChat, setConfirmChat] = useState<Conversation | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [chats, setChats] = useState<Conversation[]>([]);
  const [selectedChat, setSelectedChat] = useState("");
  const [chatBusy, setChatBusy] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState("");
  const [historyAttempt, setHistoryAttempt] = useState(0);
  const [search, setSearch] = useState("");

  useEffect(() => {
    function sync(event: Event) {
      const state = (event as CustomEvent<{
        conversations: Conversation[];
        conversationId: string;
        busy: boolean;
        loading: boolean;
        loadFailed: boolean;
      }>).detail;
      setChats(state.conversations);
      setSelectedChat(state.conversationId);
      setChatBusy(state.busy);
      setHistoryLoading(state.loading);
      setHistoryError(state.loadFailed ? "Could not load chats." : "");
    }
    window.addEventListener("documind:chat-state", sync);
    return () => window.removeEventListener("documind:chat-state", sync);
  }, []);

  useEffect(() => {
    if (isChat) return;
    let alive = true;
    setChatBusy(false);
    setHistoryLoading(true);
    setHistoryError("");
    setSelectedChat("");
    void api<{ items: Conversation[] }>("/conversations?limit=100")
      .then((result) => {
        if (alive) setChats(result.items);
      })
      .catch((reason: unknown) => {
        if (alive) setHistoryError(errorMessage(reason));
      })
      .finally(() => {
        if (alive) setHistoryLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [activeWorkspace?.id, isChat, historyAttempt]);

  function navigateChat(id = "") {
    if (deleting || (isChat && chatBusy)) return;
    setMobileOpen(false);
    if (isChat) {
      window.dispatchEvent(new CustomEvent("documind:chat-navigate", { detail: id }));
    } else {
      router.push(id ? `/workspace/chat?conversation=${id}` : "/workspace/chat");
    }
  }

  async function deleteChat(chat: Conversation) {
    if (deleting || (isChat && chatBusy)) return;
    setDeleting(chat.id);
    setError("");
    try {
      await api<void>(`/conversations/${chat.id}`, { method: "DELETE" });
      setChats((items) => items.filter((item) => item.id !== chat.id));
      setConfirmChat(null);
      toast("success", "Conversation deleted.");
      window.dispatchEvent(new CustomEvent("documind:chat-deleted", { detail: chat.id }));
    } catch (reason) {
      setError(errorMessage(reason));
      setConfirmChat(null);
      toast("error", errorMessage(reason));
    } finally {
      setDeleting("");
    }
  }

  const visibleChats = [...chats]
    .sort((left, right) => right.updated_at.localeCompare(left.updated_at))
    .filter((chat) =>
      (chat.title || "New conversation")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
    );
  return (
    <div
      className={`app-frame unified-workspace ${isChat ? "chat-route" : ""} ${collapsed ? "sidebar-collapsed" : ""} ${mobileOpen ? "sidebar-mobile-open" : ""}`}
    >
      {confirmChat && (
        <AlertDialog
          title="Delete conversation?"
          description={`“${confirmChat.title || "New conversation"}” will be permanently deleted. This cannot be undone.`}
          pending={Boolean(deleting)}
          onCancel={() => setConfirmChat(null)}
          onConfirm={() => void deleteChat(confirmChat)}
        />
      )}
      {mobileOpen && (
        <button
          aria-label="Close navigation"
          className="sidebar-backdrop"
          onClick={() => setMobileOpen(false)}
          type="button"
        />
      )}
      <aside className="sidebar">
        <Link className="brand" href="/workspace">
          <span className="brand-mark">D</span>
          <span>
            DocuMind<span className="brand-light"> AI</span>
          </span>
        </Link>
        <button
          aria-label="Collapse navigation"
          className="icon-button unified-collapse"
          onClick={() => {
            setCollapsed(true);
            setMobileOpen(false);
          }}
          type="button"
        >
          <PanelLeft size={18} />
        </button>
        <button
          className="unified-new-chat"
          disabled={Boolean(deleting) || (isChat && chatBusy)}
          onClick={() => navigateChat()}
          type="button"
        >
          <Plus size={18} /> New chat
        </button>
        <p className="nav-caption">WORKSPACE</p>
        <nav aria-label="Workspace navigation" className="side-nav">
          {links.map(({ href, label, icon: Icon }) => (
            <Link
              aria-current={pathname === href ? "page" : undefined}
              className={pathname === href ? "active" : ""}
              href={href}
              key={href}
              onClick={() => setMobileOpen(false)}
            >
              <Icon size={18} strokeWidth={1.8} />
              <span>{label}</span>
            </Link>
          ))}
        </nav>
        <section aria-label="Conversation history" className="unified-history">
          <label className="search-field unified-search">
            <Search size={15} />
            <input
              aria-label="Search conversation history"
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search chats"
              value={search}
            />
          </label>
          <h2>Your chats</h2>
          <div className="unified-history-list">
            {historyLoading ? (
              <p role="status">Loading chats…</p>
            ) : historyError ? (
              <div role="alert">
                {historyError}
                {!isChat && (
                  <button onClick={() => setHistoryAttempt((n) => n + 1)} type="button">
                    Try again
                  </button>
                )}
              </div>
            ) : visibleChats.length ? (
              visibleChats.map((chat) => (
                <div className="unified-chat-row" key={chat.id}>
                  <button
                    aria-current={
                      isChat && selectedChat === chat.id ? "page" : undefined
                    }
                    className="unified-chat-title"
                    disabled={Boolean(deleting) || (isChat && chatBusy)}
                    onClick={() => navigateChat(chat.id)}
                    title={chat.title || "New conversation"}
                    type="button"
                  >
                    {chat.title || "New conversation"}
                  </button>
                  <button
                    aria-label={`Delete ${chat.title || "conversation"}`}
                    className="unified-chat-delete"
                    disabled={Boolean(deleting) || (isChat && chatBusy)}
                    onClick={() => setConfirmChat(chat)}
                    title="Delete chat"
                    type="button"
                  >
                    {deleting === chat.id ? (
                      <LoaderCircle className="spin" size={15} />
                    ) : (
                      <Trash2 size={15} />
                    )}
                  </button>
                </div>
              ))
            ) : (
              <p>{search ? "No matching chats." : "No conversations yet."}</p>
            )}
          </div>
        </section>
        <div className="sidebar-footer">
          <div className="avatar">{user?.email.slice(0, 1).toUpperCase()}</div>
          <div className="user-copy">
            <strong>{user?.email.split("@")[0]}</strong>
            <span>{user?.email}</span>
          </div>
          <button
            aria-label="Sign out"
            className="icon-button"
            onClick={() => void signOut()}
            type="button"
          >
            <LogOut size={17} />
          </button>
        </div>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <button
            aria-label="Open navigation"
            className="icon-button unified-expand"
            onClick={() => {
              setCollapsed(false);
              setMobileOpen(true);
            }}
            type="button"
          >
            <PanelLeft size={19} />
          </button>
          <div className="mobile-brand">
            <span className="brand-mark">D</span>DocuMind AI
          </div>
          <div className="topbar-workspace">DocuMind AI</div>
          <div className="topbar-actions">
            <span className="secure-indicator">
              <span /> Private workspace
            </span>
            <ThemeToggle />
            <Button
              className="top-signout"
              onClick={() => void signOut()}
              size="sm"
              variant="ghost"
            >
              <LogOut size={16} /> Sign out
            </Button>
          </div>
        </header>
        <main className="workspace-main">
          {error && (
            <div className="inline-error" role="alert">
              {error}
              <button type="button" onClick={() => setError("")}>
                Dismiss
              </button>
            </div>
          )}
          {children}
        </main>
      </div>
    </div>
  );
}
