"use client";

import React, { useState } from "react";
import type { components } from "@/lib/api/schema";
import type { DashboardFilter } from "./DashboardOverview";
import { Step1SearchScreen } from "./Step1SearchScreen";
import { Step2PdfManager } from "./Step2PdfManager";

export function ScreeningScreen({
  project,
  filter,
  onChanged,
  onDuplicates,
  onExtraction,
  onOpenPaper,
  onNotify,
}: {
  project: components["schemas"]["ProjectDetail"];
  filter: DashboardFilter | null;
  onChanged: () => Promise<void>;
  onDuplicates: () => void;
  onExtraction: () => void;
  onOpenPaper: (paperId: number) => void;
  onNotify: (
    message: string,
    type?: "success" | "info" | "warning" | "error",
  ) => void;
}) {
  const [tab, setTab] = useState<"decisions" | "pdf">(
    filter === "missing_pdf" ? "pdf" : "decisions",
  );
  return (
    <section className="space-y-5">
      <p className="text-sm text-slate-600">
        Đánh giá mức phù hợp, ghi lý do loại và chuẩn bị PDF cho các bài đã giữ.
      </p>
      <div
        role="group"
        aria-label="Công việc sàng lọc"
        className="flex gap-5 border-b border-slate-200"
      >
        {(
          [
            { id: "decisions", label: "Sàng lọc paper" },
            { id: "pdf", label: "Quản lý PDF" },
          ] as const
        ).map((item) => (
          <button
            key={item.id}
            onClick={() => setTab(item.id)}
            aria-pressed={tab === item.id}
            className={`py-3 border-b-2 text-sm ${tab === item.id ? "border-brand-600 text-brand-700" : "border-transparent text-slate-600"}`}
          >
            {item.label}
          </button>
        ))}
      </div>
      {tab === "decisions" ? (
        <Step1SearchScreen
          projectId={project.id}
          view="screening"
          initialDashboardFilter={filter}
          researchQuestion={project.research_question}
          inclusionCriteria={project.inclusion_criteria}
          exclusionCriteria={project.exclusion_criteria}
          onCountsChanged={onChanged}
          onGoToStep2={() => setTab("pdf")}
          onGoToDuplicates={onDuplicates}
          onOpenPaper={onOpenPaper}
          onNotify={onNotify}
        />
      ) : (
        <Step2PdfManager
          projectId={project.id}
          onCountsChanged={onChanged}
          onGoToStep3={onExtraction}
          onOpenPaper={onOpenPaper}
          onNotify={onNotify}
        />
      )}
    </section>
  );
}
