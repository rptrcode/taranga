import React, { useState } from "react";
import { formatClockSeconds } from "../../core/dateFormat";
import { ChevronDownIcon, CloseIcon, DownloadIcon, MoonIcon } from "../../core/Icons";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { buildTaggedDownloadUrl, parseCsvNumbers, usePlayerStore } from "./playerStore";

export const InlineTilePlayer: React.FC = () => {
  const [extrasOpen, setExtrasOpen] = useState(false);

  const mode = usePlayerStore((s) => s.mode);
  const stationId = usePlayerStore((s) => s.stationId);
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

  const stopAll = usePlayerStore((s) => s.stopAll);
  const seekBy = usePlayerStore((s) => s.seekBy);
  const seekTo = usePlayerStore((s) => s.seekTo);
  const stepPlaybackRate = usePlayerStore((s) => s.stepPlaybackRate);
  const toggleCatchupAutoplay = usePlayerStore((s) => s.toggleCatchupAutoplay);
  const cycleSleepTimer = usePlayerStore((s) => s.cycleSleepTimer);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const setLiveMode = useSchedulesStore((s) => s.setLiveMode);

  if (mode !== "archive") return null;

  const seekStep = Math.max(5, Number(settings.player_seek_step_seconds) || 15);
  const speedPresets = parseCsvNumbers(settings.playback_speed_presets, [0.8, 0.9, 1, 1.15, 1.25, 1.5]);
  const sleepPresets = parseCsvNumbers(settings.sleep_timer_presets_minutes, [30, 60, 90]);
  const displayTitle = (lang === "kn" ? titleKn || titleEn : titleEn || titleKn) || time;
  const activeFile = recordings[currentIndex] || recordings[0] || "";
  const downloadHref = activeFile
    ? buildTaggedDownloadUrl({ relPath: activeFile, stationId, date, time, title: displayTitle, lang })
    : "";
  const remainingLabel = duration > 0 ? `-${formatClockSeconds(Math.max(0, duration - currentTime))}` : "--:--";
  const seekPct = duration > 0 ? `${Math.min(100, Math.max(0, (currentTime / duration) * 100)).toFixed(1)}%` : "0%";

  return (
    <div
      className="inline-tile-player"
      aria-label="Inline audio controls"
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
    >
      <div className="inline-player-row">
        <span className="inline-player-time">{remainingLabel}</span>
        <input
          type="range"
          className="inline-player-scrubber"
          style={{ "--seek-pct": seekPct } as React.CSSProperties}
          min={0}
          max={duration > 0 ? duration : 100}
          step={1}
          value={duration > 0 ? Math.min(currentTime, duration) : 0}
          aria-label="Seek audio"
          onChange={(e) => seekTo(Number(e.target.value))}
        />
        <div className="inline-player-main-group">
          <button
            type="button"
            className="inline-ctrl-btn"
            onClick={() => seekBy(-seekStep)}
            title={`Rewind ${seekStep}s`}
          >
            ↺{seekStep}
          </button>
          <button
            type="button"
            className="inline-ctrl-btn"
            onClick={() => seekBy(seekStep)}
            title={`Forward ${seekStep}s`}
          >
            {seekStep}↻
          </button>
          <button
            type="button"
            className="inline-ctrl-btn"
            onClick={() => stepPlaybackRate(1, speedPresets)}
            title="Playback speed"
          >
            {playbackRate.toFixed(playbackRate % 1 === 0 ? 0 : 2).replace(/0$/, "")}×
          </button>
          <button
            type="button"
            className={`inline-ctrl-btn inline-chevron-btn${extrasOpen ? " is-active" : ""}`}
            aria-expanded={extrasOpen}
            aria-label="More playback options"
            title="More playback options"
            onClick={() => setExtrasOpen((v) => !v)}
          >
            <ChevronDownIcon className={`ui-icon chevron-icon${extrasOpen ? " is-rotated" : ""}`} />
          </button>
        </div>
      </div>

      <div className={`inline-player-extras${extrasOpen ? " is-open" : ""}`} aria-hidden={!extrasOpen}>
        <button
          type="button"
          className={`inline-ctrl-btn${catchupAutoplay ? " is-active" : ""}`}
          tabIndex={extrasOpen ? 0 : -1}
          onClick={toggleCatchupAutoplay}
          title="Continuous catch-up auto-play"
        >
          Auto
        </button>
        <button
          type="button"
          className={`inline-ctrl-btn${sleepMinutes ? " is-active" : ""}`}
          tabIndex={extrasOpen ? 0 : -1}
          onClick={() => cycleSleepTimer(sleepPresets)}
          aria-label="Sleep timer"
          title="Sleep timer"
        >
          <MoonIcon />
          {sleepMinutes ? <span>{sleepMinutes}m</span> : null}
        </button>
        {downloadHref && (
          <a
            className="inline-ctrl-btn"
            href={downloadHref}
            download
            tabIndex={extrasOpen ? 0 : -1}
            aria-label="Download audio"
            title="Download tagged audio"
          >
            <DownloadIcon />
          </a>
        )}
        <button
          type="button"
          className="inline-ctrl-btn is-danger"
          tabIndex={extrasOpen ? 0 : -1}
          onClick={() => {
            stopAll();
            setLiveMode(false);
          }}
          aria-label="Stop playback"
          title="Stop playback"
        >
          <CloseIcon />
        </button>
      </div>
    </div>
  );
};
