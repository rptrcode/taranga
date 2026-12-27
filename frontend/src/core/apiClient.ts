/**
 * Centralized HTTP client for Taranga React/TypeScript frontend.
 */

export class ApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

export interface RequestOptions extends Omit<RequestInit, "body"> {
  json?: unknown;
  body?: BodyInit | null;
}

export async function apiRequest<T = unknown>(url: string, options: RequestOptions = {}): Promise<T> {
  const { json, headers: customHeaders, ...rest } = options;
  const headers = new Headers(customHeaders || {});

  const fetchOptions: RequestInit = {
    credentials: "same-origin",
    ...rest,
    headers,
  };

  if (json !== undefined) {
    if (!headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    fetchOptions.body = JSON.stringify(json);
  }

  const response = await fetch(url, fetchOptions);
  const contentType = response.headers.get("Content-Type") || "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? await response.json().catch(() => null) : await response.text();

  if (!response.ok) {
    const detail =
      (payload && typeof payload === "object" && "detail" in payload && (payload as Record<string, unknown>).detail) ||
      response.statusText ||
      `Request failed (${response.status})`;
    throw new ApiError(response.status, String(detail), payload);
  }

  return payload as T;
}

export const apiClient = {
  get: <T = unknown>(url: string, options: RequestOptions = {}) => apiRequest<T>(url, { ...options, method: "GET" }),
  post: <T = unknown>(url: string, json?: unknown, options: RequestOptions = {}) =>
    apiRequest<T>(url, { ...options, method: "POST", json }),
  put: <T = unknown>(url: string, json?: unknown, options: RequestOptions = {}) =>
    apiRequest<T>(url, { ...options, method: "PUT", json }),
  patch: <T = unknown>(url: string, json?: unknown, options: RequestOptions = {}) =>
    apiRequest<T>(url, { ...options, method: "PATCH", json }),
  delete: <T = unknown>(url: string, options: RequestOptions = {}) =>
    apiRequest<T>(url, { ...options, method: "DELETE" }),
};
