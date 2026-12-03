import { z } from "zod";

const ErrorResponseSchema = z.object({
  code: z.string(),
  message: z.string(),
  details: z.unknown().optional(),
});

export type ApiErrorPayload = z.infer<typeof ErrorResponseSchema>;

export function parseApiError(err: unknown, status?: number): ApiErrorPayload {
  const parsed = ErrorResponseSchema.safeParse(err);
  if (parsed.success) {
    return parsed.data;
  }
  return {
    code: status ? `HTTP_${status}` : "NETWORK_ERROR",
    message:
      err instanceof Error
        ? err.message
        : "Không thể kết nối tới máy chủ LitLens API.",
    details: err ?? null,
  };
}
