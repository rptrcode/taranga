import React, { useState } from "react";
import { buildDeepLinkUrl, shareOrCopyDeepLink } from "../../core/deepLinks";
import { formatShortDate, getCurrentIstHHMM, getTodayIstIso } from "../../core/dateFormat";
import { filterStrictTagDescriptors, pickStrictLocalizedText } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import { parseCardTextLimits, resolveCarouselTopic, translateUi, truncateText } from "../../core/uiHelpers";
import type { ScheduleSlot } from "../../core/types";
import { useAuthStore } from "../auth/authStore";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { InlineCardPlayer } from "../player/InlineCardPlayer";
import { usePlayerStore } from "../player/playerStore";
import { useRemindersStore } from "../reminders/remindersStore";
import { useSettingsStore } from "../settings/settingsStore";
import { extractArchiveFiles, useSchedulesStore } from "./schedulesStore";

interface SchedulesPanelProps {
  onOpenTagModal?: (slot: { stationId: string; date: string; time: string; title: string }) => void;
}

export const SchedulesPanel: React.FC<SchedulesPanelProps> = ({ onOpenTagModal }) => {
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
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const getCurrentSlots = useSchedulesStore((s) => s.getCurrentSlots);
  const selectStation = useSchedulesStore((s) => s.selectStation);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const isAdmin = useAuthStore((s) => s.authenticated);
  const showToast = useToastStore((s) => s.showToast);

  const playerMode = usePlayerStore((s) => s.mode);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playArchive = usePlayerStore((s) => s.playArchive);

  const isFavorite = useFavoritesStore((s) => s.isFavorite);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);
  const openReminderModal = useRemindersStore((s) => s.openModal);

  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});
  const limits = parseCardTextLimits(settings);
  const slots = getCurrentSlots();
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

  if (loading && !slots.length) {
    return (
      <div id="schedule-body" className="schedule-body">
        <div className="status">{translateUi(uiStrings, "loading_stations", lang, "Loading schedule…")}</div>
      </div>
    );
  }

  if (error) {
    return (
      <div id="schedule-body" className="schedule-body">
        <div className="status error-text">{error}</div>
      </div>
    );
  }

  if (searchQuery.trim().length >= 2 && searchResults && searchResults.length > 0) {
    return (
      <div id="schedule-body" className="schedule-body">
        <div className="search-results-banner">
          <span>
            {translateUi(uiStrings, "search_results", lang, "Cross-station matches")}: {searchResults.length}
          </span>
        </div>
        <div className="carousel-track">
          {searchResults.map((row, idx) => {
            const stId = String(row.station_id || activeStationId);
            const dateStr = String(row.schedule_date || row.date || activeDate);
            const timeStr = String(row.slot_time || row.time || "");
            const slot = row as unknown as ScheduleSlot;
            const { titleKn, titleEn, displayTitle } = resolveSlotTitles(slot);
            const recordings = extractArchiveFiles(slot);
            return (
              <article key={`${stId}-${dateStr}-${timeStr}-${idx}`} className="carousel-card">
                <div className="carousel-card-header">
                  <span className="slot-time">{timeStr}</span>
                  <span className="slot-date-chip">
                    {getStationLabel(stId, lang)} · {formatShortDate(dateStr, lang)}
                  </span>
                </div>
                <h3 className="carousel-card-title">{displayTitle}</h3>
                <div className="carousel-card-actions">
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
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void selectStation(stId, dateStr)}
                  >
                    {translateUi(uiStrings, "open_schedule", lang, "Open Day")}
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      </div>
    );
  }

  if (!slots.length) {
    return (
      <div id="schedule-body" className="schedule-body">
        <div className="status">
          {translateUi(uiStrings, "no_programs", lang, "No programs available for this date.")}
        </div>
      </div>
    );
  }

  // Determine which slot is currently live if viewing today in IST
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
      <div className="carousel-track" role="region" aria-label="Broadcast schedule carousel">
        {slots.map((slot, index) => {
          const timeStr = String(slot.time || "");
          const cardKey = `${activeStationId}|${activeDate}|${timeStr}|${index}`;
          const { titleKn, titleEn, displayTitle, subheading } = resolveSlotTitles(slot);
          const recordings = extractArchiveFiles(slot);
          const hasRecording = recordings.length > 0;
          const isCurrentPlaying =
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
          if (topic?.accent) {
            (cardStyle as Record<string, string>)["--topic-accent"] = topic.accent;
          }
          if (topic?.icon_svg) {
            (cardStyle as Record<string, string>)["--topic-icon"] = `url("${topic.icon_svg}")`;
          }

          return (
            <article
              key={cardKey}
              className={`carousel-card${isCurrentPlaying ? " is-playing is-active" : ""}${isLiveNow ? " is-live-now" : ""}${!hasRecording ? " is-unrecorded" : ""}${isExpanded ? " is-text-expanded" : ""}`}
              data-topic={topic?.id || "default"}
              style={cardStyle}
              onClick={() => {
                if (hasRecording && !isCurrentPlaying) {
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
              }}
            >
              <div className="carousel-card-header">
                <span className="slot-time">{timeStr}</span>
                {topic?.displayLabel && <span className="topic-badge">{topic.displayLabel}</span>}
                {isLiveNow && <span className="live-badge">● LIVE</span>}
              </div>

              <h3 className="carousel-card-title" title={titleTrunc.full}>
                {isExpanded ? titleTrunc.full : titleTrunc.text}
              </h3>

              {subheading && (
                <p className="carousel-card-subheading" title={subTrunc.full}>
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

              {isCurrentPlaying && hasRecording && (
                <InlineCardPlayer
                  stationId={activeStationId}
                  date={activeDate}
                  time={timeStr}
                  title={displayTitle}
                  recordings={recordings}
                />
              )}

              <div className="carousel-card-actions" onClick={(e) => e.stopPropagation()}>
                {hasRecording && !isCurrentPlaying && (
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    onClick={() =>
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
                      )
                    }
                  >
                    ▶ {translateUi(uiStrings, "play", lang, "Play")}
                  </button>
                )}

                <button
                  type="button"
                  className={`btn btn-sm ${fav ? "is-favorited" : ""}`}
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
                  className="btn btn-sm"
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
                  className="btn btn-sm"
                  title="Share link"
                  onClick={async () => {
                    const url = buildDeepLinkUrl({
                      stationId: activeStationId,
                      date: activeDate,
                      time: timeStr,
                    });
                    const res = await shareOrCopyDeepLink({ url, title: displayTitle });
                    showToast(res === "copied" ? "Link copied!" : res === "shared" ? "Shared!" : "Could not copy link");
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
                    + Tag
                  </button>
                )}
              </div>
            </article>
          );
        })}
      </div>
    </div>
  );
};
