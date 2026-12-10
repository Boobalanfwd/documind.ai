"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  Bot,
  ChevronDown,
  FileText,
  LayoutDashboard,
  LogOut,
  Settings2,
  PanelLeft,
  Plus,
  Search,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useAuth } from "@/features/auth/auth-provider";
import { ThemeToggle } from "@/components/ui/theme-toggle";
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
  const { user, workspaces, activeWorkspace, chooseWorkspace, signOut } = useAuth();
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [error, setError] = useState("");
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
    if (isChat && chatBusy) return;
    setMobileOpen(false);
    if (isChat) {
      window.dispatchEvent(new CustomEvent("documind:chat-navigate", { detail: id }));
    } else {
      router.push(id ? `/workspace/chat?conversation=${id}` : "/workspace/chat");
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
          disabled={isChat && chatBusy}
          onClick={() => navigateChat()}
          type="button"
        >
          <Plus size={18} /> New chat
        </button>
        <div className="workspace-switcher-wrap">
          <button
            aria-expanded={switcherOpen}
            className="workspace-switcher"
            onClick={() => setSwitcherOpen(!switcherOpen)}
            type="button"
          >
            <span className="workspace-avatar">
              {activeWorkspace?.name.slice(0, 1).toUpperCase() ?? "W"}
            </span>
            <span className="workspace-switcher-copy">
              <small>WORKSPACE</small>
              <strong>{activeWorkspace?.name ?? "Select workspace"}</strong>
            </span>
            <ChevronDown size={16} />
          </button>
          {switcherOpen && (
            <div className="workspace-menu" role="menu">
              {workspaces.map((workspace) => (
                <button
                  disabled={switching}
                  key={workspace.id}
                  onClick={() => {
                    setSwitching(true);
                    setError("");
                    void chooseWorkspace(workspace)
                      .then(() => setSwitcherOpen(false))
                      .catch(() => setError("Could not switch workspace. Please try again."))
                      .finally(() => setSwitching(false));
                  }}
                  role="menuitem"
                  type="button"
                >
                  {workspace.name}
                </button>
              ))}
            </div>
          )}
        </div>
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
                <button
                  aria-current={isChat && selectedChat === chat.id ? "page" : undefined}
                  disabled={isChat && chatBusy}
                  key={chat.id}
                  onClick={() => navigateChat(chat.id)}
                  title={chat.title || "New conversation"}
                  type="button"
                >
                  {chat.title || "New conversation"}
                </button>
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
          <div className="topbar-workspace">{activeWorkspace?.name}</div>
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
          {switching && (
            <div className="inline-error" role="status">
              Switching workspace…
            </div>
          )}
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
