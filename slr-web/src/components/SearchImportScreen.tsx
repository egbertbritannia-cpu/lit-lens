"use client";

import React, { useState } from "react";
import { Step1SearchScreen } from "./Step1SearchScreen";
import { LibraryScreen } from "./LibraryScreen";

export function SearchImportScreen({
  projectId,
  onChanged,
  onScreening,
  onOpenPaper,
  onNotify,
}: {
  projectId: number;
  onChanged: () => Promise<void>;
  onScreening: () => void;
  onOpenPaper: (paperId: number) => void;
  onNotify: (
    message: string,
    type?: "success" | "info" | "warning" | "error",
  ) => void;
}) {
  const [tab, setTab] = useState<"search" | "import">("search");
  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-600">
          Thu thập metadata từ nguồn học thuật hoặc nhập tài liệu sẵn có.
        </p>
        <button
          onClick={onScreening}
          className="text-sm text-brand-700 underline"
        >
          Đi đến Screening
        </button>
      </div>
      <div
        className="flex gap-5 border-b border-slate-200"
        role="group"
        aria-label="Nguồn thu thập"
      >
        {(
          [
            { id: "search", label: "Tìm kiếm" },
            { id: "import", label: "Nhập paper" },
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
      {tab === "search" ? (
        <Step1SearchScreen
          key={projectId}
          projectId={projectId}
          view="search"
          onCountsChanged={onChanged}
          onGoToStep2={onScreening}
          onOpenPaper={onOpenPaper}
          onNotify={onNotify}
        />
      ) : (
        <LibraryScreen
          key={projectId}
          projectId={projectId}
          onChanged={onChanged}
          importsOnly
        />
      )}
    </section>
  );
}
