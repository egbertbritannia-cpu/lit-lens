"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiClient, unwrapOrThrow } from "@/lib/api/client";
import type {
  ImportBatch,
  ImportRow,
  RowCorrection,
  RowCorrections,
} from "./types";

const isRunning = (entry: ImportBatch) =>
  entry.status === "queued" || entry.status === "running";

export function useImportHistory({
  projectId,
  enabled,
  onCompleted,
  onError,
}: {
  projectId: number | null;
  enabled: boolean;
  onCompleted: () => Promise<unknown>;
  onError: (message: string) => void;
}) {
  const [history, setHistory] = useState<ImportBatch[]>([]);
  const [rowResults, setRowResults] = useState<Record<number, ImportRow[]>>({});
  const [rowEdits, setRowEdits] = useState<RowCorrections>({});
  const runningImport = useRef(false);
  const onCompletedRef = useRef(onCompleted);
  onCompletedRef.current = onCompleted;

  const reload = useCallback(async () => {
    if (projectId === null) return;
    try {
      const entries = unwrapOrThrow(
        await apiClient.GET("/api/v1/projects/{project_id}/imports", {
          params: { path: { project_id: projectId } },
        }),
      );
      const hasRunning = entries.some(isRunning);
      if (runningImport.current && !hasRunning) {
        setRowResults({});
        await onCompletedRef.current();
      }
      runningImport.current = hasRunning;
      setHistory(entries);
    } catch (error) {
      onError(
        error instanceof Error ? error.message : "Không thể tải lịch sử nhập.",
      );
    }
  }, [projectId, onError]);

  useEffect(() => {
    if (enabled) void reload();
  }, [enabled, reload]);
  const hasRunning = history.some(isRunning);
  useEffect(() => {
    if (!enabled || !hasRunning) return;
    const timer = window.setInterval(() => void reload(), 2000);
    return () => window.clearInterval(timer);
  }, [enabled, hasRunning, reload]);

  async function showRows(id: number) {
    try {
      const rows = unwrapOrThrow(
        await apiClient.GET("/api/v1/imports/{batch_id}/rows", {
          params: { path: { batch_id: id } },
        }),
      );
      setRowResults((previous) => ({ ...previous, [id]: rows }));
      setRowEdits((previous) => {
        const edits = { ...(previous[id] ?? {}) };
        for (const row of rows) {
          if (row.status !== "error" && row.status !== "pending") continue;
          const saved: RowCorrection = {};
          if (typeof row.corrections?.title === "string")
            saved.title = row.corrections.title;
          if (typeof row.corrections?.doi === "string")
            saved.doi = row.corrections.doi;
          // Keep unsaved user edits when loading the server's saved corrections.
          edits[row.row] = { ...saved, ...edits[row.row] };
        }
        return { ...previous, [id]: edits };
      });
    } catch (error) {
      onError(
        error instanceof Error ? error.message : "Không thể tải các dòng nhập.",
      );
    }
  }

  function editRow(
    batchId: number,
    row: number,
    field: keyof RowCorrection,
    value: string,
  ) {
    setRowEdits((previous) => ({
      ...previous,
      [batchId]: {
        ...previous[batchId],
        [row]: { ...previous[batchId]?.[row], [field]: value },
      },
    }));
  }

  function clearRows(id: number) {
    setRowResults((previous) => {
      const next = { ...previous };
      delete next[id];
      return next;
    });
  }

  return {
    history,
    rowResults,
    rowEdits,
    reload,
    showRows,
    editRow,
    clearRows,
    markRunning: () => {
      runningImport.current = true;
    },
  };
}
