import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import { getTodayIstIso } from "../../core/dateFormat";
import { pickStrictLocalizedText, pickStrictStationLabel } from "../../core/langFilter";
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

export function filterScheduleSlotsForDisplay(
  slots: ScheduleSlot[],
  options: { isAdmin: boolean; date: string; today: string; now: string },
): ScheduleSlot[] {
  const { isAdmin, date, today, now } = options;
  const currentTime = normalizeSlotTime(now);
  return slots.filter((slot) => {
    if (isAdmin || extractArchiveFiles(slot).length > 0 || date > today) return true;
    if (date < today) return false;
    const slotTime = normalizeSlotTime(slot.time);
    return Boolean(slotTime && currentTime && slotTime > currentTime);
  });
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

export function normalizeSlotTime(raw?: string): string {
  const value = String(raw || "").trim();
  const match = /^(\d{1,2}):(\d{2})$/.exec(value);
  if (!match) return value;
  return `${match[1].padStart(2, "0")}:${match[2]}`;
}

export function resolveSlotTitles(slot: ScheduleSlot, lang: UiLang) {
  const splitInline = (raw: string): [string, string] => {
    const idx = raw.indexOf("\n");
    if (idx === -1) return [raw.trim(), ""];
    return [raw.slice(0, idx).trim(), raw.slice(idx + 1).trim()];
  };
  const rawKn =
    pickStrictLocalizedText(slot.heading || slot.program, "kn") ||
    pickStrictLocalizedText(slot.program_kn, "kn") ||
    "";
  const rawEn =
    pickStrictLocalizedText(slot.heading || slot.program, "en") ||
    pickStrictLocalizedText(slot.program_en || slot.program_rom, "en") ||
    "";
  const [titleKn, inlineSubKn] = splitInline(rawKn);
  const [titleEn, inlineSubEn] = splitInline(rawEn);
  const displayTitle = lang === "kn" ? titleKn || titleEn : titleEn || titleKn;
  const explicitSub = pickStrictLocalizedText(slot.subheading, lang);
  const fallbackSub = lang === "kn" ? inlineSubKn || inlineSubEn : inlineSubEn || inlineSubKn;
  const subheading = explicitSub || (fallbackSub && fallbackSub !== displayTitle ? fallbackSub : "");
  return { titleKn, titleEn, displayTitle: displayTitle || slot.time, subheading };
}

interface SchedulesState {
  stations: StationMeta[];
  activeStationId: string;
  activeDate: string;
  focusedSlotTime: string;
  liveMode: boolean;
  scheduleCache: Record<string, StationScheduleData>;
  carouselTopics: CarouselTopic[];
  tagTranslations: Record<string, { kn?: string; en?: string }>;
  uiStrings: Record<string, Record<string, string | undefined>>;
  loading: boolean;
  error: string;

  initStationsAndCatalog: (
    preferredStation?: string,
    deepLink?: { station?: string; date?: string; time?: string },
  ) => Promise<void>;
  selectStation: (stationId: string, preferredDate?: string, preferredTime?: string) => Promise<void>;
  selectDate: (dateIso: string) => void;
  setFocusedSlotTime: (time: string) => void;
  setLiveMode: (enabled: boolean) => void;
  getStationById: (stationId: string) => StationMeta | undefined;
  getStationLabel: (stationId: string, lang: UiLang) => string;
  getCurrentSlots: () => ScheduleSlot[];
  getAvailableDates: (recordedOnly?: boolean) => string[];
}

export const useSchedulesStore = create<SchedulesState>((set, get) => ({
  stations: [],
  activeStationId: "",
  activeDate: "",
  focusedSlotTime: "",
  liveMode: false,
  scheduleCache: {},
  carouselTopics: [],
  tagTranslations: {},
  uiStrings: {},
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
        await get().selectStation(targetStation, deepLink?.date, deepLink?.time);
      } else {
        set({ loading: false });
      }
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Failed to load stations" });
    }
  },

  selectStation: async (stationId, preferredDate, preferredTime) => {
    if (!stationId) return;
    const normalizedFocus = normalizeSlotTime(preferredTime);
    set({ activeStationId: stationId, focusedSlotTime: normalizedFocus, loading: true, error: "" });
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
      set({ activeDate: chosenDate, focusedSlotTime: normalizedFocus, loading: false });
    } catch (err) {
      set({ loading: false, error: err instanceof Error ? err.message : "Failed to load schedule" });
    }
  },

  selectDate: (dateIso) => set({ activeDate: dateIso, focusedSlotTime: "", liveMode: false }),

  setFocusedSlotTime: (time) => set({ focusedSlotTime: normalizeSlotTime(time) }),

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

  getStationById: (stationId) => get().stations.find((s) => s.id === stationId),

  getStationLabel: (stationId, lang) => {
    const st = get().stations.find((s) => s.id === stationId);
    return st ? pickStrictStationLabel(st, lang) : stationId;
  },

  getCurrentSlots: () => {
    const { scheduleCache, activeStationId, activeDate } = get();
    return extractSlotsForDate(scheduleCache[activeStationId], activeDate);
  },

  getAvailableDates: (recordedOnly = false) => {
    const { scheduleCache, activeStationId } = get();
    return extractAvailableDates(scheduleCache[activeStationId], recordedOnly);
  },
}));
