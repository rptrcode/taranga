import React from "react";
import { formatShortDate } from "../../core/dateFormat";
import { resolveCarouselTopic, translateUi } from "../../core/uiHelpers";
import { InlineTilePlayer } from "../player/InlineTilePlayer";
import { formatBroadcastClockTime, usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";

export const HistoryPanel: React.FC = () => {
  const history = usePlayerStore((s) => s.history);
  const playerMode = usePlayerStore((s) => s.mode);
  const playerPlaying = usePlayerStore((s) => s.isPlaying);
  const playerBuffering = usePlayerStore((s) => s.isBuffering);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);
  const clearHistory = usePlayerStore((s) => s.clearHistory);

  const carouselTopics = useSchedulesStore((s) => s.carouselTopics);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);

  return (
    <section id="history-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>{translateUi(uiStrings, "recently_played", lang, "Recently Played")}</h2>
        <div className="dialog-actions">
          <button type="button" className="btn btn-sm" onClick={clearHistory}>
            {translateUi(uiStrings, "clear_history", lang, "Clear history")}
          </button>
        </div>
      </div>
      <div id="history-list" className="program-grid">
        {!history.length && <p className="status-inline">No recently played episodes yet.</p>}
        {history.map((item) => {
          const title = (lang === "kn" ? item.titleKn || item.titleEn : item.titleEn || item.titleKn) || item.time;
          const isCurrent =
            playerMode === "archive" &&
            playerStationId === item.stationId &&
            playerDate === item.date &&
            playerTime === item.time;
          const topic = resolveCarouselTopic(
            { heading: title, program_kn: item.titleKn, program_en: item.titleEn },
            carouselTopics,
            lang,
          );
          const cardStyle: React.CSSProperties = {};
          if (topic?.accent) (cardStyle as Record<string, string>)["--topic-accent"] = topic.accent;
          if (topic?.icon_svg) (cardStyle as Record<string, string>)["--topic-icon"] = `url("${topic.icon_svg}")`;

          const handlePlay = () => {
            if (isCurrent) {
              void togglePlayPause();
            } else {
              void playArchive(
                {
                  stationId: item.stationId,
                  stationLabel: item.stationLabel,
                  date: item.date,
                  time: item.time,
                  titleKn: item.titleKn,
                  titleEn: item.titleEn,
                  recordings: item.recordings,
                  startIndex: item.currentIndex,
                  seekSeconds: item.currentTime,
                },
                settings,
              );
            }
          };

          return (
            <article
              key={item.key}
              className={`program-card${isCurrent ? " is-playing" : ""}`}
              data-topic={topic?.id || "default"}
              style={cardStyle}
              role="button"
              tabIndex={0}
              onClick={handlePlay}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  handlePlay();
                }
              }}
            >
              <div className="program-card-top">
                <div className="program-card-meta">
                  <span className="slot-time-badge">
                    {formatShortDate(item.date, lang)} · {item.time}
                  </span>
                  <span className="clips-badge">{item.stationLabel}</span>
                  {!isCurrent && item.currentTime > 5 && (
                    <span className="card-resume-badge">
                      ↺{" "}
                      {formatBroadcastClockTime(
                        item.time,
                        item.recordings?.[item.currentIndex] || item.recordings?.[0],
                        item.currentTime,
                      )}
                    </span>
                  )}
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
                  <h3 className="program-card-title">{title}</h3>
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
