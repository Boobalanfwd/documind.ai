"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { toast } from "@/components/ui/toaster";
import { useRouter } from "next/navigation";
import { api, errorMessage, setWorkspace, type User, type Workspace } from "@/lib/api";

type AuthContextValue = {
  user: User | null;
  workspaces: Workspace[];
  activeWorkspace: Workspace | null;
  loading: boolean;
  sessionError: string;
  retrySession: () => void;
  signIn: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  chooseWorkspace: (workspace: Workspace) => Promise<void>;
  reloadWorkspaces: () => Promise<void>;
};
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [activeWorkspace, setActiveWorkspace] = useState<Workspace | null>(null);
  const [loading, setLoading] = useState(true);
  const sessionVersion = useRef(0);
  const [sessionError, setSessionError] = useState("");
  const [sessionAttempt, setSessionAttempt] = useState(0);
  const retrySession = useCallback(() => setSessionAttempt((n) => n + 1), []);

  const reloadWorkspaces = useCallback(async () => {
    const items = await api<Workspace[]>("/workspaces");
    setWorkspaces(items);
    const current =
      items.find((workspace) => workspace.id === activeWorkspace?.id) ?? items[0] ?? null;
    setActiveWorkspace(current);
    if (current) await setWorkspace(current.id);
  }, [activeWorkspace?.id]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setSessionError("");
    const version = sessionVersion.current;
    void (async () => {
      try {
        const session = await api<{
          user: User;
          workspaces: Workspace[];
          activeWorkspaceId: string | null;
        }>("/auth/session", { signal: AbortSignal.timeout(30_000) });
        if (!alive || version !== sessionVersion.current) return;
        setUser(session.user);
        setWorkspaces(session.workspaces);
        setActiveWorkspace(
          session.workspaces.find((item) => item.id === session.activeWorkspaceId) ?? null,
        );
      } catch (reason) {
        if (alive && version === sessionVersion.current) {
          setUser(null);
          const code = reason instanceof Error ? reason.message : "";
          if (
            ![
              "authentication_required",
              "invalid_access_token",
              "invalid_refresh_token",
              "request_failed_401",
              "unauthorized",
            ].includes(code)
          ) {
            setSessionError(
              reason instanceof Error && reason.name === "TimeoutError"
                ? "The server is taking longer than expected. Please try again."
                : errorMessage(reason),
            );
          }
        }
      } finally {
        if (alive && version === sessionVersion.current) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [sessionAttempt]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const result = await api<{ user: User; workspace: Workspace | null }>(
        "/auth/login",
        {
          method: "POST",
          body: JSON.stringify({ email, password }),
        },
      );
      sessionVersion.current += 1;
      setSessionError("");
      setUser(result.user);
      await reloadWorkspaces();
      setLoading(false);
      toast("success", "Signed in successfully.");
      router.replace("/workspace");
      router.refresh();
    },
    [reloadWorkspaces, router],
  );

  const register = useCallback(
    async (email: string, password: string) => {
      const result = await api<{ user: User; workspace: Workspace | null }>(
        "/auth/register",
        {
          method: "POST",
          body: JSON.stringify({ email, password }),
        },
      );
      sessionVersion.current += 1;
      setSessionError("");
      setUser(result.user);
      setLoading(false);
      if (result.workspace) {
        setWorkspaces([result.workspace]);
        setActiveWorkspace(result.workspace);
        await setWorkspace(result.workspace.id);
      } else await reloadWorkspaces();
      toast("success", "Signed in successfully.");
      router.replace("/workspace");
      router.refresh();
    },
    [reloadWorkspaces, router],
  );

  const signOut = useCallback(async () => {
    await api<void>("/auth/logout", { method: "POST", body: "{}" }).catch(
      () => undefined,
    );
    await fetch("/api/session/logout", {
      method: "POST",
      credentials: "same-origin",
    }).catch(() => undefined);
    setUser(null);
    sessionVersion.current += 1;
    setActiveWorkspace(null);
    toast("info", "Signed out.");
    router.replace("/");
  }, [router]);

  const chooseWorkspace = useCallback(async (workspace: Workspace) => {
    await setWorkspace(workspace.id);
    setActiveWorkspace(workspace);
  }, []);

  const value = useMemo(
    () => ({
      user,
      workspaces,
      activeWorkspace,
      loading,
      sessionError,
      retrySession,
      signIn,
      register,
      signOut,
      chooseWorkspace,
      reloadWorkspaces,
    }),
    [
      user,
      workspaces,
      activeWorkspace,
      loading,
      sessionError,
      retrySession,
      signIn,
      register,
      signOut,
      chooseWorkspace,
      reloadWorkspaces,
    ],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
