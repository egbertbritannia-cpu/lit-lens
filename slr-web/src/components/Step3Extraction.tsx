"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Code2,
  Copy,
  Cpu,
  Edit3,
  FileWarning,
  Loader2,
  RefreshCw,
  Save,
  Sparkles,
} from "lucide-react";
import { SchemaPreviewModal } from "@/components/SchemaPreviewModal";
import { StateBox } from "@/components/StateBox";
import { apiClient, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type PaperSummary = components["schemas"]["PaperSummary"];
type PaperDetail = components["schemas"]["PaperDetail"];
type SchemaField = components["schemas"]["SchemaField"];
type ModuleJobDetail = components["schemas"]["ModuleJobDetail"];

interface Step3ExtractionProps {
  projectId: number;
  initialWorkFilter?: "extracted" | "stale_schema";
  onOpenPaper?: (paperId: number) => void;
  extractionSchema: SchemaField[];
  extractionSchemaHash: string;
  onCountsChanged: () => Promise<void>;
  onGoToStep4: () => void;
  onNotify: (
    message: string,
    type?: "success" | "info" | "warning" | "error",
  ) => void;
}

export function Step3Extraction({
  projectId,
  initialWorkFilter,
  onOpenPaper,
  extractionSchema,
  extractionSchemaHash,
  onCountsChanged,
  onGoToStep4,
  onNotify,
}: Step3ExtractionProps) {
  const [papers, setPapers] = useState<PaperSummary[]>([]);
  const [workFilter, setWorkFilter] = useState(initialWorkFilter);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<PaperDetail | null>(
    null,
  );
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [inspectorTab, setInspectorTab] = useState<"json" | "markdown">("json");
  const [jsonViewMode, setJsonViewMode] = useState<"code" | "cards">("cards");
  const [editing, setEditing] = useState(false);
  const [editJsonText, setEditJsonText] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  const [extractingSingle, setExtractingSingle] = useState(false);
  const [batchJob, setBatchJob] = useState<ModuleJobDetail | null>(null);
  const [schemaModalOpen, setSchemaModalOpen] = useState(false);

  const loadList = useCallback(async () => {
    setLoadingList(true);
    setListError(null);
    try {
      const res = unwrapOrThrow(
        await apiClient.GET("/api/v1/projects/{project_id}/papers", {
          params: {
            path: { project_id: projectId },
            query: {
              screening_status: "include",
              page: 1,
              page_size: 100,
              work_filter: workFilter,
            },
          },
        }),
      );
      setPapers(res.items);
      setSelectedId((prev) =>
        prev && res.items.some((p) => p.id === prev)
          ? prev
          : (res.items[0]?.id ?? null),
      );
    } catch (err) {
      setListError(
        err instanceof Error
          ? err.message
          : "Không thể tải danh sách bài bóc tách.",
      );
    } finally {
      setLoadingList(false);
    }
  }, [projectId, workFilter]);

  const loadDetail = useCallback(
    async (paperId: number) => {
      try {
        const detail = unwrapOrThrow(
          await apiClient.GET(
            "/api/v1/projects/{project_id}/papers/{paper_id}",
            {
              params: { path: { project_id: projectId, paper_id: paperId } },
            },
          ),
        );
        setSelectedDetail(detail);
        setEditJsonText(
          detail.extracted_json
            ? JSON.stringify(detail.extracted_json, null, 2)
            : "{}",
        );
        setEditing(false);
      } catch (err) {
        onNotify(
          err instanceof Error
            ? err.message
            : "Không thể tải chi tiết bài báo.",
          "error",
        );
      }
    },
    [projectId, onNotify],
  );

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (selectedId !== null) {
      void loadDetail(selectedId);
    } else {
      setSelectedDetail(null);
      setEditJsonText("");
      setEditing(false);
    }
  }, [selectedId, loadDetail]);

  useEffect(() => {
    if (
      !batchJob ||
      (batchJob.status !== "queued" && batchJob.status !== "running")
    ) {
      return;
    }
    const timer = setInterval(async () => {
      try {
        const job = unwrapOrThrow(
          await apiClient.GET(
            "/api/v1/projects/{project_id}/extract/jobs/{job_id}",
            {
              params: { path: { project_id: projectId, job_id: batchJob.id } },
            },
          ),
        );
        setBatchJob(job);
        if (job.status !== "queued" && job.status !== "running") {
          clearInterval(timer);
          await loadList();
          if (selectedId !== null) await loadDetail(selectedId);
          await onCountsChanged();
          onNotify("Hoàn tất tác vụ bóc tách hàng loạt.", "success");
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 900);
    return () => clearInterval(timer);
  }, [
    batchJob,
    projectId,
    selectedId,
    loadList,
    loadDetail,
    onCountsChanged,
    onNotify,
  ]);

  async function handleExtractSingle(paperId: number) {
    setExtractingSingle(true);
    try {
      const updated = unwrapOrThrow(
        await apiClient.POST(
          "/api/v1/projects/{project_id}/papers/{paper_id}/extract",
          {
            params: { path: { project_id: projectId, paper_id: paperId } },
          },
        ),
      );
      setSelectedDetail(updated);
      setEditJsonText(
        updated.extracted_json
          ? JSON.stringify(updated.extracted_json, null, 2)
          : "{}",
      );
      setEditing(false);
      await loadList();
      await onCountsChanged();
      if (updated.status === "ocr_needed") {
        onNotify("PDF không có lớp văn bản — đã gắn nhãn Cần OCR.", "warning");
      } else {
        onNotify("Bóc tách JSON thành công!", "success");
      }
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Lỗi bóc tách PDF.",
        "error",
      );
    } finally {
      setExtractingSingle(false);
    }
  }

  async function handleBatchExtract() {
    try {
      const job = unwrapOrThrow(
        await apiClient.POST("/api/v1/projects/{project_id}/extract", {
          params: { path: { project_id: projectId } },
          body: {},
        }),
      );
      setBatchJob(job);
    } catch (err) {
      onNotify(
        err instanceof Error
          ? err.message
          : "Không thể chạy bóc tách hàng loạt.",
        "error",
      );
    }
  }

  async function handleSaveEdit() {
    if (!selectedDetail) return;
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(editJsonText) as Record<string, unknown>;
    } catch {
      onNotify("Cú pháp JSON không hợp lệ.", "error");
      return;
    }
    setSavingEdit(true);
    try {
      const updated = unwrapOrThrow(
        await apiClient.PATCH(
          "/api/v1/projects/{project_id}/papers/{paper_id}/extraction",
          {
            params: {
              path: { project_id: projectId, paper_id: selectedDetail.id },
            },
            body: { extracted_json: parsed },
          },
        ),
      );
      setSelectedDetail(updated);
      setEditJsonText(JSON.stringify(updated.extracted_json, null, 2));
      setEditing(false);
      await loadList();
      await onCountsChanged();
      onNotify("Đã lưu JSON chỉnh sửa vào SQLite.", "success");
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "JSON không khớp Dynamic Schema.",
        "error",
      );
    } finally {
      setSavingEdit(false);
    }
  }

  const readyCount = papers.filter(
    (p) => p.pdf_path && p.status !== "extracted" && p.status !== "ocr_needed",
  ).length;
  const extractedCount = papers.filter((p) => p.status === "extracted").length;
  const isBatchRunning =
    batchJob !== null &&
    (batchJob.status === "queued" || batchJob.status === "running");

  return (
    <div className="space-y-5 animate-fade-in">
      {workFilter && (
        <button
          onClick={() => setWorkFilter(undefined)}
          className="text-sm text-indigo-700 underline"
        >
          {workFilter === "extracted" ? "Đã bóc tách" : "Schema cũ"} · Xóa lọc
        </button>
      )}
      {/* Top Config Bar */}
      <div className="editorial-card p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <label
              htmlFor="m3-parser"
              className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1"
            >
              Parser
            </label>
            <select
              id="m3-parser"
              defaultValue="pymupdf"
              className="px-3 py-2 rounded-[4px] border border-slate-200 bg-slate-50 text-xs font-semibold text-slate-800"
            >
              <option value="pymupdf">PyMuPDF (pymupdf4llm)</option>
              <option value="docling" disabled>
                Docling (Phase 2 — Chưa kích hoạt)
              </option>
              <option value="marker" disabled>
                Marker (Phase 2 — Chưa kích hoạt)
              </option>
            </select>
          </div>

          <div>
            <label
              htmlFor="m3-model"
              className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1"
            >
              Mô hình
            </label>
            <select
              id="m3-model"
              defaultValue="gemini"
              className="px-3 py-2 rounded-[4px] border border-slate-200 bg-slate-50 text-xs font-semibold text-indigo-700"
            >
              <option value="gemini">Gemini 2.5 Flash</option>
              <option value="gpt4o" disabled>
                GPT-4o-mini (Phase 2 — Chưa kích hoạt)
              </option>
            </select>
          </div>

          <div className="pt-4">
            <button
              type="button"
              onClick={() => setSchemaModalOpen(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-[4px] border border-slate-200 hover:border-indigo-400 text-xs font-semibold text-slate-700 bg-white"
            >
              <Code2 className="w-4 h-4 text-indigo-600" />
              Schema ({extractionSchema.length})
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isBatchRunning || readyCount === 0}
            onClick={() => void handleBatchExtract()}
            className="editorial-btn-primary inline-flex items-center gap-2 px-4 py-2 text-xs font-semibold disabled:opacity-50"
          >
            {isBatchRunning ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Cpu className="w-4 h-4" />
            )}
            {isBatchRunning
              ? "Đang bóc tách..."
              : `Bóc tách tất cả (${readyCount})`}
          </button>

          <button
            type="button"
            disabled={extractedCount === 0}
            onClick={onGoToStep4}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[4px] border border-slate-300 bg-white text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
          >
            Sang Bước 4 ({extractedCount} JSON)
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <StateBox
        loading={loadingList}
        error={listError}
        empty={!loadingList && !listError && papers.length === 0}
        emptyTitle="Chưa có bài báo Giữ (Include)"
        emptyDescription="Sàng lọc bài báo và tải PDF ở Bước 1 & 2 trước khi bóc tách JSON."
        onRetry={() => void loadList()}
      >
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left Master List */}
          <div className="lg:col-span-4 editorial-card overflow-hidden flex flex-col max-h-[640px]">
            <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
              Bài báo ({papers.length})
            </div>
            <div className="divide-y divide-slate-100 overflow-y-auto flex-1">
              {papers.map((p) => {
                const isSel =
                  selectedDetail?.id === p.id || selectedId === p.id;
                const schemaStale =
                  p.status === "extracted" &&
                  p.extraction_schema_hash !== extractionSchemaHash;
                let badgeCls = "bg-rose-50 text-slate-800 border-rose-200";
                let badgeLabel = "Thiếu PDF";
                if (p.status === "extracted") {
                  badgeCls = "bg-indigo-50 text-indigo-700 border-indigo-200";
                  badgeLabel = "Extracted";
                } else if (p.status === "ocr_needed") {
                  badgeCls = "bg-amber-50 text-slate-800 border-amber-300";
                  badgeLabel = "Cần OCR";
                } else if (p.pdf_path) {
                  badgeCls = "bg-emerald-50 text-slate-800 border-emerald-200";
                  badgeLabel = "Sẵn sàng (Có PDF)";
                }

                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setSelectedId(p.id)}
                    className={`w-full text-left p-4 transition border-l-4 ${
                      isSel
                        ? "bg-indigo-50/70 border-l-indigo-600"
                        : "hover:bg-slate-50 border-l-transparent"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 mb-1">
                      <span className="font-mono text-[11px] text-slate-500 truncate">
                        {p.doi ?? "Không có DOI"}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${badgeCls}`}
                      >
                        {badgeLabel}
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-slate-900 line-clamp-2 leading-snug">
                      {p.title}
                    </div>
                    {schemaStale ? (
                      <span className="mt-1 inline-block px-1.5 py-0.5 rounded-[3px] bg-amber-100 text-slate-800 text-[10px] font-semibold">
                        Schema đã đổi
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Right Detail Inspector */}
          <div className="lg:col-span-8 editorial-card overflow-hidden flex flex-col min-h-[540px]">
            {!selectedDetail ? (
              <div className="p-10 text-center text-slate-500 text-sm">
                Chọn một bài báo để xem chi tiết.
              </div>
            ) : (
              <>
                <div className="px-5 pt-4 border-b border-slate-200 bg-slate-50/70">
                  <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
                    <div className="min-w-0 flex-1">
                      <div className="font-mono text-xs text-indigo-700 mb-0.5">
                        {selectedDetail.doi ?? "Không có DOI"}
                      </div>
                      <h3 className="font-display font-bold text-slate-900 text-sm sm:text-base leading-snug">
                        {selectedDetail.title}
                      </h3>
                      {onOpenPaper && (
                        <button
                          onClick={() => onOpenPaper(selectedDetail.id)}
                          className="mt-2 text-xs text-indigo-700 underline"
                        >
                          Đọc paper
                        </button>
                      )}
                    </div>

                    {selectedDetail.pdf_path ? (
                      <button
                        type="button"
                        disabled={extractingSingle}
                        onClick={() =>
                          void handleExtractSingle(selectedDetail.id)
                        }
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[4px] bg-white border border-indigo-300 hover:bg-indigo-50 text-indigo-700 text-xs font-semibold shrink-0 disabled:opacity-50"
                      >
                        {extractingSingle ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <RefreshCw className="w-3.5 h-3.5" />
                        )}
                        {selectedDetail.status === "extracted"
                          ? "Bóc tách lại"
                          : "Bóc tách bài này"}
                      </button>
                    ) : null}
                  </div>

                  <div className="flex gap-5">
                    <button
                      type="button"
                      onClick={() => setInspectorTab("json")}
                      className={`pb-2.5 text-xs font-semibold border-b-2 transition ${
                        inspectorTab === "json"
                          ? "border-indigo-600 text-indigo-700"
                          : "border-transparent text-slate-500"
                      }`}
                    >
                      JSON
                    </button>
                    <button
                      type="button"
                      onClick={() => setInspectorTab("markdown")}
                      className={`pb-2.5 text-xs font-semibold border-b-2 transition ${
                        inspectorTab === "markdown"
                          ? "border-indigo-600 text-indigo-700"
                          : "border-transparent text-slate-500"
                      }`}
                    >
                      Markdown
                    </button>
                  </div>
                </div>

                <div className="p-5 flex-1 overflow-y-auto">
                  {!selectedDetail.pdf_path ? (
                    <div className="py-12 text-center space-y-2">
                      <FileWarning className="w-8 h-8 text-slate-800 mx-auto" />
                      <h4 className="font-semibold text-sm text-slate-800">
                        Chưa có PDF
                      </h4>
                      <p className="text-xs text-slate-500">
                        Hãy tải hoặc upload file .pdf ở Bước 2 trước khi bóc
                        tách.
                      </p>
                    </div>
                  ) : selectedDetail.status === "ocr_needed" ? (
                    <div
                      role="alert"
                      className="p-5 rounded-[4px] border border-amber-300 bg-amber-50 space-y-2"
                    >
                      <div className="flex items-center gap-2 text-slate-800 font-bold text-sm">
                        <AlertTriangle className="w-4 h-4" />
                        Cần OCR
                      </div>
                      <p className="text-xs text-slate-800">
                        {selectedDetail.extraction_error ||
                          "File PDF không chứa lớp văn bản (ảnh scan). Đã chặn gửi LLM để tránh ảo giác."}
                      </p>
                    </div>
                  ) : inspectorTab === "markdown" ? (
                    <div className="space-y-2">
                      {selectedDetail.truncated_for_llm ? (
                        <div className="text-xs text-slate-800 bg-amber-50 border border-amber-200 px-3 py-1.5 rounded-[4px]">
                          Nội dung đã cắt gọn ở ngưỡng tối đa để gửi LLM.
                        </div>
                      ) : null}
                      <pre className="p-4 rounded-[4px] bg-slate-50 border border-slate-200 font-mono text-xs text-slate-800 whitespace-pre-wrap leading-relaxed">
                        {selectedDetail.markdown_content ||
                          "Chưa có nội dung Markdown — bấm 'Bóc tách bài này' để parse PDF bằng PyMuPDF."}
                      </pre>
                    </div>
                  ) : selectedDetail.status !== "extracted" ||
                    !selectedDetail.extracted_json ? (
                    <div className="py-12 text-center space-y-3">
                      <Sparkles className="w-8 h-8 text-slate-800 mx-auto" />
                      <h4 className="font-semibold text-sm text-slate-800">
                        Sẵn sàng bóc tách theo Dynamic Schema
                      </h4>
                      <button
                        type="button"
                        disabled={extractingSingle}
                        onClick={() =>
                          void handleExtractSingle(selectedDetail.id)
                        }
                        className="editorial-btn-primary px-4 py-2 text-xs font-semibold"
                      >
                        Bóc tách JSON ngay
                      </button>
                    </div>
                  ) : (
                    <div className="space-y-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="inline-flex rounded-[4px] bg-slate-100 p-1">
                          <button
                            type="button"
                            onClick={() => setJsonViewMode("cards")}
                            className={`px-3 py-1 rounded-[3px] text-xs font-semibold ${
                              jsonViewMode === "cards"
                                ? "bg-white text-slate-900 shadow-sm"
                                : "text-slate-500"
                            }`}
                          >
                            Thẻ
                          </button>
                          <button
                            type="button"
                            onClick={() => setJsonViewMode("code")}
                            className={`px-3 py-1 rounded-[3px] text-xs font-semibold ${
                              jsonViewMode === "code"
                                ? "bg-white text-slate-900 shadow-sm"
                                : "text-slate-500"
                            }`}
                          >
                            JSON
                          </button>
                        </div>

                        <div className="flex items-center gap-2">
                          {selectedDetail.extraction_edited ? (
                            <span className="px-2 py-0.5 rounded-[3px] bg-amber-50 border border-amber-200 text-[11px] text-slate-800 font-semibold">
                              Đã chỉnh sửa tay
                            </span>
                          ) : null}
                          <button
                            type="button"
                            onClick={() => {
                              setEditing((v) => !v);
                              setEditJsonText(
                                JSON.stringify(
                                  selectedDetail.extracted_json,
                                  null,
                                  2,
                                ),
                              );
                            }}
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-[4px] border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                            {editing ? "Hủy sửa" : "Chỉnh sửa"}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              void navigator.clipboard?.writeText(
                                JSON.stringify(
                                  selectedDetail.extracted_json,
                                  null,
                                  2,
                                ),
                              );
                              onNotify("Đã sao chép JSON.", "success");
                            }}
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-[4px] bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold"
                          >
                            <Copy className="w-3.5 h-3.5" />
                            Copy JSON
                          </button>
                        </div>
                      </div>

                      {editing ? (
                        <div className="space-y-3">
                          <textarea
                            rows={14}
                            aria-label="Chỉnh sửa JSON bóc tách"
                            value={editJsonText}
                            onChange={(e) => setEditJsonText(e.target.value)}
                            className="w-full p-3.5 rounded-[4px] bg-slate-950 text-white font-mono text-xs leading-relaxed"
                          />
                          <div className="flex justify-end">
                            <button
                              type="button"
                              disabled={savingEdit}
                              onClick={() => void handleSaveEdit()}
                              className="editorial-btn-primary inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold"
                            >
                              <Save className="w-3.5 h-3.5" />
                              Lưu JSON
                            </button>
                          </div>
                        </div>
                      ) : jsonViewMode === "code" ? (
                        <pre className="p-4 rounded-[4px] bg-slate-950 text-white font-mono text-xs overflow-x-auto leading-relaxed">
                          {JSON.stringify(
                            selectedDetail.extracted_json,
                            null,
                            2,
                          )}
                        </pre>
                      ) : (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                          {extractionSchema.map((field) => {
                            const val =
                              selectedDetail.extracted_json?.[field.key];
                            return (
                              <div
                                key={field.key}
                                className="p-3.5 rounded-[4px] bg-slate-50 border border-slate-200"
                              >
                                <div className="font-semibold text-indigo-700 uppercase text-[10px] mb-1">
                                  {field.label} ({field.key})
                                </div>
                                {Array.isArray(val) ? (
                                  <ul className="list-disc pl-4 space-y-1 text-slate-800">
                                    {val.map((item, idx) => (
                                      <li key={idx}>{String(item)}</li>
                                    ))}
                                  </ul>
                                ) : (
                                  <div className="text-slate-800 leading-relaxed whitespace-pre-wrap">
                                    {val !== undefined && val !== null
                                      ? String(val)
                                      : "—"}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        </div>
      </StateBox>

      <SchemaPreviewModal
        open={schemaModalOpen}
        onClose={() => setSchemaModalOpen(false)}
        fields={extractionSchema}
        schemaHash={extractionSchemaHash}
      />
    </div>
  );
}
