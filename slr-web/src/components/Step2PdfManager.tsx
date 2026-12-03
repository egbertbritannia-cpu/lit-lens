"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  DownloadCloud,
  FileCheck2,
  Files,
  FileText,
  Loader2,
  UploadCloud,
} from "lucide-react";
import { StateBox } from "@/components/StateBox";
import { apiClient, getApiBaseUrl, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type PaperSummary = components["schemas"]["PaperSummary"];
type ModuleJobDetail = components["schemas"]["ModuleJobDetail"];

interface Step2PdfManagerProps {
  projectId: number;
  onOpenPaper?: (paperId: number) => void;
  onCountsChanged: () => Promise<void>;
  onGoToStep3: () => void;
  onNotify: (
    message: string,
    type?: "success" | "info" | "warning" | "error",
  ) => void;
}

export function Step2PdfManager({
  projectId,
  onOpenPaper,
  onCountsChanged,
  onGoToStep3,
  onNotify,
}: Step2PdfManagerProps) {
  const [papers, setPapers] = useState<PaperSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeJob, setActiveJob] = useState<ModuleJobDetail | null>(null);
  const [uploadingId, setUploadingId] = useState<number | null>(null);
  const [unpaywallConfigured, setUnpaywallConfigured] = useState<boolean>(true);

  const loadIncludedPapers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = unwrapOrThrow(
        await apiClient.GET("/api/v1/projects/{project_id}/papers", {
          params: {
            path: { project_id: projectId },
            query: { screening_status: "include", page: 1, page_size: 100 },
          },
        }),
      );
      setPapers(res.items);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Không thể tải danh sách bài Giữ (Include).",
      );
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadIncludedPapers();
    void apiClient
      .GET("/health")
      .then((res) => {
        if (res.data?.services) {
          setUnpaywallConfigured(res.data.services.unpaywall_configured);
        }
      })
      .catch(() => {});
  }, [loadIncludedPapers]);

  useEffect(() => {
    if (
      !activeJob ||
      (activeJob.status !== "queued" && activeJob.status !== "running")
    ) {
      return;
    }
    const timer = setInterval(async () => {
      try {
        const job = unwrapOrThrow(
          await apiClient.GET(
            "/api/v1/projects/{project_id}/pdfs/jobs/{job_id}",
            {
              params: { path: { project_id: projectId, job_id: activeJob.id } },
            },
          ),
        );
        setActiveJob(job);
        if (job.status !== "queued" && job.status !== "running") {
          clearInterval(timer);
          await loadIncludedPapers();
          await onCountsChanged();
          const prog = job.progress_json as Record<string, number>;
          onNotify(
            `Tải PDF hoàn tất: ${prog.oa_downloaded ?? 0} OA thành công, ${
              prog.manual_needed ?? 0
            } bài cần tải tay.`,
            "success",
          );
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 800);
    return () => clearInterval(timer);
  }, [activeJob, projectId, loadIncludedPapers, onCountsChanged, onNotify]);

  async function handleStartAutoDownload() {
    try {
      const job = unwrapOrThrow(
        await apiClient.POST("/api/v1/projects/{project_id}/pdfs/download", {
          params: { path: { project_id: projectId } },
          body: {},
        }),
      );
      setActiveJob(job);
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Không thể khởi chạy tải PDF.",
        "error",
      );
    }
  }

  async function handleManualUpload(paperId: number, file: File) {
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      onNotify("Chỉ chấp nhận tệp định dạng .pdf.", "warning");
      return;
    }
    setUploadingId(paperId);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const resp = await globalThis.fetch(
        `${getApiBaseUrl()}/api/v1/projects/${projectId}/papers/${paperId}/pdf`,
        {
          method: "POST",
          body: formData,
        },
      );
      if (!resp.ok) {
        const errBody = (await resp.json().catch(() => null)) as {
          message?: string;
        } | null;
        throw new Error(
          errBody?.message ?? `Upload thất bại (HTTP ${resp.status})`,
        );
      }
      await loadIncludedPapers();
      await onCountsChanged();
      onNotify(`Đã lưu PDF thủ công: ${file.name}`, "success");
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Lỗi tải PDF lên.",
        "error",
      );
    } finally {
      setUploadingId(null);
    }
  }

  const totalIncluded = papers.length;
  const hasPdfCount = papers.filter((p) => Boolean(p.pdf_path)).length;
  const manualNeededCount = papers.filter(
    (p) => p.status === "manual_needed",
  ).length;
  const isDownloading =
    activeJob !== null &&
    (activeJob.status === "queued" || activeJob.status === "running");

  const statusBadge: Record<
    PaperSummary["status"],
    { label: string; cls: string }
  > = {
    metadata_only: {
      label: "Chưa tải PDF",
      cls: "bg-slate-100 text-slate-700 border-slate-200",
    },
    oa_downloaded: {
      label: "Đã tải OA",
      cls: "bg-emerald-50 text-slate-800 border-emerald-200",
    },
    manual_needed: {
      label: "Cần tải tay",
      cls: "bg-amber-50 text-slate-800 border-amber-300",
    },
    manual_uploaded: {
      label: "Đã tải lên",
      cls: "bg-indigo-50 text-indigo-700 border-indigo-200",
    },
    ocr_needed: {
      label: "Cần OCR",
      cls: "bg-rose-50 text-slate-800 border-rose-200",
    },
    extracted: {
      label: "Đã bóc tách",
      cls: "bg-indigo-600 text-white border-indigo-600",
    },
  };

  return (
    <div className="space-y-6 animate-fade-in">
      {/* 3 Real KPIs */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="editorial-card p-5 flex items-center gap-4">
          <div className="w-11 h-11 rounded-[4px] bg-slate-100 text-slate-700 flex items-center justify-center shrink-0">
            <Files className="w-5 h-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">
              Tổng bài Giữ
            </div>
            <div
              data-testid="m2-kpi-total"
              className="font-display font-bold text-2xl text-slate-900"
            >
              {totalIncluded}
            </div>
          </div>
        </div>

        <div className="editorial-card border-emerald-300 p-5 flex items-center gap-4">
          <div className="w-11 h-11 rounded-[4px] bg-emerald-50 text-slate-800 flex items-center justify-center shrink-0">
            <FileCheck2 className="w-5 h-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">Đã có PDF</div>
            <div
              data-testid="m2-kpi-haspdf"
              className="font-display font-bold text-2xl text-slate-800"
            >
              {hasPdfCount}
            </div>
          </div>
        </div>

        <div className="editorial-card border-amber-300 p-5 flex items-center gap-4">
          <div className="w-11 h-11 rounded-[4px] bg-amber-50 text-slate-800 flex items-center justify-center shrink-0">
            <UploadCloud className="w-5 h-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">
              Cần tải tay
            </div>
            <div
              data-testid="m2-kpi-manual"
              className="font-display font-bold text-2xl text-slate-800"
            >
              {manualNeededCount}
            </div>
          </div>
        </div>
      </div>

      {!unpaywallConfigured ? (
        <div className="editorial-card border-amber-300 bg-amber-50 px-4 py-3 flex items-center gap-2.5 text-xs text-slate-800">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>
            Chưa cấu hình <code>OPENALEX_EMAIL</code> /{" "}
            <code>UNPAYWALL_EMAIL</code> trong <code>.env</code>: bỏ qua tra cứu
            Unpaywall, chỉ tải link Open Access sẵn có.
          </span>
        </div>
      ) : null}

      {/* Action Bar */}
      <div className="editorial-card p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="font-display font-bold text-slate-900 text-base">
            Tải PDF Open Access & Upload Thủ công
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Chỉ xử lý các bài báo đã sàng lọc &ldquo;Giữ (Include)&rdquo;. File
            được lưu cách ly tại thư mục dự án trên đĩa.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={isDownloading || totalIncluded === 0}
            onClick={() => void handleStartAutoDownload()}
            className="editorial-btn-primary inline-flex items-center gap-2 px-4 py-2 text-xs font-semibold disabled:opacity-50"
          >
            {isDownloading ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <DownloadCloud className="w-4 h-4" />
            )}
            {isDownloading ? "Đang tải PDF..." : "Tải tự động OA / Unpaywall"}
          </button>

          <button
            type="button"
            disabled={hasPdfCount === 0}
            onClick={onGoToStep3}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[4px] border border-slate-300 bg-white text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
          >
            Sang Bước 3 ({hasPdfCount} PDF)
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <StateBox
        loading={loading}
        error={error}
        empty={!loading && !error && papers.length === 0}
        emptyTitle="Chưa có bài nào được chọn Giữ (Include)"
        emptyDescription="Quay lại Bước 1 và đánh dấu Giữ (Include) cho các bài báo phù hợp để tải PDF."
        onRetry={() => void loadIncludedPapers()}
      >
        <div className="space-y-3">
          {papers.map((p) => {
            const badge = statusBadge[p.status];
            const showUpload = !p.pdf_path;
            return (
              <div
                key={p.id}
                className={`editorial-card p-4 sm:p-5 ${
                  p.status === "manual_needed" ? "border-amber-300" : ""
                }`}
              >
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 mb-1.5">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${badge.cls}`}
                      >
                        {badge.label}
                      </span>
                      <span className="font-mono text-xs text-slate-500">
                        {p.doi ?? "Không có DOI"}
                      </span>
                      <span className="text-xs text-slate-400">
                        • {p.year ?? "N/A"}
                      </span>
                    </div>

                    <h3 className="font-display font-semibold text-slate-900 text-sm sm:text-base leading-snug">
                      <button
                        onClick={() => onOpenPaper?.(p.id)}
                        className="text-left hover:text-indigo-700 underline"
                      >
                        {p.title}
                      </button>
                    </h3>

                    {p.pdf_error ? (
                      <p className="text-xs text-slate-800 mt-1">
                        {p.pdf_error}
                      </p>
                    ) : null}

                    {p.pdf_path ? (
                      <div className="mt-2 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[3px] bg-slate-50 border border-slate-200 font-mono text-xs text-slate-800">
                        <FileText className="w-3.5 h-3.5" />
                        <span>{p.pdf_path}</span>
                      </div>
                    ) : null}
                  </div>

                  {showUpload ? (
                    <div
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={(e) => {
                        e.preventDefault();
                        const f = e.dataTransfer.files[0];
                        if (f) void handleManualUpload(p.id, f);
                      }}
                      className="lg:w-72 shrink-0 border-2 border-dashed border-amber-300 bg-amber-50/40 rounded-[4px] p-3.5 text-center"
                    >
                      <UploadCloud className="w-5 h-5 text-slate-800 mx-auto mb-1" />
                      <div className="text-xs font-medium text-slate-700">
                        Kéo thả file .pdf vào đây
                      </div>
                      <label className="mt-2 inline-block cursor-pointer px-3 py-1 rounded-[4px] bg-white border border-slate-300 hover:border-indigo-500 text-[11px] font-semibold text-slate-800">
                        {uploadingId === p.id
                          ? "Đang tải lên..."
                          : "Chọn file .pdf"}
                        <input
                          type="file"
                          accept=".pdf,application/pdf"
                          aria-label={`Tải PDF lên cho ${p.title}`}
                          className="hidden"
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            if (f) void handleManualUpload(p.id, f);
                          }}
                        />
                      </label>
                    </div>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      </StateBox>
    </div>
  );
}
