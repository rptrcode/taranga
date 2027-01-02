import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSyncJobsStore } from "../modules/sync_jobs/syncJobsStore";

type FakeMessage = { data: string };
type FakeListener = (event: FakeMessage) => void;

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  readonly listeners = new Map<string, FakeListener[]>();
  onerror: (() => void) | null = null;
  closed = false;

  constructor(readonly url: string) {
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: EventListenerOrEventListenerObject): void {
    if (typeof listener === "function") {
      const current = this.listeners.get(type) || [];
      current.push(listener as unknown as FakeListener);
      this.listeners.set(type, current);
    }
  }

  emit(type: string, data: unknown): void {
    for (const listener of this.listeners.get(type) || []) listener({ data: JSON.stringify(data) });
  }

  fail(): void {
    this.onerror?.();
  }

  close(): void {
    this.closed = true;
  }
}

function jsonResponse(payload: unknown): Response {
  return new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } });
}

describe("sync job log stream session recovery", () => {
  beforeEach(() => {
    FakeEventSource.instances = [];
    useSyncJobsStore.getState().closeStream();
    useSyncJobsStore.setState({ jobs: [], selectedJob: null, selectedJobId: null, liveLogText: "", errorText: "" });
    vi.stubGlobal("EventSource", FakeEventSource);
  });

  afterEach(() => {
    useSyncJobsStore.getState().closeStream();
    vi.unstubAllGlobals();
  });

  it("restores the remembered session and resumes the stream at the last byte offset", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).startsWith("/api/jobs/77?")) {
        return jsonResponse({ job: { id: 77, status: "running", log_text: "start" } });
      }
      if (String(input) === "/api/admin/session") return jsonResponse({ configured: true, authenticated: true });
      throw new Error(`Unexpected request ${String(input)}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    await useSyncJobsStore.getState().selectJobAndStream(77);
    const initialStream = FakeEventSource.instances[0];
    initialStream.emit("log", { offset: 25, chunk: "more" });
    initialStream.fail();

    await vi.waitFor(() => expect(FakeEventSource.instances).toHaveLength(2));
    expect(initialStream.closed).toBe(true);
    expect(FakeEventSource.instances[1].url).toContain("offset=25");
    expect(fetchMock.mock.calls.some(([input]) => String(input) === "/api/admin/session")).toBe(true);
  });

  it("stops the stream with a sign-in error when remembered recovery fails", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).startsWith("/api/jobs/77?")) {
        return jsonResponse({ job: { id: 77, status: "running", log_text: "start" } });
      }
      return jsonResponse({ configured: true, authenticated: false });
    });
    vi.stubGlobal("fetch", fetchMock);

    await useSyncJobsStore.getState().selectJobAndStream(77);
    const stream = FakeEventSource.instances[0];
    stream.fail();

    await vi.waitFor(() => expect(useSyncJobsStore.getState().errorText).toBe("Admin sign-in required"));
    expect(stream.closed).toBe(true);
    expect(FakeEventSource.instances).toHaveLength(1);
  });
});
