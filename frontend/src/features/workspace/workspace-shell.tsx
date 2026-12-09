"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Bot,
  ChevronDown,
  FileText,
  LayoutDashboard,
  LogOut,
  Settings2,
} from "lucide-react";
import { useState } from "react";
import { useAuth } from "@/features/auth/auth-provider";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { Button } from "@/components/ui/button";

const links = [
  { href: "/workspace", label: "Overview", icon: LayoutDashboard },
  { href: "/workspace/documents", label: "Documents", icon: FileText },
  { href: "/workspace/chat", label: "AI workspace", icon: Bot },
  { href: "/workspace/usage", label: "Usage", icon: Activity },
  { href: "/workspace/settings", label: "Settings", icon: Settings2 },
];

export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, workspaces, activeWorkspace, chooseWorkspace, signOut } = useAuth();
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [error, setError] = useState("");
  return (
    <div className="app-frame">
      <aside className="sidebar">
        <Link className="brand" href="/workspace">
          <span className="brand-mark">D</span>
          <span>
            DocuMind<span className="brand-light"> AI</span>
          </span>
        </Link>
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
            >
              <Icon size={18} strokeWidth={1.8} />
              <span>{label}</span>
            </Link>
          ))}
        </nav>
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
