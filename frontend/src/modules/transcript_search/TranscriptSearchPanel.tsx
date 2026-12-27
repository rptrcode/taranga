import React from "react";
import { formatShortDate } from "../../core/dateFormat";
import { pickStrictStationLabel } from "../../core/langFilter";
import { translateUi } from "../../core/uiHelpers";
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
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const playArchive = usePlayerStore((s) => s.playArchive);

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
      <div className="transcript-search-results">
        {hits.map((hit, idx) => {
          const recs = hit.archive_files || [];
          return (
            <article key={`${hit.station_id}-${hit.schedule_date}-${hit.slot_time}-${idx}`} className="favorite-item">
              <div>
                <strong>
                  {getStationLabel(hit.station_id, lang)} · {formatShortDate(hit.schedule_date, lang)}{" "}
                  {hit.slot_time || ""}
                </strong>
                <p className="transcript-snippet">{hit.snippet}</p>
              </div>
              {recs.length > 0 && (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={() =>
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
                    )
                  }
                >
                  ▶ Play
                </button>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
};
