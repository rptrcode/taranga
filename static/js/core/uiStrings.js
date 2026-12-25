/**
 * Shared domain-agnostic UI localization helper backed by config/ui_strings.yaml
 * (delivered via GET /api/program-catalog).
 */

import { normalizeUiLang } from "./dateFormat.js";

/**
 * Look up a localized UI string key for `lang` with safe fallback.
 * @param {Record<string, Record<string, string>> | null | undefined} catalog
 * @param {string} lang
 * @param {string} key
 * @param {string} [fallback=""]
 * @returns {string}
 */
export function translateUi(catalog, lang, key, fallback = "") {
  const code = normalizeUiLang(lang);
  const section = catalog && typeof catalog === "object" ? catalog[code] : null;
  if (section && typeof section[key] === "string" && section[key]) {
    return section[key];
  }
  return fallback;
}

/**
 * Apply YAML-backed localized text, placeholders, titles, and aria-labels
 * to all `[data-i18n*]` elements under `root`.
 * @param {ParentNode | null | undefined} root
 * @param {Record<string, Record<string, string>> | null | undefined} catalog
 * @param {string} lang
 */
export function applyUiStrings(root, catalog, lang) {
  if (!root || !catalog || typeof catalog !== "object") return;
  const code = normalizeUiLang(lang);
  const section = catalog[code];
  if (!section || typeof section !== "object") return;

  for (const el of root.querySelectorAll("[data-i18n]")) {
    const val = section[el.dataset.i18n];
    if (val) el.textContent = val;
  }
  for (const el of root.querySelectorAll("[data-i18n-placeholder]")) {
    const val = section[el.dataset.i18nPlaceholder];
    if (val && "placeholder" in el) el.placeholder = val;
  }
  for (const el of root.querySelectorAll("[data-i18n-title]")) {
    const val = section[el.dataset.i18nTitle];
    if (val) el.title = val;
  }
  for (const el of root.querySelectorAll("[data-i18n-aria]")) {
    const val = section[el.dataset.i18nAria];
    if (val) el.setAttribute("aria-label", val);
  }
}
