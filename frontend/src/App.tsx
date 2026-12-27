import React, { useEffect, useRef, useState } from "react";
import { formatShortMonth, getCurrentIstHHMM, getTodayIstIso } from "./core/dateFormat";
import { parseDeepLinkParams, syncBrowserDeepLink } from "./core/deepLinks";
import { pickStrictStationLabel } from "./core/langFilter";
import { useToastStore } from "./core/toastStore";
import { translateUi } from "./core/uiHelpers";
import type { CanvasMode } from "./core/types";
import { AuthDialog, NowPlayingDialog, ShortcutsDialog, UsernameDialog } from "./modules/auth/AuthModals";
import { useAuthStore } from "./modules/auth/authStore";
import { FavoritesPanel } from "./modules/favorites/FavoritesPanel";
import { useFavoritesStore } from "./modules/favorites/favoritesStore";
import { HistoryPanel } from "./modules/history/HistoryPanel";
import { OnNowPanel } from "./modules/on_now/OnNowPanel";
import { parseCsvNumbers, setOnArchiveQueueEnded, usePlayerStore } from "./modules/player/playerStore";
import { RegularProgramsPanel } from "./modules/regular_programs/RegularProgramsPanel";
import { useRegularProgramsStore } from "./modules/regular_programs/regularProgramsStore";
import { ReminderDialog, RemindersPanel } from "./modules/reminders/RemindersPanel";
import { useRemindersStore } from "./modules/reminders/remindersStore";
import {
  CityPickerDialog,
  DatePickerDialog,
  TimePickerDialog,
  TranscriptsDialog,
} from "./modules/schedules/ScheduleModals";
import { SchedulesPanel } from "./modules/schedules/SchedulesPanel";
import { extractArchiveFiles, useSchedulesStore } from "./modules/schedules/schedulesStore";
import { AdminSettingsPanel } from "./modules/settings/AdminSettingsPanel";
import { FONT_SIZE_LABELS, useSettingsStore } from "./modules/settings/settingsStore";
import { SyncJobsPanel } from "./modules/sync_jobs/SyncJobsPanel";
import { RowTagDialog, TagsPanel } from "./modules/tags/TagsPanel";
import { useTagsStore } from "./modules/tags/tagsStore";
import { TranscriptSearchPanel } from "./modules/transcript_search/TranscriptSearchPanel";

export const App: React.FC = () => {
  const [canvasMode, setCanvasMode] = useState<CanvasMode>("schedule");
  const [mobileToolbarOpen, setMobileToolbarOpen] = useState(false);
  const [fanOpen, setFanOpen] = useState(false);
  const [cityPickerOpen, setCityPickerOpen] = useState(false);
  const [datePickerOpen, setDatePickerOpen] = useState(false);
  const [timePickerOpen, setTimePickerOpen] = useState(false);
  const [transcriptsOpen, setTranscriptsOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [tagSlotTarget, setTagSlotTarget] = useState<{
    stationId: string;
    date: string;
    time: string;
    title: string;
  } | null>(null);
  const [isOffline, setIsOffline] = useState(typeof navigator !== "undefined" ? !navigator.onLine : false);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const isAdmin = useAuthStore((s) => s.authenticated);
  const listenerName = useAuthStore((s) => s.listenerName);
  const presenceCounts = useAuthStore((s) => s.presenceCounts);
  const initSession = useAuthStore((s) => s.initSession);
  const logout = useAuthStore((s) => s.logout);
  const sendPresence = useAuthStore((s) => s.sendPresence);
  const setAuthDialogOpen = useAuthStore((s) => s.setAuthDialogOpen);
  const setUsernameDialogOpen = useAuthStore((s) => s.setUsernameDialogOpen);
  const setNowPlayingDialogOpen = useAuthStore((s) => s.setNowPlayingDialogOpen);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const loadSettings = useSettingsStore((s) => s.loadSettings);
  const toggleLanguage = useSettingsStore((s) => s.toggleLanguage);
  const cycleTheme = useSettingsStore((s) => s.cycleTheme);
  const cycleFontColor = useSettingsStore((s) => s.cycleFontColor);
  const cycleCarouselTheme = useSettingsStore((s) => s.cycleCarouselTheme);
  const cycleCarouselHeight = useSettingsStore((s) => s.cycleCarouselHeight);
  const stepZoom = useSettingsStore((s) => s.stepZoom);

  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const activeDate = useSchedulesStore((s) => s.activeDate);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const searchQuery = useSchedulesStore((s) => s.searchQuery);
  const timeFilter = useSchedulesStore((s) => s.timeFilter);
  const initStationsAndCatalog = useSchedulesStore((s) => s.initStationsAndCatalog);
  const selectStation = useSchedulesStore((s) => s.selectStation);
  const setLiveMode = useSchedulesStore((s) => s.setLiveMode);
  const setSearchQuery = useSchedulesStore((s) => s.setSearchQuery);
  const runCrossStationSearch = useSchedulesStore((s) => s.runCrossStationSearch);
  const getStationById = useSchedulesStore((s) => s.getStationById);
  const getStationLabel = useSchedulesStore((s) => s.getStationLabel);

  const playerMode = usePlayerStore((s) => s.mode);
  const isPlaying = usePlayerStore((s) => s.isPlaying);
  const isBuffering = usePlayerStore((s) => s.isBuffering);
  const liveStatusText = usePlayerStore((s) => s.liveStatusText);
  const historyCount = usePlayerStore((s) => s.history.length);
  const playLive = usePlayerStore((s) => s.playLive);
  const playArchive = usePlayerStore((s) => s.playArchive);
  const togglePlayPause = usePlayerStore((s) => s.togglePlayPause);
  const stopAll = usePlayerStore((s) => s.stopAll);
  const seekBy = usePlayerStore((s) => s.seekBy);
  const prevTrack = usePlayerStore((s) => s.prevTrack);
  const nextTrack = usePlayerStore((s) => s.nextTrack);
  const stepPlaybackRate = usePlayerStore((s) => s.stepPlaybackRate);
  const setPlaybackRate = usePlayerStore((s) => s.setPlaybackRate);
  const toggleCatchupAutoplay = usePlayerStore((s) => s.toggleCatchupAutoplay);
  const cycleSleepTimer = usePlayerStore((s) => s.cycleSleepTimer);

  const favoritesCount = useFavoritesStore((s) => s.items.length);
  const toggleFavorite = useFavoritesStore((s) => s.toggleFavorite);
  const regularsCount = useRegularProgramsStore((s) => s.groups.length);
  const tagsCount = useTagsStore((s) => s.tags.length);
  const remindersCount = useRemindersStore((s) => s.items.length);
  const loadReminders = useRemindersStore((s) => s.load);
  const openReminderModal = useRemindersStore((s) => s.openModal);

  const toastMessage = useToastStore((s) => s.message);
  const toastVisible = useToastStore((s) => s.visible);
  const showToast = useToastStore((s) => s.showToast);

  // Initial bootstrap: session, settings, deep-linked station/date, reminders
  useEffect(() => {
    const deep = parseDeepLinkParams();
    void (async () => {
      await initSession();
      const loaded = await loadSettings();
      await initStationsAndCatalog(String(loaded.default_station || ""), {
        station: deep.station,
        date: deep.date,
      });
      void loadReminders();
    })();
  }, [initSession, loadSettings, initStationsAndCatalog, loadReminders]);

  // Sync browser deep link when station/date changes
  useEffect(() => {
    if (activeStationId) {
      syncBrowserDeepLink({ stationId: activeStationId, date: activeDate });
    }
  }, [activeStationId, activeDate]);

  // Presence heartbeat every 45s and on playback state transitions
  useEffect(() => {
    const send = () => void sendPresence(usePlayerStore.getState().getPresencePayload());
    send();
    const id = setInterval(send, 45_000);
    return () => clearInterval(id);
  }, [sendPresence, playerMode, isPlaying, activeStationId]);

  // Continuous catch-up auto-play across slots
  useEffect(() => {
    setOnArchiveQueueEnded(() => {
      const pState = usePlayerStore.getState();
      const sState = useSchedulesStore.getState();
      const slots = sState.getCurrentSlots();
      const curIdx = slots.findIndex((sl) => String(sl.time || "") === pState.time);
      if (curIdx >= 0) {
        for (let i = curIdx + 1; i < slots.length; i += 1) {
          const recs = extractArchiveFiles(slots[i]);
          if (recs.length > 0) {
            void playArchive(
              {
                stationId: sState.activeStationId,
                stationLabel: sState.getStationLabel(sState.activeStationId, useSettingsStore.getState().lang),
                date: sState.activeDate,
                time: String(slots[i].time || ""),
                titleKn: String(slots[i].program_kn || ""),
                titleEn: String(slots[i].program_en || ""),
                recordings: recs,
              },
              useSettingsStore.getState().settings,
            );
            return;
          }
        }
      }
    });
    return () => setOnArchiveQueueEnded(null);
  }, [playArchive]);

  // Online/offline banner listeners
  useEffect(() => {
    const onOnline = () => setIsOffline(false);
    const onOffline = () => setIsOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  // Desktop keyboard shortcuts
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      const seekStep = Math.max(5, Number(settings.player_seek_step_seconds) || 15);
      const speedPresets = parseCsvNumbers(settings.playback_speed_presets, [0.8, 0.9, 1, 1.15, 1.25, 1.5]);
      const sleepPresets = parseCsvNumbers(settings.sleep_timer_presets_minutes, [30, 60, 90]);

      switch (e.key) {
        case " ":
        case "k":
        case "K":
          e.preventDefault();
          void togglePlayPause();
          break;
        case "ArrowLeft":
        case "j":
        case "J":
          seekBy(-seekStep);
          break;
        case "ArrowRight":
        case "l":
        case "L":
          seekBy(seekStep);
          break;
        case ",":
          void prevTrack();
          break;
        case ".":
          void nextTrack();
          break;
        case "[":
          stepPlaybackRate(-1, speedPresets);
          break;
        case "]":
          stepPlaybackRate(1, speedPresets);
          break;
        case "0":
          setPlaybackRate(1);
          break;
        case "a":
        case "A":
          toggleCatchupAutoplay();
          break;
        case "s":
        case "S":
          cycleSleepTimer(sleepPresets);
          break;
        case "/":
          e.preventDefault();
          searchInputRef.current?.focus();
          break;
        case "c":
        case "C":
          setCityPickerOpen((v) => !v);
          break;
        case "d":
        case "D":
          setDatePickerOpen((v) => !v);
          break;
        case "t":
        case "T":
          setTimePickerOpen((v) => !v);
          break;
        case "r":
        case "R": {
          const st = getStationById(activeStationId);
          if (st?.live_stream_url) {
            if (playerMode === "live") {
              stopAll();
              setLiveMode(false);
            } else {
              setLiveMode(true);
              void playLive(st, pickStrictStationLabel(st, lang), settings);
            }
          }
          break;
        }
        case "n":
        case "N":
          setCanvasMode("on-now");
          break;
        case "h":
        case "H":
          setCanvasMode("history");
          break;
        case "1":
          setCanvasMode("schedule");
          break;
        case "2":
          setCanvasMode("favorites");
          break;
        case "3":
          setCanvasMode("regulars");
          break;
        case "4":
          setCanvasMode("tags");
          break;
        case "?":
          setShortcutsOpen((v) => !v);
          break;
        default:
          break;
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [
    settings,
    activeStationId,
    playerMode,
    lang,
    togglePlayPause,
    seekBy,
    prevTrack,
    nextTrack,
    stepPlaybackRate,
    setPlaybackRate,
    toggleCatchupAutoplay,
    cycleSleepTimer,
    getStationById,
    stopAll,
    setLiveMode,
    playLive,
  ]);

  const activeStation = getStationById(activeStationId);
  const activeStationLabel = activeStation ? pickStrictStationLabel(activeStation, lang) : "";
  const dayNum = activeDate ? activeDate.slice(8, 10).replace(/^0/, "") : "";
  const shortMonth = formatShortMonth(activeDate, lang);
  const activeListeners = presenceCounts.active_listeners ?? presenceCounts.total ?? 0;

  return (
    <>
      <header id="app-header" className="app-header">
        <div className="header-top">
          <div className="header-left">
            <button
              id="city-picker-btn"
              type="button"
              className="btn city-picker-trigger"
              onClick={() => setCityPickerOpen(true)}
            >
              {activeStation?.icon_svg && <img src={activeStation.icon_svg} alt="" className="station-icon" />}
              <span id="city-picker-label" className="city-picker-label">
                {activeStationLabel || "Stations"}
              </span>
              <span className="city-picker-caret" aria-hidden="true">
                ▾
              </span>
            </button>
          </div>

          <h1 className="brand-title">
            <span
              id="brand-stage"
              className="brand-stage"
              role="button"
              tabIndex={0}
              onClick={() => setCanvasMode("schedule")}
            >
              <svg className="brand-svg" viewBox="0 0 120 40" aria-hidden="true">
                <defs>
                  <linearGradient id="brand-gold-wave" x1="0" y1="0" x2="1" y2="0">
                    <stop offset="0%" stopColor="#f59e0b" />
                    <stop offset="50%" stopColor="#fde68a" />
                    <stop offset="100%" stopColor="#f59e0b" />
                  </linearGradient>
                </defs>
                <g className="brand-wave">
                  <path className="brand-wave-secondary" d="M8 21 C 24 36, 40 36, 56 21 S 88 6, 104 21 L 111 25" />
                  <path
                    className="brand-wave-primary"
                    d="M8 19 C 24 4, 40 4, 56 19 S 88 34, 104 19 L 112 14"
                    stroke="url(#brand-gold-wave)"
                  />
                </g>
              </svg>
              <span className="brand-wordmark">{translateUi(uiStrings, "brand_title", lang, "ತರಂಗ")}</span>
            </span>
          </h1>

          <div className="header-right">
            {playerMode !== "idle" && (
              <button
                id="header-playback-toggle"
                type="button"
                className={`btn btn-playback-toggle${isPlaying ? " is-playing" : ""}`}
                aria-pressed={isPlaying}
                onClick={() => void togglePlayPause()}
              >
                <span className="header-btn-label">{isBuffering ? "…" : isPlaying ? "Pause" : "Resume"}</span>
              </button>
            )}
            <button
              id="mobile-toolbar-toggle"
              type="button"
              className="btn mobile-only-btn"
              aria-expanded={mobileToolbarOpen}
              onClick={() => setMobileToolbarOpen((v) => !v)}
            >
              ☰
            </button>
          </div>
        </div>

        <nav id="header-quickbar" className={`header-quickbar${fanOpen ? " is-fan-open" : ""}`} aria-label="Quick tools">
          <button
            id="date-picker-btn"
            type="button"
            className={`btn quickbar-btn quickbar-secondary quickbar-date-pill${canvasMode === "schedule" ? " is-active" : ""}`}
            onClick={() => {
              if (canvasMode !== "schedule") setCanvasMode("schedule");
              else setDatePickerOpen(true);
            }}
          >
            <svg className="quickbar-icon calendar-page-icon" viewBox="0 0 24 24" aria-hidden="true">
              <rect x="3" y="4" width="18" height="18" rx="2.5" ry="2.5" fill="none" stroke="currentColor" strokeWidth="1.8" />
              <path d="M3 9.2h18" fill="none" stroke="currentColor" strokeWidth="1.6" />
              <text className="calendar-day-num" x="12" y="18.3" textAnchor="middle">
                {dayNum}
              </text>
            </svg>
            <span className="quickbar-label quickbar-date-month">{shortMonth}</span>
            <span className="date-picker-caret" aria-hidden="true">
              ▾
            </span>
          </button>

          <div id="view-fan-group" className={`view-fan-group${fanOpen ? " is-open" : ""}`}>
            <button
              id="view-fan-toggle"
              type="button"
              className={`btn quickbar-btn view-fan-toggle${["favorites", "regulars", "tags"].includes(canvasMode) ? " is-active" : ""}`}
              aria-expanded={fanOpen}
              onClick={() => setFanOpen((v) => !v)}
            >
              <span className="quickbar-label">{translateUi(uiStrings, "favorites", lang, "Browse")}</span>
              <span className="view-fan-caret" aria-hidden="true">
                ▸
              </span>
            </button>

            <div id="view-fan-tray" className="view-fan-tray" aria-hidden={!fanOpen}>
              <div className="view-fan-tray-inner">
                <button
                  id="favorites-btn"
                  type="button"
                  className={`btn quickbar-btn${canvasMode === "favorites" ? " is-active" : ""}`}
                  onClick={() => {
                    setCanvasMode("favorites");
                    setFanOpen(false);
                  }}
                >
                  <span className="quickbar-label">{translateUi(uiStrings, "favorites", lang, "Favorites")}</span>
                  <span className="quickbar-badge">{favoritesCount}</span>
                </button>
                <button
                  id="regular-programs-btn"
                  type="button"
                  className={`btn quickbar-btn${canvasMode === "regulars" ? " is-active" : ""}`}
                  onClick={() => {
                    setCanvasMode("regulars");
                    setFanOpen(false);
                  }}
                >
                  <span className="quickbar-label">{translateUi(uiStrings, "regulars", lang, "Regulars")}</span>
                  <span className="quickbar-badge">{regularsCount}</span>
                </button>
                <button
                  id="tags-btn"
                  type="button"
                  className={`btn quickbar-btn${canvasMode === "tags" ? " is-active" : ""}`}
                  onClick={() => {
                    setCanvasMode("tags");
                    setFanOpen(false);
                  }}
                >
                  <span className="quickbar-label">{translateUi(uiStrings, "tags", lang, "Tags")}</span>
                  <span className="quickbar-badge">{tagsCount}</span>
                </button>
              </div>
            </div>
          </div>

          {activeStation?.live_stream_url && (
            <button
              id="header-live"
              type="button"
              className={`btn quickbar-btn quickbar-secondary btn-live${playerMode === "live" ? " is-active" : ""}`}
              aria-pressed={playerMode === "live"}
              onClick={() => {
                if (playerMode === "live") {
                  stopAll();
                  setLiveMode(false);
                } else {
                  setLiveMode(true);
                  void playLive(activeStation, activeStationLabel, settings);
                }
              }}
            >
              <span className="quickbar-label">{translateUi(uiStrings, "live", lang, "Live")}</span>
            </button>
          )}

          <button
            id="on-now-btn"
            type="button"
            className={`btn quickbar-btn quickbar-secondary${canvasMode === "on-now" ? " is-active" : ""}`}
            onClick={() => setCanvasMode(canvasMode === "on-now" ? "schedule" : "on-now")}
          >
            <span className="quickbar-label">{translateUi(uiStrings, "on_now", lang, "On Now")}</span>
          </button>
        </nav>

        <div id="app-toolbar" className={`toolbar${mobileToolbarOpen ? " is-open" : ""}`} role="toolbar">
          <div className="toolbar-group">
            <button id="time-picker-btn" type="button" className="btn time-picker-trigger" onClick={() => setTimePickerOpen(true)}>
              <span>{timeFilter?.label || translateUi(uiStrings, "all_times", lang, "All times")}</span>
            </button>
            <input
              ref={searchInputRef}
              id="search-input"
              type="search"
              className="control search-input"
              placeholder={translateUi(uiStrings, "search_placeholder", lang, "Search programs…")}
              value={searchQuery}
              onChange={(e) => {
                const v = e.target.value;
                setSearchQuery(v);
                if (v.trim().length >= 2) void runCrossStationSearch(v);
              }}
            />
            <button
              id="history-btn"
              type="button"
              className={`btn${canvasMode === "history" ? " is-active" : ""}`}
              onClick={() => setCanvasMode(canvasMode === "history" ? "schedule" : "history")}
            >
              {translateUi(uiStrings, "recent", lang, "Recent")} ({historyCount})
            </button>
            <button
              id="reminders-btn"
              type="button"
              className={`btn${canvasMode === "reminders" ? " is-active" : ""}`}
              onClick={() => setCanvasMode(canvasMode === "reminders" ? "schedule" : "reminders")}
            >
              {translateUi(uiStrings, "reminders", lang, "Reminders")} ({remindersCount})
            </button>
            <button
              id="transcript-search-btn"
              type="button"
              className={`btn${canvasMode === "transcript-search" ? " is-active" : ""}`}
              onClick={() => setCanvasMode(canvasMode === "transcript-search" ? "schedule" : "transcript-search")}
            >
              {translateUi(uiStrings, "transcript_search", lang, "Spoken Search")}
            </button>
            <button type="button" className="btn" onClick={() => void cycleCarouselTheme(isAdmin)}>
              Style: {String(settings.carousel_theme || "aurora")}
            </button>
            <button type="button" className="btn" onClick={() => void cycleCarouselHeight(isAdmin)}>
              Height: {String(settings.carousel_height_preset || "compact")}
            </button>
          </div>

          <div className="toolbar-group">
            <button id="lang-toggle" type="button" className="btn btn-lang" onClick={() => void toggleLanguage(isAdmin)}>
              Language: {lang === "kn" ? "ಕನ್ನಡ" : "English"}
            </button>
            <button type="button" className="btn" onClick={() => void cycleTheme(isAdmin)}>
              Theme
            </button>
            <button type="button" className="btn" onClick={() => void cycleFontColor(isAdmin)}>
              Color
            </button>
            <button type="button" className="btn" onClick={() => void stepZoom(-1, isAdmin)}>
              A−
            </button>
            <span className="zoom-label">{FONT_SIZE_LABELS[String(settings.font_size || "125")] || "125%"}</span>
            <button type="button" className="btn" onClick={() => void stepZoom(1, isAdmin)}>
              A+
            </button>
            <button type="button" className="btn desktop-only-btn" onClick={() => setShortcutsOpen(true)}>
              ?
            </button>
            <button type="button" className="btn" onClick={() => setUsernameDialogOpen(true)}>
              {listenerName || "Set Name"}
            </button>
            <button
              id="auth-btn"
              type="button"
              className="btn"
              onClick={() => (isAdmin ? void logout() : setAuthDialogOpen(true))}
            >
              {isAdmin ? "🔓 Sign Out" : "🔒 Admin"}
            </button>
            {isAdmin && (
              <>
                <button type="button" className="btn" onClick={() => setNowPlayingDialogOpen(true)}>
                  Now Playing
                </button>
                <button type="button" className="btn" onClick={() => setTranscriptsOpen(true)}>
                  Transcripts
                </button>
                <button
                  type="button"
                  className={`btn${canvasMode === "sync" ? " is-active" : ""}`}
                  onClick={() => setCanvasMode(canvasMode === "sync" ? "schedule" : "sync")}
                >
                  ⚡ Sync
                </button>
                <button
                  type="button"
                  className={`btn${canvasMode === "admin-settings" ? " is-active" : ""}`}
                  onClick={() => setCanvasMode(canvasMode === "admin-settings" ? "schedule" : "admin-settings")}
                >
                  ⚙ Settings
                </button>
              </>
            )}
            {activeListeners > 0 && <span className="presence-counts">🎧 {activeListeners}</span>}
          </div>
        </div>
      </header>

      {isOffline && (
        <div id="offline-banner" className="offline-banner" role="status">
          {translateUi(uiStrings, "offline_notice", lang, "You are offline — reconnect to stream or refresh schedules.")}
        </div>
      )}

      {playerMode === "live" && (
        <section id="live-player" className="live-panel">
          <span id="live-status" className="live-status" role="status">
            {liveStatusText || `Live: ${activeStationLabel}`}
          </span>
          <div className="live-panel-actions">
            <button
              type="button"
              className="btn btn-sm"
              onClick={async () => {
                const nowTime = getCurrentIstHHMM();
                const today = getTodayIstIso();
                await toggleFavorite(
                  {
                    station_id: activeStationId,
                    station_name: getStationLabel(activeStationId, lang),
                    schedule_date: today,
                    slot_time: nowTime,
                    program_kn: `${activeStationLabel} Live (${nowTime})`,
                    program_en: `${activeStationLabel} Live (${nowTime})`,
                    is_live_bookmark: true,
                    resolved: false,
                  },
                  isAdmin,
                );
                showToast("Saved Live bookmark to Favorites");
              }}
            >
              ☆ Save Live
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() =>
                openReminderModal({
                  station_id: activeStationId,
                  station_name: activeStationLabel,
                  title: "",
                  schedule_date: getTodayIstIso(),
                  slot_time: getCurrentIstHHMM(),
                  duration_minutes: 30,
                  repeat_type: "once",
                  repeat_weekdays: [],
                  repeat_until: "",
                  lead_minutes: 10,
                  notes: "",
                })
              }
            >
              🔔 Remind
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => {
                stopAll();
                setLiveMode(false);
              }}
            >
              {translateUi(uiStrings, "stop", lang, "Stop")}
            </button>
          </div>
        </section>
      )}

      <main id="app-main" className="app-main">
        {canvasMode === "schedule" && <SchedulesPanel onOpenTagModal={(slot) => setTagSlotTarget(slot)} />}
        {canvasMode === "on-now" && <OnNowPanel />}
        {canvasMode === "favorites" && <FavoritesPanel />}
        {canvasMode === "regulars" && <RegularProgramsPanel />}
        {canvasMode === "tags" && <TagsPanel />}
        {canvasMode === "history" && <HistoryPanel />}
        {canvasMode === "reminders" && <RemindersPanel />}
        {canvasMode === "transcript-search" && <TranscriptSearchPanel />}
        {canvasMode === "sync" && isAdmin && <SyncJobsPanel />}
        {canvasMode === "admin-settings" && isAdmin && <AdminSettingsPanel />}
      </main>

      <CityPickerDialog
        open={cityPickerOpen}
        onClose={() => setCityPickerOpen(false)}
        onSelectStation={(stId) => {
          setCanvasMode("schedule");
          void selectStation(stId);
        }}
      />
      <DatePickerDialog open={datePickerOpen} onClose={() => setDatePickerOpen(false)} />
      <TimePickerDialog open={timePickerOpen} onClose={() => setTimePickerOpen(false)} />
      <TranscriptsDialog open={transcriptsOpen} onClose={() => setTranscriptsOpen(false)} />
      <AuthDialog />
      <UsernameDialog />
      <NowPlayingDialog />
      <RowTagDialog slot={tagSlotTarget} onClose={() => setTagSlotTarget(null)} />
      <ReminderDialog />
      <ShortcutsDialog open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />

      {toastVisible && (
        <div id="app-toast" className="app-toast is-visible" role="status" aria-live="polite">
          {toastMessage}
        </div>
      )}
    </>
  );
};

export default App;
