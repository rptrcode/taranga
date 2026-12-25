/**
 * Controller coordinating admin sessions, presence heartbeats, and Now Playing refresh.
 */

import { authApi } from "./authApi.js";

const USERNAME_KEY = "taranga_username_v1";
const WINDOW_ID_KEY = "taranga_window_id_v1";
const HEARTBEAT_MS = 60_000;

function generateHexId() {
  const bytes = new Uint8Array(16);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function getOrCreateStorageId(storage, key) {
  try {
    const existing = storage.getItem(key);
    if (existing && /^[0-9a-f]{32}$/.test(existing)) {
      return existing;
    }
    const created = generateHexId();
    storage.setItem(key, created);
    return created;
  } catch {
    return generateHexId();
  }
}

function readStoredUsername() {
  try {
    return (localStorage.getItem(USERNAME_KEY) || "").trim();
  } catch {
    return "";
  }
}

function saveStoredUsername(username) {
  try {
    localStorage.setItem(USERNAME_KEY, username);
  } catch {
    // Ignore storage quota / private mode failures; keep in memory for this session.
  }
}

export class AuthController {
  /**
   * @param {import("./authView.js").AuthView} view
   * @param {{ getPlaybackState?: () => { playing: boolean, recordings: string[] } }} [options]
   */
  constructor(view, options = {}) {
    this.view = view;
    this.getPlaybackState = options.getPlaybackState || (() => ({ playing: false, recordings: [] }));
    this.username = readStoredUsername();
    this.windowId = getOrCreateStorageId(sessionStorage, WINDOW_ID_KEY);
    this.authenticated = false;
    this.configured = false;
    this._heartbeatTimer = null;
  }

  async init() {
    this.view.renderUsername(this.username);
    await this.refreshSession();
    if (this.username) {
      await this.sendHeartbeat();
    } else {
      this.view.openUsernameDialog({ currentUsername: "", mandatory: true });
    }
    this._heartbeatTimer = setInterval(() => {
      if (!this.username) return;
      this.sendHeartbeat().catch((err) => console.warn("Periodic presence heartbeat failed:", err));
    }, HEARTBEAT_MS);
  }

  destroy() {
    if (this._heartbeatTimer !== null) {
      clearInterval(this._heartbeatTimer);
      this._heartbeatTimer = null;
    }
  }

  async refreshSession() {
    const status = await authApi.getSession();
    this.configured = Boolean(status.configured);
    this.authenticated = Boolean(status.authenticated);
    this.view.renderSessionStatus(status);
    return status;
  }

  async login(password) {
    const result = await authApi.login(password);
    this.authenticated = Boolean(result.authenticated);
    this.view.renderSessionStatus({
      configured: this.configured,
      authenticated: this.authenticated,
    });
    return result;
  }

  async logout() {
    const result = await authApi.logout();
    this.authenticated = Boolean(result.authenticated);
    this.view.renderSessionStatus({
      configured: this.configured,
      authenticated: this.authenticated,
    });
    return result;
  }

  async setUsername(nextUsername) {
    const cleaned = String(nextUsername || "").trim();
    if (!cleaned) {
      throw new Error("Please enter a valid name.");
    }
    const previous = this.username;
    this.username = cleaned;
    saveStoredUsername(cleaned);
    this.view.renderUsername(cleaned);
    if (previous && previous !== cleaned) {
      this.sendHeartbeat({ closed: true, usernameOverride: previous }).catch((err) =>
        console.debug("Previous username close heartbeat failed:", err),
      );
    }
    await this.sendHeartbeat();
    return cleaned;
  }

  async sendHeartbeat({ closed = false, playbackStarted = false, usernameOverride = "" } = {}) {
    const activeUsername = (usernameOverride || this.username || "").trim();
    if (!activeUsername) return null;
    const { playing, recordings } = this.getPlaybackState();
    const counts = await authApi.sendPresence({
      username: activeUsername,
      window_id: this.windowId,
      is_page: true,
      playing: Boolean(playing),
      closed,
      playback_started: playbackStarted,
      recordings: Array.isArray(recordings) ? recordings : [],
    });
    this.view.renderPresenceCounts(counts);
    return counts;
  }

  async refreshNowPlaying() {
    const snapshot = await authApi.getNowPlaying();
    this.view.renderNowPlaying(snapshot, async (browserId, displayName) => {
      try {
        await authApi.setListenerName(browserId, displayName);
        await this.refreshNowPlaying();
      } catch (err) {
        console.warn("Failed to save listener display name:", err);
      }
    });
    return snapshot;
  }

  /**
   * Wire DOM events for admin sign-in/out, Now Playing dialog, and unload heartbeat.
   */
  bindEvents(dom, { onAuthChange } = {}) {
    dom.authBtn?.addEventListener("click", async () => {
      if (this.authenticated) {
        try {
          await this.logout();
          if (onAuthChange) await onAuthChange();
        } catch (err) {
          console.warn("Admin sign-out failed:", err);
        }
      } else {
        this.view.openLoginDialog({ configured: this.configured });
      }
    });

    dom.cancelBtn?.addEventListener("click", () => this.view.closeLoginDialog());

    dom.loginForm?.addEventListener("submit", async (event) => {
      event.preventDefault();
      this.view.renderLoginError("");
      try {
        await this.login(dom.passwordInput?.value || "");
        this.view.closeLoginDialog();
        if (onAuthChange) await onAuthChange();
      } catch (err) {
        this.view.renderLoginError(err?.message || "Sign-in failed.");
      }
    });

    dom.nowPlayingBtn?.addEventListener("click", async () => {
      try {
        await this.refreshNowPlaying();
        dom.nowPlayingDialog?.showModal();
      } catch (err) {
        console.warn("Failed to load Now Playing snapshot:", err);
      }
    });
    dom.nowPlayingCloseBtn?.addEventListener("click", () => dom.nowPlayingDialog?.close());

    dom.usernameBtn?.addEventListener("click", () => {
      this.view.openUsernameDialog({
        currentUsername: this.username,
        mandatory: !this.username,
      });
    });

    dom.usernameCancelBtn?.addEventListener("click", () => {
      if (this.username) this.view.closeUsernameDialog();
    });

    dom.usernameDialog?.addEventListener("cancel", (event) => {
      if (!this.username) {
        event.preventDefault();
      }
    });

    dom.usernameForm?.addEventListener("submit", async (event) => {
      event.preventDefault();
      this.view.renderUsernameError("");
      const candidate = (dom.usernameInput?.value || "").trim();
      if (!candidate) {
        this.view.renderUsernameError("Please enter a valid name.");
        dom.usernameInput?.focus();
        return;
      }
      try {
        await this.setUsername(candidate);
        this.view.closeUsernameDialog();
      } catch (err) {
        this.view.renderUsernameError(err?.message || "Unable to save name.");
      }
    });

    window.addEventListener("beforeunload", () => {
      // Best-effort close signal during page unload; browser may abort in-flight requests.
      this.sendHeartbeat({ closed: true }).catch((err) => console.debug("Unload heartbeat aborted:", err));
    });
  }
}
