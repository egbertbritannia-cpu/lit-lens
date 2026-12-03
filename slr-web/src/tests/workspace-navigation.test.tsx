import React from "react";
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { LitLensWorkspace } from "@/components/LitLensWorkspace";
import { PaperReader } from "@/components/PaperReader";

it("opens the shared Library without a project and prevents project-scoped imports", async () => {
  mswServer.use(
    http.get("http://localhost:8000/api/v1/projects", () =>
      HttpResponse.json([]),
    ),
    http.get("http://localhost:8000/api/v1/library/search", () =>
      HttpResponse.json({ items: [], total: 0 }),
    ),
    http.get("http://localhost:8000/api/v1/library/duplicates/pending", () =>
      HttpResponse.json({ pairs: [] }),
    ),
  );
  const user = userEvent.setup();
  render(<LitLensWorkspace />);
  await screen.findByRole("heading", { name: "Không gian nghiên cứu" });
  await user.click(screen.getByRole("button", { name: "Library" }));
  expect(
    await screen.findByRole("heading", { name: "Thư viện paper" }),
  ).toBeVisible();
  expect(screen.getByRole("button", { name: /Thêm vào dự án/ })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Nhập paper" }));
  expect(
    screen.getByText(
      "Chọn dự án ở phía trên để nhập paper và lưu lịch sử nhập.",
    ),
  ).toBeVisible();
});

it("reads metadata, the project PDF and extracted data in one reader", async () => {
  mswServer.use(
    http.get("http://localhost:8000/api/v1/projects/1/papers/9", () =>
      HttpResponse.json({
        id: 9,
        title: "Shared reader paper",
        authors: ["Researcher"],
        year: 2024,
        doi: "10.1000/reader",
        venue: null,
        abstract: "Reader abstract",
        pdf_path: "/data/9.pdf",
        screening_status: "include",
        screening_reason: null,
        markdown_content: "Reader markdown",
        extracted_json: { sample_size: 42 },
      }),
    ),
  );
  const user = userEvent.setup();
  render(
    <PaperReader
      target={{ kind: "project", projectId: 1, paperId: 9 }}
      onClose={vi.fn()}
    />,
  );
  await screen.findByRole("heading", { name: "Shared reader paper" });
  expect(screen.getByText("Reader abstract")).toBeVisible();
  await user.click(screen.getByRole("tab", { name: "Đọc PDF" }));
  expect(screen.getByTitle("PDF: Shared reader paper")).toHaveAttribute(
    "src",
    "http://localhost:8000/api/v1/projects/1/papers/9/pdf",
  );
  await user.click(screen.getByRole("tab", { name: "Dữ liệu bóc tách" }));
  expect(screen.getByText(/"sample_size": 42/)).toBeVisible();
  expect(screen.getByText("Reader markdown")).toBeVisible();
});
