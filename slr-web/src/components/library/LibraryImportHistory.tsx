import React from "react";
import type {
  ImportBatch,
  ImportRow,
  RowCorrection,
  RowCorrections,
} from "./types";

interface LibraryImportHistoryProps {
  history: ImportBatch[];
  rowResults: Record<number, ImportRow[]>;
  rowEdits: RowCorrections;
  busy: boolean;
  showImportRows: (batchId: number) => Promise<void>;
  retryBatch: (batchId: number) => Promise<void>;
  onShowRecord: (recordId: number) => void;
  onEditRow: (
    batchId: number,
    row: number,
    field: keyof RowCorrection,
    value: string,
  ) => void;
}

function RowCorrectionFields({
  value,
  onChange,
}: {
  value: RowCorrection;
  onChange: (field: keyof RowCorrection, value: string) => void;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {(["title", "doi"] as const).map((field) => (
        <label key={field}>
          {field === "title" ? "Tiêu đề" : "DOI"}{" "}
          <input
            className="border p-1"
            placeholder="Giữ giá trị cũ"
            value={value[field] ?? ""}
            onChange={(event) => onChange(field, event.target.value)}
          />
        </label>
      ))}
    </div>
  );
}

export function LibraryImportHistory({
  history,
  rowResults,
  rowEdits,
  busy,
  showImportRows,
  retryBatch,
  onShowRecord,
  onEditRow,
}: LibraryImportHistoryProps) {
  return (
    <>
      <h3 className="font-semibold">Lịch sử nhập</h3>
      {history.map((entry) => (
        <div className="border-b py-2 text-sm space-y-2" key={entry.id}>
          <p>
            {entry.filename} · {entry.status} · {entry.processed_rows}/
            {entry.total_rows} dòng · {entry.errors} lỗi
          </p>
          <p className="text-slate-600">
            Bắt đầu {new Date(entry.created_at).toLocaleString("vi-VN")} · Tạo
            mới {entry.new_records} · Khớp DOI {entry.matched_records} · Nghi
            trùng khi xác nhận {entry.duplicate_suspects}
          </p>
          <button
            onClick={() => void showImportRows(entry.id)}
            className="underline text-indigo-700"
          >
            Xem từng dòng
          </button>
          {rowResults[entry.id] && (
            <div className="max-h-64 overflow-auto border p-2">
              {rowResults[entry.id]?.map((row) => (
                <div key={row.row} className="border-b py-2">
                  Dòng {row.row} ·{" "}
                  {
                    (
                      {
                        created: "Đã tạo",
                        matched: "Đã khớp",
                        processed: "Đã xử lý",
                        error: "Lỗi",
                        pending: "Chờ xử lý",
                      } as const
                    )[row.status]
                  }{" "}
                  · {row.title || row.error || "Chưa có paper"}
                  {row.library_record_id && (
                    <button
                      onClick={() => {
                        onShowRecord(row.library_record_id!);
                      }}
                      className="ml-2 text-indigo-700 underline"
                    >
                      Xem paper
                    </button>
                  )}
                  <details>
                    <summary>Dữ liệu gốc</summary>
                    <pre className="whitespace-pre-wrap break-words">
                      {JSON.stringify(row.values, null, 2)}
                    </pre>
                  </details>
                  {row.corrections &&
                    Object.keys(row.corrections).length > 0 && (
                      <details>
                        <summary>Chỉnh sửa khi thử lại</summary>
                        <pre className="whitespace-pre-wrap break-words">
                          {JSON.stringify(row.corrections, null, 2)}
                        </pre>
                      </details>
                    )}
                  {row.status === "pending" &&
                    ["failed", "partial"].includes(entry.status) && (
                      <RowCorrectionFields
                        value={rowEdits[entry.id]?.[row.row] ?? {}}
                        onChange={(field, value) =>
                          onEditRow(entry.id, row.row, field, value)
                        }
                      />
                    )}
                </div>
              ))}
            </div>
          )}
          {entry.error_details.map((error, index) => {
            const row = Number(error.row);
            const edit = rowEdits[entry.id]?.[row] ?? {};
            return (
              <div key={index} className="bg-slate-50 p-3 space-y-2">
                <p>
                  Dòng {row}: {String(error.error ?? "Không xác định")}
                </p>
                {row > 0 && (
                  <RowCorrectionFields
                    value={edit}
                    onChange={(field, value) =>
                      onEditRow(entry.id, row, field, value)
                    }
                  />
                )}
              </div>
            );
          })}
          {["failed", "partial"].includes(entry.status) && (
            <button
              disabled={busy}
              onClick={() => void retryBatch(entry.id)}
              className="border px-3 py-1 mt-2"
            >
              Thử lại dòng lỗi
            </button>
          )}
        </div>
      ))}
    </>
  );
}
