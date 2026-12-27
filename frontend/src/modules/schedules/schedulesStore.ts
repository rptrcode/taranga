import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import { getTodayIstIso } from "../../core/dateFormat";
import { pickStrictStationLabel } from "../../core/langFilter";
import type {
  ArchiveFileRef,
  CarouselTopic,
  ProgramCatalogResponse,
  ScheduleSlot,
  StationMeta,
  StationScheduleData,
  UiLang,
} from "../../core/types";

export const schedulesApi = {
  getStationsManifest: () => apiClient.get<StationMeta[] | { stations: StationMeta[] }>("/data/stations.json"),
  getStationSchedule: (stationId: string) =>
    apiClient.get<StationScheduleData>(`/data/${encodeURIComponent(stationId)}.json`),
  getProgramCatalog: () => apiClient.get<ProgramCatalogResponse>("/api/program-catalog"),
  listTranscripts: (stationId?: string | null) =>
    apiClient.get<Record<string, unknown>>(
      stationId ? `/api/schedule-transcripts?station_id=${encodeURIComponent(stationId)}` : "/api/schedule-transcripts",
    ),
  getTranscript: (stationId: string, source: string) => {
    const query = new URLSearchParams({ station_id: stationId, source });
    return apiClient.get<Record<string, unknown>>(`/api/schedule-transcript?${query.toString()}`);
  },
  searchSchedules: (q: string, { stationId = "", recordedOnly = true, limit = 50 } = {}) => {
    const query = new URLSearchParams({
      q: q.trim(),
      recorded_only: recordedOnly ? "true" : "false",
      limit: String(limit),
    });
    if (stationId) query.set("station_id", stationId);
    return apiClient.get<{ results?: ScheduleSlot[]; items?: ScheduleSlot[] }>(
      `/api/schedules/search?${query.toString()}`,
    );
  },
};

export function extractArchiveFiles(slot: ScheduleSlot): string[] {
  const raw = slot.archive_files || slot.audio_files || slot.recordings || [];
  if (!Array.isArray(raw)) return [];
  return raw
    .map((entry) => (typeof entry === "string" ? entry : (entry as ArchiveFileRef)?.path || ""))
    .filter(Boolean);
}

export function extractSlotsForDate(data: StationScheduleData | undefined, dateIso: string): ScheduleSlot[] {
  if (!data || !dateIso) return [];
  const rawDates = data.days || data.dates || data.schedules || {};
  const entry = rawDates[dateIso];
  if (!entry) return [];
  if (Array.isArray(entry)) return entry;
  if (typeof entry === "object") {
    const obj = entry as { slots?: ScheduleSlot[]; programs?: ScheduleSlot[] };
    return obj.slots || obj.programs || [];
  }
  return [];
}

export function extractAvailableDates(data: StationScheduleData | undefined, recordedOnly = false): string[] {
  if (!data) return [];
  const rawDates = data.days || data.dates || data.schedules || {};
  const allDates = Object.keys(rawDates).sort().reverse();
  if (!recordedOnly) return allDates;
  return allDates.filter((d) => extractSlotsForDate(data, d).some((s) => extractArchiveFiles(s).length > 0));
}

export interface TimeFilter {
  label: string;
  start: string;
  end: string;
  allStations: boolean;
}

interface SchedulesState {
  stations: StationMeta[];
  activeStationId: string;
  activeDate: string;
  liveMode: boolean;
  scheduleCache: Record<string, StationScheduleData>;
  carouselTopics: CarouselTopic[];
  tagTranslations: Record<string, { kn?: string; en?: string }>;
  uiStrings: Record<string, Record<string, string | undefined>>;
  searchQuery: string;
  searchResults: Array<Record<string, unknown>> | null;
  timeFilter: TimeFilter | null;
  loading: boolean;
  error: string;

  initStationsAndCatalog: (preferredStation?: string, deepLink?: { station?: string; date?: string }) => Promise<void>;
  selectStation: (stationId: string, preferredDate?: string) => Promise<void>;
  selectDate: (dateIso: string) => void;
  setLiveMode: (enabled: boolean) => void;
  setSearchQuery: (q: string) => void;
  runCrossStationSearch: (q: string) => Promise<void>;
  setTimeFilter: (filter: TimeFilter | null) => void;
  getStationById: (stationId: string) => StationMeta | undefined;
  getStationLabel: (stationId: string, lang: UiLang) => string;
  getCurrentSlots: () => ScheduleSlot[];
  getAvailableDates: (recordedOnly?: boolean) => string[];
}

export const useSchedulesStore = create<SchedulesState>((set, get) => ({
  stations: [],
  activeStationId: "",
  activeDate: "",
  liveMode: false,
  scheduleCache: {},
  carouselTopics: [],
  tagTranslations: {},
  uiStrings: {},
  searchQuery: "",
  searchResults: null,
  timeFilter: null,
  loading: true,
  error: "",

  initStationsAndCatalog: async (preferredStation, deepLink) => {
    set({ loading: true, error: "" });
    try {
      const [manifestResp, catalogResp] = await Promise.all([
        schedulesApi.getStationsManifest(),
        schedulesApi.getProgramCatalog().catch(() => ({}) as ProgramCatalogResponse),
      ]);
      const stations = Array.isArray(manifestResp) ? manifestResp : manifestResp?.stations || [];
      set({
        stations,
        carouselTopics: catalogResp.carousel_topics || [],
        tagTranslations: catalogResp.tag_translations || {},
        uiStrings: catalogResp.ui_strings || {},
      });

      const targetStation =
        (deepLink?.station && stations.some((s) => s.id === deepLink.station) ? deepLink.station : "") ||
        (preferredStation && stations.some((s) => s.id === preferredStation) ? preferredStation : "") ||
        stations[0]?.id ||
        "";

      if (targetStation) {
        await get().selectStation(targetStation, deepLink?.date);
      } else {
        set({ loading: false });
      }
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Failed to load stations" });
    }
  },

  selectStation: async (stationId, preferredDate) => {
    if (!stationId) return;
    set({ activeStationId: stationId, loading: true, error: "" });
    try {
      let data = get().scheduleCache[stationId];
      if (!data) {
        try {
          data = await schedulesApi.getStationSchedule(stationId);
        } catch {
          data = { days: {} };
        }
        set((s) => ({ scheduleCache: { ...s.scheduleCache, [stationId]: data } }));
      }
      const recordedDates = extractAvailableDates(data, true);
      const allDates = extractAvailableDates(data, false);
      const todayIst = getTodayIstIso();
      let chosenDate = "";
      if (preferredDate && allDates.includes(preferredDate)) {
        chosenDate = preferredDate;
      } else if (get().liveMode && allDates.includes(todayIst)) {
        chosenDate = todayIst;
      } else {
        chosenDate = recordedDates[0] || allDates[0] || "";
      }
      set({ activeDate: chosenDate, loading: false });
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Failed to load schedule" });
    }
  },

  selectDate: (dateIso) => set({ activeDate: dateIso, liveMode: false }),

  setLiveMode: (enabled) => {
    const state = get();
    const data = state.scheduleCache[state.activeStationId];
    if (enabled && data) {
      const allDates = extractAvailableDates(data, false);
      const todayIst = getTodayIstIso();
      if (allDates.includes(todayIst)) {
        set({ liveMode: true, activeDate: todayIst });
        return;
      }
    }
    set({ liveMode: enabled });
  },

  setSearchQuery: (q) => {
    set({ searchQuery: q });
    if (!q.trim()) set({ searchResults: null });
  },

  runCrossStationSearch: async (q) => {
    const clean = q.trim();
    if (clean.length < 2) {
      set({ searchResults: null });
      return;
    }
    try {
      const resp = await schedulesApi.searchSchedules(clean, { recordedOnly: false, limit: 60 });
      const rows = (resp.results || resp.items || []) as Array<Record<string, unknown>>;
      set({ searchResults: rows });
    } catch {
      set({ searchResults: [] });
    }
  },

  setTimeFilter: (filter) => set({ timeFilter: filter }),

  getStationById: (stationId) => get().stations.find((s) => s.id === stationId),

  getStationLabel: (stationId, lang) => {
    const st = get().stations.find((s) => s.id === stationId);
    return st ? pickStrictStationLabel(st, lang) : stationId;
  },

  getCurrentSlots: () => {
    const { scheduleCache, activeStationId, activeDate, timeFilter, searchQuery } = get();
    const slots = extractSlotsForDate(scheduleCache[activeStationId], activeDate);
    return slots.filter((slot) => {
      if (timeFilter && timeFilter.start && timeFilter.end) {
        const t = String(slot.time || "");
        if (t < timeFilter.start || t > timeFilter.end) return false;
      }
      if (searchQuery.trim()) {
        const q = searchQuery.trim().toLowerCase();
        const hay = JSON.stringify(slot).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  },

  getAvailableDates: (recordedOnly = false) => {
    const { scheduleCache, activeStationId } = get();
    return extractAvailableDates(scheduleCache[activeStationId], recordedOnly);
  },
}));
