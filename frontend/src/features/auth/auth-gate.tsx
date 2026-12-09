"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/features/auth/auth-provider";
import { ErrorState, LoadingState } from "@/components/ui/async-state";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const { user, loading, sessionError, retrySession } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (!loading && !user && !sessionError) router.replace("/login");
  }, [loading, user, router, sessionError]);
  if (sessionError) return <ErrorState message={sessionError} retry={retrySession} />;
  if (loading || !user) return <LoadingState label="Checking your session…" />;
  return children;
}
