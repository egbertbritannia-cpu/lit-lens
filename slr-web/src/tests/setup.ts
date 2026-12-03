import "@testing-library/jest-dom/vitest";
import { afterAll, afterEach, beforeAll } from "vitest";
import { setupServer } from "msw/node";
import { http, HttpResponse } from "msw";

export const mswServer = setupServer(
  http.get("http://localhost:8000/api/v1/workspace/active-project", () => HttpResponse.json({ project_id: null })),
  http.put("http://localhost:8000/api/v1/workspace/active-project", async ({ request }) => HttpResponse.json(await request.json())),
);

beforeAll(() => {
  mswServer.listen({ onUnhandledRequest: "error" });
});

afterEach(() => {
  mswServer.resetHandlers();
});

afterAll(() => {
  mswServer.close();
});
