import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { LitLensWorkspace } from "@/components/LitLensWorkspace";
import { StateBox } from "@/components/StateBox";
import { Modal } from "@/components/Modal";

const BASE = "http://localhost:8000";

describe("LitLens Editorial App Shell", () => {
  it("renders 4 steps, zero demo reset button, closes modal on Esc and restores focus", async () => {
    mswServer.use(
      http.get(`${BASE}/api/v1/projects`, () =>
        HttpResponse.json([
          {
            id: 1,
            name: "Dự án mặc định",
            research_question: null,
            inclusion_criteria: null,
            exclusion_criteria: null,
            extraction_schema_hash: "abc123",
            paper_count: 0,
            included_count: 0,
            pdf_count: 0,
            extracted_count: 0,
            created_at: "2026-12-02T00:00:00Z",
            updated_at: "2026-12-02T00:00:00Z",
          },
        ])
      ),
      http.get(`${BASE}/api/v1/projects/1`, () =>
        HttpResponse.json({
          id: 1,
          name: "Dự án mặc định",
          research_question: null,
          inclusion_criteria: null,
          exclusion_criteria: null,
          extraction_schema_hash: "abc123",
          paper_count: 0,
          included_count: 0,
          pdf_count: 0,
          extracted_count: 0,
          created_at: "2026-12-02T00:00:00Z",
          updated_at: "2026-12-02T00:00:00Z",
          extraction_schema: [],
        })
      ),
      http.get(`${BASE}/api/v1/projects/1/runs`, () => HttpResponse.json([])),
      http.get(`${BASE}/api/v1/projects/1/papers`, () =>
        HttpResponse.json({
          items: [],
          total: 0,
          page: 1,
          page_size: 20,
          total_pages: 1,
          included_count: 0,
          excluded_count: 0,
          pending_count: 0,
          pdf_count: 0,
          extracted_count: 0,
        })
      )
    );

    const user = userEvent.setup();
    render(<LitLensWorkspace />);

    await screen.findByRole("heading", { name: "Không gian nghiên cứu" });
    await user.click(screen.getByRole("button", { name: "Projects" }));
    await screen.findByRole("heading", { name: "Dự án mặc định" });

    expect(screen.getByRole("button", { name: /Search & Import/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Screening/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Data Extraction/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Synthesis/i })).toBeInTheDocument();
    expect(screen.queryByText(/Đặt lại/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Dữ liệu minh họa/i)).not.toBeInTheDocument();

    const projBtn = screen.getByRole("button", { name: /Quản lý dự án/i });
    projBtn.focus();
    await user.click(projBtn);

    expect(screen.getByRole("dialog", { name: /Quản lý Dự án/i })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(projBtn).toHaveFocus();
  });

  it("renders ErrorResponse message with retry button in StateBox", async () => {
    const onRetry = vi.fn();
    const user = userEvent.setup();
    render(
      <StateBox
        error="Không thể kết nối SQLite"
        onRetry={onRetry}
      />
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Không thể kết nối SQLite");
    await user.click(screen.getByRole("button", { name: /Thử lại/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders Modal and closes via close button", async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(
      <Modal open={true} onClose={onClose} title="Test Modal">
        <p>Body</p>
      </Modal>
    );
    await user.click(screen.getByRole("button", { name: "Đóng hộp thoại" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
