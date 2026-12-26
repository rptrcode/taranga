/**
 * API client for listener-facing transcript full-text search.
 */

import { apiClient } from "../../core/apiClient.js";

export const transcriptSearchApi = {
  search({ q, stationId = "", lang = "all", recordedOnly = false, limit = 30 } = {}) {
    const params = new URLSearchParams();
    params.set("q", String(q || "").trim());
    if (stationId) params.set("station_id", stationId);
    if (lang && lang !== "all") params.set("lang", lang);
    if (recordedOnly) params.set("recorded_only", "true");
    if (limit) params.set("limit", String(limit));
    return apiClient.get(`/api/schedules/transcript-search?${params.toString()}`);
  },
};
