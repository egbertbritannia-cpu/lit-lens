import { NextRequest, NextResponse } from "next/server";

export async function middleware(request: NextRequest) {
  const password = process.env.APP_ACCESS_PASSWORD;
  if (!password && process.env.VERCEL !== "1") return NextResponse.next();
  if (!password) return new NextResponse("LitLens access is not configured.", { status: 503 });
  const authorization = request.headers.get("authorization") ?? "";
  let valid = false;
  try {
    if (authorization.startsWith("Basic ")) {
      const decoded = atob(authorization.slice(6));
      const colon = decoded.indexOf(":");
      const user = decoded.slice(0, colon);
      const secret = decoded.slice(colon + 1);
      const digest = async (value: string) => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value)));
      const [actual, expected] = await Promise.all([digest(secret), digest(password)]);
      let difference = 0;
      for (let index = 0; index < expected.length; index++) difference |= actual[index]! ^ expected[index]!;
      valid = colon >= 0 && user === (process.env.APP_ACCESS_USERNAME || "litlens") && difference === 0;
    }
  } catch { valid = false; }
  if (valid) return NextResponse.next();
  return new NextResponse("Đăng nhập để mở LitLens.", {
    status: 401,
    headers: { "WWW-Authenticate": 'Basic realm="LitLens", charset="UTF-8"', "Cache-Control": "no-store" },
  });
}

export const config = { matcher: ["/((?!_next/static|icon.svg).*)"] };
