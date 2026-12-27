import { create } from "zustand";
import { apiClient } from "../../core/apiClient";
import { normalizeUiLang } from "../../core/dateFormat";
import type { SettingsMap, UiLang } from "../../core/types";

const LOCAL_PREFS_KEY = "taranga_local_prefs_v1";

export interface ThemeStyleOption {
  id: "vivid" | "aurora" | "editorial" | "retro" | "midnight" | "minimal";
  label: string;
  swatch: string;
}

export const THEME_STYLES: readonly ThemeStyleOption[] = [
  { id: "vivid", label: "Vivid", swatch: "linear-gradient(135deg, #0f766e 45%, #db2777 55%)" },
  { id: "aurora", label: "Aurora", swatch: "linear-gradient(135deg, #061318 45%, #14b8a6 55%)" },
  { id: "editorial", label: "Editorial", swatch: "linear-gradient(135deg, #f8f3ea 45%, #ea580c 55%)" },
  { id: "retro", label: "Retro", swatch: "linear-gradient(135deg, #281912 45%, #f59e0b 55%)" },
  { id: "midnight", label: "Midnight", swatch: "linear-gradient(135deg, #070614 45%, #8b5cf6 55%)" },
  { id: "minimal", label: "Minimal", swatch: "linear-gradient(135deg, #0c0c0e 45%, #fafafa 55%)" },
] as const;

const VALID_THEME_STYLE_IDS = new Set<string>(THEME_STYLES.map((t) => t.id));
const FONT_SIZES = ["small", "medium", "large", "125", "150", "175", "200"] as const;

const FONT_SIZE_SCALE: Record<string, string> = {
  small: "0.93",
  medium: "1",
  large: "1.07",
  "125": "1.25",
  "150": "1.5",
  "175": "1.75",
  "200": "2",
};

export const FONT_SIZE_LABELS: Record<string, string> = {
  small: "93%",
  medium: "100%",
  large: "107%",
  "125": "125%",
  "150": "150%",
  "175": "175%",
  "200": "200%",
};

export function normalizeThemeStyle(raw: unknown): ThemeStyleOption["id"] {
  const value = String(raw || "aurora").trim().toLowerCase();
  return VALID_THEME_STYLE_IDS.has(value) ? (value as ThemeStyleOption["id"]) : "aurora";
}

export const settingsApi = {
  getSettings: () => apiClient.get<{ settings: SettingsMap }>("/api/settings"),
  updateSettings: (settings: SettingsMap) => apiClient.put<{ settings: SettingsMap }>("/api/settings", { settings }),
  resetSettings: () => apiClient.post<{ settings: SettingsMap }>("/api/settings/reset", {}),
};

function readLocalPrefs(): Partial<SettingsMap> {
  if (typeof window === "undefined") return {};
  try {
    const raw = localStorage.getItem(LOCAL_PREFS_KEY);
    return raw ? (JSON.parse(raw) as Partial<SettingsMap>) : {};
  } catch {
    return {};
  }
}

function writeLocalPrefs(prefs: Partial<SettingsMap>): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(LOCAL_PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // ignore
  }
}

export function applySettingsToDocument(settings: SettingsMap): void {
  if (typeof document === "undefined") return;
  const html = document.documentElement;
  const theme = String(settings.theme || "dark");
  const resolvedTheme =
    theme === "system" && typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: light)").matches
      ? "light"
      : theme === "system"
        ? "dark"
        : theme;
  html.dataset.theme = resolvedTheme;
  html.dataset.carouselTheme = normalizeThemeStyle(settings.carousel_theme);
  html.lang = normalizeUiLang(settings.station_name_language);

  const scale = FONT_SIZE_SCALE[String(settings.font_size || "125")] || "1.25";
  html.style.setProperty("--ui-zoom", scale);
  const titleLines = Number(settings.card_title_max_lines || 2);
  const subLines = Number(settings.card_subheading_max_lines || 3);
  html.style.setProperty("--card-title-lines", String(titleLines));
  html.style.setProperty("--card-subheading-lines", String(subLines));
}

interface SettingsState {
  settings: SettingsMap;
  loaded: boolean;
  lang: UiLang;
  loadSettings: () => Promise<SettingsMap>;
  setLocalOrSharedSetting: (key: keyof SettingsMap, value: unknown, isAdmin: boolean) => Promise<void>;
  saveAdminSettings: (next: SettingsMap) => Promise<SettingsMap>;
  resetAdminSettings: () => Promise<SettingsMap>;
  toggleLanguage: (isAdmin: boolean) => Promise<void>;
  stepZoom: (delta: -1 | 1, isAdmin: boolean) => Promise<void>;
}

export const useSettingsStore = create<SettingsState>((set, get) => ({
  settings: {
    theme: "dark",
    font_size: "125",
    station_name_language: "kannada",
    carousel_theme: "aurora",
    player_seek_step_seconds: 15,
    sleep_timer_presets_minutes: "30,60,90",
    playback_speed_presets: "0.8,0.9,1,1.15,1.25,1.5",
    default_playback_speed: 1,
    recently_played_max_items: 30,
    catchup_autoplay_default: true,
    ...readLocalPrefs(),
  },
  loaded: false,
  lang: normalizeUiLang(readLocalPrefs().station_name_language || "kannada"),

  loadSettings: async () => {
    try {
      const resp = await settingsApi.getSettings();
      const serverSettings = resp?.settings || {};
      const merged = { ...get().settings, ...serverSettings, ...readLocalPrefs() };
      merged.carousel_theme = normalizeThemeStyle(merged.carousel_theme);
      applySettingsToDocument(merged);
      set({
        settings: merged,
        loaded: true,
        lang: normalizeUiLang(merged.station_name_language),
      });
      return merged;
    } catch {
      applySettingsToDocument(get().settings);
      set({ loaded: true });
      return get().settings;
    }
  },

  setLocalOrSharedSetting: async (key, value, isAdmin) => {
    const nextValue = key === "carousel_theme" ? normalizeThemeStyle(value) : value;
    const next = { ...get().settings, [key]: nextValue };
    applySettingsToDocument(next);
    set({
      settings: next,
      lang: normalizeUiLang(next.station_name_language),
    });
    const localPrefs = { ...readLocalPrefs(), [key]: nextValue };
    writeLocalPrefs(localPrefs);
    if (isAdmin) {
      try {
        await settingsApi.updateSettings({ [key]: nextValue });
      } catch {
        // Keep local preference even if server rejects
      }
    }
  },

  saveAdminSettings: async (next) => {
    const resp = await settingsApi.updateSettings(next);
    const saved = resp?.settings || next;
    writeLocalPrefs({});
    applySettingsToDocument(saved);
    set({ settings: saved, lang: normalizeUiLang(saved.station_name_language) });
    return saved;
  },

  resetAdminSettings: async () => {
    const resp = await settingsApi.resetSettings();
    const saved = resp?.settings || {};
    writeLocalPrefs({});
    applySettingsToDocument(saved);
    set({ settings: saved, lang: normalizeUiLang(saved.station_name_language) });
    return saved;
  },

  toggleLanguage: async (isAdmin) => {
    const nextLang = get().lang === "kn" ? "english" : "kannada";
    await get().setLocalOrSharedSetting("station_name_language", nextLang, isAdmin);
  },

  stepZoom: async (delta, isAdmin) => {
    const cur = String(get().settings.font_size || "125");
    const idx = Math.max(0, FONT_SIZES.indexOf(cur as (typeof FONT_SIZES)[number]));
    const nextIdx = Math.min(FONT_SIZES.length - 1, Math.max(0, idx + delta));
    await get().setLocalOrSharedSetting("font_size", FONT_SIZES[nextIdx], isAdmin);
  },
}));
