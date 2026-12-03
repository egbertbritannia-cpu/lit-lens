"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  FileSpreadsheet,
  GitBranch,
  Search,
  Sparkles,
  Table2,
} from "lucide-react";
import { StateBox } from "@/components/StateBox";
import { apiClient, getApiBaseUrl, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type PrismaStats = components["schemas"]["PrismaStats"];
type SynthesisMatrixResponse = components["schemas"]["SynthesisMatrixResponse"];

interface Step4SynthesisProps {
  projectId: number;
  onOpenPaper?: (paperId: number) => void;
}

export function Step4Synthesis({
  projectId,
  onOpenPaper,
}: Step4SynthesisProps) {
  const [subTab, setSubTab] = useState<"matrix" | "analysis">("matrix");
  const [search, setSearch] = useState("");
  const [prisma, setPrisma] = useState<PrismaStats | null>(null);
  const [matrix, setMatrix] = useState<SynthesisMatrixResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [prismaRes, matrixRes] = await Promise.all([
        apiClient.GET("/api/v1/projects/{project_id}/prisma", {
          params: { path: { project_id: projectId } },
        }),
        apiClient.GET("/api/v1/projects/{project_id}/synthesis", {
          params: {
            path: { project_id: projectId },
            query: { search: search.trim() || undefined },
          },
        }),
      ]);
      setPrisma(unwrapOrThrow(prismaRes));
      setMatrix(unwrapOrThrow(matrixRes));
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Không thể tải thống kê PRISMA & Ma trận tổng hợp.",
      );
    } finally {
      setLoading(false);
    }
  }, [projectId, search]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const csvUrl = `${getApiBaseUrl()}/api/v1/projects/${projectId}/synthesis/export.csv${
    search.trim() ? `?search=${encodeURIComponent(search.trim())}` : ""
  }`;

  return (
    <div className="space-y-6 animate-fade-in">
      <StateBox
        loading={loading && prisma === null}
        error={error}
        onRetry={() => void loadData()}
      >
        {/* PRISMA 2020 Live Card */}
        {prisma ? (
          <div className="editorial-card p-5 space-y-4">
            <div className="flex items-center gap-2">
              <GitBranch className="w-4 h-4 text-indigo-700" />
              <h2 className="font-display font-bold text-slate-900 text-base">
                Thống kê PRISMA 2020 (Live SQLite)
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div className="p-3.5 rounded-[4px] bg-slate-50 border border-slate-200 space-y-1">
                <div className="font-semibold uppercase tracking-wider text-[10px] text-slate-500">
                  1. Identification
                </div>
                <div className="font-display font-bold text-xl text-slate-900">
                  {prisma.identification.total_records_identified}
                </div>
                <div className="text-slate-600">
                  Trùng đã gộp: {prisma.identification.duplicates_removed} · Duy
                  nhất sàng lọc: {prisma.identification.unique_records_screened}
                </div>
                <div className="text-slate-600">
                  {Object.entries(prisma.identification.records_by_source).map(
                    ([source, count]) => (
                      <span key={source} className="block">
                        {source === "library"
                          ? "Thư viện"
                          : source === "import"
                            ? "Nhập dữ liệu"
                            : source}
                        : {count}
                      </span>
                    ),
                  )}
                </div>
              </div>

              <div className="p-3.5 rounded-[4px] bg-slate-50 border border-slate-200 space-y-1">
                <div className="font-semibold uppercase tracking-wider text-[10px] text-slate-500">
                  2. Screening
                </div>
                <div className="font-display font-bold text-xl text-slate-800">
                  {prisma.screening.included} Giữ
                </div>
                <div className="text-slate-600">
                  Loại: {prisma.screening.excluded} · Chờ:{" "}
                  {prisma.screening.pending}
                </div>
              </div>

              <div className="p-3.5 rounded-[4px] bg-slate-50 border border-slate-200 space-y-1">
                <div className="font-semibold uppercase tracking-wider text-[10px] text-slate-500">
                  3. Retrieval (PDF)
                </div>
                <div className="font-display font-bold text-xl text-indigo-800">
                  {prisma.retrieval.retrieved} /{" "}
                  {prisma.retrieval.sought_for_retrieval}
                </div>
                <div className="text-slate-600">
                  Chưa tải được: {prisma.retrieval.not_retrieved}
                </div>
              </div>

              <div className="p-3.5 rounded-[4px] bg-slate-50 border border-slate-200 space-y-1">
                <div className="font-semibold uppercase tracking-wider text-[10px] text-slate-500">
                  4. Extraction
                </div>
                <div className="font-display font-bold text-xl text-slate-900">
                  {prisma.extraction.extracted} JSON
                </div>
                <div className="text-slate-600">
                  Cần OCR: {prisma.extraction.ocr_needed} · Chờ bóc tách:{" "}
                  {prisma.extraction.pending_extraction}
                </div>
              </div>
            </div>

            {Object.keys(prisma.screening.excluded_by_reason).length > 0 ? (
              <div className="text-xs text-slate-600 flex flex-wrap gap-2 items-center">
                <span className="font-semibold text-slate-700">
                  Lý do loại:
                </span>
                {Object.entries(prisma.screening.excluded_by_reason).map(
                  ([reason, count]) => (
                    <span
                      key={reason}
                      className="px-2 py-0.5 rounded-[3px] bg-rose-50 border border-rose-200 text-slate-800"
                    >
                      {reason}: {count}
                    </span>
                  ),
                )}
              </div>
            ) : null}
          </div>
        ) : null}

        {/* Sub-tab Switcher */}
        <div className="inline-flex rounded-[4px] bg-white border border-slate-200 p-1 shadow-[3px_3px_0_rgba(16,38,61,.14)]">
          <button
            type="button"
            onClick={() => setSubTab("matrix")}
            className={`flex items-center gap-2 px-4 py-2 rounded-[3px] text-xs font-semibold transition ${
              subTab === "matrix"
                ? "bg-indigo-600 text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Table2 className="w-4 h-4" />
            Ma trận
          </button>
          <button
            type="button"
            onClick={() => setSubTab("analysis")}
            className={`flex items-center gap-2 px-4 py-2 rounded-[3px] text-xs font-semibold transition ${
              subTab === "analysis"
                ? "bg-indigo-600 text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Sparkles className="w-4 h-4" />
            Phân tích
          </button>
        </div>

        {subTab === "matrix" ? (
          <div className="editorial-card overflow-hidden">
            <div className="p-4 sm:p-5 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3 bg-slate-50/70">
              <div className="relative flex-1 min-w-[240px] max-w-md">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Tìm kiếm trong Ma trận tổng hợp..."
                  aria-label="Tìm kiếm trong ma trận"
                  className="w-full pl-9 pr-3 py-2 rounded-[4px] border border-slate-200 text-xs bg-white"
                />
              </div>
              <a
                href={csvUrl}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-[4px] bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold transition"
              >
                <FileSpreadsheet className="w-4 h-4" />
                Xuất CSV
              </a>
            </div>

            {matrix ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      <th className="p-3.5 min-w-[210px]">Bài báo / DOI</th>
                      {matrix.columns.map((col) => (
                        <th key={col.key} className="p-3.5 min-w-[190px]">
                          {col.label}
                          <span className="block font-mono text-[10px] text-slate-400 normal-case">
                            {col.key}
                          </span>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 align-top">
                    {matrix.rows.length === 0 ? (
                      <tr>
                        <td
                          colSpan={1 + matrix.columns.length}
                          className="p-8 text-center text-slate-500"
                        >
                          Chưa có bài báo nào được bóc tách JSON phù hợp.
                        </td>
                      </tr>
                    ) : (
                      matrix.rows.map((row) => (
                        <tr
                          key={row.paper_id}
                          className="hover:bg-slate-100/60"
                        >
                          <td className="p-3.5">
                            <div className="font-display font-semibold text-slate-900 leading-snug mb-1">
                              <button
                                onClick={() => onOpenPaper?.(row.paper_id)}
                                className="text-left hover:text-indigo-700 underline"
                              >
                                {row.title}
                              </button>
                            </div>
                            <div className="font-mono text-[11px] text-indigo-700">
                              {row.doi ?? "Không có DOI"} ({row.year ?? "N/A"})
                            </div>
                            {row.schema_stale ? (
                              <span className="mt-1 inline-block px-1.5 py-0.5 rounded-[3px] bg-amber-100 text-slate-800 text-[10px] font-semibold">
                                Schema đã đổi
                              </span>
                            ) : null}
                          </td>
                          {matrix.columns.map((col) => {
                            const val = row.extracted_json[col.key];
                            return (
                              <td
                                key={col.key}
                                className="p-3.5 text-slate-800 leading-relaxed"
                              >
                                {Array.isArray(val) ? (
                                  <ul className="list-disc pl-4 space-y-1">
                                    {val.map((item, idx) => (
                                      <li key={idx}>{String(item)}</li>
                                    ))}
                                  </ul>
                                ) : val !== undefined && val !== null ? (
                                  <span>{String(val)}</span>
                                ) : (
                                  <span className="text-slate-400 italic">
                                    —
                                  </span>
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            ) : null}
          </div>
        ) : (
          <div className="editorial-card p-10 text-center space-y-2">
            <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-slate-100 border border-slate-200 text-xs font-semibold text-slate-700">
              Phase 2 — Chưa kích hoạt
            </div>
            <h3 className="font-display font-bold text-slate-900 text-base">
              Phân tích Map-Reduce & Research Gaps
            </h3>
            <p className="text-xs text-slate-600 max-w-lg mx-auto">
              Tính năng tổng hợp Map-Reduce xuyên bài báo được hoãn sang Phase 2
              theo phạm vi MVP đã duyệt. Không sử dụng dữ liệu phân tích giả
              lập.
            </p>
          </div>
        )}
      </StateBox>
    </div>
  );
}
