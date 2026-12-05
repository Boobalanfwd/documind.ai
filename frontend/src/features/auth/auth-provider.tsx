"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { useRouter } from "next/navigation";
import { api, setWorkspace, type User, type Workspace } from "@/lib/api";

type AuthContextValue = {
  user: User | null;
  workspaces: Workspace[];
  activeWorkspace: Workspace | null;
  loading: boolean;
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
    void (async () => {
      try {
        const current = await api<User>("/auth/me");
        if (!alive) return;
        setUser(current);
        const items = await api<Workspace[]>("/workspaces");
        if (!alive) return;
        setWorkspaces(items);
        if (items[0]) {
          setActiveWorkspace(items[0]);
          await setWorkspace(items[0].id);
        }
      } catch {
        if (alive) setUser(null);
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const result = await api<{ user: User; workspace: Workspace | null }>(
        "/auth/login",
        {
          method: "POST",
          body: JSON.stringify({ email, password }),
        },
      );
      setUser(result.user);
      await reloadWorkspaces();
      router.replace("/workspace");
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
      setUser(result.user);
      if (result.workspace) {
        setWorkspaces([result.workspace]);
        setActiveWorkspace(result.workspace);
        await setWorkspace(result.workspace.id);
      } else await reloadWorkspaces();
      router.replace("/workspace");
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
    setActiveWorkspace(null);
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
