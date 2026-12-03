"use client";

import React, { useEffect, useState } from "react";
import { apiClient, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { PROJECT_STAGES, type StepNumber } from "@/lib/navigation";

type Stats = components["schemas"]["DashboardStats"];

export type DashboardFilter = "pending" | "missing_pdf" | "extracted" | "stale_schema" | "library" | "duplicates" | "legacy_duplicates";

export function DashboardOverview({ projectId, onSelectStep }: {
  projectId: number;
  onSelectStep: (step: StepNumber, filter: DashboardFilter | null) => void;
}) {
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    setStats(null);
    setError(null);
    apiClient.GET("/api/v1/projects/{project_id}/dashboard", {
      params: { path: { project_id: projectId } },
    }).then((result) => {
      const data = unwrapOrThrow(result);
      if (active) setStats(data);
    }).catch((err: unknown) => {
      if (active) setError(err instanceof Error ? err.message : "Không thể tải tổng quan.");
    });
    return () => { active = false; };
  }, [projectId, attempt]);

  if (error) return <div role="alert">{error} <button onClick={() => setAttempt(attempt + 1)}>Thử lại</button></div>;
  if (!stats) return <p>Đang tải tổng quan…</p>;

  const metrics = [
    { label: "Chờ sàng lọc", value: stats.pending_screening_count, filter: "pending" as const },
    { label: "Bài đã giữ thiếu PDF", value: stats.missing_pdf_count, filter: "missing_pdf" as const },
    { label: "Bài đã bóc tách", value: stats.extracted_count, filter: "extracted" as const },
    { label: "Dữ liệu theo schema cũ", value: stats.stale_schema_count, filter: "stale_schema" as const },
    { label: "Bài từ thư viện", value: stats.library_sourced_count, filter: "library" as const },
    { label: "Cặp nghi trùng trong thư viện", value: stats.library_duplicate_suspects_count ?? 0, filter: "duplicates" as const },
    { label: "Cặp paper cũ nghi trùng", value: Math.max(0, stats.duplicate_suspects_count - (stats.library_duplicate_suspects_count ?? 0)), filter: "legacy_duplicates" as const },
  ];
  return (
    <section className="space-y-8">
      <div>
        <h2 className="font-display text-3xl font-bold text-slate-900 mt-1">{stats.project_name}</h2>
        <p className="mt-3 text-slate-700">{stats.research_question || "Chưa có câu hỏi nghiên cứu."}</p>
      </div>
      <nav aria-label="Các giai đoạn review" className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {PROJECT_STAGES.map((stage) => <button key={stage.id} onClick={() => onSelectStep(stage.id, null)} className="border border-slate-200 rounded-md px-4 py-3 text-left hover:border-indigo-500">
          <span className="text-xs text-slate-600">0{stage.id}</span><span className="block mt-1 text-sm font-semibold text-slate-900">{stage.label}</span><span className="block mt-1 text-xs text-slate-600">{stage.description}</span>
        </button>)}
      </nav>
      {stats.total_papers === 0 && <div className="border border-slate-200 bg-white px-5 py-4">
        <h3 className="font-display font-bold text-slate-900">Bắt đầu thu thập tài liệu</h3>
        <p className="mt-1 text-sm text-slate-700">Tìm paper mới hoặc chọn những bài đã có trong thư viện.</p>
        <div className="mt-4 flex flex-wrap gap-3">
          <button type="button" onClick={() => onSelectStep(1, null)} className="editorial-btn-primary px-4 py-2 text-sm font-semibold">Tìm bài</button>
          <button type="button" onClick={() => onSelectStep(5, null)} className="border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-900 hover:border-indigo-600">Chọn từ thư viện</button>
        </div>
      </div>}
      <section aria-labelledby="project-progress">
        <h3 id="project-progress" className="font-display text-lg font-bold text-slate-900">Tiến độ dự án</h3>
        <dl className="mt-3 grid border-y border-slate-200 sm:grid-cols-3">
          {[
            { label: "Đã sàng lọc / Tổng bài", value: stats.screened_count, total: stats.total_papers },
            { label: "Có PDF / Bài đã giữ", value: stats.pdf_count, total: stats.included_count },
            { label: "Đã bóc tách / Bài đã giữ", value: stats.extracted_count, total: stats.included_count },
          ].map((item) => <div key={item.label} className="py-3 sm:pr-5">
            <dt className="text-sm text-slate-700">{item.label}</dt>
            <dd className="mt-1 text-xl font-semibold tabular-nums text-slate-900">{item.value} / {item.total}</dd>
          </div>)}
        </dl>
      </section>
      <section aria-labelledby="pending-work">
      <h3 id="pending-work" className="font-display text-lg font-bold text-slate-900">Việc cần xử lý</h3>
      <p className="mt-1 text-sm text-slate-700">Các mục có thể bao gồm cùng một bài.</p>
      <div className="mt-3 grid grid-cols-2 gap-3 xl:grid-cols-4">
        {metrics.map((item) => (
          <button key={item.label} onClick={() => onSelectStep(item.filter === "library" || item.filter === "duplicates" ? 5 : item.filter === "extracted" || item.filter === "stale_schema" ? 3 : 2, item.filter)} className="text-left bg-white border border-slate-200 p-5 hover:border-indigo-500">
            <span className="block text-sm text-slate-600">{item.label}</span>
            <span className="block mt-2 text-3xl font-display font-bold text-slate-900">{item.value}</span>
          </button>
        ))}
      </div>
      </section>
      <div className="border-t border-slate-200 pt-5 grid gap-5 md:grid-cols-2 text-sm">
        <div><h3 className="font-bold mb-2">Tiêu chí giữ</h3><p className="whitespace-pre-wrap text-slate-700">{stats.inclusion_criteria || "Chưa thiết lập"}</p></div>
        <div><h3 className="font-bold mb-2">Tiêu chí loại</h3><p className="whitespace-pre-wrap text-slate-700">{stats.exclusion_criteria || "Chưa thiết lập"}</p></div>
      </div>
    </section>
  );
}
