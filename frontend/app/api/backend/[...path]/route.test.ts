import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const { cookieValues } = vi.hoisted(() => ({ cookieValues: new Map<string, string>() }));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => {
      const value = cookieValues.get(name);
      return value ? { value } : undefined;
    },
  }),
}));

import { GET, POST } from "./route";

beforeEach(() => {
  cookieValues.clear();
  vi.unstubAllGlobals();
});

describe("server-side API session proxy", () => {
  it("keeps token values out of browser JSON and sets HttpOnly cookies", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          access_token: "access-secret",
          refresh_token: "refresh-secret",
          expires_in: 900,
          user: { id: "user-1", email: "person@example.com" },
          workspace: { id: "workspace-1", name: "Research" },
        }),
      ),
    );
    const request = new NextRequest("http://localhost/api/backend/api/v1/auth/login", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: "http://localhost",
      },
      body: JSON.stringify({ email: "person@example.com", password: "secret" }),
    });
    const response = await POST(request, {
      params: Promise.resolve({ path: ["api", "v1", "auth", "login"] }),
    });
    const result = await response.json();
    expect(result).not.toHaveProperty("access_token");
    expect(result).not.toHaveProperty("refresh_token");
    expect(result.workspace.id).toBe("workspace-1");
    expect(response.headers.get("set-cookie")).toContain("dm_access=access-secret");
    expect(response.headers.get("set-cookie")).toContain("HttpOnly");
  });

  it("rotates an expired session and retries the original authorized request", async () => {
    cookieValues.set("dm_access", "expired-access");
    cookieValues.set("dm_refresh", "valid-refresh");
    cookieValues.set("dm_workspace", "workspace-1");
    const calls: Array<{ url: string; authorization: string | null }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const authorization = new Headers(init?.headers).get("authorization");
        calls.push({ url, authorization });
        if (url.endsWith("/auth/refresh")) {
          return Response.json({
            access_token: "fresh-access",
            refresh_token: "fresh-refresh",
            expires_in: 900,
            user: { id: "user-1", email: "person@example.com" },
          });
        }
        if (authorization === "Bearer expired-access") {
          return Response.json({ detail: "invalid_access_token" }, { status: 401 });
        }
        return Response.json({ items: [] });
      }),
    );
    const response = await GET(
      new NextRequest("http://localhost/api/backend/api/v1/documents"),
      { params: Promise.resolve({ path: ["api", "v1", "documents"] }) },
    );
    expect(response.status).toBe(200);
    expect(calls).toHaveLength(3);
    expect(calls[0].authorization).toBe("Bearer expired-access");
    expect(calls[1].url).toContain("/auth/refresh");
    expect(calls[2].authorization).toBe("Bearer fresh-access");
    expect(response.headers.get("set-cookie")).toContain("dm_refresh=fresh-refresh");
  });

  it("refreshes expired credentials while loading the current user", async () => {
    cookieValues.set("dm_access", "expired-access");
    cookieValues.set("dm_refresh", "valid-refresh");
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        calls.push(url);
        if (url.endsWith("/auth/refresh")) {
          return Response.json({
            access_token: "fresh-access",
            refresh_token: "fresh-refresh",
            expires_in: 900,
          });
        }
        if (new Headers(init?.headers).get("authorization") === "Bearer expired-access") {
          return Response.json({ detail: "invalid_access_token" }, { status: 401 });
        }
        return Response.json({ id: "user-1", email: "person@example.com" });
      }),
    );
    const response = await GET(
      new NextRequest("http://localhost/api/backend/api/v1/auth/me"),
      { params: Promise.resolve({ path: ["api", "v1", "auth", "me"] }) },
    );
    expect(response.status).toBe(200);
    expect(calls).toHaveLength(3);
    expect(calls[1]).toContain("/auth/refresh");
    expect(response.headers.get("set-cookie")).toContain("dm_access=fresh-access");
  });

  it("rejects cross-origin state-changing proxy requests before forwarding", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const response = await POST(
      new NextRequest("http://localhost/api/backend/api/v1/documents", {
        method: "POST",
        headers: { origin: "https://attacker.example" },
        body: "payload",
      }),
      { params: Promise.resolve({ path: ["api", "v1", "documents"] }) },
    );
    expect(response.status).toBe(403);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("rejects declared oversized uploads before buffering or forwarding", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const response = await POST(
      new NextRequest("http://localhost/api/backend/api/v1/documents", {
        method: "POST",
        headers: {
          origin: "http://localhost",
          "content-length": String(51 * 1024 * 1024),
        },
      }),
      { params: Promise.resolve({ path: ["api", "v1", "documents"] }) },
    );
    expect(response.status).toBe(413);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("turns upstream connection failures into a stable service error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Promise.reject(new Error("private network detail"))),
    );
    const response = await GET(
      new NextRequest("http://localhost/api/backend/api/v1/documents"),
      { params: Promise.resolve({ path: ["api", "v1", "documents"] }) },
    );
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ error: { code: "backend_unavailable" } });
  });
});
