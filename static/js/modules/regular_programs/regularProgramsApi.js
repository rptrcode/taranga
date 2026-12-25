/**
 * Network API client for the read-only regular_programs module.
 */

import { apiClient } from "../../core/apiClient.js";

export const regularProgramsApi = {
  list(stationId = "") {
    const query = stationId ? `?station_id=${encodeURIComponent(stationId)}` : "";
    return apiClient.get(`/api/regular-programs${query}`);
  },
};
