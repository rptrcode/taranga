/**
 * Pure DOM rendering helpers for admin sign-in, presence counts, and Now Playing.
 */

export class AuthView {
  /**
   * @param {{
   *   authButton?: HTMLElement | null,
   *   presenceEl?: HTMLElement | null,
   *   dialogEl?: HTMLDialogElement | null,
   *   nowPlayingEl?: HTMLElement | null,
   * }} elements
   */
  constructor(elements = {}) {
    this.authButton = elements.authButton || null;
    this.presenceEl = elements.presenceEl || null;
    this.dialogEl = elements.dialogEl || null;
    this.loginForm = elements.loginForm || null;
    this.passwordInput = elements.passwordInput || null;
    this.errorEl = elements.errorEl || null;
    this.nowPlayingEl = elements.nowPlayingEl || null;
    this.usernameBtn = elements.usernameBtn || null;
    this.usernameDialog = elements.usernameDialog || null;
    this.usernameForm = elements.usernameForm || null;
    this.usernameInput = elements.usernameInput || null;
    this.usernameErrorEl = elements.usernameErrorEl || null;
    this.usernameCancelBtn = elements.usernameCancelBtn || null;
  }

  renderUsername(username) {
    if (!this.usernameBtn) return;
    const cleaned = (username || "").trim();
    this.usernameBtn.hidden = !cleaned;
    this.usernameBtn.textContent = cleaned ? `👤 ${cleaned}` : "";
    this.usernameBtn.setAttribute("aria-label", cleaned ? `Listener: ${cleaned} (click to change)` : "Set listener name");
  }

  openUsernameDialog({ currentUsername = "", mandatory = false } = {}) {
    if (!this.usernameDialog) return;
    if (this.usernameInput) {
      this.usernameInput.value = currentUsername || "";
    }
    if (this.usernameCancelBtn) {
      this.usernameCancelBtn.hidden = Boolean(mandatory);
    }
    this.usernameDialog.dataset.mandatory = String(Boolean(mandatory));
    this.renderUsernameError("");
    if (!this.usernameDialog.open) {
      this.usernameDialog.showModal();
    }
    this.usernameInput?.focus();
  }

  closeUsernameDialog() {
    this.usernameDialog?.close();
  }

  renderUsernameError(message) {
    if (!this.usernameErrorEl) return;
    this.usernameErrorEl.textContent = message || "";
    this.usernameErrorEl.hidden = !message;
  }

  openLoginDialog({ configured }) {
    const submitBtn = this.loginForm?.querySelector('button[type="submit"]');
    if (this.passwordInput) {
      this.passwordInput.value = "";
      this.passwordInput.disabled = !configured;
    }
    if (submitBtn) submitBtn.disabled = !configured;
    this.renderLoginError(
      configured
        ? ""
        : "Admin sign-in is disabled on this server. Set TARANGA_ADMIN_PASSWORD in the environment and restart.",
    );
    this.dialogEl?.showModal();
  }

  closeLoginDialog() {
    this.dialogEl?.close();
  }

  renderLoginError(message) {
    if (!this.errorEl) return;
    this.errorEl.textContent = message || "";
    this.errorEl.hidden = !message;
  }

  renderSessionStatus({ configured, authenticated }) {
    if (!this.authButton) return;
    // Keep the button clickable when unconfigured so clicking it can explain how to enable admin sign-in.
    this.authButton.disabled = false;
    this.authButton.dataset.configured = String(Boolean(configured));
    this.authButton.dataset.authenticated = String(Boolean(authenticated));
    this.authButton.title = !configured
      ? "Admin sign-in is disabled (TARANGA_ADMIN_PASSWORD not set)"
      : authenticated
        ? "Sign out of admin session"
        : "Sign in as admin";
    this.authButton.setAttribute(
      "aria-label",
      authenticated ? "Admin sign out" : "Admin sign in",
    );
    this.authButton.textContent = authenticated ? "🔓 Admin" : "🔒 Admin";
  }

  renderPresenceCounts({ open_pages: openPages, playing_users: playingUsers }) {
    if (!this.presenceEl) return;
    this.presenceEl.textContent = `Pages: ${openPages} · Listening: ${playingUsers}`;
  }

  renderNowPlaying({ recordings = [], profiles = [] }, onSaveName) {
    if (!this.nowPlayingEl) return;
    this.nowPlayingEl.replaceChildren();

    const recHeading = document.createElement("h3");
    recHeading.textContent = "Now Playing";
    this.nowPlayingEl.appendChild(recHeading);

    const recList = document.createElement("ul");
    recList.className = "now-playing-list";
    for (const rec of recordings) {
      const li = document.createElement("li");
      const station = rec.station_id ? `${rec.station_id} — ` : "";
      const names = Array.isArray(rec.usernames) && rec.usernames.length > 0 ? rec.usernames : rec.browser_ids || [];
      const who = names.length > 0 ? ` — ${names.join(", ")}` : "";
      li.textContent = `${station}${rec.filename} (${rec.listeners})${who}`;
      recList.appendChild(li);
    }
    if (recordings.length === 0) {
      const empty = document.createElement("li");
      empty.textContent = "No active recordings";
      recList.appendChild(empty);
    }
    this.nowPlayingEl.appendChild(recList);

    const profHeading = document.createElement("h3");
    profHeading.textContent = "Active Listeners";
    this.nowPlayingEl.appendChild(profHeading);

    const profList = document.createElement("ul");
    profList.className = "now-playing-list";
    for (const prof of profiles) {
      const li = document.createElement("li");
      li.className = "now-playing-profile-row";
      const ref = document.createElement("span");
      const label = prof.display_name || prof.username || `Listener ${String(prof.browser_id || "").slice(0, 8).toUpperCase()}`;
      ref.textContent = label;

      const statusBadge = document.createElement("span");
      statusBadge.className = `listener-status-badge ${prof.playing ? "is-playing" : "is-idle"}`;
      statusBadge.textContent = prof.playing ? "Playing" : "Idle";

      const input = document.createElement("input");
      input.type = "text";
      input.className = "control";
      input.maxLength = 80;
      input.value = prof.display_name || "";
      input.placeholder = "Assign alias";

      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "btn";
      saveBtn.textContent = "Save";
      saveBtn.addEventListener("click", () => {
        if (onSaveName) onSaveName(prof.browser_id, input.value);
      });

      li.append(ref, statusBadge, input, saveBtn);
      profList.appendChild(li);
    }
    if (profiles.length === 0) {
      const empty = document.createElement("li");
      empty.textContent = "No active listeners";
      profList.appendChild(empty);
    }
    this.nowPlayingEl.appendChild(profList);
  }
}
