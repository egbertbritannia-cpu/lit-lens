import type { components } from "@/lib/api/schema";

export type LibraryRecord = components["schemas"]["LibraryRecordSummary"];
export type LibraryRecordDetail = components["schemas"]["LibraryRecordDetail"];
export type DuplicatePair = components["schemas"]["PendingDuplicatePair"];
export type ImportBatch = components["schemas"]["ImportBatchResponse"];
export type ImportRow = components["schemas"]["ImportRowResult"];
export type RowCorrection = { title?: string; doi?: string };
export type RowCorrections = Record<number, Record<number, RowCorrection>>;
