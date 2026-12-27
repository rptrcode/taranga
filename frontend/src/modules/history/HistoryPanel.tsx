import React from "react";
import { formatClockSeconds, formatShortDate } from "../../core/dateFormat";
import { translateUi } from "../../core/uiHelpers";
import { usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";

export const HistoryPanel: React.FC = () => {
  const history = usePlayerStore((s) => s.history);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const clearHistory = usePlayerStore((s) => s.clearHistory);

  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);

  return (
    <section id="history-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>{translateUi(uiStrings, "recently_played", lang, "Recently Played")}</h2>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={clearHistory}>
            {translateUi(uiStrings, "clear_history", lang, "Clear history")}
          </button>
        </div>
      </div>
      <div id="history-list" className="favorites-list">
        {!history.length && <p className="status-inline">No recently played episodes yet.</p>}
        {history.map((item) => {
          const title = lang === "kn" ? item.titleKn || item.titleEn : item.titleEn || item.titleKn;
          return (
            <article key={item.key} className="favorite-item">
              <div>
                <strong>{title || item.time}</strong>
                <div className="status-inline">
                  {item.stationLabel} · {formatShortDate(item.date, lang)} · {item.time} · Resume at{" "}
                  {formatClockSeconds(item.currentTime || 0)}
                </div>
              </div>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={() =>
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
                  )
                }
              >
                ▶ Resume
              </button>
            </article>
          );
        })}
      </div>
    </section>
  );
};
