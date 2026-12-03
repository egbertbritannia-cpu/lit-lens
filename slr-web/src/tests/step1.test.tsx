import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { mswServer } from "./setup";
import { Step1SearchScreen } from "@/components/Step1SearchScreen";

const BASE = "http://localhost:8000";

describe("Module 1 — Step 1 Search & Screening UI", () => {
  it("opens comparison for a legacy duplicate from the dashboard filter", async () => {
    const navigate = vi.fn();
    const notify = vi.fn();
    let workFilter: string | null = null;
    mswServer.use(
      http.get(`${BASE}/api/v1/projects/1/runs`, () => HttpResponse.json([])),
      http.get(`${BASE}/api/v1/projects/1/papers`, ({ request }) => {
        workFilter = new URL(request.url).searchParams.get("work_filter");
        return HttpResponse.json({ items: [{ id: 7, project_id: 1, title: "Bài cũ", authors: [], sources: [],
          doi: null, year: null, citations: 0, is_open_access: false, screening_status: "pending",
          possible_duplicate_of: 6, duplicate_similarity: 0.9, created_at: "2026-01-01T00:00:00Z" }],
          total: 1, page: 1, page_size: 20, total_pages: 1, included_count: 0, excluded_count: 0,
          pending_count: 1, pdf_count: 0, extracted_count: 0 });
      }),
      http.post(`${BASE}/api/v1/projects/1/papers/7/prepare-duplicate`, () => HttpResponse.json({ prepared: true }))
    );
    render(<Step1SearchScreen projectId={1} initialDashboardFilter="legacy_duplicates"
      onCountsChanged={vi.fn().mockResolvedValue(undefined)} onGoToStep2={vi.fn()}
      onGoToDuplicates={navigate} onNotify={notify} />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "So sánh cặp bài" }));
    await waitFor(() => expect(navigate).toHaveBeenCalledOnce());
    expect(workFilter).toBe("legacy_duplicates");
    expect(notify).not.toHaveBeenCalled();
  });

  it("validates query, escapes XSS safely, renders Nghi trùng badge, screens Include, and supports Undo delete", async () => {
    let papersDb = [
      {
        id: 1,
        project_id: 1,
        doi: "10.1000/xss",
        title: "<script>alert(1)</script> Sepsis ML",
        year: 2025,
        authors: ["Chen, L."],
        venue: "Nature",
        abstract: "<img src=x onerror=alert(2)> Clinical EHR abstract",
        citations: 120,
        is_open_access: true,
        oa_url: "https://oa.org/1.pdf",
        screening_status: "pending",
        screening_reason: null as string | null,
        status: "metadata_only",
        possible_duplicate_of: 99,
        duplicate_similarity: 0.91,
        pdf_path: null,
        pdf_error: null,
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
      http.get(`${BASE}/api/v1/projects/1/runs`, () => HttpResponse.json([])),
      http.get(`${BASE}/api/v1/projects/1/papers`, () => {
        const inc = papersDb.filter((p) => p.screening_status === "include").length;
        return HttpResponse.json({
          items: papersDb,
          total: papersDb.length,
          page: 1,
          page_size: 20,
          total_pages: 1,
          included_count: inc,
          excluded_count: 0,
          pending_count: papersDb.length - inc,
          pdf_count: 0,
          extracted_count: 0,
        });
      }),
      http.post(`${BASE}/api/v1/queries/validate`, async ({ request }) => {
        const body = (await request.json()) as { boolean_query: string };
        const bad = body.boolean_query.includes("AND") && body.boolean_query.trim().endsWith("AND");
        return HttpResponse.json({
          valid: !bad,
          errors: bad ? ["Thiếu toán hạng sau AND"] : [],
        });
      }),
      http.patch(
        `${BASE}/api/v1/projects/1/papers/1/screening`,
        async ({ request }) => {
          const body = (await request.json()) as {
            screening_status: string;
            screening_reason: string | null;
          };
          const target = papersDb[0]!;
          target.screening_status = body.screening_status;
          target.screening_reason = body.screening_reason;
          return HttpResponse.json(target);
        }
      ),
      http.delete(`${BASE}/api/v1/projects/1/papers/1`, () => {
        const removed = papersDb[0]!;
        papersDb = [];
        return HttpResponse.json(removed);
      }),
      http.post(`${BASE}/api/v1/projects/1/papers/1/restore`, () => {
        papersDb = [
          {
            id: 1,
            project_id: 1,
            doi: "10.1000/xss",
            title: "<script>alert(1)</script> Sepsis ML",
            year: 2025,
            authors: ["Chen, L."],
            venue: "Nature",
            abstract: "<img src=x onerror=alert(2)> Clinical EHR abstract",
            citations: 120,
            is_open_access: true,
            oa_url: "https://oa.org/1.pdf",
            screening_status: "include",
            screening_reason: null,
            status: "metadata_only",
            possible_duplicate_of: 99,
            duplicate_similarity: 0.91,
            pdf_path: null,
            pdf_error: null,
            extraction_schema_hash: null,
            extraction_edited: false,
            extraction_error: null,
            truncated_for_llm: false,
            sources: ["openalex"],
            created_at: "2026-12-02T00:00:00Z",
            updated_at: "2026-12-02T00:00:00Z",
          },
        ];
        return HttpResponse.json(papersDb[0]);
      })
    );

    const user = userEvent.setup();
    render(
      <Step1SearchScreen
        projectId={1}
        onCountsChanged={vi.fn().mockResolvedValue(undefined)}
        onGoToStep2={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(
        screen.getByText("<script>alert(1)</script> Sepsis ML")
      ).toBeInTheDocument();
    });

    // No raw <script> element executed
    expect(document.querySelector("script")).toBeNull();
    // "Nghi trùng" badge shown
    expect(screen.getAllByText("Nghi trùng").length).toBeGreaterThanOrEqual(1);
    // Google Scholar disabled
    expect(
      screen.getByRole("button", { name: /Google Scholar/i })
    ).toBeDisabled();

    // Invalid boolean disables Cào dữ liệu
    const textarea = screen.getByLabelText("Boolean query");
    await user.type(textarea, "sepsis AND");
    await waitFor(() => {
      expect(screen.getByText("Thiếu toán hạng sau AND")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /Cào dữ liệu/i })).toBeDisabled();

    // Screen Include updates Step 2 CTA count
    await user.click(screen.getByRole("button", { name: /Giữ \(Include\)/i }));
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /Sang Bước 2 \(1 bài Giữ\)/i })
      ).toBeEnabled();
    });

    // Soft delete + Undo restore
    await user.click(screen.getByRole("button", { name: /Xóa bài/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Hoàn tác" })).toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: "Hoàn tác" }));
    await waitFor(() => {
      expect(
        screen.getByText("<script>alert(1)</script> Sepsis ML")
      ).toBeInTheDocument();
    });
  });

  it("renders active project RQ/PICO criteria, run timestamps, and triggers re-run via Chạy lại", async () => {
    const historicalRun = {
      id: 7,
      project_id: 1,
      created_at: "2026-12-01T10:30:00Z",
      started_at: "2026-12-01T10:30:01Z",
      finished_at: "2026-12-01T10:30:05Z",
      status: "done",
      keyword: "sepsis ml",
      boolean_query: '("sepsis") AND ("ml")',
      run_fingerprint: "fp7",
      sources: ["openalex"],
      year_from: 2020,
      year_to: 2025,
      min_citations: 10,
      only_open_access: true,
      dedup_enabled: true,
      max_results: 50,
      progress_json: {},
      n_identified_total: 12,
      n_by_source: { openalex: 12 },
      n_duplicates: 2,
      n_existing_skipped: 0,
      n_new: 10,
      n_filtered_out: 0,
      error: null,
      source_errors: null,
      api_versions: null,
    };
    const runsDb = [historicalRun];
    let postedRunPayload: Record<string, unknown> | null = null;

    mswServer.use(
      http.get(`${BASE}/api/v1/projects/1/runs`, () => HttpResponse.json(runsDb)),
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
      ),
      http.post(`${BASE}/api/v1/queries/validate`, () =>
        HttpResponse.json({ valid: true, errors: [] })
      ),
      http.post(`${BASE}/api/v1/projects/1/runs`, async ({ request }) => {
        postedRunPayload = (await request.json()) as Record<string, unknown>;
        const rerun = {
          ...historicalRun,
          id: 8,
          created_at: "2026-12-02T08:00:00Z",
          status: "done",
          n_new: 0,
          n_existing_skipped: 10,
        };
        runsDb.unshift(rerun);
        return HttpResponse.json({ run_id: 8, status: "done" }, { status: 202 });
      }),
      http.get(`${BASE}/api/v1/runs/8`, () => HttpResponse.json(runsDb[0]))
    );

    const user = userEvent.setup();
    render(
      <Step1SearchScreen
        projectId={1}
        researchQuestion="P: ICU adults, I: ML sepsis model, O: AUROC"
        inclusionCriteria="Peer-reviewed human ICU cohorts"
        exclusionCriteria="Pediatric or animal studies"
        onCountsChanged={vi.fn().mockResolvedValue(undefined)}
        onGoToStep2={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId("screening-criteria-banner")).toBeInTheDocument();
    });
    expect(
      screen.getByText(/P: ICU adults, I: ML sepsis model, O: AUROC/)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Peer-reviewed human ICU cohorts/)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Pediatric or animal studies/)
    ).toBeInTheDocument();

    // Timestamp rendered with <time dateTime=...>
    const timeEl = document.querySelector('time[datetime="2026-12-01T10:30:00Z"]');
    expect(timeEl).not.toBeNull();

    // Click Chạy lại -> pre-populates search form and triggers POST /runs
    await user.click(screen.getByRole("button", { name: /Chạy lại/i }));

    await waitFor(() => {
      expect(postedRunPayload).not.toBeNull();
    });
    expect(postedRunPayload).toMatchObject({
      keyword: "sepsis ml",
      boolean_query: '("sepsis") AND ("ml")',
      sources: ["openalex"],
      year_from: 2020,
      year_to: 2025,
      min_citations: 10,
      only_open_access: true,
      dedup: true,
      max_results: 50,
    });
    expect(
      (screen.getByLabelText(/Từ khóa/i) as HTMLInputElement).value
    ).toBe("sepsis ml");
    expect(
      (screen.getByLabelText("Boolean query") as HTMLTextAreaElement).value
    ).toBe('("sepsis") AND ("ml")');
  });
});
