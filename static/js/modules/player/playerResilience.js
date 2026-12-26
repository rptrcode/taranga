/**
 * Android Chrome PWA background playback resilience helpers:
 * - Mobile-tuned HLS.js buffering config & fatal error recovery (network/media backoff)
 * - Archive audio stall/error bounded recovery
 * - Page lifecycle hooks (visibilitychange, pagehide, online) for lock-screen handoff
 */

export const ANDROID_HLS_CONFIG = Object.freeze({
  enableWorker: true,
  lowLatencyMode: false,
  backBufferLength: 30,
  maxBufferLength: 60,
  maxMaxBufferLength: 120,
  liveSyncDurationCount: 4,
  liveMaxLatencyDurationCount: 10,
  manifestLoadingMaxRetry: 6,
  levelLoadingMaxRetry: 6,
  fragLoadingMaxRetry: 6,
});

const MAX_HLS_NETWORK_RETRIES = 5;
const MAX_HLS_MEDIA_RETRIES = 2;
const MAX_ARCHIVE_RETRIES = 4;
const MAX_LIVE_RETRIES = 4;
const MAX_BACKGROUND_PAUSE_RETRIES = 2;
const BACKGROUND_PAUSE_WINDOW_MS = 4_000;

/**
 * Attach fatal error recovery with exponential backoff to an Hls.js instance.
 * Automatically resets retry counters once fragments load cleanly again.
 *
 * @param {any} hls
 * @param {any} Hls
 * @param {{ onFatalUnrecoverable?: (data: any) => void, onRecovered?: (kind: string) => void }} [callbacks]
 * @returns {() => void} cleanup function
 */
export function attachHlsErrorRecovery(hls, Hls, { onFatalUnrecoverable, onRecovered } = {}) {
  if (!hls || !Hls?.Events) return () => {};

  let networkRetries = 0;
  let mediaRetries = 0;
  let retryTimer = null;

  const clearTimer = () => {
    if (retryTimer !== null) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
  };

  const resetCounters = () => {
    networkRetries = 0;
    mediaRetries = 0;
    clearTimer();
  };

  const handleFragLoaded = () => resetCounters();

  const handleError = (_event, data) => {
    if (!data?.fatal) return;

    if (data.type === Hls.ErrorTypes?.NETWORK_ERROR && networkRetries < MAX_HLS_NETWORK_RETRIES) {
      networkRetries += 1;
      const delayMs = Math.min(1000 * 2 ** (networkRetries - 1), 15_000);
      clearTimer();
      retryTimer = setTimeout(() => {
        retryTimer = null;
        try {
          hls.startLoad();
          onRecovered?.("network");
        } catch (err) {
          console.warn("HLS network recovery startLoad failed:", err);
          onFatalUnrecoverable?.(data);
        }
      }, delayMs);
      return;
    }

    if (data.type === Hls.ErrorTypes?.MEDIA_ERROR && mediaRetries < MAX_HLS_MEDIA_RETRIES) {
      mediaRetries += 1;
      try {
        if (mediaRetries >= 2 && typeof hls.swapAudioCodec === "function") {
          hls.swapAudioCodec();
        }
        hls.recoverMediaError();
        onRecovered?.("media");
      } catch (err) {
        console.warn("HLS media recovery failed:", err);
        onFatalUnrecoverable?.(data);
      }
      return;
    }

    clearTimer();
    onFatalUnrecoverable?.(data);
  };

  if (Hls.Events.FRAG_LOADED) hls.on(Hls.Events.FRAG_LOADED, handleFragLoaded);
  if (Hls.Events.ERROR) hls.on(Hls.Events.ERROR, handleError);

  return () => {
    clearTimer();
    if (typeof hls.off === "function") {
      if (Hls.Events.FRAG_LOADED) hls.off(Hls.Events.FRAG_LOADED, handleFragLoaded);
      if (Hls.Events.ERROR) hls.off(Hls.Events.ERROR, handleError);
    }
  };
}

/**
 * Coordinates archive & live stall/error backoff recovery, bounded lock-screen
 * unintended-pause recovery, and document/window lifecycle events
 * (`visibilitychange`, `pagehide`, `online`) for uninterrupted PWA background playback.
 */
export function createPlaybackResilience({
  onArchiveRecover,
  onLiveRecover,
  onLiveOnlineReconnect,
  onForeground,
  onBackground,
} = {}) {
  let archiveIntended = false;
  let archiveRetries = 0;
  let archiveRetryTimer = null;

  let liveIntended = false;
  let liveRetries = 0;
  let liveRetryTimer = null;

  let lastBackgroundAt = 0;
  let bgPauseRetries = 0;
  let bgPauseTimer = null;

  const clearArchiveTimer = () => {
    if (archiveRetryTimer !== null) {
      clearTimeout(archiveRetryTimer);
      archiveRetryTimer = null;
    }
  };

  const clearLiveTimer = () => {
    if (liveRetryTimer !== null) {
      clearTimeout(liveRetryTimer);
      liveRetryTimer = null;
    }
  };

  const clearBgPauseTimer = () => {
    if (bgPauseTimer !== null) {
      clearTimeout(bgPauseTimer);
      bgPauseTimer = null;
    }
  };

  const resetBackgroundPauseRetries = () => {
    bgPauseRetries = 0;
    clearBgPauseTimer();
  };

  const resetArchiveRetries = () => {
    archiveRetries = 0;
    clearArchiveTimer();
    resetBackgroundPauseRetries();
  };

  const resetLiveRetries = () => {
    liveRetries = 0;
    clearLiveTimer();
    resetBackgroundPauseRetries();
  };

  const markArchiveIntended = (intended) => {
    archiveIntended = Boolean(intended);
    if (!archiveIntended) {
      resetArchiveRetries();
    }
  };

  const markLiveIntended = (intended) => {
    liveIntended = Boolean(intended);
    if (!liveIntended) {
      resetLiveRetries();
    }
  };

  const scheduleArchiveRecovery = (reason = "stalled") => {
    if (!archiveIntended || archiveRetryTimer !== null) return false;
    if (archiveRetries >= MAX_ARCHIVE_RETRIES) return false;
    archiveRetries += 1;
    const delayMs = Math.min(1500 * 2 ** (archiveRetries - 1), 12_000);
    archiveRetryTimer = setTimeout(() => {
      archiveRetryTimer = null;
      if (!archiveIntended) return;
      onArchiveRecover?.(reason);
    }, delayMs);
    return true;
  };

  const scheduleLiveRecovery = (reason = "stalled") => {
    if (!liveIntended || liveRetryTimer !== null) return false;
    if (liveRetries >= MAX_LIVE_RETRIES) return false;
    liveRetries += 1;
    const delayMs = Math.min(1500 * 2 ** (liveRetries - 1), 12_000);
    liveRetryTimer = setTimeout(() => {
      liveRetryTimer = null;
      if (!liveIntended) return;
      onLiveRecover?.(reason);
    }, delayMs);
    return true;
  };

  /**
   * Bounded recovery for an unintended OS pause triggered right as the screen locks
   * (`visibilitychange` -> `hidden` or `pagehide`). Only retries within a short window
   * after backgrounding so incoming phone calls or other media apps are never overridden.
   */
  const scheduleBackgroundPauseRecovery = (kind, callback) => {
    const intended = kind === "live" ? liveIntended : archiveIntended;
    if (!intended || bgPauseTimer !== null) return false;
    const isHidden = typeof document !== "undefined" && document.visibilityState === "hidden";
    const recentlyBackgrounded = lastBackgroundAt > 0 && Date.now() - lastBackgroundAt <= BACKGROUND_PAUSE_WINDOW_MS;
    if (!isHidden && !recentlyBackgrounded) return false;
    if (!recentlyBackgrounded) return false;
    if (bgPauseRetries >= MAX_BACKGROUND_PAUSE_RETRIES) return false;

    bgPauseRetries += 1;
    const delayMs = bgPauseRetries === 1 ? 350 : 1000;
    bgPauseTimer = setTimeout(() => {
      bgPauseTimer = null;
      const stillIntended = kind === "live" ? liveIntended : archiveIntended;
      if (!stillIntended) return;
      callback?.();
    }, delayMs);
    return true;
  };

  const handleVisibilityChange = () => {
    if (typeof document === "undefined") return;
    if (document.visibilityState === "visible") {
      resetBackgroundPauseRetries();
      onForeground?.();
    } else if (document.visibilityState === "hidden") {
      lastBackgroundAt = Date.now();
      onBackground?.();
    }
  };

  const handlePageHide = () => {
    lastBackgroundAt = Date.now();
    onBackground?.();
  };

  const handleOnline = () => {
    resetArchiveRetries();
    resetLiveRetries();
    onLiveOnlineReconnect?.();
    if (archiveIntended) {
      onArchiveRecover?.("online");
    }
  };

  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("visibilitychange", handleVisibilityChange);
  }
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("pagehide", handlePageHide);
    window.addEventListener("online", handleOnline);
  }

  return {
    markArchiveIntended,
    resetArchiveRetries,
    scheduleArchiveRecovery,
    markLiveIntended,
    resetLiveRetries,
    scheduleLiveRecovery,
    scheduleBackgroundPauseRecovery,
    destroy() {
      clearArchiveTimer();
      clearLiveTimer();
      clearBgPauseTimer();
      if (typeof document !== "undefined" && typeof document.removeEventListener === "function") {
        document.removeEventListener("visibilitychange", handleVisibilityChange);
      }
      if (typeof window !== "undefined" && typeof window.removeEventListener === "function") {
        window.removeEventListener("pagehide", handlePageHide);
        window.removeEventListener("online", handleOnline);
      }
    },
  };
}
