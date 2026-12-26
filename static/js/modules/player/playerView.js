/**
 * Pure DOM view for the archive audio player bar, queue drawer, dock/float layout,
 * sleep timer button, and Live HLS radio panel.
 */

import { triggerEnterAnimation } from "../../core/uiMotion.js";

const MAX_PLAYER_HEADING_CHARS = 50;
const VALID_DOCK_MODES = new Set(["bottom", "left", "right", "float"]);

function formatSeconds(totalSeconds) {
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return "0:00";
  const rounded = Math.floor(totalSeconds);
  const hours = Math.floor(rounded / 3600);
  const minutes = Math.floor((rounded % 3600) / 60);
  const seconds = rounded % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${minutes}:${pad(seconds)}`;
}

function truncateHeading(text) {
  const str = String(text || "").trim();
  if (str.length <= MAX_PLAYER_HEADING_CHARS) return str;
  return `${str.slice(0, MAX_PLAYER_HEADING_CHARS - 1).trimEnd()}…`;
}

export class PlayerView {
  /**
   * @param {{
   *   barEl?: HTMLElement | null,
   *   headingEl?: HTMLElement | null,
   *   airtimeEl?: HTMLElement | null,
   *   recordingEl?: HTMLElement | null,
   *   playBtn?: HTMLButtonElement | null,
   *   prevBtn?: HTMLButtonElement | null,
   *   nextBtn?: HTMLButtonElement | null,
   *   seekEl?: HTMLInputElement | null,
   *   currentTimeEl?: HTMLElement | null,
   *   durationEl?: HTMLElement | null,
   *   queueListEl?: HTMLElement | null,
   *   sleepBtn?: HTMLButtonElement | null,
   *   liveBtn?: HTMLButtonElement | null,
   *   livePanelEl?: HTMLElement | null,
   *   liveStatusEl?: HTMLElement | null,
   *   liveActionBtn?: HTMLButtonElement | null,
   * }} [elements]
   */
  constructor(elements = {}) {
    this.barEl = elements.barEl || null;
    this.headingEl = elements.headingEl || null;
    this.airtimeEl = elements.airtimeEl || null;
    this.recordingEl = elements.recordingEl || null;
    this.playBtn = elements.playBtn || null;
    this.prevBtn = elements.prevBtn || null;
    this.nextBtn = elements.nextBtn || null;
    this.rewBtn = elements.rewBtn || null;
    this.fwdBtn = elements.fwdBtn || null;
    this.seekEl = elements.seekEl || null;
    this.currentTimeEl = elements.currentTimeEl || null;
    this.durationEl = elements.durationEl || null;
    this.queueListEl = elements.queueListEl || null;
    this.sleepBtn = elements.sleepBtn || null;
    this.headerPlaybackBtn = elements.headerPlaybackBtn || null;
    this.liveBtn = elements.liveBtn || null;
    this.livePanelEl = elements.livePanelEl || null;
    this.liveStatusEl = elements.liveStatusEl || null;
    this.liveActionBtn = elements.liveActionBtn || null;
  }

  setBarVisible(visible) {
    if (!this.barEl) return;
    this.barEl.hidden = !visible;
  }

  renderTrackInfo({ heading, airtime, recordingLabel }) {
    if (this.headingEl) {
      this.headingEl.textContent = truncateHeading(heading);
      this.headingEl.title = heading || "";
    }
    if (this.airtimeEl) this.airtimeEl.textContent = airtime || "";
    if (this.recordingEl) this.recordingEl.textContent = recordingLabel || "";
  }

  renderPlayState(isPlaying) {
    if (!this.playBtn) return;
    this.playBtn.textContent = isPlaying ? "⏸" : "▶";
    this.playBtn.setAttribute("aria-label", isPlaying ? "Pause" : "Play");
    this.playBtn.setAttribute("aria-pressed", String(isPlaying));
  }

  renderTransportBounds(index, queueLength) {
    if (this.prevBtn) this.prevBtn.disabled = index <= 0;
    if (this.nextBtn) this.nextBtn.disabled = index < 0 || index >= queueLength - 1;
  }

  renderSeekStep(seconds) {
    const step = Math.max(1, Math.round(Number(seconds) || 30));
    if (this.rewBtn) {
      this.rewBtn.textContent = `−${step}s`;
      this.rewBtn.setAttribute("aria-label", `Rewind ${step} seconds`);
    }
    if (this.fwdBtn) {
      this.fwdBtn.textContent = `+${step}s`;
      this.fwdBtn.setAttribute("aria-label", `Forward ${step} seconds`);
    }
  }

  renderProgress(currentTime, duration) {
    if (this.seekEl) {
      const safeDuration = Number.isFinite(duration) && duration > 0 ? duration : 0;
      this.seekEl.max = String(safeDuration);
      this.seekEl.value = String(Math.min(safeDuration, Math.max(0, currentTime || 0)));
    }
    if (this.currentTimeEl) this.currentTimeEl.textContent = formatSeconds(currentTime);
    if (this.durationEl) this.durationEl.textContent = formatSeconds(duration);
  }

  renderQueue(queue, activeIndex) {
    if (!this.queueListEl) return;
    const items = queue.map((track, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "player-queue-item";
      btn.dataset.queueIndex = String(idx);
      const active = idx === activeIndex;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-current", active ? "true" : "false");
      btn.textContent = track.label || track.relPath || `Track ${idx + 1}`;
      return btn;
    });
    this.queueListEl.replaceChildren(...items);
  }

  applyDockMode(mode, floatCoords = null) {
    if (!this.barEl) return;
    const resolved = VALID_DOCK_MODES.has(mode) ? mode : "bottom";
    this.barEl.dataset.playerMode = resolved;
    if (resolved === "float" && floatCoords) {
      const maxX = Math.max(0, (window.innerWidth || 1024) - this.barEl.offsetWidth);
      const maxY = Math.max(0, (window.innerHeight || 768) - this.barEl.offsetHeight);
      const clampedX = Math.min(maxX, Math.max(0, floatCoords.x));
      const clampedY = Math.min(maxY, Math.max(0, floatCoords.y));
      this.barEl.style.left = `${clampedX}px`;
      this.barEl.style.top = `${clampedY}px`;
    } else {
      this.barEl.style.left = "";
      this.barEl.style.top = "";
    }
  }

  renderSleepTimer(minutes) {
    if (!this.sleepBtn) return;
    const active = minutes > 0;
    this.sleepBtn.textContent = active ? `${minutes}m` : "Z";
    const desc = active ? `Sleep after ${minutes} min` : "Sleep timer off";
    this.sleepBtn.title = desc;
    this.sleepBtn.setAttribute("aria-label", "Sleep timer");
    this.sleepBtn.setAttribute("aria-description", desc);
    this.sleepBtn.setAttribute("aria-pressed", String(active));
  }

  renderHeaderPlaybackToggle({ visible = false, playing = false, loading = false, mode = "none" } = {}) {
    if (!this.headerPlaybackBtn) return;
    const isLoading = Boolean(loading);
    const isPlaying = Boolean(playing) && !isLoading;
    this.headerPlaybackBtn.hidden = !visible;
    this.headerPlaybackBtn.classList.toggle("is-playing", isPlaying);
    this.headerPlaybackBtn.classList.toggle("is-loading", isLoading);
    this.headerPlaybackBtn.setAttribute("aria-pressed", String(isPlaying || isLoading));
    this.headerPlaybackBtn.setAttribute("aria-busy", String(isLoading));

    const playIcon = this.headerPlaybackBtn.querySelector(".icon-play");
    const loadingIcon = this.headerPlaybackBtn.querySelector(".icon-loading-dots");
    const playingIcon =
      this.headerPlaybackBtn.querySelector(".icon-playing-eq") ||
      this.headerPlaybackBtn.querySelector(".icon-pause");
    // SVGElement does not reflect the .hidden JS property to the DOM attribute; use toggleAttribute.
    if (playIcon) playIcon.toggleAttribute("hidden", isPlaying || isLoading);
    if (loadingIcon) loadingIcon.toggleAttribute("hidden", !isLoading);
    if (playingIcon) playingIcon.toggleAttribute("hidden", !isPlaying);

    const labelText = isLoading ? "Loading…" : isPlaying ? (mode === "live" ? "Stop" : "Pause") : "Resume";
    const ariaLabel = isLoading
      ? mode === "live"
        ? "Connecting to live radio (click to cancel)"
        : "Loading audio (click to pause)"
      : isPlaying
        ? mode === "live"
          ? "Stop live radio"
          : "Pause playback"
        : "Resume playback";
    const labelEl = this.headerPlaybackBtn.querySelector(".header-btn-label");
    if (labelEl) labelEl.textContent = labelText;
    this.headerPlaybackBtn.setAttribute("aria-label", ariaLabel);
    this.headerPlaybackBtn.title = ariaLabel;
  }

  renderLiveButtonAvailability(available) {
    if (this.liveBtn) this.liveBtn.hidden = !available;
  }

  renderLiveState({ open, state, stationLabel }) {
    if (this.livePanelEl) {
      const wasHidden = this.livePanelEl.hidden;
      this.livePanelEl.hidden = !open;
      if (wasHidden && open) {
        triggerEnterAnimation(this.livePanelEl);
      }
    }
    if (this.liveBtn) {
      const active = state === "liveOnAir" || state === "liveConnecting";
      this.liveBtn.classList.toggle("is-live-active", active);
      this.liveBtn.setAttribute("aria-pressed", String(open));
    }
    if (this.liveStatusEl) {
      const statusText =
        state === "liveOnAir"
          ? `Live • ${stationLabel}`
          : state === "liveConnecting"
            ? `Connecting to ${stationLabel}…`
            : state === "liveError"
              ? `Stream unavailable for ${stationLabel}`
              : "";
      this.liveStatusEl.textContent = statusText;
    }
    if (this.liveActionBtn) {
      this.liveActionBtn.textContent = state === "liveError" ? "Retry" : "Stop";
      this.liveActionBtn.dataset.liveAction = state === "liveError" ? "retry" : "stop";
    }
  }
}
