/**
 * Network calls for topic tags, auto-tag rules, and exclusions.
 */

import { apiClient } from "../../core/apiClient.js";

export const tagsApi = {
  listTags() {
    return apiClient.get("/api/tags");
  },

  listTaggedPrograms(tag = "") {
    const query = tag ? `?${new URLSearchParams({ tag }).toString()}` : "";
    return apiClient.get(`/api/tags/programs${query}`);
  },

  addTags(payload) {
    return apiClient.post("/api/tags", payload);
  },

  deleteTag({ station_id, schedule_date, slot_time, tag }) {
    const query = new URLSearchParams({ station_id, schedule_date, slot_time, tag });
    return apiClient.delete(`/api/tags?${query.toString()}`);
  },

  renameTag(old_tag, new_tag) {
    return apiClient.post("/api/tags/rename", { old_tag, new_tag });
  },

  listRules() {
    return apiClient.get("/api/tag-rules");
  },

  createRule(payload) {
    return apiClient.post("/api/tag-rules", payload);
  },

  previewRule(payload) {
    return apiClient.post("/api/tag-rules/preview", payload);
  },

  updateRule(ruleId, payload) {
    return apiClient.put(`/api/tag-rules/${ruleId}`, payload);
  },

  deleteRule(ruleId) {
    return apiClient.delete(`/api/tag-rules/${ruleId}`);
  },

  listSuggestions() {
    return apiClient.get("/api/tag-rules/suggestions");
  },

  listExclusions() {
    return apiClient.get("/api/tag-exclusions");
  },

  deleteExclusion(exclusionId) {
    return apiClient.delete(`/api/tag-exclusions/${exclusionId}`);
  },

  cleanupExclusions() {
    return apiClient.post("/api/tag-exclusions/cleanup", {});
  },
};
