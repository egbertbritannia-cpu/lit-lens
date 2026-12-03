import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { DashboardOverview } from "@/components/DashboardOverview";

const stats = {
  project_id: 1, project_name: "Review A", research_question: "Câu hỏi A",
  inclusion_criteria: null, exclusion_criteria: null, total_papers: 0,
  screened_count: 0, included_count: 0, excluded_count: 0, pending_screening_count: 0,
  pdf_count: 0, missing_pdf_count: 0, extracted_count: 0, stale_schema_count: 0,
  duplicate_suspects_count: 0, library_duplicate_suspects_count: 0, library_sourced_count: 0,
};

describe("Tổng quan dự án", () => {
  it("shows zero progress and both ways to start a new project", async () => {
    mswServer.use(http.get("http://localhost:8000/api/v1/projects/1/dashboard", () => HttpResponse.json(stats)));
    const navigate = vi.fn();
    render(<DashboardOverview projectId={1} onSelectStep={navigate} />);
    const progress = await screen.findByRole("region", { name: "Tiến độ dự án" });
    expect(within(progress).getAllByText("0 / 0")).toHaveLength(3);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Tìm bài" }));
    expect(navigate).toHaveBeenLastCalledWith(1, null);
    await user.click(screen.getByRole("button", { name: "Chọn từ thư viện" }));
    expect(navigate).toHaveBeenLastCalledWith(5, null);
  });

  it("shows screened, PDF and extraction totals using the correct denominators", async () => {
    mswServer.use(http.get("http://localhost:8000/api/v1/projects/1/dashboard", () => HttpResponse.json({
      ...stats, total_papers: 10, screened_count: 7, included_count: 4, pdf_count: 3, extracted_count: 2,
    })));
    render(<DashboardOverview projectId={1} onSelectStep={vi.fn()} />);
    const progress = await screen.findByRole("region", { name: "Tiến độ dự án" });
    expect(within(progress).getByText("7 / 10")).toBeInTheDocument();
    expect(within(progress).getByText("3 / 4")).toBeInTheDocument();
    expect(within(progress).getByText("2 / 4")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tìm bài" })).not.toBeInTheDocument();
  });
});
