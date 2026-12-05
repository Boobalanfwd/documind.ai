import { NextRequest, NextResponse } from "next/server";

export async function POST(request: NextRequest) {
  const payload: unknown = await request.json().catch(() => null);
  if (
    !payload ||
    typeof payload !== "object" ||
    !("workspace_id" in payload) ||
    typeof payload.workspace_id !== "string" ||
    payload.workspace_id.length > 80
  ) {
    return NextResponse.json({ error: { code: "invalid_workspace" } }, { status: 422 });
  }
  const response = NextResponse.json({ workspace_id: payload.workspace_id });
  response.cookies.set("dm_workspace", payload.workspace_id, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
  });
  return response;
}
