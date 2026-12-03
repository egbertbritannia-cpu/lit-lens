import React from "react";
import { it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { LibraryScreen } from "@/components/LibraryScreen";

it("shows schema and historical review after a merge", async () => {
  const summary = { id: 8, title: "Bài nghiên cứu", doi: "10.1000/a", authors: [], year: 2024, has_pdf: true };
  mswServer.use(
    http.get("http://localhost:8000/api/v1/library/search", () => HttpResponse.json({ items: [summary], total: 1 })),
    http.get("http://localhost:8000/api/v1/library/duplicates/pending", () => HttpResponse.json({ pairs: [], total: 0 })),
    http.get("http://localhost:8000/api/v1/library/8", () => HttpResponse.json({
      ...summary, abstract: null, metadata_sources: {}, pdf_versions: [{ id: 11, version: 1, source_description: "Bản cũ" }],
      project_links: [{ project_id: 1, project_name: "Project A", screening_status: "include", screening_reason: null,
        source_origin: "search", extracted_json: { current: "value" }, extraction_schema_hash: "schema-current",
        provenance: [{ merged_paper_id: 7, screening_status: "exclude", screening_reason: "Không phù hợp",
          extracted_json: { prior: "value" }, extraction_schema_hash: "schema-old", pdf_version_id: 11 }] }],
    }))
  );
  const user = userEvent.setup();
  render(<LibraryScreen projectId={1} onChanged={vi.fn().mockResolvedValue(undefined)} />);
  await user.click(await screen.findByRole("button", { name: "Bài nghiên cứu" }));
  await user.click(await screen.findByText(/Bài đã gộp #7/));
  expect(screen.getByText("Schema: schema-old")).toBeVisible();
  expect(screen.getByText(/"prior": "value"/)).toBeVisible();
  expect(screen.getByRole("link", { name: "Mở PDF của bài đã gộp" })).toHaveAttribute("href", "http://localhost:8000/api/v1/library/8/pdf/11");
  await user.click(screen.getByText("Dữ liệu bóc tách của dự án"));
  expect(screen.getByText("Schema: schema-current")).toBeVisible();
});
