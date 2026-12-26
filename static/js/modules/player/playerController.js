/**
 * Controller orchestrating archive .mp3/.m4a queue playback, Live HLS radio,
 * sleep timer, dock/float/pop-out sync, and PWA Media Session integration.
 */

import { formatShortDate } from "../../core/dateFormat.js";
import { playerApi } from "./playerApi.js";
import {
  ANDROID_HLS_CONFIG,
  attachHlsErrorRecovery,
  createPlaybackResilience,
} from "./playerResilience.js";
import {
  DEFAULT_PLAYBACK_SPEEDS,
  MediaSessionSync,
  PlayerTabSync,
  createSleepTimer,
  loadSavedAutoPlayNext,
  loadSavedFloatPosition,
  loadSavedPlaybackRate,
  loadSavedPlayerMode,
  loadSavedPlayerState,
  recordRecentlyPlayed,
  registerPlayerServiceWorker,
  saveAutoPlayNext,
  saveFloatPosition,
  savePlaybackRate,
  savePlayerMode,
  savePlayerState,
} from "./playerSync.js";
import { playStationSwitchTone } from "./playerTone.js";

const DEFAULT_SEEK_STEP_SECONDS = 30;
const PERSIST_THROTTLE_MS = 10_000;
const MAX_AUTO_SEEK_OFFSET_SECONDS = 2 * 3600;
const ARCHIVE_FILENAME_RE = /(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})(?:_\d{2,3}m)?(?:\.[a-z0-9]+)?$/i;
const HHMM_RE = /^(\d{1,2}):(\d{2})$/;
const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * Extract the recording's own start time (HH:MM) and ISO date (20YY-MM-DD)
 * from archive filenames like `Week52/211226_Monday/AIR_Mysuru/0615_211226.m4a`.
 */
function parseArchiveTrackDateTime(track) {
  const candidates = [track?.label, track?.relPath].filter(Boolean);
  for (const raw of candidates) {
    const base = String(raw).split("/").pop() || "";
    const match = base.match(ARCHIVE_FILENAME_RE);
    if (match) {
      const [, hh, mm, dd, mo, yy] = match;
      return {
        time: `${hh}:${mm}`,
        date: `20${yy}-${mo}-${dd}`,
      };
    }
  }
  return { time: "", date: "" };
}

function parseHhmmMinutes(raw) {
  const match = String(raw || "").trim().match(HHMM_RE);
  if (!match) return null;
  const hh = Number(match[1]);
  const mm = Number(match[2]);
  if (!Number.isInteger(hh) || !Number.isInteger(mm) || hh < 0 || hh > 23 || mm < 0 || mm > 59) {
    return null;
  }
  return hh * 60 + mm;
}

function parseIsoDateTimeUtcSeconds(dateStr, timeStr) {
  const dm = String(dateStr || "").trim().match(ISO_DATE_RE);
  const mins = parseHhmmMinutes(timeStr);
  if (!dm || mins === null) return null;
  const hh = Math.floor(mins / 60);
  const mm = mins % 60;
  return Math.floor(Date.UTC(Number(dm[1]), Number(dm[2]) - 1, Number(dm[3]), hh, mm, 0) / 1000);
}

/**
 * Resolve which archive track and byte/time offset best match the program's scheduled time.
 * For example, if a program starts at `06:05` and the recording starts at `06:00`,
 * returns `{ startIndex: 0, seekSeconds: 300 }`.
 */
export function resolveProgramStartTarget(tracks, slotContext) {
  if (!Array.isArray(tracks) || !tracks.length) {
    return { startIndex: 0, seekSeconds: 0 };
  }
  const slotTime = String(slotContext?.slot_time || "").trim();
  const slotDate = String(slotContext?.schedule_date || "").trim();
  const slotMinutes = parseHhmmMinutes(slotTime);
  if (slotMinutes === null) {
    return { startIndex: 0, seekSeconds: 0 };
  }
  const slotUtcSec = parseIsoDateTimeUtcSeconds(slotDate, slotTime);

  let bestIndex = -1;
  let bestOffsetSec = Infinity;

  for (let i = 0; i < tracks.length; i += 1) {
    const parsed = parseArchiveTrackDateTime(tracks[i]);
    if (!parsed.time) continue;

    let offsetSec = null;
    if (slotUtcSec !== null && parsed.date) {
      const trackUtcSec = parseIsoDateTimeUtcSeconds(parsed.date, parsed.time);
      if (trackUtcSec !== null) offsetSec = slotUtcSec - trackUtcSec;
    }
    if (offsetSec === null) {
      const trackMinutes = parseHhmmMinutes(parsed.time);
      if (trackMinutes !== null) offsetSec = (slotMinutes - trackMinutes) * 60;
    }

    if (offsetSec !== null && offsetSec >= 0 && offsetSec <= MAX_AUTO_SEEK_OFFSET_SECONDS && offsetSec <= bestOffsetSec) {
      bestOffsetSec = offsetSec;
      bestIndex = i;
    }
  }

  if (bestIndex < 0) {
    return { startIndex: 0, seekSeconds: 0 };
  }
  return { startIndex: bestIndex, seekSeconds: bestOffsetSec };
}

export class PlayerController {
  /**
   * @param {import("./playerView.js").PlayerView} view
   * @param {{
   *   archiveAudioEl?: HTMLAudioElement | null,
   *   liveAudioEl?: HTMLAudioElement | null,
   *   getSeekStepSeconds?: () => number,
   *   getSleepDurations?: () => number[],
   *   loadHlsConstructor?: () => Promise<any>,
   *   playSwitchTone?: () => Promise<void>,
   *   onPlaybackStateChange?: (snapshot: { playing: boolean, recordings: string[] }) => void,
   *   onSleepTimerChange?: (minutes: number) => void,
   *   onLiveStateChange?: (snapshot: { active: boolean, stationId: string | null }) => void,
   * }} [options]
   */
  constructor(view, options = {}) {
    this.view = view;
    this.archiveAudioEl = options.archiveAudioEl || new Audio();
    this.liveAudioEl = options.liveAudioEl || new Audio();
    this.getSeekStepSeconds = options.getSeekStepSeconds || (() => DEFAULT_SEEK_STEP_SECONDS);
    this.getPlaybackSpeeds = options.getPlaybackSpeeds || (() => DEFAULT_PLAYBACK_SPEEDS);
    this.getHistoryMaxItems = options.getHistoryMaxItems || (() => 20);
    this.getStationLabel = options.getStationLabel || (() => "");
    this.getLang = options.getLang || (() => "kn");
    this.loadHlsConstructor = options.loadHlsConstructor || null;
    this.playSwitchTone = options.playSwitchTone || playStationSwitchTone;
    this.onPlaybackStateChange = options.onPlaybackStateChange || (() => {});
    this.onPlaybackProgress = options.onPlaybackProgress || (() => {});
    this.onSleepTimerChange = options.onSleepTimerChange || (() => {});
    this.onLiveStateChange = options.onLiveStateChange || (() => {});
    this.onQueueEnded = options.onQueueEnded || null;

    this.queue = [];
    this.trackIndex = -1;
    this.slotContext = null;
    this.programHeading = "";
    this.playerMode = loadSavedPlayerMode("bottom");
    this.floatCoords = loadSavedFloatPosition();
    this.playbackRate = loadSavedPlaybackRate(1);
    this.autoPlayNext = loadSavedAutoPlayNext(true);

    this.liveStationId = null;
    this.liveStationLabel = "";
    this.liveState = ""; // "" | "liveConnecting" | "liveOnAir" | "liveError"
    this._liveHls = null;
    this._liveHlsCleanup = null;
    this._liveRequestId = 0;
    this._livePaused = false;
    this._intendedArchivePlaying = false;
    this._intendedLivePlaying = false;
    this._archiveBuffering = false;
    this._liveBuffering = false;
    this._transitioningArchive = false;
    this._pendingSeekHandler = null;
    this._lastPersistAt = 0;
    this._lastPlaybackKind = ""; // "" | "live" | "archive"
    this._lastLiveTarget = null;

    this.sleepTimer = createSleepTimer({
      getDurations: options.getSleepDurations,
      onRender: (minutes) => {
        this.view.renderSleepTimer(minutes);
        if (this.sleepTimer) this.onPlaybackProgress(this.getPlaybackSnapshot());
      },
      onExpire: () => this._handleSleepExpire(),
      onChange: (minutes) => {
        this.onSleepTimerChange(minutes);
        if (this.sleepTimer) this.onPlaybackProgress(this.getPlaybackSnapshot());
      },
    });

    this.tabSync = new PlayerTabSync({
      isPlaying: () => this.isAnyPlaying(),
      onTakeover: () => this._handleExternalTakeover(),
    });

    this.mediaSession = new MediaSessionSync({
      play: () => {
        if (this.isLiveActive() && this.liveStationId) {
          return this.startLive(this.liveStationId, this.liveStationLabel);
        }
        if (this._lastPlaybackKind === "live" && this._lastLiveTarget?.stationId && this._livePaused) {
          return this.startLive(this._lastLiveTarget.stationId, this._lastLiveTarget.stationLabel);
        }
        return this.play();
      },
      pause: () => (this.isLiveActive() ? this.pauseLive() : this.pause()),
      stop: () => (this.isLiveActive() || this._livePaused ? this.stopLive() : this.pause()),
      seekbackward: (details) => this.seekBy(-(details?.seekOffset || this.getSeekStepSeconds())),
      seekforward: (details) => this.seekBy(details?.seekOffset || this.getSeekStepSeconds()),
      seekto: (details) => {
        if (this.isLiveActive() || !Number.isFinite(details?.seekTime)) return;
        if (details.fastSeek && typeof this.archiveAudioEl.fastSeek === "function") {
          this.archiveAudioEl.fastSeek(Math.max(0, details.seekTime));
          this._syncMediaSession();
        } else {
          this.seekTo(details.seekTime);
        }
      },
      previoustrack: () => this.previousTrack(),
      nexttrack: () => this.nextTrack(),
    });

    this.resilience = createPlaybackResilience({
      onArchiveRecover: () => this._recoverArchivePlayback(),
      onLiveRecover: () => this._recoverLivePlayback(),
      onLiveOnlineReconnect: () => {
        if ((this._intendedLivePlaying || this.isLiveActive() || this.liveState === "liveError") && this.liveStationId) {
          this.startLive(this.liveStationId, this.liveStationLabel).catch((err) => {
            console.warn("Live stream online reconnect failed:", err);
          });
        }
      },
      onForeground: () => this._handleForegroundResume(),
      onBackground: () => this._persistState(),
    });

    this._bindAudioEvents();
  }

  init({ defaultMode = "bottom", defaultPlaybackRate = 1, defaultAutoPlayNext = true, registerSw = true } = {}) {
    if (registerSw) {
      registerPlayerServiceWorker({
        isPlaying: () => this.isAnyPlaying(),
        onUpdateReady: () => {
          const banner = document.getElementById("pwa-update-banner");
          const reloadBtn = document.getElementById("pwa-update-reload-btn");
          if (!banner) return;
          banner.hidden = false;
          if (reloadBtn && !reloadBtn.dataset.boundReload) {
            reloadBtn.dataset.boundReload = "1";
            reloadBtn.addEventListener("click", () => window.location.reload());
          }
        },
      });
    }
    this.playbackRate = loadSavedPlaybackRate(
      Number.isFinite(Number(defaultPlaybackRate)) && Number(defaultPlaybackRate) > 0
        ? Number(defaultPlaybackRate)
        : 1,
    );
    this.autoPlayNext = loadSavedAutoPlayNext(defaultAutoPlayNext);
    this._applyArchivePlaybackRate();

    this.view.renderSeekStep(this.getSeekStepSeconds());
    this.setPlayerMode(this.playerMode || defaultMode, this.floatCoords, false);

    const saved = loadSavedPlayerState();
    if (saved && Array.isArray(saved.queue) && saved.queue.length) {
      this.queue = saved.queue;
      this.trackIndex = Math.min(Math.max(0, Number(saved.trackIndex) || 0), this.queue.length - 1);
      this.slotContext = saved.slotContext || null;
      this.programHeading = saved.programHeading || "";
      this._loadTrackSource(this.trackIndex, Number(saved.currentTime) || 0, false);
      this._lastPlaybackKind = "archive";
    }
    this._syncHeaderPlaybackToggle();
    this.tabSync.ping();
  }

  getPlaybackSnapshot() {
    const liveActive = this.isLiveActive();
    const archiveLoaded = Boolean(this.queue.length && this.archiveAudioEl.getAttribute("src"));
    const archiveLoading = Boolean(archiveLoaded && this._intendedArchivePlaying && this._archiveBuffering);
    const archivePlaying = Boolean(archiveLoaded && !this.archiveAudioEl.paused && !this._archiveBuffering);
    const liveLoading = Boolean(
      this.liveState === "liveConnecting" || (this.liveState === "liveOnAir" && this._liveBuffering),
    );
    const livePlaying = Boolean(this.liveState === "liveOnAir" && !this.liveAudioEl.paused && !this._liveBuffering);
    const sleepSnap = this.sleepTimer?.snapshot?.();
    return {
      mode: liveActive ? "live" : archiveLoaded ? "archive" : "none",
      playing: livePlaying || archivePlaying,
      loading: liveLoading || archiveLoading,
      archivePlaying,
      archiveLoading,
      slotContext: this.slotContext,
      queue: this.queue,
      trackIndex: this.trackIndex,
      queueLength: this.queue.length,
      currentTime: this.archiveAudioEl.currentTime || 0,
      duration: Number.isFinite(this.archiveAudioEl.duration) ? this.archiveAudioEl.duration : 0,
      seekStepSeconds: this.getSeekStepSeconds(),
      sleepMinutes: sleepSnap?.minutes || 0,
      playbackRate: this.playbackRate,
      autoPlayNext: this.autoPlayNext,
    };
  }

  _applyArchivePlaybackRate() {
    const rate = Number.isFinite(this.playbackRate) && this.playbackRate >= 0.5 && this.playbackRate <= 2.0
      ? this.playbackRate
      : 1;
    try {
      this.archiveAudioEl.defaultPlaybackRate = rate;
      this.archiveAudioEl.playbackRate = rate;
    } catch {
      // Ignore audio element rate errors in mock environments.
    }
  }

  _resolveSpeedPresets() {
    const configured = typeof this.getPlaybackSpeeds === "function" ? this.getPlaybackSpeeds() : null;
    return Array.isArray(configured) && configured.length ? configured : DEFAULT_PLAYBACK_SPEEDS;
  }

  setPlaybackRate(rate, { persist = true } = {}) {
    const num = Number(rate);
    if (!Number.isFinite(num)) return this.playbackRate;
    const clamped = Math.round(Math.min(2.0, Math.max(0.5, num)) * 100) / 100;
    this.playbackRate = clamped;
    this._applyArchivePlaybackRate();
    if (persist) savePlaybackRate(clamped);
    this.onPlaybackProgress(this.getPlaybackSnapshot());
    this._syncMediaSession();
    return clamped;
  }

  cyclePlaybackRate() {
    const speeds = this._resolveSpeedPresets();
    const currentIdx = speeds.findIndex((s) => Math.abs(s - this.playbackRate) < 0.01);
    const nextIdx = currentIdx >= 0 ? (currentIdx + 1) % speeds.length : speeds.findIndex((s) => s > this.playbackRate);
    const nextRate = speeds[nextIdx >= 0 ? nextIdx : 0];
    return this.setPlaybackRate(nextRate);
  }

  stepPlaybackRate(delta) {
    const speeds = this._resolveSpeedPresets();
    let idx = speeds.findIndex((s) => Math.abs(s - this.playbackRate) < 0.01);
    if (idx < 0) {
      idx = speeds.reduce((best, s, i) => (Math.abs(s - this.playbackRate) < Math.abs(speeds[best] - this.playbackRate) ? i : best), 0);
    }
    const nextIdx = Math.min(speeds.length - 1, Math.max(0, idx + (delta > 0 ? 1 : -1)));
    return this.setPlaybackRate(speeds[nextIdx]);
  }

  setAutoPlayNext(enabled, { persist = true } = {}) {
    this.autoPlayNext = Boolean(enabled);
    if (persist) saveAutoPlayNext(this.autoPlayNext);
    this.onPlaybackProgress(this.getPlaybackSnapshot());
    return this.autoPlayNext;
  }

  toggleAutoPlayNext() {
    return this.setAutoPlayNext(!this.autoPlayNext);
  }

  selectTrack(index) {
    const idx = Number(index);
    if (!Number.isInteger(idx) || idx < 0 || idx >= this.queue.length) return;
    this._loadTrackSource(idx, 0, true);
    this._emitPlaybackState();
  }

  toggleAnyPlayback() {
    if (this.isLiveActive()) {
      this._lastPlaybackKind = "live";
      this._lastLiveTarget = {
        stationId: this.liveStationId,
        stationLabel: this.liveStationLabel,
      };
      this.stopLive();
      return Promise.resolve({ resumed: false, mode: "live" });
    }
    if ((!this.archiveAudioEl.paused || this._archiveBuffering) && this.archiveAudioEl.getAttribute("src")) {
      this._lastPlaybackKind = "archive";
      this.pause();
      return Promise.resolve({ resumed: false, mode: "archive" });
    }
    if (this._lastPlaybackKind === "live" && this._lastLiveTarget?.stationId) {
      return this.startLive(this._lastLiveTarget.stationId, this._lastLiveTarget.stationLabel).then(
        () => ({ resumed: true, mode: "live", stationId: this._lastLiveTarget.stationId }),
      );
    }
    if (this.queue.length && this.archiveAudioEl.getAttribute("src")) {
      return this.play().then(() => ({
        resumed: true,
        mode: "archive",
        slotContext: this.slotContext,
      }));
    }
    return Promise.resolve({ resumed: false, mode: "none" });
  }

  isLiveActive() {
    return this.liveState === "liveOnAir" || this.liveState === "liveConnecting";
  }

  isAnyPlaying() {
    return (
      (!this.archiveAudioEl.paused && Boolean(this.archiveAudioEl.getAttribute("src"))) ||
      !this.liveAudioEl.paused
    );
  }

  loadQueue(tracks, { startIndex, seekSeconds, heading = "", slotContext = null, autoplay = true } = {}) {
    if (!Array.isArray(tracks) || !tracks.length) return;
    if (this.isLiveActive() || this.liveState === "liveError" || this._livePaused) {
      this.stopLive({ clearMediaSession: false });
    }
    this.queue = tracks.map((t) => ({
      relPath: t.relPath || t.path || "",
      label: t.label || t.filename || t.relPath || "",
      stationId: t.stationId || slotContext?.station_id || "",
      stationLabel: t.stationLabel || "",
      airtime: t.airtime || slotContext?.slot_time || "",
    }));
    let resolvedIndex = startIndex;
    let resolvedSeek = seekSeconds;
    if (resolvedIndex === undefined && resolvedSeek === undefined) {
      const target = resolveProgramStartTarget(this.queue, slotContext);
      resolvedIndex = target.startIndex;
      resolvedSeek = target.seekSeconds;
    }
    const safeIndex = Math.min(Math.max(0, Number(resolvedIndex) || 0), this.queue.length - 1);
    const safeSeek = Math.max(0, Number(resolvedSeek) || 0);
    this.slotContext = slotContext;
    this.programHeading = heading || this.queue[safeIndex]?.label || "";
    this._lastPlaybackKind = "archive";
    this.view.setBarVisible(true);
    const playPromise = this._loadTrackSource(safeIndex, safeSeek, autoplay);
    this._syncHeaderPlaybackToggle();
    this._emitPlaybackState();
    return playPromise;
  }

  play() {
    if (!this.archiveAudioEl.getAttribute("src")) return Promise.resolve({ played: false, blocked: false });
    if (this.isLiveActive() || this.liveState === "liveError" || this._livePaused) {
      this.stopLive({ clearMediaSession: false });
    }
    this._intendedArchivePlaying = true;
    this._archiveBuffering = (this.archiveAudioEl.readyState || 0) < 3;
    this.resilience.markArchiveIntended(true);
    this.tabSync.broadcastTakeover();
    this._syncHeaderPlaybackToggle();
    this.onPlaybackProgress(this.getPlaybackSnapshot());
    return this.archiveAudioEl
      .play()
      .then(() => {
        this._transitioningArchive = false;
        if ((this.archiveAudioEl.readyState || 0) >= 3 && !this.archiveAudioEl.seeking) {
          this._archiveBuffering = false;
          this._syncHeaderPlaybackToggle();
          this.onPlaybackProgress(this.getPlaybackSnapshot());
        }
        return { played: true, blocked: false };
      })
      .catch((err) => {
        this._transitioningArchive = false;
        console.warn("Archive audio playback blocked or failed:", err);
        const blocked = err?.name === "NotAllowedError";
        if (blocked) {
          this._intendedArchivePlaying = false;
          this._archiveBuffering = false;
          this.resilience.markArchiveIntended(false);
        } else if (this._intendedArchivePlaying) {
          this.resilience.scheduleArchiveRecovery("play-rejected");
        } else {
          this._archiveBuffering = false;
        }
        this._syncHeaderPlaybackToggle();
        this.onPlaybackProgress(this.getPlaybackSnapshot());
        return { played: false, blocked, error: err };
      });
  }

  pause() {
    this._intendedArchivePlaying = false;
    this._archiveBuffering = false;
    this.resilience.markArchiveIntended(false);
    this.archiveAudioEl.pause();
    this._syncHeaderPlaybackToggle();
    this.onPlaybackProgress(this.getPlaybackSnapshot());
  }

  togglePlayPause() {
    if (this.archiveAudioEl.paused && !this._archiveBuffering) return this.play();
    this.pause();
    return Promise.resolve();
  }

  previousTrack() {
    if (this.trackIndex > 0) {
      this._loadTrackSource(this.trackIndex - 1, 0, true);
    }
  }

  nextTrack() {
    if (this.trackIndex >= 0 && this.trackIndex < this.queue.length - 1) {
      this._loadTrackSource(this.trackIndex + 1, 0, true);
    }
  }

  seekBy(deltaSeconds) {
    if (this.isLiveActive()) return;
    const duration = Number.isFinite(this.archiveAudioEl.duration) ? this.archiveAudioEl.duration : Infinity;
    const target = Math.min(duration, Math.max(0, (this.archiveAudioEl.currentTime || 0) + deltaSeconds));
    this.seekTo(target);
  }

  seekTo(seconds) {
    if (this.isLiveActive() || !Number.isFinite(seconds)) return;
    this.archiveAudioEl.currentTime = Math.max(0, seconds);
    this.view.renderProgress(this.archiveAudioEl.currentTime, this.archiveAudioEl.duration);
    this.onPlaybackProgress(this.getPlaybackSnapshot());
    this._syncMediaSession();
    this._persistState();
  }

  setPlayerMode(mode, floatCoords = null, persist = true) {
    this.playerMode = mode || "bottom";
    if (mode === "float" && floatCoords) {
      this.floatCoords = floatCoords;
      if (persist) saveFloatPosition(floatCoords);
    }
    if (persist) savePlayerMode(this.playerMode);
    this.view.applyDockMode(this.playerMode, this.floatCoords);
  }

  cycleSleepTimer() {
    return this.sleepTimer.cycle();
  }

  updateLiveAvailability(stationId) {
    this.view.renderLiveButtonAvailability(playerApi.hasLiveStream(stationId));
  }

  /**
   * Sync Live Radio availability with a station selection. When Live Radio is already open
   * and switching to a different live-capable station, stops the previous stream, plays a
   * brief transition chime, and connects to the newly selected station.
   */
  async handleStationChange(stationId, stationLabel = stationId) {
    const hasLive = playerApi.hasLiveStream(stationId);
    this.view.renderLiveButtonAvailability(hasLive);

    const liveOpen = this.isLiveActive() || this.liveState === "liveError";
    if (!liveOpen) return false;

    if (!hasLive) {
      this.stopLive({ notify: false });
      return false;
    }

    if (stationId === this.liveStationId) return false;

    // Cancel any in-flight connection and silence the previous station before the chime plays.
    const switchRequestId = ++this._liveRequestId;
    this._teardownLiveHls();
    this.liveAudioEl.pause();
    this.liveAudioEl.removeAttribute("src");

    this.liveStationId = stationId;
    this.liveStationLabel = stationLabel || stationId;
    this.liveState = "liveConnecting";
    this.view.renderLiveState({ open: true, state: this.liveState, stationLabel: this.liveStationLabel });

    await this.playSwitchTone();
    if (switchRequestId !== this._liveRequestId) return false;

    return this.startLive(stationId, this.liveStationLabel);
  }

  async startLive(stationId, stationLabel = stationId) {
    const streamUrl = playerApi.getLiveStreamUrl(stationId);
    if (!streamUrl) return false;

    const wasLiveSameStation = this.isLiveActive() && this.liveStationId === stationId;
    const requestId = ++this._liveRequestId;
    this._intendedArchivePlaying = false;
    this.resilience.markArchiveIntended(false);
    if (!this.archiveAudioEl.paused) {
      this.archiveAudioEl.pause();
    }
    this.tabSync.broadcastTakeover();
    this._teardownLiveHls();

    this._livePaused = false;
    this._intendedLivePlaying = true;
    this._liveBuffering = true;
    this.resilience.markLiveIntended(true);
    this.liveStationId = stationId;
    this.liveStationLabel = stationLabel || stationId;
    this._lastPlaybackKind = "live";
    this._lastLiveTarget = { stationId: this.liveStationId, stationLabel: this.liveStationLabel };
    this.liveState = "liveConnecting";
    this.view.setBarVisible(false);
    this.view.renderLiveState({ open: true, state: this.liveState, stationLabel: this.liveStationLabel });
    this._syncHeaderPlaybackToggle();
    if (!wasLiveSameStation) {
      this.onLiveStateChange({ active: true, stationId });
    }

    try {
      // Prefer hls.js whenever MSE is supported (including Android Chrome, where
      // canPlayType("application/vnd.apple.mpegurl") returns "maybe" but native HLS
      // lacks background buffering/recovery). Fall back to native HLS on iOS Safari.
      let usedHlsJs = false;
      if (typeof this.loadHlsConstructor === "function") {
        const Hls = await this.loadHlsConstructor();
        if (requestId !== this._liveRequestId) return false;
        if (Hls && Hls.isSupported()) {
          usedHlsJs = true;
          const hls = new Hls({ ...ANDROID_HLS_CONFIG });
          this._liveHls = hls;

          let resolveReady = null;
          let rejectReady = null;
          const manifestReady = new Promise((resolve, reject) => {
            resolveReady = resolve;
            rejectReady = reject;
          });
          let settled = false;
          const readyTimeout = setTimeout(() => {
            if (!settled) {
              settled = true;
              rejectReady?.(new Error("HLS manifest timed out"));
            }
          }, 15_000);
          const finishReady = (err = null) => {
            if (settled) return;
            settled = true;
            clearTimeout(readyTimeout);
            if (err) rejectReady?.(err);
            else resolveReady?.();
          };

          const onMediaAttached = () => {
            if (requestId !== this._liveRequestId) return;
            hls.loadSource(streamUrl);
          };
          const onManifestParsed = () => finishReady(null);

          const recoveryCleanup = attachHlsErrorRecovery(hls, Hls, {
            onFatalUnrecoverable: (data) => {
              finishReady(new Error(data?.details || "HLS fatal error"));
              if (requestId !== this._liveRequestId) return;
              this.liveState = "liveError";
              this.view.renderLiveState({ open: true, state: this.liveState, stationLabel: this.liveStationLabel });
              this._syncHeaderPlaybackToggle();
              this._syncMediaSession();
            },
          });

          if (Hls.Events?.MEDIA_ATTACHED) hls.on(Hls.Events.MEDIA_ATTACHED, onMediaAttached);
          if (Hls.Events?.MANIFEST_PARSED) hls.on(Hls.Events.MANIFEST_PARSED, onManifestParsed);

          this._liveHlsCleanup = () => {
            finishReady(new Error("HLS stream cancelled"));
            recoveryCleanup();
            if (typeof hls.off === "function") {
              if (Hls.Events?.MEDIA_ATTACHED) hls.off(Hls.Events.MEDIA_ATTACHED, onMediaAttached);
              if (Hls.Events?.MANIFEST_PARSED) hls.off(Hls.Events.MANIFEST_PARSED, onManifestParsed);
            }
          };

          hls.attachMedia(this.liveAudioEl);
          if (!Hls.Events?.MEDIA_ATTACHED) hls.loadSource(streamUrl);
          if (Hls.Events?.MANIFEST_PARSED) {
            await manifestReady;
            if (requestId !== this._liveRequestId) return false;
          }
        }
      }
      if (!usedHlsJs) {
        this.liveAudioEl.src = streamUrl;
      }

      await this.liveAudioEl.play();
      if (requestId !== this._liveRequestId) return false;
      this.resilience.resetLiveRetries();
      this.liveState = "liveOnAir";
      this._liveBuffering = (this.liveAudioEl.readyState || 0) < 3;
      this.view.renderLiveState({ open: true, state: this.liveState, stationLabel: this.liveStationLabel });
      this._syncHeaderPlaybackToggle();
      this._syncMediaSession();
      this._emitPlaybackState();
      return true;
    } catch (err) {
      if (requestId !== this._liveRequestId) return false;
      console.warn(`Live stream playback failed for ${stationId}:`, err);
      this._liveBuffering = false;
      if (err?.name === "NotAllowedError") {
        this._intendedLivePlaying = false;
        this.resilience.markLiveIntended(false);
      }
      this.liveState = "liveError";
      this.view.renderLiveState({ open: true, state: this.liveState, stationLabel: this.liveStationLabel });
      this._syncHeaderPlaybackToggle();
      return false;
    }
  }

  /**
   * Pause Live Radio from lock-screen / headset controls while keeping the audio element
   * and Media Session intact in "paused" state so pressing Play resumes cleanly.
   */
  pauseLive({ notify = true } = {}) {
    const wasLive = this.isLiveActive();
    const prevStationId = this.liveStationId;
    if (prevStationId) {
      this._lastPlaybackKind = "live";
      this._lastLiveTarget = { stationId: prevStationId, stationLabel: this.liveStationLabel };
    }
    this._liveRequestId += 1;
    this._intendedLivePlaying = false;
    this._liveBuffering = false;
    this.resilience.markLiveIntended(false);
    this._livePaused = Boolean(prevStationId);
    if (this._liveHls && typeof this._liveHls.stopLoad === "function") {
      try {
        this._liveHls.stopLoad();
      } catch {
        // Ignore stopLoad errors if HLS is already detached.
      }
    }
    this.liveAudioEl.pause();
    this.liveState = "";
    this.view.renderLiveState({ open: false, state: "", stationLabel: this.liveStationLabel });
    this._syncHeaderPlaybackToggle();
    this._syncMediaSession();
    this._emitPlaybackState();
    if (notify && wasLive) {
      this.onLiveStateChange({ active: false, stationId: prevStationId });
    }
  }

  stopLive({ notify = true, clearMediaSession = true } = {}) {
    const wasLive = this.isLiveActive() || this.liveState === "liveError";
    const prevStationId = this.liveStationId;
    this._liveRequestId += 1;
    this._intendedLivePlaying = false;
    this._liveBuffering = false;
    this.resilience.markLiveIntended(false);
    this._livePaused = false;
    this._teardownLiveHls();
    this.liveAudioEl.pause();
    this.liveAudioEl.removeAttribute("src");
    this.liveState = "";
    this.view.renderLiveState({ open: false, state: "", stationLabel: this.liveStationLabel });
    this._syncHeaderPlaybackToggle();
    if (clearMediaSession) {
      this._syncMediaSession();
    }
    this._emitPlaybackState();
    if (notify && wasLive) {
      this.onLiveStateChange({ active: false, stationId: prevStationId });
    }
  }

  buildPopoutSnapshot() {
    return {
      queue: this.queue,
      trackIndex: this.trackIndex,
      currentTime: this.archiveAudioEl.currentTime || 0,
      programHeading: this.programHeading,
      slotContext: this.slotContext,
      sleepTimer: this.sleepTimer.snapshot(),
    };
  }

  destroy() {
    this.resilience.destroy();
    this.sleepTimer.clear();
    this.stopLive();
    this.tabSync.close();
  }

  /**
   * Wire live radio, transport, seek, sleep timer, dock mode, and queue DOM controls.
   */
  bindEvents(dom, { getActiveStation, onResumePlayback } = {}) {
    dom.headerPlaybackBtn?.addEventListener("click", () => {
      this.toggleAnyPlayback()
        .then((res) => {
          if (res?.resumed && onResumePlayback) onResumePlayback(res);
        })
        .catch((err) => console.warn("Failed to toggle playback:", err));
    });
    dom.headerLiveBtn?.addEventListener("click", () => {
      if (this.isLiveActive()) {
        this.stopLive();
        return;
      }
      const active = getActiveStation?.();
      if (active?.id) {
        this.startLive(active.id, active.label || active.id).catch((err) => {
          console.warn("Failed to start live stream:", err);
        });
      }
    });
    dom.liveActionBtn?.addEventListener("click", (event) => {
      if (event.target.dataset.liveAction === "retry" && this.liveStationId) {
        this.startLive(this.liveStationId, this.liveStationLabel).catch((err) => {
          console.warn("Failed to retry live stream:", err);
        });
      } else {
        this.stopLive();
      }
    });
    dom.playBtn?.addEventListener("click", () => {
      this.togglePlayPause().catch((err) => console.warn("Failed to toggle playback:", err));
    });
    dom.prevBtn?.addEventListener("click", () => this.previousTrack());
    dom.nextBtn?.addEventListener("click", () => this.nextTrack());
    dom.rewBtn?.addEventListener("click", () => this.seekBy(-this.getSeekStepSeconds()));
    dom.fwdBtn?.addEventListener("click", () => this.seekBy(this.getSeekStepSeconds()));
    dom.sleepBtn?.addEventListener("click", () => this.cycleSleepTimer());
    dom.seekEl?.addEventListener("change", (event) => this.seekTo(Number(event.target.value)));
    dom.dockModeEl?.addEventListener("change", (event) => this.setPlayerMode(event.target.value));
    dom.queueListEl?.addEventListener("click", (event) => {
      const btn = event.target.closest("button[data-queue-index]");
      if (!btn) return;
      this.loadQueue(this.queue, {
        startIndex: Number(btn.dataset.queueIndex),
        heading: this.programHeading,
        slotContext: this.slotContext,
        autoplay: true,
      });
    });
  }

  _loadTrackSource(index, seekSeconds, autoplay) {
    const track = this.queue[index];
    if (!track) return;
    this.trackIndex = index;
    this._livePaused = false;
    this._transitioningArchive = Boolean(autoplay);
    if (this._pendingSeekHandler) {
      this.archiveAudioEl.removeEventListener("loadedmetadata", this._pendingSeekHandler);
      this._pendingSeekHandler = null;
    }
    const url = playerApi.buildArchiveUrl(track.relPath);
    if (seekSeconds > 0) {
      const applySeek = () => {
        const duration = this.archiveAudioEl.duration;
        const targetTime =
          Number.isFinite(duration) && duration > 0
            ? Math.min(seekSeconds, Math.max(0, duration - 1))
            : seekSeconds;
        this.archiveAudioEl.currentTime = targetTime;
        this.archiveAudioEl.removeEventListener("loadedmetadata", applySeek);
        if (this._pendingSeekHandler === applySeek) this._pendingSeekHandler = null;
        this.view.renderProgress(this.archiveAudioEl.currentTime, this.archiveAudioEl.duration);
        this.onPlaybackProgress(this.getPlaybackSnapshot());
        this._syncMediaSession();
      };
      this._pendingSeekHandler = applySeek;
      this.archiveAudioEl.addEventListener("loadedmetadata", applySeek);
    }
    this.archiveAudioEl.src = url;
    if (typeof this.archiveAudioEl.load === "function") {
      this.archiveAudioEl.load();
    }
    this._applyArchivePlaybackRate();

    this.view.renderTrackInfo({
      heading: this.programHeading || track.label,
      airtime: track.airtime,
      recordingLabel: [track.stationLabel, track.label].filter(Boolean).join(" • "),
    });
    this.view.renderTransportBounds(this.trackIndex, this.queue.length);
    this.view.renderQueue(this.queue, this.trackIndex);

    let playPromise = Promise.resolve({ played: false, blocked: false });
    if (autoplay) {
      playPromise = this.play();
    } else {
      this._transitioningArchive = false;
      this._intendedArchivePlaying = false;
      this.resilience.markArchiveIntended(false);
      this.view.renderPlayState(false);
    }
    this._persistState();
    this._syncMediaSession();
    return playPromise;
  }

  _bindAudioEvents() {
    this.archiveAudioEl.addEventListener("play", () => {
      this._lastPlaybackKind = "archive";
      this._intendedArchivePlaying = true;
      this._archiveBuffering = (this.archiveAudioEl.readyState || 0) < 3 || Boolean(this.archiveAudioEl.seeking);
      this.resilience.markArchiveIntended(true);
      this.view.renderPlayState(!this._archiveBuffering);
      this._syncHeaderPlaybackToggle();
      this._syncMediaSession();
      this._emitPlaybackState();
      this._persistState();
    });
    this.archiveAudioEl.addEventListener("playing", () => {
      this._lastPlaybackKind = "archive";
      this._archiveBuffering = false;
      this.resilience.resetArchiveRetries();
      this.view.renderPlayState(true);
      this._syncHeaderPlaybackToggle();
      this.onPlaybackProgress(this.getPlaybackSnapshot());
      this._syncMediaSession();
      this._emitPlaybackState();
    });
    this.archiveAudioEl.addEventListener("waiting", () => {
      if (!this._intendedArchivePlaying || this.archiveAudioEl.paused) return;
      this._archiveBuffering = true;
      this._syncHeaderPlaybackToggle();
      this.onPlaybackProgress(this.getPlaybackSnapshot());
    });
    this.archiveAudioEl.addEventListener("seeking", () => {
      if (!this._intendedArchivePlaying || this.archiveAudioEl.paused) return;
      this._archiveBuffering = true;
      this._syncHeaderPlaybackToggle();
      this.onPlaybackProgress(this.getPlaybackSnapshot());
    });
    this.archiveAudioEl.addEventListener("canplay", () => {
      if (this._archiveBuffering && !this.archiveAudioEl.paused && !this.archiveAudioEl.seeking) {
        this._archiveBuffering = false;
        this._syncHeaderPlaybackToggle();
        this.onPlaybackProgress(this.getPlaybackSnapshot());
      }
    });
    this.archiveAudioEl.addEventListener("loadedmetadata", () => this._syncMediaSession());
    this.archiveAudioEl.addEventListener("durationchange", () => this._syncMediaSession());
    this.archiveAudioEl.addEventListener("ratechange", () => this._syncMediaSession());
    this.archiveAudioEl.addEventListener("seeked", () => {
      if (this._archiveBuffering && !this.archiveAudioEl.paused && (this.archiveAudioEl.readyState || 0) >= 3) {
        this._archiveBuffering = false;
        this._syncHeaderPlaybackToggle();
        this.onPlaybackProgress(this.getPlaybackSnapshot());
      }
      this._syncMediaSession();
    });
    this.archiveAudioEl.addEventListener("pause", () => {
      if (this._transitioningArchive) return;
      if (this._intendedArchivePlaying && !this.archiveAudioEl.ended) {
        const scheduled = this.resilience.scheduleBackgroundPauseRecovery("archive", () => {
          if (this._intendedArchivePlaying && this.archiveAudioEl.paused && !this.archiveAudioEl.ended) {
            this.play();
          }
        });
        if (scheduled) return;
      }
      this._archiveBuffering = false;
      this.view.renderPlayState(false);
      this._syncHeaderPlaybackToggle();
      this._syncMediaSession();
      this._emitPlaybackState();
      this._persistState();
    });
    this.archiveAudioEl.addEventListener("timeupdate", () => {
      this.sleepTimer.check();
      if (this._archiveBuffering && !this.archiveAudioEl.paused && !this.archiveAudioEl.seeking) {
        this._archiveBuffering = false;
        this._syncHeaderPlaybackToggle();
      }
      this.view.renderProgress(this.archiveAudioEl.currentTime, this.archiveAudioEl.duration);
      this.onPlaybackProgress(this.getPlaybackSnapshot());
      if (!this.archiveAudioEl.paused && Date.now() - this._lastPersistAt >= PERSIST_THROTTLE_MS) {
        this._persistState();
      }
    });
    this.archiveAudioEl.addEventListener("stalled", () => {
      if (this._intendedArchivePlaying) {
        if ((this.archiveAudioEl.readyState || 0) < 3) {
          this._archiveBuffering = true;
          this._syncHeaderPlaybackToggle();
          this.onPlaybackProgress(this.getPlaybackSnapshot());
        }
        this.resilience.scheduleArchiveRecovery("stalled");
      }
    });
    this.archiveAudioEl.addEventListener("error", () => {
      if (this._intendedArchivePlaying) {
        const scheduled = this.resilience.scheduleArchiveRecovery("error");
        if (!scheduled) {
          this._archiveBuffering = false;
          this._syncHeaderPlaybackToggle();
          this.onPlaybackProgress(this.getPlaybackSnapshot());
        }
      } else {
        this._archiveBuffering = false;
      }
    });
    this.archiveAudioEl.addEventListener("ended", () => {
      if (this.trackIndex < this.queue.length - 1) {
        this.nextTrack();
      } else {
        const stopFinished = () => {
          this._intendedArchivePlaying = false;
          this.resilience.markArchiveIntended(false);
          this.view.renderPlayState(false);
          this._syncHeaderPlaybackToggle();
          this._syncMediaSession();
          this._emitPlaybackState();
        };
        if (this.autoPlayNext && typeof this.onQueueEnded === "function") {
          Promise.resolve(this.onQueueEnded(this.slotContext))
            .then((advanced) => {
              if (!advanced) stopFinished();
            })
            .catch((err) => {
              console.warn("Catch-up auto-play failed:", err);
              stopFinished();
            });
        } else {
          stopFinished();
        }
      }
    });

    // Keep the app-bar Play/Pause icon, Media Session, sleep timer, and background recovery
    // in sync with live audio events.
    this.liveAudioEl.addEventListener("play", () => {
      this._liveBuffering = (this.liveAudioEl.readyState || 0) < 3;
      this._syncHeaderPlaybackToggle();
      this._syncMediaSession();
    });
    this.liveAudioEl.addEventListener("playing", () => {
      this._liveBuffering = false;
      this.resilience.resetLiveRetries();
      this._syncHeaderPlaybackToggle();
      this._syncMediaSession();
    });
    this.liveAudioEl.addEventListener("waiting", () => {
      if (this._intendedLivePlaying && this.isLiveActive()) {
        this._liveBuffering = true;
        this._syncHeaderPlaybackToggle();
      }
    });
    this.liveAudioEl.addEventListener("pause", () => {
      if (this._intendedLivePlaying && this.isLiveActive()) {
        const scheduled = this.resilience.scheduleBackgroundPauseRecovery("live", () => {
          if (this._intendedLivePlaying && this.liveAudioEl.paused && this.liveStationId) {
            this._resumeOrReconnectLive();
          }
        });
        if (scheduled) return;
      }
      this._liveBuffering = false;
      this._syncHeaderPlaybackToggle();
      this._syncMediaSession();
    });
    this.liveAudioEl.addEventListener("stalled", () => {
      if (this._intendedLivePlaying && this.isLiveActive()) {
        this._liveBuffering = true;
        this._syncHeaderPlaybackToggle();
        this.resilience.scheduleLiveRecovery("stalled");
      }
    });
    this.liveAudioEl.addEventListener("error", () => {
      if (this._intendedLivePlaying && this.isLiveActive()) {
        this.resilience.scheduleLiveRecovery("error");
      } else {
        this._liveBuffering = false;
      }
    });
    this.liveAudioEl.addEventListener("ended", () => {
      this._liveBuffering = false;
      this._syncHeaderPlaybackToggle();
      if (this._intendedLivePlaying && this.isLiveActive()) {
        this.resilience.scheduleLiveRecovery("ended");
      }
    });
    this.liveAudioEl.addEventListener("timeupdate", () => {
      this.sleepTimer.check();
      if (this._liveBuffering && !this.liveAudioEl.paused) {
        this._liveBuffering = false;
        this._syncHeaderPlaybackToggle();
      }
    });
  }

  _teardownLiveHls() {
    if (typeof this._liveHlsCleanup === "function") {
      this._liveHlsCleanup();
      this._liveHlsCleanup = null;
    }
    if (this._liveHls && typeof this._liveHls.destroy === "function") {
      this._liveHls.destroy();
    }
    this._liveHls = null;
  }

  _resumeOrReconnectLive() {
    if (!this._intendedLivePlaying || !this.liveStationId) return;
    if (this._liveHls && typeof this._liveHls.startLoad === "function") {
      try {
        this._liveHls.startLoad();
      } catch {
        // Fall through to play/reconnect.
      }
    }
    this.liveAudioEl.play().catch((err) => {
      if (err?.name === "NotAllowedError") {
        this._intendedLivePlaying = false;
        this.resilience.markLiveIntended(false);
        this._syncHeaderPlaybackToggle();
        this._syncMediaSession();
        return;
      }
      if (this._intendedLivePlaying && this.liveStationId) {
        this.startLive(this.liveStationId, this.liveStationLabel).catch((reconnectErr) => {
          console.warn("Live stream background reconnect failed:", reconnectErr);
        });
      }
    });
  }

  _recoverLivePlayback() {
    if (!this._intendedLivePlaying || !this.liveStationId) return;
    this._resumeOrReconnectLive();
  }

  _recoverArchivePlayback() {
    if (!this._intendedArchivePlaying || this.isLiveActive()) return;
    const track = this.queue[this.trackIndex];
    if (!track) return;
    const resumeAt = Number.isFinite(this.archiveAudioEl.currentTime) ? this.archiveAudioEl.currentTime : 0;
    this._loadTrackSource(this.trackIndex, resumeAt, true);
  }

  _handleForegroundResume() {
    this.sleepTimer.check();
    this._syncHeaderPlaybackToggle();
    this.view.renderProgress(this.archiveAudioEl.currentTime, this.archiveAudioEl.duration);
    this.onPlaybackProgress(this.getPlaybackSnapshot());
    this._syncMediaSession();
    if (this._intendedLivePlaying && this.liveAudioEl.paused && this.liveStationId) {
      this._resumeOrReconnectLive();
      return;
    }
    if (
      this._intendedArchivePlaying &&
      this.archiveAudioEl.paused &&
      !this.archiveAudioEl.ended &&
      this.archiveAudioEl.getAttribute("src")
    ) {
      this.play();
    }
  }

  _handleSleepExpire() {
    this.stopLive();
    this.pause();
    this._persistState();
  }

  _handleExternalTakeover() {
    this.stopLive();
    if (!this.archiveAudioEl.paused) this.pause();
  }

  _syncHeaderPlaybackToggle() {
    const liveActive = this.isLiveActive();
    const archiveLoaded = Boolean(this.queue.length && this.archiveAudioEl.getAttribute("src"));
    const resumableLive = Boolean(this._lastPlaybackKind === "live" && this._lastLiveTarget?.stationId);
    const visible = liveActive || archiveLoaded || resumableLive;
    const liveLoading = Boolean(
      this.liveState === "liveConnecting" || (this.liveState === "liveOnAir" && this._liveBuffering),
    );
    const archiveLoading = Boolean(archiveLoaded && this._intendedArchivePlaying && this._archiveBuffering);
    const loading = liveActive ? liveLoading : archiveLoading;
    const playing =
      !loading &&
      ((this.liveState === "liveOnAir" && !this.liveAudioEl.paused) ||
        (!this.archiveAudioEl.paused && archiveLoaded));
    const mode = liveActive ? "live" : archiveLoaded ? "archive" : "none";
    this.view.renderHeaderPlaybackToggle({ visible, playing, loading, mode });
  }

  _emitPlaybackState() {
    const activeTrack = this.queue[this.trackIndex];
    const recordings =
      !this.archiveAudioEl.paused && activeTrack?.relPath ? [activeTrack.relPath] : [];
    const snapshot = this.getPlaybackSnapshot();
    this.onPlaybackStateChange({ ...snapshot, recordings });
  }

  _persistState() {
    this._lastPersistAt = Date.now();
    const currentTime = this.archiveAudioEl.currentTime || 0;
    const duration = Number.isFinite(this.archiveAudioEl.duration) ? this.archiveAudioEl.duration : 0;
    savePlayerState({
      queue: this.queue,
      trackIndex: this.trackIndex,
      currentTime,
      playing: !this.archiveAudioEl.paused,
      programHeading: this.programHeading,
      slotContext: this.slotContext,
    });
    if (this.queue.length && this.slotContext?.station_id && this.slotContext?.schedule_date && this.slotContext?.slot_time) {
      recordRecentlyPlayed(
        {
          station_id: this.slotContext.station_id,
          station_name: this.getStationLabel(this.slotContext.station_id, this.getLang()) || "",
          schedule_date: this.slotContext.schedule_date,
          slot_time: this.slotContext.slot_time,
          heading: this.programHeading,
          tracks: this.queue,
          trackIndex: this.trackIndex,
          currentTime,
          duration,
        },
        { maxItems: this.getHistoryMaxItems() },
      );
    }
  }

  refreshMediaSession() {
    this._syncMediaSession();
  }

  _syncMediaSession() {
    const lang = this.getLang();
    if (this.isLiveActive()) {
      const city = this.getStationLabel(this.liveStationId, lang) || this.liveStationLabel || "ತರಂಗ";
      this.mediaSession.update({
        mode: "live",
        title: city,
        artist: `${city} • Live`,
        album: "ತರಂಗ",
        playing: !this.liveAudioEl.paused,
      });
      return;
    }
    if (this._livePaused && this._lastLiveTarget?.stationId) {
      const city =
        this.getStationLabel(this._lastLiveTarget.stationId, lang) ||
        this._lastLiveTarget.stationLabel ||
        "ತರಂಗ";
      this.mediaSession.update({
        mode: "live",
        title: city,
        artist: `${city} • Live`,
        album: "ತರಂಗ",
        playing: false,
      });
      return;
    }
    const track = this.queue[this.trackIndex];
    if (!track || !this.archiveAudioEl.getAttribute("src")) {
      this.mediaSession.update({ mode: "none" });
      return;
    }
    const stationId = track.stationId || this.slotContext?.station_id || "";
    const cityLabel = this.getStationLabel(stationId, lang) || track.stationLabel || "";
    const parsed = parseArchiveTrackDateTime(track);
    const fileTime = parsed.time || track.airtime || this.slotContext?.slot_time || "";
    const rawDate = parsed.date || this.slotContext?.schedule_date || "";
    const shortDate = rawDate ? formatShortDate(rawDate, lang) : "";
    const artistParts = [cityLabel, fileTime, shortDate].filter(Boolean);
    this.mediaSession.update({
      mode: "archive",
      title: this.programHeading || track.label,
      artist: artistParts.join(" • ") || "ತರಂಗ",
      album: "ತರಂಗ",
      playing: !this.archiveAudioEl.paused,
      duration: this.archiveAudioEl.duration,
      position: this.archiveAudioEl.currentTime,
      playbackRate: this.archiveAudioEl.playbackRate || 1,
      canPrevious: this.trackIndex > 0,
      canNext: this.trackIndex >= 0 && this.trackIndex < this.queue.length - 1,
    });
  }
}
