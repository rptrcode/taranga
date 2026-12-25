/**
 * Network calls for reading, updating, and resetting shared UI settings.
 */

import { apiClient } from "../../core/apiClient.js";

export const settingsApi = {
  getSettings() {
    return apiClient.get("/api/settings");
  },

  updateSettings(settings) {
    return apiClient.put("/api/settings", { settings });
  },

  resetSettings() {
    return apiClient.post("/api/settings/reset", {});
  },
};
