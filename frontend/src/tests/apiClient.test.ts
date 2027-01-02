import { afterEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "../core/apiClient";

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("apiClient remembered admin session recovery", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("resumes a remembered session and retries a protected request once", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ detail: "Admin sign-in required" }, 401))
      .mockResolvedValueOnce(jsonResponse({ authenticated: true }))
      .mockResolvedValueOnce(jsonResponse({ available: true }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiClient.get("/api/sync/oci-status?refresh=true")).resolves.toEqual({ available: true });

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toBe("/api/admin/session");
    expect(fetchMock.mock.calls[1][1]).toMatchObject({ credentials: "same-origin", cache: "no-store" });
    expect(fetchMock.mock.calls[2][0]).toBe("/api/sync/oci-status?refresh=true");
  });

  it("keeps the original auth error when no remembered session can be resumed", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ detail: "Admin sign-in required" }, 401))
      .mockResolvedValueOnce(jsonResponse({ configured: true, authenticated: false }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiClient.get("/api/colab/usage?refresh=true")).rejects.toMatchObject({
      status: 401,
      message: "Admin sign-in required",
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("shares one remembered-session recovery between concurrent expired requests", async () => {
    const requestCounts = new Map<string, number>();
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/admin/session") {
        await Promise.resolve();
        return jsonResponse({ authenticated: true });
      }
      const count = (requestCounts.get(url) || 0) + 1;
      requestCounts.set(url, count);
      return count === 1 ? jsonResponse({ detail: "Admin sign-in required" }, 401) : jsonResponse({ ok: true });
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(Promise.all([
      apiClient.get("/api/jobs?limit=1"),
      apiClient.get("/api/colab/usage?refresh=true"),
    ])).resolves.toEqual([{ ok: true }, { ok: true }]);

    expect(fetchMock.mock.calls.filter(([input]) => String(input) === "/api/admin/session")).toHaveLength(1);
  });
});
