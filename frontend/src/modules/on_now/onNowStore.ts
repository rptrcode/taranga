import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { OnNowEntry } from "../../core/types";

export const onNowApi = {
  getOnNow: (params?: { date?: string; time?: string }) => {
    const qs = new URLSearchParams();
    if (params?.date) qs.set("date", params.date);
    if (params?.time) qs.set("time", params.time);
    const str = qs.toString();
    return apiClient.get<{ stations?: OnNowEntry[]; items?: OnNowEntry[]; time?: string; ist_time?: string }>(
      str ? `/api/schedules/on-now?${str}` : "/api/schedules/on-now",
    );
  },
};

interface OnNowState {
  entries: OnNowEntry[];
  istClock: string;
  loading: boolean;
  error: string;
  refresh: () => Promise<void>;
}

export const useOnNowStore = create<OnNowState>((set) => ({
  entries: [],
  istClock: "",
  loading: false,
  error: "",
  refresh: async () => {
    set({ loading: true, error: "" });
    try {
      const resp = await onNowApi.getOnNow();
      set({
        entries: resp.stations || resp.items || [],
        istClock: resp.time || resp.ist_time || "",
        loading: false,
      });
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Failed to load On Now" });
    }
  },
}));
