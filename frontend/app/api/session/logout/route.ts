import { NextResponse } from "next/server";

export async function POST() {
  const response = NextResponse.json({ signed_out: true });
  for (const name of ["dm_access", "dm_refresh", "dm_workspace"]) {
    response.cookies.set(name, "", {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: 0,
    });
  }
  return response;
}
