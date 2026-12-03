import { getApiBaseUrl } from "./client";
import type { components } from "./schema";

type PdfImportOptions = { targetRecordId: number } | { addToProject: boolean };

/** Both PDF entry points use the same multipart endpoint and error format. */
export async function importLibraryPdf(
  projectId: number,
  file: File,
  options: PdfImportOptions,
) {
  const query = new URLSearchParams(
    "targetRecordId" in options
      ? { target_record_id: String(options.targetRecordId) }
      : { add_to_project: String(options.addToProject) },
  );
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(
    `${getApiBaseUrl()}/api/v1/projects/${projectId}/imports/pdf?${query}`,
    {
      method: "POST",
      body: form,
    },
  );
  const data = await response.json();
  if (!response.ok) {
    throw new Error(
      data.message ||
        ("targetRecordId" in options
          ? "Không thể gắn PDF."
          : "Không thể nhập PDF."),
    );
  }
  return data as components["schemas"]["LibraryRecordDetail"];
}
