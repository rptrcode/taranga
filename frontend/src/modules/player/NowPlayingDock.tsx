import React from "react";
import { formatClockSeconds, getCurrentIstHHMM, getTodayIstIso } from "../../core/dateFormat";
import { useToastStore } from "../../core/toastStore";
import { useAuthStore } from "../auth/authStore";
import { useFavoritesStore } from "../favorites/favoritesStore";
import { useRemindersStore } from "../reminders/remindersStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { buildTaggedDownloadUrl, parseCsvNumbers, usePlayerStore } from "./playerStore";

export const NowPlayingDock: React.FC = () => {
  const mode = usePlayerStore((s) => s.mode);
  const isPlaying = usePlayerStore((s) => s.isPlaying);
  const isBuffering = usePlayerStore((s) => s.isBuffering);
  const stationId = usePlayerStore((s) => s.stationId);
  const stationLabel = usePlayerStore((s) => s.stationLabel);
  const date = usePlayerStore((s) => s.date);
  const time = usePlayerStore((s) => s.time);
  const titleKn = usePlayerStore((s) => s.titleKn);
  const titleEn = usePlayerStore((s) => s.titleEn);
  const recordings = usePlayerStore((s) => s.recordings);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const currentTime = usePlayerStore((s) => s.currentTime);
  const duration = usePlayerStore((s) => s.duration);
  const playbackRate = usePlayerStore((s) => s.playbackRate);
  const catchupAutoplay = usePlayerStore((s) => s.catchupAutoplay);
  const sleepMinutes = usePlayerStore((s) => s.sleepMinutesRemaining);
  const liveStatusText = usePlayerStore((s) => s.liveStatusText);

  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);
  const stopAll = usePlayerStore((s) => s.stopAll);
  const seekBy = usePlayerStore((s) => s.seekBy);
  const seekTo = usePlayerStore((s) => s.seekTo);
  const prevTrack = usePlayerStore((s) => s.prevTrack);
  const nextTrack = usePlayerStore((s) => s.nextTrack);
  const stepPlaybackRate = usePlayerStore((s) => s.stepPlaybackRate);
  const toggleCatchupAutoplay = usePlayerStore((s) => s.toggleCatchupAutoplay);
  const cycleSleepTimer = usePlayerStore((s) => s.cycleSleepTimer);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const isAdmin = useAuthStore((s) => s.authenticated);
  const setLiveMode = useSchedulesStore((s) => s.setLiveMode);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);
  const openReminderModal = useRemindersStore((s) => s.openModal);
  const showToast = useToastStore((s) => s.showToast);

  if (mode === "idle") return null;

  const seekStep = Math.max(5, Number(settings.player_seek_step_seconds) || 15);
  const speedPresets = parseCsvNumbers(settings.playback_speed_presets, [0.8, 0.9, 1, 1.15, 1.25, 1.5]);
  const sleepPresets = parseCsvNumbers(settings.sleep_timer_presets_minutes, [30, 60, 90]);
  const displayTitle =
    mode === "live"
      ? liveStatusText || `Live: ${stationLabel}`
      : (lang === "kn" ? titleKn || titleEn : titleEn || titleKn) || time;

  const activeFile = recordings[currentIndex] || recordings[0] || "";
  const downloadHref =
    mode === "archive" && activeFile
      ? buildTaggedDownloadUrl({ relPath: activeFile, stationId, date, time, title: displayTitle, lang })
      : "";

  return (
    <aside className="now-playing-dock" aria-label="Now playing">
      <div className="dock-row">
        <div className="dock-meta">
          <div className="dock-title">
            {mode === "live" && <span className="live-badge" style={{ marginRight: "0.45rem" }}>● LIVE</span>}
            {displayTitle}
          </div>
          <div className="dock-subtitle">
            <span>{stationLabel}</span>
            {mode === "archive" && date && (
              <span>
                · {date} {time}
              </span>
            )}
            {isPlaying && (
              <span className="eq-bars" aria-hidden="true">
                <span />
                <span />
                <span />
              </span>
            )}
          </div>
        </div>

        <div className="dock-controls">
          {mode === "archive" && recordings.length > 1 && (
            <button type="button" className="btn btn-sm" onClick={() => void prevTrack()} title="Previous part">
              ⏮
            </button>
          )}
          {mode === "archive" && (
            <button type="button" className="btn btn-sm" onClick={() => seekBy(-seekStep)} title={`Rewind ${seekStep}s`}>
              ↺{seekStep}
            </button>
          )}
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void togglePlayPause()}
            aria-label={isPlaying ? "Pause" : "Play"}
          >
            {isBuffering ? "…" : isPlaying ? "⏸ Pause" : "▶ Play"}
          </button>
          {mode === "archive" && (
            <button type="button" className="btn btn-sm" onClick={() => seekBy(seekStep)} title={`Forward ${seekStep}s`}>
              {seekStep}↻
            </button>
          )}
          {mode === "archive" && recordings.length > 1 && (
            <button type="button" className="btn btn-sm" onClick={() => void nextTrack()} title="Next part">
              ⏭ {currentIndex + 1}/{recordings.length}
            </button>
          )}
        </div>

        <div className="dock-extras">
          {mode === "live" ? (
            <>
              <button
                type="button"
                className="btn btn-sm"
                onClick={async () => {
                  const nowTime = getCurrentIstHHMM();
                  const today = getTodayIstIso();
                  await toggleFavorite(
                    {
                      station_id: stationId,
                      station_name: stationLabel,
                      schedule_date: today,
                      slot_time: nowTime,
                      program_kn: `${stationLabel} Live (${nowTime})`,
                      program_en: `${stationLabel} Live (${nowTime})`,
                      is_live_bookmark: true,
                      resolved: false,
                    },
                    isAdmin,
                  );
                  showToast("Saved Live bookmark to Favorites");
                }}
              >
                ☆ Save Live
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() =>
                  openReminderModal({
                    station_id: stationId,
                    station_name: stationLabel,
                    title: "",
                    schedule_date: getTodayIstIso(),
                    slot_time: getCurrentIstHHMM(),
                    duration_minutes: 30,
                    repeat_type: "once",
                    repeat_weekdays: [],
                    repeat_until: "",
                    lead_minutes: 10,
                    notes: "",
                  })
                }
              >
                🔔 Remind
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => stepPlaybackRate(1, speedPresets)}
                title="Playback speed"
              >
                {playbackRate.toFixed(playbackRate % 1 === 0 ? 0 : 2).replace(/0$/, "")}×
              </button>
              <button
                type="button"
                className={`btn btn-sm${catchupAutoplay ? " is-active" : ""}`}
                onClick={toggleCatchupAutoplay}
                title="Continuous catch-up auto-play"
              >
                Auto
              </button>
              {downloadHref && (
                <a className="btn btn-sm" href={downloadHref} download title="Download tagged audio">
                  ⬇
                </a>
              )}
            </>
          )}

          <button
            type="button"
            className={`btn btn-sm${sleepMinutes ? " is-active" : ""}`}
            onClick={() => cycleSleepTimer(sleepPresets)}
            title="Sleep timer"
          >
            🌙 {sleepMinutes ? `${sleepMinutes}m` : ""}
          </button>

          <button
            type="button"
            className="btn btn-sm btn-danger"
            onClick={() => {
              stopAll();
              setLiveMode(false);
            }}
            title="Stop playback"
          >
            ✕
          </button>
        </div>
      </div>

      {mode === "archive" && (
        <div className="dock-progress">
          <span className="dock-time">{formatClockSeconds(currentTime)}</span>
          <input
            type="range"
            className="dock-scrubber"
            min={0}
            max={duration > 0 ? duration : 100}
            step={1}
            value={duration > 0 ? Math.min(currentTime, duration) : 0}
            aria-label="Seek audio"
            onChange={(e) => seekTo(Number(e.target.value))}
          />
          <span className="dock-time">{formatClockSeconds(duration)}</span>
        </div>
      )}
    </aside>
  );
};
