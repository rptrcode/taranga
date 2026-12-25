/**
 * Pure Humble View for the Recently Played History panel.
 */

import {
  buildInlineCardPlayer,
  formatClockSeconds,
  updateInlineCardPlayer,
} from "../../core/inlineCardPlayer.js";

export class HistoryView {
  constructor(elements = {}) {
    this.countEl = elements.countEl || null;
    this.listEl = elements.listEl || null;
    this.statusEl = elements.statusEl || null;
    this.clearBtn = elements.clearBtn || null;
  }

  renderCount(count) {
    if (this.countEl) this.countEl.textContent = String(count || 0);
    if (this.clearBtn) this.clearBtn.disabled = !count;
  }

  renderStatus(message) {
    if (this.statusEl) this.statusEl.textContent = message || "";
  }

  renderHistory(items, { emptyMessage = "No recently played programs yet." } = {}) {
    if (!this.listEl) return;
    if (!Array.isArray(items) || !items.length) {
      const empty = document.createElement("div");
      empty.className = "status";
      empty.textContent = emptyMessage;
      this.listEl.replaceChildren(empty);
      return;
    }

    const track = document.createElement("div");
    track.className = "live-carousel-track";

    for (const item of items) {
      const card = document.createElement("article");
      card.className = "live-carousel-card history-card";
      card.dataset.historyKey = item.key;

      const topRow = document.createElement("div");
      topRow.className = "live-card-top";

      const metaEl = document.createElement("div");
      metaEl.className = "live-card-time";
      metaEl.textContent = [item.stationLabel, item.dateLabel, item.time].filter(Boolean).join(" · ");

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "card-fav-star";
      removeBtn.dataset.historyAction = "remove";
      removeBtn.dataset.historyKey = item.key;
      removeBtn.setAttribute("aria-label", "Remove from history");
      removeBtn.title = "Remove from history";
      removeBtn.textContent = "×";

      topRow.append(metaEl, removeBtn);

      const titleEl = document.createElement("h3");
      titleEl.className = "live-program-title";
      titleEl.textContent = item.heading || item.time || "Program";

      const progressWrap = document.createElement("div");
      progressWrap.className = "history-progress-row";
      const pct =
        item.duration > 0 ? Math.min(100, Math.max(0, Math.round((item.currentTime / item.duration) * 100))) : 0;

      const bar = document.createElement("div");
      bar.className = "history-progress-bar";
      const fill = document.createElement("div");
      fill.className = "history-progress-fill";
      fill.style.width = `${pct}%`;
      bar.appendChild(fill);

      const timeLabel = document.createElement("span");
      timeLabel.className = "history-progress-time";
      timeLabel.textContent =
        item.duration > 0
          ? `${formatClockSeconds(item.currentTime)} / ${formatClockSeconds(item.duration)}`
          : formatClockSeconds(item.currentTime);

      progressWrap.append(bar, timeLabel);

      card.append(topRow, titleEl, progressWrap);

      if (item.inlinePlayer) {
        card.classList.add("is-playing-card");
        card.appendChild(buildInlineCardPlayer(item.inlinePlayer));
      }

      track.appendChild(card);
    }

    this.listEl.replaceChildren(track);
  }

  updateInlinePlayer(snapshot) {
    updateInlineCardPlayer(this.listEl, snapshot);
  }
}
