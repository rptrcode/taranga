/**
 * Pure DOM helpers for applying UI settings (theme, color, zoom, font, language) and rendering controls.
 */

import { normalizeUiLang } from "../../core/dateFormat.js";
import {
  parseCardTextLimits,
  setActiveCardTextLabels,
  setActiveCardTextLimits,
} from "../../core/textLimit.js";
import { translateUi } from "../../core/uiStrings.js";

export const ZOOM_LEVELS = ["small", "medium", "large", "125", "150", "175", "200"];
export const THEME_CYCLE = ["light", "dark", "system"];
export const CAROUSEL_THEMES = [
  "classic",
  "vibrant",
  "editorial",
  "minimal",
  "retro",
  "vivid",
  "aurora",
  "pastel",
];
export const CAROUSEL_HEIGHT_PRESETS = ["compact", "medium", "tall"];
export const UI_TRANSITION_STYLES = ["unfold", "slide", "zoom", "none"];
const CAROUSEL_HEIGHT_LABELS = {
  compact: "Compact",
  medium: "+20%",
  tall: "+40%",
};
export const COLOR_PALETTE = [
  "default",
  "blue",
  "teal",
  "gold",
  "purple",
  "burgundy",
  "forest",
  "rust",
  "indigo",
  "magenta",
  "charcoal",
];

const ZOOM_SCALE_MAP = {
  small: "0.93",
  medium: "1",
  large: "1.07",
  125: "1.25",
  150: "1.5",
  175: "1.75",
  200: "2",
};

export class SettingsView {
  /**
   * @param {{
   *   rootEl?: HTMLElement,
   *   themeBtn?: HTMLElement | null,
   *   colorBtn?: HTMLElement | null,
   *   zoomLabelEl?: HTMLElement | null,
   * }} [elements]
   */
  constructor(elements = {}) {
    this.rootEl = elements.rootEl || document.documentElement;
    this.themeBtn = elements.themeBtn || null;
    this.colorBtn = elements.colorBtn || null;
    this.carouselThemeBtn = elements.carouselThemeBtn || null;
    this.carouselHeightBtn = elements.carouselHeightBtn || null;
    this.zoomLabelEl = elements.zoomLabelEl || null;
    this.langToggleBtn = elements.langToggleBtn || null;
    this.adminFormEl = elements.adminFormEl || null;
    this.adminStatusEl = elements.adminStatusEl || null;
    this.adminDefaultStationEl = elements.adminDefaultStationEl || null;
  }

  renderAdminStatus(message) {
    if (this.adminStatusEl) {
      this.adminStatusEl.textContent = message || "";
    }
  }

  renderAdminForm(settings = {}, stations = []) {
    if (!this.adminFormEl) return;
    if (this.adminDefaultStationEl && Array.isArray(stations) && stations.length) {
      const currentVal = String(settings.default_station || "").trim();
      const opts = stations.map((st) => {
        const opt = document.createElement("option");
        opt.value = st.id;
        opt.textContent = st.name_kn ? `${st.name_kn} (${st.name || st.id})` : st.name || st.id;
        return opt;
      });
      this.adminDefaultStationEl.replaceChildren(...opts);
      if (currentVal) {
        const match = stations.find(
          (st) => st.id.toLowerCase() === currentVal.toLowerCase(),
        );
        this.adminDefaultStationEl.value = match ? match.id : currentVal;
      }
    }
    for (const input of this.adminFormEl.querySelectorAll("[data-setting-key]")) {
      const key = input.dataset.settingKey;
      if (!key || !(key in settings)) continue;
      const val = settings[key];
      if (input.type === "checkbox") {
        input.checked = String(val).toLowerCase() === "true";
      } else {
        input.value = String(val ?? "");
      }
    }
  }

  readAdminForm() {
    if (!this.adminFormEl) return {};
    const updates = {};
    for (const input of this.adminFormEl.querySelectorAll("[data-setting-key]")) {
      const key = input.dataset.settingKey;
      if (!key) continue;
      if (input.type === "checkbox") {
        updates[key] = input.checked ? "true" : "false";
      } else {
        const raw = String(input.value ?? "").trim();
        if (raw !== "") {
          updates[key] = raw;
        }
      }
    }
    return updates;
  }

  applySettings(settings, uiStrings = null) {
    const theme = settings.theme || "dark";
    const fontColor = settings.font_color || "indigo";
    const fontSize = settings.font_size || "125";
    const fontFamily = settings.ui_font_family || "system";
    const carouselTheme = CAROUSEL_THEMES.includes(settings.carousel_theme)
      ? settings.carousel_theme
      : "aurora";
    const carouselHeight = CAROUSEL_HEIGHT_PRESETS.includes(settings.carousel_height_preset)
      ? settings.carousel_height_preset
      : "compact";
    const uiLang = normalizeUiLang(settings.station_name_language);
    const t = (key, fallback) => translateUi(uiStrings, uiLang, key, fallback);

    this.rootEl.lang = uiLang;
    this.rootEl.dataset.lang = uiLang;
    this.rootEl.dataset.theme = theme;
    this.rootEl.dataset.fontColor = fontColor;
    this.rootEl.dataset.fontFamily = fontFamily;
    this.rootEl.dataset.carouselTheme = carouselTheme;
    this.rootEl.dataset.carouselHeight = carouselHeight;
    const rawAnimStyle = String(settings.ui_transition_style || "unfold").trim().toLowerCase();
    const animStyle = UI_TRANSITION_STYLES.includes(rawAnimStyle) ? rawAnimStyle : "unfold";
    const rawAnimSecs = Number(settings.ui_transition_seconds);
    const animSecs =
      animStyle === "none"
        ? 0
        : Number.isFinite(rawAnimSecs)
          ? Math.min(10, Math.max(0.1, Math.round(rawAnimSecs * 100) / 100))
          : 1.0;
    this.rootEl.dataset.uiAnim = animStyle;
    this.rootEl.style.setProperty("--ui-anim-duration", `${animSecs}s`);
    this.rootEl.style.setProperty("--ui-zoom", ZOOM_SCALE_MAP[fontSize] || "1.25");
    const textLimits = parseCardTextLimits(settings);
    setActiveCardTextLimits(textLimits);
    setActiveCardTextLabels({
      moreLabel: t("card_text_more", "More"),
      lessLabel: t("card_text_less", "Less"),
    });
    this.rootEl.style.setProperty("--card-title-max-lines", String(textLimits.titleMaxLines));
    this.rootEl.style.setProperty("--card-subheading-max-lines", String(textLimits.subheadingMaxLines));

    if (this.langToggleBtn) {
      const isEnglish = uiLang === "en";
      this.langToggleBtn.dataset.lang = uiLang;
      this.langToggleBtn.setAttribute("aria-pressed", String(isEnglish));
      const langPrefix = t("language_label", "Language");
      const langName = isEnglish ? t("language_en", "English") : t("language_kn", "ಕನ್ನಡ");
      this.langToggleBtn.textContent = `${langPrefix}: ${langName}`;
      const label = isEnglish ? "Switch language to Kannada" : "Switch language to English";
      this.langToggleBtn.setAttribute("aria-label", label);
      this.langToggleBtn.title = label;
    }

    if (this.themeBtn) {
      const fallbackVal = theme.charAt(0).toUpperCase() + theme.slice(1);
      const valLabel = t(`theme_${theme}`, fallbackVal);
      const prefix = t("theme_label", "Theme");
      this.themeBtn.dataset.theme = theme;
      this.themeBtn.textContent = `${prefix}: ${valLabel}`;
      this.themeBtn.setAttribute("aria-label", `${prefix}: ${valLabel}`);
    }
    if (this.carouselThemeBtn) {
      const fallbackVal = carouselTheme.charAt(0).toUpperCase() + carouselTheme.slice(1);
      const valLabel = t(`style_${carouselTheme}`, fallbackVal);
      const prefix = t("style_label", "Style");
      this.carouselThemeBtn.dataset.carouselTheme = carouselTheme;
      this.carouselThemeBtn.textContent = `${prefix}: ${valLabel}`;
      this.carouselThemeBtn.setAttribute("aria-label", `${prefix}: ${valLabel}`);
    }
    if (this.carouselHeightBtn) {
      const valLabel = t(`height_${carouselHeight}`, CAROUSEL_HEIGHT_LABELS[carouselHeight] || "Compact");
      const prefix = t("height_label", "Height");
      this.carouselHeightBtn.dataset.carouselHeight = carouselHeight;
      this.carouselHeightBtn.textContent = `${prefix}: ${valLabel}`;
      this.carouselHeightBtn.setAttribute("aria-label", `${prefix}: ${valLabel}`);
    }
    if (this.colorBtn) {
      const valLabel = fontColor.charAt(0).toUpperCase() + fontColor.slice(1);
      const prefix = t("color_label", "Color");
      this.colorBtn.dataset.color = fontColor;
      this.colorBtn.setAttribute("aria-label", `${prefix}: ${valLabel}`);
      const swatch = document.createElement("span");
      swatch.className = "color-swatch";
      swatch.setAttribute("aria-hidden", "true");
      this.colorBtn.replaceChildren(swatch, document.createTextNode(` ${prefix}: ${valLabel}`));
    }
    if (this.zoomLabelEl) {
      const pct = Math.round(Number(ZOOM_SCALE_MAP[fontSize] || 1.25) * 100);
      this.zoomLabelEl.textContent = `${pct}%`;
    }
  }
}
