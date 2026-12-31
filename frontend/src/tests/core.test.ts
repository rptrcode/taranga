import { describe, expect, it } from "vitest";
import { formatClockSeconds, formatShortDate, normalizeUiLang } from "../core/dateFormat";
import { buildDeepLinkUrl, parseDeepLinkParams } from "../core/deepLinks";
import { filterStrictTagDescriptors, filterStrictText, pickStrictLocalizedText } from "../core/langFilter";
import { resolveProgramCardTextParts, truncateText } from "../core/uiHelpers";
import { filterScheduleSlotsForDisplay } from "../modules/schedules/schedulesStore";
import {
  buildArchiveUrl,
  buildTaggedDownloadUrl,
  computeProgramStartSeekSeconds,
  formatBroadcastClockTime,
  usePlayerStore,
} from "../modules/player/playerStore";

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

  it("uses concise localized headings and separate subheadings for program cards", () => {
    expect(
      resolveProgramCardTextParts(
        {
          heading: { kn: "ಕುಟುಂಬ ಆರೋಗ್ಯ", en: "Family Health" },
          subheading: { kn: "ಆರೋಗ್ಯದ ಕುರಿತು ವಿವರ", en: "A detailed program about family health" },
          programKn: "ದೀರ್ಘ ಪೂರ್ಣ ಕಾರ್ಯಕ್ರಮದ ವಿವರಣೆ",
          programEn: "Long full program description",
          slotTime: "10:00",
        },
        "en",
      ),
    ).toEqual({ title: "Family Health", subheading: "A detailed program about family health" });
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

  it("shows unrecorded future schedule slots while keeping past guest slots hidden", () => {
    const slots = [
      { time: "08:00", program_en: "Recorded", archive_files: ["recorded.m4a"] },
      { time: "09:00", program_en: "Past unrecorded", archive_files: [] },
      { time: "11:00", program_en: "Upcoming unrecorded", archive_files: [] },
    ];
    expect(
      filterScheduleSlotsForDisplay(slots, {
        isAdmin: false,
        date: "2026-12-29",
        today: "2026-12-29",
        now: "10:00",
      }).map((slot) => slot.program_en),
    ).toEqual(["Recorded", "Upcoming unrecorded"]);
    expect(
      filterScheduleSlotsForDisplay(slots, {
        isAdmin: false,
        date: "2026-12-30",
        today: "2026-12-29",
        now: "10:00",
      }),
    ).toHaveLength(3);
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
    usePlayerStore.getState().cyclePlaybackRate([0.8, 0.9, 1, 1.15, 1.25, 1.5]);
    expect(usePlayerStore.getState().playbackRate).toBe(1.5);
    usePlayerStore.getState().cyclePlaybackRate([0.8, 0.9, 1, 1.15, 1.25, 1.5]);
    expect(usePlayerStore.getState().playbackRate).toBe(0.8);
    usePlayerStore.getState().setPlaybackRate(1);
  });

  it("computes program start seek offsets from recording filenames", () => {
    expect(computeProgramStartSeekSeconds("12:05", "Week52/281226_Monday/AIR_Dharwad/1200_281226_60m.m4a")).toBe(300);
    expect(computeProgramStartSeekSeconds("12:35", "Week52/281226_Monday/AIR_Dharwad/1200_281226_60m.m4a")).toBe(2100);
    expect(computeProgramStartSeekSeconds("06:00", "Week51/201226_Sunday/AIR_Mysuru/0558_201226.m4a")).toBe(120);
    expect(computeProgramStartSeekSeconds("12:00", "Week52/281226_Monday/AIR_Dharwad/1200_281226_60m.m4a")).toBe(0);
    expect(computeProgramStartSeekSeconds("18:00", "Week52/281226_Monday/AIR_Dharwad/1200_281226_60m.m4a")).toBe(0);
  });

  it("formats current playback position as broadcast wall-clock time (HH:MM:SS)", () => {
    // 06:35 program inside 06:00 recording -> initial offset 35:00 -> 06:35:00, then progresses
    expect(formatBroadcastClockTime("06:35", "Week53/281226_Monday/AIR_Mysuru/0600_281226_60m.m4a", 2100)).toBe(
      "06:35:00",
    );
    expect(formatBroadcastClockTime("06:35", "Week53/281226_Monday/AIR_Mysuru/0600_281226_60m.m4a", 2142)).toBe(
      "06:35:42",
    );
    // 10:30 program inside 10:30 recording -> starts at 10:30:00 and progresses
    expect(formatBroadcastClockTime("10:30", "Week53/281226_Monday/AIR_Mysuru/1030_281226_30m.m4a", 0)).toBe(
      "10:30:00",
    );
    expect(formatBroadcastClockTime("10:30", "Week53/281226_Monday/AIR_Mysuru/1030_281226_30m.m4a", 95)).toBe(
      "10:31:35",
    );
    // Multi-clip continuation into 11:00 chunk
    expect(formatBroadcastClockTime("10:30", "Week53/281226_Monday/AIR_Mysuru/1100_281226_60m.m4a", 15)).toBe(
      "11:00:15",
    );
    // Midnight wrap
    expect(formatBroadcastClockTime("23:55", "Week53/281226_Monday/AIR_Mysuru/2330_281226_60m.m4a", 1805)).toBe(
      "00:00:05",
    );
    // Non-HHMM filename falls back to slotTime + offset
    expect(formatBroadcastClockTime("06:30", "AIR_Mysuru/2026-12-20/06-30.m4a", 65)).toBe("06:31:05");
  });
});
