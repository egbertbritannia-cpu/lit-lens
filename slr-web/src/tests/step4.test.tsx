import React from "react";
import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { Step4Synthesis } from "@/components/Step4Synthesis";

const BASE = "http://localhost:8000";

describe("Module 4 — Step 4 Live PRISMA & Dynamic Synthesis UI", () => {
  it("renders live PRISMA card, dynamic schema columns, search filtering, and Phase 2 analysis gate without mock data", async () => {
    const rows = [
      {
        paper_id: 1,
        doi: "10.1000/a",
        title: "Clinical AI Benchmark",
        year: 2025,
        authors: ["Chen"],
        extraction_schema_hash: "h1",
        schema_stale: false,
        extracted_json: {
          doi: "10.1000/a",
          sample_size: "12,000 patients",
        },
      },
      {
        paper_id: 2,
        doi: "10.1000/b",
        title: "Radiology Transformer",
        year: 2024,
        authors: ["Patel"],
        extraction_schema_hash: "h1",
        schema_stale: false,
        extracted_json: {
          doi: "10.1000/b",
          sample_size: "4,500 scans",
        },
      },
    ];

    mswServer.use(
      http.get(`${BASE}/api/v1/projects/1/prisma`, () =>
        HttpResponse.json({
          project_id: 1,
          identification: {
            total_records_identified: 10,
            records_by_source: { openalex: 10 },
            duplicates_removed: 2,
            existing_skipped: 0,
            unique_records_screened: 8,
          },
          screening: {
            pending: 2,
            excluded: 2,
            included: 4,
            excluded_by_reason: { "Out of scope": 2 },
          },
          retrieval: {
            sought_for_retrieval: 4,
            retrieved: 3,
            not_retrieved: 1,
          },
          extraction: {
            extracted: 2,
            ocr_needed: 1,
            pending_extraction: 0,
          },
        })
      ),
      http.get(`${BASE}/api/v1/projects/1/synthesis`, ({ request }) => {
        const q = new URL(request.url).searchParams.get("search")?.toLowerCase() ?? "";
        const filtered = q
          ? rows.filter((r) => r.title.toLowerCase().includes(q))
          : rows;
        return HttpResponse.json({
          project_id: 1,
          extraction_schema_hash: "h1",
          columns: [
            {
              key: "doi",
              label: "DOI",
              type: "string",
              required: true,
              description: "DOI",
            },
            {
              key: "sample_size",
              label: "Cỡ mẫu",
              type: "string",
              required: true,
              description: "Sample size",
            },
          ],
          rows: filtered,
        });
      })
    );

    const user = userEvent.setup();
    render(<Step4Synthesis projectId={1} />);

    await waitFor(() => {
      expect(screen.getByText("Clinical AI Benchmark")).toBeInTheDocument();
    });

    // Dynamic column header + cell rendered
    expect(screen.getByText("Cỡ mẫu")).toBeInTheDocument();
    expect(screen.getByText("12,000 patients")).toBeInTheDocument();
    expect(screen.getByText("Out of scope: 2")).toBeInTheDocument();

    // Search filters matrix
    const searchInput = screen.getByLabelText("Tìm kiếm trong ma trận");
    await user.type(searchInput, "Radiology");
    await waitFor(() => {
      expect(screen.queryByText("Clinical AI Benchmark")).not.toBeInTheDocument();
    });
    expect(screen.getByText("Radiology Transformer")).toBeInTheDocument();

    // Analysis tab shows Phase 2 gate & zero mock Sepsis/MedFuse-T strings
    await user.click(screen.getByRole("button", { name: /Phân tích/i }));
    expect(screen.getByText(/Phase 2 — Chưa kích hoạt/i)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/MedFuse-T|Sepsis|FedMedGNN/i);
  });
});
