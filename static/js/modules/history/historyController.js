/**
 * Controller for Recently Played archive history with saved resume positions.
 */

import { formatShortDate } from "../../core/dateFormat.js";
import { translateUi } from "../../core/uiStrings.js";
import {
  clearRecentlyPlayed,
  loadRecentlyPlayed,
  removeRecentlyPlayed,
} from "../player/playerSync.js";

export class HistoryController {
  constructor(view, options = {}) {
    this.view = view;
    this.getLang = options.getLang || (() => "kn");
    this.getStationLabel = options.getStationLabel || (() => "");
    this.getUiStrings = options.getUiStrings || (() => ({}));
    this.getPlaybackSnapshot = options.getPlaybackSnapshot || (() => null);

    this.items = [];
    this._lastInlinePlayerKey = "";
  }

  init() {
    this.reload();
  }

  reload() {
    this.items = loadRecentlyPlayed();
    this.view.renderCount(this.items.length);
    this.refreshView();
  }

  _inlinePlayerKey(snapshot) {
    if (!snapshot || snapshot.mode !== "archive" || !snapshot.slotContext) return "";
    const { station_id, schedule_date, slot_time } = snapshot.slotContext;
    if (!station_id || !schedule_date || !slot_time) return "";
    return `${station_id}|${schedule_date}|${slot_time}`;
  }

  syncPlaybackState(snapshot) {
    this.items = loadRecentlyPlayed();
    this.view.renderCount(this.items.length);
    const nextKey = this._inlinePlayerKey(snapshot);
    if (nextKey !== this._lastInlinePlayerKey) {
      this.refreshView();
      return;
    }
    this.refreshView();
  }

  syncPlaybackProgress(snapshot) {
    if (this._lastInlinePlayerKey && this._inlinePlayerKey(snapshot) === this._lastInlinePlayerKey) {
      this.view.updateInlinePlayer(snapshot);
    }
  }

  refreshView() {
    const lang = this.getLang();
    const strings = this.getUiStrings();
    const snap = this.getPlaybackSnapshot();
    const playingKey = this._inlinePlayerKey(snap);
    let matchedKey = "";

    const displayItems = this.items.map((entry) => {
      const inlinePlayer = playingKey && entry.key === playingKey ? snap : null;
      if (inlinePlayer) matchedKey = playingKey;
      const stationLabel = this.getStationLabel(entry.station_id, lang) || entry.station_name || entry.station_id;
      return {
        key: entry.key,
        stationId: entry.station_id,
        stationLabel,
        dateLabel: entry.schedule_date ? formatShortDate(entry.schedule_date, lang) : "",
        time: entry.slot_time || "",
        heading: entry.heading || entry.slot_time || "",
        currentTime: Number(entry.currentTime) || 0,
        duration: Number(entry.duration) || 0,
        inlinePlayer,
      };
    });

    this._lastInlinePlayerKey = matchedKey;
    const emptyMessage = translateUi(strings, lang, "no_recent_history", "No recently played programs yet.");
    this.view.renderHistory(displayItems, { emptyMessage });
  }

  bindEvents(dom, { onTogglePanel, onResumeItem, onInlinePlayerAction } = {}) {
    dom.openBtn?.addEventListener("click", () => {
      const opened = onTogglePanel?.();
      if (opened) this.reload();
    });
    dom.clearBtn?.addEventListener("click", () => {
      clearRecentlyPlayed();
      this.reload();
    });
    dom.listEl?.addEventListener("click", (event) => {
      const inlineBtn = event.target.closest("[data-inline-player-action]");
      if (inlineBtn) {
        event.stopPropagation();
        onInlinePlayerAction?.({
          action: inlineBtn.dataset.inlinePlayerAction,
          trackIndex: inlineBtn.dataset.trackIndex !== undefined ? Number(inlineBtn.dataset.trackIndex) : undefined,
        });
        return;
      }
      if (event.target.closest(".inline-card-player")) {
        event.stopPropagation();
        return;
      }
      const removeBtn = event.target.closest("[data-history-action='remove']");
      if (removeBtn) {
        event.stopPropagation();
        const key = removeBtn.dataset.historyKey;
        if (key) {
          removeRecentlyPlayed(key);
          this.reload();
        }
        return;
      }
      const card = event.target.closest(".history-card[data-history-key]");
      if (!card) return;
      const entry = this.items.find((it) => it.key === card.dataset.historyKey);
      if (entry) onResumeItem?.(entry);
    });
    dom.listEl?.addEventListener("change", (event) => {
      const seekEl = event.target.closest(".inline-player-seek");
      if (!seekEl) return;
      event.stopPropagation();
      onInlinePlayerAction?.({ action: "seek", value: Number(seekEl.value) });
    });
  }
}
