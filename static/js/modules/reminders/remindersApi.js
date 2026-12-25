/**
 * API client for Taranga program reminders and Android Calendar .ics sync.
 */

import { apiClient } from "../../core/apiClient.js";

export const remindersApi = {
  list() {
    return apiClient.get("/api/reminders");
  },

  create(payload) {
    return apiClient.post("/api/reminders", payload);
  },

  update(reminderId, payload) {
    return apiClient.put(`/api/reminders/${encodeURIComponent(reminderId)}`, payload);
  },

  remove(reminderId) {
    return apiClient.delete(`/api/reminders/${encodeURIComponent(reminderId)}`);
  },
};
