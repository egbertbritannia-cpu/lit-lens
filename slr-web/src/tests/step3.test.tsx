import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { Step3Extraction } from "@/components/Step3Extraction";

const BASE = "http://localhost:8000";

const SCHEMA = [
  {
    key: "doi",
    label: "DOI",
    type: "string" as const,
    required: true,
    description: "DOI",
  },
  {
    key: "sample_size",
    label: "Cỡ mẫu",
    type: "string" as const,
    required: true,
    description: "Sample size",
  },
];

describe("Module 3 — Step 3 Extraction UI", () => {
  it("disables Phase 2 parser/model options, shows Cần OCR badge, displays Markdown & dynamic cards, and saves manual JSON edit", async () => {
    const papers = [
      {
        id: 1,
        project_id: 1,
        doi: "10.1000/ext1",
        title: "Extracted Dynamic Paper",
        year: 2025,
        authors: ["Alice"],
        venue: null,
        abstract: null,
        citations: 20,
        is_open_access: true,
        oa_url: null,
        screening_status: "include",
        screening_reason: null,
        status: "extracted",
        possible_duplicate_of: null,
        duplicate_similarity: null,
        pdf_path: "/data/projects/1/pdfs/1.pdf",
        pdf_error: null,
        extraction_schema_hash: "h1",
        extraction_edited: false,
        extraction_error: null,
        truncated_for_llm: false,
        sources: ["openalex"],
        created_at: "2026-12-02T00:00:00Z",
        updated_at: "2026-12-02T00:00:00Z",
        markdown_content: "# Section 1\nReal Markdown content from PyMuPDF",
        extracted_json: {
          doi: "10.1000/ext1",
          sample_size: "1,000 patients",
        },
        source_records: [],
      },
      {
        id: 2,
        project_id: 1,
        doi: "10.1000/scan2",
        title: "Scanned Paper",
        year: 2024,
        authors: ["Bob"],
        venue: null,
        abstract: null,
        citations: 5,
        is_open_access: false,
        oa_url: null,
        screening_status: "include",
        screening_reason: null,
        status: "ocr_needed",
        possible_duplicate_of: null,
        duplicate_similarity: null,
        pdf_path: "/data/projects/1/pdfs/2.pdf",
        pdf_error: null,
        extraction_schema_hash: null,
        extraction_edited: false,
        extraction_error: "PDF dạng ảnh quét: Cần OCR",
        truncated_for_llm: false,
        sources: ["openalex"],
        created_at: "2026-12-02T00:00:00Z",
        updated_at: "2026-12-02T00:00:00Z",
        markdown_content: null,
        extracted_json: null,
        source_records: [],
      },
    ];

    mswServer.use(
      http.get(`${BASE}/api/v1/projects/1/papers`, () =>
        HttpResponse.json({
          items: papers,
          total: 2,
          page: 1,
          page_size: 100,
          total_pages: 1,
          included_count: 2,
          excluded_count: 0,
          pending_count: 0,
          pdf_count: 2,
          extracted_count: 1,
        })
      ),
      http.get(`${BASE}/api/v1/projects/1/papers/:pid`, ({ params }) => {
        const found = papers.find((p) => p.id === Number(params.pid));
        return HttpResponse.json(found);
      }),
      http.patch(
        `${BASE}/api/v1/projects/1/papers/1/extraction`,
        async ({ request }) => {
          const body = (await request.json()) as {
            extracted_json: Record<string, string>;
          };
          papers[0]!.extracted_json = body.extracted_json as typeof papers[0]["extracted_json"];
          papers[0]!.extraction_edited = true;
          return HttpResponse.json(papers[0]);
        }
      )
    );

    const user = userEvent.setup();
    render(
      <Step3Extraction
        projectId={1}
        extractionSchema={SCHEMA}
        extractionSchemaHash="h1"
        onCountsChanged={vi.fn().mockResolvedValue(undefined)}
        onGoToStep4={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText("1,000 patients")).toBeInTheDocument();
    });

    // Phase 2 dropdown options disabled
    expect(screen.getByRole("option", { name: /Docling/i })).toBeDisabled();
    expect(screen.getByRole("option", { name: /Marker/i })).toBeDisabled();
    expect(screen.getByRole("option", { name: /GPT-4o-mini/i })).toBeDisabled();

    // OCR badge shown
    expect(screen.getByText("Cần OCR")).toBeInTheDocument();

    // Markdown tab renders real markdown
    await user.click(screen.getByRole("button", { name: "Markdown" }));
    expect(
      screen.getByText(/Real Markdown content from PyMuPDF/)
    ).toBeInTheDocument();

    // Back to JSON tab & edit JSON
    await user.click(screen.getByRole("button", { name: "JSON" }));
    await user.click(screen.getByRole("button", { name: /Chỉnh sửa/i }));
    const editor = screen.getByLabelText("Chỉnh sửa JSON bóc tách");
    await user.clear(editor);
    await user.click(editor);
    await user.paste('{"doi":"10.1000/ext1","sample_size":"2,500 ICU stays"}');
    await user.click(screen.getByRole("button", { name: /Lưu JSON/i }));

    await waitFor(() => {
      expect(screen.getByText("2,500 ICU stays")).toBeInTheDocument();
    });
  });

  it("syncs editJsonText after single-paper extraction so clicking Chỉnh sửa shows newly extracted JSON", async () => {
    const paper = {
      id: 10,
      project_id: 1,
      doi: "10.1000/single",
      title: "Unextracted Paper With PDF",
      year: 2025,
      authors: ["Carol"],
      venue: null,
      abstract: null,
      citations: 12,
      is_open_access: true,
      oa_url: null,
      screening_status: "include",
      screening_reason: null,
      status: "oa_downloaded",
      possible_duplicate_of: null,
      duplicate_similarity: null,
      pdf_path: "/data/projects/1/pdfs/10.pdf",
      pdf_error: null,
      extraction_schema_hash: null as string | null,
      extraction_edited: false,
      extraction_error: null,
      truncated_for_llm: false,
      sources: ["openalex"],
      created_at: "2026-12-02T00:00:00Z",
      updated_at: "2026-12-02T00:00:00Z",
      markdown_content: null as string | null,
      extracted_json: null as Record<string, unknown> | null,
      source_records: [],
    };

    mswServer.use(
      http.get(`${BASE}/api/v1/projects/1/papers`, () =>
        HttpResponse.json({
          items: [paper],
          total: 1,
          page: 1,
          page_size: 100,
          total_pages: 1,
          included_count: 1,
          excluded_count: 0,
          pending_count: 0,
          pdf_count: 1,
          extracted_count: paper.status === "extracted" ? 1 : 0,
        })
      ),
      http.get(`${BASE}/api/v1/projects/1/papers/10`, () => HttpResponse.json(paper)),
      http.post(`${BASE}/api/v1/projects/1/papers/10/extract`, () => {
        paper.status = "extracted";
        paper.extraction_schema_hash = "h1";
        paper.markdown_content = "# Single Extraction Markdown";
        paper.extracted_json = {
          doi: "10.1000/single",
          sample_size: "420 ICU cases",
        };
        return HttpResponse.json(paper);
      }),
      http.patch(
        `${BASE}/api/v1/projects/1/papers/10/extraction`,
        async ({ request }) => {
          const body = (await request.json()) as {
            extracted_json: Record<string, unknown>;
          };
          paper.extracted_json = body.extracted_json;
          paper.extraction_edited = true;
          return HttpResponse.json(paper);
        }
      )
    );

    const user = userEvent.setup();
    render(
      <Step3Extraction
        projectId={1}
        extractionSchema={SCHEMA}
        extractionSchemaHash="h1"
        onCountsChanged={vi.fn().mockResolvedValue(undefined)}
        onGoToStep4={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /Bóc tách JSON ngay/i })
      ).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Bóc tách JSON ngay/i }));

    await waitFor(() => {
      expect(screen.getByText("420 ICU cases")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Chỉnh sửa/i }));
    const editor = screen.getByLabelText("Chỉnh sửa JSON bóc tách") as HTMLTextAreaElement;
    expect(editor.value).not.toBe("{}");
    expect(editor.value).toContain("420 ICU cases");

    await user.clear(editor);
    await user.click(editor);
    await user.paste('{"doi":"10.1000/single","sample_size":"888 ICU cases"}');
    await user.click(screen.getByRole("button", { name: /Lưu JSON/i }));

    await waitFor(() => {
      expect(screen.getByText("888 ICU cases")).toBeInTheDocument();
    });
  });
});
