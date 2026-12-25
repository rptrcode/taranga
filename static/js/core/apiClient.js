/**
 * Centralized HTTP client for Taranga ES modules.
 * All feature <feature>Api.js modules must route fetch() calls through this client.
 */

export class ApiError extends Error {
  /**
   * @param {number} status
   * @param {string} message
   * @param {unknown} payload
   */
  constructor(status, message, payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

/**
 * @param {string} url
 * @param {RequestInit & { json?: unknown }} [options]
 * @returns {Promise<any>}
 */
export async function request(url, options = {}) {
  const { json, headers: customHeaders, ...rest } = options;
  const headers = new Headers(customHeaders || {});

  const fetchOptions = {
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
      (payload && typeof payload === "object" && "detail" in payload && payload.detail) ||
      response.statusText ||
      `Request failed (${response.status})`;
    throw new ApiError(response.status, String(detail), payload);
  }

  return payload;
}

export const apiClient = {
  get: (url, options = {}) => request(url, { ...options, method: "GET" }),
  post: (url, json, options = {}) => request(url, { ...options, method: "POST", json }),
  put: (url, json, options = {}) => request(url, { ...options, method: "PUT", json }),
  patch: (url, json, options = {}) => request(url, { ...options, method: "PATCH", json }),
  delete: (url, options = {}) => request(url, { ...options, method: "DELETE" }),
};
