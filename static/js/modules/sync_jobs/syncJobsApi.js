/**
 * Network layer for sync_jobs: routes all REST calls through apiClient.js and opens SSE streams.
 */

import { apiClient } from "../../core/apiClient.js";

export const syncJobsApi = {
  getSystemStatus() {
    return apiClient.get("/api/system/status");
  },

  getColabUsage({ refresh = false } = {}) {
    const qs = refresh ? "?refresh=true" : "";
    return apiClient.get(`/api/colab/usage${qs}`);
  },

  listJobs({ limit = 25 } = {}) {
    return apiClient.get(`/api/jobs?limit=${encodeURIComponent(limit)}`);
  },

  getJob(jobId, { includeLog = false } = {}) {
    const qs = includeLog ? "?include_log=true" : "";
    return apiClient.get(`/api/jobs/${encodeURIComponent(jobId)}${qs}`);
  },

  startSyncJob(payload) {
    return apiClient.post("/api/jobs/sync", payload);
  },

  cancelJob(jobId) {
    return apiClient.post(`/api/jobs/${encodeURIComponent(jobId)}/cancel`);
  },

  rerunJob(jobId) {
    return apiClient.post(`/api/jobs/${encodeURIComponent(jobId)}/rerun`);
  },

  listConsoleLogs({ limit = 10 } = {}) {
    return apiClient.get(`/api/jobs/console/latest?limit=${encodeURIComponent(limit)}`);
  },

  pruneLogs({ dryRun = false } = {}) {
    const qs = dryRun ? "?dry_run=true" : "";
    return apiClient.post(`/api/jobs/logs/prune${qs}`);
  },

  listSchedules() {
    return apiClient.get("/api/schedules");
  },

  createSchedule(payload) {
    return apiClient.post("/api/schedules", payload);
  },

  updateSchedule(scheduleId, payload) {
    return apiClient.put(`/api/schedules/${encodeURIComponent(scheduleId)}`, payload);
  },

  deleteSchedule(scheduleId) {
    return apiClient.delete(`/api/schedules/${encodeURIComponent(scheduleId)}`);
  },

  runScheduleNow(scheduleId) {
    return apiClient.post(`/api/schedules/${encodeURIComponent(scheduleId)}/run`);
  },

  openJobStream(jobId, { offset = 0 } = {}) {
    return new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/stream?offset=${encodeURIComponent(offset)}`);
  },

  openConsoleLogStream(logName, { offset = 0 } = {}) {
    return new EventSource(
      `/api/jobs/console/${encodeURIComponent(logName)}/stream?offset=${encodeURIComponent(offset)}`,
    );
  },
};
