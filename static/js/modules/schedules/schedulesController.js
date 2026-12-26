/**
 * Controller coordinating station manifests, schedule views (Date/Time/Time-Range/Search),
 * List/Carousel layouts, non-destructive heading splitting, and the Admin Transcripts browser.
 */

import { resolveCarouselTopic } from "../../core/carouselTopics.js";
import {
  formatCalendarMonth,
  formatShortDate,
  formatShortMonth,
  getWeekdayShortLabels,
  normalizeUiLang,
} from "../../core/dateFormat.js";
import {
  filterStrictTagDescriptors,
  pickStrictCityInitial,
  pickStrictLocalizedText,
  pickStrictStationLabel,
} from "../../core/langFilter.js";
import { bindHorizontalSwipe } from "../../core/touchGestures.js";
import { bindAnimatedDialog } from "../../core/uiMotion.js";
import { translateUi } from "../../core/uiStrings.js";
import { ProgramHeadingSplitter, parseClockToMinutes } from "./headingSplitter.js";
import { schedulesApi } from "./schedulesApi.js";
import { TRANSCRIPT_VARIANTS } from "./schedulesView.js";

const ACTIVE_STATION_STORAGE_KEY = "taranga_active_station_v1";

function loadSavedStationId() {
  try {
    return localStorage.getItem(ACTIVE_STATION_STORAGE_KEY) || "";
  } catch (err) {
    console.warn("Failed to read saved station from localStorage:", err);
    return "";
  }
}

function saveActiveStationId(stationId) {
  if (!stationId) return;
  try {
    localStorage.setItem(ACTIVE_STATION_STORAGE_KEY, stationId);
  } catch (err) {
    console.warn("Failed to persist active station to localStorage:", err);
  }
}

/**
 * Normalize archive recording entries from a schedule slot or favorite record.
 * @param {Record<string, any> | null | undefined} slot
 * @returns {Array<{ relPath: string, label: string }>}
 */
export function getArchiveFilesForSlot(slot) {
  const files = slot?.archive_files || slot?.recordings || [];
  if (!Array.isArray(files)) return [];
  return files
    .map((entry) => {
      if (typeof entry === "string") return { relPath: entry, label: entry.split("/").pop() || entry };
      if (entry && typeof entry === "object") {
        const relPath = entry.rel_path || entry.path || entry.file || "";
        return relPath ? { relPath, label: entry.filename || relPath.split("/").pop() || relPath } : null;
      }
      return null;
    })
    .filter(Boolean);
}

export function getNowIst(now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(now);
  const map = {};
  for (const part of parts) {
    if (part.type !== "literal") map[part.type] = part.value;
  }
  const hour = Number(map.hour) % 24;
  const minute = Number(map.minute) || 0;
  return {
    date: `${map.year}-${map.month}-${map.day}`,
    minutes: hour * 60 + minute,
  };
}

function parseYearMonth(isoDate) {
  const match = typeof isoDate === "string" ? isoDate.match(/^(\d{4})-(\d{2})-\d{2}$/) : null;
  if (!match) return null;
  return { year: Number(match[1]), month: Number(match[2]) - 1 };
}

function findLiveNowIndex(rows, nowMinutes) {
  if (!Array.isArray(rows) || !rows.length || !Number.isFinite(nowMinutes)) return -1;
  let bestIndex = -1;
  let bestMins = -1;
  rows.forEach((row, index) => {
    const mins = parseClockToMinutes(row.time);
    if (mins !== null && mins <= nowMinutes && mins >= bestMins) {
      bestMins = mins;
      bestIndex = index;
    }
  });
  return bestIndex;
}

function extractProgramText(slot, lang = "kn") {
  const program = slot?.program;
  if (program !== undefined && program !== null) {
    return pickStrictLocalizedText(program, lang);
  }
  return pickStrictLocalizedText(slot?.title || "", lang);
}

function slotMatchesQuery(slot, lowerQuery) {
  if (!lowerQuery) return true;
  const program = slot?.program;
  const fields =
    program && typeof program === "object"
      ? [program.kn, program.en, program.rom, slot.time]
      : [program, slot?.title, slot?.time];
  return fields.some((field) => String(field || "").toLowerCase().includes(lowerQuery));
}

export class SchedulesController {
  /**
   * @param {import("./schedulesView.js").SchedulesView} view
   * @param {{
   *   lang?: string,
   *   isAdmin?: () => boolean,
   *   splitterHooks?: {
   *     getTitleOverride?: Function,
   *     getRegularProgram?: Function,
   *   },
   * }} [options]
   */
  constructor(view, options = {}) {
    this.view = view;
    this.lang = normalizeUiLang(options.lang || "kn");
    this.isAdmin = options.isAdmin || (() => false);
    this.isLiveActive = options.isLiveActive || (() => false);
    this.getDefaultStationId = options.getDefaultStationId || (() => "");
    this.getPlaybackSnapshot = options.getPlaybackSnapshot || (() => null);
    this.getNowIst = options.getNowIst || getNowIst;
    this.getTagsForProgram = options.getTagsForProgram || (() => []);
    this.isFavorited = options.isFavorited || (() => false);
    this.hasReminder = options.hasReminder || (() => false);
    this.isRegularEpisode = options.isRegularEpisode || (() => false);
    this.onLocationChange = options.onLocationChange || null;
    this.splitter = new ProgramHeadingSplitter(options.splitterHooks);

    this.stations = [];
    this.carouselTopics = [];
    this.tagTranslations = {};
    this.uiStrings = {};
    this.stationCache = new Map();
    this.activeStationId = null;
    this.activeDate = null;
    this.availableDates = [];
    this.availableTimes = [];
    this.activeTime = null;
    this.timeRange = null; // { startMin, endMin, startStr, endStr, presetKey, allStations }
    this.searchQuery = "";
    this.viewMode = "date"; // "date" | "time" | "time-range" | "search"

    this.transcriptCatalog = [];
    this._transcriptAbort = null;
    this._stationSwitchToken = 0;
    this._calendarYear = null;
    this._calendarMonth = null;
    this._liveNowTimer = null;
    this._lastLiveNowKey = "";
    this._lastInlinePlayerKey = "";
    this._emptyStatusKey = "";
  }

  _findStationByQuery(rawStation) {
    const target = String(rawStation || "").trim().toLowerCase();
    if (!target) return null;
    return (
      this.stations.find(
        (s) =>
          String(s.id || "").toLowerCase() === target ||
          String(s.key || "").toLowerCase() === target,
      ) || null
    );
  }

  async init({ deepLink = null } = {}) {
    const [manifest, catalog] = await Promise.all([
      schedulesApi.getStationsManifest(),
      schedulesApi.getProgramCatalog().catch((err) => {
        console.warn("Failed to load program catalog:", err);
        return null;
      }),
    ]);
    if (catalog) {
      this.splitter.setCatalog(catalog);
      this.carouselTopics = Array.isArray(catalog.carousel_topics) ? catalog.carousel_topics : [];
      this.tagTranslations =
        catalog.tag_translations && typeof catalog.tag_translations === "object"
          ? catalog.tag_translations
          : {};
      this.uiStrings =
        catalog.ui_strings && typeof catalog.ui_strings === "object"
          ? catalog.ui_strings
          : {};
    }

    this.stations = Array.isArray(manifest?.stations) ? manifest.stations : [];
    if (!this.stations.length) {
      this.view.renderStatus("No stations available.");
      return null;
    }

    const deepStation = deepLink?.station ? this._findStationByQuery(deepLink.station) : null;
    const savedId = loadSavedStationId();
    const defaultStationId = String(this.getDefaultStationId() || "").trim().toLowerCase();
    const preferred =
      deepStation ||
      this.stations.find((s) => s.id === savedId) ||
      (defaultStationId && this._findStationByQuery(defaultStationId)) ||
      this.stations.find((s) => Number(s.days_count) > 0) ||
      this.stations[0];
    await this.selectStation(preferred.id, { notifyLocation: !deepLink?.date && !deepLink?.time });

    if (deepLink && (deepLink.date || deepLink.time)) {
      return this.applyDeepLink({
        station: deepStation ? deepStation.id : preferred.id,
        date: deepLink.date || "",
        time: deepLink.time || "",
      });
    }
    return null;
  }

  async applyDeepLink({ station = "", date = "", time = "" } = {}) {
    const matchedStation = station ? this._findStationByQuery(station) : null;
    if (matchedStation && matchedStation.id !== this.activeStationId) {
      await this.selectStation(matchedStation.id, { notifyLocation: false });
    }
    const targetStationId = this.activeStationId;
    if (!targetStationId) return null;

    if (date && this.availableDates.includes(date)) {
      this.setDateView(date, { notifyLocation: false });
    }
    const targetDate = this.activeDate;
    this.onLocationChange?.({ stationId: targetStationId, date: targetDate || "", time: time || "" });

    if (time && targetDate) {
      const meta = this.getSlotMeta(targetStationId, targetDate, time);
      this.view.scrollToSlotCard(targetStationId, targetDate, time, { highlight: true });
      return meta;
    }
    return null;
  }

  async ensureStationLoaded(stationId) {
    if (this.stationCache.has(stationId)) {
      return this.stationCache.get(stationId);
    }
    try {
      const data = await schedulesApi.getStationSchedule(stationId);
      this.stationCache.set(stationId, data);
      return data;
    } catch (err) {
      // Live-only or not-yet-synced stations may lack a generated JSON file; do not cache 404s
      // so newly generated schedules are picked up automatically when the user switches back.
      if (err?.status === 404) {
        return { days: {}, _missing: true };
      }
      throw err;
    }
  }

  async selectStation(stationId, { notifyLocation = true } = {}) {
    const token = ++this._stationSwitchToken;
    this.activeStationId = stationId;
    saveActiveStationId(stationId);
    this.viewMode = "date";
    this.timeRange = null;
    this.searchQuery = "";
    this._renderStationControls();
    this.view.renderStatus("Loading schedule…");

    let data;
    try {
      data = await this.ensureStationLoaded(stationId);
    } catch (err) {
      console.warn(`Failed to load schedule for ${stationId}:`, err);
      if (token !== this._stationSwitchToken || this.activeStationId !== stationId) return;
      this.availableDates = [];
      this.availableTimes = [];
      this.activeDate = null;
      this.activeTime = null;
      this._renderDateControls();
      this._renderTimeControls();
      this.view.renderStatus("Could not load schedule.");
      return;
    }
    if (token !== this._stationSwitchToken || this.activeStationId !== stationId) return;

    this._applyStationSchedule(stationId, data, {
      liveMode: this.isLiveActive(),
      scrollToLive: this.isLiveActive(),
    });
    if (notifyLocation) {
      this.onLocationChange?.({ stationId: this.activeStationId, date: this.activeDate || "", time: "" });
    }
  }

  /**
   * Synchronize schedule view when Live streaming starts, switches station, or stops.
   */
  async syncForLiveState({ active = false, stationId = null } = {}) {
    const targetStationId = stationId || this.activeStationId;
    this._syncLiveTimer(Boolean(active));
    if (!targetStationId) return;

    if (targetStationId !== this.activeStationId) {
      await this.selectStation(targetStationId);
      return;
    }

    const token = ++this._stationSwitchToken;
    this.viewMode = "date";
    this.timeRange = null;
    this.searchQuery = "";

    let data;
    try {
      data = await this.ensureStationLoaded(targetStationId);
    } catch (err) {
      console.warn(`Failed to sync schedule for ${targetStationId}:`, err);
      return;
    }
    if (token !== this._stationSwitchToken || this.activeStationId !== targetStationId) return;

    this._applyStationSchedule(targetStationId, data, {
      liveMode: Boolean(active),
      scrollToLive: Boolean(active),
    });
  }

  _renderEmptyStatus(key) {
    const fallbacks = {
      live_no_schedule: "No schedule available at this point",
      no_schedule_available: "No schedule available at this point",
      no_recorded_schedules: "No recorded schedules available yet.",
      no_programs_found: "No programs found.",
    };
    const fallback = fallbacks[key] || "No programs found.";
    this.view.renderStatus(translateUi(this.uiStrings, this.lang, key, fallback));
  }

  _applyStationSchedule(stationId, data, { liveMode = false, scrollToLive = false } = {}) {
    this._syncLiveTimer(liveMode);
    this.availableTimes = this._getDistinctTimes(data, { recordedOnly: !liveMode });
    this.activeTime = null;
    this._renderTimeControls();

    const allDates = this._getDates(data);

    if (liveMode) {
      const { date: todayIst } = this.getNowIst();
      this.availableDates = allDates;
      const daysMap = this._getDaysMap(data);
      const todaySlots = allDates.includes(todayIst) ? this._extractSlots(daysMap[todayIst]) : [];
      if (data?._missing || !todaySlots.length) {
        this.activeDate = null;
        this._lastLiveNowKey = "";
        this._emptyStatusKey = "live_no_schedule";
        this._renderDateControls({ unavailableLabel: "Today (unavailable)" });
        this._renderEmptyStatus("live_no_schedule");
        return;
      }
      this._emptyStatusKey = "";
      this.activeDate = todayIst;
      this._renderDateControls();
      this.renderCurrentView({ scrollToLive });
      return;
    }

    if (data?._missing || !allDates.length) {
      this.availableDates = [];
      this.activeDate = null;
      this._lastLiveNowKey = "";
      this._emptyStatusKey = "no_schedule_available";
      this._renderDateControls();
      this._renderEmptyStatus("no_schedule_available");
      return;
    }

    const recordedDates = this._getRecordedDates(data);
    this.availableDates = recordedDates;
    if (!recordedDates.length) {
      this.activeDate = null;
      this._lastLiveNowKey = "";
      this._emptyStatusKey = "no_recorded_schedules";
      this._renderDateControls();
      this._renderEmptyStatus("no_recorded_schedules");
      return;
    }

    this._emptyStatusKey = "";
    this.activeDate = recordedDates[0];
    this._renderDateControls();
    this.renderCurrentView();
  }

  setLanguage(lang) {
    const normalized = normalizeUiLang(lang);
    if (this.lang === normalized) return;
    this.lang = normalized;
    if (!this.stations.length) return;
    this._renderStationControls();
    this._renderDateControls();
    this._renderTimeControls();
    if (this._calendarYear !== null && this._calendarMonth !== null) {
      this._renderCalendarMonth();
    }
    if (this.activeStationId) {
      this.renderCurrentView();
    }
  }

  _renderStationControls() {
    const displayStations = this.stations.map((station) => ({
      ...station,
      displayLabel: pickStrictStationLabel(station, this.lang),
      triggerInitial: pickStrictCityInitial(station, this.lang),
    }));
    this.view.renderStations(displayStations, this.activeStationId, this.lang);
  }

  _renderDateControls({ unavailableLabel = "" } = {}) {
    const dateOptions = this.availableDates.map((iso) => ({
      value: iso,
      label: formatShortDate(iso, this.lang),
    }));
    const activeDateLabel = this.activeDate ? formatShortDate(this.activeDate, this.lang) : "";
    const activeMonthLabel = this.activeDate ? formatShortMonth(this.activeDate, this.lang) : "";
    this.view.renderDates(dateOptions, this.activeDate, { activeDateLabel, activeMonthLabel, unavailableLabel });
  }

  async navigateToSlot(stationId, dateStr) {
    if (stationId && stationId !== this.activeStationId) {
      await this.selectStation(stationId);
    }
    if (dateStr && dateStr !== this.activeDate) {
      this.setDateView(dateStr);
    } else {
      this.renderCurrentView();
    }
    this.view.scrollToPlayingCard();
  }

  setDateView(dateStr, { notifyLocation = true } = {}) {
    if (!dateStr) return;
    if (!this.isLiveActive() && !this.availableDates.includes(dateStr)) return;
    this.viewMode = "date";
    this.activeDate = dateStr;
    this.activeTime = null;
    this.timeRange = null;
    this.view.renderDateTrigger(this.activeDate, {
      activeDateLabel: formatShortDate(this.activeDate, this.lang),
    });
    this._renderTimeControls();
    const isLiveToday = this.isLiveActive() && dateStr === this.getNowIst().date;
    this.renderCurrentView({ scrollToLive: isLiveToday });
    if (notifyLocation) {
      this.onLocationChange?.({ stationId: this.activeStationId || "", date: this.activeDate || "", time: "" });
    }
  }

  openDatePicker() {
    const seed = this.activeDate || this.availableDates[0] || this.getNowIst().date;
    const parsed = parseYearMonth(seed) || parseYearMonth(this.getNowIst().date);
    if (parsed) {
      this._calendarYear = parsed.year;
      this._calendarMonth = parsed.month;
    }
    this._renderCalendarMonth();
  }

  stepCalendarMonth(delta) {
    if (this._calendarYear === null || this._calendarMonth === null) {
      this.openDatePicker();
      return;
    }
    const next = new Date(Date.UTC(this._calendarYear, this._calendarMonth + delta, 1));
    this._calendarYear = next.getUTCFullYear();
    this._calendarMonth = next.getUTCMonth();
    this._renderCalendarMonth();
  }

  _renderCalendarMonth() {
    if (this._calendarYear === null || this._calendarMonth === null) return;
    const currentMonthKey = this._calendarYear * 12 + this._calendarMonth;
    let minMonthKey = currentMonthKey;
    let maxMonthKey = currentMonthKey;
    for (const iso of this.availableDates) {
      const ym = parseYearMonth(iso);
      if (!ym) continue;
      const key = ym.year * 12 + ym.month;
      if (key < minMonthKey) minMonthKey = key;
      if (key > maxMonthKey) maxMonthKey = key;
    }

    const statusMessage = !this.availableDates.length
      ? "No available dates for this station yet."
      : this.isLiveActive()
        ? "Select any available schedule date."
        : "Only dates with recordings are selectable.";

    const snap = this.getPlaybackSnapshot();
    let playingDate = null;
    if (snap?.playing) {
      if (snap.mode === "live") {
        playingDate = this.getNowIst().date;
      } else if (
        snap.mode === "archive" &&
        snap.slotContext?.station_id === this.activeStationId &&
        snap.slotContext?.schedule_date
      ) {
        playingDate = snap.slotContext.schedule_date;
      }
    }

    this.view.renderDateCalendar({
      year: this._calendarYear,
      month: this._calendarMonth,
      monthLabel: formatCalendarMonth(this._calendarYear, this._calendarMonth, this.lang),
      weekdayLabels: getWeekdayShortLabels(this.lang),
      availableDates: this.availableDates,
      activeDate: this.activeDate,
      todayDate: this.getNowIst().date,
      playingDate,
      canPrevMonth: currentMonthKey > minMonthKey,
      canNextMonth: currentMonthKey < maxMonthKey,
      statusMessage,
      formatDayLabel: (iso) => formatShortDate(iso, this.lang),
    });
  }

  _renderTimeControls() {
    const allTimesLabel = translateUi(this.uiStrings, this.lang, "all_times", "All times");
    const selectTimeTitle = translateUi(this.uiStrings, this.lang, "select_time", "Select Time");
    let label = allTimesLabel;
    let isActive = false;

    if (this.viewMode === "time" && this.activeTime) {
      label = this.activeTime;
      isActive = true;
    } else if (this.viewMode === "time-range" && this.timeRange) {
      const baseLabel = this.timeRange.presetKey
        ? translateUi(this.uiStrings, this.lang, this.timeRange.presetKey, `${this.timeRange.startStr}–${this.timeRange.endStr}`)
        : `${this.timeRange.startStr}–${this.timeRange.endStr}`;
      label = this.timeRange.allStations ? `${baseLabel} • *` : baseLabel;
      isActive = true;
    }

    this.view.renderTimeTrigger({ label, isActive, title: selectTimeTitle });
  }

  openTimePicker({ statusMessage = "" } = {}) {
    const snap = this.getPlaybackSnapshot();
    let playingTime = null;
    if (
      snap?.playing &&
      snap.mode === "archive" &&
      snap.slotContext?.station_id === this.activeStationId &&
      snap.slotContext?.slot_time
    ) {
      playingTime = snap.slotContext.slot_time;
    }
    const emptyMsg = !this.availableTimes.length
      ? translateUi(this.uiStrings, this.lang, "no_time_slots", "No time slots available for this station yet.")
      : "";
    this.view.renderTimePickerDialog({
      times: this.availableTimes,
      activeMode: this.viewMode,
      activeTime: this.activeTime,
      activeRange: this.timeRange,
      playingTime,
      statusMessage: statusMessage || emptyMsg,
    });
  }

  clearTimeFilter() {
    this.viewMode = "date";
    this.activeTime = null;
    this.timeRange = null;
    this._renderTimeControls();
    this.renderCurrentView();
  }

  setTimeView(timeStr) {
    if (!timeStr) return;
    this.viewMode = "time";
    this.activeTime = timeStr;
    this.timeRange = null;
    this._renderTimeControls();
    this.renderCurrentView();
  }

  async setTimeRangeView(startTime, endTime, { allStations = false, presetKey = "" } = {}) {
    const startMin = parseClockToMinutes(startTime);
    const endMin = parseClockToMinutes(endTime);
    if (startMin === null || endMin === null || startMin > endMin) {
      const errMsg = translateUi(
        this.uiStrings,
        this.lang,
        "invalid_time_range",
        "Start time must be earlier than end time.",
      );
      this.openTimePicker({ statusMessage: errMsg });
      return false;
    }

    this.viewMode = "time-range";
    this.activeTime = null;
    this.timeRange = {
      startMin,
      endMin,
      startStr: String(startTime || "").trim(),
      endStr: String(endTime || "").trim(),
      presetKey: String(presetKey || ""),
      allStations,
    };
    this._renderTimeControls();
    if (allStations) {
      await Promise.all(this.stations.map((s) => this.ensureStationLoaded(s.id)));
    }
    this.renderCurrentView();
    return true;
  }

  async setSearchView(query, { allStations = false } = {}) {
    this.searchQuery = String(query || "").trim();
    this.viewMode = this.searchQuery ? "search" : "date";
    if (allStations && this.searchQuery) {
      await Promise.all(this.stations.map((s) => this.ensureStationLoaded(s.id)));
    }
    this.renderCurrentView({ allStations });
  }

  _inlinePlayerKeyFromSnapshot(snapshot) {
    if (!snapshot || snapshot.mode !== "archive" || !snapshot.slotContext) return "";
    const { station_id, schedule_date, slot_time } = snapshot.slotContext;
    if (!station_id || !schedule_date || !slot_time) return "";
    return `${station_id}|${schedule_date}|${slot_time}`;
  }

  syncPlaybackState(snapshot) {
    const nextKey = this._inlinePlayerKeyFromSnapshot(snapshot);
    if (nextKey !== this._lastInlinePlayerKey) {
      this.renderCurrentView();
      return;
    }
    if (nextKey) {
      this.view.updateInlinePlayer(snapshot);
    }
  }

  syncPlaybackProgress(snapshot) {
    if (this._lastInlinePlayerKey && this._inlinePlayerKeyFromSnapshot(snapshot) === this._lastInlinePlayerKey) {
      this.view.updateInlinePlayer(snapshot);
    }
  }

  renderCurrentView({ allStations = false, scrollToLive = false } = {}) {
    if (this.viewMode === "date" && !this.activeDate && this._emptyStatusKey) {
      this._renderEmptyStatus(this._emptyStatusKey);
      return;
    }

    const stationIds =
      (this.viewMode === "time-range" && this.timeRange?.allStations) ||
      (this.viewMode === "search" && allStations)
        ? this.stations.map((s) => s.id)
        : this.activeStationId
          ? [this.activeStationId]
          : [];

    const rows = this._collectRows(stationIds);
    const showStationCol = stationIds.length > 1;

    let liveNowIndex = -1;
    if (this.isLiveActive() && this.viewMode === "date" && this.activeDate) {
      const nowIst = this.getNowIst();
      if (this.activeDate === nowIst.date) {
        liveNowIndex = findLiveNowIndex(rows, nowIst.minutes);
      }
    }
    if (liveNowIndex >= 0) {
      rows[liveNowIndex].isLiveNow = true;
      this._lastLiveNowKey = `${this.activeDate}|${liveNowIndex}`;
    } else {
      this._lastLiveNowKey = "";
    }

    const snap = this.getPlaybackSnapshot();
    const targetKey = this._inlinePlayerKeyFromSnapshot(snap);
    let matchedKey = "";
    if (targetKey) {
      for (const row of rows) {
        if (`${row.stationId}|${row.date}|${row.time}` === targetKey) {
          row.inlinePlayer = snap;
          matchedKey = targetKey;
          break;
        }
      }
    }
    this._lastInlinePlayerKey = matchedKey;
    const emptyMessage = this.isLiveActive()
      ? translateUi(this.uiStrings, this.lang, "live_no_schedule", "No schedule available at this point")
      : translateUi(this.uiStrings, this.lang, "no_programs_found", "No programs found.");
    this.view.renderScheduleCarousel(rows, {
      activeIndex: liveNowIndex >= 0 ? liveNowIndex : 0,
      showStation: showStationCol,
      emptyMessage,
    });

    if (scrollToLive && liveNowIndex >= 0) {
      this.view.scrollToLiveNow();
    }
  }

  _syncLiveTimer(active) {
    if (this._liveNowTimer !== null) {
      clearTimeout(this._liveNowTimer);
      this._liveNowTimer = null;
    }
    if (!active) return;

    const delayMs = this._computeNextLiveRolloverMs();
    this._liveNowTimer = setTimeout(() => {
      this._liveNowTimer = null;
      this._handleLiveClockTick();
      if (this.isLiveActive()) {
        this._syncLiveTimer(true);
      }
    }, delayMs);
  }

  _computeNextLiveRolloverMs() {
    const nowIst = this.getNowIst();
    const nowMinutes = Number(nowIst?.minutes);
    const nowSeconds = new Date().getSeconds();
    if (!Number.isFinite(nowMinutes)) return 60_000;

    let nextSlotMinutes = 24 * 60; // Default to IST midnight rollover
    if (this.activeStationId && this.viewMode === "date" && this.activeDate === nowIst.date) {
      const rows = this._collectRows([this.activeStationId]);
      for (const row of rows) {
        const m = parseClockToMinutes(row.time);
        if (m !== null && m > nowMinutes && m < nextSlotMinutes) {
          nextSlotMinutes = m;
        }
      }
    }
    const deltaSeconds = Math.max(1, (nextSlotMinutes - nowMinutes) * 60 - nowSeconds);
    return Math.min(deltaSeconds * 1000, 3_600_000);
  }

  _handleLiveClockTick() {
    if (!this.isLiveActive()) {
      this._syncLiveTimer(false);
      return;
    }
    if (!this.activeStationId || this.viewMode !== "date") return;

    const nowIst = this.getNowIst();
    if (this.activeDate && this.activeDate !== nowIst.date) {
      // IST date rolled past midnight while live: reload today's schedule.
      const data = this.stationCache.get(this.activeStationId);
      if (data) this._applyStationSchedule(this.activeStationId, data, { liveMode: true, scrollToLive: true });
      return;
    }
    if (!this.activeDate) return;

    const rows = this._collectRows([this.activeStationId]);
    const nextIndex = findLiveNowIndex(rows, nowIst.minutes);
    const nextKey = nextIndex >= 0 ? `${this.activeDate}|${nextIndex}` : "";
    if (nextKey !== this._lastLiveNowKey) {
      this.renderCurrentView({ scrollToLive: nextIndex >= 0 });
    }
  }

  async loadTranscriptCatalog(stationId = null) {
    if (!this.isAdmin()) return [];
    const { transcripts } = await schedulesApi.listTranscripts(stationId);
    this.transcriptCatalog = Array.isArray(transcripts) ? transcripts : [];

    const uniqueDates = [...new Set(this.transcriptCatalog.map((t) => t.date || "unknown"))];
    this.view.renderTranscriptDates(
      uniqueDates.map((d) => ({
        value: d,
        label: d === "unknown" ? "Unknown date" : formatShortDate(d, this.lang),
      })),
    );
    this.filterTranscriptSources();
    return this.transcriptCatalog;
  }

  filterTranscriptSources({ dateFilter = "", vaaniOnly = false } = {}) {
    const entries = [];
    this.transcriptCatalog.forEach((item, index) => {
      if (dateFilter && (item.date || "unknown") !== dateFilter) return;
      const isVaani = item.name.endsWith("_vaani_medium_kannada");
      if (vaaniOnly && !isVaani) return;
      const dateLabel = item.date ? formatShortDate(item.date, this.lang) : "Unknown date";
      const sourceLabel = isVaani ? `Vaani Medium · ${item.name}` : item.name;
      entries.push({ index, label: `${dateLabel} • ${sourceLabel}` });
    });

    const notice = entries.length ? "" : "No schedule transcripts available for the selected filters.";
    this.view.renderTranscriptSources(entries, notice);
    if (!entries.length) {
      this._transcriptAbort?.abort();
      return;
    }
    this.selectTranscriptSource(entries[0].index);
  }

  selectTranscriptSource(catalogIndex, preferredVersion = "") {
    const entry = this.transcriptCatalog[Number(catalogIndex)];
    if (!entry) return;
    const available = Object.keys(TRANSCRIPT_VARIANTS).filter((key) => entry.variants?.[key]);
    this.view.renderTranscriptVersions(available, preferredVersion);
    const version = this.view.transcriptVersionEl?.value || available[0];
    if (version) {
      this.loadSelectedTranscript(entry, version);
    }
  }

  loadSelectedTranscript(entry, selectedVersion) {
    this._transcriptAbort?.abort();
    const controller = new AbortController();
    this._transcriptAbort = controller;

    const variantKeys =
      selectedVersion === "all"
        ? Object.keys(TRANSCRIPT_VARIANTS).filter((key) => entry.variants?.[key])
        : [selectedVersion].filter((key) => entry.variants?.[key]);

    const sections = this.view.createTranscriptSections(variantKeys);
    for (const key of variantKeys) {
      const section = sections.get(key);
      if (!section) continue;
      schedulesApi
        .getTranscript(entry.station_id, entry.variants[key], { signal: controller.signal })
        .then((data) => {
          if (controller.signal.aborted) return;
          this.view.renderTranscriptSectionLoaded(section, data.text);
        })
        .catch((err) => {
          if (controller.signal.aborted) return;
          this.view.renderTranscriptSectionError(
            section,
            err?.status === 404
              ? "Transcript unavailable for this source."
              : "Could not load the transcript.",
          );
        });
    }
  }

  _getDaysMap(data) {
    if (data?.days && typeof data.days === "object") return data.days;
    if (data?.schedule && typeof data.schedule === "object") return data.schedule;
    return {};
  }

  _extractSlots(dayEntry) {
    if (Array.isArray(dayEntry)) return dayEntry;
    if (dayEntry && Array.isArray(dayEntry.slots)) return dayEntry.slots;
    return [];
  }

  getSlotsForDate(stationId, dateStr) {
    const days = this._getDaysMap(this.stationCache.get(stationId));
    return this._extractSlots(days[dateStr]);
  }

  /**
   * Find the chronologically adjacent (+1 next, -1 previous) recorded slot for catch-up auto-play
   * and keyboard next/prev slot navigation.
   */
  async getAdjacentRecordedSlot(stationId, dateStr, timeStr, delta = 1) {
    if (!stationId || !dateStr || !timeStr) return null;
    const data = await this.ensureStationLoaded(stationId).catch(() => null);
    if (!data) return null;

    const days = this._getDaysMap(data);
    // Recorded dates sorted chronologically ascending (oldest -> newest).
    const recordedDates = this._getRecordedDates(data).slice().reverse();
    const dateIdx = recordedDates.indexOf(dateStr);
    if (dateIdx < 0) return null;

    const getRecordedSlotsForDay = (iso) =>
      this._extractSlots(days[iso])
        .filter((s) => s?.time && getArchiveFilesForSlot(s).length > 0)
        .sort((a, b) => (parseClockToMinutes(a.time) ?? 0) - (parseClockToMinutes(b.time) ?? 0));

    const currentSlots = getRecordedSlotsForDay(dateStr);
    const slotIdx = currentSlots.findIndex((s) => s.time === timeStr);
    const step = delta >= 0 ? 1 : -1;

    if (slotIdx >= 0) {
      const nextSlotIdx = slotIdx + step;
      if (nextSlotIdx >= 0 && nextSlotIdx < currentSlots.length) {
        return this.getSlotMeta(stationId, dateStr, currentSlots[nextSlotIdx].time);
      }
    } else {
      const curMins = parseClockToMinutes(timeStr);
      if (curMins !== null) {
        const candidate =
          step > 0
            ? currentSlots.find((s) => (parseClockToMinutes(s.time) ?? -1) > curMins)
            : [...currentSlots].reverse().find((s) => (parseClockToMinutes(s.time) ?? Infinity) < curMins);
        if (candidate) {
          return this.getSlotMeta(stationId, dateStr, candidate.time);
        }
      }
    }

    const nextDateIdx = dateIdx + step;
    if (nextDateIdx >= 0 && nextDateIdx < recordedDates.length) {
      const targetDate = recordedDates[nextDateIdx];
      const nextDaySlots = getRecordedSlotsForDay(targetDate);
      if (nextDaySlots.length) {
        const chosen = step > 0 ? nextDaySlots[0] : nextDaySlots[nextDaySlots.length - 1];
        return this.getSlotMeta(stationId, targetDate, chosen.time);
      }
    }
    return null;
  }

  getNextRecordedSlot(stationId, dateStr, timeStr) {
    return this.getAdjacentRecordedSlot(stationId, dateStr, timeStr, 1);
  }

  getPreviousRecordedSlot(stationId, dateStr, timeStr) {
    return this.getAdjacentRecordedSlot(stationId, dateStr, timeStr, -1);
  }

  getStationLabel(stationId, lang = this.lang) {
    const station = this.stations.find((s) => s.id === stationId);
    if (station) return pickStrictStationLabel(station, lang);
    return normalizeUiLang(lang) === "en" ? stationId || "" : "";
  }

  /**
   * Build structured slot metadata strictly from session/record state (never scraped from DOM).
   */
  getSlotMeta(stationId, dateStr, timeStr) {
    const slot = this.getSlotsForDate(stationId, dateStr).find((s) => s.time === timeStr) || null;
    const prog = slot?.program;
    const rawText = extractProgramText(slot, this.lang);
    const { heading } = this.splitter.split(rawText, this.lang, {
      stationId,
      dateStr,
      slotTime: timeStr,
    });
    return {
      stationId,
      stationName: this.getStationLabel(stationId),
      date: dateStr,
      time: timeStr,
      programKn: typeof prog === "object" ? prog?.kn || "" : typeof prog === "string" ? prog : "",
      programEn: typeof prog === "object" ? prog?.en || "" : "",
      programRom: typeof prog === "object" ? prog?.rom || "" : "",
      heading: heading || rawText || "",
      tags: this.getTagsForProgram(stationId, dateStr, timeStr),
      tracks: getArchiveFilesForSlot(slot),
    };
  }

  /**
   * Wire city picker dialog, date/time/search/layout controls, swipe navigation,
   * schedule row actions, and transcripts dialog controls.
   */
  bindEvents(
    dom,
    { onStationSelect, onRowAction, onPlaySlot, onInlinePlayerAction, onNavigateToSchedule, isScheduleViewActive } = {},
  ) {
    const cityDialogCtrl = bindAnimatedDialog(dom.cityDialog, {
      openTriggerEl: dom.cityPickerBtn,
      closeTriggerEl: dom.cityPickerClose,
    });

    const dateDialogCtrl = bindAnimatedDialog(dom.datePickerDialog, {
      closeTriggerEl: dom.datePickerClose,
      onBeforeOpen: () => {
        onNavigateToSchedule?.();
        this.openDatePicker();
      },
    });
    this.openDatePickerDialog = () => dateDialogCtrl.open();

    dom.datePickerBtn?.addEventListener("click", () => {
      if (typeof isScheduleViewActive === "function" && !isScheduleViewActive()) {
        onNavigateToSchedule?.();
        return;
      }
      dateDialogCtrl.open();
    });

    dom.datePickerToday?.addEventListener("click", () => {
      const todayIso = this.getNowIst().date;
      if (!this.availableDates.includes(todayIso)) return;
      dateDialogCtrl.close();
      onNavigateToSchedule?.();
      this.setDateView(todayIso);
    });
    const timeDialogCtrl = bindAnimatedDialog(dom.timePickerDialog, {
      openTriggerEl: dom.timePickerBtn,
      closeTriggerEl: dom.timePickerClose,
      onBeforeOpen: () => {
        onNavigateToSchedule?.();
        this.openTimePicker();
      },
    });
    dom.datePickerPrevMonth?.addEventListener("click", () => this.stepCalendarMonth(-1));
    dom.datePickerNextMonth?.addEventListener("click", () => this.stepCalendarMonth(1));
    dom.datePickerGrid?.addEventListener("click", (event) => {
      const btn = event.target.closest("button[data-date]:not(:disabled)");
      if (!btn) return;
      dateDialogCtrl.close();
      onNavigateToSchedule?.();
      this.setDateView(btn.dataset.date);
    });

    dom.timePickerPresets?.addEventListener("click", (event) => {
      const btn = event.target.closest("button.time-preset-btn");
      if (!btn) return;
      if (btn.dataset.timeReset === "true") {
        timeDialogCtrl.close();
        onNavigateToSchedule?.();
        this.clearTimeFilter();
        return;
      }
      const start = btn.dataset.rangeStart || "";
      const end = btn.dataset.rangeEnd || "";
      const presetKey = btn.dataset.presetKey || "";
      onNavigateToSchedule?.();
      this.setTimeRangeView(start, end, {
        allStations: Boolean(dom.timeRangeAllStations?.checked),
        presetKey,
      })
        .then((ok) => {
          if (ok) timeDialogCtrl.close();
        })
        .catch((err) => console.warn("Failed to apply time preset:", err));
    });

    dom.timePickerGrid?.addEventListener("click", (event) => {
      const btn = event.target.closest("button[data-time]");
      if (!btn) return;
      timeDialogCtrl.close();
      onNavigateToSchedule?.();
      this.setTimeView(btn.dataset.time);
    });

    dom.stationPicker?.addEventListener("click", async (event) => {
      const btn = event.target.closest("button[data-station-id]");
      if (!btn) return;
      cityDialogCtrl.close();
      onNavigateToSchedule?.();
      const stationId = btn.dataset.stationId;
      const stationLabel = this.getStationLabel(stationId);
      try {
        const hookPromise = onStationSelect ? onStationSelect(stationId, stationLabel) : null;
        await this.selectStation(stationId);
        if (hookPromise) await hookPromise;
      } catch (err) {
        console.warn(`Failed to switch station to ${stationId}:`, err);
      }
    });

    const stepDateBy = (delta) => {
      if (this.availableDates.length < 2) return;
      const currentIdx = this.availableDates.indexOf(this.activeDate);
      if (currentIdx < 0) return;
      const nextIdx = currentIdx + delta;
      if (nextIdx < 0 || nextIdx >= this.availableDates.length) return;
      this.setDateView(this.availableDates[nextIdx]);
    };
    bindHorizontalSwipe(dom.scheduleBody, {
      onSwipeLeft: () => stepDateBy(1),
      onSwipeRight: () => stepDateBy(-1),
    });

    dom.dateSelect?.addEventListener("change", (event) => {
      this.setDateView(event.target.value);
    });
    dom.timeRangeApply?.addEventListener("click", () => {
      onNavigateToSchedule?.();
      this.setTimeRangeView(dom.timeRangeStart?.value || "", dom.timeRangeEnd?.value || "", {
        allStations: Boolean(dom.timeRangeAllStations?.checked),
      })
        .then((ok) => {
          if (ok) timeDialogCtrl.close();
        })
        .catch((err) => console.warn("Failed to apply time range:", err));
    });
    dom.searchInput?.addEventListener("input", (event) => {
      if (String(event.target.value || "").trim()) {
        onNavigateToSchedule?.();
      }
      this.setSearchView(event.target.value).catch((err) => console.warn("Failed to filter search:", err));
    });

    dom.scheduleBody?.addEventListener("click", (event) => {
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
      const rowEl = event.target.closest("[data-station-id][data-date][data-time]");
      if (!rowEl) return;
      const { stationId, date, time } = rowEl.dataset;
      const meta = this.getSlotMeta(stationId, date, time);
      const actionEl = event.target.closest("[data-row-action]");
      if (actionEl) {
        event.stopPropagation();
        onRowAction?.({
          action: actionEl.dataset.rowAction,
          tagName: actionEl.dataset.tagName || "",
          meta,
        });
        return;
      }
      if (meta.tracks.length) {
        onPlaySlot?.(meta);
      }
    });

    dom.scheduleBody?.addEventListener("change", (event) => {
      const seekEl = event.target.closest(".inline-player-seek");
      if (!seekEl) return;
      event.stopPropagation();
      onInlinePlayerAction?.({ action: "seek", value: Number(seekEl.value) });
    });

    dom.transcriptsBtn?.addEventListener("click", async () => {
      dom.transcriptsDialog?.showModal();
      try {
        await this.loadTranscriptCatalog(this.activeStationId);
      } catch (err) {
        console.warn("Failed to load transcript catalog:", err);
      }
    });
    dom.transcriptsClose?.addEventListener("click", () => dom.transcriptsDialog?.close());
    const refreshTranscriptFilter = () =>
      this.filterTranscriptSources({
        dateFilter: dom.transcriptDate?.value || "",
        vaaniOnly: dom.transcriptType?.value === "vaani",
      });
    dom.transcriptDate?.addEventListener("change", refreshTranscriptFilter);
    dom.transcriptType?.addEventListener("change", refreshTranscriptFilter);
    dom.transcriptSource?.addEventListener("change", (event) => this.selectTranscriptSource(event.target.value));
    dom.transcriptVersion?.addEventListener("change", () => {
      const entry = this.transcriptCatalog[Number(dom.transcriptSource?.value)];
      if (entry) this.loadSelectedTranscript(entry, dom.transcriptVersion?.value || "");
    });
  }

  destroy() {
    this._syncLiveTimer(false);
    this._transcriptAbort?.abort();
  }

  _getDates(data) {
    return Object.keys(this._getDaysMap(data)).sort().reverse();
  }

  _dayHasRecordings(dayEntry) {
    return this._extractSlots(dayEntry).some((slot) => getArchiveFilesForSlot(slot).length > 0);
  }

  _getRecordedDates(data) {
    const days = this._getDaysMap(data);
    return this._getDates(data).filter((dateStr) => this._dayHasRecordings(days[dateStr]));
  }

  _getDistinctTimes(data, { recordedOnly = !this.isLiveActive() } = {}) {
    const days = this._getDaysMap(data);
    const times = new Set();
    for (const dayEntry of Object.values(days)) {
      for (const slot of this._extractSlots(dayEntry)) {
        if (!slot?.time) continue;
        if (recordedOnly && getArchiveFilesForSlot(slot).length === 0) continue;
        times.add(slot.time);
      }
    }
    return [...times].sort();
  }

  _collectRows(stationIds) {
    const rows = [];
    const lowerQuery = this.searchQuery.toLowerCase();
    const isLive = this.isLiveActive();

    for (const stationId of stationIds) {
      const days = this._getDaysMap(this.stationCache.get(stationId));
      const allDates = Object.keys(days);
      if (!allDates.length) continue;

      const station = this.stations.find((s) => s.id === stationId);
      const stationLabel = station ? pickStrictStationLabel(station, this.lang) : "";

      const dates =
        this.viewMode === "date" && this.activeDate
          ? [this.activeDate]
          : allDates.sort().reverse();

      for (const dateStr of dates) {
        const dateLabel = formatShortDate(dateStr, this.lang);
        const slots = this._extractSlots(days[dateStr]);
        for (const slot of slots) {
          if (this.viewMode === "time" && slot.time !== this.activeTime) continue;
          if (this.viewMode === "time-range" && this.timeRange) {
            const mins = parseClockToMinutes(slot.time);
            if (mins === null || mins < this.timeRange.startMin || mins > this.timeRange.endMin) continue;
          }
          if (this.viewMode === "search" && !slotMatchesQuery(slot, lowerQuery)) continue;

          const hasTracks = getArchiveFilesForSlot(slot).length > 0;
          if (!hasTracks && !isLive) continue;

          const rawText = extractProgramText(slot, this.lang);
          const { heading, subheading } = this.splitter.split(rawText, this.lang, {
            stationId,
            dateStr,
            slotTime: slot.time,
          });
          const slotTime = slot.time || "";
          const rawTags = this.getTagsForProgram(stationId, dateStr, slotTime);
          const displayTags = filterStrictTagDescriptors(rawTags, this.lang, this.tagTranslations);
          const row = {
            stationId,
            stationLabel,
            date: dateStr,
            dateLabel,
            time: slotTime,
            heading,
            subheading,
            slot,
            hasTracks,
            noRecordingLabel: hasTracks
              ? ""
              : translateUi(this.uiStrings, this.lang, "no_recording_present", "No recording present"),
            tags: rawTags,
            displayTags,
            isFavorited: this.isFavorited(stationId, dateStr, slotTime),
            hasReminder: this.hasReminder(stationId, slotTime, dateStr),
            reminderLabel: this.hasReminder(stationId, slotTime, dateStr)
              ? translateUi(this.uiStrings, this.lang, "edit_reminder", "Edit reminder")
              : translateUi(this.uiStrings, this.lang, "set_reminder", "Set reminder"),
            isRegular: this.isRegularEpisode(stationId, dateStr, slotTime),
            shareLabel: translateUi(this.uiStrings, this.lang, "share_link", "Share link"),
            isAdmin: this.isAdmin(),
          };
          row.topic = resolveCarouselTopic(
            {
              heading,
              subheading,
              program: slot.program,
              title: slot.title,
              tags: rawTags,
            },
            this.carouselTopics,
            this.lang,
          );
          rows.push(row);
        }
      }
    }
    return rows;
  }
}
