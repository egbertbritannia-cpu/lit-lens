"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Download,
  Loader2,
  Lock,
  Plus,
  Radar,
  Search,
  Trash2,
  Unlock,
  Wand2,
  XCircle,
} from "lucide-react";
import { PaperReader } from "@/components/PaperReader";
import { RunHistoryPanel } from "@/components/RunHistoryPanel";
import { StateBox } from "@/components/StateBox";
import { apiClient, getApiBaseUrl, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type { DashboardFilter } from "./DashboardOverview";

type PaperSummary = components["schemas"]["PaperSummary"];
type RunDetail = components["schemas"]["RunDetail"];
type ScreeningStatus = PaperSummary["screening_status"];

interface Step1SearchScreenProps {
  projectId: number;
  view?: "search" | "screening";
  onOpenPaper?: (paperId: number) => void;
  initialDashboardFilter?: DashboardFilter | null;
  researchQuestion?: string | null;
  inclusionCriteria?: string | null;
  exclusionCriteria?: string | null;
  onCountsChanged: () => Promise<void>;
  onGoToStep2: () => void;
  onGoToDuplicates?: () => void;
  onNotify: (
    message: string,
    type?: "success" | "info" | "warning" | "error",
  ) => void;
}

export function Step1SearchScreen({
  projectId,
  view,
  onOpenPaper,
  initialDashboardFilter,
  researchQuestion,
  inclusionCriteria,
  exclusionCriteria,
  onCountsChanged,
  onGoToStep2,
  onGoToDuplicates,
  onNotify,
}: Step1SearchScreenProps) {
  const [keyword, setKeyword] = useState("");
  const [booleanQuery, setBooleanQuery] = useState("");
  const [syntaxValid, setSyntaxValid] = useState(true);
  const [syntaxErrors, setSyntaxErrors] = useState<string[]>([]);
  const [expanding, setExpanding] = useState(false);

  const [useOpenAlex, setUseOpenAlex] = useState(true);
  const [useS2, setUseS2] = useState(true);
  const [yearFrom, setYearFrom] = useState<string>("");
  const [yearTo, setYearTo] = useState<string>("");
  const [minCitations, setMinCitations] = useState<string>("0");
  const [onlyOa, setOnlyOa] = useState(false);
  const [dedup, setDedup] = useState(true);
  const [maxResults, setMaxResults] = useState<string>("");

  const [activeRun, setActiveRun] = useState<RunDetail | null>(null);
  const [runs, setRuns] = useState<RunDetail[]>([]);

  const [papers, setPapers] = useState<PaperSummary[]>([]);
  const [totalPapers, setTotalPapers] = useState(0);
  const [includedCount, setIncludedCount] = useState(0);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [sortBy, setSortBy] = useState<
    "created_at" | "citations" | "year" | "title"
  >("created_at");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [searchFilter, setSearchFilter] = useState("");
  const [screeningFilter, setScreeningFilter] = useState<ScreeningStatus | "">(
    initialDashboardFilter === "pending" ? "pending" : "",
  );
  const [workFilter, setWorkFilter] = useState<
    "missing_pdf" | "extracted" | "stale_schema" | "legacy_duplicates" | null
  >(
    initialDashboardFilter === "missing_pdf" ||
      initialDashboardFilter === "extracted" ||
      initialDashboardFilter === "stale_schema" ||
      initialDashboardFilter === "legacy_duplicates"
      ? initialDashboardFilter
      : null,
  );
  const [possibleDupOnly, setPossibleDupOnly] = useState(false);

  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [loadingPapers, setLoadingPapers] = useState(true);
  const [papersError, setPapersError] = useState<string | null>(null);
  const [abstractPaper, setAbstractPaper] = useState<PaperSummary | null>(null);
  const [deletedUndoPaper, setDeletedUndoPaper] = useState<PaperSummary | null>(
    null,
  );
  const [excludeReasonDraft, setExcludeReasonDraft] = useState<
    Record<number, string>
  >({});
  const [preparingDuplicate, setPreparingDuplicate] = useState<number | null>(
    null,
  );

  async function prepareDuplicate(paperId: number) {
    setPreparingDuplicate(paperId);
    try {
      unwrapOrThrow(
        await apiClient.POST(
          "/api/v1/projects/{project_id}/papers/{paper_id}/prepare-duplicate",
          {
            params: { path: { project_id: projectId, paper_id: paperId } },
          },
        ),
      );
      await onCountsChanged();
      onGoToDuplicates?.();
    } catch (err) {
      onNotify(
        err instanceof Error
          ? err.message
          : "Không thể chuẩn bị cặp nghi trùng.",
        "error",
      );
    } finally {
      setPreparingDuplicate(null);
    }
  }

  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchPapers = useCallback(async () => {
    setLoadingPapers(true);
    setPapersError(null);
    try {
      const res = unwrapOrThrow(
        await apiClient.GET("/api/v1/projects/{project_id}/papers", {
          params: {
            path: { project_id: projectId },
            query: {
              page,
              page_size: 20,
              sort_by: sortBy,
              sort_dir: sortDir,
              search: searchFilter.trim() || undefined,
              screening_status: screeningFilter || undefined,
              work_filter: workFilter || undefined,
              possible_duplicate_only: possibleDupOnly || undefined,
            },
          },
        }),
      );
      setPapers(res.items);
      setTotalPapers(res.total);
      setTotalPages(res.total_pages);
      setIncludedCount(res.included_count);
    } catch (err) {
      setPapersError(
        err instanceof Error ? err.message : "Không thể tải danh sách bài báo.",
      );
    } finally {
      setLoadingPapers(false);
    }
  }, [
    projectId,
    page,
    sortBy,
    sortDir,
    searchFilter,
    screeningFilter,
    possibleDupOnly,
    workFilter,
  ]);

  const fetchRuns = useCallback(async () => {
    try {
      const list = unwrapOrThrow(
        await apiClient.GET("/api/v1/projects/{project_id}/runs", {
          params: { path: { project_id: projectId } },
        }),
      );
      setRuns(list);
      const running = list.find(
        (r) => r.status === "queued" || r.status === "running",
      );
      if (running) {
        setActiveRun(running);
      }
    } catch {
      // Non-blocking
    }
  }, [projectId]);

  useEffect(() => {
    setPage(1);
    setSelectedIds([]);
    setActiveRun(null);
  }, [projectId]);

  useEffect(() => {
    void fetchPapers();
  }, [fetchPapers]);

  useEffect(() => {
    void fetchRuns();
  }, [fetchRuns]);

  // Debounced live syntax validation
  useEffect(() => {
    const trimmed = booleanQuery.trim();
    if (!trimmed) {
      setSyntaxValid(false);
      setSyntaxErrors(["Nhập truy vấn Boolean trước khi cào dữ liệu."]);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const res = unwrapOrThrow(
          await apiClient.POST("/api/v1/queries/validate", {
            body: { boolean_query: trimmed },
          }),
        );
        setSyntaxValid(res.valid);
        setSyntaxErrors(res.errors ?? []);
      } catch {
        // Keep last state
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [booleanQuery]);

  // Poll active run
  useEffect(() => {
    if (
      !activeRun ||
      (activeRun.status !== "queued" && activeRun.status !== "running")
    ) {
      if (pollTimerRef.current) {
        clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
      return;
    }

    const timer = setInterval(async () => {
      try {
        const detail = unwrapOrThrow(
          await apiClient.GET("/api/v1/runs/{run_id}", {
            params: { path: { run_id: activeRun.id } },
          }),
        );
        setActiveRun(detail);
        if (detail.status !== "queued" && detail.status !== "running") {
          clearInterval(timer);
          await fetchPapers();
          await fetchRuns();
          await onCountsChanged();
          if (detail.status === "done") {
            onNotify(
              `Cào hoàn tất: ${detail.n_identified_total} tìm thấy, ${detail.n_new} bài mới.`,
              "success",
            );
          } else if (detail.status === "partial") {
            onNotify(
              `Hoàn tất một phần (${detail.n_new} bài mới). Một nguồn gặp giới hạn.`,
              "warning",
            );
          } else if (detail.status === "failed") {
            onNotify(detail.error ?? "Lượt cào thất bại.", "error");
          }
        }
      } catch {
        // Keep polling
      }
    }, 1000);
    pollTimerRef.current = timer;
    return () => clearInterval(timer);
  }, [activeRun, fetchPapers, fetchRuns, onCountsChanged, onNotify]);

  async function handleExpand() {
    const kw = keyword.trim();
    if (!kw) {
      onNotify("Nhập từ khóa trước khi mở rộng.", "warning");
      return;
    }
    setExpanding(true);
    try {
      const res = unwrapOrThrow(
        await apiClient.POST("/api/v1/queries/expand", {
          body: { keyword: kw, language: "en" },
        }),
      );
      setBooleanQuery(res.boolean_query);
      onNotify("AI đã mở rộng từ khóa thành Boolean query.", "success");
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Không thể mở rộng từ khóa.",
        "error",
      );
    } finally {
      setExpanding(false);
    }
  }

  async function submitRun(payload: {
    keyword: string;
    boolean_query: string;
    sources: Array<"openalex" | "semantic_scholar">;
    year_from: number | null;
    year_to: number | null;
    min_citations: number;
    only_open_access: boolean;
    dedup: boolean;
    max_results: number | null;
  }) {
    if (payload.sources.length === 0) {
      onNotify("Chọn tối thiểu 1 nguồn dữ liệu.", "warning");
      return;
    }
    try {
      const created = unwrapOrThrow(
        await apiClient.POST("/api/v1/projects/{project_id}/runs", {
          params: { path: { project_id: projectId } },
          body: payload,
        }),
      );
      const runDetail = unwrapOrThrow(
        await apiClient.GET("/api/v1/runs/{run_id}", {
          params: { path: { run_id: created.run_id } },
        }),
      );
      setActiveRun(runDetail);
      await fetchRuns();
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Không thể khởi chạy cào dữ liệu.",
        "error",
      );
    }
  }

  async function handleStartRun() {
    const sources: Array<"openalex" | "semantic_scholar"> = [];
    if (useOpenAlex) sources.push("openalex");
    if (useS2) sources.push("semantic_scholar");
    await submitRun({
      keyword: keyword.trim() || booleanQuery.trim().slice(0, 200),
      boolean_query: booleanQuery.trim(),
      sources,
      year_from: yearFrom ? Number(yearFrom) : null,
      year_to: yearTo ? Number(yearTo) : null,
      min_citations: minCitations ? Number(minCitations) : 0,
      only_open_access: onlyOa,
      dedup,
      max_results: maxResults ? Number(maxResults) : null,
    });
  }

  async function handleRerun(run: RunDetail) {
    const validSources = run.sources.filter(
      (s): s is "openalex" | "semantic_scholar" =>
        s === "openalex" || s === "semantic_scholar",
    );
    setKeyword(run.keyword);
    setBooleanQuery(run.boolean_query);
    setUseOpenAlex(validSources.includes("openalex"));
    setUseS2(validSources.includes("semantic_scholar"));
    setYearFrom(run.year_from != null ? String(run.year_from) : "");
    setYearTo(run.year_to != null ? String(run.year_to) : "");
    setMinCitations(String(run.min_citations ?? 0));
    setOnlyOa(Boolean(run.only_open_access));
    setDedup(Boolean(run.dedup_enabled));
    setMaxResults(run.max_results != null ? String(run.max_results) : "");

    await submitRun({
      keyword: run.keyword,
      boolean_query: run.boolean_query,
      sources: validSources,
      year_from: run.year_from ?? null,
      year_to: run.year_to ?? null,
      min_citations: run.min_citations ?? 0,
      only_open_access: Boolean(run.only_open_access),
      dedup: Boolean(run.dedup_enabled),
      max_results: run.max_results ?? null,
    });
  }

  async function handleCancelRun() {
    if (!activeRun) return;
    try {
      const updated = unwrapOrThrow(
        await apiClient.POST("/api/v1/runs/{run_id}/cancel", {
          params: { path: { run_id: activeRun.id } },
        }),
      );
      setActiveRun(updated);
      onNotify("Đã gửi yêu cầu hủy lượt chạy.", "info");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Không thể hủy.", "error");
    }
  }

  async function handleScreen(paperId: number, status: ScreeningStatus) {
    try {
      const reason =
        status === "exclude" ? excludeReasonDraft[paperId] || null : null;
      await apiClient.PATCH(
        "/api/v1/projects/{project_id}/papers/{paper_id}/screening",
        {
          params: { path: { project_id: projectId, paper_id: paperId } },
          body: { screening_status: status, screening_reason: reason },
        },
      );
      await fetchPapers();
      await onCountsChanged();
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Lỗi cập nhật sàng lọc.",
        "error",
      );
    }
  }

  async function handleBulkScreen(status: ScreeningStatus) {
    if (selectedIds.length === 0) return;
    try {
      unwrapOrThrow(
        await apiClient.POST(
          "/api/v1/projects/{project_id}/papers/bulk-screening",
          {
            params: { path: { project_id: projectId } },
            body: { paper_ids: selectedIds, screening_status: status },
          },
        ),
      );
      setSelectedIds([]);
      await fetchPapers();
      await onCountsChanged();
      onNotify(`Đã cập nhật ${selectedIds.length} bài báo.`, "success");
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Lỗi cập nhật hàng loạt.",
        "error",
      );
    }
  }

  async function handleDeletePaper(paper: PaperSummary) {
    try {
      unwrapOrThrow(
        await apiClient.DELETE(
          "/api/v1/projects/{project_id}/papers/{paper_id}",
          {
            params: { path: { project_id: projectId, paper_id: paper.id } },
          },
        ),
      );
      setDeletedUndoPaper(paper);
      await fetchPapers();
      await onCountsChanged();
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Lỗi xóa bài báo.",
        "error",
      );
    }
  }

  async function handleRestorePaper(paperId: number) {
    try {
      unwrapOrThrow(
        await apiClient.POST(
          "/api/v1/projects/{project_id}/papers/{paper_id}/restore",
          {
            params: { path: { project_id: projectId, paper_id: paperId } },
          },
        ),
      );
      setDeletedUndoPaper(null);
      await fetchPapers();
      await onCountsChanged();
      onNotify("Đã khôi phục bài báo.", "success");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Lỗi khôi phục.", "error");
    }
  }

  const isRunning =
    activeRun !== null &&
    (activeRun.status === "queued" || activeRun.status === "running");

  const screeningBadge: Record<ScreeningStatus, string> = {
    pending: "bg-slate-100 text-slate-700 border-slate-200",
    include: "bg-emerald-50 text-slate-800 border-emerald-300",
    exclude: "bg-rose-50 text-slate-800 border-rose-200",
  };
  const screeningLabel: Record<ScreeningStatus, string> = {
    pending: "Chờ duyệt",
    include: "Giữ (Include)",
    exclude: "Loại (Exclude)",
  };

  return (
    <div className="space-y-6 animate-fade-in">
      {view !== "screening" && (
        <>
          {/* Query & Filters Card */}
          <div className="editorial-card p-5 sm:p-6 space-y-5">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <div className="lg:col-span-7 space-y-3">
                <label
                  htmlFor="m1-keyword"
                  className="block text-xs font-semibold uppercase tracking-wider text-slate-500"
                >
                  Từ khóa (Tiếng Anh)
                </label>
                <div className="flex flex-col sm:flex-row gap-2.5">
                  <div className="relative flex-1">
                    <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                    <input
                      id="m1-keyword"
                      type="text"
                      maxLength={200}
                      value={keyword}
                      onChange={(e) => setKeyword(e.target.value)}
                      placeholder="VD: machine learning healthcare"
                      className="w-full pl-10 pr-4 py-2.5 rounded-[4px] border border-slate-200 text-sm bg-white"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={expanding}
                    onClick={() => void handleExpand()}
                    className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-[4px] bg-indigo-50 text-indigo-700 hover:bg-indigo-100 border border-indigo-200 text-sm font-semibold transition shrink-0 disabled:opacity-60"
                  >
                    {expanding ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <Wand2 className="w-4 h-4" />
                    )}
                    Mở rộng
                  </button>
                </div>

                <div>
                  <label
                    htmlFor="m1-boolean"
                    className="block text-xs font-medium text-slate-600 mb-1.5"
                  >
                    Boolean query
                  </label>
                  <textarea
                    id="m1-boolean"
                    rows={2}
                    value={booleanQuery}
                    onChange={(e) => setBooleanQuery(e.target.value)}
                    placeholder='VD: ("machine learning" OR "deep learning") AND "healthcare"'
                    className="w-full p-3 rounded-[4px] bg-slate-50 border border-slate-200 font-mono text-xs text-slate-800"
                  />
                  {!syntaxValid && syntaxErrors.length > 0 ? (
                    <p role="alert" className="text-xs text-slate-800 mt-1">
                      {syntaxErrors[0]}
                    </p>
                  ) : null}
                </div>
              </div>

              <div className="lg:col-span-5 space-y-4 lg:border-l lg:border-slate-200 lg:pl-5">
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                    Nguồn dữ liệu
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => setUseOpenAlex((v) => !v)}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[4px] text-xs font-semibold border transition ${
                        useOpenAlex
                          ? "bg-indigo-600 text-white border-indigo-600"
                          : "bg-white text-slate-600 border-slate-200"
                      }`}
                    >
                      {useOpenAlex ? (
                        <Check className="w-3.5 h-3.5" />
                      ) : (
                        <Plus className="w-3.5 h-3.5" />
                      )}
                      OpenAlex API
                    </button>
                    <button
                      type="button"
                      onClick={() => setUseS2((v) => !v)}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[4px] text-xs font-semibold border transition ${
                        useS2
                          ? "bg-indigo-600 text-white border-indigo-600"
                          : "bg-white text-slate-600 border-slate-200"
                      }`}
                    >
                      {useS2 ? (
                        <Check className="w-3.5 h-3.5" />
                      ) : (
                        <Plus className="w-3.5 h-3.5" />
                      )}
                      Semantic Scholar API
                    </button>
                    <button
                      type="button"
                      disabled
                      title="Google Scholar chặn bot rất gắt (dễ dính CAPTCHA/khóa IP). Cần SerpApi nên vô hiệu hóa trong MVP."
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[4px] text-xs font-semibold border bg-slate-100 text-slate-400 border-slate-200 cursor-not-allowed"
                    >
                      <AlertTriangle className="w-3.5 h-3.5" />
                      Google Scholar (Phase 2)
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <div>
                    <label className="block text-[11px] font-medium text-slate-500 mb-1">
                      Từ năm
                    </label>
                    <input
                      type="number"
                      value={yearFrom}
                      onChange={(e) => setYearFrom(e.target.value)}
                      placeholder="2020"
                      className="w-full px-2.5 py-1.5 rounded-[4px] border border-slate-200 text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-500 mb-1">
                      Đến năm
                    </label>
                    <input
                      type="number"
                      value={yearTo}
                      onChange={(e) => setYearTo(e.target.value)}
                      placeholder="2026"
                      className="w-full px-2.5 py-1.5 rounded-[4px] border border-slate-200 text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-500 mb-1">
                      Trích dẫn ≥
                    </label>
                    <input
                      type="number"
                      min={0}
                      value={minCitations}
                      onChange={(e) => setMinCitations(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-[4px] border border-slate-200 text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-500 mb-1">
                      Giới hạn
                    </label>
                    <input
                      type="number"
                      min={1}
                      value={maxResults}
                      onChange={(e) => setMaxResults(e.target.value)}
                      placeholder="Tất cả"
                      className="w-full px-2.5 py-1.5 rounded-[4px] border border-slate-200 text-xs"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap gap-4 pt-1">
                  <label className="flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={dedup}
                      onChange={(e) => setDedup(e.target.checked)}
                    />
                    Loại trùng DOI / Tiêu đề
                  </label>
                  <label className="flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={onlyOa}
                      onChange={(e) => setOnlyOa(e.target.checked)}
                    />
                    Chỉ Open Access
                  </label>
                </div>
              </div>
            </div>

            <div className="pt-4 border-t border-slate-200 flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs text-slate-600">
                {activeRun ? (
                  <span>
                    Trạng thái chạy #{activeRun.id}:{" "}
                    <strong className="font-mono">{activeRun.status}</strong> ·
                    Tìm thấy {activeRun.n_identified_total} · Mới{" "}
                    {activeRun.n_new}
                  </span>
                ) : (
                  "Mặc định lấy toàn bộ kết quả khớp bộ lọc (bỏ trống Giới hạn)."
                )}
              </div>
              <div className="flex items-center gap-2">
                {isRunning ? (
                  <button
                    type="button"
                    onClick={() => void handleCancelRun()}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-[4px] border border-rose-300 bg-rose-50 text-slate-800 text-xs font-semibold"
                  >
                    <XCircle className="w-4 h-4" />
                    Hủy chạy
                  </button>
                ) : null}
                <button
                  type="button"
                  disabled={!syntaxValid || isRunning}
                  onClick={() => void handleStartRun()}
                  className="editorial-btn-primary inline-flex items-center gap-2 px-5 py-2.5 text-sm font-semibold disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {isRunning ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Radar className="w-4 h-4" />
                  )}
                  Cào dữ liệu
                </button>
              </div>
            </div>
          </div>
        </>
      )}
      {view === "search" && (
        <section className="border border-slate-200 rounded-md p-5 space-y-3">
          <div className="flex justify-between gap-4">
            <h2 className="text-base font-semibold">
              Paper trong dự án ({totalPapers})
            </h2>
            <button
              onClick={onGoToStep2}
              className="text-sm text-indigo-700 underline"
            >
              Đi đến Screening
            </button>
          </div>
          {papers.length ? (
            papers.slice(0, 5).map((paper) => (
              <button
                key={paper.id}
                className="block py-2 text-left text-sm text-indigo-700 hover:underline"
                onClick={() =>
                  onOpenPaper ? onOpenPaper(paper.id) : setAbstractPaper(paper)
                }
              >
                {paper.title}
              </button>
            ))
          ) : (
            <p className="text-sm text-slate-600">
              Chưa có paper. Tìm kiếm hoặc nhập tệp để bắt đầu.
            </p>
          )}
        </section>
      )}
      {view !== "search" && (
        <>
          {/* Undo Soft Delete Toast Banner */}
          {deletedUndoPaper ? (
            <div className="editorial-card border-amber-300 bg-amber-50 px-4 py-3 flex items-center justify-between gap-3 text-xs">
              <span>
                Đã xóa bài báo <strong>{deletedUndoPaper.title}</strong>.
              </span>
              <button
                type="button"
                onClick={() => void handleRestorePaper(deletedUndoPaper.id)}
                className="px-3 py-1 rounded-[4px] bg-amber-700 text-white font-semibold hover:bg-amber-800"
              >
                Hoàn tác
              </button>
            </div>
          ) : null}

          {/* Screening & Results Toolbar */}
          <div className="editorial-card overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3 bg-slate-50/70">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-display font-bold text-slate-900 text-base mr-2">
                  Kết quả & Sàng lọc ({totalPapers})
                </h2>
                <input
                  type="text"
                  value={searchFilter}
                  onChange={(e) => {
                    setSearchFilter(e.target.value);
                    setPage(1);
                  }}
                  placeholder="Lọc theo tiêu đề / DOI..."
                  aria-label="Lọc kết quả"
                  className="px-3 py-1.5 rounded-[4px] border border-slate-200 text-xs bg-white"
                />
                <select
                  value={screeningFilter}
                  onChange={(e) => {
                    setScreeningFilter(e.target.value as ScreeningStatus | "");
                    setPage(1);
                  }}
                  aria-label="Lọc trạng thái sàng lọc"
                  className="px-2.5 py-1.5 rounded-[4px] border border-slate-200 text-xs bg-white"
                >
                  <option value="">Tất cả sàng lọc</option>
                  <option value="pending">Chờ duyệt</option>
                  <option value="include">Giữ (Include)</option>
                  <option value="exclude">Loại (Exclude)</option>
                </select>
                {workFilter && (
                  <button
                    type="button"
                    onClick={() => {
                      setWorkFilter(null);
                      setPage(1);
                    }}
                    className="px-2.5 py-1.5 border border-indigo-300 text-indigo-700 text-xs"
                  >
                    {workFilter === "missing_pdf"
                      ? "Thiếu PDF"
                      : workFilter === "extracted"
                        ? "Đã bóc tách"
                        : workFilter === "legacy_duplicates"
                          ? "Paper cũ nghi trùng"
                          : "Schema cũ"}{" "}
                    · Xóa lọc
                  </button>
                )}
                <select
                  value={`${sortBy}:${sortDir}`}
                  onChange={(e) => {
                    const [sb, sd] = e.target.value.split(":");
                    setSortBy((sb as typeof sortBy) || "created_at");
                    setSortDir((sd as typeof sortDir) || "desc");
                  }}
                  aria-label="Sắp xếp kết quả"
                  className="px-2.5 py-1.5 rounded-[4px] border border-slate-200 text-xs bg-white"
                >
                  <option value="created_at:desc">Mới nhất</option>
                  <option value="citations:desc">Trích dẫn cao</option>
                  <option value="year:desc">Năm mới nhất</option>
                  <option value="title:asc">Tiêu đề A-Z</option>
                </select>
                <label className="flex items-center gap-1.5 text-xs text-slate-700 cursor-pointer ml-1">
                  <input
                    type="checkbox"
                    checked={possibleDupOnly}
                    onChange={(e) => {
                      setPossibleDupOnly(e.target.checked);
                      setPage(1);
                    }}
                  />
                  Nghi trùng
                </label>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {selectedIds.length > 0 ? (
                  <>
                    <button
                      type="button"
                      onClick={() => void handleBulkScreen("include")}
                      className="px-2.5 py-1.5 rounded-[4px] bg-emerald-600 text-white text-xs font-semibold"
                    >
                      Giữ ({selectedIds.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleBulkScreen("exclude")}
                      className="px-2.5 py-1.5 rounded-[4px] bg-rose-600 text-white text-xs font-semibold"
                    >
                      Loại ({selectedIds.length})
                    </button>
                  </>
                ) : null}

                <a
                  href={`${getApiBaseUrl()}/api/v1/projects/${projectId}/papers/export.csv`}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[4px] border border-slate-200 bg-white text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <Download className="w-3.5 h-3.5" />
                  Xuất CSV
                </a>

                <button
                  type="button"
                  disabled={includedCount === 0}
                  onClick={onGoToStep2}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-[4px] bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700 disabled:opacity-50"
                >
                  {view === "screening" ? "Quản lý PDF" : "Sang Bước 2"} (
                  {includedCount} bài Giữ)
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            {researchQuestion?.trim() ||
            inclusionCriteria?.trim() ||
            exclusionCriteria?.trim() ? (
              <div
                data-testid="screening-criteria-banner"
                className="px-5 py-3 border-b border-slate-200 bg-amber-50/40 grid grid-cols-1 md:grid-cols-3 gap-3 text-xs"
              >
                <div>
                  <div className="font-semibold uppercase tracking-wider text-[10px] text-slate-500 mb-0.5">
                    Câu hỏi nghiên cứu (RQ / PICO)
                  </div>
                  <p className="text-slate-800 whitespace-pre-wrap leading-relaxed">
                    {researchQuestion?.trim() || "Chưa thiết lập"}
                  </p>
                </div>
                <div>
                  <div className="font-semibold uppercase tracking-wider text-[10px] text-slate-800 mb-0.5">
                    Tiêu chí chọn (Inclusion)
                  </div>
                  <p className="text-slate-800 whitespace-pre-wrap leading-relaxed">
                    {inclusionCriteria?.trim() || "Chưa thiết lập"}
                  </p>
                </div>
                <div>
                  <div className="font-semibold uppercase tracking-wider text-[10px] text-slate-800 mb-0.5">
                    Tiêu chí loại (Exclusion)
                  </div>
                  <p className="text-slate-800 whitespace-pre-wrap leading-relaxed">
                    {exclusionCriteria?.trim() || "Chưa thiết lập"}
                  </p>
                </div>
              </div>
            ) : null}

            <StateBox
              loading={loadingPapers}
              error={papersError}
              empty={!loadingPapers && !papersError && papers.length === 0}
              emptyTitle="Chưa có bài báo nào trong dự án"
              emptyDescription="Nhập từ khóa và bấm Cào dữ liệu để thu thập metadata từ OpenAlex / Semantic Scholar."
              onRetry={() => void fetchPapers()}
            >
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      <th className="py-3 px-3 w-8">
                        <input
                          type="checkbox"
                          aria-label="Chọn tất cả trang"
                          checked={
                            papers.length > 0 &&
                            papers.every((p) => selectedIds.includes(p.id))
                          }
                          onChange={(e) =>
                            setSelectedIds(
                              e.target.checked ? papers.map((p) => p.id) : [],
                            )
                          }
                        />
                      </th>
                      <th className="py-3 px-4">Bài báo</th>
                      <th className="py-3 px-3 text-center">Năm</th>
                      <th className="py-3 px-3 text-center">Trích dẫn</th>
                      <th className="py-3 px-3">DOI / Nguồn</th>
                      <th className="py-3 px-3">
                        Sàng lọc (Include / Exclude)
                      </th>
                      <th className="py-3 px-3 text-right"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-sm">
                    {papers.map((p) => (
                      <tr
                        key={p.id}
                        className="hover:bg-slate-100/70 transition"
                      >
                        <td className="py-3.5 px-3 align-top">
                          <input
                            type="checkbox"
                            aria-label={`Chọn ${p.title}`}
                            checked={selectedIds.includes(p.id)}
                            onChange={(e) =>
                              setSelectedIds((prev) =>
                                e.target.checked
                                  ? [...prev, p.id]
                                  : prev.filter((id) => id !== p.id),
                              )
                            }
                          />
                        </td>
                        <td className="py-3.5 px-4 max-w-md align-top">
                          <button
                            type="button"
                            onClick={() =>
                              onOpenPaper
                                ? onOpenPaper(p.id)
                                : setAbstractPaper(p)
                            }
                            className="text-left font-display font-semibold text-slate-900 hover:text-indigo-700 leading-snug"
                          >
                            {p.title}
                          </button>
                          <div className="text-xs text-slate-500 mt-0.5">
                            {p.authors.slice(0, 4).join(", ") ||
                              "Không rõ tác giả"}
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                            {p.possible_duplicate_of !== null ? (
                              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-slate-800 border border-amber-300">
                                Nghi trùng
                              </span>
                            ) : null}
                            {workFilter === "legacy_duplicates" &&
                            p.possible_duplicate_of !== null &&
                            onGoToDuplicates ? (
                              <button
                                type="button"
                                disabled={preparingDuplicate !== null}
                                onClick={() => void prepareDuplicate(p.id)}
                                className="text-xs font-semibold text-indigo-700 underline disabled:opacity-50"
                              >
                                {preparingDuplicate === p.id
                                  ? "Đang chuẩn bị…"
                                  : "So sánh cặp bài"}
                              </button>
                            ) : null}
                            {p.is_open_access ? (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-slate-800 border border-emerald-200">
                                <Unlock className="w-3 h-3" />
                                Open Access
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-slate-800 border border-amber-200">
                                <Lock className="w-3 h-3" />
                                Paywall
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-3.5 px-3 text-center text-xs font-medium text-slate-700 align-top">
                          {p.year ?? "—"}
                        </td>
                        <td className="py-3.5 px-3 text-center align-top">
                          <span className="inline-flex px-2 py-0.5 rounded-[3px] bg-slate-100 text-slate-700 text-xs font-semibold">
                            {p.citations}
                          </span>
                        </td>
                        <td className="py-3.5 px-3 align-top">
                          <div className="font-mono text-xs text-indigo-700">
                            {p.doi ?? "—"}
                          </div>
                          <div className="flex flex-wrap gap-1 mt-1">
                            {p.sources.map((src) => (
                              <span
                                key={src}
                                className="px-1.5 py-0.5 rounded-[3px] bg-slate-100 text-[10px] font-mono text-slate-700"
                              >
                                {src}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="py-3.5 px-3 align-top space-y-1.5 min-w-[210px]">
                          <span
                            className={`inline-block px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                              screeningBadge[p.screening_status]
                            }`}
                          >
                            {screeningLabel[p.screening_status]}
                          </span>
                          <div className="flex flex-wrap gap-1.5">
                            <button
                              type="button"
                              onClick={() => void handleScreen(p.id, "include")}
                              className="px-2 py-1 rounded-[3px] border border-emerald-300 bg-emerald-50 text-slate-800 text-[11px] font-semibold hover:bg-emerald-100"
                            >
                              Giữ (Include)
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleScreen(p.id, "exclude")}
                              className="px-2 py-1 rounded-[3px] border border-rose-200 bg-rose-50 text-slate-800 text-[11px] font-semibold hover:bg-rose-100"
                            >
                              Loại (Exclude)
                            </button>
                          </div>
                          <input
                            type="text"
                            value={
                              excludeReasonDraft[p.id] ??
                              p.screening_reason ??
                              ""
                            }
                            onChange={(e) =>
                              setExcludeReasonDraft((prev) => ({
                                ...prev,
                                [p.id]: e.target.value,
                              }))
                            }
                            placeholder="Lý do (tùy chọn)..."
                            aria-label={`Lý do sàng lọc cho ${p.title}`}
                            className="w-full px-2 py-1 rounded-[3px] border border-slate-200 text-[11px]"
                          />
                        </td>
                        <td className="py-3.5 px-3 text-right align-top">
                          <button
                            type="button"
                            onClick={() => void handleDeletePaper(p)}
                            aria-label={`Xóa bài ${p.title}`}
                            className="p-1.5 rounded-[4px] text-slate-400 hover:text-slate-800 hover:bg-rose-50"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="px-5 py-3 border-t border-slate-200 flex items-center justify-between text-xs bg-slate-50/70">
                <span>
                  Trang {page} / {totalPages}
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    className="px-3 py-1 rounded-[4px] border border-slate-200 bg-white disabled:opacity-50"
                  >
                    Trước
                  </button>
                  <button
                    type="button"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => p + 1)}
                    className="px-3 py-1 rounded-[4px] border border-slate-200 bg-white disabled:opacity-50"
                  >
                    Sau
                  </button>
                </div>
              </div>
            </StateBox>
          </div>
        </>
      )}
      {view !== "screening" && (
        <RunHistoryPanel
          runs={runs}
          onRerun={(run) => void handleRerun(run)}
          disabled={isRunning}
        />
      )}

      {abstractPaper && (
        <PaperReader
          target={{ kind: "project", projectId, paperId: abstractPaper.id }}
          onClose={() => setAbstractPaper(null)}
        />
      )}
    </div>
  );
}
