import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { RegularProgramGroup } from "../../core/types";

export const regularProgramsApi = {
  list: (stationId = "") => {
    const qs = stationId ? `?station_id=${encodeURIComponent(stationId)}` : "";
    return apiClient.get<{ groups?: RegularProgramGroup[]; programs?: RegularProgramGroup[] }>(
      `/api/regular-programs${qs}`,
    );
  },
};

interface RegularProgramsState {
  groups: RegularProgramGroup[];
  loading: boolean;
  error: string;
  load: (stationId?: string) => Promise<void>;
}

export const useRegularProgramsStore = create<RegularProgramsState>((set) => ({
  groups: [],
  loading: false,
  error: "",
  load: async (stationId = "") => {
    set({ loading: true, error: "" });
    try {
      const resp = await regularProgramsApi.list(stationId);
      set({ groups: resp.groups || resp.programs || [], loading: false });
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Failed to load regular programs" });
    }
  },
}));
