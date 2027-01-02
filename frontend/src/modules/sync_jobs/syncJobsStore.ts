import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type {
  ColabUsageResponse,
  AdminSessionStatus,
  OciStatusResponse,
  PublicCaptureSummary,
  SyncJob,
  SyncSchedule,
  SystemStatusResponse,
} from "../../core/types";

type JobEnvelope = { ok?: boolean; job?: SyncJob } | SyncJob;
type ScheduleEnvelope = { ok?: boolean; schedule?: SyncSchedule } | SyncSchedule;

function unwrapJob(resp: JobEnvelope | null | undefined): SyncJob | null {
  if (!resp || typeof resp !== "object") return null;
  if ("job" in resp && resp.job && typeof resp.job === "object") {
    return resp.job;
  }
  if ("id" in resp && typeof resp.id === "number") {
    return resp as SyncJob;
  }
  return null;
}

export const syncJobsApi = {
  getSystemStatus: () => apiClient.get<SystemStatusResponse>("/api/system/status"),
  getColabUsage: (refresh = false) =>
    apiClient.get<ColabUsageResponse>(refresh ? "/api/colab/usage?refresh=true" : "/api/colab/usage"),
  getOciStatus: (refresh = false) =>
    apiClient.get<OciStatusResponse>(refresh ? "/api/sync/oci-status?refresh=true" : "/api/sync/oci-status"),
  getPublicCaptureStatus: () => apiClient.get<PublicCaptureSummary>("/api/capture/status"),
  getAdminSession: () => apiClient.get<AdminSessionStatus>("/api/admin/session"),
  restartService: (opts?: { force?: boolean; whenIdle?: boolean }) => {
    const qs = new URLSearchParams();
    if (opts?.force) qs.set("force", "true");
    if (opts?.whenIdle) qs.set("when_idle", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiClient.post<{
      ok?: boolean;
      restarting?: boolean;
      armed?: boolean;
      waiting_for_job_id?: number;
      error?: string;
    }>(`/api/system/restart${suffix}`);
  },
  cancelArmedRestart: () => apiClient.delete<{ ok?: boolean; armed?: boolean }>("/api/system/restart"),
  listJobs: (limit = 25) => apiClient.get<{ jobs?: SyncJob[]; active_job_id?: number | null } | SyncJob[]>(`/api/jobs?limit=${limit}`),
  getJob: (jobId: number, includeLog = true) =>
    apiClient.get<JobEnvelope>(`/api/jobs/${jobId}${includeLog ? "?include_log=true" : ""}`),
  startSyncJob: (payload: Record<string, unknown>) => apiClient.post<JobEnvelope>("/api/jobs/sync", payload),
  cancelJob: (jobId: number) => apiClient.post<JobEnvelope>(`/api/jobs/${jobId}/cancel`),
  rerunJob: (jobId: number) => apiClient.post<JobEnvelope>(`/api/jobs/${jobId}/rerun`),
  pruneLogs: (dryRun = false) =>
    apiClient.post<{ ok?: boolean; deleted_count?: number; deleted?: string[]; kept_count?: number }>(
      `/api/jobs/logs/prune${dryRun ? "?dry_run=true" : ""}`,
    ),
  listSchedules: () => apiClient.get<{ schedules?: SyncSchedule[] } | SyncSchedule[]>("/api/schedules"),
  createSchedule: (payload: Record<string, unknown>) => apiClient.post<ScheduleEnvelope>("/api/schedules", payload),
  updateSchedule: (id: number, payload: Record<string, unknown>) =>
    apiClient.put<ScheduleEnvelope>(`/api/schedules/${id}`, payload),
  runScheduleNow: (id: number) => apiClient.post<JobEnvelope>(`/api/schedules/${id}/run`),
  deleteSchedule: (id: number) => apiClient.delete(`/api/schedules/${id}`),
  openJobStream: (jobId: number, offset = 0) =>
    new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/stream?offset=${offset}`),
};

const ACTIVE_STATUSES = new Set(["running", "queued"]);
let activeEventSource: EventSource | null = null;
let streamGen = 0;

interface SyncJobsState {
  systemStatus: SystemStatusResponse | null;
  colabUsage: ColabUsageResponse | null;
  ociStatus: OciStatusResponse | null;
  publicCapture: PublicCaptureSummary | null;
  jobs: SyncJob[];
  schedules: SyncSchedule[];
  selectedJobId: number | null;
  selectedJob: SyncJob | null;
  liveLogText: string;
  streaming: boolean;
  loading: boolean;
  refreshingColab: boolean;
  refreshingOci: boolean;
  restartingService: boolean;
  statusText: string;
  errorText: string;
  loadAll: (opts?: { silent?: boolean }) => Promise<void>;
  checkSystemStatus: () => Promise<void>;
  fetchPublicCaptureStatus: () => Promise<void>;
  refreshColab: () => Promise<void>;
  refreshOciStatus: (forceRefresh?: boolean, opts?: { silent?: boolean }) => Promise<void>;
  restartService: (opts?: { force?: boolean; whenIdle?: boolean }) => Promise<"restarted" | "armed" | "failed">;
  cancelArmedRestart: () => Promise<void>;
  startSync: (payload: Record<string, unknown>) => Promise<void>;
  cancelJob: (jobId: number) => Promise<void>;
  rerunJob: (jobId: number) => Promise<void>;
  selectJobAndStream: (jobId: number) => Promise<void>;
  clearSelectedJob: () => void;
  closeStream: () => void;
  pruneLogs: () => Promise<void>;
  createSchedule: (payload: Record<string, unknown>) => Promise<void>;
  toggleSchedule: (schedule: SyncSchedule) => Promise<void>;
  runScheduleNow: (id: number) => Promise<void>;
  deleteSchedule: (id: number) => Promise<void>;
}

export const useSyncJobsStore = create<SyncJobsState>((set, get) => ({
  systemStatus: null,
  colabUsage: null,
  ociStatus: null,
  publicCapture: null,
  jobs: [],
  schedules: [],
  selectedJobId: null,
  selectedJob: null,
  liveLogText: "",
  streaming: false,
  loading: false,
  refreshingColab: false,
  refreshingOci: false,
  restartingService: false,
  statusText: "",
  errorText: "",

  checkSystemStatus: async () => {
    try {
      const sys = await syncJobsApi.getSystemStatus();
      set({ systemStatus: sys });
    } catch {
      // Ignore silent status check failures (e.g., non-admin or transient offline)
    }
  },

  loadAll: async (opts) => {
    if (!opts?.silent) {
      set({ loading: true, errorText: "" });
    }
    // Kick off cached OCI status asynchronously so local health renders immediately.
    void syncJobsApi
      .getOciStatus(false)
      .then((oci) => set({ ociStatus: oci }))
      .catch(() => null);
    try {
      const [sys, colab, jobsResp, schedResp] = await Promise.all([
        syncJobsApi.getSystemStatus().catch(() => null),
        syncJobsApi.getColabUsage(false).catch(() => null),
        syncJobsApi.listJobs(100).catch(() => []),
        syncJobsApi.listSchedules().catch(() => []),
      ]);
      const jobsList = Array.isArray(jobsResp) ? jobsResp : jobsResp?.jobs || [];
      const schedulesList = Array.isArray(schedResp) ? schedResp : schedResp?.schedules || [];
      const currentSelectedId = get().selectedJobId;
      const updatedSelected =
        currentSelectedId !== null ? jobsList.find((j) => j.id === currentSelectedId) || get().selectedJob : null;
      set({
        systemStatus: sys,
        colabUsage: colab,
        jobs: jobsList,
        schedules: schedulesList,
        selectedJob: updatedSelected,
        loading: false,
      });
    } catch (err) {
      set({
        loading: false,
        errorText: err instanceof Error ? err.message : "Failed to load sync jobs",
      });
    }
  },

  fetchPublicCaptureStatus: async () => {
    try {
      const summary = await syncJobsApi.getPublicCaptureStatus();
      set({ publicCapture: summary });
    } catch {
      // Non-critical background status probe
    }
  },

  refreshColab: async () => {
    set({ refreshingColab: true, errorText: "" });
    try {
      const colab = await syncJobsApi.getColabUsage(true);
      set({ colabUsage: colab, refreshingColab: false, statusText: "Colab quota refreshed." });
    } catch (err) {
      set({
        refreshingColab: false,
        errorText: err instanceof Error ? err.message : "Failed to refresh Colab usage",
      });
    }
  },

  refreshOciStatus: async (forceRefresh = true, opts) => {
    const silent = Boolean(opts?.silent);
    if (!silent) set({ refreshingOci: true, errorText: "" });
    try {
      const oci = await syncJobsApi.getOciStatus(forceRefresh);
      const nextPublic = oci.available
        ? {
            available: true,
            shravana_active: Boolean(oci.capture?.shravana_active),
            capturing_count: oci.capture?.capturing_count ?? 0,
            total_stations: oci.capture?.total_stations ?? 0,
            checked_at: oci.checked_at,
          }
        : get().publicCapture;
      set({
        ociStatus: oci,
        publicCapture: nextPublic,
        ...(silent ? {} : {
          refreshingOci: false,
          statusText: oci.available ? "OCI watcher & Shravana capture status refreshed." : oci.error || "OCI status unavailable.",
        }),
      });
    } catch (err) {
      if (!silent) {
        set({
          refreshingOci: false,
          errorText: err instanceof Error ? err.message : "Failed to refresh OCI status",
        });
      }
    }
  },

  restartService: async (opts) => {
    set({ errorText: "" });
    try {
      const res = await syncJobsApi.restartService(opts);
      if (res.armed) {
        set({ statusText: `Auto-restart armed after Job #${res.waiting_for_job_id ?? ""} finishes.` });
        await get().checkSystemStatus();
        return "armed";
      }
      if (!res.restarting) {
        set({ errorText: res.error || "Service restart is not available in this environment." });
        return "failed";
      }
      set({ restartingService: true, statusText: "Restarting Taranga service… waiting for server." });
      // Wait for the 1s delayed shutdown, then poll /api/health until the server is back online.
      await new Promise((r) => setTimeout(r, 2200));
      for (let attempt = 0; attempt < 20; attempt += 1) {
        try {
          const resp = await fetch("/api/health", { cache: "no-store" });
          if (resp.ok) {
            await get().loadAll({ silent: true });
            set({ restartingService: false, statusText: "Service restarted cleanly." });
            return "restarted";
          }
        } catch {
          // Expected while uvicorn restarts
        }
        await new Promise((r) => setTimeout(r, 1500));
      }
      set({ restartingService: false, errorText: "Service restart timed out — try refreshing the page." });
      return "failed";
    } catch (err) {
      set({
        restartingService: false,
        errorText: err instanceof Error ? err.message : "Failed to restart service",
      });
      return "failed";
    }
  },

  cancelArmedRestart: async () => {
    set({ errorText: "" });
    try {
      await syncJobsApi.cancelArmedRestart();
      set({ statusText: "Cancelled auto-restart." });
      await get().checkSystemStatus();
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : "Failed to cancel auto-restart" });
    }
  },

  startSync: async (payload) => {
    set({ errorText: "" });
    try {
      const resp = await syncJobsApi.startSyncJob(payload);
      const job = unwrapJob(resp);
      set({ statusText: job ? `Started sync job #${job.id}` : "Sync job started." });
      await get().loadAll({ silent: true });
      if (job?.id) {
        await get().selectJobAndStream(job.id);
      }
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : "Failed to start sync job" });
    }
  },

  cancelJob: async (jobId) => {
    set({ errorText: "" });
    get().closeStream();
    try {
      await syncJobsApi.cancelJob(jobId);
      set({ statusText: `Cancelled job #${jobId}.` });
      await get().loadAll({ silent: true });
      if (get().selectedJobId === jobId) {
        const detail = unwrapJob(await syncJobsApi.getJob(jobId, true));
        if (detail) {
          set({ selectedJob: detail, liveLogText: detail.log_text || get().liveLogText });
        }
      }
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : `Failed to cancel job #${jobId}` });
    }
  },

  rerunJob: async (jobId) => {
    set({ errorText: "" });
    try {
      const resp = await syncJobsApi.rerunJob(jobId);
      const job = unwrapJob(resp);
      set({ statusText: job ? `Re-launched as job #${job.id}.` : `Re-launched job #${jobId}.` });
      await get().loadAll({ silent: true });
      if (job?.id) {
        await get().selectJobAndStream(job.id);
      }
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : `Failed to rerun job #${jobId}` });
    }
  },

  selectJobAndStream: async (jobId) => {
    get().closeStream();
    const myGen = ++streamGen;
    const existing = get().jobs.find((j) => j.id === jobId) || null;
    set({ selectedJobId: jobId, selectedJob: existing, liveLogText: "Loading log…", streaming: false, errorText: "" });
    try {
      const resp = await syncJobsApi.getJob(jobId, true);
      if (myGen !== streamGen) return;
      const detail = unwrapJob(resp);
      if (!detail) {
        set({ liveLogText: "Unable to load job details." });
        return;
      }
      const initialLog = detail.log_text || "";
      const isActive = ACTIVE_STATUSES.has(detail.status);
      set({ selectedJob: detail, liveLogText: initialLog, streaming: isActive });

      if (!isActive) return;

      const handleStatusPayload = (raw: string) => {
        if (myGen !== streamGen) return;
        try {
          const updated = JSON.parse(raw) as SyncJob;
          set((s) => ({
            selectedJob: updated,
            jobs: s.jobs.map((j) => (j.id === updated.id ? { ...j, ...updated } : j)),
          }));
        } catch {
          // ignore malformed status frame
        }
      };

      let recoveredStreamOnce = false;
      let lastLogOffset = new TextEncoder().encode(initialLog).length;
      const connectStream = (offset: number) => {
        const es = syncJobsApi.openJobStream(jobId, offset);
        activeEventSource = es;

        es.addEventListener("status", (ev) => handleStatusPayload((ev as MessageEvent).data));
        es.addEventListener("log", (ev) => {
          if (myGen !== streamGen) return;
          try {
            const parsed = JSON.parse((ev as MessageEvent).data) as { chunk?: string; offset?: number };
            if (typeof parsed.offset === "number") lastLogOffset = parsed.offset;
            if (parsed.chunk) set((s) => ({ liveLogText: s.liveLogText + parsed.chunk }));
          } catch {
            set((s) => ({ liveLogText: s.liveLogText + (ev as MessageEvent).data }));
          }
        });
        es.addEventListener("done", (ev) => {
          if (myGen !== streamGen) return;
          handleStatusPayload((ev as MessageEvent).data);
          get().closeStream();
          void get().loadAll({ silent: true });
        });
        es.onerror = () => {
          if (myGen !== streamGen) {
            es.close();
            return;
          }
          if (recoveredStreamOnce) {
            es.close();
            if (activeEventSource === es) activeEventSource = null;
            get().closeStream();
            set({ errorText: "Live log stream disconnected. Reopen the job log to reconnect." });
            return;
          }
          recoveredStreamOnce = true;
          es.close();
          if (activeEventSource === es) activeEventSource = null;
          void syncJobsApi.getAdminSession().then((session) => {
            if (myGen !== streamGen) return;
            if (!session.authenticated) throw new Error("Admin sign-in required");
            set({ streaming: true });
            connectStream(lastLogOffset);
          }).catch((err: unknown) => {
            if (myGen !== streamGen) return;
            get().closeStream();
            set({ errorText: err instanceof Error ? err.message : "Admin session could not be restored." });
          });
        };
      };

      connectStream(lastLogOffset);
    } catch (err) {
      if (myGen !== streamGen) return;
      set({
        liveLogText: err instanceof Error ? err.message : "Unable to load log",
        streaming: false,
      });
    }
  },

  clearSelectedJob: () => {
    get().closeStream();
    set({ selectedJobId: null, selectedJob: null, liveLogText: "" });
  },

  closeStream: () => {
    streamGen += 1;
    if (activeEventSource) {
      activeEventSource.close();
      activeEventSource = null;
    }
    if (get().streaming) {
      set({ streaming: false });
    }
  },

  pruneLogs: async () => {
    set({ errorText: "" });
    try {
      const res = await syncJobsApi.pruneLogs(false);
      const deleted = res.deleted_count ?? res.deleted?.length ?? 0;
      set({
        statusText: deleted > 0 ? `Pruned ${deleted} old log file(s).` : "Logs are already clean (0 files pruned).",
      });
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : "Failed to prune logs" });
    }
  },

  createSchedule: async (payload) => {
    set({ errorText: "" });
    try {
      await syncJobsApi.createSchedule(payload);
      set({ statusText: "Recurring schedule created." });
      await get().loadAll({ silent: true });
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : "Failed to create schedule" });
      throw err;
    }
  },

  toggleSchedule: async (schedule) => {
    set({ errorText: "" });
    try {
      await syncJobsApi.updateSchedule(schedule.id, { enabled: !schedule.enabled });
      set({
        statusText: `${schedule.name || `Schedule #${schedule.id}`} ${schedule.enabled ? "paused" : "enabled"}.`,
      });
      await get().loadAll({ silent: true });
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : "Failed to update schedule" });
    }
  },

  runScheduleNow: async (id) => {
    set({ errorText: "" });
    try {
      const resp = await syncJobsApi.runScheduleNow(id);
      const job = unwrapJob(resp);
      set({ statusText: job ? `Triggered schedule as job #${job.id}.` : "Schedule triggered." });
      await get().loadAll({ silent: true });
      if (job?.id) {
        await get().selectJobAndStream(job.id);
      }
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : "Failed to run schedule" });
    }
  },

  deleteSchedule: async (id) => {
    set({ errorText: "" });
    try {
      await syncJobsApi.deleteSchedule(id);
      set({ statusText: `Deleted schedule #${id}.` });
      await get().loadAll({ silent: true });
    } catch (err) {
      set({ errorText: err instanceof Error ? err.message : "Failed to delete schedule" });
    }
  },
}));
