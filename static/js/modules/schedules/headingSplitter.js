/**
 * Non-destructive program heading and subheading splitter backed by /api/program-catalog.
 *
 * Preserves original broadcast text for search and tagging while rendering a prominent
 * show heading above episode, sponsor, guest, or host details.
 */

const ABBREVIATION_RE =
  /(?:\b(?:Dr|Prof|Mr|Mrs|Ms|St|Sri|Smt|Km|[A-Z])|ಡಾ|ಪ್ರೊ|ಶ್ರೀ|ಶ್ರೀಮತಿ|ಎನ್|ಕೆ|ಎಸ್|ಆರ್|ಬಿ|ಎಂ|ಟಿ|ಡಿ|ಜಿ|ಎಚ್)$/i;

function escapeRegExp(str) {
  return String(str || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function isHeadingWordChar(ch) {
  return Boolean(ch && /[A-Za-z0-9\u0C80-\u0CFF\u200c\u200d]/.test(ch));
}

function cleanHeadingPart(value) {
  return String(value || "")
    .trim()
    .replace(/^['"‘“]+|['"’”]+$/g, "")
    .replace(/[,.;:\-–—]+$/g, "")
    .trim();
}

function cleanSubheadingPart(value) {
  return String(value || "")
    .replace(/^[\s,:;.\-–—'’"”]+/, "")
    .trim();
}

export function parseClockToMinutes(timeStr) {
  const match = String(timeStr || "").trim().match(/^(\d{1,2}):(\d{2})(?::\d{2})?$/);
  if (!match) return null;
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (hours < 0 || hours > 23 || minutes < 0 || minutes > 59) return null;
  return hours * 60 + minutes;
}

function weekdayNameForDate(dateStr) {
  const match = String(dateStr || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return "";
  const dt = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return new Intl.DateTimeFormat("en-US", { weekday: "long", timeZone: "UTC" }).format(dt);
}

function buildFlexCandidateRegex(candidate, isKn) {
  const cleaned = String(candidate || "").replace(/[\u200b\u200c\u200d\ufeff]/g, "").trim();
  const tokens = cleaned.split(/\s+/).filter(Boolean).map(escapeRegExp);
  if (!tokens.length) return null;
  const body = tokens.join("[\\s\\u200b\\u200c\\u200d\\ufeff-]+");
  const suffix = isKn ? "(?:ದಲ್ಲಿ|ಯಲ್ಲಿ|ಲ್ಲಿ|ದ|ಗಳ|ವನ್ನು|ವನ್ನ)?" : "";
  return new RegExp(body + suffix, isKn ? "" : "i");
}

export class ProgramHeadingSplitter {
  /**
   * @param {{
   *   getTitleOverride?: (stationId: string, dateStr: string, slotTime: string) => ({ knHeading?: string, knSubheading?: string } | null),
   *   getRegularProgram?: (stationId: string, dateStr: string, slotTime: string) => (Record<string, string> | null),
   * }} [hooks]
   */
  constructor(hooks = {}) {
    this.catalog = { stations: {}, headings: [] };
    this.commonHeadings = [];
    this.extraEnglishHeadings = [];
    this.carouselTopics = [];
    this.maxHeadingChars = 50;
    this.getTitleOverride = hooks.getTitleOverride || (() => null);
    this.getRegularProgram = hooks.getRegularProgram || (() => null);
  }

  setCatalog(data) {
    if (!data || typeof data !== "object") return;
    this.catalog = {
      stations: data.stations || {},
      headings: Array.isArray(data.headings) ? data.headings : [],
    };
    this.commonHeadings = Object.entries(data.common_program_headings || {}).flatMap(
      ([heading, aliases]) =>
        [heading, ...(Array.isArray(aliases) ? aliases : [])]
          .filter((spelling) => typeof spelling === "string")
          .map((spelling) => ({ heading, pattern: buildFlexCandidateRegex(spelling, true) }))
          .filter((entry) => entry.pattern),
    );
    this.extraEnglishHeadings = Array.isArray(data.extra_english_headings)
      ? data.extra_english_headings.filter((h) => typeof h === "string" && h.trim())
      : [];
    this.carouselTopics = Array.isArray(data.carousel_topics) ? data.carousel_topics : [];
    const maxChars = Number(data.max_heading_chars);
    if (Number.isFinite(maxChars) && maxChars >= 20 && maxChars <= 120) {
      this.maxHeadingChars = Math.round(maxChars);
    }
  }

  split(rawText, lang = "kn", ctx = null, ignoreTitleOverride = false) {
    const text = String(rawText || "").trim();
    const stationId = ctx?.stationId || ctx?.station_id || "";
    const dateStr = ctx?.dateStr || ctx?.schedule_date || "";
    const slotTime = ctx?.slotTime || ctx?.slot_time || ctx?.time || "";

    if (!ignoreTitleOverride && lang === "kn" && ctx) {
      const override = this.getTitleOverride(stationId, dateStr, slotTime);
      if (override && (override.knHeading || override.knSubheading)) {
        const original = this.split(rawText, lang, ctx, true);
        return {
          heading: override.knHeading || original.heading,
          subheading: override.knSubheading || original.subheading,
        };
      }
    }

    const saved = ctx?.regularProgram || this.getRegularProgram(stationId, dateStr, slotTime);
    if (!ctx?.originalTitle && saved && text && saved[lang] === text) {
      const [heading, ...details] = text.split("\n");
      return { heading, subheading: details.join(" ") };
    }

    const explicitParts = text.split(/\r?\n/);
    if (explicitParts.length > 1) {
      const heading = cleanHeadingPart(explicitParts.shift());
      const subheading = cleanSubheadingPart(explicitParts.join(" "));
      if (heading) return { heading, subheading };
    }

    if (lang === "kn") {
      const common = this._splitCommonHeading(text);
      if (common) return common;
    }

    if (!text || text.length < 18) {
      return { heading: text, subheading: "" };
    }

    // Tier 1: Leading quoted show title.
    const leadQuote = text.match(/^['"‘“]([^'"’”]{2,65})['"’”]\s*[,.:;—–-]?\s+(.{8,})$/);
    if (leadQuote) {
      const heading = cleanHeadingPart(leadQuote[1]);
      const subheading = cleanSubheadingPart(leadQuote[2]);
      if (heading && subheading) return { heading, subheading };
    }

    // Tier 2: Known recurring show names from config/stations.yaml respecting word boundaries.
    const isKn = lang === "kn";
    for (const candidate of this._collectCandidates(isKn, stationId, dateStr, slotTime)) {
      const re = buildFlexCandidateRegex(candidate, isKn);
      if (!re) continue;
      const match = re.exec(text);
      if (!match || match.index > 65) continue;
      const idx = match.index;
      const endIdx = idx + match[0].length;
      if (idx > 0 && isHeadingWordChar(text[idx - 1])) continue;
      if (endIdx < text.length && isHeadingWordChar(text[endIdx])) continue;

      const heading = cleanHeadingPart(candidate);
      const rest = cleanSubheadingPart(text.slice(endIdx).replace(/^\s*['"’”]+/, ""));
      if (rest.length < 8) continue;
      if (idx === 0) return { heading, subheading: rest };
      const prefix = cleanHeadingPart(text.slice(0, idx).replace(/['"‘“]+\s*$/, ""));
      return { heading, subheading: prefix ? `${prefix} · ${rest}` : rest };
    }

    // Tier 3a: Quoted show name near the start.
    const nearQuote = text.match(/^(.{2,55}?)\s+['"‘“]([^'"’”]{3,55})['"’”]\s*[,.:;—–-]?\s*(.{10,})$/);
    if (nearQuote) {
      const prefix = cleanHeadingPart(nearQuote[1]);
      const heading = cleanHeadingPart(nearQuote[2]);
      const rest = cleanSubheadingPart(nearQuote[3]);
      if (heading && rest) {
        return { heading, subheading: prefix ? `${prefix} · ${rest}` : rest };
      }
    }

    // Tier 3b: Kannada structural program marker near the start.
    if (isKn) {
      const knStruct = text.match(/^([^\n.]{3,45}?)\s+(ಕಾರ್ಯಕ್ರಮದಲ್ಲಿ|ಕಾರ್ಯಕ್ರಮ\s+ಸರಣಿ)\s*[.:,-]?\s+(.{10,})$/);
      if (knStruct) {
        const heading = cleanHeadingPart(knStruct[1]);
        const marker = knStruct[2].trim();
        const rest = cleanSubheadingPart(knStruct[3]);
        if (heading && rest) {
          return {
            heading,
            subheading: marker === "ಕಾರ್ಯಕ್ರಮದಲ್ಲಿ" ? rest : cleanSubheadingPart(`${marker} ${rest}`),
          };
        }
      }
    }

    // Tier 4: Colon/dash divider or clean opening sentence (avoiding Dr./Prof./ಡಾ. splits).
    const colonSplit = text.match(/^(.{3,55}?)\s*(?::|—|–|\s-\s)\s*(.{12,})$/);
    if (colonSplit) {
      const heading = cleanHeadingPart(colonSplit[1]);
      const subheading = cleanSubheadingPart(colonSplit[2]);
      if (heading && subheading && heading.split(/\s+/).length <= 7) {
        return { heading, subheading };
      }
    }

    const dotSplit = text.match(/^([^.]{3,52})\.\s+(.{15,})$/);
    if (dotSplit) {
      const rawHead = dotSplit[1].trim();
      if (rawHead.split(/\s+/).length <= 6 && !ABBREVIATION_RE.test(rawHead)) {
        const heading = cleanHeadingPart(rawHead);
        const subheading = cleanSubheadingPart(dotSplit[2]);
        if (heading && subheading) return { heading, subheading };
      }
    }

    if (text.length > this.maxHeadingChars) {
      const fallback = this._fallbackLongTitle(text, isKn, stationId, dateStr, slotTime);
      if (fallback) return fallback;
    }

    return { heading: text, subheading: "" };
  }

  _fallbackLongTitle(text, isKn, stationId, dateStr, slotTime) {
    // Fallback 1: Full-string Regular Programs / catalog candidate match (no 65-char index cap).
    for (const candidate of this._collectCandidates(isKn, stationId, dateStr, slotTime)) {
      const re = buildFlexCandidateRegex(candidate, isKn);
      if (!re) continue;
      const match = re.exec(text);
      if (!match) continue;
      const idx = match.index;
      const endIdx = idx + match[0].length;
      if (idx > 0 && isHeadingWordChar(text[idx - 1])) continue;
      if (endIdx < text.length && isHeadingWordChar(text[endIdx])) continue;

      const heading = cleanHeadingPart(candidate);
      const prefix = cleanHeadingPart(text.slice(0, idx).replace(/['"‘“]+\s*$/, ""));
      const rest = cleanSubheadingPart(text.slice(endIdx).replace(/^\s*['"’”]+/, ""));
      const subheading = [prefix, rest].filter(Boolean).join(" · ") || text;
      if (heading) return { heading, subheading };
    }

    // Fallback 2: Carousel Topics keyword match (word-boundary checked).
    for (const topic of this.carouselTopics) {
      if (!topic || !Array.isArray(topic.keywords) || !topic.keywords.length) continue;
      const label = cleanHeadingPart(isKn ? topic.label_kn || "" : topic.label || "");
      if (!label) continue;
      for (const kw of topic.keywords) {
        const re = buildFlexCandidateRegex(kw, /[\u0C80-\u0CFF]/.test(String(kw || "")));
        if (!re) continue;
        const match = re.exec(text);
        if (!match) continue;
        const idx = match.index;
        const endIdx = idx + match[0].length;
        if (idx > 0 && isHeadingWordChar(text[idx - 1])) continue;
        if (endIdx < text.length && isHeadingWordChar(text[endIdx])) continue;
        return { heading: label, subheading: text, matchedTopicId: topic.id || "" };
      }
    }

    return null;
  }

  _splitCommonHeading(text) {
    // Strip invisible joiners that transcripts sometimes insert inside identical spellings.
    const normalized = text.replace(/[\u200b\u200c\u200d\ufeff]/g, "");
    let best = null;
    for (const { heading, pattern } of this.commonHeadings) {
      const match = pattern.exec(normalized);
      if (!match || match.index > 65) continue;
      const start = match.index;
      const end = start + match[0].length;
      if (isHeadingWordChar(normalized[start - 1]) || isHeadingWordChar(normalized[end])) continue;
      if (!best || start < best.start || (start === best.start && end > best.end)) {
        best = { heading, start, end };
      }
    }
    if (!best) return null;
    const prefix = cleanHeadingPart(normalized.slice(0, best.start));
    const rest = cleanSubheadingPart(normalized.slice(best.end));
    return { heading: best.heading, subheading: [prefix, rest].filter(Boolean).join(" · ") };
  }

  _collectCandidates(isKn, stationId, dateStr, slotTime) {
    const seen = new Set();
    const prioritized = [];
    const rest = [];
    const minLen = isKn ? 3 : 4;

    const add = (val, bucket) => {
      const v = String(val || "").trim();
      if (!v || v.length < minLen) return;
      const key = v.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      bucket.push(v);
    };

    const stCat = stationId ? this.catalog.stations?.[stationId] : null;
    const slotMin = parseClockToMinutes(slotTime);
    const weekday = dateStr ? weekdayNameForDate(dateStr) : "";

    if (stCat && slotMin !== null) {
      if (weekday) {
        for (const ws of stCat.weekly_slots || []) {
          if (ws.weekday === weekday && typeof ws.time_min === "number" && Math.abs(ws.time_min - slotMin) <= 20) {
            add(isKn ? ws.kn : ws.en, prioritized);
          }
        }
      }
      for (const ds of stCat.regular_slots || []) {
        if (typeof ds.time_min === "number" && Math.abs(ds.time_min - slotMin) <= 20) {
          add(isKn ? ds.kn : ds.en, prioritized);
        }
      }
    }

    if (stCat) {
      for (const ws of stCat.weekly_slots || []) add(isKn ? ws.kn : ws.en, rest);
      for (const ds of stCat.regular_slots || []) add(isKn ? ds.kn : ds.en, rest);
    }
    for (const h of this.catalog.headings || []) {
      add(isKn ? h.kn : h.en, rest);
    }
    if (!isKn) {
      for (const heading of this.extraEnglishHeadings) add(heading, rest);
    }

    rest.sort((a, b) => b.length - a.length);
    return [...prioritized, ...rest];
  }
}
