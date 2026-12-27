import React, { useEffect, useState } from "react";
import { formatShortDate } from "../../core/dateFormat";
import { ChevronDownIcon, StarIcon } from "../../core/Icons";
import { pickStrictLocalizedText } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import type { RegularProgramEpisode, RegularProgramGroup, StationScheduleData } from "../../core/types";
import { resolveCarouselTopic, translateUi } from "../../core/uiHelpers";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { ClipDots } from "../player/ClipDots";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
import { usePlayerStore } from "../player/playerStore";
import { extractArchiveFiles, extractSlotsForDate, useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { useRegularProgramsStore } from "./regularProgramsStore";

interface ResolvedEpisode {
  date: string;
  time: string;
  titleKn: string;
  titleEn: string;
  subheading: string;
  recordings: string[];
}

function resolveGroupEpisodes(
  grp: RegularProgramGroup,
  stationData: StationScheduleData | undefined,
  lang: "kn" | "en",
  fallbackTitle: string,
): ResolvedEpisode[] {
  const slotTime = grp.time || grp.slot_time || "";
  const baseKn =
    grp.title_kn ||
    (typeof grp.program === "object" && grp.program ? grp.program.kn || "" : "") ||
    (typeof grp.title === "object" && grp.title ? grp.title.kn || "" : "") ||
    fallbackTitle;
  const baseEn =
    grp.title_en ||
    (typeof grp.program === "object" && grp.program ? grp.program.en || "" : "") ||
    (typeof grp.title === "object" && grp.title ? grp.title.en || "" : "") ||
    fallbackTitle;

  if (grp.episodes && grp.episodes.length > 0) {
    return grp.episodes.map((ep: RegularProgramEpisode) => ({
      date: ep.date,
      time: ep.time || slotTime,
      titleKn: baseKn,
      titleEn: baseEn,
      subheading: pickStrictLocalizedText(ep.subheading || ep.program, lang) || "",
      recordings: ep.archive_files || [],
    }));
  }

  const rawDates = [...(grp.recorded_dates || grp.dates || [])].reverse();
  return rawDates.map((dateIso) => {
    const slots = extractSlotsForDate(stationData, dateIso);
    const matched = slots.find((s) => (s.time || "") === slotTime);
    const recordings = matched ? extractArchiveFiles(matched) : [];
    const sub = matched ? pickStrictLocalizedText(matched.subheading, lang) || "" : "";
    const matchedKn =
      (matched &&
        (matched.program_kn ||
          (typeof matched.heading === "object" && matched.heading ? matched.heading.kn : "") ||
          (typeof matched.program === "object" && matched.program ? matched.program.kn : ""))) ||
      baseKn;
    const matchedEn =
      (matched &&
        (matched.program_en ||
          (typeof matched.heading === "object" && matched.heading ? matched.heading.en : "") ||
          (typeof matched.program === "object" && matched.program ? matched.program.en : ""))) ||
      baseEn;

    return {
      date: dateIso,
      time: matched?.time || slotTime,
      titleKn: matchedKn || baseKn,
      titleEn: matchedEn || baseEn,
      subheading: sub,
      recordings,
    };
  });
}

export const RegularProgramsPanel: React.FC = () => {
  const groups = useRegularProgramsStore((s) => s.groups);
  const loading = useRegularProgramsStore((s) => s.loading);
  const error = useRegularProgramsStore((s) => s.error);
  const load = useRegularProgramsStore((s) => s.load);

  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const scheduleCache = useSchedulesStore((s) => s.scheduleCache);
  const carouselTopics = useSchedulesStore((s) => s.carouselTopics);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const playerMode = usePlayerStore((s) => s.mode);
  const playerPlaying = usePlayerStore((s) => s.isPlaying);
  const playerBuffering = usePlayerStore((s) => s.isBuffering);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playerCurrentIndex = usePlayerStore((s) => s.currentIndex);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);
  const isFavorite = useFavoritesStore((s) => s.isFavorite);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);
  const showToast = useToastStore((s) => s.showToast);

  const [openKey, setOpenKey] = useState<string | null>(null);
  const [showAllMap, setShowAllMap] = useState<Record<string, boolean>>({});

  useEffect(() => {
    setOpenKey(null);
    if (activeStationId) {
      void load(activeStationId);
    }
  }, [activeStationId, load]);

  const stationGroups = activeStationId
    ? groups.filter((g) => !g.station_id || g.station_id === activeStationId)
    : groups;
  const stationLabel = activeStationId ? getStationLabel(activeStationId, lang) : "";

  return (
    <section id="regular-programs-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>
          {translateUi(uiStrings, "regular_programs", lang, "Regular Programs")}
          {stationLabel ? ` · ${stationLabel}` : ""} ({stationGroups.length})
        </h2>
      </div>
      {loading && <p className="status-inline">Loading…</p>}
      {error && <p className="status-inline error-text">{error}</p>}
      {!loading && !stationGroups.length && (
        <p className="status-inline">
          {translateUi(uiStrings, "no_programs_found", lang, "No regular programs found for this channel.")}
        </p>
      )}
      <div id="regular-programs-groups" className="regular-programs-groups">
        {stationGroups.map((grp, idx) => {
          const slotTime = grp.time || grp.slot_time || "";
          const grpStationId = grp.station_id || activeStationId;
          const key = `${grpStationId}|${slotTime}|${idx}`;
          const title =
            pickStrictLocalizedText(grp.program || grp.title, lang) ||
            (lang === "kn" ? grp.title_kn || grp.title_en : grp.title_en || grp.title_kn) ||
            slotTime;
          const isOpen = openKey === key;
          const stationData = scheduleCache[grpStationId];
          const allEpisodes = resolveGroupEpisodes(grp, stationData, lang, title);
          const episodeCount =
            allEpisodes.length || grp.recorded_days_count || grp.days_count || (grp.dates?.length ?? 0);
          const groupTopic = resolveCarouselTopic(
            { heading: title, program: grp.program, tags: grp.tags },
            carouselTopics,
            lang,
          );
          const groupStyle: React.CSSProperties = {};
          if (groupTopic?.accent) (groupStyle as Record<string, string>)["--topic-accent"] = groupTopic.accent;
          if (groupTopic?.icon_svg)
            (groupStyle as Record<string, string>)["--topic-icon"] = `url("${groupTopic.icon_svg}")`;

          const isGroupPlaying =
            playerMode === "archive" && playerStationId === grpStationId && playerTime === slotTime;
          const showAll = Boolean(showAllMap[key]);
          const visibleEpisodes = showAll ? allEpisodes : allEpisodes.slice(0, 12);

          return (
            <article
              key={key}
              className={`regular-program-card${isGroupPlaying ? " is-playing" : ""}`}
              style={groupStyle}
            >
              <button
                type="button"
                className="regular-program-head"
                aria-expanded={isOpen}
                onClick={() => setOpenKey(isOpen ? null : key)}
              >
                <div className="regular-program-head-info">
                  <div className="regular-program-head-title-row">
                    <strong>{title}</strong>
                    {isGroupPlaying && playerDate && (
                      <span className="slot-time-badge">
                        ▶ {formatShortDate(playerDate, lang)}
                      </span>
                    )}
                  </div>
                  <div className="status-inline">
                    {slotTime} · {episodeCount} {translateUi(uiStrings, "episodes_label", lang, "episodes")}
                    {groupTopic?.displayLabel ? ` · ${groupTopic.displayLabel}` : ""}
                  </div>
                </div>
                <ChevronDownIcon className={`ui-icon chevron-icon${isOpen ? " is-rotated" : ""}`} />
              </button>

              {/* Main-tile inline player when any sub-tile of this show is playing */}
              {isGroupPlaying && (
                <div className="regular-main-player">
                  <InlineTilePlayer />
                </div>
              )}

              {isOpen && (
                <div className="regular-episodes-wrap">
                  <div className="regular-episodes-grid">
                    {visibleEpisodes.map((ep, eIdx) => {
                      const hasRec = ep.recordings.length > 0;
                      const isCurrentEp =
                        playerMode === "archive" &&
                        playerStationId === grpStationId &&
                        playerDate === ep.date &&
                        playerTime === ep.time;
                      const fav = isFavorite(grpStationId, ep.date, ep.time);
                      const showSub = Boolean(ep.subheading && ep.subheading !== title);

                      const handleEpClick = () => {
                        if (!hasRec) return;
                        if (isCurrentEp) {
                          void togglePlayPause();
                        } else {
                          void playArchive(
                            {
                              stationId: grpStationId,
                              stationLabel: getStationLabel(grpStationId, lang),
                              date: ep.date,
                              time: ep.time,
                              titleKn: ep.titleKn,
                              titleEn: ep.titleEn,
                              recordings: ep.recordings,
                            },
                            settings,
                          );
                        }
                      };

                      return (
                        <article
                          key={`${ep.date}-${ep.time}-${eIdx}`}
                          className={`regular-subtile${isCurrentEp ? " is-playing" : ""}${!hasRec ? " is-unrecorded" : ""}`}
                          role={hasRec ? "button" : undefined}
                          tabIndex={hasRec ? 0 : undefined}
                          onClick={handleEpClick}
                          onKeyDown={(e) => {
                            if (!hasRec) return;
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              handleEpClick();
                            }
                          }}
                        >
                          <div className="regular-subtile-top">
                            <span className="regular-subtile-date">
                              {isCurrentEp && playerBuffering ? (
                                <span className="tile-spinner" aria-hidden="true" />
                              ) : isCurrentEp && playerPlaying ? (
                                <span className="eq-bars" aria-hidden="true">
                                  <span />
                                  <span />
                                  <span />
                                </span>
                              ) : null}
                              <span>{formatShortDate(ep.date, lang)}</span>
                            </span>

                            <div className="regular-subtile-actions">
                              <ClipDots
                                count={ep.recordings.length}
                                activeIndex={playerCurrentIndex}
                                isCurrentTile={isCurrentEp}
                                onSelectClip={(clipIdx) =>
                                  void playArchive(
                                    {
                                      stationId: grpStationId,
                                      stationLabel: getStationLabel(grpStationId, lang),
                                      date: ep.date,
                                      time: ep.time,
                                      titleKn: ep.titleKn,
                                      titleEn: ep.titleEn,
                                      recordings: ep.recordings,
                                      startIndex: clipIdx,
                                    },
                                    settings,
                                  )
                                }
                              />
                              <button
                                type="button"
                                className={`card-action-btn regular-subtile-fav${fav ? " is-active" : ""}`}
                                aria-pressed={fav}
                                aria-label={fav ? "Remove favorite" : "Add favorite"}
                                title={fav ? "Remove favorite" : "Add favorite"}
                                onClick={async (e) => {
                                  e.stopPropagation();
                                  const added = await toggleFavorite({
                                    station_id: grpStationId,
                                    station_name: getStationLabel(grpStationId, lang),
                                    schedule_date: ep.date,
                                    slot_time: ep.time,
                                    program_kn: ep.titleKn,
                                    program_en: ep.titleEn,
                                    archive_files: ep.recordings,
                                  });
                                  showToast(added ? "Added to favorites" : "Removed from favorites");
                                }}
                              >
                                <StarIcon filled={fav} />
                              </button>
                            </div>
                          </div>

                          {showSub && <p className="regular-subtile-sub">{ep.subheading}</p>}
                          {!hasRec && <span className="no-audio-badge">No audio</span>}
                        </article>
                      );
                    })}
                  </div>

                  {allEpisodes.length > 12 && (
                    <div className="regular-episodes-more">
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setShowAllMap((m) => ({ ...m, [key]: !showAll }))}
                      >
                        {showAll ? "Show fewer" : `Show all ${allEpisodes.length} episodes`}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
};
