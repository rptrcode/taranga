import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { TranscriptSearchHit } from "../../core/types";

export const transcriptSearchApi = {
  search: ({
    q,
    stationId = "",
    lang = "all",
    recordedOnly = false,
    limit = 30,
  }: {
    q: string;
    stationId?: string;
    lang?: string;
    recordedOnly?: boolean;
    limit?: number;
  }) => {
    const params = new URLSearchParams();
    params.set("q", q.trim());
    if (stationId) params.set("station_id", stationId);
    if (lang && lang !== "all") params.set("lang", lang);
    if (recordedOnly) params.set("recorded_only", "true");
    if (limit) params.set("limit", String(limit));
    return apiClient.get<{ results?: TranscriptSearchHit[]; hits?: TranscriptSearchHit[]; total?: number }>(
      `/api/schedules/transcript-search?${params.toString()}`,
    );
  },
};

interface TranscriptSearchState {
  query: string;
  stationId: string;
  lang: string;
  recordedOnly: boolean;
  hits: TranscriptSearchHit[];
  loading: boolean;
  statusText: string;
  setFilters: (patch: Partial<{ query: string; stationId: string; lang: string; recordedOnly: boolean }>) => void;
  runSearch: () => Promise<void>;
}

export const useTranscriptSearchStore = create<TranscriptSearchState>((set, get) => ({
  query: "",
  stationId: "",
  lang: "all",
  recordedOnly: false,
  hits: [],
  loading: false,
  statusText: "",

  setFilters: (patch) => set((s) => ({ ...s, ...patch })),

  runSearch: async () => {
    const { query, stationId, lang, recordedOnly } = get();
    if (!query.trim()) {
      set({ hits: [], statusText: "" });
      return;
    }
    set({ loading: true, statusText: "Searching transcripts…" });
    try {
      const resp = await transcriptSearchApi.search({ q: query, stationId, lang, recordedOnly, limit: 40 });
      const hits = resp.results || resp.hits || [];
      set({
        hits,
        loading: false,
        statusText: hits.length ? `Found ${hits.length} matches.` : "No matching transcripts found.",
      });
    } catch (err) {
      set({
        loading: false,
        hits: [],
        statusText: err instanceof Error ? err.message : "Transcript search failed",
      });
    }
  },
}));
