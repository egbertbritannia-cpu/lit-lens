import type { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const maxDuration = 60;

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const origin = process.env.API_INTERNAL_URL;
  const key = process.env.API_ACCESS_KEY;
  if (!origin || !key) return Response.json({ code: "API_NOT_CONFIGURED", message: "Chưa cấu hình API LitLens." }, { status: 503 });
  const { path } = await context.params;
  if (path.some((segment) => segment === "." || segment === "..") || (path[0] !== "api" && path.join("/") !== "health")) {
    return new Response(null, { status: 404 });
  }
  const target = new URL(origin);
  target.pathname = `/${path.map(encodeURIComponent).join("/")}`;
  target.search = request.nextUrl.search;
  const headers: Record<string, string> = { "x-litlens-api-key": key };
  for (const name of ["content-type", "range", "if-range", "accept"]) {
    const value = request.headers.get(name);
    if (value) headers[name] = value;
  }
  try {
    const upstream = await fetch(target, {
      method: request.method, headers, cache: "no-store", redirect: "manual",
      body: ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer(),
      signal: AbortSignal.timeout(55000),
    });
    const responseHeaders: Record<string, string> = { "Cache-Control": "private, no-store" };
    for (const name of ["content-type", "content-disposition", "content-length", "content-range", "accept-ranges"]) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders[name] = value;
    }
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return Response.json({ code: "API_UNAVAILABLE", message: "API đang khởi động hoặc bận. Vui lòng thử lại sau." }, { status: 503 });
  }
}

export { proxy as GET, proxy as HEAD, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };
