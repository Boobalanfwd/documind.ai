import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";

const cookieOptions = {
  httpOnly: true,
  secure: process.env.NODE_ENV === "production",
  sameSite: "lax" as const,
  path: "/",
};

const securityHeaders = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
  "Content-Security-Policy": "frame-ancestors 'none'; base-uri 'none'",
};

function setTokens(response: NextResponse, payload: Record<string, unknown>) {
  if (typeof payload.access_token === "string") {
    response.cookies.set("dm_access", payload.access_token, {
      ...cookieOptions,
      maxAge: Number(payload.expires_in) || 86400,
    });
  }
  if (typeof payload.refresh_token === "string") {
    response.cookies.set("dm_refresh", payload.refresh_token, {
      ...cookieOptions,
      maxAge: 60 * 60 * 24 * 30,
    });
  }
}

async function fetchBackend(
  url: URL,
  init: RequestInit,
  timeoutMs = 180_000,
): Promise<Response> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch {
    throw new Error("backend_unavailable");
  } finally {
    clearTimeout(timeout);
  }
}

async function forward(request: NextRequest, params: { path: string[] }) {
  if (request.method !== "GET" && request.method !== "HEAD") {
    const origin = request.headers.get("origin");
    if (origin !== request.nextUrl.origin) {
      return NextResponse.json(
        { error: { code: "invalid_origin" } },
        { status: 403, headers: securityHeaders },
      );
    }
  }
  const cookieStore = await cookies();
  const path =
    params.path[0] === "api" && params.path[1] === "v1"
      ? params.path.slice(2)
      : params.path;
  const endpoint = path.join("/");
  if (request.method === "POST" && endpoint === "documents") {
    const declaredLength = Number(request.headers.get("content-length"));
    const configuredMax =
      Number(process.env.DOCUMENT_MAX_UPLOAD_BYTES) || 50 * 1024 * 1024;
    if (Number.isFinite(declaredLength) && declaredLength > configuredMax + 64 * 1024) {
      return NextResponse.json(
        { error: { code: "file_size_limit" } },
        { status: 413, headers: securityHeaders },
      );
    }
  }
  const baseUrl = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";
  const url = new URL(`/api/v1/${endpoint}`, baseUrl);
  url.search = request.nextUrl.search;
  const body =
    request.method === "GET" || request.method === "HEAD"
      ? undefined
      : await request.arrayBuffer();
  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const access = cookieStore.get("dm_access")?.value;
  const workspace = cookieStore.get("dm_workspace")?.value;
  const refreshToken = cookieStore.get("dm_refresh")?.value;
  const sessionBootstrap = endpoint === "auth/session";
  if (sessionBootstrap && !access && !refreshToken) {
    return NextResponse.json(
      { error: { code: "authentication_required" } },
      { status: 401, headers: securityHeaders },
    );
  }
  const authTimeout = endpoint.startsWith("auth/") ? 25_000 : 180_000;
  if (access) headers.set("authorization", `Bearer ${access}`);
  if (workspace) headers.set("x-workspace-id", workspace);

  const isRefresh = endpoint === "auth/refresh";
  const isLogout = endpoint === "auth/logout";
  const payload = body ? new Uint8Array(body) : undefined;
  const requestBody =
    isRefresh || isLogout
      ? JSON.stringify({ refresh_token: cookieStore.get("dm_refresh")?.value ?? "" })
      : payload;
  const requestHeaders = new Headers(headers);
  if (isRefresh || isLogout) requestHeaders.set("content-type", "application/json");

  let upstream: Response;
  try {
    upstream = await fetchBackend(
      url,
      {
        method: request.method,
        headers: requestHeaders,
        body: requestBody,
        cache: "no-store",
      },
      authTimeout,
    );
  } catch {
    return NextResponse.json(
      { error: { code: "backend_unavailable" } },
      { status: 503, headers: securityHeaders },
    );
  }
  let rotated: Record<string, unknown> | null = null;
  const authEndpointDoesNotRefresh = [
    "auth/login",
    "auth/register",
    "auth/refresh",
    "auth/logout",
  ].includes(endpoint);
  const shouldRefresh =
    upstream.status === 401 &&
    cookieStore.get("dm_refresh") &&
    !authEndpointDoesNotRefresh;
  if (shouldRefresh) {
    let refreshResponse: Response;
    try {
      refreshResponse = await fetchBackend(
        new URL("/api/v1/auth/refresh", baseUrl),
        {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ refresh_token: cookieStore.get("dm_refresh")?.value }),
          cache: "no-store",
        },
        10_000,
      );
    } catch {
      return NextResponse.json(
        { error: { code: "backend_unavailable" } },
        { status: 503, headers: securityHeaders },
      );
    }
    if (refreshResponse.ok) {
      const refreshed = (await refreshResponse.json()) as Record<string, unknown>;
      rotated = refreshed;
      requestHeaders.set("authorization", `Bearer ${String(refreshed.access_token)}`);
      try {
        upstream = await fetchBackend(
          url,
          {
            method: request.method,
            headers: requestHeaders,
            body: payload,
            cache: "no-store",
          },
          authTimeout,
        );
      } catch {
        return NextResponse.json(
          { error: { code: "backend_unavailable" } },
          { status: 503, headers: securityHeaders },
        );
      }
    }
  }

  if (isLogout) {
    const response = new NextResponse(null, {
      status: upstream.ok ? upstream.status : 204,
      headers: securityHeaders,
    });
    response.cookies.set("dm_access", "", { ...cookieOptions, maxAge: 0 });
    response.cookies.set("dm_refresh", "", { ...cookieOptions, maxAge: 0 });
    response.cookies.set("dm_workspace", "", { ...cookieOptions, maxAge: 0 });
    return response;
  }
  const isTokenResponse =
    endpoint === "auth/login" || endpoint === "auth/register" || isRefresh;
  if (isTokenResponse) {
    const result =
      isRefresh && rotated
        ? rotated
        : await upstream
            .clone()
            .json()
            .catch(() => ({}));
    const response = NextResponse.json(
      upstream.ok
        ? {
            user: result.user,
            workspace: result.workspace ?? null,
            expires_in: result.expires_in,
          }
        : result,
      { status: upstream.status, headers: securityHeaders },
    );
    if (upstream.ok) setTokens(response, result);
    return response;
  }
  if (sessionBootstrap && upstream.ok) {
    const session = (await upstream.json()) as {
      user: unknown;
      workspaces: Array<{ id: string }>;
    };
    const selected =
      session.workspaces.find((item) => item.id === workspace) ?? session.workspaces[0];
    const response = NextResponse.json(
      { ...session, activeWorkspaceId: selected?.id ?? null },
      { headers: securityHeaders },
    );
    if (selected) response.cookies.set("dm_workspace", selected.id, cookieOptions);
    if (rotated) setTokens(response, rotated);
    return response;
  }
  const response = new NextResponse(upstream.body, {
    status: upstream.status,
    headers: {
      ...securityHeaders,
      "content-type": upstream.headers.get("content-type") ?? "application/json",
      ...(upstream.headers.get("content-disposition")
        ? { "content-disposition": upstream.headers.get("content-disposition")! }
        : {}),
      ...(upstream.headers.get("x-request-id")
        ? { "x-request-id": upstream.headers.get("x-request-id")! }
        : {}),
    },
  });
  if (rotated) setTokens(response, rotated);
  return response;
}

type RouteContext = { params: Promise<{ path: string[] }> };
export const GET = (request: NextRequest, context: RouteContext) =>
  context.params.then((params) => forward(request, params));
export const POST = (request: NextRequest, context: RouteContext) =>
  context.params.then((params) => forward(request, params));
export const DELETE = (request: NextRequest, context: RouteContext) =>
  context.params.then((params) => forward(request, params));
