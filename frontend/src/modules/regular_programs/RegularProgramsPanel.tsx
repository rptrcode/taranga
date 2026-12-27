import React, { useEffect, useMemo, useState } from "react";
import { formatShortDate, formatWeekdaySchedule } from "../../core/dateFormat";
import { ChevronDownIcon, PauseIcon, PlayIcon, StarIcon } from "../../core/Icons";
import { pickStrictLocalizedText } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import { buildTopicBuckets } from "../../core/TopicFilterBar";
import { InlinePicker, TopicTreeBranch } from "../../core/TopicTree";
import type { RegularProgramEpisode, RegularProgramGroup, StationScheduleData } from "../../core/types";
import { resolveCarouselTopic, translateUi } from "../../core/uiHelpers";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { ClipDots } from "../player/ClipDots";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
import { usePlayerStore } from "../player/playerStore";
import { extractArchiveFiles, extractSlotsForDate, useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { useRegularProgramsStore } from "./regularProgramsStore";

type FrequencyFilter = "all" | "daily" | "weekly";
type PeriodFilter = "all" | "morning" | "afternoon" | "evening" | "night";

const WEEKDAY_STRIP: ReadonlyArray<{ key: string; en: string; kn: string }> = [
  { key: "Monday", en: "M", kn: "ಸೋ" },
  { key: "Tuesday", en: "T", kn: "ಮಂ" },
  { key: "Wednesday", en: "W", kn: "ಬು" },
  { key: "Thursday", en: "T", kn: "ಗು" },
  { key: "Friday", en: "F", kn: "ಶು" },
  { key: "Saturday", en: "S", kn: "ಶ" },
  { key: "Sunday", en: "S", kn: "ಭಾ" },
];

function isDailyGroup(grp: RegularProgramGroup): boolean {
  const wd = grp.weekdays || [];
  return wd.length === 7 || (Boolean(grp.yaml_configured) && wd.length === 0);
}

function getSlotPeriod(slotTime: string): PeriodFilter {
  const match = String(slotTime || "").match(/^(\d{1,2}):(\d{2})/);
  if (!match) return "all";
  const hour = Number(match[1]);
  if (hour >= 5 && hour < 12) return "morning";
  if (hour >= 12 && hour < 17) return "afternoon";
  if (hour >= 17 && hour < 21) return "evening";
  return "night";
}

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
  const [freqFilter, setFreqFilter] = useState<FrequencyFilter>("all");
  const [periodFilter, setPeriodFilter] = useState<PeriodFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedTopicId, setSelectedTopicId] = useState("");
  const [groupByTopic, setGroupByTopic] = useState(false);
  const [expandedTopics, setExpandedTopics] = useState<Record<string, boolean>>({});
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);

  useEffect(() => {
    setOpenKey(null);
    setFreqFilter("all");
    setPeriodFilter("all");
    setSearchQuery("");
    setSelectedTopicId("");
    setExpandedTopics({});
    if (activeStationId) {
      void load(activeStationId);
    }
  }, [activeStationId, load]);

  const stationGroups = useMemo(
    () => (activeStationId ? groups.filter((g) => !g.station_id || g.station_id === activeStationId) : groups),
    [activeStationId, groups],
  );
  const stationLabel = activeStationId ? getStationLabel(activeStationId, lang) : "";

  const counts = useMemo(() => {
    let daily = 0;
    let weekly = 0;
    for (const grp of stationGroups) {
      if (isDailyGroup(grp)) daily += 1;
      else weekly += 1;
    }
    return { all: stationGroups.length, daily, weekly };
  }, [stationGroups]);

  const baseFilteredGroups = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return stationGroups.filter((grp) => {
      const daily = isDailyGroup(grp);
      if (freqFilter === "daily" && !daily) return false;
      if (freqFilter === "weekly" && daily) return false;
      const slotTime = grp.time || grp.slot_time || "";
      if (periodFilter !== "all" && getSlotPeriod(slotTime) !== periodFilter) return false;
      if (q) {
        const progObj = typeof grp.program === "object" && grp.program ? grp.program : null;
        const titleObj = typeof grp.title === "object" && grp.title ? grp.title : null;
        const topic = resolveCarouselTopic(
          { heading: progObj?.kn || progObj?.en || "", program: grp.program, tags: grp.tags },
          carouselTopics,
          lang,
        );
        const haystack = [
          slotTime,
          progObj?.kn,
          progObj?.en,
          progObj?.rom,
          titleObj?.kn,
          titleObj?.en,
          grp.title_kn,
          grp.title_en,
          topic?.displayLabel,
          ...(grp.tags || []),
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });
  }, [stationGroups, freqFilter, periodFilter, searchQuery, carouselTopics, lang]);

  const resolveGroupTopic = (grp: RegularProgramGroup) => {
    const slotTime = grp.time || grp.slot_time || "";
    const title =
      pickStrictLocalizedText(grp.program || grp.title, lang) ||
      (lang === "kn" ? grp.title_kn || grp.title_en : grp.title_en || grp.title_kn) ||
      slotTime;
    return resolveCarouselTopic(
      { heading: title, program: grp.program, tags: grp.tags },
      carouselTopics,
      lang,
    );
  };

  const topicBuckets = useMemo(
    () => buildTopicBuckets(baseFilteredGroups, resolveGroupTopic, carouselTopics, lang),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [baseFilteredGroups, carouselTopics, lang],
  );

  const filteredGroups = useMemo(() => {
    if (!selectedTopicId) return baseFilteredGroups;
    return baseFilteredGroups.filter((grp) => (resolveGroupTopic(grp)?.id || "other") === selectedTopicId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseFilteredGroups, selectedTopicId, carouselTopics, lang]);

  const displayBuckets = useMemo(() => {
    if (!selectedTopicId) return topicBuckets;
    return topicBuckets.filter((b) => b.id === selectedTopicId);
  }, [topicBuckets, selectedTopicId]);

  const hasActiveFilters =
    freqFilter !== "all" || periodFilter !== "all" || searchQuery.trim().length > 0 || selectedTopicId !== "";

  return (
    <section id="regular-programs-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>
          {translateUi(uiStrings, "regular_programs", lang, "Regular Programs")}
          {stationLabel ? ` · ${stationLabel}` : ""} ({filteredGroups.length}
          {hasActiveFilters ? `/${stationGroups.length}` : ""})
        </h2>
      </div>

      {!loading && stationGroups.length > 0 && (
        <div className={`regulars-toolbar${mobileFiltersOpen || periodFilter !== "all" || searchQuery ? " is-expanded" : ""}`} role="region" aria-label="Filter regular programs">
          <div className="regulars-primary-row">
            <div className="regulars-chip-group" role="group" aria-label="Frequency">
              <button
                type="button"
                className={`regulars-chip${freqFilter === "all" ? " is-active" : ""}`}
                aria-pressed={freqFilter === "all"}
                onClick={() => setFreqFilter("all")}
              >
                {translateUi(uiStrings, "all_label", lang, lang === "kn" ? "ಎಲ್ಲಾ" : "All")} ({counts.all})
              </button>
              <button
                type="button"
                className={`regulars-chip${freqFilter === "daily" ? " is-active" : ""}`}
                aria-pressed={freqFilter === "daily"}
                onClick={() => setFreqFilter("daily")}
              >
                {translateUi(uiStrings, "daily_label", lang, lang === "kn" ? "ಪ್ರತಿದಿನ" : "Daily")} ({counts.daily})
              </button>
              <button
                type="button"
                className={`regulars-chip${freqFilter === "weekly" ? " is-active" : ""}`}
                aria-pressed={freqFilter === "weekly"}
                onClick={() => setFreqFilter("weekly")}
              >
                {translateUi(uiStrings, "weekly_label", lang, lang === "kn" ? "ಸಾಪ್ತಾಹಿಕ" : "Weekly")} ({counts.weekly})
              </button>
            </div>

            <button
              type="button"
              className={`regulars-chip regulars-mobile-filter-toggle${mobileFiltersOpen || periodFilter !== "all" || searchQuery ? " is-active" : ""}`}
              aria-expanded={mobileFiltersOpen || periodFilter !== "all" || Boolean(searchQuery)}
              onClick={() => setMobileFiltersOpen((v) => !v)}
            >
              <span>{translateUi(uiStrings, "filters_label", lang, lang === "kn" ? "ಫಿಲ್ಟರ್" : "Filters")}</span>
              <ChevronDownIcon className={`ui-icon chevron-icon${mobileFiltersOpen ? " is-rotated" : ""}`} />
            </button>
          </div>

          <div className="regulars-secondary-row">
            <div className="regulars-chip-group" role="group" aria-label="Time of day">
              {(
                [
                  { id: "all", key: "all_times", fallback: "All times" },
                  { id: "morning", key: "time_morning", fallback: "Morning" },
                  { id: "afternoon", key: "time_afternoon", fallback: "Afternoon" },
                  { id: "evening", key: "time_evening", fallback: "Evening" },
                  { id: "night", key: "time_night", fallback: "Night" },
                ] as const
              ).map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className={`regulars-chip regulars-chip-subtle${periodFilter === p.id ? " is-active" : ""}`}
                  aria-pressed={periodFilter === p.id}
                  onClick={() => setPeriodFilter(p.id)}
                >
                  {translateUi(uiStrings, p.key, lang, p.fallback)}
                </button>
              ))}
            </div>

            <div className="regulars-search-wrap">
              <input
                type="search"
                className="control regulars-search-input"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={translateUi(
                  uiStrings,
                  "filter_regulars_placeholder",
                  lang,
                  lang === "kn" ? "ನಿಯಮಿತ ಕಾರ್ಯಕ್ರಮ ಹುಡುಕಿ…" : "Filter regular programs…",
                )}
                aria-label={translateUi(
                  uiStrings,
                  "filter_regulars_placeholder",
                  lang,
                  "Filter regular programs",
                )}
              />
              {hasActiveFilters && (
                <button
                  type="button"
                  className="btn btn-sm regulars-reset-btn"
                  onClick={() => {
                    setFreqFilter("all");
                    setPeriodFilter("all");
                    setSearchQuery("");
                    setSelectedTopicId("");
                  }}
                >
                  ✕
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {!loading && baseFilteredGroups.length > 0 && topicBuckets.length > 0 && (
        <div className="regulars-topic-row" role="region" aria-label="Filter or group regular programs by topic">
          <button
            type="button"
            className={`regulars-chip topic-group-toggle${groupByTopic ? " is-active" : ""}`}
            aria-pressed={groupByTopic}
            onClick={() => setGroupByTopic((v) => !v)}
          >
            {translateUi(uiStrings, "by_topic", lang, lang === "kn" ? "ವಿಷಯವಾರು" : "By topic")}
          </button>

          {topicBuckets.length > 1 && (
            <InlinePicker
              className="regulars-topic-select"
              ariaLabel={translateUi(uiStrings, "all_topics", lang, "Filter by topic")}
              value={selectedTopicId}
              options={[
                {
                  value: "",
                  label: translateUi(uiStrings, "all_topics", lang, lang === "kn" ? "ಎಲ್ಲಾ ವಿಷಯಗಳು" : "All topics"),
                  count: baseFilteredGroups.length,
                },
                ...topicBuckets.map((bucket) => ({
                  value: bucket.id,
                  label: bucket.label,
                  count: bucket.items.length,
                  accent: bucket.accent,
                })),
              ]}
              onChange={(nextId) => {
                setSelectedTopicId(nextId);
                if (nextId) {
                  setExpandedTopics((prev) => ({ ...prev, [nextId]: true }));
                }
              }}
            />
          )}
        </div>
      )}

      {loading && <p className="status-inline">Loading…</p>}
      {error && <p className="status-inline error-text">{error}</p>}
      {!loading && !filteredGroups.length && (
        <p className="status-inline">
          {translateUi(uiStrings, "no_programs_found", lang, "No regular programs found for this channel.")}
        </p>
      )}
      {(() => {
        const renderGroupCard = (grp: RegularProgramGroup, idx: number) => {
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
          const latestPlayable = allEpisodes.find((ep) => ep.recordings.length > 0);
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
          const daily = isDailyGroup(grp);
          const normalizedWeekdays = new Set((grp.weekdays || []).map((w) => String(w || "").trim().toLowerCase()));
          const scheduleDaysLabel = formatWeekdaySchedule(
            grp.weekdays,
            daily,
            lang,
            translateUi(uiStrings, "daily_label", lang, lang === "kn" ? "ಪ್ರತಿದಿನ" : "Daily"),
          );
          const useWeekdayStrip = !daily && (grp.weekdays?.length || 0) >= 2 && (grp.weekdays?.length || 0) < 7;

          const handlePlayLatest = (e: React.MouseEvent) => {
            e.stopPropagation();
            if (isGroupPlaying) {
              void togglePlayPause();
              return;
            }
            if (!latestPlayable) return;
            void playArchive(
              {
                stationId: grpStationId,
                stationLabel: getStationLabel(grpStationId, lang),
                date: latestPlayable.date,
                time: latestPlayable.time,
                titleKn: latestPlayable.titleKn,
                titleEn: latestPlayable.titleEn,
                recordings: latestPlayable.recordings,
              },
              settings,
            );
          };

          return (
            <article
              key={key}
              className={`regular-program-card${isOpen ? " is-open" : ""}${isGroupPlaying ? " is-playing" : ""}`}
              data-topic={groupTopic?.id || undefined}
              style={groupStyle}
            >
              <div className="regular-program-head-wrap">
                <button
                  type="button"
                  className="regular-program-head"
                  aria-expanded={isOpen}
                  onClick={() => setOpenKey(isOpen ? null : key)}
                >
                  <div className="regular-program-head-top">
                    <span className="regular-time-pill">{slotTime}</span>
                    {daily ? (
                      <span className="regular-day-pill is-daily">{scheduleDaysLabel}</span>
                    ) : useWeekdayStrip ? (
                      <span
                        className="regular-weekday-strip"
                        title={scheduleDaysLabel}
                        aria-label={scheduleDaysLabel}
                      >
                        {WEEKDAY_STRIP.map((d) => {
                          const active = normalizedWeekdays.has(d.key.toLowerCase());
                          return (
                            <span
                              key={d.key}
                              className={`regular-weekday-dot${active ? " is-active" : ""}`}
                              aria-hidden="true"
                            >
                              {lang === "kn" ? d.kn : d.en}
                            </span>
                          );
                        })}
                      </span>
                    ) : scheduleDaysLabel ? (
                      <span className="regular-day-pill is-weekly">{scheduleDaysLabel}</span>
                    ) : null}
                  </div>

                  <div className="regular-program-head-info">
                    <div className="regular-program-head-title-row">
                      <strong className="regular-program-title">{title}</strong>
                      {isGroupPlaying && playerDate && (
                        <span className="slot-time-badge">
                          ▶ {formatShortDate(playerDate, lang)}
                        </span>
                      )}
                    </div>
                    <div className="regular-program-meta">
                      <span>
                        {episodeCount} {translateUi(uiStrings, "episodes_label", lang, "episodes")}
                      </span>
                      {!groupByTopic && groupTopic?.displayLabel && (
                        <>
                          <span aria-hidden="true">·</span>
                          <span className="regular-topic-label">{groupTopic.displayLabel}</span>
                        </>
                      )}
                    </div>
                  </div>
                </button>

                <div className="regular-head-actions">
                  {latestPlayable && (
                    <button
                      type="button"
                      className={`regular-play-latest-btn${isGroupPlaying && playerPlaying ? " is-playing" : ""}`}
                      aria-label={
                        isGroupPlaying && playerPlaying
                          ? translateUi(uiStrings, "pause", lang, "Pause")
                          : `${translateUi(uiStrings, "play_latest", lang, "Play latest")}: ${title}`
                      }
                      title={
                        isGroupPlaying && playerPlaying
                          ? translateUi(uiStrings, "pause", lang, "Pause")
                          : `${translateUi(uiStrings, "play_latest", lang, "Play latest")} (${formatShortDate(latestPlayable.date, lang)})`
                      }
                      onClick={handlePlayLatest}
                    >
                      {isGroupPlaying && playerBuffering ? (
                        <span className="tile-spinner" aria-hidden="true" />
                      ) : isGroupPlaying && playerPlaying ? (
                        <PauseIcon className="ui-icon" />
                      ) : (
                        <PlayIcon className="ui-icon" />
                      )}
                    </button>
                  )}
                  <button
                    type="button"
                    className="regular-expand-btn"
                    aria-expanded={isOpen}
                    aria-label={isOpen ? "Collapse episodes" : "Expand episodes"}
                    onClick={() => setOpenKey(isOpen ? null : key)}
                  >
                    <ChevronDownIcon className={`ui-icon chevron-icon${isOpen ? " is-rotated" : ""}`} />
                  </button>
                </div>
              </div>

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
        };

        if (groupByTopic && displayBuckets.length > 0) {
          const autoExpandAll = Boolean(selectedTopicId || searchQuery.trim());
          return (
            <div id="regular-programs-groups" className="topic-tree-list" role="tree" aria-label="Regular programs by topic">
              {displayBuckets.map((bucket, bIdx) => {
                const expanded =
                  autoExpandAll ||
                  (bucket.id in expandedTopics ? Boolean(expandedTopics[bucket.id]) : bIdx === 0);
                return (
                  <TopicTreeBranch
                    key={bucket.id}
                    id={bucket.id}
                    label={bucket.label}
                    count={bucket.items.length}
                    accent={bucket.accent}
                    expanded={expanded}
                    onToggle={() =>
                      setExpandedTopics((prev) => ({ ...prev, [bucket.id]: !expanded }))
                    }
                  >
                    <div className="regular-programs-groups topic-tree-cards">
                      {bucket.items.map((grp, idx) => renderGroupCard(grp, idx))}
                    </div>
                  </TopicTreeBranch>
                );
              })}
            </div>
          );
        }

        return (
          <div id="regular-programs-groups" className="regular-programs-groups">
            {filteredGroups.map((grp, idx) => renderGroupCard(grp, idx))}
          </div>
        );
      })()}
    </section>
  );
};
