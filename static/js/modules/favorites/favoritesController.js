/**
 * Controller for personal browser favorites (localStorage + BroadcastChannel sync)
 * and optional import from the legacy shared /api/favorites store.
 */

import { resolveCarouselTopic } from "../../core/carouselTopics.js";
import { formatShortDate } from "../../core/dateFormat.js";
import { filterStrictText, pickStrictLocalizedText } from "../../core/langFilter.js";
import { favoritesApi } from "./favoritesApi.js";

const STORAGE_KEY = "taranga_personal_favorites_v1";
const CHANNEL_NAME = "taranga_favorites_sync";

export function makeFavoriteKey(stationId, scheduleDate, slotTime) {
  return `${String(stationId || "").trim()}|${String(scheduleDate || "").trim()}|${String(slotTime || "").trim()}`;
}

export class FavoritesController {
  constructor(view, { onChange, getLang, getStationLabel, getCarouselTopics, getPlaybackSnapshot } = {}) {
    this.view = view;
    this.onChange = onChange || (() => {});
    this.getLang = getLang || (() => "kn");
    this.getStationLabel = getStationLabel || (() => "");
    this.getCarouselTopics = getCarouselTopics || (() => []);
    this.getPlaybackSnapshot = getPlaybackSnapshot || (() => null);
    this.items = new Map();
    this._channel = null;
    this._lastInlinePlayerKey = "";
  }

  _inlinePlayerKey(snapshot) {
    if (!snapshot || snapshot.mode !== "archive" || !snapshot.slotContext) return "";
    const { station_id, schedule_date, slot_time } = snapshot.slotContext;
    if (!station_id || !schedule_date || !slot_time) return "";
    return makeFavoriteKey(station_id, schedule_date, slot_time);
  }

  syncPlaybackState(snapshot) {
    const nextKey = this._inlinePlayerKey(snapshot);
    if (nextKey !== this._lastInlinePlayerKey) {
      this._render();
      return;
    }
    if (nextKey) {
      this.view.updateInlinePlayer(snapshot);
    }
  }

  syncPlaybackProgress(snapshot) {
    if (this._lastInlinePlayerKey && this._inlinePlayerKey(snapshot) === this._lastInlinePlayerKey) {
      this.view.updateInlinePlayer(snapshot);
    }
  }

  refreshView() {
    this._render();
  }

  init() {
    this._loadFromStorage();
    if (typeof BroadcastChannel !== "undefined") {
      this._channel = new BroadcastChannel(CHANNEL_NAME);
      this._channel.addEventListener("message", (event) => {
        if (event.data?.type === "sync") {
          this._loadFromStorage();
          this._render();
          this.onChange();
        }
      });
    }
    window.addEventListener("storage", (event) => {
      if (event.key === STORAGE_KEY) {
        this._loadFromStorage();
        this._render();
        this.onChange();
      }
    });
    this._render();
  }

  has(key) {
    return this.items.has(key);
  }

  list() {
    return Array.from(this.items.values()).sort((a, b) =>
      String(b.created_at || "").localeCompare(String(a.created_at || "")),
    );
  }

  getByKey(key) {
    return this.items.get(key) || null;
  }

  toggle(entry) {
    const key = makeFavoriteKey(entry.station_id, entry.schedule_date, entry.slot_time);
    if (this.items.has(key)) {
      this.items.delete(key);
    } else {
      this.items.set(key, {
        key,
        station_id: entry.station_id,
        station_name: entry.station_name || "",
        schedule_date: entry.schedule_date,
        slot_time: entry.slot_time,
        program_kn: entry.program_kn || "",
        program_en: entry.program_en || "",
        program_rom: entry.program_rom || "",
        archive_files: Array.isArray(entry.archive_files) ? entry.archive_files : [],
        created_at: new Date().toISOString(),
      });
    }
    this._persistAndBroadcast();
    this._render();
    this.onChange();
    return this.items.has(key);
  }

  remove(key) {
    if (!this.items.delete(key)) return false;
    this._persistAndBroadcast();
    this._render();
    this.onChange();
    return true;
  }

  saveLiveBookmark({
    station_id,
    station_name = "",
    schedule_date,
    slot_time,
    program_kn = "",
    program_en = "",
    program_rom = "",
  }) {
    const key = makeFavoriteKey(station_id, schedule_date, slot_time);
    const alreadyExists = this.items.has(key);
    if (!alreadyExists) {
      this.items.set(key, {
        key,
        station_id,
        station_name,
        schedule_date,
        slot_time,
        program_kn: program_kn || `ನೇರ ಪ್ರಸಾರ · ${slot_time}`,
        program_en: program_en || `Live Bookmark · ${slot_time}`,
        program_rom: program_rom || "",
        archive_files: [],
        seek_seconds: 0,
        is_live_bookmark: true,
        pending: true,
        has_placeholder_title: !program_kn && !program_en,
        created_at: new Date().toISOString(),
      });
      this._persistAndBroadcast();
      this._render();
      this.onChange();
    }
    return { key, created: !alreadyExists };
  }

  async resolvePendingBookmarks() {
    const pendingItems = this.list().filter(
      (fav) => !Array.isArray(fav.archive_files) || fav.archive_files.length === 0 || fav.pending,
    );
    if (!pendingItems.length) return 0;

    let resolvedCount = 0;
    await Promise.allSettled(
      pendingItems.map(async (fav) => {
        if (!fav.station_id || !fav.schedule_date || !fav.slot_time) return;
        const data = await favoritesApi.resolveSlot({
          stationId: fav.station_id,
          date: fav.schedule_date,
          time: fav.slot_time,
        });
        if (!data) return;
        const nextFiles = Array.isArray(data.archive_files) ? data.archive_files : [];
        const hasTitleUpgrade =
          fav.has_placeholder_title && Boolean(data.program_kn || data.program_en);
        if (nextFiles.length || hasTitleUpgrade) {
          const updated = {
            ...fav,
            archive_files: nextFiles.length ? nextFiles : fav.archive_files || [],
            seek_seconds: Number(data.seek_seconds || fav.seek_seconds || 0),
            pending: nextFiles.length === 0,
          };
          if (hasTitleUpgrade) {
            updated.program_kn = data.program_kn || updated.program_kn;
            updated.program_en = data.program_en || updated.program_en;
            updated.program_rom = data.program_rom || updated.program_rom;
            updated.has_placeholder_title = false;
          }
          this.items.set(fav.key, updated);
          if (nextFiles.length) resolvedCount += 1;
        }
      }),
    );

    if (resolvedCount > 0) {
      this._persistAndBroadcast();
      this._render();
      this.onChange();
    }
    return resolvedCount;
  }

  async importLegacyShared() {
    this.view.renderStatus("Importing shared favorites…");
    const data = await favoritesApi.listFavorites();
    const shared = Array.isArray(data?.favorites) ? data.favorites : [];
    let added = 0;
    for (const entry of shared) {
      const key = entry.key || makeFavoriteKey(entry.station_id, entry.schedule_date, entry.slot_time);
      if (!this.items.has(key)) {
        this.items.set(key, { ...entry, key });
        added += 1;
      }
    }
    if (added > 0) {
      this._persistAndBroadcast();
      this._render();
      this.onChange();
    }
    this.view.renderStatus(
      added > 0
        ? `Imported ${added} shared favorite(s).`
        : shared.length
          ? "All shared favorites are already in your browser list."
          : "No legacy shared favorites found on server.",
    );
    return added;
  }

  _loadFromStorage() {
    this.items.clear();
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        for (const item of parsed) {
          if (item && item.key) {
            this.items.set(item.key, item);
          }
        }
      }
    } catch (err) {
      console.warn("Failed to load personal favorites from localStorage:", err);
    }
  }

  _persistAndBroadcast() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(this.list()));
    } catch (err) {
      console.warn("Failed to persist personal favorites to localStorage:", err);
    }
    this._channel?.postMessage({ type: "sync" });
  }

  _render() {
    const lang = this.getLang();
    const carouselTopics = this.getCarouselTopics();
    const snap = this.getPlaybackSnapshot();
    const playingKey = this._inlinePlayerKey(snap);
    let matchedKey = "";
    const list = this.list().map((fav) => {
      const displayTitle = pickStrictLocalizedText(
        { kn: fav.program_kn, en: fav.program_en, rom: fav.program_rom },
        lang,
      );
      const stationLabel =
        this.getStationLabel(fav.station_id, lang) || filterStrictText(fav.station_name || "", lang);
      const dateLabel = formatShortDate(fav.schedule_date, lang);
      const inlinePlayer = playingKey && fav.key === playingKey ? snap : null;
      if (inlinePlayer) matchedKey = playingKey;
      const topic = resolveCarouselTopic(
        {
          program_kn: fav.program_kn,
          program_en: fav.program_en,
          program_rom: fav.program_rom,
          tags: fav.tags || [],
        },
        carouselTopics,
        lang,
      );
      const isPending =
        Boolean(fav.pending) || !Array.isArray(fav.archive_files) || fav.archive_files.length === 0;
      return {
        ...fav,
        displayTitle,
        stationLabel,
        dateLabel,
        topic,
        inlinePlayer,
        isPending,
        pendingLabel: lang === "kn" ? "ರೆಕಾರ್ಡಿಂಗ್ ಬಾಕಿ ಇದೆ" : "Pending recording",
      };
    });
    this._lastInlinePlayerKey = matchedKey;
    this.view.renderCount(list.length);
    this.view.renderList(list);
  }

  /**
   * Wire Favorites canvas toggle, legacy shared import, card playback, and inline player actions.
   */
  bindEvents(dom, { onPlayFavorite, onTogglePanel, onInlinePlayerAction } = {}) {
    dom.openBtn?.addEventListener("click", () => {
      if (onTogglePanel) onTogglePanel();
      else dom.dialogEl?.showModal();
    });
    dom.closeBtn?.addEventListener("click", () => dom.dialogEl?.close());
    dom.importBtn?.addEventListener("click", () => {
      this.importLegacyShared().catch((err) => {
        this.view.renderStatus(err?.message || "Import failed.");
      });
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
      const actionBtn = event.target.closest("button[data-fav-action]");
      if (actionBtn) {
        event.stopPropagation();
        if (actionBtn.dataset.favAction === "remove") {
          this.remove(actionBtn.dataset.favoriteKey);
        }
        return;
      }
      const card = event.target.closest("[data-favorite-key]");
      if (!card) return;
      const fav = this.getByKey(card.dataset.favoriteKey);
      if (fav && onPlayFavorite) {
        onPlayFavorite(fav);
      }
    });
    dom.listEl?.addEventListener("change", (event) => {
      const seekEl = event.target.closest(".inline-player-seek");
      if (!seekEl) return;
      event.stopPropagation();
      onInlinePlayerAction?.({ action: "seek", value: Number(seekEl.value) });
    });
  }
}
