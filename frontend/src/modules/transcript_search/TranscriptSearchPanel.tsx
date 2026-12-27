import React from "react";
import { formatShortDate } from "../../core/dateFormat";
import { pickStrictStationLabel } from "../../core/langFilter";
import { resolveCarouselTopic, translateUi } from "../../core/uiHelpers";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
import { usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { useTranscriptSearchStore } from "./transcriptSearchStore";

export const TranscriptSearchPanel: React.FC = () => {
  const query = useTranscriptSearchStore((s) => s.query);
  const stationId = useTranscriptSearchStore((s) => s.stationId);
  const searchLang = useTranscriptSearchStore((s) => s.lang);
  const recordedOnly = useTranscriptSearchStore((s) => s.recordedOnly);
  const hits = useTranscriptSearchStore((s) => s.hits);
  const loading = useTranscriptSearchStore((s) => s.loading);
  const statusText = useTranscriptSearchStore((s) => s.statusText);
  const setFilters = useTranscriptSearchStore((s) => s.setFilters);
  const runSearch = useTranscriptSearchStore((s) => s.runSearch);

  const stations = useSchedulesStore((s) => s.stations);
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
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);

  return (
    <section id="transcript-search-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>{translateUi(uiStrings, "transcript_search_title", lang, "Search Spoken Transcripts")}</h2>
      </div>
      <form
        className="transcript-search-form"
        onSubmit={(e) => {
          e.preventDefault();
          void runSearch();
        }}
      >
        <input
          type="search"
          className="control transcript-search-input"
          placeholder={translateUi(
            uiStrings,
            "transcript_search_placeholder",
            lang,
            "Search inside Kannada or English transcripts…",
          )}
          value={query}
          onChange={(e) => setFilters({ query: e.target.value })}
        />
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
        <label className="transcript-search-check">
          <input
            type="checkbox"
            checked={recordedOnly}
            onChange={(e) => setFilters({ recordedOnly: e.target.checked })}
          />
          <span>{translateUi(uiStrings, "recorded_only", lang, "Recorded only")}</span>
        </label>
        <button type="submit" className="btn btn-primary" disabled={loading}>
          {translateUi(uiStrings, "search_btn", lang, "Search")}
        </button>
      </form>
      {statusText && (
        <p className="status-inline" role="status">
          {statusText}
        </p>
      )}
      <div className="program-grid">
        {hits.map((hit, idx) => {
          const recs = hit.archive_files || [];
          const hasRec = recs.length > 0;
          const isCurrent =
            playerMode === "archive" &&
            playerStationId === hit.station_id &&
            playerDate === hit.schedule_date &&
            playerTime === (hit.slot_time || "");
          const topic = resolveCarouselTopic({ heading: hit.snippet }, carouselTopics, lang);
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
                  date: hit.schedule_date,
                  time: hit.slot_time || "",
                  titleKn: hit.snippet.slice(0, 60),
                  titleEn: hit.snippet.slice(0, 60),
                  recordings: recs,
                  seekSeconds: hit.seek_seconds,
                },
                settings,
              );
            }
          };

          return (
            <article
              key={`${hit.station_id}-${hit.schedule_date}-${hit.slot_time}-${idx}`}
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
                    {formatShortDate(hit.schedule_date, lang)} {hit.slot_time || ""}
                  </span>
                  <span className="clips-badge">{getStationLabel(hit.station_id, lang)}</span>
                  {!hasRec && <span className="no-audio-badge">No audio</span>}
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
                  <p className="program-card-sub">{hit.snippet}</p>
                </div>
              </div>

              {isCurrent && <InlineTilePlayer />}
            </article>
          );
        })}
      </div>
    </section>
  );
};
