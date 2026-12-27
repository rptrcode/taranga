import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import type { FavoriteItem } from "../../core/types";

const LOCAL_FAVORITES_KEY = "taranga_personal_favorites_v1";

export function makeFavoriteKey(stationId: string, date: string, time: string): string {
  return `${stationId}|${date}|${time}`;
}

function readLocalFavorites(): FavoriteItem[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = localStorage.getItem(LOCAL_FAVORITES_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeLocalFavorites(items: FavoriteItem[]): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(LOCAL_FAVORITES_KEY, JSON.stringify(items));
  } catch {
    // ignore
  }
}

export const favoritesApi = {
  listShared: () => apiClient.get<{ favorites?: FavoriteItem[] } | FavoriteItem[]>("/api/favorites"),
  toggleShared: (payload: FavoriteItem) => apiClient.post("/api/favorites/toggle", payload),
  resolveSlot: (stationId: string, date: string, time: string) => {
    const qs = new URLSearchParams({ station_id: stationId, date, time }).toString();
    return apiClient.get<Record<string, unknown>>(`/api/schedules/resolve-slot?${qs}`);
  },
};

interface FavoritesState {
  items: FavoriteItem[];
  statusText: string;
  isFavorite: (stationId: string, date: string, time: string) => boolean;
  toggleFavorite: (item: FavoriteItem, isAdmin?: boolean) => Promise<boolean>;
  removeFavorite: (stationId: string, date: string, time: string) => void;
  importShared: () => Promise<number>;
  resolvePendingLiveBookmarks: () => Promise<void>;
}

export const useFavoritesStore = create<FavoritesState>((set, get) => ({
  items: readLocalFavorites(),
  statusText: "",

  isFavorite: (stationId, date, time) => {
    const key = makeFavoriteKey(stationId, date, time);
    return get().items.some((f) => makeFavoriteKey(f.station_id, f.schedule_date, f.slot_time) === key);
  },

  toggleFavorite: async (item, isAdmin = false) => {
    const key = makeFavoriteKey(item.station_id, item.schedule_date, item.slot_time);
    const exists = get().items.some((f) => makeFavoriteKey(f.station_id, f.schedule_date, f.slot_time) === key);
    const next = exists
      ? get().items.filter((f) => makeFavoriteKey(f.station_id, f.schedule_date, f.slot_time) !== key)
      : [{ ...item, created_at: new Date().toISOString() }, ...get().items];
    writeLocalFavorites(next);
    set({ items: next });
    if (isAdmin) {
      try {
        await favoritesApi.toggleShared(item);
      } catch {
        // keep local state
      }
    }
    return !exists;
  },

  removeFavorite: (stationId, date, time) => {
    const key = makeFavoriteKey(stationId, date, time);
    const next = get().items.filter((f) => makeFavoriteKey(f.station_id, f.schedule_date, f.slot_time) !== key);
    writeLocalFavorites(next);
    set({ items: next });
  },

  importShared: async () => {
    const resp = await favoritesApi.listShared();
    const shared = Array.isArray(resp) ? resp : resp?.favorites || [];
    const existingKeys = new Set(get().items.map((f) => makeFavoriteKey(f.station_id, f.schedule_date, f.slot_time)));
    const added = shared.filter((f) => !existingKeys.has(makeFavoriteKey(f.station_id, f.schedule_date, f.slot_time)));
    const next = [...added, ...get().items];
    writeLocalFavorites(next);
    set({ items: next, statusText: `Imported ${added.length} shared favorites.` });
    return added.length;
  },

  resolvePendingLiveBookmarks: async () => {
    const items = get().items;
    let changed = false;
    const updated = [...items];
    for (let i = 0; i < updated.length; i += 1) {
      const f = updated[i];
      if (!f.is_live_bookmark || f.resolved) continue;
      try {
        const res = await favoritesApi.resolveSlot(f.station_id, f.schedule_date, f.slot_time);
        if (res && (res.resolved || (Array.isArray(res.archive_files) && res.archive_files.length > 0))) {
          updated[i] = {
            ...f,
            resolved: true,
            program_kn: String(res.program_kn || f.program_kn || ""),
            program_en: String(res.program_en || f.program_en || ""),
            archive_files: Array.isArray(res.archive_files) ? (res.archive_files as string[]) : f.archive_files,
            seek_seconds: typeof res.seek_seconds === "number" ? res.seek_seconds : f.seek_seconds,
          };
          changed = true;
        }
      } catch {
        // ignore unresolved
      }
    }
    if (changed) {
      writeLocalFavorites(updated);
      set({ items: updated });
    }
  },
}));
