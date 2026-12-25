/**
 * Network calls for station manifests, schedule JSONs, program catalogs, and admin transcripts.
 */

import { apiClient } from "../../core/apiClient.js";

export const schedulesApi = {
  getStationsManifest() {
    return apiClient.get("/data/stations.json");
  },

  getStationSchedule(stationId) {
    return apiClient.get(`/data/${encodeURIComponent(stationId)}.json`);
  },

  getProgramCatalog() {
    return apiClient.get("/api/program-catalog");
  },

  listTranscripts(stationId = null) {
    const query = stationId ? `?station_id=${encodeURIComponent(stationId)}` : "";
    return apiClient.get(`/api/schedule-transcripts${query}`);
  },

  getTranscript(stationId, source, { signal } = {}) {
    const query = new URLSearchParams({ station_id: stationId, source });
    return apiClient.get(`/api/schedule-transcript?${query.toString()}`, { signal });
  },

  searchSchedules(q, { stationId = null, recordedOnly = true, limit = 50, signal } = {}) {
    const query = new URLSearchParams({
      q: String(q || "").trim(),
      recorded_only: recordedOnly ? "true" : "false",
      limit: String(limit),
    });
    if (stationId) query.set("station_id", stationId);
    return apiClient.get(`/api/schedules/search?${query.toString()}`, { signal });
  },
};
