/**
 * Strict language filtering and YAML-backed tag/topic localization.
 */

import { normalizeUiLang } from "./dateFormat";
import type { LocalizedText, StationMeta } from "./types";

const KANNADA_RE = /[\u0C80-\u0CFF]/;
const LATIN_RE = /[A-Za-z]/;

export function hasKannadaScript(text: string | null | undefined): boolean {
  return KANNADA_RE.test(String(text || ""));
}

export function hasLatinScript(text: string | null | undefined): boolean {
  return LATIN_RE.test(String(text || ""));
}

export function filterStrictText(text: string | null | undefined, lang: string = "kn"): string {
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

export function pickStrictLocalizedText(
  entry: LocalizedText | string | null | undefined,
  lang: string = "kn",
): string {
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

export function pickStrictStationLabel(station: Partial<StationMeta> | null | undefined, lang: string = "kn"): string {
  if (!station) return "";
  const key = normalizeUiLang(lang);
  if (key === "kn") {
    return filterStrictText(station.name_kn || "", "kn") || station.name || station.id || "";
  }
  return filterStrictText(station.name || station.id || "", "en") || station.id || "";
}

function extractFirstGrapheme(text: string, lang: string = "kn"): string {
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

export function pickStrictCityInitial(station: Partial<StationMeta> | null | undefined, lang: string = "kn"): string {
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

export type TagTranslationsMap = Record<string, { kn?: string; en?: string }>;

function findTagTranslation(tag: string, tagTranslations?: TagTranslationsMap | null) {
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

export function resolveStrictTagLabel(
  canonicalTag: string,
  lang: string = "kn",
  tagTranslations: TagTranslationsMap = {},
): string | null {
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

export interface TagDescriptor {
  canonical: string;
  label: string;
}

export function filterStrictTagDescriptors(
  tags: string[] | null | undefined,
  lang: string = "kn",
  tagTranslations: TagTranslationsMap = {},
): TagDescriptor[] {
  if (!Array.isArray(tags)) return [];
  const out: TagDescriptor[] = [];
  for (const tag of tags) {
    const canonical = String(tag || "").trim();
    const label = resolveStrictTagLabel(canonical, lang, tagTranslations);
    if (label) {
      out.push({ canonical, label });
    }
  }
  return out;
}

export function resolveStrictTopicLabel(
  topic: { id?: string; label?: string; label_kn?: string } | null | undefined,
  lang: string = "kn",
): string {
  if (!topic || typeof topic !== "object") return "";
  const key = normalizeUiLang(lang);
  if (key === "kn") {
    return filterStrictText(topic.label_kn || "", "kn");
  }
  return filterStrictText(topic.label || topic.id || "", "en");
}
