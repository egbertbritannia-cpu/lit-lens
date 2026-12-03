import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { useLibrarySearch } from "@/components/library/useLibrarySearch";
import { useImportHistory } from "@/components/library/useImportHistory";

it("keeps the newest search results when an earlier response arrives late", async () => {
  let releaseOld!: () => void;
  const oldResponse = new Promise<void>((resolve) => { releaseOld = resolve; });
  const started = vi.fn();
  const onError = vi.fn();
  mswServer.use(
    http.get("http://localhost:8000/api/v1/library/search", async ({ request }) => {
      const query = new URL(request.url).searchParams.get("q");
      if (query === "old") {
        started();
        await oldResponse;
      }
      return HttpResponse.json({ items: [{ id: query === "old" ? 1 : 2, title: query }], total: 1 });
    }),
    http.get("http://localhost:8000/api/v1/library/duplicates/pending", () =>
      HttpResponse.json({ pairs: [] })),
  );
  const { result, rerender } = renderHook(({ query }) => useLibrarySearch({
    projectId: 1, query, page: 1, yearFrom: "", yearTo: "", pdfFilter: "",
    projectOnly: false, librarySource: false,
  }, onError), { initialProps: { query: "old" } });
  await waitFor(() => expect(started).toHaveBeenCalledOnce());
  let oldReload!: Promise<void>;
  act(() => { oldReload = result.current.reload(); });
  await waitFor(() => expect(started).toHaveBeenCalledTimes(2));
  rerender({ query: "new" });
  await waitFor(() => expect(result.current.items[0]?.title).toBe("new"));
  await act(async () => {
    releaseOld();
    await oldReload;
  });
  expect(result.current.items[0]?.title).toBe("new");
  expect(onError).not.toHaveBeenCalled();
});

it("restores saved row corrections without replacing unsaved edits", async () => {
  mswServer.use(
    http.get("http://localhost:8000/api/v1/imports/7/rows", () => HttpResponse.json([
      { row: 2, status: "error", corrections: { title: "Saved title", doi: "10.1000/saved" } },
    ])),
  );
  const { result } = renderHook(() => useImportHistory({
    projectId: 1, enabled: false, onCompleted: vi.fn(), onError: vi.fn(),
  }));
  await act(() => result.current.showRows(7));
  expect(result.current.rowEdits[7]?.[2]).toEqual({ title: "Saved title", doi: "10.1000/saved" });
  act(() => result.current.editRow(7, 2, "doi", "10.1000/draft"));
  await act(() => result.current.showRows(7));
  expect(result.current.rowEdits[7]?.[2]).toEqual({ title: "Saved title", doi: "10.1000/draft" });
});
