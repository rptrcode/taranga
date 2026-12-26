/**
 * Shared domain-agnostic strict language filtering and YAML-backed tag/topic localization.
 *
 * Enforces strict script separation:
 * - Kannada view (`kn`): never displays English/Latin text or unmapped English tags.
 * - English view (`en`): never displays Kannada text or unmapped Kannada tags.
 */

import { normalizeUiLang } from "./dateFormat.js";

const KANNADA_RE = /[\u0C80-\u0CFF]/;
const LATIN_RE = /[A-Za-z]/;

/**
 * Return true if the string contains any Kannada Unicode character (U+0C80..U+0CFF).
 * @param {string | null | undefined} text
 * @returns {boolean}
 */
export function hasKannadaScript(text) {
  return KANNADA_RE.test(String(text || ""));
}

/**
 * Return true if the string contains any ASCII Latin letter (A-Z, a-z).
 * @param {string | null | undefined} text
 * @returns {boolean}
 */
export function hasLatinScript(text) {
  return LATIN_RE.test(String(text || ""));
}

/**
 * Verify that a text string is acceptable for the active language under strict filtering.
 * Rejects purely Latin text in Kannada view and any Kannada-script text in English view.
 * @param {string | null | undefined} text
 * @param {string} [lang="kn"]
 * @returns {string}
 */
export function filterStrictText(text, lang = "kn") {
  const clean = String(text || "").trim();
  if (!clean) return "";
  const key = normalizeUiLang(lang);
  if (key === "kn") {
    if (hasLatinScript(clean) && !hasKannadaScript(clean)) return "";
    return clean;
  }
  if (hasKannadaScript(clean)) return "";
  return clean;
}

/**
 * Pick localized text strictly from `{ kn, en, rom }` without cross-language fallback.
 * @param {{ kn?: string, en?: string, rom?: string } | string | null | undefined} entry
 * @param {string} [lang="kn"]
 * @returns {string}
 */
export function pickStrictLocalizedText(entry, lang = "kn") {
  const key = normalizeUiLang(lang);
  if (typeof entry === "string") {
    return filterStrictText(entry, key);
  }
  if (!entry || typeof entry !== "object") return "";
  if (key === "kn") {
    return filterStrictText(entry.kn || "", "kn");
  }
  const en = filterStrictText(entry.en || "", "en");
  if (en) return en;
  return filterStrictText(entry.rom || "", "en");
}

/**
 * Pick a strict localized station label from a station manifest object.
 * @param {{ id?: string, name?: string, name_kn?: string } | null | undefined} station
 * @param {string} [lang="kn"]
 * @returns {string}
 */
export function pickStrictStationLabel(station, lang = "kn") {
  if (!station) return "";
  const key = normalizeUiLang(lang);
  if (key === "kn") {
    return filterStrictText(station.name_kn || "", "kn");
  }
  return filterStrictText(station.name || station.id || "", "en");
}

/**
 * Extract the first user-perceived letter (grapheme cluster) from a string.
 * Preserves combining vowel signs / anusvara in Kannada (e.g. "ಮೈಸೂರು" -> "ಮೈ").
 * @param {string} text
 * @param {string} [lang="kn"]
 * @returns {string}
 */
function extractFirstGrapheme(text, lang = "kn") {
  const clean = String(text || "").trim();
  if (!clean) return "";
  if (typeof Intl !== "undefined" && typeof Intl.Segmenter === "function") {
    const segmenter = new Intl.Segmenter(lang === "kn" ? "kn" : "en", { granularity: "grapheme" });
    const first = segmenter.segment(clean)[Symbol.iterator]().next();
    if (!first.done && first.value?.segment) {
      return first.value.segment;
    }
  }
  return Array.from(clean)[0] || "";
}

/**
 * Pick the single-letter localized city initial for compact header display.
 * Prefers `city_kn`/`city` and falls back to `name_kn`/`name`.
 * @param {{ id?: string, city?: string, city_kn?: string, name?: string, name_kn?: string } | null | undefined} station
 * @param {string} [lang="kn"]
 * @returns {string}
 */
export function pickStrictCityInitial(station, lang = "kn") {
  if (!station) return "";
  const key = normalizeUiLang(lang);
  const rawCity =
    key === "kn"
      ? filterStrictText(station.city_kn || "", "kn") || filterStrictText(station.name_kn || "", "kn")
      : filterStrictText(station.city || "", "en") || filterStrictText(station.name || station.id || "", "en");
  const initial = extractFirstGrapheme(rawCity, key);
  if (!initial) return "";
  return key === "en" ? initial.toUpperCase() : initial;
}

/**
 * Look up a YAML-driven tag translation entry case-insensitively.
 * @param {string} tag
 * @param {Record<string, { kn?: string, en?: string }> | null | undefined} tagTranslations
 * @returns {{ kn?: string, en?: string } | null}
 */
function findTagTranslation(tag, tagTranslations) {
  if (!tagTranslations || typeof tagTranslations !== "object") return null;
  if (Object.prototype.hasOwnProperty.call(tagTranslations, tag)) {
    return tagTranslations[tag];
  }
  const lower = tag.toLowerCase();
  for (const [k, v] of Object.entries(tagTranslations)) {
    if (k.toLowerCase() === lower) return v;
  }
  return null;
}

/**
 * Resolve the display label for a canonical tag in the active language, or return `null`
 * if the tag should be hidden in this language.
 *
 * Canonical tag strings are always preserved separately for API/filter actions.
 * @param {string} canonicalTag
 * @param {string} [lang="kn"]
 * @param {Record<string, { kn?: string, en?: string }>} [tagTranslations={}]
 * @returns {string | null}
 */
export function resolveStrictTagLabel(canonicalTag, lang = "kn", tagTranslations = {}) {
  const clean = String(canonicalTag || "").trim();
  if (!clean) return null;
  const key = normalizeUiLang(lang);
  const mapped = findTagTranslation(clean, tagTranslations);
  if (mapped && typeof mapped === "object") {
    const translated = filterStrictText(mapped[key] || "", key);
    if (translated) return translated;
  }
  if (key === "kn") {
    return hasKannadaScript(clean) && !hasLatinScript(clean) ? clean : null;
  }
  return !hasKannadaScript(clean) ? clean : null;
}

/**
 * Resolve an array of canonical tags into `{ canonical, label }` display descriptors
 * strictly matching the active language.
 * @param {string[] | null | undefined} tags
 * @param {string} [lang="kn"]
 * @param {Record<string, { kn?: string, en?: string }>} [tagTranslations={}]
 * @returns {Array<{ canonical: string, label: string }>}
 */
export function filterStrictTagDescriptors(tags, lang = "kn", tagTranslations = {}) {
  if (!Array.isArray(tags)) return [];
  const out = [];
  for (const tag of tags) {
    const canonical = String(tag || "").trim();
    const label = resolveStrictTagLabel(canonical, lang, tagTranslations);
    if (label) {
      out.push({ canonical, label });
    }
  }
  return out;
}

/**
 * Resolve a carousel topic's display label strictly for the active language.
 * @param {{ id?: string, label?: string, label_kn?: string } | null | undefined} topic
 * @param {string} [lang="kn"]
 * @returns {string}
 */
export function resolveStrictTopicLabel(topic, lang = "kn") {
  if (!topic || typeof topic !== "object") return "";
  const key = normalizeUiLang(lang);
  if (key === "kn") {
    return filterStrictText(topic.label_kn || "", "kn");
  }
  return filterStrictText(topic.label || topic.id || "", "en");
}
