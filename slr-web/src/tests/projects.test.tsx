import React from "react";
import { describe, expect, it } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { LitLensWorkspace } from "@/components/LitLensWorkspace";

const BASE = "http://localhost:8000";

const DEFAULT_SCHEMA = [
  {
    key: "doi",
    label: "DOI",
    type: "string",
    required: true,
    description: "DOI chuẩn",
  },
];

describe("Module 0 — Projects, Dynamic Schema & DB Inspector", () => {
  it("creates project, adds dynamic schema field, switches project and opens DB inspector", async () => {
    const projectsStore = [
      {
        id: 1,
        name: "Dự án A",
        research_question: null as string | null,
        inclusion_criteria: null as string | null,
        exclusion_criteria: null as string | null,
        extraction_schema_hash: "h1",
        paper_count: 2,
        included_count: 1,
        pdf_count: 1,
        extracted_count: 0,
        created_at: "2026-12-02T00:00:00Z",
        updated_at: "2026-12-02T00:00:00Z",
        extraction_schema: [...DEFAULT_SCHEMA],
      },
    ];

    mswServer.use(
      http.get(`${BASE}/api/v1/projects`, () =>
        HttpResponse.json(
          projectsStore.map(({ extraction_schema: _s, ...summary }) => summary)
        )
      ),
      http.get(`${BASE}/api/v1/projects/:id`, ({ params }) => {
        const found = projectsStore.find((p) => p.id === Number(params.id));
        if (!found) {
          return HttpResponse.json(
            { code: "NOT_FOUND", message: "Missing", details: null },
            { status: 404 }
          );
        }
        return HttpResponse.json(found);
      }),
      http.post(`${BASE}/api/v1/projects`, async ({ request }) => {
        const body = (await request.json()) as { name: string };
        const created = {
          id: 2,
          name: body.name,
          research_question: null,
          inclusion_criteria: null,
          exclusion_criteria: null,
          extraction_schema_hash: "h2",
          paper_count: 0,
          included_count: 0,
          pdf_count: 0,
          extracted_count: 0,
          created_at: "2026-12-02T00:00:00Z",
          updated_at: "2026-12-02T00:00:00Z",
          extraction_schema: [...DEFAULT_SCHEMA],
        };
        projectsStore.push(created);
        return HttpResponse.json(created, { status: 201 });
      }),
      http.patch(`${BASE}/api/v1/projects/:id`, async ({ params, request }) => {
        const idx = projectsStore.findIndex((p) => p.id === Number(params.id));
        const body = (await request.json()) as Record<string, unknown>;
        const target = projectsStore[idx];
        if (!target) {
          return HttpResponse.json(
            { code: "NOT_FOUND", message: "Missing", details: null },
            { status: 404 }
          );
        }
        Object.assign(target, body, { extraction_schema_hash: "h_updated" });
        return HttpResponse.json(target);
      }),
      http.get(`${BASE}/api/v1/projects/:id/runs`, () => HttpResponse.json([])),
      http.get(`${BASE}/api/v1/projects/:id/papers`, ({ params }) => {
        const pid = Number(params.id);
        return HttpResponse.json({
          items:
            pid === 1
              ? [
                  {
                    id: 10,
                    project_id: 1,
                    doi: "10.1000/test1",
                    title: "Real SQLite Paper",
                    year: 2025,
                    authors: ["A"],
                    venue: null,
                    abstract: null,
                    citations: 5,
                    is_open_access: true,
                    oa_url: null,
                    screening_status: "include",
                    screening_reason: null,
                    status: "oa_downloaded",
                    possible_duplicate_of: null,
                    duplicate_similarity: null,
                    pdf_path: "/data/projects/1/pdfs/10.pdf",
                    pdf_error: null,
                    extraction_schema_hash: null,
                    extraction_edited: false,
                    extraction_error: null,
                    truncated_for_llm: false,
                    sources: ["openalex"],
                    created_at: "2026-12-02T00:00:00Z",
                    updated_at: "2026-12-02T00:00:00Z",
                  },
                ]
              : [],
          total: pid === 1 ? 1 : 0,
          page: 1,
          page_size: 100,
          total_pages: 1,
          included_count: pid === 1 ? 1 : 0,
          excluded_count: 0,
          pending_count: 0,
          pdf_count: pid === 1 ? 1 : 0,
          extracted_count: 0,
        });
      })
    );

    const user = userEvent.setup();
    render(<LitLensWorkspace />);

    await screen.findByRole("heading", { name: "Không gian nghiên cứu" });
    expect(screen.getByText("Lượt dùng paper trong dự án").nextElementSibling).toHaveTextContent("2");

    // Open DB inspector and check real SQLite paper row
    await user.click(screen.getByRole("button", { name: /Cơ sở dữ liệu/i }));
    await waitFor(() => {
      const dlg = screen.getByRole("dialog", { name: /Cơ sở dữ liệu/i });
      expect(within(dlg).getByText("Real SQLite Paper")).toBeInTheDocument();
    });
    await user.keyboard("{Escape}");

    // Open Project Modal -> create project -> add dynamic schema field
    await user.click(screen.getByRole("button", { name: /Quản lý dự án/i }));
    await user.type(screen.getByLabelText("Tên dự án mới"), "Dự án Mới");
    await user.click(screen.getByRole("button", { name: /^Tạo$/ }));

    await waitFor(() => {
      expect(screen.getAllByText(/Dự án Mới/).length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getByText("Lượt dùng paper trong dự án").nextElementSibling).toHaveTextContent("2");

    // Switch to RQ/PICO & Dynamic JSON Schema tab and add field
    await user.click(screen.getByRole("button", { name: /RQ\/PICO & Dynamic JSON Schema/i }));
    await user.click(screen.getByRole("button", { name: /Thêm trường/i }));
    const keyInput = screen.getByLabelText("Key trường 2");
    await user.clear(keyInput);
    await user.type(keyInput, "sample_size");
    await user.click(screen.getByRole("button", { name: /Lưu cấu hình dự án/i }));

    await waitFor(() => {
      expect(projectsStore[1]?.extraction_schema).toHaveLength(2);
    });
    expect(projectsStore[1]?.extraction_schema[1]?.key).toBe("sample_size");
  });
});
