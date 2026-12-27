import { describe, expect, it } from "vitest";
import { formatClockSeconds, formatShortDate, normalizeUiLang } from "../core/dateFormat";
import { buildDeepLinkUrl, parseDeepLinkParams } from "../core/deepLinks";
import { filterStrictTagDescriptors, filterStrictText, pickStrictLocalizedText } from "../core/langFilter";
import { truncateText } from "../core/uiHelpers";
import { buildArchiveUrl, buildTaggedDownloadUrl, usePlayerStore } from "../modules/player/playerStore";

describe("core utilities", () => {
  it("normalizes UI language and formats short dates", () => {
    expect(normalizeUiLang("english")).toBe("en");
    expect(normalizeUiLang("kannada")).toBe("kn");
    expect(formatShortDate("2026-12-20", "en")).toContain("Dec");
    expect(formatClockSeconds(125)).toBe("2:05");
    expect(formatClockSeconds(3661)).toBe("1:01:01");
  });

  it("enforces strict script separation in langFilter", () => {
    expect(filterStrictText("English Only", "kn")).toBe("");
    expect(filterStrictText("ಕನ್ನಡ", "en")).toBe("");
    expect(pickStrictLocalizedText({ kn: "ಭಕ್ತಿಗೀತೆ", en: "Devotional" }, "kn")).toBe("ಭಕ್ತಿಗೀತೆ");
    expect(pickStrictLocalizedText({ kn: "ಭಕ್ತಿಗೀತೆ", en: "Devotional" }, "en")).toBe("Devotional");
    const tags = filterStrictTagDescriptors(["Bhakti", "ಸಂಗೀತ"], "kn", {
      Bhakti: { kn: "ಭಕ್ತಿ", en: "Bhakti" },
    });
    expect(tags).toEqual([
      { canonical: "Bhakti", label: "ಭಕ್ತಿ" },
      { canonical: "ಸಂಗೀತ", label: "ಸಂಗೀತ" },
    ]);
  });

  it("parses and builds deep link URLs", () => {
    const parsed = parseDeepLinkParams("?station=AIR_Mysuru&date=2026-12-20&time=6:30");
    expect(parsed).toEqual({ station: "AIR_Mysuru", date: "2026-12-20", time: "06:30" });
    expect(buildDeepLinkUrl({ stationId: "AIR_Mysuru", date: "2026-12-20", time: "06:30", origin: "http://localhost:8069" })).toBe(
      "http://localhost:8069/?station=AIR_Mysuru&date=2026-12-20&time=06%3A30",
    );
  });

  it("truncates long card text cleanly", () => {
    const res = truncateText("One two three four five six seven", 18);
    expect(res.truncated).toBe(true);
    expect(res.text.endsWith("…")).toBe(true);
  });

  it("builds archive stream and tagged download URLs and manages playback rate", () => {
    expect(buildArchiveUrl("AIR_Mysuru/2026-12-20/06-00.m4a")).toBe("/archive/AIR_Mysuru/2026-12-20/06-00.m4a");
    expect(
      buildTaggedDownloadUrl({
        relPath: "AIR_Mysuru/06-00.m4a",
        stationId: "AIR_Mysuru",
        date: "2026-12-20",
        lang: "kn",
      }),
    ).toContain("/archive/download/AIR_Mysuru/06-00.m4a?");

    usePlayerStore.getState().setPlaybackRate(1.25);
    expect(usePlayerStore.getState().playbackRate).toBe(1.25);
    usePlayerStore.getState().setPlaybackRate(1);
  });
});
