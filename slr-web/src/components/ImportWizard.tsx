"use client";

import React, { useEffect, useRef, useState } from "react";
import { getApiBaseUrl } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type Preview = components["schemas"]["ImportPreviewResponse"];
type Batch = components["schemas"]["ImportBatchResponse"];
type Stage = "file" | "mapping" | "preview" | "confirm";
type Filter = "all" | "new" | "matched" | "duplicate_suspect" | "error";

const fields = [
  ["title", "Tiêu đề"], ["doi", "DOI"], ["authors", "Tác giả"], ["year", "Năm"],
  ["venue", "Tạp chí / hội nghị"], ["abstract", "Tóm tắt"], ["citations", "Trích dẫn"],
  ["notes", "Ghi chú cũ"], ["legacy_decision", "Quyết định cũ"],
] as const;
const stages: { id: Stage; label: string }[] = [
  { id: "file", label: "Chọn tệp" }, { id: "mapping", label: "Ánh xạ cột" },
  { id: "preview", label: "Xem trước" }, { id: "confirm", label: "Xác nhận" },
];

export function ImportWizard({ projectId, onClose, onComplete }: {
  projectId: number;
  onClose: () => void;
  onComplete: (batch: Batch) => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [stage, setStage] = useState<Stage>("file");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [filter, setFilter] = useState<Filter>("all");
  const [addToProject, setAddToProject] = useState(false);
  const [enrich, setEnrich] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => { if (dialog?.open) dialog.close(); };
  }, []);

  async function inspect(useMapping: boolean) {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      form.append("file", file);
      if (useMapping) form.append("column_mapping", JSON.stringify(mapping));
      const response = await fetch(`${getApiBaseUrl()}/api/v1/projects/${projectId}/imports/preview`, { method: "POST", body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.message || "Không thể đọc tệp.");
      const result = data as Preview;
      if (result.total_rows === 0 && result.error_rows.length > 0) throw new Error(result.error_rows.map((item) => String(item.error)).join("; "));
      setPreview(result);
      if (!useMapping) setMapping(result.suggested_mapping);
      setFilter("all");
      setStage(useMapping ? "preview" : "mapping");
    } catch (err) { setError(err instanceof Error ? err.message : "Không thể đọc tệp."); }
    finally { setBusy(false); }
  }

  async function confirm() {
    if (!file || !preview) return;
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("column_mapping", JSON.stringify(mapping));
      form.append("add_to_project", String(addToProject));
      form.append("enrich", String(enrich));
      const response = await fetch(`${getApiBaseUrl()}/api/v1/projects/${projectId}/imports/confirm`, { method: "POST", body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.message || "Không thể bắt đầu lượt nhập.");
      onComplete(data as Batch);
    } catch (err) { setError(err instanceof Error ? err.message : "Không thể bắt đầu lượt nhập."); }
    finally { setBusy(false); }
  }

  const close = () => { if (!busy) onClose(); };
  const filters: { id: Filter; label: string; count: number }[] = preview ? [
    { id: "all", label: "Tất cả", count: preview.total_rows },
    { id: "new", label: "Mới", count: preview.new_records },
    { id: "matched", label: "Đã có", count: preview.matched_records },
    { id: "duplicate_suspect", label: "Nghi trùng", count: preview.duplicate_suspects },
    { id: "error", label: "Lỗi", count: preview.errors },
  ] : [];

  return <dialog ref={dialogRef} aria-labelledby="import-title" onCancel={(event) => { event.preventDefault(); close(); }}
    className="fixed inset-0 m-0 h-dvh max-h-none w-screen max-w-none overflow-hidden bg-slate-50 p-0 text-slate-900 backdrop:bg-slate-900/50">
    <div className="flex h-full flex-col">
      <header className="border-b border-slate-300 bg-white px-5 py-4 sm:px-8">
        <div className="mx-auto flex max-w-5xl items-start justify-between gap-4">
          <div><h2 id="import-title" className="font-display text-2xl font-bold">Nhập paper từ tệp</h2><p className="mt-1 text-sm text-slate-700">Xem và kiểm tra dữ liệu trước khi lưu vào thư viện.</p></div>
          <button type="button" onClick={close} disabled={busy} className="shrink-0 whitespace-nowrap border border-slate-300 px-3 py-2 text-sm disabled:opacity-50">Hủy nhập</button>
        </div>
      </header>
      <nav aria-label="Các bước nhập" className="border-b border-slate-200 bg-white px-5 sm:px-8">
        <ol className="mx-auto flex max-w-5xl flex-wrap gap-x-6 gap-y-1 py-3 text-sm">
          {stages.map((item, index) => <li key={item.id} aria-current={item.id === stage ? "step" : undefined} className={item.id === stage ? "font-bold text-indigo-700" : "text-slate-600"}>{index + 1}. {item.label}</li>)}
        </ol>
      </nav>
      <main className="min-h-0 flex-1 overflow-y-auto px-5 py-7 sm:px-8">
        <div className="mx-auto max-w-5xl space-y-5">
          {error && <p role="alert" className="border border-red-300 bg-red-50 p-3 text-sm text-slate-800">{error}</p>}
          {stage === "file" && <section className="space-y-4"><div><h3 className="font-display text-xl font-bold">Chọn dữ liệu cần nhập</h3><p className="mt-1 text-sm text-slate-700">Hỗ trợ CSV UTF-8 hoặc tệp .txt chứa một DOI mỗi dòng.</p></div>
            <label className="block text-sm font-semibold">Tệp CSV hoặc danh sách DOI<input autoFocus type="file" accept=".csv,.txt" className="mt-2 block w-full max-w-xl border border-slate-300 bg-white p-3 font-normal" onChange={(event) => { setFile(event.target.files?.[0] ?? null); setPreview(null); setError(""); }} /></label>
          </section>}
          {stage === "mapping" && preview && <section className="space-y-4"><div><h3 className="font-display text-xl font-bold">Ánh xạ các cột</h3><p className="mt-1 text-sm text-slate-700">Kiểm tra gợi ý cho {file?.name}. Cột không ánh xạ vẫn được giữ trong dữ liệu nguồn.</p></div>
            <div className="grid gap-3 sm:grid-cols-2">{preview.detected_headers.map((column) => <label key={column} className="flex flex-col gap-1 text-sm font-semibold">{column}<select aria-label={`Ánh xạ ${column}`} className="border border-slate-300 bg-white p-2 font-normal" value={mapping[column] || ""} onChange={(event) => { const next = { ...mapping }; if (event.target.value) next[column] = event.target.value; else delete next[column]; setMapping(next); }}><option value="">Không ánh xạ</option>{fields.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>)}</div>
          </section>}
          {stage === "preview" && preview && <section className="space-y-4"><div><h3 className="font-display text-xl font-bold">Xem trước từng dòng</h3><p className="mt-1 text-sm text-slate-700">Chưa có thay đổi nào được lưu. Các trường hợp nghi trùng cần bạn đối soát sau khi nhập.</p></div>
            <div aria-label="Lọc dòng xem trước" className="flex flex-wrap gap-2">{filters.map((item) => <button key={item.id} type="button" aria-pressed={filter === item.id} onClick={() => setFilter(item.id)} className={`border px-3 py-2 text-sm ${filter === item.id ? "border-indigo-700 bg-indigo-700 text-white" : "border-slate-300 bg-white"}`}>{item.label} ({item.count})</button>)}</div>
            <div className="border-y border-slate-300 bg-white">{preview.preview_rows.filter((row) => filter === "all" || row.status === filter).map((row) => <div key={row.row} className="border-b border-slate-200 px-4 py-3 text-sm last:border-0"><p className="font-semibold">Dòng {row.row} · {row.title || row.doi || "Thiếu thông tin"}</p><p className="mt-1 text-slate-700">{({ new: "Tạo mới", matched: "Khớp DOI", duplicate_suspect: "Nghi trùng", error: "Lỗi" } as const)[row.status]}{row.error ? ` · ${row.error}` : ""}{row.suspect_title ? ` · Có thể trùng: ${row.suspect_title}` : ""}{row.suspect_row ? ` (dòng ${row.suspect_row})` : ""}</p></div>)}{preview.preview_rows.filter((row) => filter === "all" || row.status === filter).length === 0 && <p className="p-4 text-sm text-slate-700">Không có dòng trong nhóm này.</p>}</div>
          </section>}
          {stage === "confirm" && preview && <section className="space-y-4"><div><h3 className="font-display text-xl font-bold">Xác nhận nhập</h3><p className="mt-1 text-sm text-slate-700">{file?.name} · {preview.total_rows} dòng · {preview.errors} dòng lỗi</p></div>
            <p className="text-sm text-slate-700">Các dòng hợp lệ sẽ được xử lý trong nền. Bạn có thể xem tiến độ và sửa dòng lỗi trong lịch sử nhập.</p>
            <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={addToProject} onChange={(event) => setAddToProject(event.target.checked)} /> Thêm các bài vào dự án hiện tại để sàng lọc</label>
            <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={enrich} onChange={(event) => setEnrich(event.target.checked)} /> Tra cứu metadata cho DOI từ OpenAlex hoặc Semantic Scholar</label>
          </section>}
        </div>
      </main>
      <footer className="border-t border-slate-300 bg-white px-5 py-4 sm:px-8"><div className="mx-auto flex max-w-5xl items-center justify-between gap-3">
        <button type="button" disabled={busy || stage === "file"} onClick={() => { setError(""); setStage(stage === "confirm" ? "preview" : stage === "preview" ? "mapping" : "file"); }} className="border border-slate-300 px-4 py-2 text-sm disabled:opacity-40">Quay lại</button>
        {stage === "file" ? <button type="button" disabled={!file || busy} onClick={() => void inspect(false)} className="editorial-btn-primary px-4 py-2 text-sm font-semibold disabled:opacity-40">{busy ? "Đang đọc…" : "Tiếp tục"}</button>
          : stage === "mapping" ? <button type="button" disabled={busy} onClick={() => void inspect(true)} className="editorial-btn-primary px-4 py-2 text-sm font-semibold disabled:opacity-40">{busy ? "Đang xem trước…" : "Xem trước"}</button>
          : stage === "preview" ? <button type="button" disabled={busy || !preview?.total_rows} onClick={() => setStage("confirm")} className="editorial-btn-primary px-4 py-2 text-sm font-semibold disabled:opacity-40">Tiếp tục</button>
          : <button type="button" disabled={busy} onClick={() => void confirm()} className="editorial-btn-primary px-4 py-2 text-sm font-semibold disabled:opacity-40">{busy ? "Đang gửi…" : "Xác nhận nhập"}</button>}
      </div></footer>
    </div>
  </dialog>;
}
