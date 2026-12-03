"use client";

import React from "react";
import { AlertTriangle, Inbox, Loader2, RefreshCw } from "lucide-react";

interface StateBoxProps {
  loading?: boolean;
  error?: string | null;
  empty?: boolean;
  loadingText?: string;
  emptyTitle?: string;
  emptyDescription?: string;
  onRetry?: () => void;
  children?: React.ReactNode;
}

export function StateBox({
  loading = false,
  error = null,
  empty = false,
  loadingText = "Đang tải dữ liệu...",
  emptyTitle = "Chưa có dữ liệu",
  emptyDescription = "Hãy thực hiện bước tương ứng để tạo dữ liệu thật trong SQLite.",
  onRetry,
  children,
}: StateBoxProps) {
  if (loading) {
    return (
      <div
        role="status"
        className="editorial-card p-8 flex flex-col items-center justify-center text-center gap-2 text-slate-600"
      >
        <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
        <p className="text-sm font-medium">{loadingText}</p>
      </div>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        className="editorial-card border-rose-300 bg-rose-50/70 p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
      >
        <div className="flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-slate-800 shrink-0 mt-0.5" />
          <div>
            <h3 className="font-display font-bold text-sm text-slate-800">
              Đã xảy ra lỗi
            </h3>
            <p className="text-xs text-slate-800 mt-1">{error}</p>
          </div>
        </div>
        {onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[4px] bg-white border border-rose-300 text-slate-800 text-xs font-semibold hover:bg-rose-100 shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Thử lại
          </button>
        ) : null}
      </div>
    );
  }

  if (empty) {
    return (
      <div className="editorial-card p-10 flex flex-col items-center justify-center text-center">
        <div className="w-11 h-11 rounded-[6px] bg-slate-100 text-slate-500 flex items-center justify-center mb-3">
          <Inbox className="w-5 h-5" />
        </div>
        <h3 className="font-display font-bold text-slate-900 text-base">
          {emptyTitle}
        </h3>
        <p className="text-xs text-slate-500 mt-1 max-w-md">{emptyDescription}</p>
      </div>
    );
  }

  return <>{children}</>;
}
