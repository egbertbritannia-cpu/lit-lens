"use client";

import React from "react";
import { History, RotateCcw } from "lucide-react";
import type { components } from "@/lib/api/schema";

type RunDetail = components["schemas"]["RunDetail"];

interface RunHistoryPanelProps {
  runs: RunDetail[];
  onRerun?: (run: RunDetail) => void;
  disabled?: boolean;
}

function formatRunTimestamp(iso: string): string {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString("vi-VN");
}

export function RunHistoryPanel({
  runs,
  onRerun,
  disabled = false,
}: RunHistoryPanelProps) {
  if (runs.length === 0) return null;

  const badgeMap: Record<string, string> = {
    done: "bg-emerald-50 text-slate-800 border-emerald-200",
    partial: "bg-amber-50 text-slate-800 border-amber-300",
    failed: "bg-rose-50 text-slate-800 border-rose-200",
    cancelled: "bg-slate-100 text-slate-700 border-slate-300",
    running: "bg-indigo-50 text-indigo-700 border-indigo-200",
    queued: "bg-slate-100 text-slate-600 border-slate-200",
  };

  return (
    <div className="editorial-card overflow-hidden">
      <div className="px-5 py-3 border-b border-slate-200 bg-slate-50 flex items-center gap-2">
        <History className="w-4 h-4 text-slate-600" />
        <h3 className="font-display font-bold text-slate-900 text-sm">
          Lịch sử tìm kiếm ({runs.length})
        </h3>
      </div>
      <div className="divide-y divide-slate-100 max-h-56 overflow-y-auto">
        {runs.map((r) => (
          <div
            key={r.id}
            className="px-5 py-3 flex flex-wrap items-center justify-between gap-3 text-xs"
          >
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <span
                  className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                    badgeMap[r.status] ?? "bg-slate-100 text-slate-700"
                  }`}
                >
                  {r.status}
                </span>
                <span className="font-semibold text-slate-900 truncate">
                  {r.keyword}
                </span>
                <span className="font-mono text-[11px] text-slate-500">
                  [{r.sources.join(", ")}]
                </span>
                <time
                  dateTime={r.created_at}
                  className="font-mono text-[11px] text-slate-400"
                >
                  {formatRunTimestamp(r.created_at)}
                </time>
              </div>
              {r.source_errors ? (
                <div className="text-[11px] text-slate-800 mt-1">
                  {Object.entries(r.source_errors)
                    .map(([src, msg]) => `${src}: ${msg}`)
                    .join(" | ")}
                </div>
              ) : null}
            </div>
            <div className="flex items-center gap-3 shrink-0">
              <div className="font-mono text-[11px] text-slate-600">
                Tìm thấy {r.n_identified_total} · Trùng {r.n_duplicates} · Mới{" "}
                {r.n_new}
              </div>
              {onRerun ? (
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onRerun(r)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[4px] border border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-[11px] font-semibold disabled:opacity-50"
                >
                  <RotateCcw className="w-3 h-3" />
                  Chạy lại
                </button>
              ) : null}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
