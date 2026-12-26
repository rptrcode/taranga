/**
 * Controller coordinating server defaults, local browser overrides, and admin shared saves.
 */

import { normalizeUiLang } from "../../core/dateFormat.js";
import { settingsApi } from "./settingsApi.js";
import {
  CAROUSEL_HEIGHT_PRESETS,
  CAROUSEL_THEMES,
  COLOR_PALETTE,
  THEME_CYCLE,
  ZOOM_LEVELS,
} from "./settingsView.js";

const LOCAL_PREFS_KEY = "taranga_local_settings_v1";

function loadLocalPrefs() {
  try {
    const raw = localStorage.getItem(LOCAL_PREFS_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function saveLocalPrefs(prefs) {
  try {
    localStorage.setItem(LOCAL_PREFS_KEY, JSON.stringify(prefs));
  } catch (err) {
    console.warn("Failed to persist local UI preferences:", err);
  }
}

export class SettingsController {
  /**
   * @param {import("./settingsView.js").SettingsView} view
   * @param {{ isAdmin?: () => boolean }} [options]
   */
  constructor(view, options = {}) {
    this.view = view;
    this.isAdmin = options.isAdmin || (() => false);
    this.onLanguageChange = options.onLanguageChange || (() => {});
    this.getUiStrings = options.getUiStrings || (() => null);
    this.serverSettings = {};
    this.localPrefs = loadLocalPrefs();
  }

  refreshView() {
    this.view.applySettings(this.effectiveSettings, this.getUiStrings());
  }

  get effectiveSettings() {
    return { ...this.serverSettings, ...this.localPrefs };
  }

  get currentLang() {
    return normalizeUiLang(this.effectiveSettings.station_name_language);
  }

  async init() {
    const prevLang = this.currentLang;
    const { settings } = await settingsApi.getSettings();
    this.serverSettings = settings || {};
    this.refreshView();
    if (this.currentLang !== prevLang) {
      this.onLanguageChange(this.currentLang);
    }
    return this.effectiveSettings;
  }

  async setPreference(key, value) {
    const prevLang = this.currentLang;
    const strVal = typeof value === "boolean" ? (value ? "true" : "false") : String(value);
    if (this.isAdmin()) {
      const { settings } = await settingsApi.updateSettings({ [key]: strVal });
      this.serverSettings = settings;
      delete this.localPrefs[key];
      saveLocalPrefs(this.localPrefs);
    } else {
      this.localPrefs[key] = strVal;
      saveLocalPrefs(this.localPrefs);
    }
    this.refreshView();
    if (key === "station_name_language" || this.currentLang !== prevLang) {
      this.onLanguageChange(this.currentLang);
    }
    return this.effectiveSettings;
  }

  toggleLanguage() {
    const next = this.currentLang === "kn" ? "english" : "kannada";
    return this.setPreference("station_name_language", next);
  }

  cycleTheme() {
    const current = this.effectiveSettings.theme || "dark";
    const next = THEME_CYCLE[(THEME_CYCLE.indexOf(current) + 1) % THEME_CYCLE.length];
    return this.setPreference("theme", next);
  }

  cycleColor() {
    const current = this.effectiveSettings.font_color || "indigo";
    const next = COLOR_PALETTE[(COLOR_PALETTE.indexOf(current) + 1) % COLOR_PALETTE.length];
    return this.setPreference("font_color", next);
  }

  cycleCarouselTheme() {
    const current = this.effectiveSettings.carousel_theme || "aurora";
    const idx = CAROUSEL_THEMES.indexOf(current);
    const next = CAROUSEL_THEMES[(idx + 1) % CAROUSEL_THEMES.length];
    return this.setPreference("carousel_theme", next);
  }

  cycleCarouselHeight() {
    const current = this.effectiveSettings.carousel_height_preset || "compact";
    const idx = CAROUSEL_HEIGHT_PRESETS.indexOf(current);
    const next = CAROUSEL_HEIGHT_PRESETS[(idx + 1) % CAROUSEL_HEIGHT_PRESETS.length];
    return this.setPreference("carousel_height_preset", next);
  }

  stepZoom(delta) {
    const current = this.effectiveSettings.font_size || "125";
    const idx = Math.max(0, ZOOM_LEVELS.indexOf(current));
    const nextIdx = Math.min(ZOOM_LEVELS.length - 1, Math.max(0, idx + delta));
    return this.setPreference("font_size", ZOOM_LEVELS[nextIdx]);
  }

  async saveSharedSettings(updates) {
    if (!this.isAdmin() || !updates || typeof updates !== "object") return this.effectiveSettings;
    const prevLang = this.currentLang;
    const { settings } = await settingsApi.updateSettings(updates);
    this.serverSettings = settings;
    for (const key of Object.keys(updates)) {
      delete this.localPrefs[key];
    }
    saveLocalPrefs(this.localPrefs);
    this.refreshView();
    if (this.currentLang !== prevLang) {
      this.onLanguageChange(this.currentLang);
    }
    return this.effectiveSettings;
  }

  async resetSharedSettings() {
    const prevLang = this.currentLang;
    const { settings } = await settingsApi.resetSettings();
    this.serverSettings = settings;
    this.localPrefs = {};
    saveLocalPrefs(this.localPrefs);
    this.refreshView();
    if (this.currentLang !== prevLang) {
      this.onLanguageChange(this.currentLang);
    }
    return this.effectiveSettings;
  }

  /**
   * Wire appearance controls (theme, text color, carousel style, zoom, language).
   */
  bindEvents(dom) {
    const run = (action, label) => {
      Promise.resolve(action()).catch((err) => console.warn(`Failed to update ${label}:`, err));
    };
    dom.themeToggleBtn?.addEventListener("click", () => run(() => this.cycleTheme(), "theme"));
    dom.colorToggleBtn?.addEventListener("click", () => run(() => this.cycleColor(), "text color"));
    dom.carouselThemeBtn?.addEventListener("click", () => run(() => this.cycleCarouselTheme(), "carousel style"));
    dom.carouselHeightBtn?.addEventListener("click", () => run(() => this.cycleCarouselHeight(), "carousel height"));
    dom.zoomOutBtn?.addEventListener("click", () => run(() => this.stepZoom(-1), "zoom"));
    dom.zoomInBtn?.addEventListener("click", () => run(() => this.stepZoom(1), "zoom"));
    dom.langToggleBtn?.addEventListener("click", () => run(() => this.toggleLanguage(), "language"));
  }
}
