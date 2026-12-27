import React, { useState } from "react";
import { buildDeepLinkUrl, shareOrCopyDeepLink } from "../../core/deepLinks";
import { formatShortDate, getCurrentIstHHMM, getTodayIstIso } from "../../core/dateFormat";
import { filterStrictTagDescriptors, pickStrictLocalizedText } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import { parseCardTextLimits, resolveCarouselTopic, translateUi, truncateText } from "../../core/uiHelpers";
import type { ScheduleSlot } from "../../core/types";
import { useAuthStore } from "../auth/authStore";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { usePlayerStore } from "../player/playerStore";
import { useRemindersStore } from "../reminders/remindersStore";
import { useSettingsStore } from "../settings/settingsStore";
import { extractArchiveFiles, useSchedulesStore } from "./schedulesStore";

interface SchedulesPanelProps {
  searchInputRef?: React.RefObject<HTMLInputElement | null>;
  onOpenDatePicker: () => void;
  onOpenTimePicker: () => void;
  onOpenTagModal?: (slot: { stationId: string; date: string; time: string; title: string }) => void;
}

const TIME_CHIPS = [
  { key: "all", label: "All", start: "", end: "" },
  { key: "morning", label: "Morning", start: "05:00", end: "11:59" },
  { key: "afternoon", label: "Afternoon", start: "12:00", end: "16:59" },
  { key: "evening", label: "Evening", start: "17:00", end: "20:59" },
  { key: "night", label: "Night", start: "21:00", end: "23:59" },
] as const;

export const SchedulesPanel: React.FC<SchedulesPanelProps> = ({
  searchInputRef,
  onOpenDatePicker,
  onOpenTimePicker,
  onOpenTagModal,
}) => {
  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const activeDate = useSchedulesStore((s) => s.activeDate);
  const liveMode = useSchedulesStore((s) => s.liveMode);
  const loading = useSchedulesStore((s) => s.loading);
  const error = useSchedulesStore((s) => s.error);
  const carouselTopics = useSchedulesStore((s) => s.carouselTopics);
  const tagTranslations = useSchedulesStore((s) => s.tagTranslations);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const searchQuery = useSchedulesStore((s) => s.searchQuery);
  const searchResults = useSchedulesStore((s) => s.searchResults);
  const timeFilter = useSchedulesStore((s) => s.timeFilter);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const getCurrentSlots = useSchedulesStore((s) => s.getCurrentSlots);
  const getAvailableDates = useSchedulesStore((s) => s.getAvailableDates);
  const selectStation = useSchedulesStore((s) => s.selectStation);
  const selectDate = useSchedulesStore((s) => s.selectDate);
  const setSearchQuery = useSchedulesStore((s) => s.setSearchQuery);
  const runCrossStationSearch = useSchedulesStore((s) => s.runCrossStationSearch);
  const setTimeFilter = useSchedulesStore((s) => s.setTimeFilter);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const isAdmin = useAuthStore((s) => s.authenticated);
  const showToast = useToastStore((s) => s.showToast);

  const playerMode = usePlayerStore((s) => s.mode);
  const playerPlaying = usePlayerStore((s) => s.isPlaying);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);

  const isFavorite = useFavoritesStore((s) => s.isFavorite);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);
  const openReminderModal = useRemindersStore((s) => s.openModal);

  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});
  const limits = parseCardTextLimits(settings);
  const slots = getCurrentSlots();
  const availableDates = getAvailableDates(false);
  const dateIdx = availableDates.indexOf(activeDate);
  const prevDate = dateIdx >= 0 && dateIdx + 1 < availableDates.length ? availableDates[dateIdx + 1] : "";
  const nextDate = dateIdx > 0 ? availableDates[dateIdx - 1] : "";

  const todayIst = getTodayIstIso();
  const nowIst = getCurrentIstHHMM();

  const resolveSlotTitles = (slot: ScheduleSlot) => {
    const titleKn =
      pickStrictLocalizedText(slot.heading || slot.program, "kn") ||
      pickStrictLocalizedText(slot.program_kn, "kn") ||
      "";
    const titleEn =
      pickStrictLocalizedText(slot.heading || slot.program, "en") ||
      pickStrictLocalizedText(slot.program_en || slot.program_rom, "en") ||
      "";
    const displayTitle = lang === "kn" ? titleKn || titleEn : titleEn || titleKn;
    const subheading = pickStrictLocalizedText(slot.subheading, lang);
    return { titleKn, titleEn, displayTitle: displayTitle || slot.time, subheading };
  };

  let liveSlotIndex = -1;
  if (activeDate === todayIst) {
    for (let i = 0; i < slots.length; i += 1) {
      const t = String(slots[i].time || "");
      const nextT = i + 1 < slots.length ? String(slots[i + 1].time || "23:59") : "23:59";
      if (t <= nowIst && nowIst < nextT) {
        liveSlotIndex = i;
        break;
      }
    }
  }

  return (
    <div id="schedule-body" className="schedule-body">
      <div className="schedule-controls">
        <div className="date-stepper">
          <button
            type="button"
            className="btn btn-sm"
            disabled={!prevDate}
            aria-label="Previous date"
            onClick={() => prevDate && selectDate(prevDate)}
          >
            ‹
          </button>
          <button
            id="date-picker-btn"
            type="button"
            className="btn btn-sm date-pill-btn"
            onClick={onOpenDatePicker}
          >
            📅 {activeDate ? formatShortDate(activeDate, lang) : translateUi(uiStrings, "select_date", lang, "Date")} ▾
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!nextDate}
            aria-label="Next date"
            onClick={() => nextDate && selectDate(nextDate)}
          >
            ›
          </button>
        </div>

        <div className="schedule-search-wrap">
          <input
            ref={searchInputRef}
            id="search-input"
            type="search"
            className="control"
            placeholder={translateUi(uiStrings, "search_placeholder", lang, "Search programs…")}
            value={searchQuery}
            onChange={(e) => {
              const v = e.target.value;
              setSearchQuery(v);
              if (v.trim().length >= 2) void runCrossStationSearch(v);
            }}
          />
        </div>

        <div className="time-chips" role="group" aria-label="Time filter">
          {TIME_CHIPS.map((c) => {
            const active = c.start
              ? timeFilter?.start === c.start && timeFilter?.end === c.end
              : !timeFilter;
            return (
              <button
                key={c.key}
                type="button"
                className={`chip${active ? " is-active" : ""}`}
                onClick={() =>
                  setTimeFilter(c.start ? { label: c.label, start: c.start, end: c.end, allStations: false } : null)
                }
              >
                {c.label}
              </button>
            );
          })}
          <button type="button" className="chip" onClick={onOpenTimePicker} title="Custom time range">
            ⏱ Custom
          </button>
        </div>
      </div>

      {loading && !slots.length && (
        <div className="status">{translateUi(uiStrings, "loading_stations", lang, "Loading schedule…")}</div>
      )}

      {error && <div className="status error-text">{error}</div>}

      {searchQuery.trim().length >= 2 && searchResults && searchResults.length > 0 ? (
        <div className="program-grid">
          {searchResults.map((row, idx) => {
            const stId = String(row.station_id || activeStationId);
            const dateStr = String(row.schedule_date || row.date || activeDate);
            const timeStr = String(row.slot_time || row.time || "");
            const slot = row as unknown as ScheduleSlot;
            const { titleKn, titleEn, displayTitle } = resolveSlotTitles(slot);
            const recordings = extractArchiveFiles(slot);
            return (
              <article key={`${stId}-${dateStr}-${timeStr}-${idx}`} className="program-card">
                <div className="program-card-top">
                  <span className="slot-time-badge">{timeStr}</span>
                  <span className="topic-badge">
                    {getStationLabel(stId, lang)} · {formatShortDate(dateStr, lang)}
                  </span>
                </div>
                <h3 className="program-card-title">{displayTitle}</h3>
                <div className="program-card-footer">
                  {recordings.length > 0 && (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() =>
                        void playArchive(
                          {
                            stationId: stId,
                            stationLabel: getStationLabel(stId, lang),
                            date: dateStr,
                            time: timeStr,
                            titleKn,
                            titleEn,
                            recordings,
                          },
                          settings,
                        )
                      }
                    >
                      ▶ {translateUi(uiStrings, "play", lang, "Play")}
                    </button>
                  )}
                  <button type="button" className="btn btn-sm" onClick={() => void selectStation(stId, dateStr)}>
                    Open Day
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      ) : !loading && !slots.length ? (
        <div className="status">
          {translateUi(uiStrings, "no_programs", lang, "No programs available for this date.")}
        </div>
      ) : (
        <div className="program-grid" role="region" aria-label="Broadcast schedule">
          {slots.map((slot, index) => {
            const timeStr = String(slot.time || "");
            const cardKey = `${activeStationId}|${activeDate}|${timeStr}|${index}`;
            const { titleKn, titleEn, displayTitle, subheading } = resolveSlotTitles(slot);
            const recordings = extractArchiveFiles(slot);
            const hasRecording = recordings.length > 0;
            const isCurrentSlot =
              playerMode === "archive" &&
              playerStationId === activeStationId &&
              playerDate === activeDate &&
              playerTime === timeStr;
            const isLiveNow = liveMode && index === liveSlotIndex;
            const fav = isFavorite(activeStationId, activeDate, timeStr);
            const tagDescriptors = filterStrictTagDescriptors(slot.tags, lang, tagTranslations);
            const topic = resolveCarouselTopic(
              { ...slot, heading: displayTitle, subheading, tags: tagDescriptors },
              carouselTopics,
              lang,
            );

            const isExpanded = Boolean(expandedCards[cardKey]);
            const titleTrunc = truncateText(displayTitle, limits.titleMaxChars);
            const subTrunc = truncateText(subheading, limits.subheadingMaxChars);
            const needsExpand = titleTrunc.truncated || subTrunc.truncated;

            const cardStyle: React.CSSProperties = {};
            if (topic?.accent) (cardStyle as Record<string, string>)["--topic-accent"] = topic.accent;
            if (topic?.icon_svg) (cardStyle as Record<string, string>)["--topic-icon"] = `url("${topic.icon_svg}")`;

            const handlePlayClick = () => {
              if (!hasRecording) return;
              if (isCurrentSlot) {
                void togglePlayPause();
              } else {
                void playArchive(
                  {
                    stationId: activeStationId,
                    stationLabel: getStationLabel(activeStationId, lang),
                    date: activeDate,
                    time: timeStr,
                    titleKn,
                    titleEn,
                    recordings,
                  },
                  settings,
                );
              }
            };

            return (
              <article
                key={cardKey}
                className={`program-card${isCurrentSlot ? " is-playing" : ""}${isLiveNow ? " is-live-now" : ""}${!hasRecording ? " is-unrecorded" : ""}`}
                data-topic={topic?.id || "default"}
                style={cardStyle}
                onClick={handlePlayClick}
              >
                <div className="program-card-top">
                  <span className="slot-time-badge">
                    {timeStr}
                    {isCurrentSlot && playerPlaying && (
                      <span className="eq-bars" aria-hidden="true">
                        <span />
                        <span />
                        <span />
                      </span>
                    )}
                  </span>
                  <div style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
                    {topic?.displayLabel && <span className="topic-badge">{topic.displayLabel}</span>}
                    {isLiveNow && <span className="live-badge">● LIVE</span>}
                  </div>
                </div>

                <h3 className="program-card-title" title={titleTrunc.full}>
                  {isExpanded ? titleTrunc.full : titleTrunc.text}
                </h3>

                {subheading && (
                  <p className="program-card-sub" title={subTrunc.full}>
                    {isExpanded ? subTrunc.full : subTrunc.text}
                  </p>
                )}

                {needsExpand && (
                  <button
                    type="button"
                    className="card-text-toggle"
                    aria-expanded={isExpanded}
                    onClick={(e) => {
                      e.stopPropagation();
                      setExpandedCards((prev) => ({ ...prev, [cardKey]: !prev[cardKey] }));
                    }}
                  >
                    {isExpanded
                      ? translateUi(uiStrings, "less", lang, "Less")
                      : translateUi(uiStrings, "more", lang, "More")}
                  </button>
                )}

                {tagDescriptors.length > 0 && (
                  <div className="card-tags">
                    {tagDescriptors.map((t) => (
                      <span key={t.canonical} className="tag-pill">
                        {t.label}
                      </span>
                    ))}
                  </div>
                )}

                <div className="program-card-footer" onClick={(e) => e.stopPropagation()}>
                  {hasRecording ? (
                    <button type="button" className="btn btn-sm btn-primary" onClick={handlePlayClick}>
                      {isCurrentSlot && playerPlaying ? "⏸ Pause" : `▶ ${translateUi(uiStrings, "play", lang, "Play")}`}
                    </button>
                  ) : (
                    <span className="status-inline">No audio</span>
                  )}

                  <div className="card-icon-actions">
                    <button
                      type="button"
                      className={`btn btn-sm btn-icon${fav ? " is-favorited" : ""}`}
                      aria-pressed={fav}
                      title="Favorite"
                      onClick={async () => {
                        const added = await toggleFavorite(
                          {
                            station_id: activeStationId,
                            station_name: getStationLabel(activeStationId, lang),
                            schedule_date: activeDate,
                            slot_time: timeStr,
                            program_kn: titleKn,
                            program_en: titleEn,
                            archive_files: recordings,
                          },
                          isAdmin,
                        );
                        showToast(added ? "Added to Favorites" : "Removed from Favorites");
                      }}
                    >
                      {fav ? "★" : "☆"}
                    </button>

                    <button
                      type="button"
                      className="btn btn-sm btn-icon"
                      title="Set Reminder"
                      onClick={() =>
                        openReminderModal({
                          station_id: activeStationId,
                          station_name: getStationLabel(activeStationId, lang),
                          title: displayTitle,
                          program_kn: titleKn,
                          program_en: titleEn,
                          schedule_date: activeDate || todayIst,
                          slot_time: timeStr || "08:00",
                          duration_minutes: 30,
                          repeat_type: "once",
                          repeat_weekdays: [],
                          repeat_until: "",
                          lead_minutes: 10,
                          notes: "",
                        })
                      }
                    >
                      🔔
                    </button>

                    <button
                      type="button"
                      className="btn btn-sm btn-icon"
                      title="Share link"
                      onClick={async () => {
                        const url = buildDeepLinkUrl({
                          stationId: activeStationId,
                          date: activeDate,
                          time: timeStr,
                        });
                        const res = await shareOrCopyDeepLink({ url, title: displayTitle });
                        showToast(
                          res === "copied" ? "Link copied!" : res === "shared" ? "Shared!" : "Could not copy link",
                        );
                      }}
                    >
                      ↗
                    </button>

                    {isAdmin && onOpenTagModal && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        title="Add tag"
                        onClick={() =>
                          onOpenTagModal({
                            stationId: activeStationId,
                            date: activeDate,
                            time: timeStr,
                            title: displayTitle,
                          })
                        }
                      >
                        +Tag
                      </button>
                    )}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
