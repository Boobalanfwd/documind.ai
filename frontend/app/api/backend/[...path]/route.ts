import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";

const cookieOptions = {
  httpOnly: true,
  secure: process.env.NODE_ENV === "production",
  sameSite: "lax" as const,
  path: "/",
};

function setTokens(response: NextResponse, payload: Record<string, unknown>) {
  if (typeof payload.access_token === "string") {
    response.cookies.set("dm_access", payload.access_token, {
      ...cookieOptions,
      maxAge: Number(payload.expires_in) || 900,
    });
  }
  if (typeof payload.refresh_token === "string") {
    response.cookies.set("dm_refresh", payload.refresh_token, {
      ...cookieOptions,
      maxAge: 60 * 60 * 24 * 30,
    });
  }
}

async function forward(request: NextRequest, params: { path: string[] }) {
  const cookieStore = await cookies();
  const path =
    params.path[0] === "api" && params.path[1] === "v1"
      ? params.path.slice(2)
      : params.path;
  const endpoint = path.join("/");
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

  let upstream = await fetch(url, {
    method: request.method,
    headers: requestHeaders,
    body: requestBody,
    cache: "no-store",
  });
  let rotated: Record<string, unknown> | null = null;
  const authEndpointDoesNotRefresh = [
    "auth/login",
    "auth/register",
    "auth/refresh",
    "auth/logout",
  ].includes(endpoint);
  const shouldRefresh =
    upstream.status === 401 &&
    access &&
    cookieStore.get("dm_refresh") &&
    !authEndpointDoesNotRefresh;
  if (shouldRefresh) {
    const refreshResponse = await fetch(new URL("/api/v1/auth/refresh", baseUrl), {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: cookieStore.get("dm_refresh")?.value }),
      cache: "no-store",
    });
    if (refreshResponse.ok) {
      const refreshed = (await refreshResponse.json()) as Record<string, unknown>;
      rotated = refreshed;
      requestHeaders.set("authorization", `Bearer ${String(refreshed.access_token)}`);
      upstream = await fetch(url, {
        method: request.method,
        headers: requestHeaders,
        body: payload,
        cache: "no-store",
      });
    }
  }

  if (isLogout) {
    const response = new NextResponse(null, {
      status: upstream.ok ? upstream.status : 204,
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
      { status: upstream.status },
    );
    if (upstream.ok) setTokens(response, result);
    return response;
  }
  const response = new NextResponse(upstream.body, {
    status: upstream.status,
    headers: {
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
