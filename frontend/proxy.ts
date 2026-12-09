import { NextRequest, NextResponse } from "next/server";

export function proxy(request: NextRequest) {
  const path = request.nextUrl.pathname;
  const protectedPath = path.startsWith("/workspace");
  const hasSession =
    request.cookies.has("dm_access") || request.cookies.has("dm_refresh");
  if (protectedPath && !hasSession) {
    const destination = new URL("/login", request.url);
    destination.searchParams.set("next", path);
    return NextResponse.redirect(destination);
  }
  return NextResponse.next();
}

export const config = { matcher: ["/workspace/:path*", "/login", "/register"] };
