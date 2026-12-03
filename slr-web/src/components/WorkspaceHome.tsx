"use client";

import React, { useState } from "react";
import Image from "next/image";
import { ArrowRight } from "lucide-react";
import type { components } from "@/lib/api/schema";

type Project = components["schemas"]["ProjectSummary"];

export function WorkspaceHome({
  projects,
  activeProjectId,
  onOpenProject,
  onOpenProjects,
  onOpenLibrary,
  onCreate,
}: {
  projects: Project[];
  activeProjectId: number | null;
  onOpenProject: (id: number) => Promise<void>;
  onOpenProjects: () => void;
  onOpenLibrary: () => void;
  onCreate: () => void;
}) {
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const recent = [...projects]
    .sort(
      (a, b) => Date.parse(b.last_activity_at) - Date.parse(a.last_activity_at),
    )
    .slice(0, 4);
  async function open(id: number) {
    setBusyId(id);
    setError("");
    try {
      await onOpenProject(id);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Không thể mở dự án. Thử lại.",
      );
    } finally {
      setBusyId(null);
    }
  }
  return <div className="home-opening">
    <section className="home-landscape" aria-labelledby="home-title">
      <Image src="/background.png" alt="" fill priority sizes="100vw" className="home-landscape-image" />
      <div className="home-introduction">
        <h1 id="home-title">Không gian nghiên cứu</h1>
        <p className="home-introduction-lead">Khởi đầu bằng một câu hỏi. Kết nối những điều bạn khám phá.</p>
        <p className="home-introduction-description">Tìm tài liệu, sàng lọc và tổng hợp bằng chứng — cùng LitLens.</p>
        <div className="home-actions">
          <button onClick={onCreate} className="home-create">Bắt đầu nghiên cứu <ArrowRight size={17} /></button>
          <button onClick={onOpenLibrary} className="home-library">Khám phá Library</button>
        </div>
      </div>
      <dl className="home-information">
        {[
          { label: "Dự án", value: projects.length },
          { label: "Lượt dùng paper trong dự án", value: projects.reduce((sum,p)=>sum+p.paper_count,0) },
          { label: "Chờ sàng lọc", value: projects.reduce((sum,p)=>sum+(p.pending_screening_count??0),0) },
          { label: "Lượt bóc tách trong dự án", value: projects.reduce((sum,p)=>sum+p.extracted_count,0) },
        ].map(({label,value})=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
    </section>
    <section className="home-workbench" aria-labelledby="recent-projects">
      <div className="flex flex-wrap justify-between items-center gap-4 mb-4"><h2 id="recent-projects" className="text-2xl font-semibold">Tiếp tục nghiên cứu</h2><button onClick={onOpenProjects} className="text-sm text-brand-700 hover:underline">Xem tất cả dự án <ArrowRight size={15} className="inline ml-2" /></button></div>
      {error && <p role="alert" className="mb-4 text-sm">{error}</p>}
      {recent.length ? <div className="divide-y divide-slate-200">{recent.map(project=><button key={project.id} disabled={busyId!==null} onClick={()=>void open(project.id)} className="flex w-full items-center justify-between gap-4 py-4 text-left disabled:opacity-50 group">
        <span className="min-w-0"><span className="block text-sm font-semibold group-hover:text-brand-700 break-words">{project.name}{project.id===activeProjectId && <span className="ml-2 text-xs font-normal text-slate-600">Đang mở</span>}</span><span className="block mt-1 text-xs text-slate-600">{project.paper_count} bài · {project.pending_screening_count??0} chờ sàng lọc · {project.pdf_count} PDF</span></span><ArrowRight size={17} className="shrink-0 text-brand-700" />
      </button>)}</div> : <div className="py-4 text-sm text-slate-600"><p>Chưa có dự án nghiên cứu.</p><button onClick={onCreate} className="mt-3 text-brand-700 underline">Tạo dự án đầu tiên</button></div>}
    </section>
  </div>;
}
