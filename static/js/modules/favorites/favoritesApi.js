/**
 * Network calls for shared/legacy favorites.
 */

import { apiClient } from "../../core/apiClient.js";

export const favoritesApi = {
  listFavorites() {
    return apiClient.get("/api/favorites");
  },

  addFavorite(payload) {
    return apiClient.post("/api/favorites", payload);
  },

  toggleFavorite(payload) {
    return apiClient.post("/api/favorites/toggle", payload);
  },

  deleteFavorite({ station_id, schedule_date, slot_time }) {
    const query = new URLSearchParams({ station_id, schedule_date, slot_time });
    return apiClient.delete(`/api/favorites?${query.toString()}`);
  },

  resolveSlot({ stationId, date, time }) {
    const query = new URLSearchParams({ station_id: stationId, date, time });
    return apiClient.get(`/api/schedules/resolve-slot?${query.toString()}`);
  },
};
