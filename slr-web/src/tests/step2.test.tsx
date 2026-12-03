import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { Step2PdfManager } from "@/components/Step2PdfManager";

const BASE = "http://localhost:8000";

describe("Module 2 — Step 2 PDF Manager UI", () => {
  it("renders only included papers, displays 3 KPIs, uploads real PDF, and has no Mô phỏng button", async () => {
    const papers = [
      {
        id: 1,
        project_id: 1,
        doi: "10.1000/inc1",
        title: "Included Paywalled Paper",
        year: 2024,
        authors: ["Alice"],
        venue: null,
        abstract: null,
        citations: 10,
        is_open_access: false,
        oa_url: null,
        screening_status: "include",
        screening_reason: null,
        status: "manual_needed",
        possible_duplicate_of: null,
        duplicate_similarity: null,
        pdf_path: null as string | null,
        pdf_error: "Paywall HTML" as string | null,
        extraction_schema_hash: null,
        extraction_edited: false,
        extraction_error: null,
        truncated_for_llm: false,
        sources: ["openalex"],
        created_at: "2026-12-02T00:00:00Z",
        updated_at: "2026-12-02T00:00:00Z",
      },
    ];

    mswServer.use(
      http.get(`${BASE}/health`, () =>
        HttpResponse.json({
          status: "ok",
          db_ok: true,
          services: {
            gemini_configured: true,
            openalex_polite_pool: true,
            unpaywall_configured: true,
            semantic_scholar_key_configured: false,
            data_dir_writable: true,
          },
        })
      ),
      http.get(`${BASE}/api/v1/projects/1/papers`, ({ request }) => {
        const url = new URL(request.url);
        expect(url.searchParams.get("screening_status")).toBe("include");
        return HttpResponse.json({
          items: papers,
          total: papers.length,
          page: 1,
          page_size: 100,
          total_pages: 1,
          included_count: papers.length,
          excluded_count: 0,
          pending_count: 0,
          pdf_count: papers.filter((p) => p.pdf_path).length,
          extracted_count: 0,
        });
      }),
      http.post(`${BASE}/api/v1/projects/1/papers/1/pdf`, () => {
        papers[0]!.status = "manual_uploaded";
        papers[0]!.pdf_path = "/data/projects/1/pdfs/1.pdf";
        papers[0]!.pdf_error = null;
        return HttpResponse.json(papers[0]);
      })
    );

    const user = userEvent.setup();
    render(
      <Step2PdfManager
        projectId={1}
        onCountsChanged={vi.fn().mockResolvedValue(undefined)}
        onGoToStep3={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText("Included Paywalled Paper")).toBeInTheDocument();
    });

    expect(screen.getByTestId("m2-kpi-total")).toHaveTextContent("1");
    expect(screen.getByTestId("m2-kpi-haspdf")).toHaveTextContent("0");
    expect(screen.getByTestId("m2-kpi-manual")).toHaveTextContent("1");
    expect(screen.queryByText(/Mô phỏng/i)).not.toBeInTheDocument();

    const fileInput = screen.getByLabelText(
      /Tải PDF lên cho Included Paywalled Paper/i
    ) as HTMLInputElement;
    const pdfFile = new File(["%PDF-1.4 test"], "manual.pdf", {
      type: "application/pdf",
    });
    await user.upload(fileInput, pdfFile);

    await waitFor(() => {
      expect(screen.getByTestId("m2-kpi-haspdf")).toHaveTextContent("1");
    });
    expect(screen.getByTestId("m2-kpi-manual")).toHaveTextContent("0");
  });
});
