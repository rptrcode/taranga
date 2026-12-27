import React, { useEffect } from "react";
import { pickStrictLocalizedText, pickStrictStationLabel } from "../../core/langFilter";
import { translateUi } from "../../core/uiHelpers";
import { usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { useOnNowStore } from "./onNowStore";

export const OnNowPanel: React.FC = () => {
  const entries = useOnNowStore((s) => s.entries);
  const istClock = useOnNowStore((s) => s.istClock);
  const loading = useOnNowStore((s) => s.loading);
  const error = useOnNowStore((s) => s.error);
  const refresh = useOnNowStore((s) => s.refresh);

  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const getStationById = useSchedulesStore((s) => s.getStationById);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const playLive = usePlayerStore((s) => s.playLive);

  useEffect(() => {
    void refresh();
    const id = setInterval(() => void refresh(), 60_000);
    return () => clearInterval(id);
  }, [refresh]);

  return (
    <section id="on-now-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>
          <span>{translateUi(uiStrings, "on_now_title", lang, "What's On Now Across Stations")}</span>
          {istClock && <span className="on-now-clock"> ({istClock} IST)</span>}
        </h2>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={() => void refresh()}>
            {translateUi(uiStrings, "refresh", lang, "Refresh")}
          </button>
        </div>
      </div>
      {loading && <p className="status-inline">Loading…</p>}
      {error && <p className="status-inline error-text">{error}</p>}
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
            ? pickStrictLocalizedText(entry.current.heading || entry.current.program, lang) || entry.current.time
            : "—";
          const nextTitle = entry.next
            ? pickStrictLocalizedText(entry.next.heading || entry.next.program, lang) || entry.next.time
            : "";

          return (
            <article key={entry.station_id} className="on-now-card">
              <div className="on-now-card-head">
                <strong>{label}</strong>
                {stMeta.live_stream_url && (
                  <button
                    type="button"
                    className="btn btn-sm btn-live"
                    onClick={() => void playLive(stMeta, label, settings)}
                  >
                    ● {translateUi(uiStrings, "live", lang, "Live")}
                  </button>
                )}
              </div>
              <div className="on-now-current">
                <span className="slot-time">{entry.current?.time || ""}</span> {curTitle}
              </div>
              {nextTitle && (
                <div className="on-now-next">
                  Next ({entry.next?.time}): {nextTitle}
                </div>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
};
