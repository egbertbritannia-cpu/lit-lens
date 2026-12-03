"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Modal } from "@/components/Modal";
import { StateBox } from "@/components/StateBox";
import { apiClient, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type PaperSummary = components["schemas"]["PaperSummary"];

interface DbInspectorModalProps {
  open: boolean;
  onClose: () => void;
  projectId: number | null;
}

export function DbInspectorModal({
  open,
  onClose,
  projectId,
}: DbInspectorModalProps) {
  const [papers, setPapers] = useState<PaperSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRows = useCallback(async () => {
    if (projectId === null) return;
    setLoading(true);
    setError(null);
    try {
      const data = unwrapOrThrow(
        await apiClient.GET("/api/v1/projects/{project_id}/papers", {
          params: {
            path: { project_id: projectId },
            query: { page: 1, page_size: 100 },
          },
        })
      );
      setPapers(data.items);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Không thể đọc bảng papers từ SQLite."
      );
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    if (open) {
      void loadRows();
    }
  }, [open, loadRows]);

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Cơ sở dữ liệu SQLite (bảng papers)"
      subtitle="Dữ liệu thật đang lưu trong SQLite cho dự án hiện tại."
      maxWidthClass="max-w-6xl"
    >
      <div className="p-4">
        <StateBox
          loading={loading}
          error={error}
          empty={!loading && !error && papers.length === 0}
          emptyTitle="Chưa có bản ghi nào trong bảng papers"
          emptyDescription="Hãy chạy tìm kiếm ở Bước 1 để lưu metadata bài báo vào SQLite."
          onRetry={() => void loadRows()}
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-100 text-slate-600 font-mono border-b border-slate-200 uppercase tracking-wider text-[11px]">
                  <th className="p-3">id</th>
                  <th className="p-3">doi</th>
                  <th className="p-3">title</th>
                  <th className="p-3">year</th>
                  <th className="p-3">screening_status</th>
                  <th className="p-3">pdf_path</th>
                  <th className="p-3">status</th>
                  <th className="p-3">schema_hash</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                {papers.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-100/60">
                    <td className="p-3 text-slate-500">{p.id}</td>
                    <td className="p-3 text-indigo-700 whitespace-nowrap">
                      {p.doi ?? "NULL"}
                    </td>
                    <td
                      className="p-3 font-sans text-slate-900 font-medium max-w-xs truncate"
                      title={p.title}
                    >
                      {p.title}
                    </td>
                    <td className="p-3 text-slate-600">{p.year ?? "NULL"}</td>
                    <td className="p-3 text-slate-700">{p.screening_status}</td>
                    <td
                      className={`p-3 max-w-[200px] truncate ${
                        p.pdf_path ? "text-slate-800" : "text-slate-400 italic"
                      }`}
                    >
                      {p.pdf_path ?? "NULL"}
                    </td>
                    <td className="p-3 whitespace-nowrap text-slate-700">
                      {p.status}
                    </td>
                    <td className="p-3 text-slate-500">
                      {p.extraction_schema_hash
                        ? p.extraction_schema_hash.slice(0, 10)
                        : "NULL"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </StateBox>
      </div>
    </Modal>
  );
}
