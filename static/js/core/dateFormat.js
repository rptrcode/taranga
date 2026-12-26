/**
 * Shared domain-agnostic date & locale formatting helpers.
 *
 * Canonical ISO `YYYY-MM-DD` strings remain the source of truth for Record/Session state;
 * these helpers produce localized Screen State labels (no year in short UI dates).
 */

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

const SHORT_DATE_FORMATTERS = {
  en: new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }),
  kn: new Intl.DateTimeFormat("kn-IN", { day: "numeric", month: "short", timeZone: "UTC" }),
};

const SHORT_MONTH_FORMATTERS = {
  en: new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" }),
  kn: new Intl.DateTimeFormat("kn-IN", { month: "short", timeZone: "UTC" }),
};

const CALENDAR_MONTH_FORMATTERS = {
  en: new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }),
  kn: new Intl.DateTimeFormat("kn-IN", { month: "long", year: "numeric", timeZone: "UTC" }),
};

const WEEKDAY_FORMATTERS = {
  en: new Intl.DateTimeFormat("en-GB", { weekday: "short", timeZone: "UTC" }),
  kn: new Intl.DateTimeFormat("kn-IN", { weekday: "short", timeZone: "UTC" }),
};

/**
 * Normalize setting or language string ("kannada" | "kn" | "english" | "en") to "kn" or "en".
 * @param {string | null | undefined} value
 * @returns {"kn" | "en"}
 */
export function normalizeUiLang(value) {
  const raw = String(value || "").trim().toLowerCase();
  if (raw === "english" || raw === "en") return "en";
  return "kn";
}

/**
 * Format an ISO `YYYY-MM-DD` date into a localized short date without year
 * (e.g., "20 Dec" in English, "20 ಡಿಸೆಂ" in Kannada).
 * @param {string | null | undefined} isoDate
 * @param {string} [lang="kn"]
 * @returns {string}
 */
export function formatShortDate(isoDate, lang = "kn") {
  const raw = String(isoDate || "").trim();
  const match = raw.match(ISO_DATE_RE);
  if (!match) return raw;
  const year = Number(match[1]);
  const month = Number(match[2]) - 1;
  const day = Number(match[3]);
  const dt = new Date(Date.UTC(year, month, day));
  if (Number.isNaN(dt.getTime())) return raw;
  const key = normalizeUiLang(lang);
  try {
    return SHORT_DATE_FORMATTERS[key].format(dt);
  } catch {
    return raw;
  }
}

/**
 * Format an ISO `YYYY-MM-DD` date into a localized short month only
 * (e.g., "Dec" in English, "ಡಿಸೆಂ" in Kannada) for compact pills paired with a day icon.
 * @param {string | null | undefined} isoDate
 * @param {string} [lang="kn"]
 * @returns {string}
 */
export function formatShortMonth(isoDate, lang = "kn") {
  const raw = String(isoDate || "").trim();
  const match = raw.match(ISO_DATE_RE);
  if (!match) return "";
  const year = Number(match[1]);
  const month = Number(match[2]) - 1;
  const day = Number(match[3]);
  const dt = new Date(Date.UTC(year, month, day));
  if (Number.isNaN(dt.getTime())) return "";
  const key = normalizeUiLang(lang);
  try {
    return SHORT_MONTH_FORMATTERS[key].format(dt);
  } catch {
    return "";
  }
}

/**
 * Format a calendar month heading (e.g., "December 2026" or "ಡಿಸೆಂಬರ್ 2026").
 * @param {number} year
 * @param {number} monthZeroIndexed
 * @param {string} [lang="kn"]
 * @returns {string}
 */
export function formatCalendarMonth(year, monthZeroIndexed, lang = "kn") {
  const dt = new Date(Date.UTC(year, monthZeroIndexed, 1));
  if (Number.isNaN(dt.getTime())) return "";
  const key = normalizeUiLang(lang);
  try {
    return CALENDAR_MONTH_FORMATTERS[key].format(dt);
  } catch {
    return `${year}-${String(monthZeroIndexed + 1).padStart(2, "0")}`;
  }
}

/**
 * Return localized 7-element short weekday headers starting on Sunday.
 * @param {string} [lang="kn"]
 * @returns {string[]}
 */
export function getWeekdayShortLabels(lang = "kn") {
  const key = normalizeUiLang(lang);
  const fmt = WEEKDAY_FORMATTERS[key];
  // 2026-01-04 is a Sunday in UTC.
  const labels = [];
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
