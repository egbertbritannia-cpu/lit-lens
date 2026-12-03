import { afterEach, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { GET, POST } from "@/app/backend/[...path]/route";

afterEach(() => { vi.unstubAllEnvs(); vi.restoreAllMocks(); });

it("keeps the backend secret server-side and forwards PDF ranges", async () => {
  vi.stubEnv("API_INTERNAL_URL", "https://api.example.test");
  vi.stubEnv("API_ACCESS_KEY", "server-only-secret");
  const upstream = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("PDF", {
    status: 206, headers: { "Content-Type": "application/pdf", "Content-Range": "bytes 0-2/3" },
  }));
  const request = new NextRequest("https://litlens.example/backend/api/v1/library/1/pdf/2", {
    headers: { range: "bytes=0-2", authorization: "Basic browser-credential" },
  });
  expect(request.headers.get("range")).toBe("bytes=0-2");
  const result = await GET(request, { params: Promise.resolve({ path: ["api", "v1", "library", "1", "pdf", "2"] }) });
  expect(result.status).toBe(206);
  expect(result.headers.get("Cache-Control")).toBe("private, no-store");
  expect(result.headers.has("x-litlens-api-key")).toBe(false);
  const headers = upstream.mock.calls[0]?.[1]?.headers as Record<string, string>;
  expect(headers["x-litlens-api-key"]).toBe("server-only-secret");
  expect(headers.range).toBe("bytes=0-2");
  expect(headers.authorization).toBeUndefined();
  expect(result.headers.get("content-range")).toBe("bytes 0-2/3");
});

it("preserves multipart bytes and content type for uploads", async () => {
  vi.stubEnv("API_INTERNAL_URL", "https://api.example.test");
  vi.stubEnv("API_ACCESS_KEY", "server-only-secret");
  const upstream = vi.spyOn(globalThis, "fetch").mockResolvedValue(Response.json({ id: 1 }));
  const request = new NextRequest("https://litlens.example/backend/api/v1/projects/1/imports/pdf?add_to_project=true", {
    method: "POST", headers: { "Content-Type": "multipart/form-data; boundary=boundary" }, body: "original-upload-bytes",
  });
  await POST(request, { params: Promise.resolve({ path: ["api", "v1", "projects", "1", "imports", "pdf"] }) });
  expect(String(upstream.mock.calls[0]?.[0])).toBe("https://api.example.test/api/v1/projects/1/imports/pdf?add_to_project=true");
  expect(new TextDecoder().decode(upstream.mock.calls[0]?.[1]?.body as ArrayBuffer)).toBe("original-upload-bytes");
});
