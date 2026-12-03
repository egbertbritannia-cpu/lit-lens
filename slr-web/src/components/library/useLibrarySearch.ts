"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiClient, unwrapOrThrow } from "@/lib/api/client";
import type { DuplicatePair, LibraryRecord } from "./types";

interface SearchFilters {
  projectId: number | null;
  query: string;
  page: number;
  yearFrom: string;
  yearTo: string;
  pdfFilter: string;
  projectOnly: boolean;
  librarySource: boolean;
}

export function useLibrarySearch(
  {
    projectId,
    query,
    page,
    yearFrom,
    yearTo,
    pdfFilter,
    projectOnly,
    librarySource,
  }: SearchFilters,
  onError: (message: string) => void,
) {
  const [items, setItems] = useState<LibraryRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [pairs, setPairs] = useState<DuplicatePair[]>([]);
  const requestVersion = useRef(0);

  const reload = useCallback(async () => {
    const version = ++requestVersion.current;
    try {
      const [records, duplicates] = await Promise.all([
        apiClient.GET("/api/v1/library/search", {
          params: {
            query: {
              q: query || undefined,
              page,
              year_from: yearFrom ? Number(yearFrom) : undefined,
              year_to: yearTo ? Number(yearTo) : undefined,
              has_pdf: pdfFilter === "" ? undefined : pdfFilter === "yes",
              project_id: projectOnly ? (projectId ?? undefined) : undefined,
              source_origin: librarySource ? "library" : undefined,
            },
          },
        }),
        apiClient.GET("/api/v1/library/duplicates/pending", {
          params: { query: { project_id: projectId ?? undefined } },
        }),
      ]);
      const result = unwrapOrThrow(records);
      const pending = unwrapOrThrow(duplicates);
      // An older search must never replace the results of a newer filter.
      if (version !== requestVersion.current) return;
      setItems(result.items);
      setTotal(result.total);
      setPairs(pending.pairs);
    } catch (error) {
      if (version === requestVersion.current) {
        onError(
          error instanceof Error ? error.message : "Không thể tải thư viện.",
        );
      }
    }
  }, [
    projectId,
    query,
    page,
    yearFrom,
    yearTo,
    pdfFilter,
    projectOnly,
    librarySource,
    onError,
  ]);

  useEffect(() => {
    void reload();
    return () => {
      requestVersion.current += 1;
    };
  }, [reload]);

  return { items, total, pairs, reload };
}
