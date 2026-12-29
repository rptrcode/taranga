import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { TranscriptSearchHit } from "../../core/types";
import { schedulesApi } from "../schedules/schedulesStore";

export type SearchScope = "all" | "programs" | "transcripts" | "regulars" | "tags";

export const searchApi = {
  searchTranscripts: ({
    q,
    stationId = "",
    lang = "all",
    recordedOnly = false,
    limit = 40,
  }: {
    q: string;
    stationId?: string;
    lang?: string;
    recordedOnly?: boolean;
    limit?: number;
  }) => {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (stationId) params.set("station_id", stationId);
    if (lang) params.set("lang", lang);
    if (recordedOnly) params.set("recorded_only", "true");
    if (limit) params.set("limit", String(limit));
    return apiClient.get<{ results?: TranscriptSearchHit[]; hits?: TranscriptSearchHit[]; total?: number }>(
      `/api/schedules/transcript-search?${params.toString()}`,
    );
  },
};

interface SearchState {
  query: string;
  scope: SearchScope;
  stationId: string;
  lang: string;
  recordedOnly: boolean;
  programHits: Array<Record<string, unknown>>;
  transcriptHits: TranscriptSearchHit[];
  loading: boolean;
  hasSearched: boolean;
  statusText: string;

  setFilters: (patch: Partial<Pick<SearchState, "query" | "scope" | "stationId" | "lang" | "recordedOnly">>) => void;
  clearSearch: () => void;
  runSearch: (overrideQuery?: string) => Promise<void>;
}

export const useSearchStore = create<SearchState>((set, get) => ({
  query: "",
  scope: "all",
  stationId: "",
  lang: "all",
  recordedOnly: false,
  programHits: [],
  transcriptHits: [],
  loading: false,
  hasSearched: false,
  statusText: "",

  setFilters: (patch) => set((s) => ({ ...s, ...patch })),

  clearSearch: () =>
    set({
      query: "",
      programHits: [],
      transcriptHits: [],
      loading: false,
      hasSearched: false,
      statusText: "",
    }),

  runSearch: async (overrideQuery) => {
    const state = get();
    const rawQuery = overrideQuery !== undefined ? overrideQuery : state.query;
    const clean = rawQuery.trim();
    if (overrideQuery !== undefined) {
      set({ query: overrideQuery });
    }
    if (clean.length < 2) {
      set({
        programHits: [],
        transcriptHits: [],
        loading: false,
        hasSearched: false,
        statusText: clean.length === 0 ? "" : "Enter at least 2 characters to search.",
      });
      return;
    }

    const { scope, stationId, lang, recordedOnly } = get();
    const shouldSearchPrograms = scope === "all" || scope === "programs";
    const shouldSearchTranscripts = scope === "all" || scope === "transcripts";

    if (!shouldSearchPrograms && !shouldSearchTranscripts) {
      set({ loading: false, hasSearched: true, statusText: "" });
      return;
    }

    set({ loading: true, statusText: "Searching…" });

    try {
      const [progResp, transResp] = await Promise.all([
        shouldSearchPrograms
          ? schedulesApi.searchSchedules(clean, { stationId, recordedOnly, limit: 40 })
          : Promise.resolve(null),
        shouldSearchTranscripts
          ? searchApi.searchTranscripts({ q: clean, stationId, lang, recordedOnly, limit: 40 })
          : Promise.resolve(null),
      ]);

      const nextProgramHits = progResp
        ? ((progResp.results || progResp.items || []) as Array<Record<string, unknown>>)
        : get().programHits;
      const nextTranscriptHits = transResp ? transResp.hits || transResp.results || [] : get().transcriptHits;

      set({
        programHits: nextProgramHits,
        transcriptHits: nextTranscriptHits,
        loading: false,
        hasSearched: true,
        statusText: "",
      });
    } catch (err) {
      set({
        loading: false,
        hasSearched: true,
        statusText: err instanceof Error ? err.message : "Search failed",
      });
    }
  },
}));
