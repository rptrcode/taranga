/**
 * Shared card title/subheading truncation and UI string helpers.
 */

import { normalizeUiLang } from "./dateFormat";
import type { CarouselTopic, LocalizedText, SettingsMap, UiLang } from "./types";
import { pickStrictLocalizedText, resolveStrictTopicLabel } from "./langFilter";

export interface CardTextLimits {
  titleMaxChars: number;
  subheadingMaxChars: number;
  titleMaxLines: number;
  subheadingMaxLines: number;
}

export const DEFAULT_CARD_TEXT_LIMITS: CardTextLimits = {
  titleMaxChars: 60,
  subheadingMaxChars: 140,
  titleMaxLines: 2,
  subheadingMaxLines: 3,
};

function parseClampedInt(raw: unknown, fallback: number, min: number, max: number): number {
  const num = Number.parseInt(String(raw ?? ""), 10);
  if (!Number.isFinite(num)) return fallback;
  return Math.min(max, Math.max(min, num));
}

export function parseCardTextLimits(settings?: SettingsMap | null): CardTextLimits {
  const s = settings && typeof settings === "object" ? settings : {};
  return {
    titleMaxChars: parseClampedInt(s.card_title_max_chars, DEFAULT_CARD_TEXT_LIMITS.titleMaxChars, 20, 200),
    subheadingMaxChars: parseClampedInt(
      s.card_subheading_max_chars,
      DEFAULT_CARD_TEXT_LIMITS.subheadingMaxChars,
      40,
      500,
    ),
    titleMaxLines: parseClampedInt(s.card_title_max_lines, DEFAULT_CARD_TEXT_LIMITS.titleMaxLines, 1, 6),
    subheadingMaxLines: parseClampedInt(
      s.card_subheading_max_lines,
      DEFAULT_CARD_TEXT_LIMITS.subheadingMaxLines,
      1,
      10,
    ),
  };
}

export function truncateText(text: string, maxChars: number): { text: string; full: string; truncated: boolean } {
  const full = String(text || "").trim();
  const limit = Number.isFinite(maxChars) && maxChars > 1 ? Math.floor(maxChars) : 0;
  if (!full || !limit || full.length <= limit) {
    return { text: full, full, truncated: false };
  }
  let slice = full.slice(0, limit - 1);
  const lastSpace = slice.lastIndexOf(" ");
  if (lastSpace >= Math.floor(limit * 0.6)) {
    slice = slice.slice(0, lastSpace);
  }
  const clean = slice.replace(/[\s,.;:\-–—]+$/u, "").trimEnd();
  return { text: `${clean || full.slice(0, limit - 1).trimEnd()}…`, full, truncated: true };
}

export function resolveProgramCardTextParts(
  source: {
    heading?: LocalizedText;
    subheading?: LocalizedText;
    program?: LocalizedText | string;
    programKn?: string;
    programEn?: string;
    programRom?: string;
    slotTime?: string;
  },
  lang: UiLang,
): { title: string; subheading: string } {
  const programText =
    pickStrictLocalizedText(source.program, lang) ||
    (lang === "kn" ? source.programKn || source.programEn : source.programEn || source.programKn) ||
    source.programRom ||
    "";
  const explicitHeading = pickStrictLocalizedText(source.heading, lang);
  const explicitSubheading = pickStrictLocalizedText(source.subheading, lang);
  const [inlineHeading = "", ...inlineSubheading] = programText.split("\n");
  const title = explicitHeading || inlineHeading.trim() || source.slotTime || "";
  const subheading = explicitSubheading || inlineSubheading.join("\n").trim();
  return { title, subheading: subheading === title ? "" : subheading };
}

export function translateUi(
  uiStrings: Record<string, Record<string, string | undefined>> | null | undefined,
  key: string,
  lang: string = "kn",
  fallback: string = "",
): string {
  const norm = normalizeUiLang(lang);
  if (uiStrings && typeof uiStrings === "object") {
    // Primary API shape from /api/program-catalog: { kn: { key: "..." }, en: { key: "..." } }
    const langBucket = uiStrings[norm];
    if (langBucket && typeof langBucket === "object" && typeof langBucket[key] === "string" && langBucket[key]) {
      return langBucket[key] as string;
    }
    const enBucket = uiStrings.en;
    if (enBucket && typeof enBucket === "object" && typeof enBucket[key] === "string" && enBucket[key]) {
      return enBucket[key] as string;
    }
    // Legacy/test key-first shape: { key: { kn: "...", en: "..." } }
    const entry = uiStrings[key];
    if (entry && typeof entry === "object") {
      const val = entry[norm] || entry.en || entry.kn;
      if (val) return val;
    }
  }
  return fallback || key;
}

export interface ResolvedCarouselTopic extends CarouselTopic {
  displayLabel: string;
}

export function resolveCarouselTopic(
  sources: Record<string, unknown> | null | undefined,
  carouselTopics: CarouselTopic[] | null | undefined,
  lang: string = "kn",
): ResolvedCarouselTopic | null {
  if (!Array.isArray(carouselTopics) || !carouselTopics.length) return null;
  const parts: string[] = [];
  const push = (val: unknown) => {
    if (typeof val === "string" && val.trim()) parts.push(val.trim());
  };
  if (sources) {
    push(sources.heading);
    push(sources.subheading);
    push(sources.title);
    push(sources.program_kn);
    push(sources.program_en);
    push(sources.program_rom);
    const prog = sources.program as Record<string, unknown> | string | undefined;
    if (typeof prog === "string") push(prog);
    else if (prog && typeof prog === "object") {
      push(prog.kn);
      push(prog.en);
      push(prog.rom);
    }
    if (Array.isArray(sources.tags)) {
      for (const t of sources.tags) {
        if (typeof t === "string") push(t);
        else if (t && typeof t === "object") {
          push((t as Record<string, unknown>).canonical);
          push((t as Record<string, unknown>).label);
        }
      }
    }
  }
  const haystack = parts.join(" ").toLowerCase();
  let fallback: CarouselTopic | null = null;
  for (const topic of carouselTopics) {
    if (!topic?.id) continue;
    if (topic.id === "default") {
      fallback = topic;
      continue;
    }
    const keywords = Array.isArray(topic.keywords) ? topic.keywords : [];
    if (keywords.some((kw) => kw && haystack.includes(String(kw).toLowerCase()))) {
      return { ...topic, displayLabel: resolveStrictTopicLabel(topic, lang) };
    }
  }
  if (!fallback) return null;
  return { ...fallback, displayLabel: resolveStrictTopicLabel(fallback, lang) };
}
