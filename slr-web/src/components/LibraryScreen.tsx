"use client";

import React, { useState } from "react";
import { apiClient, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { ImportWizard } from "./ImportWizard";
import { PaperReader } from "./PaperReader";

import { importLibraryPdf } from "@/lib/api/library";
import { LibraryRecordPanel } from "./library/LibraryRecordPanel";
import { LibraryImportHistory } from "./library/LibraryImportHistory";
import { useLibrarySearch } from "./library/useLibrarySearch";
import { useImportHistory } from "./library/useImportHistory";
import type {
  DuplicatePair as Pair,
  ImportBatch as Batch,
} from "./library/types";

export function LibraryScreen({
  projectId,
  onChanged,
  initialLibrarySource = false,
  initialDuplicates = false,
  importsOnly = false,
}: {
  projectId: number | null;
  importsOnly?: boolean;
  onChanged: () => Promise<void>;
  initialLibrarySource?: boolean;
  initialDuplicates?: boolean;
}) {
  const [tab, setTab] = useState<"library" | "import" | "duplicates">(
    importsOnly ? "import" : initialDuplicates ? "duplicates" : "library",
  );
  const [readerId, setReaderId] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [yearFrom, setYearFrom] = useState("");
  const [yearTo, setYearTo] = useState("");
  const [pdfFilter, setPdfFilter] = useState("");
  const [projectOnly, setProjectOnly] = useState(initialLibrarySource);
  const [librarySource, setLibrarySource] = useState(initialLibrarySource);
  const [detail, setDetail] = useState<
    components["schemas"]["LibraryRecordDetail"] | null
  >(null);
  const [editTitle, setEditTitle] = useState("");
  const [editDoi, setEditDoi] = useState("");
  const [detailPdf, setDetailPdf] = useState<File | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [restorable, setRestorable] = useState<
    components["schemas"]["RestorableLinkInfo"][]
  >([]);
  const [addResults, setAddResults] = useState<
    components["schemas"]["AddToProjectItem"][]
  >([]);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [batch, setBatch] = useState<Batch | null>(null);
  const [addPdfToProject, setAddPdfToProject] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const {
    items,
    total,
    pairs,
    reload: load,
  } = useLibrarySearch(
    {
      projectId,
      query,
      page,
      yearFrom,
      yearTo,
      pdfFilter,
      projectOnly,
      librarySource,
    },
    setMessage,
  );
  const {
    history,
    rowResults,
    rowEdits,
    reload: loadHistory,
    showRows: showImportRows,
    editRow,
    clearRows,
    markRunning,
  } = useImportHistory({
    projectId,
    enabled: tab === "import",
    onCompleted: () => Promise.all([onChanged(), load()]),
    onError: setMessage,
  });

  async function showDetail(id: number) {
    try {
      const result = unwrapOrThrow(
        await apiClient.GET("/api/v1/library/{record_id}", {
          params: { path: { record_id: id } },
        }),
      );
      setDetail(result);
      setEditTitle(result.title);
      setEditDoi(result.doi ?? "");
      setDetailPdf(null);
    } catch (err) {
      setMessage(
        err instanceof Error ? err.message : "Không thể tải chi tiết.",
      );
    }
  }

  async function saveDetail() {
    if (!detail) return;
    setBusy(true);
    try {
      const result = unwrapOrThrow(
        await apiClient.PATCH("/api/v1/library/{record_id}", {
          params: { path: { record_id: detail.id } },
          body: { title: editTitle, doi: editDoi || null },
        }),
      );
      setDetail(result);
      setMessage("Đã cập nhật thông tin paper.");
      await load();
    } catch (err) {
      setMessage(
        err instanceof Error ? err.message : "Không thể cập nhật paper.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function attachPdf() {
    if (projectId === null) return;
    if (!detail || !detailPdf) return;
    setBusy(true);
    try {
      setDetail(
        await importLibraryPdf(projectId, detailPdf, {
          targetRecordId: detail.id,
        }),
      );
      setDetailPdf(null);
      setMessage("Đã gắn PDF vào paper và dự án hiện tại.");
      await load();
      await onChanged();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Không thể gắn PDF.");
    } finally {
      setBusy(false);
    }
  }

  async function addSelected() {
    if (projectId === null) return;
    setBusy(true);
    try {
      const result = unwrapOrThrow(
        await apiClient.POST("/api/v1/projects/{project_id}/library/add", {
          params: { path: { project_id: projectId } },
          body: { library_record_ids: selected, restore_deleted: false },
        }),
      );
      setMessage(
        `Đã thêm ${result.added_count}, đã có ${result.skipped_count}. ${result.restorable_items?.length ?? 0} bài đã gỡ cần khôi phục.`,
      );
      setRestorable(result.restorable_items ?? []);
      setAddResults(result.results ?? []);
      setSelected([]);
      await onChanged();
      await load();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Không thể thêm bài.");
    } finally {
      setBusy(false);
    }
  }

  async function restoreRecords() {
    if (projectId === null) return;
    setBusy(true);
    try {
      const result = unwrapOrThrow(
        await apiClient.POST("/api/v1/projects/{project_id}/library/add", {
          params: { path: { project_id: projectId } },
          body: {
            library_record_ids: restorable.map(
              (item) => item.library_record_id,
            ),
            restore_deleted: true,
          },
        }),
      );
      setMessage(`Đã khôi phục ${result.restored_count ?? 0} bài.`);
      setRestorable([]);
      setAddResults(result.results ?? []);
      await onChanged();
      await load();
    } catch (err) {
      setMessage(
        err instanceof Error ? err.message : "Không thể khôi phục bài.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function retryBatch(id: number) {
    if (projectId === null) return;
    setBusy(true);
    try {
      const result = unwrapOrThrow(
        await apiClient.POST("/api/v1/imports/{batch_id}/retry", {
          params: {
            path: { batch_id: id },
            query: { run_in_background: true },
          },
          body: { row_overrides: rowEdits[id] ?? {} },
        }),
      );
      setBatch(result);
      clearRows(id);
      setMessage(
        "Đã gửi các dòng để thử lại; theo dõi tiến độ trong lịch sử nhập.",
      );
      await loadHistory();
      await load();
      await onChanged();
    } catch (err) {
      setMessage(
        err instanceof Error ? err.message : "Không thể thử lại lượt nhập.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function resolve(pair: Pair, merge: boolean) {
    setBusy(true);
    try {
      if (merge)
        unwrapOrThrow(
          await apiClient.POST("/api/v1/library/merge", {
            body: { target_id: pair.record_a.id, source_id: pair.record_b.id },
          }),
        );
      else
        unwrapOrThrow(
          await apiClient.POST("/api/v1/library/duplicates/dismiss", {
            body: {
              record_a_id: pair.record_a.id,
              record_b_id: pair.record_b.id,
            },
          }),
        );
      setMessage(merge ? "Đã gộp hai hồ sơ." : "Đã giữ hai hồ sơ riêng.");
      await load();
      await onChanged();
    } catch (err) {
      setMessage(
        err instanceof Error ? err.message : "Không thể xử lý cặp bài.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function uploadPdf() {
    if (projectId === null) return;
    if (!pdfFile) return;
    setBusy(true);
    try {
      await importLibraryPdf(projectId, pdfFile, {
        addToProject: addPdfToProject,
      });
      setMessage("Đã nhập PDF vào thư viện.");
      setPdfFile(null);
      await load();
      await onChanged();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Không thể nhập PDF.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-5">
      {!importsOnly && (
        <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
          {(
            [
              ["library", "Thư viện"],
              ["import", "Nhập paper"],
              ["duplicates", "Nghi trùng"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              onClick={() => {
                setTab(id);
                setMessage("");
              }}
              className={`px-3 py-2 text-sm ${tab === id ? "bg-indigo-600 text-white" : "text-slate-700 hover:bg-slate-100"}`}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {message && (
        <p role="status" className="p-3 bg-slate-100 text-sm">
          {message}
        </p>
      )}
      {addResults.length > 0 && (
        <div className="border p-4 space-y-2">
          <h3 className="font-semibold">Kết quả thêm vào dự án</h3>
          {addResults.map((item, index) => (
            <p key={`${item.library_record_id}-${index}`} className="text-sm">
              {item.title || `Paper #${item.library_record_id}`} ·{" "}
              {
                (
                  {
                    added: "Đã thêm",
                    already_present: "Đã có",
                    restore_required: "Cần khôi phục",
                    restored: "Đã khôi phục",
                    error: "Lỗi",
                  } as const
                )[item.status]
              }{" "}
              {item.message && `· ${item.message}`}
            </p>
          ))}
          <button
            onClick={() => setAddResults([])}
            className="text-sm underline"
          >
            Đóng kết quả
          </button>
        </div>
      )}
      {restorable.length > 0 && (
        <div className="border p-4 space-y-2">
          <h3 className="font-semibold">Bài đã gỡ khỏi dự án</h3>
          {restorable.map((item) => (
            <p key={item.library_record_id} className="text-sm">
              {item.title} · Quyết định trước đây: {item.prior_screening_status}{" "}
              · {item.prior_screening_reason || "Chưa ghi lý do"}
            </p>
          ))}
          <button
            disabled={busy}
            onClick={() => void restoreRecords()}
            className="border px-3 py-2"
          >
            Khôi phục các bài này
          </button>
          <button onClick={() => setRestorable([])} className="ml-3 px-3 py-2">
            Để sau
          </button>
        </div>
      )}
      {tab === "library" && (
        <div className="space-y-4">
          <div className="flex gap-2">
            <input
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setPage(1);
              }}
              placeholder="Tìm tiêu đề, tác giả hoặc DOI"
              aria-label="Tìm paper"
              className="border p-2 flex-1"
            />
            <button
              disabled={projectId === null || !selected.length || busy}
              onClick={() => void addSelected()}
              className="bg-indigo-600 text-white px-4 disabled:opacity-40"
            >
              Thêm vào dự án ({selected.length})
            </button>
          </div>
          <div className="flex flex-wrap gap-3 text-sm">
            <label>
              Từ năm{" "}
              <input
                type="number"
                value={yearFrom}
                onChange={(e) => {
                  setYearFrom(e.target.value);
                  setPage(1);
                }}
                className="border p-2 w-24"
              />
            </label>
            <label>
              Đến năm{" "}
              <input
                type="number"
                value={yearTo}
                onChange={(e) => {
                  setYearTo(e.target.value);
                  setPage(1);
                }}
                className="border p-2 w-24"
              />
            </label>
            <label>
              PDF{" "}
              <select
                value={pdfFilter}
                onChange={(e) => {
                  setPdfFilter(e.target.value);
                  setPage(1);
                }}
                className="border p-2"
              >
                <option value="">Tất cả</option>
                <option value="yes">Có PDF</option>
                <option value="no">Chưa có PDF</option>
              </select>
            </label>
            <label>
              <input
                type="checkbox"
                checked={projectOnly && projectId !== null}
                disabled={projectId === null}
                onChange={(e) => {
                  setProjectOnly(e.target.checked);
                  setPage(1);
                }}
              />{" "}
              Trong dự án hiện tại
            </label>
          </div>
          <p className="text-sm text-slate-500">
            {total} paper · Trang {page}
          </p>
          {librarySource && (
            <button
              onClick={() => {
                setLibrarySource(false);
                setPage(1);
              }}
              className="text-sm text-indigo-700 underline"
            >
              Nguồn thư viện · Xóa lọc
            </button>
          )}
          {items.length === 0 ? (
            <p>Không tìm thấy paper.</p>
          ) : (
            items.map((item) => (
              <div key={item.id} className="flex gap-3 border-b py-3">
                <input
                  aria-label={`Chọn ${item.title}`}
                  type="checkbox"
                  checked={selected.includes(item.id)}
                  onChange={(e) =>
                    setSelected(
                      e.target.checked
                        ? [...selected, item.id]
                        : selected.filter((id) => id !== item.id),
                    )
                  }
                />
                <div>
                  <button
                    className="font-bold text-left text-indigo-700 underline"
                    onClick={() => void showDetail(item.id)}
                  >
                    {item.title}
                  </button>
                  <span className="block text-sm text-slate-600">
                    {item.authors.join(", ")} {item.year && `· ${item.year}`} ·{" "}
                    {item.doi || "Chưa có DOI"} ·{" "}
                    {item.has_pdf ? "Có PDF" : "Chưa có PDF"}
                  </span>
                </div>
              </div>
            ))
          )}
          <div className="flex gap-3">
            <button
              disabled={page === 1}
              onClick={() => setPage(page - 1)}
              className="border px-3 py-1 disabled:opacity-40"
            >
              Trang trước
            </button>
            <button
              disabled={page * 50 >= total}
              onClick={() => setPage(page + 1)}
              className="border px-3 py-1 disabled:opacity-40"
            >
              Trang sau
            </button>
          </div>
          {detail && (
            <LibraryRecordPanel
              detail={detail}
              editTitle={editTitle}
              editDoi={editDoi}
              detailPdf={detailPdf}
              busy={busy}
              setEditTitle={setEditTitle}
              setEditDoi={setEditDoi}
              setDetailPdf={setDetailPdf}
              onClose={() => setDetail(null)}
              saveDetail={saveDetail}
              attachPdf={attachPdf}
              canAttachPdf={projectId !== null}
              onRead={() => setReaderId(detail.id)}
            />
          )}
        </div>
      )}
      {tab === "import" && projectId === null && (
        <p className="border border-slate-200 p-4 text-sm">
          Chọn dự án ở phía trên để nhập paper và lưu lịch sử nhập.
        </p>
      )}
      {tab === "import" && projectId !== null && (
        <div className="space-y-4">
          <div className="border-b pb-4 space-y-2">
            <h3 className="font-semibold">Nhập PDF rời</h3>
            <input
              type="file"
              accept=".pdf,application/pdf"
              onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
            />
            <button
              disabled={!pdfFile || busy}
              onClick={() => void uploadPdf()}
              className="border px-4 py-2 disabled:opacity-40"
            >
              Nhập PDF
            </button>
            <label className="block text-sm">
              <input
                type="checkbox"
                checked={addPdfToProject}
                onChange={(e) => setAddPdfToProject(e.target.checked)}
              />{" "}
              Thêm PDF vào dự án hiện tại để sàng lọc
            </label>
          </div>
          <div className="space-y-2">
            <h3 className="font-semibold">Nhập CSV hoặc danh sách DOI</h3>
            <p className="text-sm text-slate-700">
              Chọn tệp, ánh xạ cột và xem trước trước khi nhập.
            </p>
            <button
              type="button"
              onClick={() => setWizardOpen(true)}
              className="border px-4 py-2"
            >
              Bắt đầu nhập tệp
            </button>
          </div>
          {wizardOpen && (
            <ImportWizard
              projectId={projectId}
              onClose={() => setWizardOpen(false)}
              onComplete={(result) => {
                setWizardOpen(false);
                setBatch(result);
                markRunning();
                setMessage("Đã bắt đầu lượt nhập. Xem tiến độ bên dưới.");
                void Promise.all([load(), onChanged(), loadHistory()]).catch(
                  (err: unknown) =>
                    setMessage(
                      err instanceof Error
                        ? err.message
                        : "Không thể làm mới sau khi nhập.",
                    ),
                );
              }}
            />
          )}
          {batch && (
            <p>
              Lượt nhập #{batch.id} đã được gửi. Tiến độ được cập nhật trong
              lịch sử bên dưới.
            </p>
          )}
          <LibraryImportHistory
            history={history}
            rowResults={rowResults}
            rowEdits={rowEdits}
            busy={busy}
            showImportRows={showImportRows}
            retryBatch={retryBatch}
            onEditRow={editRow}
            onShowRecord={(id) => {
              if (importsOnly) setReaderId(id);
              else {
                setTab("library");
                void showDetail(id);
              }
            }}
          />
        </div>
      )}
      {tab === "duplicates" && (
        <div className="space-y-4">
          {pairs.length === 0 ? (
            <p>Không có cặp nghi trùng trong dự án.</p>
          ) : (
            pairs.map((pair) => (
              <div
                key={pair.record_a.id + "-" + pair.record_b.id}
                className="border p-4"
              >
                <p className="text-sm text-slate-500 mb-3">
                  Độ tương đồng {Math.round(pair.similarity_score * 100)}%
                </p>
                <div className="grid md:grid-cols-2 gap-4">
                  {[pair.record_a, pair.record_b].map((r) => (
                    <div key={r.id}>
                      <strong>{r.title}</strong>
                      <p className="text-sm">
                        {r.authors.join(", ")} · {r.year || "Chưa rõ năm"} ·{" "}
                        {r.doi || "Chưa có DOI"}
                      </p>
                      <p className="text-sm">
                        Nguồn: {JSON.stringify(r.metadata_sources ?? {})}
                      </p>
                    </div>
                  ))}
                </div>
                <div className="flex gap-3 mt-4">
                  <button
                    disabled={busy}
                    onClick={() => void resolve(pair, true)}
                    className="border px-3 py-2"
                  >
                    Gộp vào bài đầu
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => void resolve(pair, false)}
                    className="border px-3 py-2"
                  >
                    Giữ riêng
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      )}
      {readerId !== null && (
        <PaperReader
          target={{ kind: "library", recordId: readerId }}
          onClose={() => setReaderId(null)}
        />
      )}
    </section>
  );
}
