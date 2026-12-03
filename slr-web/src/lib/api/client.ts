import createClient from "openapi-fetch";
import type { paths } from "./schema";
import { parseApiError, type ApiErrorPayload } from "./validators";

export function getApiBaseUrl(): string {
  if (typeof window === "undefined") {
    return (
      process.env.API_INTERNAL_URL ||
      process.env.NEXT_PUBLIC_API_BASE_URL ||
      "http://localhost:8000"
    );
  }
  return process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
}

function createApiClient(baseUrl = getApiBaseUrl()) {
  return createClient<paths>({
    baseUrl,
    fetch: (input: Request) => globalThis.fetch(input),
  });
}

export const apiClient = createApiClient();

class ApiClientError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details: unknown;

  constructor(payload: ApiErrorPayload, status = 500) {
    super(payload.message);
    this.name = "ApiClientError";
    this.code = payload.code;
    this.status = status;
    this.details = payload.details;
  }
}

export function unwrapOrThrow<T>(result: {
  data?: T;
  error?: unknown;
  response: Response;
}): T {
  if (result.error !== undefined || result.data === undefined) {
    const parsed = parseApiError(result.error, result.response.status);
    throw new ApiClientError(parsed, result.response.status);
  }
  return result.data;
}
