import React, { useEffect } from "react";
import { pickStrictLocalizedText, pickStrictStationLabel } from "../../core/langFilter";
import { resolveCarouselTopic, translateUi } from "../../core/uiHelpers";
import { usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { useSyncJobsStore } from "../sync_jobs/syncJobsStore";
import { useOnNowStore } from "./onNowStore";

export const OnNowPanel: React.FC = () => {
  const entries = useOnNowStore((s) => s.entries);
  const istClock = useOnNowStore((s) => s.istClock);
  const loading = useOnNowStore((s) => s.loading);
  const error = useOnNowStore((s) => s.error);
  const refresh = useOnNowStore((s) => s.refresh);
  const publicCapture = useSyncJobsStore((s) => s.publicCapture);
  const fetchPublicCaptureStatus = useSyncJobsStore((s) => s.fetchPublicCaptureStatus);

  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const carouselTopics = useSchedulesStore((s) => s.carouselTopics);
  const getStationById = useSchedulesStore((s) => s.getStationById);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const playerMode = usePlayerStore((s) => s.mode);
  const playerPlaying = usePlayerStore((s) => s.isPlaying);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playLive = usePlayerStore((s) => s.playLive);
  const stopAll = usePlayerStore((s) => s.stopAll);

  useEffect(() => {
    void refresh();
    void fetchPublicCaptureStatus();
    const id = setInterval(() => {
      void refresh();
      void fetchPublicCaptureStatus();
    }, 60_000);
    return () => clearInterval(id);
  }, [refresh, fetchPublicCaptureStatus]);

  return (
    <section id="on-now-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <div className="on-now-title-row">
          <h2>{translateUi(uiStrings, "on_now_title", lang, "What's On Now Across Stations")}</h2>
          {istClock && <span className="on-now-clock">🕒 {istClock} IST</span>}
          {publicCapture?.available && (
            <span
              className={`capture-status-pill${publicCapture.shravana_active && publicCapture.capturing_count > 0 ? " is-live" : " is-down"}`}
              aria-label="Live OCI capture status"
            >
              <span className="capture-pulse-dot" aria-hidden="true" />
              {publicCapture.shravana_active && publicCapture.capturing_count > 0
                ? `${publicCapture.capturing_count}${publicCapture.total_stations > 0 ? ` / ${publicCapture.total_stations}` : ""} ${translateUi(uiStrings, "streams_capturing", lang, "streams capturing")}`
                : translateUi(uiStrings, "capture_offline", lang, "Capture offline")}
            </span>
          )}
        </div>
        <div className="dialog-actions">
          <button type="button" className="btn btn-sm" onClick={() => void refresh()} disabled={loading}>
            {loading ? "Refreshing…" : `↻ ${translateUi(uiStrings, "refresh", lang, "Refresh")}`}
          </button>
        </div>
      </div>
      {error && (
        <div className="app-banner is-error sync-banner" role="alert">
          <span>{error}</span>
          <button type="button" className="app-banner-close" aria-label="Dismiss On Now error" onClick={() => useOnNowStore.setState({ error: "" })}>×</button>
        </div>
      )}
      <div id="on-now-grid" className="on-now-grid">
        {entries.map((entry) => {
          const stMeta = getStationById(entry.station_id) || {
            id: entry.station_id,
            name: entry.name || entry.station_name || entry.station_id,
            name_kn: entry.name_kn || entry.station_name_kn,
            live_stream_url: entry.live_stream_url,
          };
          const label = pickStrictStationLabel(stMeta, lang);
          const curTitle = entry.current
            ? pickStrictLocalizedText(entry.current, lang) || entry.current.time
            : "—";
          const nextTitle = entry.next
            ? pickStrictLocalizedText(entry.next, lang) || entry.next.time
            : "";
          const currentDetail = pickStrictLocalizedText(entry.current?.subheading, lang);
          const nextDetail = pickStrictLocalizedText(entry.next?.subheading, lang);
          const isLiveHere = playerMode === "live" && playerStationId === entry.station_id && playerPlaying;
          const topic = entry.current
            ? resolveCarouselTopic(
                { heading: curTitle, program: entry.current, subheading: currentDetail },
                carouselTopics,
                lang,
              )
            : null;
          const cardStyle: React.CSSProperties = {};
          if (topic?.accent) (cardStyle as Record<string, string>)["--topic-accent"] = topic.accent;

          return (
            <article
              key={entry.station_id}
              className={`on-now-card${isLiveHere ? " is-live-playing" : ""}`}
              style={cardStyle}
            >
              <div className="on-now-card-head">
                <div className="on-now-station-meta">
                  <strong>{label}</strong>
                  {topic?.displayLabel && <span className="card-topic-eyebrow">{topic.displayLabel}</span>}
                </div>
                {stMeta.live_stream_url && (
                  <button
                    type="button"
                    className={`btn btn-sm btn-live${isLiveHere ? " is-active" : ""}`}
                    onClick={() => (isLiveHere ? stopAll() : void playLive(stMeta, label, settings))}
                  >
                    {isLiveHere ? (
                      <>
                        <span className="eq-bars" aria-hidden="true">
                          <span />
                          <span />
                          <span />
                        </span>{" "}
                        {translateUi(uiStrings, "stop", lang, "Stop")}
                      </>
                    ) : (
                      <>● {translateUi(uiStrings, "live", lang, "Live")}</>
                    )}
                  </button>
                )}
              </div>

              <div className="on-now-current">
                {entry.current?.time && <span className="slot-time-badge">{entry.current.time}</span>}
                <div className="on-now-program">
                  <span className="on-now-current-title">{curTitle}</span>
                  {currentDetail && <span>{currentDetail}</span>}
                </div>
              </div>

              {nextTitle && (
                <div className="on-now-next">
                  <span className="on-now-next-label">Next {entry.next?.time || ""}</span>
                  <div className="on-now-program">
                    <span>{nextTitle}</span>
                    {nextDetail && <span>{nextDetail}</span>}
                  </div>
                </div>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
};
