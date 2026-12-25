/**
 * Network calls for admin authentication, presence heartbeats, and Now Playing.
 */

import { apiClient } from "../../core/apiClient.js";

export const authApi = {
  getSession() {
    return apiClient.get("/api/admin/session");
  },

  login(password) {
    return apiClient.post("/api/admin/session", { password });
  },

  logout() {
    return apiClient.delete("/api/admin/session");
  },

  sendPresence(payload) {
    return apiClient.post("/api/presence", payload);
  },

  getNowPlaying() {
    return apiClient.get("/api/admin/now-playing");
  },

  setListenerName(browserId, displayName) {
    return apiClient.put("/api/admin/listener-name", {
      browser_id: browserId,
      display_name: displayName,
    });
  },
};
