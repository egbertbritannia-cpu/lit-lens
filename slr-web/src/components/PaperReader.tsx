"use client";

import React, { useEffect, useRef, useState } from "react";
import { ExternalLink, X } from "lucide-react";
import { apiClient, getApiBaseUrl, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export type PaperReaderTarget =
  | { kind: "project"; projectId: number; paperId: number }
  | { kind: "library"; recordId: number };
type ReaderData =
  | { kind: "project"; paper: components["schemas"]["PaperDetail"] }
  | { kind: "library"; paper: components["schemas"]["LibraryRecordDetail"] };

export function PaperReader({
  target,
  onClose,
}: {
  target: PaperReaderTarget;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<ReaderData | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [tab, setTab] = useState<"metadata" | "pdf" | "extraction">("metadata");
  const [versionId, setVersionId] = useState<number | null>(null);
  const kind = target.kind;
  const projectId = target.kind === "project" ? target.projectId : null;
  const id = target.kind === "project" ? target.paperId : target.recordId;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const previous = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    return () => {
      dialog.close?.();
      document.body.style.overflow = overflow;
      previous?.focus();
    };
  }, []);

  useEffect(() => {
    let current = true;
    setData(null);
    setError("");
    setTab("metadata");
    setVersionId(null);
    async function load() {
      try {
        const result: ReaderData =
          kind === "project" && projectId !== null
            ? {
                kind: "project",
                paper: unwrapOrThrow(
                  await apiClient.GET(
                    "/api/v1/projects/{project_id}/papers/{paper_id}",
                    {
                      params: { path: { project_id: projectId, paper_id: id } },
                    },
                  ),
                ),
              }
            : {
                kind: "library",
                paper: unwrapOrThrow(
                  await apiClient.GET("/api/v1/library/{record_id}", {
                    params: { path: { record_id: id } },
                  }),
                ),
              };
        if (current) setData(result);
      } catch (err) {
        if (current)
          setError(err instanceof Error ? err.message : "Không thể tải paper.");
      }
    }
    void load();
    return () => {
      current = false;
    };
  }, [kind, projectId, id, attempt]);

  const versions =
    data?.kind === "library" ? (data.paper.pdf_versions ?? []) : [];
  const pdfUrl =
    data?.kind === "project" && data.paper.pdf_path
      ? `${getApiBaseUrl()}/api/v1/projects/${projectId}/papers/${id}/pdf`
      : versions.length
        ? `${getApiBaseUrl()}/api/v1/library/${id}/pdf/${versionId ?? versions[versions.length - 1]!.id}`
        : null;

  return (
    <dialog
      ref={dialogRef}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      aria-labelledby="reader-title"
      className="paper-reader"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="flex h-full flex-col bg-white">
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 px-5 py-4">
          <div className="min-w-0">
            <p className="text-xs text-slate-600 mb-1">Paper Detail / Reader</p>
            <h2
              id="reader-title"
              className="text-lg font-semibold text-slate-900 break-words"
            >
              {data?.paper.title ?? "Chi tiết paper"}
            </h2>
          </div>
          <button
            autoFocus
            onClick={onClose}
            aria-label="Đóng trình đọc paper"
            className="rounded-md p-2 text-slate-700 hover:bg-slate-100"
          >
            <X size={20} />
          </button>
        </header>
        {error ? (
          <div role="alert" className="p-5 text-sm">
            {error}
            <button
              onClick={() => setAttempt(attempt + 1)}
              className="ml-3 text-brand-700 underline"
            >
              Thử lại
            </button>
          </div>
        ) : !data ? (
          <p role="status" className="p-5 text-sm">
            Đang tải paper…
          </p>
        ) : (
          <>
            <div
              role="tablist"
              aria-label="Nội dung paper"
              className="flex border-b border-slate-200 px-5 gap-5"
              onKeyDown={(event) => {
                const tabs = ["metadata", "pdf", "extraction"] as const;
                const index = tabs.indexOf(tab);
                const next =
                  event.key === "ArrowRight"
                    ? (index + 1) % 3
                    : event.key === "ArrowLeft"
                      ? (index + 2) % 3
                      : event.key === "Home"
                        ? 0
                        : event.key === "End"
                          ? 2
                          : null;
                if (next === null) return;
                event.preventDefault();
                const id = tabs[next]!;
                setTab(id);
                document.getElementById(`reader-tab-${id}`)?.focus();
              }}
            >
              {(
                [
                  { id: "metadata", label: "Thông tin" },
                  { id: "pdf", label: "Đọc PDF" },
                  { id: "extraction", label: "Dữ liệu bóc tách" },
                ] as const
              ).map((item) => (
                <button
                  key={item.id}
                  role="tab"
                  id={`reader-tab-${item.id}`}
                  aria-controls="reader-content"
                  aria-selected={tab === item.id}
                  tabIndex={tab === item.id ? 0 : -1}
                  onClick={() => setTab(item.id)}
                  className={`border-b-2 py-3 text-sm ${tab === item.id ? "border-brand-600 text-brand-700" : "border-transparent text-slate-600"}`}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <div
              id="reader-content"
              role="tabpanel"
              aria-labelledby={`reader-tab-${tab}`}
              className="flex-1 min-h-0 overflow-y-auto"
            >
              {tab === "metadata" && (
                <div className="mx-auto max-w-4xl p-5 sm:p-8 space-y-6 text-sm">
                  <p className="text-slate-600">
                    {data.paper.authors.join(", ") || "Chưa rõ tác giả"} ·{" "}
                    {data.paper.year ?? "Chưa rõ năm"}
                  </p>
                  <dl className="grid sm:grid-cols-2 gap-4">
                    <div>
                      <dt className="text-slate-600">DOI</dt>
                      <dd className="mt-1 break-all">
                        {data.paper.doi ? (
                          <a
                            target="_blank"
                            rel="noreferrer"
                            className="text-brand-700 underline"
                            href={`https://doi.org/${encodeURIComponent(data.paper.doi)}`}
                          >
                            {data.paper.doi}
                          </a>
                        ) : (
                          "Chưa có DOI"
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-600">Tạp chí / Hội nghị</dt>
                      <dd className="mt-1">
                        {data.paper.venue || "Chưa có thông tin"}
                      </dd>
                    </div>
                  </dl>
                  <section>
                    <h3 className="font-semibold mb-2">Abstract</h3>
                    <p className="whitespace-pre-wrap leading-7">
                      {data.paper.abstract || "Paper chưa có abstract."}
                    </p>
                  </section>
                  {data.kind === "project" ? (
                    <p className="text-slate-600">
                      Sàng lọc: {data.paper.screening_status} ·{" "}
                      {data.paper.screening_reason || "Chưa ghi lý do"}
                    </p>
                  ) : (
                    <section>
                      <h3 className="font-semibold mb-2">Dự án đã sử dụng</h3>
                      {data.paper.project_links?.length ? (
                        data.paper.project_links.map((link) => (
                          <p
                            key={link.project_id}
                            className="py-2 border-b border-slate-200"
                          >
                            {link.project_name} · {link.screening_status}
                            {link.deleted_at ? " · Đã gỡ" : ""}
                          </p>
                        ))
                      ) : (
                        <p>Paper chưa được thêm vào dự án.</p>
                      )}
                    </section>
                  )}
                </div>
              )}
              {tab === "pdf" && (
                <div className="flex h-full min-h-80 flex-col">
                  {pdfUrl ? (
                    <>
                      <div className="flex flex-wrap justify-between items-center gap-3 p-3 text-sm bg-slate-50">
                        {versions.length > 0 && (
                          <label>
                            Phiên bản PDF{" "}
                            <select
                              aria-label="Phiên bản PDF"
                              value={
                                versionId ?? versions[versions.length - 1]!.id
                              }
                              onChange={(event) =>
                                setVersionId(Number(event.target.value))
                              }
                              className="border border-slate-300 bg-white p-1"
                            >
                              {versions.map((v) => (
                                <option key={v.id} value={v.id}>
                                  Phiên bản {v.version}
                                </option>
                              ))}
                            </select>
                          </label>
                        )}
                        <a
                          href={pdfUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="flex items-center gap-2 text-brand-700 underline"
                        >
                          Mở PDF trong tab mới <ExternalLink size={14} />
                        </a>
                      </div>
                      <iframe
                        title={`PDF: ${data.paper.title}`}
                        src={pdfUrl}
                        className="w-full flex-1 min-h-80 border-0"
                      />
                    </>
                  ) : (
                    <div className="p-8 text-sm">
                      <h3 className="font-semibold">Chưa có PDF</h3>
                      <p className="mt-2 text-slate-600">
                        Thêm PDF ở Screening hoặc gắn phiên bản PDF từ Library.
                      </p>
                    </div>
                  )}
                </div>
              )}
              {tab === "extraction" && (
                <div className="p-5 sm:p-8 text-sm space-y-5">
                  {data.kind === "project" ? (
                    <>
                      <h3 className="font-semibold">JSON bóc tách</h3>
                      <pre className="whitespace-pre-wrap break-words bg-slate-50 p-4 rounded-md">
                        {data.paper.extracted_json
                          ? JSON.stringify(data.paper.extracted_json, null, 2)
                          : "Chưa có dữ liệu bóc tách."}
                      </pre>
                      <h3 className="font-semibold">Nội dung Markdown</h3>
                      <pre className="whitespace-pre-wrap break-words leading-6">
                        {data.paper.markdown_content ||
                          "Chưa có nội dung Markdown."}
                      </pre>
                    </>
                  ) : (
                    <>
                      <h3 className="font-semibold">Dữ liệu theo dự án</h3>
                      {data.paper.project_links?.filter(
                        (link) => link.extracted_json,
                      ).length ? (
                        data.paper.project_links
                          .filter((link) => link.extracted_json)
                          .map((link) => (
                            <section key={link.project_id}>
                              <h4 className="font-semibold">
                                {link.project_name}
                              </h4>
                              <pre className="mt-2 whitespace-pre-wrap break-words bg-slate-50 p-4">
                                {JSON.stringify(link.extracted_json, null, 2)}
                              </pre>
                            </section>
                          ))
                      ) : (
                        <p>Chưa có dữ liệu bóc tách trong các dự án.</p>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </dialog>
  );
}
