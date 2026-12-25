/**
 * HTTP API calls for the Multi-Station "What's On Now" Live Overview Grid.
 */

import { apiClient } from "../../core/apiClient.js";

export const onNowApi = {
  /**
   * Fetch currently airing and next upcoming programs across all stations (IST).
   * @param {{ date?: string, time?: string }} [params]
   */
  getOnNow({ date = "", time = "" } = {}) {
    const query = new URLSearchParams();
    if (date) query.set("date", date);
    if (time) query.set("time", time);
    const qs = query.toString();
    return apiClient.getJson(qs ? `/api/schedules/on-now?${qs}` : "/api/schedules/on-now");
  },
};
