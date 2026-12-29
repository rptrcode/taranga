import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { TagExclusion, TaggedProgram, TagRule, TagSummary } from "../../core/types";

export const tagsApi = {
  listTags: () => apiClient.get<{ tags?: TagSummary[] } | TagSummary[]>("/api/tags"),
  listTaggedPrograms: (tag = "") => {
    const qs = tag ? `?${new URLSearchParams({ tag }).toString()}` : "";
    return apiClient.get<{ programs?: TaggedProgram[]; items?: TaggedProgram[] }>(`/api/tags/programs${qs}`);
  },
  addTags: (payload: Record<string, unknown>) => apiClient.post("/api/tags", payload),
  deleteTag: (params: { station_id: string; schedule_date: string; slot_time: string; tag: string }) => {
    const qs = new URLSearchParams(params).toString();
    return apiClient.delete(`/api/tags?${qs}`);
  },
  listRules: () => apiClient.get<{ rules?: TagRule[] } | TagRule[]>("/api/tag-rules"),
  createRule: (payload: Record<string, unknown>) => apiClient.post("/api/tag-rules", payload),
  previewRule: (payload: Record<string, unknown>) => apiClient.post<{ count?: number; matches?: unknown[] }>("/api/tag-rules/preview", payload),
  deleteRule: (ruleId: number) => apiClient.delete(`/api/tag-rules/${ruleId}`),
  listExclusions: () => apiClient.get<{ exclusions?: TagExclusion[] } | TagExclusion[]>("/api/tag-exclusions"),
  deleteExclusion: (id: number) => apiClient.delete(`/api/tag-exclusions/${id}`),
  cleanupExclusions: () => apiClient.post("/api/tag-exclusions/cleanup", {}),
};

interface TagsState {
  tags: TagSummary[];
  activeTag: string;
  programs: TaggedProgram[];
  rules: TagRule[];
  exclusions: TagExclusion[];
  loading: boolean;
  statusText: string;
  loadTags: (preferredTags?: string[]) => Promise<void>;
  selectTag: (tag: string) => Promise<void>;
  loadAdminData: () => Promise<void>;
  addTagsToSlot: (payload: { station_id: string; schedule_date: string; slot_time: string; tags: string[] }) => Promise<void>;
  createRule: (payload: { tag: string; keywords: string; station_id?: string; slot_time?: string }) => Promise<void>;
  deleteRule: (ruleId: number) => Promise<void>;
  deleteExclusion: (id: number) => Promise<void>;
  cleanupExclusions: () => Promise<void>;
}

export const useTagsStore = create<TagsState>((set, get) => ({
  tags: [],
  activeTag: "",
  programs: [],
  rules: [],
  exclusions: [],
  loading: false,
  statusText: "",

  loadTags: async (preferredTags = []) => {
    set({ loading: true });
    try {
      const resp = await tagsApi.listTags();
      const tags = Array.isArray(resp) ? resp : resp?.tags || [];
      set({ tags, loading: false });
      const preferred = preferredTags
        .map((name) => tags.find((item) => item.tag.trim().toLowerCase() === name.trim().toLowerCase()))
        .find((item) => item !== undefined);
      const active = preferred?.tag || get().activeTag || tags[0]?.tag || "";
      if (active) {
        await get().selectTag(active);
      }
    } catch (err) {
      set({ loading: false, statusText: err instanceof Error ? err.message : "Failed to load tags" });
    }
  },

  selectTag: async (tag) => {
    set({ activeTag: tag, loading: true });
    try {
      const resp = await tagsApi.listTaggedPrograms(tag);
      set({ programs: resp.programs || resp.items || [], loading: false });
    } catch (err) {
      set({ loading: false, statusText: err instanceof Error ? err.message : "Failed to load tagged programs" });
    }
  },

  loadAdminData: async () => {
    try {
      const [rResp, eResp] = await Promise.all([tagsApi.listRules(), tagsApi.listExclusions()]);
      set({
        rules: Array.isArray(rResp) ? rResp : rResp?.rules || [],
        exclusions: Array.isArray(eResp) ? eResp : eResp?.exclusions || [],
      });
    } catch {
      // ignore if not admin
    }
  },

  addTagsToSlot: async (payload) => {
    await tagsApi.addTags(payload);
    await get().loadTags();
  },

  createRule: async (payload) => {
    await tagsApi.createRule(payload);
    await Promise.all([get().loadTags(), get().loadAdminData()]);
  },

  deleteRule: async (ruleId) => {
    await tagsApi.deleteRule(ruleId);
    await Promise.all([get().loadTags(), get().loadAdminData()]);
  },

  deleteExclusion: async (id) => {
    await tagsApi.deleteExclusion(id);
    await get().loadAdminData();
  },

  cleanupExclusions: async () => {
    await tagsApi.cleanupExclusions();
    await get().loadAdminData();
  },
}));
