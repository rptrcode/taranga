/**
 * Shared domain-agnostic date & locale formatting helpers.
 */

import type { UiLang } from "./types";

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

const SHORT_DATE_FORMATTERS: Record<UiLang, Intl.DateTimeFormat> = {
  en: new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }),
  kn: new Intl.DateTimeFormat("kn-IN", { day: "numeric", month: "short", timeZone: "UTC" }),
};

const SHORT_MONTH_FORMATTERS: Record<UiLang, Intl.DateTimeFormat> = {
  en: new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" }),
  kn: new Intl.DateTimeFormat("kn-IN", { month: "short", timeZone: "UTC" }),
};

const CALENDAR_MONTH_FORMATTERS: Record<UiLang, Intl.DateTimeFormat> = {
  en: new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }),
  kn: new Intl.DateTimeFormat("kn-IN", { month: "long", year: "numeric", timeZone: "UTC" }),
};

const WEEKDAY_FORMATTERS: Record<UiLang, Intl.DateTimeFormat> = {
  en: new Intl.DateTimeFormat("en-GB", { weekday: "short", timeZone: "UTC" }),
  kn: new Intl.DateTimeFormat("kn-IN", { weekday: "short", timeZone: "UTC" }),
};

export function normalizeUiLang(value: string | null | undefined): UiLang {
  const raw = String(value || "").trim().toLowerCase();
  if (raw === "english" || raw === "en") return "en";
  return "kn";
}

export function formatShortDate(isoDate: string | null | undefined, lang: string = "kn"): string {
  const raw = String(isoDate || "").trim();
  const match = raw.match(ISO_DATE_RE);
  if (!match) return raw;
  const dt = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  if (Number.isNaN(dt.getTime())) return raw;
  const key = normalizeUiLang(lang);
  try {
    return SHORT_DATE_FORMATTERS[key].format(dt);
  } catch {
    return raw;
  }
}

export function formatShortMonth(isoDate: string | null | undefined, lang: string = "kn"): string {
  const raw = String(isoDate || "").trim();
  const match = raw.match(ISO_DATE_RE);
  if (!match) return "";
  const dt = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  if (Number.isNaN(dt.getTime())) return "";
  const key = normalizeUiLang(lang);
  try {
    return SHORT_MONTH_FORMATTERS[key].format(dt);
  } catch {
    return "";
  }
}

export function formatCalendarMonth(year: number, monthZeroIndexed: number, lang: string = "kn"): string {
  const dt = new Date(Date.UTC(year, monthZeroIndexed, 1));
  if (Number.isNaN(dt.getTime())) return "";
  const key = normalizeUiLang(lang);
  try {
    return CALENDAR_MONTH_FORMATTERS[key].format(dt);
  } catch {
    return `${year}-${String(monthZeroIndexed + 1).padStart(2, "0")}`;
  }
}

export function getWeekdayShortLabels(lang: string = "kn"): string[] {
  const key = normalizeUiLang(lang);
  const fmt = WEEKDAY_FORMATTERS[key];
  const labels: string[] = [];
  for (let i = 0; i < 7; i += 1) {
    const dt = new Date(Date.UTC(2026, 0, 4 + i));
    try {
      labels.push(fmt.format(dt));
    } catch {
      labels.push(["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"][i]);
    }
  }
  return labels;
}

export function getTodayIstIso(): string {
  const now = new Date();
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  const y = parts.find((p) => p.type === "year")?.value || "2026";
  const m = parts.find((p) => p.type === "month")?.value || "01";
  const d = parts.find((p) => p.type === "day")?.value || "01";
  return `${y}-${m}-${d}`;
}

export function getCurrentIstHHMM(): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(new Date());
  const hh = parts.find((p) => p.type === "hour")?.value || "00";
  const mm = parts.find((p) => p.type === "minute")?.value || "00";
  return `${hh}:${mm}`;
}

export function formatClockSeconds(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) {
    return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${m}:${String(s).padStart(2, "0")}`;
}
