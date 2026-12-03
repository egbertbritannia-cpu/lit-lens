"use client";

import React, { useState } from "react";
import type { components } from "@/lib/api/schema";

type Project = components["schemas"]["ProjectSummary"];

export function ProjectPicker({ projects, onOpen, onManage }: {
  projects: Project[];
  onOpen: (id: number) => Promise<void>;
  onManage: () => void;
}) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"activity" | "name">("activity");
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const visible = projects.filter((project) => project.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
    .slice().sort((a, b) => sort === "name" ? a.name.localeCompare(b.name, "vi") : Date.parse(b.last_activity_at) - Date.parse(a.last_activity_at));

  async function openProject(id: number) {
    setBusyId(id);
    setError(null);
    try { await onOpen(id); }
    catch (err) { setError(err instanceof Error ? err.message : "Không thể mở dự án."); }
    finally { setBusyId(null); }
  }

  return <section className="space-y-5">
    <div className="flex flex-wrap justify-between items-end gap-4">
      <div><h2 className="font-display text-2xl font-bold">Dự án nghiên cứu</h2><p className="text-sm text-slate-600 mt-1">Chọn dự án để tiếp tục review.</p></div>
      <button onClick={onManage} className="editorial-btn-primary px-4 py-2 text-sm">Tạo dự án</button>
    </div>
    <div className="flex flex-wrap gap-2">
      <input aria-label="Tìm dự án" placeholder="Tìm theo tên dự án" value={query} onChange={(event) => setQuery(event.target.value)} className="border border-slate-300 bg-white p-2 flex-1 min-w-48" />
      <select aria-label="Sắp xếp dự án" value={sort} onChange={(event) => setSort(event.target.value as "activity" | "name")} className="border border-slate-300 bg-white p-2"><option value="activity">Hoạt động gần nhất</option><option value="name">Tên A–Z</option></select>
    </div>
    {error && <p role="alert">{error}</p>}
    {visible.length === 0 && <p className="text-slate-600">Không tìm thấy dự án phù hợp.</p>}
    <div className="grid gap-3 md:grid-cols-2">
      {visible.map((project) => <button key={project.id} disabled={busyId !== null} onClick={() => void openProject(project.id)} className="text-left bg-white border border-slate-200 hover:border-indigo-500 disabled:opacity-50 p-5 space-y-3">
        <h3 className="font-display font-bold text-lg">{project.name}</h3>
        <p className="text-sm text-slate-600">{project.research_question || "Chưa có câu hỏi nghiên cứu."}</p>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm"><span>{project.paper_count} bài</span><span>{project.pending_screening_count} chờ sàng lọc</span><span>{project.pdf_count} PDF</span></div>
        <p className="text-xs text-slate-500">Hoạt động gần nhất {new Date(project.last_activity_at).toLocaleString("vi-VN")}</p>
      </button>)}
    </div>
  </section>;
}
