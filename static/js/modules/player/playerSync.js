/**
 * Browser-state persistence, BroadcastChannel multi-tab sync, wall-clock sleep timer,
 * and PWA Media Session API + service worker registration helpers.
 */

export const PLAYER_STATE_KEY = "fm_player_state_v1";
export const PLAYER_MODE_KEY = "fm_player_mode";
export const PLAYER_POS_KEY = "fm_player_pos";
export const PLAYER_SPEED_KEY = "fm_player_speed_v1";
export const PLAYER_AUTOPLAY_KEY = "fm_player_autoplay_next_v1";
export const PLAYER_HISTORY_KEY = "fm_recently_played_v1";
export const PLAYER_CHANNEL_NAME = "taranga_player_sync";
export const DEFAULT_SLEEP_DURATIONS_MIN = [0, 30, 60, 90];
export const DEFAULT_PLAYBACK_SPEEDS = [0.8, 0.9, 1, 1.15, 1.25, 1.5];
export const DEFAULT_HISTORY_MAX_ITEMS = 20;

/**
 * Parse a comma-separated list of playback speeds (from ui_settings.yaml)
 * into a sorted, deduplicated array clamped to [0.5, 2.0].
 * @param {string | number[] | null | undefined} raw
 * @returns {number[]}
 */
export function parsePlaybackSpeeds(raw) {
  const parts = Array.isArray(raw) ? raw : String(raw || "").split(",");
  const unique = [];
  for (const part of parts) {
    const num = Number(String(part).trim());
    if (Number.isFinite(num) && num >= 0.5 && num <= 2.0) {
      const rounded = Math.round(num * 100) / 100;
      if (!unique.includes(rounded)) unique.push(rounded);
    }
  }
  if (!unique.length) return [...DEFAULT_PLAYBACK_SPEEDS];
  return unique.sort((a, b) => a - b);
}

export function loadSavedPlaybackRate(fallback = 1) {
  try {
    const raw = localStorage.getItem(PLAYER_SPEED_KEY);
    if (raw === null || raw === "") return fallback;
    const num = Number(raw);
    return Number.isFinite(num) && num >= 0.5 && num <= 2.0 ? Math.round(num * 100) / 100 : fallback;
  } catch {
    return fallback;
  }
}

export function savePlaybackRate(rate) {
  if (!Number.isFinite(rate)) return;
  try {
    localStorage.setItem(PLAYER_SPEED_KEY, String(Math.round(rate * 100) / 100));
  } catch {
    // Ignore storage errors.
  }
}

export function loadSavedAutoPlayNext(fallback = true) {
  try {
    const raw = localStorage.getItem(PLAYER_AUTOPLAY_KEY);
    if (raw === "true") return true;
    if (raw === "false") return false;
    return Boolean(fallback);
  } catch {
    return Boolean(fallback);
  }
}

export function saveAutoPlayNext(enabled) {
  try {
    localStorage.setItem(PLAYER_AUTOPLAY_KEY, enabled ? "true" : "false");
  } catch {
    // Ignore storage errors.
  }
}

export function loadRecentlyPlayed() {
  try {
    const raw = localStorage.getItem(PLAYER_HISTORY_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function recordRecentlyPlayed(entry, { maxItems = DEFAULT_HISTORY_MAX_ITEMS } = {}) {
  if (!entry || !entry.station_id || !entry.schedule_date || !entry.slot_time) return;
  const key = `${entry.station_id}|${entry.schedule_date}|${entry.slot_time}`;
  const cap = Math.max(5, Math.min(100, Number(maxItems) || DEFAULT_HISTORY_MAX_ITEMS));
  const list = loadRecentlyPlayed().filter((item) => item && item.key !== key);
  list.unshift({
    key,
    station_id: entry.station_id,
    station_name: entry.station_name || "",
    schedule_date: entry.schedule_date,
    slot_time: entry.slot_time,
    heading: entry.heading || "",
    tracks: Array.isArray(entry.tracks) ? entry.tracks : [],
    trackIndex: Math.max(0, Number(entry.trackIndex) || 0),
    currentTime: Math.max(0, Number(entry.currentTime) || 0),
    duration: Number.isFinite(Number(entry.duration)) && Number(entry.duration) > 0 ? Number(entry.duration) : 0,
    playedAt: Date.now(),
  });
  try {
    localStorage.setItem(PLAYER_HISTORY_KEY, JSON.stringify(list.slice(0, cap)));
  } catch {
    // Ignore storage quota errors.
  }
}

export function removeRecentlyPlayed(key) {
  if (!key) return;
  const list = loadRecentlyPlayed().filter((item) => item && item.key !== key);
  try {
    localStorage.setItem(PLAYER_HISTORY_KEY, JSON.stringify(list));
  } catch {
    // Ignore storage errors.
  }
}

export function clearRecentlyPlayed() {
  try {
    localStorage.removeItem(PLAYER_HISTORY_KEY);
  } catch {
    // Ignore storage errors.
  }
}

/**
 * Parse a comma-separated list of positive minute presets (from ui_settings.yaml)
 * into a cycle array always starting with 0 (off).
 * @param {string | number[] | null | undefined} raw
 * @returns {number[]}
 */
export function parseSleepDurations(raw) {
  const parts = Array.isArray(raw) ? raw : String(raw || "").split(",");
  const unique = [];
  for (const part of parts) {
    const mins = Math.round(Number(String(part).trim()));
    if (Number.isFinite(mins) && mins > 0 && mins <= 720 && !unique.includes(mins)) {
      unique.push(mins);
    }
  }
  return unique.length ? [0, ...unique] : [...DEFAULT_SLEEP_DURATIONS_MIN];
}

export function loadSavedPlayerState() {
  try {
    const raw = localStorage.getItem(PLAYER_STATE_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

export function savePlayerState(snapshot) {
  try {
    localStorage.setItem(PLAYER_STATE_KEY, JSON.stringify(snapshot));
  } catch {
    // Ignore storage quota or private-browsing write errors.
  }
}

export function loadSavedPlayerMode(fallback = "bottom") {
  try {
    return localStorage.getItem(PLAYER_MODE_KEY) || fallback;
  } catch {
    return fallback;
  }
}

export function savePlayerMode(mode) {
  try {
    localStorage.setItem(PLAYER_MODE_KEY, mode);
  } catch {
    // Ignore storage errors.
  }
}

export function loadSavedFloatPosition() {
  try {
    const raw = localStorage.getItem(PLAYER_POS_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    if (parsed && Number.isFinite(parsed.x) && Number.isFinite(parsed.y)) {
      return { x: parsed.x, y: parsed.y };
    }
  } catch {
    // Ignore invalid JSON.
  }
  return null;
}

export function saveFloatPosition(coords) {
  if (!coords || !Number.isFinite(coords.x) || !Number.isFinite(coords.y)) return;
  try {
    localStorage.setItem(PLAYER_POS_KEY, JSON.stringify({ x: coords.x, y: coords.y }));
  } catch {
    // Ignore storage errors.
  }
}

/**
 * Wall-clock sleep timer independent of track seeking or pop-out handoff.
 */
export function createSleepTimer({ onRender, onExpire, onChange, getDurations } = {}) {
  let timeoutId = null;
  let deadline = 0;
  let activeMinutes = 0;

  const resolveDurations = () => {
    const configured = typeof getDurations === "function" ? getDurations() : null;
    return Array.isArray(configured) && configured.length > 1
      ? configured
      : DEFAULT_SLEEP_DURATIONS_MIN;
  };

  const notifyRender = () => {
    if (typeof onRender === "function") {
      onRender(activeMinutes, deadline);
    }
  };

  function clear() {
    clearTimeout(timeoutId);
    timeoutId = null;
    deadline = 0;
    activeMinutes = 0;
    notifyRender();
  }

  function start(minutes, expiresAt = Date.now() + minutes * 60_000) {
    clear();
    const durations = resolveDurations();
    const index = durations.indexOf(minutes);
    if (index <= 0) return;
    activeMinutes = durations[index];
    deadline = expiresAt;
    notifyRender();
    timeoutId = setTimeout(() => {
      clear();
      if (typeof onExpire === "function") onExpire();
    }, Math.max(0, deadline - Date.now()));
  }

  function cycle() {
    const durations = resolveDurations();
    const currentIdx = durations.indexOf(activeMinutes);
    const nextMinutes = durations[(Math.max(0, currentIdx) + 1) % durations.length];
    start(nextMinutes);
    if (typeof onChange === "function") onChange(nextMinutes);
    return nextMinutes;
  }

  function check() {
    if (activeMinutes > 0 && deadline > 0 && Date.now() >= deadline) {
      clear();
      if (typeof onExpire === "function") onExpire();
      return true;
    }
    return false;
  }

  notifyRender();

  return {
    clear,
    start,
    cycle,
    check,
    snapshot: () => ({ minutes: activeMinutes, deadline }),
  };
}

/**
 * Coordinates single-active-playback across browser tabs and pop-outs via BroadcastChannel.
 */
export class PlayerTabSync {
  constructor({ isPlaying, onTakeover, onExternalPlaying } = {}) {
    this.tabId = `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
    this.isPlaying = isPlaying || (() => false);
    this.onTakeover = onTakeover || (() => {});
    this.onExternalPlaying = onExternalPlaying || (() => {});
    this.channel =
      typeof BroadcastChannel === "function" ? new BroadcastChannel(PLAYER_CHANNEL_NAME) : null;

    if (this.channel) {
      this.channel.onmessage = (event) => this._handleMessage(event?.data);
    }
  }

  ping() {
    this.channel?.postMessage({ type: "ping", tabId: this.tabId });
  }

  broadcastTakeover() {
    this.channel?.postMessage({ type: "takeover", tabId: this.tabId });
  }

  close() {
    this.channel?.close();
  }

  _handleMessage(msg) {
    if (!msg || msg.tabId === this.tabId) return;
    if (msg.type === "ping" && this.isPlaying()) {
      this.channel?.postMessage({ type: "playing", tabId: this.tabId });
    } else if (msg.type === "playing") {
      this.onExternalPlaying();
    } else if (msg.type === "takeover") {
      this.onTakeover();
    }
  }
}

const MEDIA_ARTWORK_SPECS = Object.freeze([
  { path: "/static/icons/taranga-192.png?v=4", sizes: "192x192", type: "image/png" },
  { path: "/static/icons/taranga-artwork.png?v=1", sizes: "512x512", type: "image/png" },
]);

function buildMediaArtwork() {
  const origin = typeof globalThis !== "undefined" && globalThis.location?.origin ? globalThis.location.origin : "";
  return MEDIA_ARTWORK_SPECS.map((spec) => ({
    src: origin ? new URL(spec.path, origin).href : spec.path,
    sizes: spec.sizes,
    type: spec.type,
  }));
}

/**
 * Syncs lock-screen / notification metadata and transport controls via navigator.mediaSession.
 * Deduplicates metadata and action-handler writes so Android's foreground media notification
 * does not churn or drop during screen-lock transitions.
 */
export class MediaSessionSync {
  constructor(handlers = {}) {
    this.supported = typeof navigator !== "undefined" && "mediaSession" in navigator;
    this._handlers = handlers || {};
    this._actionState = new Map();
    this._lastMetaKey = "";
    this._lastPlaybackState = "";
    this._lastMode = "";
    if (!this.supported) return;

    for (const action of ["play", "pause", "stop"]) {
      this._setAction(action, true);
    }
  }

  _setAction(action, enabled) {
    if (!this.supported) return;
    const nextEnabled = Boolean(enabled) && typeof this._handlers[action] === "function";
    if (this._actionState.get(action) === nextEnabled) return;
    const fn = nextEnabled ? this._handlers[action] : null;
    try {
      navigator.mediaSession.setActionHandler(action, fn);
      this._actionState.set(action, nextEnabled);
    } catch {
      // Some browsers only support a subset of Media Session actions.
    }
  }

  update({
    mode,
    title,
    artist,
    album,
    playing,
    duration,
    position,
    playbackRate = 1,
    canPrevious = false,
    canNext = false,
  }) {
    if (!this.supported) return;
    if (mode === "none") {
      if (this._lastPlaybackState !== "none") {
        navigator.mediaSession.playbackState = "none";
        this._lastPlaybackState = "none";
      }
      this._lastMetaKey = "";
      this._lastMode = "none";
      for (const action of ["seekbackward", "seekforward", "seekto", "previoustrack", "nexttrack"]) {
        this._setAction(action, false);
      }
      return;
    }

    try {
      const safeTitle = title || "ತರಂಗ";
      const safeArtist = artist || "ತರಂಗ";
      const safeAlbum = album || "ತರಂಗ";
      const metaKey = `${mode}|${safeTitle}|${safeArtist}|${safeAlbum}`;
      if (typeof MediaMetadata === "function" && metaKey !== this._lastMetaKey) {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: safeTitle,
          artist: safeArtist,
          album: safeAlbum,
          artwork: buildMediaArtwork(),
        });
        this._lastMetaKey = metaKey;
      }

      const nextPlaybackState = playing ? "playing" : "paused";
      if (this._lastPlaybackState !== nextPlaybackState) {
        navigator.mediaSession.playbackState = nextPlaybackState;
        this._lastPlaybackState = nextPlaybackState;
      }

      const isArchive = mode === "archive";
      this._setAction("seekbackward", isArchive);
      this._setAction("seekforward", isArchive);
      this._setAction("seekto", isArchive);
      this._setAction("previoustrack", isArchive && Boolean(canPrevious));
      this._setAction("nexttrack", isArchive && Boolean(canNext));

      if (typeof navigator.mediaSession.setPositionState === "function") {
        if (mode === "live") {
          if (this._lastMode !== "live") {
            try {
              navigator.mediaSession.setPositionState();
            } catch {
              navigator.mediaSession.setPositionState(null);
            }
          }
        } else if (Number.isFinite(duration) && duration > 0) {
          const safeRate = Number.isFinite(playbackRate) && playbackRate > 0 ? playbackRate : 1;
          const safePos = Math.min(duration, Math.max(0, Number.isFinite(position) ? position : 0));
          navigator.mediaSession.setPositionState({
            duration,
            playbackRate: safeRate,
            position: safePos,
          });
        }
      }
      this._lastMode = mode;
    } catch {
      // Ignore Media Session errors on restricted platforms.
    }
  }
}

export function registerPlayerServiceWorker({ isPlaying, onUpdateReady } = {}) {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;

  const hadController = Boolean(navigator.serviceWorker.controller);
  let handledControllerChange = false;

  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!hadController || handledControllerChange) return;
    handledControllerChange = true;
    const playingNow = typeof isPlaying === "function" && Boolean(isPlaying());
    if (playingNow && typeof onUpdateReady === "function") {
      onUpdateReady();
      return;
    }
    window.location.reload();
  });

  navigator.serviceWorker
    .register("/sw.js")
    .then((registration) => {
      if (typeof document !== "undefined") {
        document.addEventListener("visibilitychange", () => {
          if (document.visibilityState === "visible") {
            registration.update().catch(() => {});
          }
        });
      }
    })
    .catch((err) => {
      console.warn("Service worker registration failed:", err);
    });
}
