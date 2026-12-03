import React from "react";
import { getApiBaseUrl } from "@/lib/api/client";
import type { LibraryRecordDetail } from "./types";

interface LibraryRecordPanelProps {
  detail: LibraryRecordDetail;
  editTitle: string;
  editDoi: string;
  detailPdf: File | null;
  busy: boolean;
  canAttachPdf?: boolean;
  onRead?: () => void;
  setEditTitle: (value: string) => void;
  setEditDoi: (value: string) => void;
  setDetailPdf: (value: File | null) => void;
  onClose: () => void;
  saveDetail: () => Promise<void>;
  attachPdf: () => Promise<void>;
}

export function LibraryRecordPanel({
  detail,
  editTitle,
  editDoi,
  detailPdf,
  busy,
  canAttachPdf = true,
  onRead,
  setEditTitle,
  setEditDoi,
  setDetailPdf,
  onClose,
  saveDetail,
  attachPdf,
}: LibraryRecordPanelProps) {
  return (
    <div className="border p-4 space-y-3">
      <button onClick={() => onClose()} className="float-right">
        Đóng
      </button>
      <h3 className="font-bold">{detail.title}</h3>
      {onRead && (
        <button onClick={onRead} className="text-sm text-indigo-700 underline">
          Đọc paper
        </button>
      )}
      <div className="flex flex-wrap gap-2 items-end">
        <label className="text-sm">
          Tiêu đề
          <input
            className="block border p-2"
            value={editTitle}
            onChange={(event) => setEditTitle(event.target.value)}
          />
        </label>
        <label className="text-sm">
          DOI
          <input
            className="block border p-2"
            value={editDoi}
            onChange={(event) => setEditDoi(event.target.value)}
          />
        </label>
        <button
          disabled={busy || !editTitle.trim()}
          onClick={() => void saveDetail()}
          className="border px-3 py-2 disabled:opacity-40"
        >
          Lưu thông tin
        </button>
      </div>
      <p>{detail.abstract || "Chưa có abstract."}</p>
      <p className="text-sm">
        Nguồn metadata: {JSON.stringify(detail.metadata_sources)}
      </p>
      <h4 className="font-semibold">Dự án đã sử dụng</h4>
      {(detail.project_links ?? []).map((link) => (
        <div key={link.project_id} className="border-b py-2 text-sm space-y-1">
          <p className="font-semibold">
            {link.project_name} · {link.screening_status}{" "}
            {link.deleted_at && "· Đã gỡ"}
          </p>
          <p>
            Lý do: {link.screening_reason || "Chưa ghi lý do"} · Nguồn:{" "}
            {link.source_origin}
          </p>
          {(link.provenance ?? [])
            .filter((entry) => entry.merged_paper_id != null)
            .map((entry, index) => (
              <details
                key={`${String(entry.merged_paper_id)}-${index}`}
                className="border border-slate-200 p-2"
              >
                <summary>
                  Bài đã gộp #{String(entry.merged_paper_id)} ·{" "}
                  {String(entry.screening_status ?? "chưa sàng lọc")} ·{" "}
                  {String(entry.screening_reason || "chưa ghi lý do")}
                </summary>
                <p className="mt-2 break-all">
                  Schema:{" "}
                  {String(entry.extraction_schema_hash || "Chưa ghi phiên bản")}
                </p>
                {typeof entry.pdf_version_id === "number" && (
                  <a
                    className="text-indigo-700 underline"
                    target="_blank"
                    rel="noreferrer"
                    href={`${getApiBaseUrl()}/api/v1/library/${detail.id}/pdf/${entry.pdf_version_id}`}
                  >
                    Mở PDF của bài đã gộp
                  </a>
                )}
                {entry.extracted_json != null && (
                  <pre className="whitespace-pre-wrap break-words">
                    {JSON.stringify(entry.extracted_json, null, 2)}
                  </pre>
                )}
              </details>
            ))}
          {link.extracted_json && (
            <details>
              <summary>Dữ liệu bóc tách của dự án</summary>
              <p className="break-all">
                Schema: {link.extraction_schema_hash || "Chưa ghi phiên bản"}
              </p>
              <pre className="whitespace-pre-wrap break-words">
                {JSON.stringify(link.extracted_json, null, 2)}
              </pre>
            </details>
          )}
        </div>
      ))}
      <h4 className="font-semibold">Phiên bản PDF</h4>
      {(detail.pdf_versions ?? []).length ? (
        (detail.pdf_versions ?? []).map((pdf) => (
          <p key={pdf.id} className="text-sm">
            <a
              className="text-indigo-700 underline"
              target="_blank"
              rel="noreferrer"
              href={`${getApiBaseUrl()}/api/v1/library/${detail.id}/pdf/${pdf.id}`}
            >
              Mở phiên bản {pdf.version}
            </a>{" "}
            · {pdf.source_description || "Chưa ghi nguồn"}
          </p>
        ))
      ) : (
        <p>Chưa có PDF.</p>
      )}
      <div>
        <label className="text-sm">
          Gắn PDF vào bài này{" "}
          <input
            type="file"
            accept=".pdf,application/pdf"
            onChange={(event) => setDetailPdf(event.target.files?.[0] ?? null)}
          />
        </label>{" "}
        <button
          disabled={!canAttachPdf || !detailPdf || busy}
          onClick={() => void attachPdf()}
          className="border px-3 py-2 disabled:opacity-40"
        >
          Gắn PDF
        </button>
      </div>
    </div>
  );
}
