import React, { useEffect, useState } from "react";
import { formatShortDate } from "../../core/dateFormat";
import { pickStrictLocalizedText } from "../../core/langFilter";
import { translateUi } from "../../core/uiHelpers";
import { usePlayerStore } from "../player/playerStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { useRegularProgramsStore } from "./regularProgramsStore";

export const RegularProgramsPanel: React.FC = () => {
  const groups = useRegularProgramsStore((s) => s.groups);
  const loading = useRegularProgramsStore((s) => s.loading);
  const error = useRegularProgramsStore((s) => s.error);
  const load = useRegularProgramsStore((s) => s.load);

  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const [openKey, setOpenKey] = useState<string | null>(null);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section id="regular-programs-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>
          {translateUi(uiStrings, "regular_programs", lang, "Regular Programs")} ({groups.length})
        </h2>
      </div>
      {loading && <p className="status-inline">Loading…</p>}
      {error && <p className="status-inline error-text">{error}</p>}
      <div id="regular-programs-groups" className="regular-programs-groups">
        {groups.map((grp, idx) => {
          const slotTime = grp.time || grp.slot_time || "";
          const key = `${grp.station_id}|${slotTime}|${idx}`;
          const title =
            pickStrictLocalizedText(grp.program || grp.title, lang) ||
            (lang === "kn" ? grp.title_kn || grp.title_en : grp.title_en || grp.title_kn) ||
            slotTime;
          const isOpen = openKey === key;
          const episodes = grp.episodes || [];
          const episodeCount = episodes.length || grp.recorded_days_count || grp.days_count || (grp.dates?.length ?? 0);
          return (
            <article key={key} className="regular-program-card">
              <button
                type="button"
                className="regular-program-head"
                aria-expanded={isOpen}
                onClick={() => setOpenKey(isOpen ? null : key)}
              >
                <div>
                  <strong>{title}</strong>
                  <div className="status-inline">
                    {getStationLabel(grp.station_id, lang)} · {slotTime} · {episodeCount} episodes
                  </div>
                </div>
                <span>{isOpen ? "▾" : "▸"}</span>
              </button>
              {isOpen && (
                <div className="regular-episodes-list">
                  {episodes.length > 0
                    ? episodes.map((ep, eIdx) => {
                        const epRecs = ep.archive_files || [];
                        const epSub = pickStrictLocalizedText(ep.subheading || ep.program, lang);
                        return (
                          <div key={`${ep.date}-${ep.time}-${eIdx}`} className="favorite-item">
                            <div>
                              <strong>{formatShortDate(ep.date, lang)}</strong> · {ep.time}
                              {epSub ? ` — ${epSub}` : ""}
                            </div>
                            {epRecs.length > 0 && (
                              <button
                                type="button"
                                className="btn btn-sm btn-primary"
                                onClick={() =>
                                  void playArchive(
                                    {
                                      stationId: grp.station_id,
                                      stationLabel: getStationLabel(grp.station_id, lang),
                                      date: ep.date,
                                      time: ep.time,
                                      titleKn: grp.title_kn || title,
                                      titleEn: grp.title_en || title,
                                      recordings: epRecs,
                                    },
                                    settings,
                                  )
                                }
                              >
                                ▶
                              </button>
                            )}
                          </div>
                        );
                      })
                    : (grp.recorded_dates || grp.dates || []).slice(-10).reverse().map((d) => (
                        <div key={d} className="favorite-item">
                          <div>
                            <strong>{formatShortDate(d, lang)}</strong> · {slotTime}
                          </div>
                        </div>
                      ))}
                </div>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
};
