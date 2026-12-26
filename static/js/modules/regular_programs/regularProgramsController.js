/**
 * Read-only controller for YAML-driven Regular Programs (grouped list, episode accordion, inline playback).
 */

import { resolveCarouselTopic } from "../../core/carouselTopics.js";
import { formatShortDate } from "../../core/dateFormat.js";
import { filterStrictTagDescriptors, pickStrictLocalizedText } from "../../core/langFilter.js";
import { translateUi } from "../../core/uiStrings.js";
import { regularProgramsApi } from "./regularProgramsApi.js";

export class RegularProgramsController {
  constructor(
    view,
    {
      getActiveStationId,
      onChange,
      getLang,
      getTagTranslations,
      getCarouselTopics,
      getStationLabel,
      getUiStrings,
      getSlotMeta,
      getPlaybackSnapshot,
      isFavorited,
    } = {},
  ) {
    this.view = view;
    this.getActiveStationId = getActiveStationId || (() => "");
    this.onChange = onChange || (() => {});
    this.getLang = getLang || (() => "kn");
    this.getTagTranslations = getTagTranslations || (() => ({}));
    this.getCarouselTopics = getCarouselTopics || (() => []);
    this.getStationLabel = getStationLabel || (() => "");
    this.getUiStrings = getUiStrings || (() => null);
    this.getSlotMeta = getSlotMeta || (() => null);
    this.getPlaybackSnapshot = getPlaybackSnapshot || (() => null);
    this.isFavorited = isFavorited || (() => false);

    this.programs = [];
    this.groups = [];
    this.regularEpisodes = {};
    this.regularEpisodeTitleParts = {};
    this.selectedProgramIndex = null;
    this._lastInlinePlayerKey = "";
    this._dialogEl = null;
  }

  _inlinePlayerKey(snapshot) {
    if (!snapshot || snapshot.mode !== "archive" || !snapshot.slotContext) return "";
    const { station_id, schedule_date, slot_time } = snapshot.slotContext;
    if (!station_id || !schedule_date || !slot_time) return "";
    return `${String(station_id).trim()}|${String(schedule_date).trim()}|${String(slot_time).trim()}`;
  }

  syncPlaybackState(snapshot) {
    const nextKey = this._inlinePlayerKey(snapshot);
    if (nextKey !== this._lastInlinePlayerKey) {
      this._renderGroups();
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
    this._renderGroups();
  }

  showStatus(message) {
    this.view.renderStatus(message || "");
  }

  selectProgramGroup(index) {
    const idx = Number(index);
    if (!Number.isInteger(idx) || !this.programs[idx] || this.selectedProgramIndex === idx) {
      this.clearSelectedProgramGroup();
      return;
    }
    this.view.cancelPendingAccordionClose?.();
    this.selectedProgramIndex = idx;
    this.view.renderStatus("");
    this._renderGroups({ animateOpen: true });
  }

  clearSelectedProgramGroup() {
    if (this.selectedProgramIndex === null) return;
    this.view.renderStatus("");
    if (typeof this.view.animateCloseAccordion === "function") {
      this.view.animateCloseAccordion(() => {
        this.selectedProgramIndex = null;
        this._renderGroups({ animateOpen: false });
      });
    } else {
      this.selectedProgramIndex = null;
      this._renderGroups({ animateOpen: false });
    }
  }

  _getRecordedDateSet(item) {
    if (!item) return new Set();
    if (Array.isArray(item.recorded_dates)) {
      return new Set(item.recorded_dates);
    }
    const dates = Array.isArray(item.dates) ? item.dates : [];
    return new Set(
      dates.filter((d) => Boolean(this.getSlotMeta(item.station_id, d, item.time)?.tracks?.length)),
    );
  }

  _buildExpandedGroup(lang, carouselTopics, uiStrings, snap, playingKey) {
    if (this.selectedProgramIndex === null || !this.programs[this.selectedProgramIndex]) {
      return { expandedGroup: null, matchedKey: "" };
    }
    const item = this.programs[this.selectedProgramIndex];
    const recordedDates = this._getRecordedDateSet(item);
    if (!recordedDates.size) {
      this.selectedProgramIndex = null;
      return { expandedGroup: null, matchedKey: "" };
    }
    const showTitle = pickStrictLocalizedText(item.program, lang);
    const stationLabel = this.getStationLabel(item.station_id, lang);
    const rawEntries =
      Array.isArray(item.day_entries) && item.day_entries.length
        ? item.day_entries
        : (Array.isArray(item.dates) ? item.dates : []).map((d) => ({ date: d }));

    let matchedKey = "";
    const episodes = rawEntries
      .filter((entry) => {
        const dateStr = entry.date || "";
        return (
          recordedDates.has(dateStr) ||
          Boolean(this.getSlotMeta(item.station_id, dateStr, item.time)?.tracks?.length)
        );
      })
      .sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")))
      .map((entry) => {
        const dateStr = entry.date || "";
        const liveMeta = this.getSlotMeta(item.station_id, dateStr, item.time);
        const epTitle =
          liveMeta?.heading ||
          pickStrictLocalizedText(
            { kn: entry.program_kn || item.program?.kn, en: entry.program_en || item.program?.en },
            lang,
          ) ||
          showTitle;
        const topic = resolveCarouselTopic(
          {
            title: epTitle,
            heading: liveMeta?.heading,
            subheading: liveMeta?.subheading,
            program: item.program,
            program_kn: entry.program_kn,
            program_en: entry.program_en,
            program_rom: entry.program_rom,
            tags: item.tags || [],
          },
          carouselTopics,
          lang,
        );
        const epKey = `${String(item.station_id || "").trim()}|${String(dateStr).trim()}|${String(item.time || "").trim()}`;
        const isPlaying = Boolean(playingKey && epKey === playingKey);
        if (isPlaying) matchedKey = playingKey;
        return {
          stationId: item.station_id,
          stationLabel,
          date: dateStr,
          dateLabel: formatShortDate(dateStr, lang),
          time: item.time || "",
          title: epTitle,
          topic,
          hasTracks: true,
          noRecordingLabel: "",
          isPlaying,
          isFavorited: Boolean(this.isFavorited(item.station_id, dateStr, item.time)),
        };
      });

    return {
      matchedKey,
      expandedGroup: {
        index: this.selectedProgramIndex,
        title: showTitle,
        stationLabel,
        time: item.time || "",
        closeLabel: translateUi(uiStrings, lang, "close", "Close"),
        emptyLabel: translateUi(uiStrings, lang, "no_episodes", "No airings found for this show."),
        episodes,
      },
    };
  }

  _renderGroups({ animateOpen = false } = {}) {
    const lang = this.getLang();
    const translations = this.getTagTranslations();
    const carouselTopics = this.getCarouselTopics();
    const uiStrings = this.getUiStrings();
    const snap = this.getPlaybackSnapshot();
    const playingKey = this._inlinePlayerKey(snap);

    const { expandedGroup, matchedKey: expandedMatchedKey } = this._buildExpandedGroup(
      lang,
      carouselTopics,
      uiStrings,
      snap,
      playingKey,
    );
    let matchedKey = expandedMatchedKey;

    let visibleCount = 0;
    const displayGroups = this.groups
      .map((grp) => {
        const programs = (grp.programs || [])
          .map((item) => {
            const recordedDates = this._getRecordedDateSet(item);
            const recordedCount = recordedDates.size;
            if (recordedCount <= 0) return null;
            visibleCount += 1;
            const displayTitle = pickStrictLocalizedText(item.program, lang);
            let inlinePlayer = null;
            let activeEpisodeDate = "";
            let activeEpisodeDateLabel = "";
            let activeEpisodeSubtitle = "";
            let activeEpisodeFavorited = false;
            if (
              playingKey &&
              snap?.slotContext &&
              String(snap.slotContext.station_id || "").trim() === String(item.station_id || "").trim() &&
              String(snap.slotContext.slot_time || "").trim() === String(item.time || "").trim()
            ) {
              const activeDate = String(snap.slotContext.schedule_date || "").trim();
              const hasDate =
                recordedDates.has(activeDate) ||
                (Array.isArray(item.dates) && item.dates.includes(activeDate));
              if (hasDate) {
                inlinePlayer = snap;
                matchedKey = playingKey;
                activeEpisodeDate = activeDate;
                activeEpisodeDateLabel = formatShortDate(activeDate, lang);
                activeEpisodeFavorited = Boolean(this.isFavorited(item.station_id, activeDate, item.time));
                const liveMeta = this.getSlotMeta(item.station_id, activeDate, item.time);
                const epTitle = String(liveMeta?.heading || "").trim();
                if (
                  epTitle &&
                  epTitle.toLowerCase().replace(/\s+/g, " ") !==
                    String(displayTitle || "").trim().toLowerCase().replace(/\s+/g, " ")
                ) {
                  activeEpisodeSubtitle = epTitle;
                }
              }
            }
            return {
              ...item,
              days_count: recordedCount,
              displayTitle,
              stationLabel: this.getStationLabel(item.station_id, lang),
              displayTags: filterStrictTagDescriptors(item.tags || [], lang, translations),
              topic: resolveCarouselTopic(
                { program: item.program, tags: item.tags || [] },
                carouselTopics,
                lang,
              ),
              inlinePlayer,
              activeEpisodeDate,
              activeEpisodeDateLabel,
              activeEpisodeSubtitle,
              activeEpisodeFavorited,
            };
          })
          .filter(Boolean);
        return { ...grp, programs };
      })
      .filter((grp) => grp.programs.length > 0);
    this._lastInlinePlayerKey = matchedKey;
    this.view.renderCount(visibleCount);
    this.view.renderGroups(displayGroups, { expandedGroup, animateOpen });
  }

  async init() {
    await this.refresh();
  }

  async refresh(stationId = "") {
    const targetStation = stationId || this.getActiveStationId() || "";
    const data = await regularProgramsApi.list(targetStation);
    const rawPrograms = Array.isArray(data?.programs) ? data.programs : [];
    this.programs = rawPrograms.map((item, idx) => ({ ...item, _index: idx }));

    const indexMap = new Map(
      this.programs.map((item) => [
        `${item.station_id}|${item.time}|${JSON.stringify(item.source_program || {})}`,
        item._index,
      ]),
    );
    this.groups = (Array.isArray(data?.groups) ? data.groups : []).map((grp) => ({
      time: grp.time,
      programs: (grp.programs || []).map((item) => ({
        ...item,
        _index: indexMap.get(
          `${item.station_id}|${item.time}|${JSON.stringify(item.source_program || {})}`,
        ),
      })),
    }));

    this.regularEpisodes = data?.regular_episodes || {};
    this.regularEpisodeTitleParts = data?.regular_episode_title_parts || {};

    this._renderGroups();
    this.onChange();
  }

  isRegularEpisode(stationId, scheduleDate, slotTime) {
    const key = `${String(stationId || "").trim()}|${String(scheduleDate || "").trim()}|${String(slotTime || "").trim()}`;
    return Object.prototype.hasOwnProperty.call(this.regularEpisodes, key);
  }

  getRegularProgram(stationId, scheduleDate, slotTime) {
    const key = `${String(stationId || "").trim()}|${String(scheduleDate || "").trim()}|${String(slotTime || "").trim()}`;
    const prog = this.regularEpisodes[key];
    return prog && typeof prog === "object" && Object.keys(prog).length ? prog : null;
  }

  bindEvents(elements = {}, { onTogglePanel, onPlayEpisode, onToggleFavorite, onInlinePlayerAction } = {}) {
    const { openBtn, closeBtn, dialogEl, groupsEl } = elements;

    this._dialogEl = dialogEl || null;

    openBtn?.addEventListener("click", () => {
      if (onTogglePanel) {
        const opened = onTogglePanel();
        if (opened) this.refresh().catch((err) => this.view.renderStatus(err.message));
      } else {
        this._dialogEl?.showModal();
        this.refresh().catch((err) => this.view.renderStatus(err.message));
      }
    });

    closeBtn?.addEventListener("click", () => this._dialogEl?.close());

    groupsEl?.addEventListener("click", (event) => {
      const inlineBtn = event.target.closest("[data-inline-player-action]");
      if (inlineBtn) {
        event.stopPropagation();
        onInlinePlayerAction?.({
          action: inlineBtn.dataset.inlinePlayerAction,
          trackIndex:
            inlineBtn.dataset.trackIndex !== undefined ? Number(inlineBtn.dataset.trackIndex) : undefined,
        });
        return;
      }
      if (event.target.closest(".inline-card-player")) {
        event.stopPropagation();
        return;
      }
      const favBtn = event.target.closest("button[data-regular-favorite-date]");
      if (favBtn) {
        event.stopPropagation();
        const { stationId, regularFavoriteDate: date, slotTime: time } = favBtn.dataset;
        onToggleFavorite?.({ stationId, date, time });
        return;
      }
      const closeAccordionBtn = event.target.closest(
        "[data-regular-action='close-accordion'], [data-regular-action='back']",
      );
      if (closeAccordionBtn) {
        event.stopPropagation();
        this.clearSelectedProgramGroup();
        return;
      }
      const episodeCard = event.target.closest("[data-regular-episode-date]");
      if (episodeCard) {
        event.stopPropagation();
        const { stationId, regularEpisodeDate: date, slotTime: time } = episodeCard.dataset;
        onPlayEpisode?.({ stationId, date, time });
        return;
      }
      const groupCard = event.target.closest("[data-regular-group-index]");
      if (groupCard) {
        this.selectProgramGroup(groupCard.dataset.regularGroupIndex);
      }
    });

    groupsEl?.addEventListener("change", (event) => {
      const seekEl = event.target.closest(".inline-player-seek");
      if (!seekEl) return;
      event.stopPropagation();
      onInlinePlayerAction?.({ action: "seek", value: Number(seekEl.value) });
    });
  }
}
