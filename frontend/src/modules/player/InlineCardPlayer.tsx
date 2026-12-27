import React from "react";
import { formatClockSeconds } from "../../core/dateFormat";
import { useSettingsStore } from "../settings/settingsStore";
import { buildTaggedDownloadUrl, parseCsvNumbers, usePlayerStore } from "./playerStore";

interface InlineCardPlayerProps {
  stationId: string;
  date: string;
  time: string;
  title: string;
  recordings: string[];
}

export const InlineCardPlayer: React.FC<InlineCardPlayerProps> = ({
  stationId,
  date,
  time,
  title,
  recordings,
}) => {
  const isPlaying = usePlayerStore((s) => s.isPlaying);
  const isBuffering = usePlayerStore((s) => s.isBuffering);
  const currentTime = usePlayerStore((s) => s.currentTime);
  const duration = usePlayerStore((s) => s.duration);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const playbackRate = usePlayerStore((s) => s.playbackRate);
  const catchupAutoplay = usePlayerStore((s) => s.catchupAutoplay);
  const sleepMinutes = usePlayerStore((s) => s.sleepMinutesRemaining);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);
  const seekBy = usePlayerStore((s) => s.seekBy);
  const seekTo = usePlayerStore((s) => s.seekTo);
  const prevTrack = usePlayerStore((s) => s.prevTrack);
  const nextTrack = usePlayerStore((s) => s.nextTrack);
  const stepPlaybackRate = usePlayerStore((s) => s.stepPlaybackRate);
  const toggleCatchupAutoplay = usePlayerStore((s) => s.toggleCatchupAutoplay);
  const cycleSleepTimer = usePlayerStore((s) => s.cycleSleepTimer);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const seekStep = Math.max(5, Number(settings.player_seek_step_seconds) || 15);
  const speedPresets = parseCsvNumbers(settings.playback_speed_presets, [0.8, 0.9, 1, 1.15, 1.25, 1.5]);
  const sleepPresets = parseCsvNumbers(settings.sleep_timer_presets_minutes, [30, 60, 90]);

  const activeFile = recordings[currentIndex] || recordings[0] || "";
  const downloadHref = activeFile
    ? buildTaggedDownloadUrl({ relPath: activeFile, stationId, date, time, title, lang })
    : "";

  return (
    <div className="inline-card-player" onClick={(e) => e.stopPropagation()}>
      <div className="inline-player-progress">
        <span className="inline-time">{formatClockSeconds(currentTime)}</span>
        <input
          type="range"
          className="inline-scrubber"
          min={0}
          max={duration > 0 ? duration : 100}
          step={1}
          value={duration > 0 ? Math.min(currentTime, duration) : 0}
          aria-label="Seek audio"
          onChange={(e) => seekTo(Number(e.target.value))}
        />
        <span className="inline-time">{formatClockSeconds(duration)}</span>
      </div>

      <div className="inline-player-controls">
        {recordings.length > 1 && (
          <button type="button" className="btn btn-sm" onClick={() => void prevTrack()} title="Previous part">
            ⏮
          </button>
        )}
        <button type="button" className="btn btn-sm" onClick={() => seekBy(-seekStep)} title={`Rewind ${seekStep}s`}>
          ↺ {seekStep}s
        </button>
        <button
          type="button"
          className="btn btn-sm btn-primary"
          onClick={() => void togglePlayPause()}
          aria-label={isPlaying ? "Pause" : "Play"}
        >
          {isBuffering ? "…" : isPlaying ? "⏸" : "▶"}
        </button>
        <button type="button" className="btn btn-sm" onClick={() => seekBy(seekStep)} title={`Forward ${seekStep}s`}>
          {seekStep}s ↻
        </button>
        {recordings.length > 1 && (
          <button type="button" className="btn btn-sm" onClick={() => void nextTrack()} title="Next part">
            ⏭ ({currentIndex + 1}/{recordings.length})
          </button>
        )}
      </div>

      <div className="inline-player-extras">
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
          className={`btn btn-sm ${catchupAutoplay ? "is-active" : ""}`}
          onClick={toggleCatchupAutoplay}
          title="Continuous catch-up auto-play"
        >
          Auto {catchupAutoplay ? "ON" : "OFF"}
        </button>
        <button
          type="button"
          className={`btn btn-sm ${sleepMinutes ? "is-active" : ""}`}
          onClick={() => cycleSleepTimer(sleepPresets)}
          title="Sleep timer"
        >
          🌙 {sleepMinutes ? `${sleepMinutes}m` : "Off"}
        </button>
        {downloadHref && (
          <a className="btn btn-sm" href={downloadHref} download title="Download tagged audio">
            ⬇
          </a>
        )}
      </div>
    </div>
  );
};
