import type Hls from "hls.js";
import { create } from "zustand";
import { formatClockSeconds } from "../../core/dateFormat";
import type { HistoryItem, SettingsMap, StationMeta } from "../../core/types";
import { playStationSwitchTone } from "./playerTone";

const HISTORY_STORAGE_KEY = "taranga_recently_played_v1";

export type PlaybackMode = "idle" | "archive" | "live";

export interface ArchiveTrackRequest {
  stationId: string;
  stationLabel: string;
  date: string;
  time: string;
  titleKn: string;
  titleEn: string;
  recordings: string[];
  startIndex?: number;
  seekSeconds?: number;
}

export function buildArchiveUrl(relPath: string): string {
  const clean = String(relPath || "").replace(/^\/+/, "");
  return `/archive/${clean.split("/").map(encodeURIComponent).join("/")}`;
}

export function buildTaggedDownloadUrl({
  relPath,
  stationId,
  date,
  time,
  title,
  lang,
}: {
  relPath: string;
  stationId?: string;
  date?: string;
  time?: string;
  title?: string;
  lang?: string;
}): string {
  const clean = String(relPath || "").replace(/^\/+/, "");
  const encodedPath = clean.split("/").map(encodeURIComponent).join("/");
  const params = new URLSearchParams();
  if (stationId) params.set("station", stationId);
  if (date) params.set("date", date);
  if (time) params.set("time", time);
  if (title) params.set("title", title);
  if (lang) params.set("lang", lang);
  const qs = params.toString();
  return `/archive/download/${encodedPath}${qs ? `?${qs}` : ""}`;
}

export function parseCsvNumbers(raw: unknown, fallback: number[]): number[] {
  const parts = String(raw || "")
    .split(",")
    .map((p) => Number(p.trim()))
    .filter((n) => Number.isFinite(n) && n > 0);
  return parts.length ? parts : fallback;
}

function loadHistory(): HistoryItem[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = localStorage.getItem(HISTORY_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveHistory(items: HistoryItem[]): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(items));
  } catch {
    // ignore
  }
}

function parseSlotTimeMinutes(slotTime: string | undefined): number | null {
  const timeMatch = String(slotTime || "")
    .trim()
    .match(/^(\d{1,2}):?(\d{2})$/);
  if (!timeMatch) return null;
  const h = Number(timeMatch[1]);
  const m = Number(timeMatch[2]);
  if (h < 0 || h > 23 || m < 0 || m > 59) return null;
  return h * 60 + m;
}

function parseRecordingStartMinutes(recordingPath: string | undefined): number | null {
  if (!recordingPath) return null;
  const baseName = String(recordingPath).split("/").pop() || "";
  const recMatch = baseName.match(/^(\d{2})(\d{2})_/);
  if (!recMatch) return null;
  const h = Number(recMatch[1]);
  const m = Number(recMatch[2]);
  if (h < 0 || h > 23 || m < 0 || m > 59) return null;
  return h * 60 + m;
}

export function computeProgramStartSeekSeconds(
  slotTime: string | undefined,
  recordingPath: string | undefined,
): number {
  const slotMin = parseSlotTimeMinutes(slotTime);
  const recMin = parseRecordingStartMinutes(recordingPath);
  if (slotMin === null || recMin === null) return 0;

  const diffMin = slotMin - recMin;
  if (diffMin <= 0 || diffMin >= 180) return 0;
  return diffMin * 60;
}

/**
 * Format the current playback position as a 24-hour broadcast wall-clock time (`HH:MM:SS`).
 * Prefers the active recording chunk's `HHMM_` start timestamp + `currentTimeSeconds`,
 * falling back to `slotTime + currentTimeSeconds` or raw elapsed `formatClockSeconds`.
 */
export function formatBroadcastClockTime(
  slotTime: string | undefined,
  recordingPath: string | undefined,
  currentTimeSeconds: number,
): string {
  const safeOffset = Number.isFinite(currentTimeSeconds) && currentTimeSeconds > 0 ? Math.floor(currentTimeSeconds) : 0;
  const baseMin = parseRecordingStartMinutes(recordingPath) ?? parseSlotTimeMinutes(slotTime);
  if (baseMin === null) {
    return formatClockSeconds(safeOffset);
  }
  const totalSeconds = (((baseMin * 60 + safeOffset) % 86400) + 86400) % 86400;
  const h = Math.floor(totalSeconds / 3600);
  const m = Math.floor((totalSeconds % 3600) / 60);
  const s = totalSeconds % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

// Singleton HTMLAudioElements + HLS instance live outside React lifecycles so view switches never interrupt audio.
let archiveAudio: HTMLAudioElement | null = null;
let liveAudio: HTMLAudioElement | null = null;
let hlsInstance: Hls | null = null;
let sleepTimeoutId: ReturnType<typeof setTimeout> | null = null;
let onArchiveQueueEndedCallback: (() => void) | null = null;
let pendingArchiveSeekSeconds: number | null = null;

function applyPendingArchiveSeek(audio: HTMLAudioElement): void {
  if (pendingArchiveSeekSeconds === null) return;
  const target = pendingArchiveSeekSeconds;
  const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : Infinity;
  const clamped = Math.max(0, Math.min(dur > 1 ? dur - 1 : dur, target));
  pendingArchiveSeekSeconds = null;
  try {
    audio.currentTime = clamped;
  } catch {
    // ignore browser seek error if not yet seekable
  }
  usePlayerStore.setState({
    currentTime: clamped,
    duration: Number.isFinite(audio.duration) ? audio.duration : 0,
  });
}

function ensureAudioElements(): { archive: HTMLAudioElement; live: HTMLAudioElement } {
  if (!archiveAudio) {
    archiveAudio = document.createElement("audio");
    archiveAudio.preload = "auto";
    archiveAudio.setAttribute("playsinline", "");
    archiveAudio.addEventListener("loadedmetadata", () => {
      if (!archiveAudio) return;
      if (pendingArchiveSeekSeconds !== null) {
        applyPendingArchiveSeek(archiveAudio);
      } else {
        const dur = Number.isFinite(archiveAudio.duration) ? archiveAudio.duration : 0;
        usePlayerStore.setState({ duration: dur });
      }
    });
    archiveAudio.addEventListener("timeupdate", () => {
      if (!archiveAudio) return;
      if (pendingArchiveSeekSeconds !== null) return;
      const cur = archiveAudio.currentTime || 0;
      const dur = Number.isFinite(archiveAudio.duration) ? archiveAudio.duration : 0;
      usePlayerStore.setState({ currentTime: cur, duration: dur });
      usePlayerStore.getState().updateHistoryProgress(cur);
    });
    archiveAudio.addEventListener("playing", () => {
      usePlayerStore.setState({ isPlaying: true, isBuffering: false, autoplayBlocked: false });
      updateMediaSessionPlaybackState("playing");
    });
    archiveAudio.addEventListener("pause", () => {
      usePlayerStore.setState({ isPlaying: false, isBuffering: false });
      updateMediaSessionPlaybackState("paused");
    });
    archiveAudio.addEventListener("waiting", () => {
      usePlayerStore.setState({ isBuffering: true });
    });
    archiveAudio.addEventListener("ended", () => {
      usePlayerStore.getState().handleTrackEnded();
    });
    archiveAudio.addEventListener("error", () => {
      usePlayerStore.setState({ isPlaying: false, isBuffering: false, liveStatusText: "Playback error" });
    });
  }

  if (!liveAudio) {
    liveAudio = document.createElement("audio");
    liveAudio.preload = "none";
    liveAudio.setAttribute("playsinline", "");
    liveAudio.addEventListener("playing", () => {
      usePlayerStore.setState({ isPlaying: true, isBuffering: false });
      updateMediaSessionPlaybackState("playing");
    });
    liveAudio.addEventListener("pause", () => {
      usePlayerStore.setState({ isPlaying: false, isBuffering: false });
      updateMediaSessionPlaybackState("paused");
    });
    liveAudio.addEventListener("waiting", () => {
      usePlayerStore.setState({ isBuffering: true });
    });
  }
  return { archive: archiveAudio, live: liveAudio };
}

function updateMediaSessionMetadata(title: string, artist: string): void {
  if (typeof navigator === "undefined" || !("mediaSession" in navigator)) return;
  try {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: title || "ತರಂಗ — Taranga",
      artist: artist || "Akashvani Kannada",
      artwork: [
        { src: "/static/icons/taranga-192.png?v=4", sizes: "192x192", type: "image/png" },
        { src: "/static/icons/taranga-artwork.png?v=1", sizes: "512x512", type: "image/png" },
      ],
    });
  } catch {
    // ignore unsupported browsers
  }
}

function updateMediaSessionPlaybackState(state: MediaSessionPlaybackState): void {
  if (typeof navigator === "undefined" || !("mediaSession" in navigator)) return;
  try {
    navigator.mediaSession.playbackState = state;
  } catch {
    // ignore
  }
}

function destroyHls(): void {
  if (hlsInstance) {
    hlsInstance.destroy();
    hlsInstance = null;
  }
}

export function setOnArchiveQueueEnded(cb: (() => void) | null): void {
  onArchiveQueueEndedCallback = cb;
}

interface PlayerState {
  mode: PlaybackMode;
  isPlaying: boolean;
  isBuffering: boolean;
  autoplayBlocked: boolean;
  stationId: string;
  stationLabel: string;
  date: string;
  time: string;
  titleKn: string;
  titleEn: string;
  recordings: string[];
  currentIndex: number;
  currentTime: number;
  duration: number;
  playbackRate: number;
  catchupAutoplay: boolean;
  sleepMinutesRemaining: number | null;
  liveStatusText: string;
  history: HistoryItem[];

  playArchive: (req: ArchiveTrackRequest, settings?: SettingsMap) => Promise<"playing" | "blocked" | "unavailable">;
  playLive: (station: StationMeta, stationLabel: string, settings?: SettingsMap) => Promise<void>;
  togglePlayPause: () => Promise<void>;
  stopAll: () => void;
  seekBy: (deltaSeconds: number) => void;
  seekTo: (seconds: number) => void;
  nextTrack: () => Promise<void>;
  prevTrack: () => Promise<void>;
  setPlaybackRate: (rate: number) => void;
  stepPlaybackRate: (delta: -1 | 1, presets?: number[]) => void;
  cyclePlaybackRate: (presets?: number[]) => void;
  toggleCatchupAutoplay: () => void;
  cycleSleepTimer: (presets?: number[]) => void;
  handleTrackEnded: () => void;
  updateHistoryProgress: (seconds: number) => void;
  clearHistory: () => void;
  getPresencePayload: () => Record<string, unknown>;
}

export const usePlayerStore = create<PlayerState>((set, get) => ({
  mode: "idle",
  isPlaying: false,
  isBuffering: false,
  autoplayBlocked: false,
  stationId: "",
  stationLabel: "",
  date: "",
  time: "",
  titleKn: "",
  titleEn: "",
  recordings: [],
  currentIndex: 0,
  currentTime: 0,
  duration: 0,
  playbackRate: 1,
  catchupAutoplay: true,
  sleepMinutesRemaining: null,
  liveStatusText: "",
  history: loadHistory(),

  playArchive: async (req, settings) => {
    if (!req.recordings.length) return "unavailable";
    const { archive, live } = ensureAudioElements();
    destroyHls();
    live.pause();
    live.removeAttribute("src");

    const idx = Math.max(0, Math.min(req.startIndex ?? 0, req.recordings.length - 1));
    const url = buildArchiveUrl(req.recordings[idx]);
    const rate = get().playbackRate || Number(settings?.default_playback_speed) || 1;
    const targetSeekSeconds =
      typeof req.seekSeconds === "number" && Number.isFinite(req.seekSeconds) && req.seekSeconds >= 0
        ? req.seekSeconds
        : idx === 0
          ? computeProgramStartSeekSeconds(req.time, req.recordings[idx])
          : 0;

    pendingArchiveSeekSeconds = targetSeekSeconds > 0 ? targetSeekSeconds : null;

    set({
      mode: "archive",
      isBuffering: true,
      autoplayBlocked: false,
      stationId: req.stationId,
      stationLabel: req.stationLabel,
      date: req.date,
      time: req.time,
      titleKn: req.titleKn,
      titleEn: req.titleEn,
      recordings: req.recordings,
      currentIndex: idx,
      currentTime: targetSeekSeconds,
      duration: 0,
      liveStatusText: "",
    });

    const isSameSrc = Boolean(archive.getAttribute("src") === url && archive.readyState >= 1);
    if (!isSameSrc) {
      archive.src = url;
    }
    archive.playbackRate = rate;
    if (isSameSrc) {
      if (pendingArchiveSeekSeconds !== null) {
        applyPendingArchiveSeek(archive);
      } else {
        archive.currentTime = 0;
      }
    }

    updateMediaSessionMetadata(req.titleKn || req.titleEn || req.time, req.stationLabel);

    const maxItems = Math.max(5, Math.min(100, Number(settings?.recently_played_max_items) || 30));
    const key = `${req.stationId}|${req.date}|${req.time}`;
    const nextHistory: HistoryItem[] = [
      {
        key,
        stationId: req.stationId,
        stationLabel: req.stationLabel,
        date: req.date,
        time: req.time,
        titleKn: req.titleKn,
        titleEn: req.titleEn,
        recordings: req.recordings,
        currentIndex: idx,
        currentTime: targetSeekSeconds,
        playedAt: Date.now(),
      },
      ...get().history.filter((h) => h.key !== key),
    ].slice(0, maxItems);
    saveHistory(nextHistory);
    set({ history: nextHistory });

    try {
      await archive.play();
      set({ autoplayBlocked: false });
      return "playing";
    } catch {
      set({ isPlaying: false, isBuffering: false, autoplayBlocked: true });
      return "blocked";
    }
  },

  playLive: async (station, stationLabel, settings) => {
    const streamUrl = station.live_stream_url || station.fallback_live_stream_url;
    if (!streamUrl) return;
    const { archive, live } = ensureAudioElements();
    const wasLiveOther = get().mode === "live" && get().stationId && get().stationId !== station.id;

    archive.pause();
    destroyHls();
    live.pause();

    set({
      mode: "live",
      isBuffering: true,
      isPlaying: false,
      stationId: station.id,
      stationLabel,
      date: "",
      time: "",
      titleKn: station.name_kn || station.name,
      titleEn: station.name,
      recordings: [],
      currentIndex: 0,
      currentTime: 0,
      duration: 0,
      liveStatusText: `Connecting to ${stationLabel}…`,
    });

    if (wasLiveOther && settings) {
      await playStationSwitchTone({
        tune: String(settings.live_switch_tone_tune ?? "akashvani"),
        style: String(settings.live_switch_tone_style ?? "pa"),
        duration: Number(settings.live_switch_tone_duration ?? 1.3),
        volume: Number(settings.live_switch_tone_volume ?? 0.28),
      });
    }

    updateMediaSessionMetadata(`${stationLabel} — Live`, "Akashvani Live Radio");

    let HlsEngine: typeof import("hls.js").default | null = null;
    if (streamUrl.includes(".m3u8")) {
      try {
        HlsEngine = (await import("hls.js/light")).default;
      } catch {
        set({ liveStatusText: "HLS engine unavailable. Trying native playback…" });
      }
    }

    if (HlsEngine?.isSupported()) {
      hlsInstance = new HlsEngine({ enableWorker: true, lowLatencyMode: false });
      hlsInstance.loadSource(streamUrl);
      hlsInstance.attachMedia(live);
      hlsInstance.on(HlsEngine.Events.MANIFEST_PARSED, () => {
        live
          .play()
          .then(() => set({ liveStatusText: `Live: ${stationLabel}` }))
          .catch(() => set({ isBuffering: false, liveStatusText: `Tap Play for ${stationLabel}` }));
      });
      hlsInstance.on(HlsEngine.Events.ERROR, (_ev, data) => {
        if (data.fatal) {
          if (data.type === HlsEngine.ErrorTypes.NETWORK_ERROR) {
            hlsInstance?.startLoad();
          } else if (data.type === HlsEngine.ErrorTypes.MEDIA_ERROR) {
            hlsInstance?.recoverMediaError();
          } else {
            destroyHls();
            set({ isPlaying: false, isBuffering: false, liveStatusText: `Stream error (${stationLabel})` });
          }
        }
      });
      return;
    }

    {
      live.src = streamUrl;
      try {
        await live.play();
        set({ liveStatusText: `Live: ${stationLabel}` });
      } catch {
        set({ isPlaying: false, isBuffering: false, liveStatusText: `Tap Play for ${stationLabel}` });
      }
    }
  },

  togglePlayPause: async () => {
    const state = get();
    if (state.mode === "idle") return;
    const { archive, live } = ensureAudioElements();
    const target = state.mode === "live" ? live : archive;
    if (state.isPlaying) {
      target.pause();
    } else {
      try {
        await target.play();
        set({ autoplayBlocked: false });
      } catch {
        // ignore autoplay block
      }
    }
  },

  stopAll: () => {
    pendingArchiveSeekSeconds = null;
    if (archiveAudio) {
      archiveAudio.pause();
    }
    if (liveAudio) {
      liveAudio.pause();
      liveAudio.removeAttribute("src");
    }
    destroyHls();
    if (sleepTimeoutId !== null) {
      clearTimeout(sleepTimeoutId);
      sleepTimeoutId = null;
    }
    set({
      mode: "idle",
      isPlaying: false,
      isBuffering: false,
      autoplayBlocked: false,
      liveStatusText: "",
      sleepMinutesRemaining: null,
    });
    updateMediaSessionPlaybackState("none");
  },

  seekBy: (deltaSeconds) => {
    if (get().mode !== "archive" || !archiveAudio) return;
    const dur = Number.isFinite(archiveAudio.duration) ? archiveAudio.duration : Infinity;
    const next = Math.max(0, Math.min(dur, (archiveAudio.currentTime || 0) + deltaSeconds));
    archiveAudio.currentTime = next;
    set({ currentTime: next });
  },

  seekTo: (seconds) => {
    if (get().mode !== "archive" || !archiveAudio) return;
    const dur = Number.isFinite(archiveAudio.duration) ? archiveAudio.duration : seconds;
    const next = Math.max(0, Math.min(dur, seconds));
    archiveAudio.currentTime = next;
    set({ currentTime: next });
  },

  nextTrack: async () => {
    const state = get();
    if (state.mode !== "archive") return;
    if (state.currentIndex + 1 < state.recordings.length) {
      await get().playArchive({
        stationId: state.stationId,
        stationLabel: state.stationLabel,
        date: state.date,
        time: state.time,
        titleKn: state.titleKn,
        titleEn: state.titleEn,
        recordings: state.recordings,
        startIndex: state.currentIndex + 1,
      });
    } else if (state.catchupAutoplay && onArchiveQueueEndedCallback) {
      onArchiveQueueEndedCallback();
    }
  },

  prevTrack: async () => {
    const state = get();
    if (state.mode !== "archive") return;
    if (state.currentIndex > 0) {
      await get().playArchive({
        stationId: state.stationId,
        stationLabel: state.stationLabel,
        date: state.date,
        time: state.time,
        titleKn: state.titleKn,
        titleEn: state.titleEn,
        recordings: state.recordings,
        startIndex: state.currentIndex - 1,
      });
    } else {
      get().seekTo(0);
    }
  },

  setPlaybackRate: (rate) => {
    const safe = Math.max(0.5, Math.min(2.0, rate));
    if (archiveAudio) archiveAudio.playbackRate = safe;
    set({ playbackRate: safe });
  },

  stepPlaybackRate: (delta, presets = [0.8, 0.9, 1, 1.15, 1.25, 1.5]) => {
    const cur = get().playbackRate;
    const sorted = [...presets].sort((a, b) => a - b);
    if (!sorted.length) return;
    let idx = sorted.findIndex((p) => Math.abs(p - cur) < 0.02);
    if (idx === -1) idx = sorted.findIndex((p) => p >= cur);
    if (idx === -1) idx = sorted.length - 1;
    const nextIdx = Math.max(0, Math.min(sorted.length - 1, idx + delta));
    get().setPlaybackRate(sorted[nextIdx]);
  },

  cyclePlaybackRate: (presets = [0.8, 0.9, 1, 1.15, 1.25, 1.5]) => {
    const cur = get().playbackRate;
    const sorted = Array.from(new Set(presets)).sort((a, b) => a - b);
    if (!sorted.length) return;
    const idx = sorted.findIndex((p) => Math.abs(p - cur) < 0.02);
    const nextIdx = idx === -1 ? 0 : (idx + 1) % sorted.length;
    get().setPlaybackRate(sorted[nextIdx]);
  },

  toggleCatchupAutoplay: () => set((s) => ({ catchupAutoplay: !s.catchupAutoplay })),

  cycleSleepTimer: (presets = [30, 60, 90]) => {
    if (sleepTimeoutId !== null) {
      clearTimeout(sleepTimeoutId);
      sleepTimeoutId = null;
    }
    const cur = get().sleepMinutesRemaining;
    let next: number | null;
    if (cur === null) {
      next = presets[0] ?? 30;
    } else {
      const idx = presets.indexOf(cur);
      next = idx >= 0 && idx + 1 < presets.length ? presets[idx + 1] : null;
    }
    set({ sleepMinutesRemaining: next });
    if (next !== null) {
      sleepTimeoutId = setTimeout(() => {
        sleepTimeoutId = null;
        get().stopAll();
      }, next * 60 * 1000);
    }
  },

  handleTrackEnded: () => {
    const state = get();
    if (state.currentIndex + 1 < state.recordings.length) {
      void get().nextTrack();
    } else if (state.catchupAutoplay && onArchiveQueueEndedCallback) {
      onArchiveQueueEndedCallback();
    } else {
      set({ isPlaying: false });
    }
  },

  updateHistoryProgress: (seconds) => {
    const state = get();
    if (state.mode !== "archive" || !state.stationId) return;
    const key = `${state.stationId}|${state.date}|${state.time}`;
    const idx = state.history.findIndex((h) => h.key === key);
    if (idx === -1) return;
    const existing = state.history[idx];
    if (Math.abs((existing.currentTime || 0) - seconds) < 5) return;
    const updated = [...state.history];
    updated[idx] = { ...existing, currentTime: Math.floor(seconds), currentIndex: state.currentIndex };
    saveHistory(updated);
    set({ history: updated });
  },

  clearHistory: () => {
    saveHistory([]);
    set({ history: [] });
  },

  getPresencePayload: () => {
    const s = get();
    if (!s.isPlaying || s.mode === "idle") {
      return { playing: false };
    }
    if (s.mode === "live") {
      return { playing: true, mode: "live", station_id: s.stationId };
    }
    return {
      playing: true,
      mode: "archive",
      station_id: s.stationId,
      recording: s.recordings[s.currentIndex] || "",
    };
  },
}));
