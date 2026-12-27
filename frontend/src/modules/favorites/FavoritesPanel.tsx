import React, { useEffect } from "react";
import { formatShortDate } from "../../core/dateFormat";
import { translateUi } from "../../core/uiHelpers";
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

  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const playArchive = usePlayerStore((s) => s.playArchive);

  useEffect(() => {
    void resolvePending();
  }, [resolvePending]);

  return (
    <section id="favorites-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>{translateUi(uiStrings, "personal_favorites", lang, "Personal Favorites")}</h2>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={() => void importShared()}>
            {translateUi(uiStrings, "import_shared", lang, "Import shared")}
          </button>
        </div>
      </div>
      {statusText && (
        <p className="status-inline" role="status">
          {statusText}
        </p>
      )}
      <div id="favorites-list" className="favorites-list">
        {!items.length && (
          <p className="status-inline">{translateUi(uiStrings, "no_favorites", lang, "No favorites saved yet.")}</p>
        )}
        {items.map((fav) => {
          const key = makeFavoriteKey(fav.station_id, fav.schedule_date, fav.slot_time);
          const title =
            lang === "kn"
              ? fav.program_kn || fav.program_en || fav.slot_time
              : fav.program_en || fav.program_kn || fav.slot_time;
          const recs = fav.archive_files || [];
          return (
            <article key={key} className="favorite-item">
              <div className="favorite-item-info">
                <strong>{title}</strong>
                <span>
                  {getStationLabel(fav.station_id, lang)} · {formatShortDate(fav.schedule_date, lang)} · {fav.slot_time}
                  {fav.is_live_bookmark && !fav.resolved ? " (Pending archive)" : ""}
                </span>
              </div>
              <div className="dialog-actions">
                {recs.length > 0 && (
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    onClick={() =>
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
                      )
                    }
                  >
                    ▶
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  onClick={() => removeFavorite(fav.station_id, fav.schedule_date, fav.slot_time)}
                >
                  ✕
                </button>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
};
