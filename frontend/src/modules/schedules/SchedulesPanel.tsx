import React, { useEffect, useRef, useState } from "react";
import { buildDeepLinkUrl, shareOrCopyDeepLink } from "../../core/deepLinks";
import { formatClockSeconds, formatShortDate, getCurrentIstHHMM, getTodayIstIso } from "../../core/dateFormat";
import { BellIcon, ChevronDownIcon, ShareIcon, StarIcon, TagIcon } from "../../core/Icons";
import { filterStrictTagDescriptors, pickStrictLocalizedText } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import { parseCardTextLimits, resolveCarouselTopic, translateUi, truncateText } from "../../core/uiHelpers";
import type { ScheduleSlot } from "../../core/types";
import { useAuthStore } from "../auth/authStore";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { ClipDots } from "../player/ClipDots";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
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
  const selectDate = useSchedulesStore((s) => s.selectDate);
  const setSearchQuery = useSchedulesStore((s) => s.setSearchQuery);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const isAdmin = useAuthStore((s) => s.authenticated);
  const showToast = useToastStore((s) => s.showToast);

  const playerMode = usePlayerStore((s) => s.mode);
  const playerPlaying = usePlayerStore((s) => s.isPlaying);
  const playerBuffering = usePlayerStore((s) => s.isBuffering);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playerCurrentIndex = usePlayerStore((s) => s.currentIndex);
  const playerHistory = usePlayerStore((s) => s.history);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);

  const isFavorite = useFavoritesStore((s) => s.isFavorite);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);
  const openReminderModal = useRemindersStore((s) => s.openModal);

  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});
  const [openActionsKey, setOpenActionsKey] = useState<string | null>(null);
  const liveCardRef = useRef<HTMLElement | null>(null);
  const autoScrolledKeyRef = useRef<string>("");
  const limits = parseCardTextLimits(settings);
  const slots = getCurrentSlots();

  const todayIst = getTodayIstIso();
  const nowIst = getCurrentIstHHMM();

  const historyBySlot = new Map(
    playerHistory.map((h) => [`${h.stationId}|${h.date}|${h.time}`, h]),
  );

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

  useEffect(() => {
    const scopeKey = `${activeStationId}|${activeDate}`;
    if (
      activeDate === todayIst &&
      liveSlotIndex >= 0 &&
      liveCardRef.current &&
      autoScrolledKeyRef.current !== scopeKey
    ) {
      autoScrolledKeyRef.current = scopeKey;
      liveCardRef.current.scrollIntoView?.({ behavior: "smooth", block: "center" });
    }
  }, [activeStationId, activeDate, todayIst, liveSlotIndex, slots.length]);

  return (
    <div id="schedule-body" className="schedule-body">
      {error && (
        <div className="status-banner is-error" role="alert">
          {error}
        </div>
      )}

      {searchQuery.trim().length >= 2 && searchResults && searchResults.length > 0 && (
        <section className="search-results-section">
          <div className="section-mini-header">
            <span>Matching across stations ({searchResults.length})</span>
            <button type="button" className="btn btn-sm" onClick={() => setSearchQuery("")}>
              Clear
            </button>
          </div>
          <div className="program-grid">
            {searchResults.slice(0, 24).map((hit, idx) => {
              const hitStationId = String(hit.station_id || hit.stationId || "");
              const hitDate = String(hit.schedule_date || hit.date || "");
              const hitTime = String(hit.slot_time || hit.time || "");
              const hitSlot = (hit.slot as ScheduleSlot | undefined) || (hit as unknown as ScheduleSlot);
              const { titleKn, titleEn, displayTitle } = resolveSlotTitles(hitSlot);
              const recs = extractArchiveFiles(hitSlot);
              const isCurrentHit =
                playerMode === "archive" &&
                playerStationId === hitStationId &&
                playerDate === hitDate &&
                playerTime === hitTime;
              const handleHitClick = () => {
                if (!recs.length) return;
                if (isCurrentHit) {
                  void togglePlayPause();
                } else {
                  void playArchive(
                    {
                      stationId: hitStationId,
                      stationLabel: getStationLabel(hitStationId, lang),
                      date: hitDate,
                      time: hitTime,
                      titleKn,
                      titleEn,
                      recordings: recs,
                    },
                    settings,
                  );
                }
              };

              return (
                <article
                  key={`${hitStationId}-${hitDate}-${hitTime}-${idx}`}
                  className={`program-card${isCurrentHit ? " is-playing" : ""}${!recs.length ? " is-unrecorded" : ""}`}
                  data-topic="default"
                  role={recs.length ? "button" : undefined}
                  tabIndex={recs.length ? 0 : undefined}
                  onClick={handleHitClick}
                >
                  <div className="program-card-top">
                    <div className="program-card-meta">
                      <span className="slot-time-badge">{hitTime}</span>
                      <span className="topic-badge">
                        {getStationLabel(hitStationId, lang)} · {formatShortDate(hitDate, lang)}
                      </span>
                    </div>
                    <div className="card-icon-actions" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        className="card-action-btn"
                        aria-label="Open station schedule"
                        title="Open station schedule"
                        onClick={() => {
                          setSearchQuery("");
                          void selectStation(hitStationId).then(() => selectDate(hitDate));
                        }}
                      >
                        <ShareIcon />
                      </button>
                    </div>
                  </div>
                  <h3 className="program-card-title">{displayTitle}</h3>
                  {isCurrentHit && <InlineTilePlayer />}
                </article>
              );
            })}
          </div>
        </section>
      )}

      {loading && !slots.length ? (
        <div className="empty-state">
          <div className="spinner" aria-hidden="true" />
          <p>Loading schedule…</p>
        </div>
      ) : !slots.length ? (
        <div className="empty-state">
          <p>{translateUi(uiStrings, "no_programs", lang, "No programs found for this date.")}</p>
        </div>
      ) : (
        <div id="live-carousel-track" className="program-grid">
          {slots.map((slot, index) => {
            const timeStr = String(slot.time || "");
            const cardKey = `${activeStationId}-${activeDate}-${timeStr}-${index}`;
            const { titleKn, titleEn, displayTitle, subheading } = resolveSlotTitles(slot);
            const recordings = extractArchiveFiles(slot);
            const hasRecording = recordings.length > 0;
            const isCurrentSlot =
              playerMode === "archive" &&
              playerStationId === activeStationId &&
              playerDate === activeDate &&
              playerTime === timeStr;
            const isNowSlot = activeDate === todayIst && index === liveSlotIndex;
            const isLiveNow = liveMode && isNowSlot;
            const histEntry = historyBySlot.get(`${activeStationId}|${activeDate}|${timeStr}`);
            const hasResume = !isCurrentSlot && Boolean(histEntry && histEntry.currentTime > 10);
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
                    startIndex: histEntry?.currentIndex,
                    seekSeconds: histEntry && histEntry.currentTime > 10 ? histEntry.currentTime : undefined,
                  },
                  settings,
                );
              }
            };

            return (
              <article
                key={cardKey}
                ref={isNowSlot ? liveCardRef : undefined}
                className={`program-card${isCurrentSlot ? " is-playing" : ""}${isLiveNow ? " is-live-now" : ""}${!hasRecording ? " is-unrecorded" : ""}`}
                data-topic={topic?.id || "default"}
                style={cardStyle}
                role={hasRecording ? "button" : undefined}
                tabIndex={hasRecording ? 0 : undefined}
                aria-label={hasRecording ? `${timeStr} ${displayTitle}` : undefined}
                onClick={handlePlayClick}
                onKeyDown={(e) => {
                  if (!hasRecording) return;
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handlePlayClick();
                  }
                }}
              >
                <div className="program-card-top">
                  <div className="program-card-meta">
                    <span className="slot-time-badge">{timeStr}</span>
                    {isLiveNow && <span className="live-badge">● LIVE</span>}
                    <ClipDots
                      count={recordings.length}
                      activeIndex={playerCurrentIndex}
                      isCurrentTile={isCurrentSlot}
                      onSelectClip={(clipIdx) =>
                        void playArchive(
                          {
                            stationId: activeStationId,
                            stationLabel: getStationLabel(activeStationId, lang),
                            date: activeDate,
                            time: timeStr,
                            titleKn,
                            titleEn,
                            recordings,
                            startIndex: clipIdx,
                          },
                          settings,
                        )
                      }
                    />
                    {hasResume && histEntry && (
                      <span className="card-resume-badge">↺ {formatClockSeconds(histEntry.currentTime)}</span>
                    )}
                    {!hasRecording && <span className="no-audio-badge">No audio</span>}

                    <div className="card-icon-actions" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        className={`card-action-btn card-more-btn${openActionsKey === cardKey ? " is-active" : ""}${fav && openActionsKey !== cardKey ? " is-favorited" : ""}`}
                        aria-expanded={openActionsKey === cardKey}
                        aria-label="Card actions"
                        title="Card actions"
                        onClick={() => setOpenActionsKey((prev) => (prev === cardKey ? null : cardKey))}
                      >
                        <ChevronDownIcon
                          className={`ui-icon chevron-icon${openActionsKey === cardKey ? " is-rotated" : ""}`}
                        />
                      </button>

                      <div
                        className={`card-actions-drawer${openActionsKey === cardKey ? " is-open" : ""}`}
                        aria-hidden={openActionsKey !== cardKey}
                      >
                        <button
                          type="button"
                          className={`card-action-btn${fav ? " is-favorited" : ""}`}
                          tabIndex={openActionsKey === cardKey ? 0 : -1}
                          aria-pressed={fav}
                          aria-label="Favorite"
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
                          <StarIcon filled={fav} />
                        </button>

                        <button
                          type="button"
                          className="card-action-btn"
                          tabIndex={openActionsKey === cardKey ? 0 : -1}
                          aria-label="Set Reminder"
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
                          <BellIcon />
                        </button>

                        <button
                          type="button"
                          className="card-action-btn"
                          tabIndex={openActionsKey === cardKey ? 0 : -1}
                          aria-label="Share link"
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
                          <ShareIcon />
                        </button>

                        {isAdmin && onOpenTagModal && (
                          <button
                            type="button"
                            className="card-action-btn"
                            tabIndex={openActionsKey === cardKey ? 0 : -1}
                            aria-label="Add tag"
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
                            <TagIcon />
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="program-card-body">
                  <div
                    className={`card-topic-tile${isCurrentSlot && (playerPlaying || playerBuffering) ? " is-playing" : ""}`}
                    aria-hidden="true"
                  >
                    {isCurrentSlot && playerBuffering ? (
                      <span className="tile-spinner" />
                    ) : isCurrentSlot && playerPlaying ? (
                      <span className="eq-bars">
                        <span />
                        <span />
                        <span />
                      </span>
                    ) : (
                      <span className="card-topic-glyph" />
                    )}
                  </div>

                  <div className="program-card-content">
                    {topic?.displayLabel && <span className="card-topic-eyebrow">{topic.displayLabel}</span>}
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
                  </div>
                </div>

                {isCurrentSlot && <InlineTilePlayer />}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
