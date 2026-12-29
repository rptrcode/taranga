import React, { useEffect, useMemo, useState } from "react";
import { formatShortDate } from "../../core/dateFormat";
import { CloseIcon } from "../../core/Icons";
import { buildTopicBuckets, TopicFilterBar } from "../../core/TopicFilterBar";
import type { FavoriteItem } from "../../core/types";
import {
  parseCardTextLimits,
  resolveCarouselTopic,
  resolveProgramCardTextParts,
  translateUi,
  truncateText,
} from "../../core/uiHelpers";
import { ClipDots } from "../player/ClipDots";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
import { usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { makeFavoriteKey, useFavoritesStore } from "./favoritesStore";

export const FavoritesPanel: React.FC = () => {
  const items = useFavoritesStore((s) => s.items);
  const statusText = useFavoritesStore((s) => s.statusText);
  const removeFavorite = useFavoritesStore((s) => s.removeFavorite);
  const importShared = useFavoritesStore((s) => s.importShared);
  const resolvePending = useFavoritesStore((s) => s.resolvePendingLiveBookmarks);

  const carouselTopics = useSchedulesStore((s) => s.carouselTopics);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const limits = parseCardTextLimits(settings);
  const playerMode = usePlayerStore((s) => s.mode);
  const playerPlaying = usePlayerStore((s) => s.isPlaying);
  const playerBuffering = usePlayerStore((s) => s.isBuffering);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playerCurrentIndex = usePlayerStore((s) => s.currentIndex);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);

  const [selectedTopicId, setSelectedTopicId] = useState("");
  const [groupByTopic, setGroupByTopic] = useState(false);
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});

  useEffect(() => {
    void resolvePending();
  }, [resolvePending]);

  const resolveFavoriteTopic = (fav: FavoriteItem) => {
    const title =
      lang === "kn"
        ? fav.program_kn || fav.program_en || fav.slot_time
        : fav.program_en || fav.program_kn || fav.slot_time;
    return resolveCarouselTopic(
      { heading: title, program_kn: fav.program_kn, program_en: fav.program_en },
      carouselTopics,
      lang,
    );
  };

  const topicBuckets = useMemo(
    () => buildTopicBuckets(items, resolveFavoriteTopic, carouselTopics, lang),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [items, carouselTopics, lang],
  );

  const filteredItems = useMemo(() => {
    if (!selectedTopicId) return items;
    return items.filter((fav) => (resolveFavoriteTopic(fav)?.id || "other") === selectedTopicId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, selectedTopicId, carouselTopics, lang]);

  const displayBuckets = useMemo(() => {
    if (!selectedTopicId) return topicBuckets;
    return topicBuckets.filter((b) => b.id === selectedTopicId);
  }, [topicBuckets, selectedTopicId]);

  return (
    <section id="favorites-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>
          {translateUi(uiStrings, "personal_favorites", lang, "Personal Favorites")} ({filteredItems.length}
          {selectedTopicId ? `/${items.length}` : ""})
        </h2>
        <div className="dialog-actions">
          <button type="button" className="btn btn-sm" onClick={() => void importShared()}>
            {translateUi(uiStrings, "import_shared", lang, "Import shared")}
          </button>
        </div>
      </div>

      {items.length > 0 && (
        <TopicFilterBar
          buckets={topicBuckets}
          totalCount={items.length}
          selectedTopicId={selectedTopicId}
          onSelectTopic={setSelectedTopicId}
          groupByTopic={groupByTopic}
          onToggleGroupByTopic={() => setGroupByTopic((v) => !v)}
          uiStrings={uiStrings}
          lang={lang}
          ariaLabel="Filter or group favorites by topic"
        />
      )}

      {statusText && (
        <p className="status-inline" role="status">
          {statusText}
        </p>
      )}
      {!items.length && (
        <p className="status-inline">{translateUi(uiStrings, "no_favorites", lang, "No favorites saved yet.")}</p>
      )}
      {(() => {
        const renderFavoriteCard = (fav: FavoriteItem) => {
          const key = makeFavoriteKey(fav.station_id, fav.schedule_date, fav.slot_time);
          const { title, subheading } = resolveProgramCardTextParts(
            {
              heading: fav.heading,
              subheading: fav.subheading,
              programKn: fav.program_kn,
              programEn: fav.program_en,
              programRom: fav.program_rom,
              slotTime: fav.slot_time,
            },
            lang,
          );
          const titleTrunc = truncateText(title, limits.titleMaxChars);
          const subheadingTrunc = truncateText(subheading, limits.subheadingMaxChars);
          const isExpanded = Boolean(expandedCards[key]);
          const needsExpand = titleTrunc.truncated || subheadingTrunc.truncated;
          const recs = fav.archive_files || [];
          const hasRec = recs.length > 0;
          const isCurrent =
            playerMode === "archive" &&
            playerStationId === fav.station_id &&
            playerDate === fav.schedule_date &&
            playerTime === fav.slot_time;
          const topic = resolveCarouselTopic(
            { heading: title, program_kn: fav.program_kn, program_en: fav.program_en },
            carouselTopics,
            lang,
          );
          const cardStyle: React.CSSProperties = {};
          if (topic?.accent) (cardStyle as Record<string, string>)["--topic-accent"] = topic.accent;
          if (topic?.icon_svg) (cardStyle as Record<string, string>)["--topic-icon"] = `url("${topic.icon_svg}")`;

          const handlePlay = () => {
            if (!hasRec) return;
            if (isCurrent) {
              void togglePlayPause();
            } else {
              void playArchive(
                {
                  stationId: fav.station_id,
                  stationLabel: getStationLabel(fav.station_id, lang),
                  date: fav.schedule_date,
                  time: fav.slot_time,
                  titleKn: fav.program_kn || "",
                  titleEn: fav.program_en || "",
                  recordings: recs,
                  seekSeconds: fav.seek_seconds,
                },
                settings,
              );
            }
          };

          return (
            <article
              key={key}
              className={`program-card${isCurrent ? " is-playing" : ""}${!hasRec ? " is-unrecorded" : ""}`}
              data-topic={topic?.id || "default"}
              style={cardStyle}
              role={hasRec ? "button" : undefined}
              tabIndex={hasRec ? 0 : undefined}
              onClick={handlePlay}
              onKeyDown={(e) => {
                if (!hasRec) return;
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  handlePlay();
                }
              }}
            >
              <div className="program-card-top">
                <div className="program-card-meta">
                  <span className="slot-time-badge">
                    {formatShortDate(fav.schedule_date, lang)} · {fav.slot_time}
                  </span>
                  <span className="clips-badge">{getStationLabel(fav.station_id, lang)}</span>
                  <ClipDots
                    count={recs.length}
                    activeIndex={playerCurrentIndex}
                    isCurrentTile={isCurrent}
                    onSelectClip={(clipIdx) =>
                      void playArchive(
                        {
                          stationId: fav.station_id,
                          stationLabel: getStationLabel(fav.station_id, lang),
                          date: fav.schedule_date,
                          time: fav.slot_time,
                          titleKn: fav.program_kn || "",
                          titleEn: fav.program_en || "",
                          recordings: recs,
                          startIndex: clipIdx,
                        },
                        settings,
                      )
                    }
                  />
                  {fav.is_live_bookmark && !fav.resolved && <span className="no-audio-badge">Pending</span>}
                  <button
                    type="button"
                    className="card-action-btn"
                    aria-label="Remove favorite"
                    title="Remove favorite"
                    onClick={(e) => {
                      e.stopPropagation();
                      removeFavorite(fav.station_id, fav.schedule_date, fav.slot_time);
                    }}
                  >
                    <CloseIcon />
                  </button>
                </div>
              </div>

              <div className="program-card-body">
                <div
                  className={`card-topic-tile${isCurrent && (playerPlaying || playerBuffering) ? " is-playing" : ""}`}
                  aria-hidden="true"
                >
                  {isCurrent && playerBuffering ? (
                    <span className="tile-spinner" />
                  ) : isCurrent && playerPlaying ? (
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
                    <p className="program-card-sub" title={subheadingTrunc.full}>
                      {isExpanded ? subheadingTrunc.full : subheadingTrunc.text}
                    </p>
                  )}
                  {needsExpand && (
                    <button
                      type="button"
                      className="card-text-toggle"
                      aria-expanded={isExpanded}
                      onClick={(event) => {
                        event.stopPropagation();
                        setExpandedCards((current) => ({ ...current, [key]: !isExpanded }));
                      }}
                    >
                      {isExpanded
                        ? translateUi(uiStrings, "less", lang, "Less")
                        : translateUi(uiStrings, "more", lang, "More")}
                    </button>
                  )}
                </div>
              </div>

              {isCurrent && <InlineTilePlayer />}
            </article>
          );
        };

        if (!filteredItems.length) return null;

        if (groupByTopic && displayBuckets.length > 0) {
          return (
            <div id="favorites-list" className="topic-sections-list">
              {displayBuckets.map((bucket) => (
                <div key={bucket.id} className="topic-section">
                  <div
                    className="topic-section-head"
                    style={
                      bucket.accent
                        ? ({ "--topic-accent": bucket.accent } as React.CSSProperties)
                        : undefined
                    }
                  >
                    <span className="topic-chip-dot" aria-hidden="true" />
                    <strong>{bucket.label}</strong>
                    <span className="topic-section-count">({bucket.items.length})</span>
                  </div>
                  <div className="program-grid">
                    {bucket.items.map((fav) => renderFavoriteCard(fav))}
                  </div>
                </div>
              ))}
            </div>
          );
        }

        return (
          <div id="favorites-list" className="program-grid">
            {filteredItems.map((fav) => renderFavoriteCard(fav))}
          </div>
        );
      })()}
    </section>
  );
};
