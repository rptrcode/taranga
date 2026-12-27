import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { SyncJob, SyncSchedule } from "../../core/types";

export const syncJobsApi = {
  getSystemStatus: () => apiClient.get<Record<string, unknown>>("/api/system/status"),
  getColabUsage: (refresh = false) =>
    apiClient.get<Record<string, unknown>>(refresh ? "/api/colab/usage?refresh=true" : "/api/colab/usage"),
  listJobs: (limit = 25) => apiClient.get<{ jobs?: SyncJob[] } | SyncJob[]>(`/api/jobs?limit=${limit}`),
  getJob: (jobId: number, includeLog = true) =>
    apiClient.get<SyncJob>(`/api/jobs/${jobId}${includeLog ? "?include_log=true" : ""}`),
  startSyncJob: (payload: Record<string, unknown>) => apiClient.post<SyncJob>("/api/jobs/sync", payload),
  cancelJob: (jobId: number) => apiClient.post(`/api/jobs/${jobId}/cancel`),
  rerunJob: (jobId: number) => apiClient.post<SyncJob>(`/api/jobs/${jobId}/rerun`),
  pruneLogs: (dryRun = false) => apiClient.post<Record<string, unknown>>(`/api/jobs/logs/prune${dryRun ? "?dry_run=true" : ""}`),
  listSchedules: () => apiClient.get<{ schedules?: SyncSchedule[] } | SyncSchedule[]>("/api/schedules"),
  runScheduleNow: (id: number) => apiClient.post(`/api/schedules/${id}/run`),
  deleteSchedule: (id: number) => apiClient.delete(`/api/schedules/${id}`),
  openJobStream: (jobId: number, offset = 0) =>
    new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/stream?offset=${offset}`),
};

let activeEventSource: EventSource | null = null;

interface SyncJobsState {
  systemStatus: Record<string, unknown> | null;
  colabUsage: Record<string, unknown> | null;
  jobs: SyncJob[];
  schedules: SyncSchedule[];
  selectedJobId: number | null;
  liveLogText: string;
  loading: boolean;
  statusText: string;
  loadAll: () => Promise<void>;
  refreshColab: () => Promise<void>;
  startSync: (payload: Record<string, unknown>) => Promise<void>;
  cancelJob: (jobId: number) => Promise<void>;
  rerunJob: (jobId: number) => Promise<void>;
  selectJobAndStream: (jobId: number) => Promise<void>;
  closeStream: () => void;
  pruneLogs: () => Promise<void>;
}

export const useSyncJobsStore = create<SyncJobsState>((set, get) => ({
  systemStatus: null,
  colabUsage: null,
  jobs: [],
  schedules: [],
  selectedJobId: null,
  liveLogText: "",
  loading: false,
  statusText: "",

  loadAll: async () => {
    set({ loading: true, statusText: "" });
    try {
      const [sys, colab, jobsResp, schedResp] = await Promise.all([
        syncJobsApi.getSystemStatus().catch(() => null),
        syncJobsApi.getColabUsage(false).catch(() => null),
        syncJobsApi.listJobs(25).catch(() => []),
        syncJobsApi.listSchedules().catch(() => []),
      ]);
      set({
        systemStatus: sys,
        colabUsage: colab,
        jobs: Array.isArray(jobsResp) ? jobsResp : jobsResp?.jobs || [],
        schedules: Array.isArray(schedResp) ? schedResp : schedResp?.schedules || [],
        loading: false,
      });
    } catch (err) {
      set({ loading: false, statusText: err instanceof Error ? err.message : "Failed to load sync jobs" });
    }
  },

  refreshColab: async () => {
    try {
      const colab = await syncJobsApi.getColabUsage(true);
      set({ colabUsage: colab, statusText: "Colab quota refreshed." });
    } catch (err) {
      set({ statusText: err instanceof Error ? err.message : "Failed to refresh Colab usage" });
    }
  },

  startSync: async (payload) => {
    const job = await syncJobsApi.startSyncJob(payload);
    set({ statusText: `Started sync job #${job.id}` });
    await get().loadAll();
    if (job.id) await get().selectJobAndStream(job.id);
  },

  cancelJob: async (jobId) => {
    await syncJobsApi.cancelJob(jobId);
    await get().loadAll();
  },

  rerunJob: async (jobId) => {
    const job = await syncJobsApi.rerunJob(jobId);
    await get().loadAll();
    if (job.id) await get().selectJobAndStream(job.id);
  },

  selectJobAndStream: async (jobId) => {
    get().closeStream();
    set({ selectedJobId: jobId, liveLogText: "Loading log…" });
    try {
      const detail = await syncJobsApi.getJob(jobId, true);
      const initialLog = detail.log_text || "";
      set({ liveLogText: initialLog });
      if (detail.status === "running" || detail.status === "queued") {
        activeEventSource = syncJobsApi.openJobStream(jobId, initialLog.length);
        activeEventSource.onmessage = (ev) => {
          try {
            const parsed = JSON.parse(ev.data) as { chunk?: string; status?: string };
            if (parsed.chunk) {
              set((s) => ({ liveLogText: s.liveLogText + parsed.chunk }));
            }
            if (parsed.status && parsed.status !== "running" && parsed.status !== "queued") {
              get().closeStream();
              void get().loadAll();
            }
          } catch {
            set((s) => ({ liveLogText: s.liveLogText + ev.data }));
          }
        };
        activeEventSource.onerror = () => {
          get().closeStream();
        };
      }
    } catch (err) {
      set({ liveLogText: err instanceof Error ? err.message : "Unable to load log" });
    }
  },

  closeStream: () => {
    if (activeEventSource) {
      activeEventSource.close();
      activeEventSource = null;
    }
  },

  pruneLogs: async () => {
    const res = await syncJobsApi.pruneLogs(false);
    set({ statusText: `Log prune complete: ${JSON.stringify(res)}` });
  },
}));
