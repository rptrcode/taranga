/**
 * Thin ES module bootstrap wiring Auth, Settings, Schedules, Player, Favorites, and Tags
 * into templates/base.html without global window state or inline handlers.
 */

import {
  buildDeepLinkUrl,
  parseDeepLinkParams,
  shareOrCopyDeepLink,
  showAppToast,
  syncBrowserDeepLink,
} from "./core/deepLinks.js";
import { formatPlaybackRate } from "./core/inlineCardPlayer.js";
import { bindKeyboardShortcuts } from "./core/keyboardShortcuts.js";
import { pickStrictLocalizedText } from "./core/langFilter.js";
import { preventPinchZoom } from "./core/touchGestures.js";
import { bindAnimatedDrawer, initBrandWaveAnimation, triggerEnterAnimation } from "./core/uiMotion.js";
import { applyUiStrings, translateUi } from "./core/uiStrings.js";
import { AuthController } from "./modules/auth/authController.js";
import { AuthView } from "./modules/auth/authView.js";
import { FavoritesController, makeFavoriteKey } from "./modules/favorites/favoritesController.js";
import { FavoritesView } from "./modules/favorites/favoritesView.js";
import { HistoryController } from "./modules/history/historyController.js";
import { HistoryView } from "./modules/history/historyView.js";
import { OnNowController } from "./modules/on_now/onNowController.js";
import { OnNowView } from "./modules/on_now/onNowView.js";
import { loadHlsConstructor, playerApi } from "./modules/player/playerApi.js";
import { PlayerController } from "./modules/player/playerController.js";
import { parsePlaybackSpeeds, parseSleepDurations } from "./modules/player/playerSync.js";
import { playStationSwitchTone } from "./modules/player/playerTone.js";
import { PlayerView } from "./modules/player/playerView.js";
import { RegularProgramsController } from "./modules/regular_programs/regularProgramsController.js";
import { RegularProgramsView } from "./modules/regular_programs/regularProgramsView.js";
import { RemindersController } from "./modules/reminders/remindersController.js";
import { RemindersView } from "./modules/reminders/remindersView.js";
import { SchedulesController, getArchiveFilesForSlot } from "./modules/schedules/schedulesController.js";
import { SchedulesView } from "./modules/schedules/schedulesView.js";
import { SettingsController } from "./modules/settings/settingsController.js";
import { SettingsView } from "./modules/settings/settingsView.js";
import { SyncJobsController } from "./modules/sync_jobs/syncJobsController.js";
import { SyncJobsView } from "./modules/sync_jobs/syncJobsView.js";
import { TagsController } from "./modules/tags/tagsController.js";
import { TagsView } from "./modules/tags/tagsView.js";
import { TranscriptSearchController } from "./modules/transcript_search/transcriptSearchController.js";
import { TranscriptSearchView } from "./modules/transcript_search/transcriptSearchView.js";

const byId = (id) => document.getElementById(id);

async function bootstrap() {
  let latestPlayback = { playing: false, recordings: [] };
  let activeCanvasMode = "schedule"; // "schedule" | "on-now" | "favorites" | "regulars" | "tags" | "history" | "sync"
  let schedulesController = null;
  let onNowController = null;
  let historyController = null;
  let favoritesController = null;
  let remindersController = null;
  let transcriptSearchController = null;
  let tagsController = null;
  let regularProgramsController = null;
  let syncJobsController = null;
  let playerController = null;
  const rerenderSchedules = () => {
    if (schedulesController?.activeStationId) schedulesController.renderCurrentView();
  };
  const getTagTranslations = () => schedulesController?.tagTranslations || {};
  const getCarouselTopics = () => schedulesController?.carouselTopics || [];
  const getUiStrings = () => schedulesController?.uiStrings || {};
  const getStationLabel = (stationId, lang) =>
    schedulesController ? schedulesController.getStationLabel(stationId, lang) : "";

  const canvasPanels = {
    schedule: byId("schedule-body"),
    "on-now": byId("on-now-panel"),
    favorites: byId("favorites-panel"),
    regulars: byId("regular-programs-panel"),
    tags: byId("tags-panel"),
    history: byId("history-panel"),
    reminders: byId("reminders-panel"),
    "transcript-search": byId("transcript-search-panel"),
    sync: byId("sync-jobs-panel"),
    "admin-settings": byId("admin-settings-panel"),
  };
  const canvasToggleBtns = {
    schedule: byId("date-picker-btn"),
    "on-now": byId("on-now-btn"),
    favorites: byId("favorites-btn"),
    regulars: byId("regular-programs-btn"),
    tags: byId("tags-btn"),
    history: byId("history-btn"),
    reminders: byId("reminders-btn"),
    "transcript-search": byId("transcript-search-btn"),
    sync: byId("sync-jobs-btn"),
    "admin-settings": byId("admin-settings-btn"),
  };

  const quickbarEl = byId("header-quickbar");
  const viewFanGroupEl = byId("view-fan-group");
  const viewFanToggleBtn = byId("view-fan-toggle");
  const viewFanTrayEl = byId("view-fan-tray");
  const viewFanLabelEl = byId("view-fan-label");
  const viewFanBadgeEl = byId("view-fan-badge");
  const FAN_VIEW_MODES = new Set(["favorites", "regulars", "tags"]);
  let lastFanMode = "favorites";

  const setViewFanOpen = (open) => {
    const next = Boolean(open);
    viewFanGroupEl?.classList.toggle("is-open", next);
    quickbarEl?.classList.toggle("is-fan-open", next);
    viewFanToggleBtn?.setAttribute("aria-expanded", String(next));
    viewFanTrayEl?.setAttribute("aria-hidden", String(!next));
  };

  const syncViewFanTrigger = ({ morph = false } = {}) => {
    const isFanActive = FAN_VIEW_MODES.has(activeCanvasMode);
    const mode = isFanActive ? activeCanvasMode : lastFanMode;
    if (viewFanToggleBtn) {
      viewFanToggleBtn.classList.toggle("is-active", isFanActive);
      for (const svg of viewFanToggleBtn.querySelectorAll("[data-fan-icon]")) {
        svg.toggleAttribute("hidden", svg.dataset.fanIcon !== mode);
      }
      for (const dot of viewFanToggleBtn.querySelectorAll("[data-fan-dot]")) {
        dot.classList.toggle("is-active", isFanActive && dot.dataset.fanDot === mode);
      }
      if (morph && isFanActive && mode !== lastFanMode) {
        viewFanToggleBtn.classList.remove("is-morphing");
        void viewFanToggleBtn.offsetWidth;
        viewFanToggleBtn.classList.add("is-morphing");
      }
    }
    if (isFanActive) lastFanMode = mode;

    const labelMap = {
      favorites: translateUi(getUiStrings(), getLang(), "favorites", "Favorites"),
      regulars: translateUi(getUiStrings(), getLang(), "regulars", "Regulars"),
      tags: translateUi(getUiStrings(), getLang(), "tags", "Tags"),
    };
    if (viewFanLabelEl) {
      viewFanLabelEl.textContent = labelMap[mode] || "Favorites";
    }
    if (viewFanBadgeEl) {
      const countSourceId =
        mode === "favorites"
          ? "favorites-count"
          : mode === "regulars"
            ? "regular-programs-count"
            : mode === "tags"
              ? "tags-count"
              : "";
      const countText = countSourceId ? (byId(countSourceId)?.textContent || "").trim() : "";
      viewFanBadgeEl.textContent = countText;
      viewFanBadgeEl.hidden = !countText;
    }
  };

  viewFanToggleBtn?.addEventListener("click", (event) => {
    event.stopPropagation();
    setViewFanOpen(!viewFanGroupEl?.classList.contains("is-open"));
  });

  document.addEventListener("pointerdown", (event) => {
    if (!viewFanGroupEl?.classList.contains("is-open")) return;
    if (event.target instanceof Node && viewFanGroupEl.contains(event.target)) return;
    setViewFanOpen(false);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && viewFanGroupEl?.classList.contains("is-open")) {
      setViewFanOpen(false);
    }
  });

  const setCanvasMode = (nextMode) => {
    if (activeCanvasMode === "sync" && nextMode !== "sync") {
      syncJobsController?.close();
    }
    if (activeCanvasMode === "on-now" && nextMode !== "on-now") {
      onNowController?.close();
    }
    const prevMode = activeCanvasMode;
    activeCanvasMode = nextMode;
    for (const [mode, panelEl] of Object.entries(canvasPanels)) {
      if (panelEl) panelEl.hidden = mode !== nextMode;
    }
    if (prevMode !== nextMode && canvasPanels[nextMode]) {
      triggerEnterAnimation(canvasPanels[nextMode]);
    }
    for (const [mode, btnEl] of Object.entries(canvasToggleBtns)) {
      if (!btnEl) continue;
      const active = mode === nextMode;
      btnEl.classList.toggle("is-active", active);
      btnEl.setAttribute("aria-pressed", String(active));
    }
    setViewFanOpen(false);
    syncViewFanTrigger({ morph: prevMode !== nextMode });
    if (nextMode === "schedule" && schedulesController?.activeStationId) {
      schedulesController.renderCurrentView({ scrollToLive: Boolean(playerController?.isLiveActive()) });
    }
  };

  const toggleCanvasMode = (mode) => {
    if (activeCanvasMode === mode) {
      setCanvasMode("schedule");
      return false;
    }
    setCanvasMode(mode);
    return true;
  };

  const authController = new AuthController(
    new AuthView({
      authButton: byId("auth-btn"),
      presenceEl: byId("presence-counts"),
      dialogEl: byId("auth-dialog"),
      loginForm: byId("auth-login-form"),
      passwordInput: byId("admin-password-input"),
      errorEl: byId("auth-error"),
      nowPlayingEl: byId("now-playing-body"),
      usernameBtn: byId("username-btn"),
      usernameDialog: byId("username-dialog"),
      usernameForm: byId("username-form"),
      usernameInput: byId("username-input"),
      usernameErrorEl: byId("username-error"),
      usernameCancelBtn: byId("username-cancel-btn"),
    }),
    { getPlaybackState: () => latestPlayback },
  );

  const settingsController = new SettingsController(
    new SettingsView({
      rootEl: document.documentElement,
      themeBtn: byId("theme-toggle"),
      colorBtn: byId("color-toggle"),
      carouselThemeBtn: byId("carousel-theme-toggle"),
      carouselHeightBtn: byId("carousel-height-toggle"),
      zoomLabelEl: byId("zoom-label"),
      langToggleBtn: byId("lang-toggle"),
      adminFormEl: byId("admin-settings-form"),
      adminStatusEl: byId("admin-settings-status"),
      adminDefaultStationEl: byId("admin-setting-default-station"),
    }),
    {
      isAdmin: () => authController.authenticated,
      getUiStrings,
      onLanguageChange: (lang) => {
        applyUiStrings(document, getUiStrings(), lang);
        schedulesController?.setLanguage(lang);
        onNowController?.refreshView();
        historyController?.refreshView();
        favoritesController?.refreshView();
        tagsController?.refreshView();
        regularProgramsController?.refreshView();
        playerController?.refreshMediaSession();
        syncViewFanTrigger();
      },
    },
  );
  const getLang = () => settingsController.currentLang;

  playerController = new PlayerController(
    new PlayerView({
      headerPlaybackBtn: byId("header-playback-toggle"),
      liveBtn: byId("header-live"),
      livePanelEl: byId("live-player"),
      liveStatusEl: byId("live-status"),
      liveActionBtn: byId("live-player-action"),
    }),
    {
      archiveAudioEl: byId("archive-audio"),
      liveAudioEl: byId("live-audio"),
      getStationLabel,
      getLang,
      loadHlsConstructor,
      getSeekStepSeconds: () => Number(settingsController.effectiveSettings.player_seek_step_seconds) || 30,
      getSleepDurations: () => parseSleepDurations(settingsController.effectiveSettings.sleep_timer_presets_minutes),
      getPlaybackSpeeds: () => parsePlaybackSpeeds(settingsController.effectiveSettings.playback_speed_presets),
      getHistoryMaxItems: () => Number(settingsController.effectiveSettings.recently_played_max_items) || 20,
      playSwitchTone: () => {
        const s = settingsController.effectiveSettings;
        return playStationSwitchTone({
          tune: s.live_switch_tone_tune ?? "akashvani",
          style: s.live_switch_tone_style ?? "pa",
          duration: Number(s.live_switch_tone_duration ?? 1.3),
          volume: Number(s.live_switch_tone_volume ?? 0.28),
        });
      },
      onQueueEnded: async (slotContext) => {
        if (!schedulesController || !slotContext?.station_id || !slotContext?.schedule_date || !slotContext?.slot_time) {
          return false;
        }
        const nextMeta = await schedulesController.getNextRecordedSlot(
          slotContext.station_id,
          slotContext.schedule_date,
          slotContext.slot_time,
        );
        if (!nextMeta?.tracks?.length) return false;
        if (activeCanvasMode === "schedule" && nextMeta.stationId === schedulesController.activeStationId) {
          if (nextMeta.date !== schedulesController.activeDate) {
            schedulesController.setDateView(nextMeta.date, { notifyLocation: false });
          }
        }
        playerController.loadQueue(nextMeta.tracks, {
          heading: nextMeta.heading,
          slotContext: { station_id: nextMeta.stationId, schedule_date: nextMeta.date, slot_time: nextMeta.time },
          autoplay: true,
        });
        syncBrowserDeepLink({ stationId: nextMeta.stationId, date: nextMeta.date, time: nextMeta.time });
        if (activeCanvasMode === "schedule") {
          schedulesView.scrollToSlotCard(nextMeta.stationId, nextMeta.date, nextMeta.time);
        }
        showAppToast(`⏭ ${nextMeta.time} · ${nextMeta.heading}`);
        return true;
      },
      onPlaybackStateChange: (snapshot) => {
        latestPlayback = snapshot;
        schedulesController?.syncPlaybackState(snapshot);
        favoritesController?.syncPlaybackState(snapshot);
        historyController?.syncPlaybackState(snapshot);
        regularProgramsController?.syncPlaybackState(snapshot);
        tagsController?.syncPlaybackState(snapshot);
        onNowController?.refreshView();
        authController.sendHeartbeat().catch((err) => console.warn("Presence heartbeat failed:", err));
      },
      onPlaybackProgress: (snapshot) => {
        schedulesController?.syncPlaybackProgress(snapshot);
        favoritesController?.syncPlaybackProgress(snapshot);
        historyController?.syncPlaybackProgress(snapshot);
        regularProgramsController?.syncPlaybackProgress(snapshot);
        tagsController?.syncPlaybackProgress(snapshot);
      },
      onLiveStateChange: (snapshot) => {
        if (snapshot?.active && activeCanvasMode !== "on-now") setCanvasMode("schedule");
        onNowController?.refreshView();
        schedulesController?.syncForLiveState(snapshot).catch((err) => {
          console.warn("Live schedule sync failed:", err);
        });
      },
    },
  );

  const handleInlinePlayerAction = ({ action, value, trackIndex }) => {
    if (action === "toggle") {
      playerController.togglePlayPause().catch((err) => console.warn("Failed to toggle inline playback:", err));
    } else if (action === "rew") {
      playerController.seekBy(-playerController.getSeekStepSeconds());
    } else if (action === "fwd") {
      playerController.seekBy(playerController.getSeekStepSeconds());
    } else if (action === "prev") {
      playerController.previousTrack();
    } else if (action === "next") {
      playerController.nextTrack();
    } else if (action === "sleep") {
      const mins = playerController.cycleSleepTimer();
      showAppToast(mins > 0 ? `Sleep timer: ${mins}m` : "Sleep timer off");
    } else if (action === "speed") {
      const rate = playerController.cyclePlaybackRate();
      const speedLabel = translateUi(getUiStrings(), getLang(), "playback_speed", "Speed");
      showAppToast(`${speedLabel}: ${formatPlaybackRate(rate)}`);
    } else if (action === "autoplay") {
      const enabled = playerController.toggleAutoPlayNext();
      showAppToast(
        translateUi(
          getUiStrings(),
          getLang(),
          enabled ? "autoplay_on" : "autoplay_off",
          enabled ? "Catch-up auto-play ON" : "Catch-up auto-play OFF",
        ),
      );
    } else if (action === "download") {
      const snap = playerController.getPlaybackSnapshot();
      const track = snap.queue?.[snap.trackIndex];
      if (track?.relPath) {
        const encodedPath = track.relPath
          .split("/")
          .filter(Boolean)
          .map((seg) => encodeURIComponent(seg))
          .join("/");
        const qs = new URLSearchParams();
        if (snap.slotContext?.station_id) qs.set("station", snap.slotContext.station_id);
        if (snap.slotContext?.schedule_date) qs.set("date", snap.slotContext.schedule_date);
        if (snap.slotContext?.slot_time) qs.set("time", snap.slotContext.slot_time);
        if (playerController.programHeading) qs.set("title", playerController.programHeading);
        qs.set("lang", getLang());
        const a = document.createElement("a");
        a.href = `/archive/download/${encodedPath}?${qs.toString()}`;
        a.download = "";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      }
    } else if (action === "remind") {
      const snap = playerController.getPlaybackSnapshot();
      const stationId =
        snap?.slotContext?.station_id || snap?.liveStationId || schedulesController?.activeStationId || "";
      remindersController.openCustomDialog({ stationId, repeatType: "once" });
    } else if (action === "select-track" && trackIndex !== undefined) {
      playerController.selectTrack(trackIndex);
    } else if (action === "seek") {
      playerController.seekTo(value);
    }
  };

  const schedulesView = new SchedulesView({
    stationsEl: byId("station-picker"),
    cityTriggerBtnEl: byId("city-picker-btn"),
    cityTriggerIconEl: byId("city-picker-icon"),
    cityTriggerLabelEl: byId("city-picker-label"),
    datePickerBtnEl: byId("date-picker-btn"),
    datePickerLabelEl: byId("date-picker-label"),
    datePickerDayNumEl: byId("date-picker-day-num"),
    datePickerTodayBtn: byId("date-picker-today"),
    datePickerMonthLabelEl: byId("date-picker-month-label"),
    datePickerWeekdaysEl: byId("date-picker-weekdays"),
    datePickerGridEl: byId("date-picker-grid"),
    datePickerStatusEl: byId("date-picker-status"),
    datePickerPrevBtn: byId("date-picker-prev-month"),
    datePickerNextBtn: byId("date-picker-next-month"),
    timePickerBtnEl: byId("time-picker-btn"),
    timePickerLabelEl: byId("time-picker-label"),
    timePickerPresetsEl: byId("time-picker-presets"),
    timePickerGridEl: byId("time-picker-grid"),
    timePickerStatusEl: byId("time-picker-status"),
    timeRangeStartEl: byId("time-range-start"),
    timeRangeEndEl: byId("time-range-end"),
    timeRangeAllStationsEl: byId("time-range-all-stations"),
    scheduleBodyEl: byId("schedule-body"),
    transcriptDialogEl: byId("transcripts-dialog"),
    transcriptDateEl: byId("transcript-date"),
    transcriptTypeEl: byId("transcript-type"),
    transcriptSourceEl: byId("transcript-source"),
    transcriptVersionEl: byId("transcript-version"),
    transcriptStatusEl: byId("transcript-status"),
    transcriptTextEl: byId("transcript-text"),
  });

  const favoritesView = new FavoritesView({
    buttonEl: byId("favorites-btn"),
    countEl: byId("favorites-count"),
    listEl: byId("favorites-list"),
    statusEl: byId("favorites-status"),
  });
  favoritesController = new FavoritesController(favoritesView, {
    onChange: () => {
      rerenderSchedules();
      tagsController?.refreshView();
      regularProgramsController?.refreshView();
      syncViewFanTrigger();
    },
    getLang,
    getStationLabel,
    getCarouselTopics,
    getPlaybackSnapshot: () => playerController.getPlaybackSnapshot(),
  });

  onNowController = new OnNowController(
    new OnNowView({
      gridEl: byId("on-now-grid"),
      statusEl: byId("on-now-status"),
      clockEl: byId("on-now-clock"),
    }),
    {
      getLang,
      getUiStrings,
      getActiveLiveStationId: () => (playerController.isLiveActive() ? playerController.liveStationId : null),
    },
  );

  historyController = new HistoryController(
    new HistoryView({
      countEl: byId("history-count"),
      listEl: byId("history-list"),
      statusEl: byId("history-status"),
      clearBtn: byId("history-clear-btn"),
    }),
    {
      getLang,
      getStations: () => schedulesController?.stations || [],
      getStationLabel,
      getUiStrings,
      getPlaybackSnapshot: () => playerController.getPlaybackSnapshot(),
    },
  );

  const tagsView = new TagsView({
    countEl: byId("tags-count"),
    dialogCountEl: byId("tags-dialog-count"),
    pillsEl: byId("tags-pills"),
    programsEl: byId("tags-programs"),
    rulesEl: byId("tags-rules-list"),
    exclusionsEl: byId("tags-exclusions-list"),
    statusEl: byId("tags-status"),
    datalistEl: byId("existing-tags-list"),
    rowTagDialog: byId("row-tag-dialog"),
    rowTagContext: byId("row-tag-context"),
    rowTagInput: byId("row-tag-input"),
    rowTagError: byId("row-tag-error"),
  });
  tagsController = new TagsController(tagsView, {
    isAdmin: () => authController.authenticated,
    onChange: rerenderSchedules,
    getLang,
    getTagTranslations,
    getCarouselTopics,
    getStationLabel,
    getUiStrings,
    getPlaybackSnapshot: () => playerController.getPlaybackSnapshot(),
    getArchiveTracks: (prog) => getArchiveFilesForSlot(prog),
    isFavorited: (stationId, date, time) => favoritesController.has(makeFavoriteKey(stationId, date, time)),
  });

  regularProgramsController = new RegularProgramsController(
    new RegularProgramsView({
      countEl: byId("regular-programs-count"),
      dialogCountEl: byId("regular-programs-dialog-count"),
      statusEl: byId("regular-programs-status"),
      groupsEl: byId("regular-programs-groups"),
    }),
    {
      getActiveStationId: () => schedulesController?.activeStationId || "",
      getLang,
      getTagTranslations,
      getCarouselTopics,
      getStationLabel,
      getUiStrings,
      getSlotMeta: (stationId, dateStr, timeStr) =>
        schedulesController ? schedulesController.getSlotMeta(stationId, dateStr, timeStr) : null,
      getPlaybackSnapshot: () => playerController.getPlaybackSnapshot(),
      isFavorited: (stationId, date, time) => favoritesController.has(makeFavoriteKey(stationId, date, time)),
      onChange: () => {
        tagsController.refreshTags().catch((err) => console.warn("Tag sync after regular update failed:", err));
        rerenderSchedules();
      },
    },
  );

  remindersController = new RemindersController(
    new RemindersView({
      countEl: byId("reminders-count"),
      panelEl: byId("reminders-panel"),
      listEl: byId("reminders-list"),
      feedUrlInput: byId("reminders-feed-url"),
      webcalLinkEl: byId("reminders-webcal-link"),
      copyFeedBtn: byId("reminders-copy-feed-btn"),
      downloadAllIcsLink: byId("reminders-download-all-ics"),
      addCustomBtn: byId("reminders-add-custom-btn"),
      dialogEl: byId("reminder-dialog"),
      dialogTitleEl: byId("reminder-dialog-title"),
      formEl: byId("reminder-form"),
      idInput: byId("reminder-id-input"),
      stationSelect: byId("reminder-station-select"),
      stationNameInput: byId("reminder-station-name-input"),
      quickDatesEl: byId("reminder-quick-dates"),
      programKnInput: byId("reminder-program-kn-input"),
      programEnInput: byId("reminder-program-en-input"),
      programRomInput: byId("reminder-program-rom-input"),
      summaryEl: byId("reminder-dialog-summary"),
      titleInput: byId("reminder-title-input"),
      dateInput: byId("reminder-date-input"),
      timeInput: byId("reminder-time-input"),
      durationInput: byId("reminder-duration-input"),
      repeatSelect: byId("reminder-repeat-select"),
      weekdaysRowEl: byId("reminder-weekdays-row"),
      weekdaysGroupEl: byId("reminder-weekdays-group"),
      untilRowEl: byId("reminder-until-row"),
      untilInput: byId("reminder-until-input"),
      leadSelect: byId("reminder-lead-select"),
      notesInput: byId("reminder-notes-input"),
      errorEl: byId("reminder-error"),
      submitBtn: byId("reminder-submit-btn"),
      deleteBtn: byId("reminder-delete-btn"),
      exportRowEl: byId("reminder-export-row"),
      exportIcsLinkEl: byId("reminder-export-ics-link"),
      exportGoogleLinkEl: byId("reminder-export-google-link"),
    }),
    {
      getLang,
      getStations: () => schedulesController?.stations || [],
      getStationLabel,
      getActiveStation: () => ({
        id: schedulesController?.activeStationId || "mysuru",
        name: getStationLabel(schedulesController?.activeStationId || "mysuru", getLang()),
      }),
      onChange: rerenderSchedules,
    },
  );

  transcriptSearchController = new TranscriptSearchController(
    new TranscriptSearchView({
      panelEl: byId("transcript-search-panel"),
      formEl: byId("transcript-search-form"),
      queryInput: byId("transcript-search-input"),
      stationSelect: byId("transcript-search-station"),
      langSelect: byId("transcript-search-lang"),
      recordedOnlyCheckbox: byId("transcript-search-recorded"),
      statusEl: byId("transcript-search-status"),
      resultsEl: byId("transcript-search-results"),
    }),
    {
      getLang,
      getStations: () => schedulesController?.stations || [],
      onJumpToSlot: async (hit) => {
        if (!hit?.station_id) return;
        setCanvasMode("schedule");
        const meta = await schedulesController.applyDeepLink({
          station: hit.station_id,
          date: hit.date || "",
          time: hit.time || "",
        });
        if (meta) {
          schedulesView.scrollToSlotCard(meta.stationId, meta.date, meta.time, { highlight: true });
          syncBrowserDeepLink({ stationId: meta.stationId, date: meta.date, time: meta.time });
        }
      },
      onPlaySlot: async (hit) => {
        if (!hit?.station_id) return;
        setCanvasMode("schedule");
        const meta = await schedulesController.applyDeepLink({
          station: hit.station_id,
          date: hit.date || "",
          time: hit.time || "",
        });
        const tracks =
          meta?.tracks?.length
            ? meta.tracks
            : (hit.archive_files || []).map((relPath) => ({
                relPath,
                label: relPath.split("/").pop() || relPath,
              }));
        if (tracks.length) {
          const heading =
            meta?.heading ||
            (getLang() === "kn" ? hit.program_kn || hit.program_en : hit.program_en || hit.program_kn) ||
            hit.time ||
            "";
          playerController.loadQueue(tracks, {
            heading,
            slotContext: {
              station_id: hit.station_id,
              schedule_date: hit.date || "",
              slot_time: hit.time || "",
            },
            autoplay: true,
          });
          if (meta) {
            schedulesView.scrollToSlotCard(meta.stationId, meta.date, meta.time, { highlight: true });
          }
          syncBrowserDeepLink({ stationId: hit.station_id, date: hit.date || "", time: hit.time || "" });
        } else {
          showAppToast("No recording available for this broadcast slot.");
        }
      },
    },
  );

  schedulesController = new SchedulesController(schedulesView, {
    isAdmin: () => authController.authenticated,
    isLiveActive: () => playerController.isLiveActive(),
    getDefaultStationId: () => settingsController.effectiveSettings.default_station || "",
    getPlaybackSnapshot: () => playerController.getPlaybackSnapshot(),
    getTagsForProgram: (stationId, date, time) => tagsController.getTagsForProgram(stationId, date, time),
    isFavorited: (stationId, date, time) => favoritesController.has(makeFavoriteKey(stationId, date, time)),
    hasReminder: (stationId, time, date) => remindersController.hasReminderForSlot(stationId, time, date),
    isRegularEpisode: (stationId, date, time) =>
      regularProgramsController.isRegularEpisode(stationId, date, time),
    onLocationChange: ({ stationId, date, time }) => {
      syncBrowserDeepLink({ stationId, date, time });
    },
    splitterHooks: {
      getRegularProgram: (stationId, date, time) =>
        regularProgramsController.getRegularProgram(stationId, date, time),
    },
  });

  const syncAdminControls = () => {
    const isAdmin = authController.authenticated;
    for (const el of document.querySelectorAll(".admin-only")) {
      if (el.classList.contains("canvas-panel")) {
        if (!isAdmin) el.hidden = true;
      } else {
        el.hidden = !isAdmin;
      }
    }
    if (!isAdmin && (activeCanvasMode === "sync" || activeCanvasMode === "admin-settings")) {
      setCanvasMode("schedule");
    }
    rerenderSchedules();
  };

  // --- Delegated Feature Bindings ---
  preventPinchZoom(document);
  bindAnimatedDrawer(byId("mobile-toolbar-toggle"), byId("app-toolbar"), {
    closeOnScroll: true,
    closeOnOutsideClick: true,
  });
  initBrandWaveAnimation(byId("brand-stage"), {
    intervalMs: 120_000,
    initialDelayMs: 1_200,
    durationMs: 6_800,
  });

  // PWA offline indicator & install prompt pill
  const offlineBanner = byId("offline-banner");
  const syncOnlineStatus = () => {
    if (offlineBanner) offlineBanner.hidden = navigator.onLine !== false;
  };
  window.addEventListener("online", syncOnlineStatus);
  window.addEventListener("offline", syncOnlineStatus);
  syncOnlineStatus();

  let deferredInstallPrompt = null;
  const pwaInstallBtn = byId("pwa-install-btn");
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredInstallPrompt = event;
    if (pwaInstallBtn) pwaInstallBtn.hidden = false;
  });
  pwaInstallBtn?.addEventListener("click", async () => {
    if (!deferredInstallPrompt) return;
    deferredInstallPrompt.prompt();
    try {
      await deferredInstallPrompt.userChoice;
    } catch (err) {
      console.warn("PWA install prompt choice failed:", err);
    }
    deferredInstallPrompt = null;
    pwaInstallBtn.hidden = true;
  });

  authController.bindEvents(
    {
      authBtn: byId("auth-btn"),
      authDialog: byId("auth-dialog"),
      loginForm: byId("auth-login-form"),
      passwordInput: byId("admin-password-input"),
      errorEl: byId("auth-error"),
      cancelBtn: byId("auth-cancel-btn"),
      nowPlayingBtn: byId("now-playing-btn"),
      nowPlayingDialog: byId("now-playing-dialog"),
      nowPlayingCloseBtn: byId("now-playing-close"),
      usernameBtn: byId("username-btn"),
      usernameDialog: byId("username-dialog"),
      usernameForm: byId("username-form"),
      usernameInput: byId("username-input"),
      usernameCancelBtn: byId("username-cancel-btn"),
    },
    {
      onAuthChange: async () => {
        syncAdminControls();
        await settingsController.init();
        regularProgramsController.refresh().catch((err) => console.warn("Regular programs refresh failed:", err));
      },
    },
  );

  settingsController.bindEvents({
    themeToggleBtn: byId("theme-toggle"),
    colorToggleBtn: byId("color-toggle"),
    carouselThemeBtn: byId("carousel-theme-toggle"),
    carouselHeightBtn: byId("carousel-height-toggle"),
    zoomOutBtn: byId("zoom-out"),
    zoomInBtn: byId("zoom-in"),
    langToggleBtn: byId("lang-toggle"),
  });

  syncJobsController = new SyncJobsController(
    new SyncJobsView({
      panelEl: byId("sync-jobs-panel"),
      statusEl: byId("sync-jobs-status"),
      bodyEl: byId("sync-jobs-body"),
      navBtn: byId("sync-jobs-btn"),
    }),
    {
      onExtractCompleted: async () => {
        if (schedulesController?.activeStationId) {
          await schedulesController.loadStation(schedulesController.activeStationId, { force: true });
        }
      },
    },
  );

  byId("sync-jobs-btn")?.addEventListener("click", () => {
    const opened = toggleCanvasMode("sync");
    if (opened) syncJobsController.open();
  });

  byId("admin-settings-btn")?.addEventListener("click", () => {
    if (!authController.authenticated) return;
    const opened = toggleCanvasMode("admin-settings");
    if (opened) {
      settingsController.view.renderAdminStatus("");
      settingsController.view.renderAdminForm(
        settingsController.serverSettings,
        schedulesController?.stations || [],
      );
    }
  });

  byId("admin-settings-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!authController.authenticated) return;
    const updates = settingsController.view.readAdminForm();
    settingsController.view.renderAdminStatus("Saving shared settings…");
    try {
      await settingsController.saveSharedSettings(updates);
      settingsController.view.renderAdminForm(
        settingsController.serverSettings,
        schedulesController?.stations || [],
      );
      settingsController.view.renderAdminStatus("Saved shared settings.");
      showAppToast("Shared settings saved");
      rerenderSchedules();
    } catch (err) {
      settingsController.view.renderAdminStatus(err?.message || "Failed to save settings.");
    }
  });

  byId("admin-settings-reset-btn")?.addEventListener("click", async () => {
    if (!authController.authenticated) return;
    settingsController.view.renderAdminStatus("Resetting to defaults…");
    try {
      await settingsController.resetSharedSettings();
      settingsController.view.renderAdminForm(
        settingsController.serverSettings,
        schedulesController?.stations || [],
      );
      settingsController.view.renderAdminStatus("Reset to config/ui_settings.yaml defaults.");
      showAppToast("Settings reset to defaults");
      rerenderSchedules();
    } catch (err) {
      settingsController.view.renderAdminStatus(err?.message || "Failed to reset settings.");
    }
  });

  onNowController.bindEvents(
    {
      openBtn: byId("on-now-btn"),
      refreshBtn: byId("on-now-refresh-btn"),
      gridEl: byId("on-now-grid"),
    },
    {
      onTogglePanel: () => toggleCanvasMode("on-now"),
      onStartLive: async (stationId) => {
        const label = getStationLabel(stationId) || stationId;
        await schedulesController.selectStation(stationId);
        await playerController.startLive(stationId, label);
      },
      onStopLive: () => {
        playerController.stopLive();
      },
      onOpenSchedule: async (stationId) => {
        setCanvasMode("schedule");
        await schedulesController.selectStation(stationId);
      },
    },
  );

  historyController.bindEvents(
    {
      openBtn: byId("history-btn"),
      clearBtn: byId("history-clear-btn"),
      listEl: byId("history-list"),
    },
    {
      onTogglePanel: () => toggleCanvasMode("history"),
      onInlinePlayerAction: handleInlinePlayerAction,
      onResumeItem: (entry) => {
        const tracks = Array.isArray(entry.tracks) ? entry.tracks : [];
        if (!tracks.length) return;
        playerController.loadQueue(tracks, {
          startIndex: Number(entry.trackIndex) || 0,
          seekSeconds: Math.max(0, Number(entry.currentTime) || 0),
          heading: entry.heading || "",
          slotContext: {
            station_id: entry.station_id,
            schedule_date: entry.schedule_date,
            slot_time: entry.slot_time,
          },
          autoplay: true,
        });
        syncBrowserDeepLink({
          stationId: entry.station_id,
          date: entry.schedule_date,
          time: entry.slot_time,
        });
      },
    },
  );

  favoritesController.bindEvents(
    {
      openBtn: byId("favorites-btn"),
      importBtn: byId("favorites-import-btn"),
      listEl: byId("favorites-list"),
    },
    {
      onTogglePanel: () => {
        const opened = toggleCanvasMode("favorites");
        if (opened) {
          favoritesController.refreshView();
          favoritesController
            .resolvePendingBookmarks()
            .catch((err) => console.warn("Pending favorites resolution failed:", err));
        }
        return opened;
      },
      onInlinePlayerAction: handleInlinePlayerAction,
      onPlayFavorite: async (fav) => {
        let tracks = getArchiveFilesForSlot(fav);
        let seekSeconds = Number(fav.seek_seconds || 0);
        if (!tracks.length) {
          await favoritesController.resolvePendingBookmarks().catch(() => {});
          const refreshed = favoritesController.getByKey(fav.key) || fav;
          tracks = getArchiveFilesForSlot(refreshed);
          seekSeconds = Number(refreshed.seek_seconds || 0);
        }
        if (!tracks.length) {
          showAppToast(
            translateUi(
              getUiStrings(),
              getLang(),
              "pending_recording_toast",
              "Recording not synced yet — check back after sync.",
            ),
          );
          return;
        }
        playerController.loadQueue(tracks, {
          seekSeconds: seekSeconds > 0 ? seekSeconds : undefined,
          heading: pickStrictLocalizedText(
            { kn: fav.program_kn, en: fav.program_en, rom: fav.program_rom },
            getLang(),
          ),
          slotContext: { station_id: fav.station_id, schedule_date: fav.schedule_date, slot_time: fav.slot_time },
          autoplay: true,
        });
      },
    },
  );

  regularProgramsController.bindEvents(
    {
      openBtn: byId("regular-programs-btn"),
      groupsEl: byId("regular-programs-groups"),
    },
    {
      onTogglePanel: () => toggleCanvasMode("regulars"),
      onInlinePlayerAction: handleInlinePlayerAction,
      onToggleFavorite: async ({ stationId, date, time }) => {
        if (!stationId || !date || !time) return;
        if (schedulesController) {
          try {
            await schedulesController.ensureStationLoaded(stationId);
          } catch (err) {
            console.warn("Failed to load station schedule for regular favorite:", err);
          }
        }
        const meta = schedulesController?.getSlotMeta(stationId, date, time);
        favoritesController.toggle({
          station_id: stationId,
          station_name: getStationLabel(stationId, getLang()) || stationId,
          schedule_date: date,
          slot_time: time,
          program_kn: meta?.program_kn || meta?.heading || "",
          program_en: meta?.program_en || "",
          program_rom: meta?.program_rom || "",
          archive_files: (meta?.tracks || []).map((t) => t.relPath),
        });
      },
      onPlayEpisode: async ({ stationId, date, time }) => {
        if (!schedulesController) return;
        try {
          if (stationId) await schedulesController.ensureStationLoaded(stationId);
        } catch (err) {
          console.warn("Failed to load station schedule for regular episode:", err);
        }
        const meta = schedulesController.getSlotMeta(stationId, date, time);
        if (!meta?.tracks?.length) {
          regularProgramsController.showStatus("No recorded audio available for this airing.");
          return;
        }
        regularProgramsController.showStatus("");
        playerController.loadQueue(meta.tracks, {
          heading: meta.heading,
          slotContext: { station_id: meta.stationId, schedule_date: meta.date, slot_time: meta.time },
          autoplay: true,
        });
      },
    },
  );

  tagsController.bindEvents(
    {
      openBtn: byId("tags-btn"),
      pillsEl: byId("tags-pills"),
      programsEl: byId("tags-programs"),
      ruleForm: byId("tag-rule-form"),
      ruleTagInput: byId("tag-rule-tag"),
      ruleKeywordsInput: byId("tag-rule-keywords"),
      ruleStationInput: byId("tag-rule-station"),
      ruleTimeInput: byId("tag-rule-time"),
      rulePreviewBtn: byId("tag-rule-preview-btn"),
      rulesListEl: byId("tags-rules-list"),
      exclusionsListEl: byId("tags-exclusions-list"),
      exclusionsCleanupBtn: byId("tags-exclusions-cleanup"),
      rowTagForm: byId("row-tag-form"),
      rowTagInput: byId("row-tag-input"),
      rowTagCancelBtn: byId("row-tag-cancel"),
    },
    {
      onTogglePanel: () => toggleCanvasMode("tags"),
      onOpenPanel: () => setCanvasMode("tags"),
      isPanelOpen: () => activeCanvasMode === "tags",
      onInlinePlayerAction: handleInlinePlayerAction,
      onToggleFavorite: (prog) => {
        if (!prog?.station_id || !prog?.schedule_date || !prog?.slot_time) return;
        const tracks = getArchiveFilesForSlot(prog);
        favoritesController.toggle({
          station_id: prog.station_id,
          station_name: prog.station_name || getStationLabel(prog.station_id, getLang()) || prog.station_id,
          schedule_date: prog.schedule_date,
          slot_time: prog.slot_time,
          program_kn: prog.program_kn || "",
          program_en: prog.program_en || "",
          program_rom: prog.program_rom || "",
          archive_files: tracks.map((t) => t.relPath),
        });
      },
      onPlayProgram: async (prog) => {
        let tracks = getArchiveFilesForSlot(prog);
        if (!tracks.length && schedulesController && prog.station_id) {
          try {
            await schedulesController.ensureStationLoaded(prog.station_id);
          } catch (err) {
            console.warn("Failed to load station schedule for tagged program:", err);
          }
          const meta = schedulesController.getSlotMeta(prog.station_id, prog.schedule_date, prog.slot_time);
          if (meta?.tracks?.length) tracks = meta.tracks;
        }
        if (!tracks.length) {
          tagsController.showStatus("No recorded audio available for this broadcast.");
          return;
        }
        tagsController.showStatus("");
        playerController.loadQueue(tracks, {
          heading: pickStrictLocalizedText(
            { kn: prog.program_kn, en: prog.program_en, rom: prog.program_rom },
            getLang(),
          ),
          slotContext: {
            station_id: prog.station_id,
            schedule_date: prog.schedule_date,
            slot_time: prog.slot_time,
          },
          autoplay: true,
        });
      },
    },
  );

  schedulesController.bindEvents(
    {
      cityPickerBtn: byId("city-picker-btn"),
      cityPickerClose: byId("city-picker-close"),
      cityDialog: byId("city-picker-dialog"),
      stationPicker: byId("station-picker"),
      datePickerBtn: byId("date-picker-btn"),
      datePickerToday: byId("date-picker-today"),
      datePickerClose: byId("date-picker-close"),
      datePickerDialog: byId("date-picker-dialog"),
      datePickerPrevMonth: byId("date-picker-prev-month"),
      datePickerNextMonth: byId("date-picker-next-month"),
      datePickerGrid: byId("date-picker-grid"),
      timePickerBtn: byId("time-picker-btn"),
      timePickerClose: byId("time-picker-close"),
      timePickerDialog: byId("time-picker-dialog"),
      timePickerPresets: byId("time-picker-presets"),
      timePickerGrid: byId("time-picker-grid"),
      timeRangeStart: byId("time-range-start"),
      timeRangeEnd: byId("time-range-end"),
      timeRangeAllStations: byId("time-range-all-stations"),
      timeRangeApply: byId("time-range-apply"),
      searchInput: byId("search-input"),
      scheduleBody: byId("schedule-body"),
      transcriptsBtn: byId("transcripts-btn"),
      transcriptsDialog: byId("transcripts-dialog"),
      transcriptsClose: byId("transcripts-close"),
      transcriptDate: byId("transcript-date"),
      transcriptType: byId("transcript-type"),
      transcriptSource: byId("transcript-source"),
      transcriptVersion: byId("transcript-version"),
    },
    {
      onNavigateToSchedule: () => setCanvasMode("schedule"),
      isScheduleViewActive: () => activeCanvasMode === "schedule",
      onStationSelect: (stationId, stationLabel) => {
        regularProgramsController.refresh(stationId).catch((err) => console.warn("Regular programs station refresh failed:", err));
        return playerController.handleStationChange(stationId, stationLabel);
      },
      onPlaySlot: (meta) => {
        playerController.loadQueue(meta.tracks, {
          heading: meta.heading,
          slotContext: { station_id: meta.stationId, schedule_date: meta.date, slot_time: meta.time },
          autoplay: true,
        });
        syncBrowserDeepLink({ stationId: meta.stationId, date: meta.date, time: meta.time });
      },
      onInlinePlayerAction: handleInlinePlayerAction,
      onRowAction: ({ action, tagName, meta }) => {
        if (action === "reminder") {
          remindersController.openForSlot(meta);
        } else if (action === "share") {
          const url = buildDeepLinkUrl({
            stationId: meta.stationId,
            date: meta.date,
            time: meta.time,
          });
          shareOrCopyDeepLink({
            url,
            title: meta.heading || meta.stationName || "Taranga",
            text: [meta.stationName, meta.date, meta.time, meta.heading].filter(Boolean).join(" · "),
          }).then((result) => {
            if (result === "copied") {
              showAppToast(translateUi(getUiStrings(), getLang(), "link_copied", "Link copied"));
            }
          });
        } else if (action === "favorite") {
          favoritesController.toggle({
            station_id: meta.stationId,
            station_name: meta.stationName,
            schedule_date: meta.date,
            slot_time: meta.time,
            program_kn: meta.programKn || meta.heading,
            program_en: meta.programEn,
            program_rom: meta.programRom,
            archive_files: meta.tracks.map((t) => ({ rel_path: t.relPath, filename: t.label })),
          });
        } else if (action === "add-tag") {
          tagsController.openRowTagModal(meta);
        } else if (action === "remove-tag") {
          tagsController
            .removeTagFromProgram({
              station_id: meta.stationId,
              schedule_date: meta.date,
              slot_time: meta.time,
              tag: tagName,
            })
            .catch((err) => console.warn("Failed to remove tag:", err));
        } else if (action === "filter-tag") {
          tagsController.openTagFilter(tagName).catch((err) => console.warn("Failed to filter tag:", err));
        }
      },
    },
  );

  playerController.bindEvents(
    {
      headerPlaybackBtn: byId("header-playback-toggle"),
      headerLiveBtn: byId("header-live"),
      liveActionBtn: byId("live-player-action"),
    },
    {
      getActiveStation: () =>
        schedulesController.activeStationId
          ? {
              id: schedulesController.activeStationId,
              label: schedulesController.getStationLabel(schedulesController.activeStationId),
            }
          : null,
      onResumePlayback: (res) => {
        if (res.mode === "live") {
          setCanvasMode("schedule");
          return;
        }
        if (res.mode === "archive") {
          if (activeCanvasMode === "favorites" && favoritesView.scrollToPlayingCard()) {
            return;
          }
          if (activeCanvasMode === "tags" && tagsView.scrollToPlayingCard()) {
            return;
          }
          setCanvasMode("schedule");
          const ctx = res.slotContext;
          if (ctx?.station_id && ctx?.schedule_date) {
            schedulesController.navigateToSlot(ctx.station_id, ctx.schedule_date).catch((err) => {
              console.warn("Failed to scroll to playing slot:", err);
            });
          } else {
            schedulesView.scrollToPlayingCard();
          }
        }
      },
    },
  );

  // --- Desktop Keyboard Shortcuts ---
  const stepAdjacentSlot = async (delta) => {
    const snap = playerController.getPlaybackSnapshot();
    if (snap.mode === "archive") {
      if (delta < 0 && snap.trackIndex > 0) {
        playerController.previousTrack();
        return;
      }
      if (delta > 0 && snap.trackIndex < snap.queueLength - 1) {
        playerController.nextTrack();
        return;
      }
      const ctx = snap.slotContext;
      if (ctx?.station_id && ctx?.schedule_date && ctx?.slot_time) {
        const adj = await schedulesController.getAdjacentRecordedSlot(
          ctx.station_id,
          ctx.schedule_date,
          ctx.slot_time,
          delta,
        );
        if (adj?.tracks?.length) {
          if (activeCanvasMode === "schedule" && adj.stationId === schedulesController.activeStationId) {
            if (adj.date !== schedulesController.activeDate) {
              schedulesController.setDateView(adj.date, { notifyLocation: false });
            }
          }
          playerController.loadQueue(adj.tracks, {
            heading: adj.heading,
            slotContext: { station_id: adj.stationId, schedule_date: adj.date, slot_time: adj.time },
            autoplay: true,
          });
          syncBrowserDeepLink({ stationId: adj.stationId, date: adj.date, time: adj.time });
          if (activeCanvasMode === "schedule") {
            schedulesView.scrollToSlotCard(adj.stationId, adj.date, adj.time);
          }
        }
      }
    }
  };

  bindKeyboardShortcuts({
    shortcutsDialog: byId("shortcuts-dialog"),
    shortcutsBtn: byId("shortcuts-btn"),
    shortcutsCloseBtn: byId("shortcuts-close"),
    onPlayPause: () => {
      playerController.toggleAnyPlayback().catch((err) => console.warn("Shortcut play/pause failed:", err));
    },
    onSeekBack: () => playerController.seekBy(-playerController.getSeekStepSeconds()),
    onSeekForward: () => playerController.seekBy(playerController.getSeekStepSeconds()),
    onPrev: () => {
      stepAdjacentSlot(-1).catch((err) => console.warn("Shortcut previous slot failed:", err));
    },
    onNext: () => {
      stepAdjacentSlot(1).catch((err) => console.warn("Shortcut next slot failed:", err));
    },
    onSpeedDown: () => {
      const rate = playerController.stepPlaybackRate(-1);
      const speedLabel = translateUi(getUiStrings(), getLang(), "playback_speed", "Speed");
      showAppToast(`${speedLabel}: ${formatPlaybackRate(rate)}`);
    },
    onSpeedUp: () => {
      const rate = playerController.stepPlaybackRate(1);
      const speedLabel = translateUi(getUiStrings(), getLang(), "playback_speed", "Speed");
      showAppToast(`${speedLabel}: ${formatPlaybackRate(rate)}`);
    },
    onSpeedReset: () => {
      const rate = playerController.setPlaybackRate(1);
      const speedLabel = translateUi(getUiStrings(), getLang(), "playback_speed", "Speed");
      showAppToast(`${speedLabel}: ${formatPlaybackRate(rate)}`);
    },
    onToggleAutoPlay: () => {
      const enabled = playerController.toggleAutoPlayNext();
      showAppToast(
        translateUi(
          getUiStrings(),
          getLang(),
          enabled ? "autoplay_on" : "autoplay_off",
          enabled ? "Catch-up auto-play ON" : "Catch-up auto-play OFF",
        ),
      );
    },
    onCycleSleep: () => {
      const mins = playerController.cycleSleepTimer();
      showAppToast(mins > 0 ? `Sleep timer: ${mins}m` : "Sleep timer off");
    },
    onFocusSearch: () => {
      setCanvasMode("schedule");
      const input = byId("search-input");
      if (input) {
        input.focus();
        input.select();
      }
    },
    onOpenCityPicker: () => byId("city-picker-btn")?.click(),
    onOpenDatePicker: () => schedulesController.openDatePickerDialog?.(),
    onOpenTimePicker: () => byId("time-picker-btn")?.click(),
    onToggleLive: () => byId("header-live")?.click(),
    onSwitchMode: (mode) => {
      if (mode === "schedule") setCanvasMode("schedule");
      else if (mode === "on-now") byId("on-now-btn")?.click();
      else if (mode === "favorites") byId("favorites-btn")?.click();
      else if (mode === "regulars") byId("regular-programs-btn")?.click();
      else if (mode === "tags") byId("tags-btn")?.click();
      else if (mode === "history") byId("history-btn")?.click();
    },
  });

  remindersController.bindEvents({ dialogCloseBtn: byId("reminder-dialog-close") });
  byId("reminders-btn")?.addEventListener("click", () => {
    const opened = toggleCanvasMode("reminders");
    if (opened) {
      remindersController.refresh().catch((err) => console.warn("Failed to refresh reminders:", err));
    }
  });

  transcriptSearchController.bindEvents();
  byId("transcript-search-btn")?.addEventListener("click", () => {
    const opened = toggleCanvasMode("transcript-search");
    if (opened) {
      transcriptSearchController.refreshStationOptions();
      transcriptSearchController.view.focusInput();
    }
  });

  byId("live-remind-btn")?.addEventListener("click", () => {
    const snap = playerController.getPlaybackSnapshot();
    const stationId = snap?.liveStationId || schedulesController?.activeStationId || "";
    remindersController.openCustomDialog({ stationId, repeatType: "once" });
  });

  byId("live-bookmark-btn")?.addEventListener("click", () => {
    const snap = playerController.getPlaybackSnapshot();
    const stationId = snap?.liveStationId || schedulesController?.activeStationId || "";
    if (!stationId) return;
    const nowIst = schedulesController.getNowIst();
    const hh = String(Math.floor(nowIst.minutes / 60)).padStart(2, "0");
    const mm = String(nowIst.minutes % 60).padStart(2, "0");
    const timeStr = `${hh}:${mm}`;
    const stationName = getStationLabel(stationId, getLang());

    // Try to pick up a matching live schedule title if today's schedule exists.
    let programKn = "";
    let programEn = "";
    let programRom = "";
    const todaySlots = schedulesController.getSlotsForDate(stationId, nowIst.date) || [];
    let bestMins = -1;
    let bestSlot = null;
    for (const slot of todaySlots) {
      const m = String(slot?.time || "").match(/^(\d{1,2}):(\d{2})$/);
      if (!m) continue;
      const sMins = Number(m[1]) * 60 + Number(m[2]);
      if (sMins <= nowIst.minutes && sMins >= bestMins && nowIst.minutes - sMins < 60) {
        bestMins = sMins;
        bestSlot = slot;
      }
    }
    if (bestSlot) {
      const prog = bestSlot.program;
      if (prog && typeof prog === "object") {
        programKn = prog.kn || "";
        programEn = prog.en || "";
        programRom = prog.rom || "";
      } else if (typeof prog === "string") {
        programKn = prog;
      }
    }

    const { created } = favoritesController.saveLiveBookmark({
      station_id: stationId,
      station_name: stationName,
      schedule_date: nowIst.date,
      slot_time: timeStr,
      program_kn: programKn,
      program_en: programEn,
      program_rom: programRom,
    });
    showAppToast(
      created
        ? translateUi(
            getUiStrings(),
            getLang(),
            "live_bookmark_saved",
            `Saved live moment (${timeStr}) — will link to recording after sync`,
          )
        : translateUi(getUiStrings(), getLang(), "live_bookmark_exists", "Already saved in Favorites"),
    );
  });

  // --- Initial Load ---
  const initialDeepLink = parseDeepLinkParams();
  const hasDeepLink = Boolean(initialDeepLink.station || initialDeepLink.date || initialDeepLink.time);
  await Promise.allSettled([authController.init(), settingsController.init()]);
  schedulesController.lang = settingsController.currentLang;
  syncAdminControls();
  favoritesController.init();
  historyController.init();
  remindersController.init();
  tagsController.init().catch((err) => console.warn("Initial tags load failed:", err));
  const effSettings = settingsController.effectiveSettings;
  playerController.init({
    defaultMode: effSettings.default_player_mode || "bottom",
    defaultPlaybackRate: Number(effSettings.default_playback_speed) || 1,
    defaultAutoPlayNext: String(effSettings.catchup_autoplay_default ?? "true").toLowerCase() !== "false",
  });
  const deepLinkMeta = await schedulesController
    .init({ deepLink: hasDeepLink ? initialDeepLink : null })
    .catch((err) => {
      console.warn("Initial schedules load failed:", err);
      schedulesView.renderStatus("No station schedule data found yet (web/data/stations.json).");
      return null;
    });
  let deepLinkPlayPromise = null;
  if (deepLinkMeta?.tracks?.length) {
    deepLinkPlayPromise = playerController.loadQueue(deepLinkMeta.tracks, {
      heading: deepLinkMeta.heading,
      slotContext: {
        station_id: deepLinkMeta.stationId,
        schedule_date: deepLinkMeta.date,
        slot_time: deepLinkMeta.time,
      },
      autoplay: true,
    });
  }
  applyUiStrings(document, getUiStrings(), settingsController.currentLang);
  settingsController.refreshView();
  favoritesController.refreshView();
  historyController.refreshView();
  remindersController.render();
  transcriptSearchController.refreshView();
  tagsController.refreshView();
  syncViewFanTrigger();
  playerApi.setLiveStreams(schedulesController.stations);
  if (schedulesController.activeStationId) {
    playerController.updateLiveAvailability(schedulesController.activeStationId);
    regularProgramsController
      .refresh(schedulesController.activeStationId)
      .then(() => syncViewFanTrigger())
      .catch((err) => console.warn("Initial regular programs load failed:", err));
  }
  if (deepLinkMeta?.stationId && deepLinkMeta?.date && deepLinkMeta?.time) {
    schedulesView.scrollToSlotCard(deepLinkMeta.stationId, deepLinkMeta.date, deepLinkMeta.time, {
      highlight: true,
    });
  }
  if (deepLinkPlayPromise) {
    const targetSlot = {
      station_id: deepLinkMeta.stationId,
      schedule_date: deepLinkMeta.date,
      slot_time: deepLinkMeta.time,
    };
    deepLinkPlayPromise.then((res) => {
      if (!res?.blocked) return;
      const label = deepLinkMeta.heading || deepLinkMeta.time || "";
      showAppToast(label ? `▶ Tap anywhere to play ${label}` : "▶ Tap anywhere to start playback", {
        durationMs: 4500,
      });
      const resumeOnGesture = () => {
        document.removeEventListener("pointerdown", resumeOnGesture, true);
        document.removeEventListener("keydown", resumeOnGesture, true);
        const cur = playerController.slotContext;
        const stillSameSlot =
          cur &&
          cur.station_id === targetSlot.station_id &&
          cur.schedule_date === targetSlot.schedule_date &&
          cur.slot_time === targetSlot.slot_time;
        if (stillSameSlot && !playerController.isAnyPlaying()) {
          playerController.play();
        }
      };
      document.addEventListener("pointerdown", resumeOnGesture, { capture: true, once: true });
      document.addEventListener("keydown", resumeOnGesture, { capture: true, once: true });
    });
  }
}

bootstrap().catch((err) => {
  console.error("Taranga bootstrap failed:", err);
  const body = document.getElementById("schedule-body");
  if (body) {
    const msg = document.createElement("div");
    msg.className = "status";
    msg.textContent = `Unable to initialize Taranga (${err?.message || "unknown error"}). Please refresh.`;
    body.replaceChildren(msg);
  }
});
