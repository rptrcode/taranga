import React, { useEffect, useMemo, useRef } from "react";
import { formatShortDate } from "../../core/dateFormat";
import { ShareIcon } from "../../core/Icons";
import { pickStrictLocalizedText, pickStrictStationLabel, resolveStrictTagLabel } from "../../core/langFilter";
import type { ScheduleSlot } from "../../core/types";
import { resolveCarouselTopic, translateUi } from "../../core/uiHelpers";
import { useAuthStore } from "../auth/authStore";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
import { usePlayerStore } from "../player/playerStore";
import { useRegularProgramsStore } from "../regular_programs/regularProgramsStore";
import { extractArchiveFiles, useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { useTagsStore } from "../tags/tagsStore";
import { type SearchScope, useSearchStore } from "./searchStore";

interface SearchPanelProps {
  onOpenScheduleSlot: (stationId: string, date: string) => void;
  onOpenTag: (tag: string) => void;
  onOpenRegulars: (stationId?: string) => void;
}

export const SearchPanel: React.FC<SearchPanelProps> = ({
  onOpenScheduleSlot,
  onOpenTag,
  onOpenRegulars,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);

  const query = useSearchStore((s) => s.query);
  const scope = useSearchStore((s) => s.scope);
  const stationId = useSearchStore((s) => s.stationId);
  const searchLang = useSearchStore((s) => s.lang);
  const recordedOnly = useSearchStore((s) => s.recordedOnly);
  const programHits = useSearchStore((s) => s.programHits);
  const transcriptHits = useSearchStore((s) => s.transcriptHits);
  const loading = useSearchStore((s) => s.loading);
  const hasSearched = useSearchStore((s) => s.hasSearched);
  const statusText = useSearchStore((s) => s.statusText);
  const setFilters = useSearchStore((s) => s.setFilters);
  const clearSearch = useSearchStore((s) => s.clearSearch);
  const runSearch = useSearchStore((s) => s.runSearch);

  const stations = useSchedulesStore((s) => s.stations);
  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const carouselTopics = useSchedulesStore((s) => s.carouselTopics);
  const tagTranslations = useSchedulesStore((s) => s.tagTranslations);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const isAdmin = useAuthStore((s) => s.authenticated);

  const playerMode = usePlayerStore((s) => s.mode);
  const playerPlaying = usePlayerStore((s) => s.isPlaying);
  const playerBuffering = usePlayerStore((s) => s.isBuffering);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);

  const regularGroups = useRegularProgramsStore((s) => s.groups);
  const loadRegularPrograms = useRegularProgramsStore((s) => s.load);
  const tags = useTagsStore((s) => s.tags);
  const loadTags = useTagsStore((s) => s.loadTags);

  useEffect(() => {
    inputRef.current?.focus();
    if (!tags.length) void loadTags();
    if (!regularGroups.length && activeStationId) {
      void loadRegularPrograms(activeStationId);
    }
  }, [tags.length, loadTags, regularGroups.length, activeStationId, loadRegularPrograms]);

  const cleanQuery = query.trim().toLowerCase();
  const hasQuery = cleanQuery.length >= 2;

  const matchingRegulars = useMemo(() => {
    if (!hasQuery) return [];
    return regularGroups.filter((grp) => {
      if (stationId && grp.station_id && grp.station_id !== stationId) return false;
      const progObj = typeof grp.program === "object" && grp.program ? grp.program : null;
      const titleObj = typeof grp.title === "object" && grp.title ? grp.title : null;
      const haystack = [
        grp.time || grp.slot_time,
        progObj?.kn,
        progObj?.en,
        progObj?.rom,
        titleObj?.kn,
        titleObj?.en,
        grp.title_kn,
        grp.title_en,
        ...(grp.tags || []),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(cleanQuery);
    });
  }, [hasQuery, regularGroups, stationId, cleanQuery]);

  const matchingTags = useMemo(() => {
    if (!hasQuery) return [];
    return tags
      .map((t) => {
        const label = resolveStrictTagLabel(t.tag, lang, tagTranslations);
        if (!label && !isAdmin) return null;
        return { tag: t.tag, count: t.count, label: label || t.tag };
      })
      .filter((item): item is { tag: string; count: number; label: string } => {
        if (!item) return false;
        return item.label.toLowerCase().includes(cleanQuery) || item.tag.toLowerCase().includes(cleanQuery);
      });
  }, [hasQuery, tags, lang, tagTranslations, isAdmin, cleanQuery]);

  const showPrograms = scope === "all" || scope === "programs";
  const showTranscripts = scope === "all" || scope === "transcripts";
  const showRegulars = scope === "all" || scope === "regulars";
  const showTags = scope === "all" || scope === "tags";

  const scopeItems: Array<{ id: SearchScope; label: string; count?: number }> = [
    {
      id: "all",
      label: translateUi(uiStrings, "all_label", lang, lang === "kn" ? "ಎಲ್ಲಾ" : "All"),
      count:
        hasQuery && hasSearched
          ? programHits.length + transcriptHits.length + matchingRegulars.length + matchingTags.length
          : undefined,
    },
    {
      id: "programs",
      label: translateUi(uiStrings, "programs", lang, "Programs"),
      count: hasQuery && hasSearched ? programHits.length : undefined,
    },
    {
      id: "transcripts",
      label: translateUi(uiStrings, "transcript_search", lang, "Spoken"),
      count: hasQuery && hasSearched ? transcriptHits.length : undefined,
    },
    {
      id: "regulars",
      label: translateUi(uiStrings, "regulars", lang, "Regulars"),
      count: hasQuery ? matchingRegulars.length : undefined,
    },
    {
      id: "tags",
      label: translateUi(uiStrings, "tags", lang, "Tags"),
      count: hasQuery ? matchingTags.length : undefined,
    },
  ];

  const handleScopeChange = (nextScope: SearchScope) => {
    setFilters({ scope: nextScope });
    if (query.trim().length >= 2 && (nextScope === "all" || nextScope === "programs" || nextScope === "transcripts")) {
      void runSearch();
    }
  };

  const resolveSlotTitle = (slot: ScheduleSlot) => {
    const titleKn =
      pickStrictLocalizedText(slot.heading || slot.program, "kn") ||
      pickStrictLocalizedText(slot.program_kn, "kn") ||
      "";
    const titleEn =
      pickStrictLocalizedText(slot.heading || slot.program, "en") ||
      pickStrictLocalizedText(slot.program_en || slot.program_rom, "en") ||
      "";
    return {
      titleKn,
      titleEn,
      displayTitle: (lang === "kn" ? titleKn || titleEn : titleEn || titleKn) || slot.time,
    };
  };

  const totalVisibleMatches =
    (showPrograms ? programHits.length : 0) +
    (showTranscripts ? transcriptHits.length : 0) +
    (showRegulars ? matchingRegulars.length : 0) +
    (showTags ? matchingTags.length : 0);

  return (
    <section id="search-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>{translateUi(uiStrings, "search_btn", lang, "Search")}</h2>
      </div>

      <form
        className="unified-search-form"
        onSubmit={(e) => {
          e.preventDefault();
          void runSearch();
        }}
      >
        <div className="unified-search-input-row">
          <input
            ref={inputRef}
            id="unified-search-input"
            type="search"
            className="control unified-search-input"
            placeholder={translateUi(
              uiStrings,
              "unified_search_placeholder",
              lang,
              "Search programs, spoken transcripts, regulars, or tags…",
            )}
            aria-label={translateUi(uiStrings, "search_btn", lang, "Search")}
            value={query}
            onChange={(e) => setFilters({ query: e.target.value })}
          />
          {query && (
            <button
              type="button"
              className="btn btn-sm btn-icon"
              aria-label="Clear search"
              title="Clear search"
              onClick={clearSearch}
            >
              ✕
            </button>
          )}
          <button type="submit" className="btn btn-primary" disabled={loading}>
            {translateUi(uiStrings, "search_btn", lang, "Search")}
          </button>
        </div>

        <div className="search-scope-strip" role="tablist" aria-label="Search scope">
          {scopeItems.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={scope === item.id}
              className={`regulars-chip${scope === item.id ? " is-active" : ""}`}
              onClick={() => handleScopeChange(item.id)}
            >
              {item.label}
              {item.count !== undefined ? ` (${item.count})` : ""}
            </button>
          ))}
        </div>

        {(showPrograms || showTranscripts || showRegulars) && (
          <div className="unified-search-filters">
            <select
              className="control"
              aria-label="Filter by station"
              value={stationId}
              onChange={(e) => setFilters({ stationId: e.target.value })}
            >
              <option value="">All stations</option>
              {stations.map((st) => (
                <option key={st.id} value={st.id}>
                  {pickStrictStationLabel(st, lang)}
                </option>
              ))}
            </select>

            {showTranscripts && (
              <select
                className="control"
                aria-label="Transcript language"
                value={searchLang}
                onChange={(e) => setFilters({ lang: e.target.value })}
              >
                <option value="all">All languages</option>
                <option value="kn">ಕನ್ನಡ</option>
                <option value="en">English</option>
              </select>
            )}

            {(showPrograms || showTranscripts) && (
              <label className="transcript-search-check">
                <input
                  type="checkbox"
                  checked={recordedOnly}
                  onChange={(e) => setFilters({ recordedOnly: e.target.checked })}
                />
                <span>{translateUi(uiStrings, "recorded_only", lang, "Recorded only")}</span>
              </label>
            )}
          </div>
        )}
      </form>

      {statusText && (
        <p className="status-inline" role="status">
          {statusText}
        </p>
      )}

      {!hasQuery && !loading && (
        <p className="status-inline">
          Type a program name, spoken phrase, regular show, or tag and press Search.
        </p>
      )}

      {hasQuery && hasSearched && !loading && totalVisibleMatches === 0 && (
        <p className="status-inline">No matches found for &ldquo;{query.trim()}&rdquo;.</p>
      )}

      {showTags && matchingTags.length > 0 && (
        <div className="search-result-group">
          <div className="section-mini-header">
            <span>
              {translateUi(uiStrings, "tags", lang, "Tags")} ({matchingTags.length})
            </span>
          </div>
          <div className="search-tag-chips">
            {matchingTags.map((t) => (
              <button
                key={t.tag}
                type="button"
                className="regulars-chip"
                onClick={() => onOpenTag(t.tag)}
              >
                {t.label} ({t.count})
              </button>
            ))}
          </div>
        </div>
      )}

      {showRegulars && matchingRegulars.length > 0 && (
        <div className="search-result-group">
          <div className="section-mini-header">
            <span>
              {translateUi(uiStrings, "regular_programs", lang, "Regular Programs")} ({matchingRegulars.length})
            </span>
          </div>
          <div className="program-grid">
            {matchingRegulars.slice(0, 16).map((grp, idx) => {
              const slotTime = grp.time || grp.slot_time || "";
              const title =
                pickStrictLocalizedText(grp.program || grp.title, lang) ||
                (lang === "kn" ? grp.title_kn || grp.title_en : grp.title_en || grp.title_kn) ||
                slotTime;
              const grpStationId = grp.station_id || activeStationId;
              return (
                <article
                  key={`${grpStationId}-${slotTime}-${idx}`}
                  className="program-card"
                  data-topic="default"
                  role="button"
                  tabIndex={0}
                  onClick={() => onOpenRegulars(grpStationId)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onOpenRegulars(grpStationId);
                    }
                  }}
                >
                  <div className="program-card-top">
                    <div className="program-card-meta">
                      {slotTime && <span className="slot-time-badge">{slotTime}</span>}
                      {grpStationId && <span className="clips-badge">{getStationLabel(grpStationId, lang)}</span>}
                    </div>
                  </div>
                  <h3 className="program-card-title">{title}</h3>
                </article>
              );
            })}
          </div>
        </div>
      )}

      {showPrograms && programHits.length > 0 && (
        <div className="search-result-group">
          <div className="section-mini-header">
            <span>
              {translateUi(uiStrings, "programs", lang, "Programs")} ({programHits.length})
            </span>
          </div>
          <div className="program-grid">
            {programHits.slice(0, 24).map((hit, idx) => {
              const hitStationId = String(hit.station_id || hit.stationId || "");
              const hitDate = String(hit.schedule_date || hit.date || "");
              const hitTime = String(hit.slot_time || hit.time || "");
              const hitSlot = (hit.slot as ScheduleSlot | undefined) || (hit as unknown as ScheduleSlot);
              const { titleKn, titleEn, displayTitle } = resolveSlotTitle(hitSlot);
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
                      {Array.isArray(hit.syndicated_stations) && hit.syndicated_stations.length > 1 && (
                        <span className="clips-badge">
                          {hit.syndicated_stations.length} {translateUi(uiStrings, "stations_label", lang, "stations")}
                        </span>
                      )}
                    </div>
                    <div className="card-icon-actions" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        className="card-action-btn"
                        aria-label="Open station schedule"
                        title="Open station schedule"
                        onClick={() => onOpenScheduleSlot(hitStationId, hitDate)}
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
        </div>
      )}

      {showTranscripts && transcriptHits.length > 0 && (
        <div className="search-result-group">
          <div className="section-mini-header">
            <span>
              {translateUi(uiStrings, "transcript_search_title", lang, "Spoken Transcripts")} ({transcriptHits.length})
            </span>
          </div>
          <div className="program-grid">
            {transcriptHits.map((hit, idx) => {
              const hitDate = String(hit.date || hit.schedule_date || "");
              const hitTime = String(hit.time || hit.slot_time || "");
              const recs = hit.archive_files || [];
              const hasRec = recs.length > 0;
              const isCurrent =
                playerMode === "archive" &&
                playerStationId === hit.station_id &&
                playerDate === hitDate &&
                playerTime === hitTime &&
                Boolean(hitDate || hitTime);
              const firstLine = (raw?: string) => String(raw || "").split("\n")[0].trim();
              const titleKn = firstLine(hit.program_kn);
              const titleEn = firstLine(hit.program_en || hit.program_rom);
              const displayTitle = lang === "kn" ? titleKn || titleEn : titleEn || titleKn;
              const topic = resolveCarouselTopic(
                { heading: displayTitle || hit.snippet, subheading: hit.snippet },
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
                      stationId: hit.station_id,
                      stationLabel: getStationLabel(hit.station_id, lang),
                      date: hitDate,
                      time: hitTime,
                      titleKn: titleKn || hit.snippet.slice(0, 60),
                      titleEn: titleEn || hit.snippet.slice(0, 60),
                      recordings: recs,
                      seekSeconds: hit.seek_seconds,
                    },
                    settings,
                  );
                }
              };

              return (
                <article
                  key={`${hit.station_id}-${hitDate}-${hitTime}-${hit.filename || ""}-${hit.line_no || idx}-${idx}`}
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
                      {(hitDate || hitTime) && (
                        <span className="slot-time-badge">
                          {hitDate ? formatShortDate(hitDate, lang) : ""}
                          {hitDate && hitTime ? " · " : ""}
                          {hitTime}
                        </span>
                      )}
                      <span className="clips-badge">{getStationLabel(hit.station_id, lang)}</span>
                      {!hasRec && <span className="no-audio-badge">No audio</span>}
                    </div>
                    {hitDate && (
                      <div className="card-icon-actions" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          className="card-action-btn"
                          aria-label="Open station schedule"
                          title="Open station schedule"
                          onClick={() => onOpenScheduleSlot(hit.station_id, hitDate)}
                        >
                          <ShareIcon />
                        </button>
                      </div>
                    )}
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
                      {displayTitle && <h3 className="program-card-title">{displayTitle}</h3>}
                      <p className="program-card-sub">{hit.snippet}</p>
                    </div>
                  </div>

                  {isCurrent && <InlineTilePlayer />}
                </article>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
};
