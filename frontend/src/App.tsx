import React, { useEffect, useRef, useState } from "react";
import { formatShortDate } from "./core/dateFormat";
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
import { AppearanceDrawer } from "./modules/settings/AppearanceDrawer";
import { useSettingsStore } from "./modules/settings/settingsStore";
import { SyncJobsPanel } from "./modules/sync_jobs/SyncJobsPanel";
import { RowTagDialog, TagsPanel } from "./modules/tags/TagsPanel";
import { useTagsStore } from "./modules/tags/tagsStore";
import { TranscriptSearchPanel } from "./modules/transcript_search/TranscriptSearchPanel";

export const App: React.FC = () => {
  const [canvasMode, setCanvasMode] = useState<CanvasMode>("schedule");
  const [appearanceOpen, setAppearanceOpen] = useState(false);
  const [cityPickerOpen, setCityPickerOpen] = useState(false);
  const [datePickerOpen, setDatePickerOpen] = useState(false);
  const [timePickerOpen, setTimePickerOpen] = useState(false);
  const [transcriptsOpen, setTranscriptsOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [tagSlotTarget, setTagSlotTarget] = useState<{
    stationId: string;
    date: string;
    time: string;
    title: string;
  } | null>(null);
  const [isOffline, setIsOffline] = useState(typeof navigator !== "undefined" ? !navigator.onLine : false);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const isAdmin = useAuthStore((s) => s.authenticated);
  const initSession = useAuthStore((s) => s.initSession);
  const sendPresence = useAuthStore((s) => s.sendPresence);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const loadSettings = useSettingsStore((s) => s.loadSettings);
  const toggleLanguage = useSettingsStore((s) => s.toggleLanguage);

  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const activeDate = useSchedulesStore((s) => s.activeDate);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const searchQuery = useSchedulesStore((s) => s.searchQuery);
  const setSearchQuery = useSchedulesStore((s) => s.setSearchQuery);
  const runCrossStationSearch = useSchedulesStore((s) => s.runCrossStationSearch);
  const initStationsAndCatalog = useSchedulesStore((s) => s.initStationsAndCatalog);
  const selectStation = useSchedulesStore((s) => s.selectStation);
  const setLiveMode = useSchedulesStore((s) => s.setLiveMode);
  const getStationById = useSchedulesStore((s) => s.getStationById);

  const playerMode = usePlayerStore((s) => s.mode);
  const isPlaying = usePlayerStore((s) => s.isPlaying);
  const isBuffering = usePlayerStore((s) => s.isBuffering);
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
  const regularsCount = useRegularProgramsStore((s) => s.groups.length);
  const loadRegularPrograms = useRegularProgramsStore((s) => s.load);
  const tagsCount = useTagsStore((s) => s.tags.length);
  const remindersCount = useRemindersStore((s) => s.items.length);
  const loadReminders = useRemindersStore((s) => s.load);

  const toastMessage = useToastStore((s) => s.message);
  const toastVisible = useToastStore((s) => s.visible);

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

  useEffect(() => {
    if (activeStationId) {
      syncBrowserDeepLink({ stationId: activeStationId, date: activeDate });
    }
  }, [activeStationId, activeDate]);

  useEffect(() => {
    if (activeStationId) {
      void loadRegularPrograms(activeStationId);
    }
  }, [activeStationId, loadRegularPrograms]);

  useEffect(() => {
    const send = () => void sendPresence(usePlayerStore.getState().getPresencePayload());
    send();
    const id = setInterval(send, 45_000);
    return () => clearInterval(id);
  }, [sendPresence, playerMode, isPlaying, activeStationId]);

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
          setCanvasMode("schedule");
          setSearchOpen(true);
          setTimeout(() => searchInputRef.current?.focus(), 0);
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

  const renderNavIcon = (mode: CanvasMode) => {
    switch (mode) {
      case "schedule":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="4" width="18" height="18" rx="2.5" />
            <path d="M3 9.5h18M8 2.5v3M16 2.5v3" />
          </svg>
        );
      case "on-now":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
            <path d="M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7M5.5 5.5a9.2 9.2 0 0 0 0 13M18.5 5.5a9.2 9.2 0 0 1 0 13" />
          </svg>
        );
      case "favorites":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <polygon points="12 3 15 9.2 21.8 10.1 16.8 14.9 18 21.6 12 18.4 6 21.6 7.2 14.9 2.2 10.1 9 9.2 12 3" />
          </svg>
        );
      case "regulars":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <path d="M17 2l4 4-4 4" />
            <path d="M3 11V9a4 4 0 0 1 4-4h14" />
            <path d="M7 22l-4-4 4-4" />
            <path d="M21 13v2a4 4 0 0 1-4 4H3" />
          </svg>
        );
      case "tags":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <path d="M20.5 13.4l-7.1 7.1a2 2 0 0 1-2.8 0L2 12V2h10l8.5 8.6a2 2 0 0 1 0 2.8z" />
            <circle cx="7" cy="7" r="1.4" fill="currentColor" stroke="none" />
          </svg>
        );
      case "history":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v5l3.5 2" />
          </svg>
        );
      case "reminders":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
            <path d="M13.7 21a2 2 0 0 1-3.4 0" />
          </svg>
        );
      case "transcript-search":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="11" cy="11" r="7" />
            <path d="M20 20l-4.2-4.2" />
          </svg>
        );
      case "sync":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
          </svg>
        );
      case "admin-settings":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" />
          </svg>
        );
    }
  };

  const navItems: Array<{ mode: CanvasMode; label: string; badge?: number; adminOnly?: boolean }> = [
    { mode: "schedule", label: translateUi(uiStrings, "schedule", lang, "Schedule") },
    { mode: "on-now", label: translateUi(uiStrings, "on_now", lang, "On Now") },
    { mode: "favorites", label: translateUi(uiStrings, "favorites", lang, "Favorites"), badge: favoritesCount || undefined },
    { mode: "regulars", label: translateUi(uiStrings, "regulars", lang, "Regulars"), badge: regularsCount || undefined },
    { mode: "tags", label: translateUi(uiStrings, "tags", lang, "Tags"), badge: tagsCount || undefined },
    { mode: "history", label: translateUi(uiStrings, "recent", lang, "Recent"), badge: historyCount || undefined },
    { mode: "reminders", label: translateUi(uiStrings, "reminders", lang, "Reminders"), badge: remindersCount || undefined },
    { mode: "transcript-search", label: translateUi(uiStrings, "transcript_search", lang, "Spoken Search") },
    { mode: "sync", label: "Sync", adminOnly: true },
    { mode: "admin-settings", label: "Settings", adminOnly: true },
  ];

  return (
    <>
      <header id="app-header" className="app-header">
        <div className="header-bar">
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
              <span aria-hidden="true">▾</span>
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
            {(playerMode === "archive" || activeStation?.live_stream_url) && (
              <button
                id="header-live"
                type="button"
                className={`btn btn-sm ${playerMode === "archive" ? "btn-primary" : "btn-live"}${playerMode !== "idle" && isPlaying ? " is-active" : ""}`}
                aria-pressed={playerMode !== "idle" && isPlaying}
                aria-label={
                  playerMode === "archive"
                    ? isPlaying
                      ? "Pause playback"
                      : "Resume playback"
                    : translateUi(uiStrings, "live", lang, "Live")
                }
                title={
                  playerMode === "archive"
                    ? isPlaying
                      ? "Pause playback"
                      : "Resume playback"
                    : translateUi(uiStrings, "live", lang, "Live")
                }
                onClick={() => {
                  if (playerMode === "archive") {
                    void togglePlayPause();
                  } else if (playerMode === "live") {
                    stopAll();
                    setLiveMode(false);
                  } else if (activeStation) {
                    setLiveMode(true);
                    void playLive(activeStation, activeStationLabel, settings);
                  }
                }}
              >
                {playerMode !== "idle" && isBuffering ? (
                  <span className="tile-spinner" aria-hidden="true" />
                ) : playerMode !== "idle" && isPlaying ? (
                  <span className="eq-bars" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </span>
                ) : playerMode === "archive" ? (
                  <span aria-hidden="true">▶</span>
                ) : (
                  <span className="live-dot" aria-hidden="true" />
                )}
                <span className="header-btn-label">
                  {playerMode === "archive"
                    ? isPlaying
                      ? translateUi(uiStrings, "pause", lang, "Pause")
                      : translateUi(uiStrings, "resume", lang, "Resume")
                    : translateUi(uiStrings, "live", lang, "Live")}
                </span>
              </button>
            )}

            <button
              id="lang-toggle"
              type="button"
              className="btn btn-sm header-lang-btn"
              title="Switch language"
              onClick={() => void toggleLanguage(isAdmin)}
            >
              {lang === "kn" ? "EN" : "ಕನ್ನಡ"}
            </button>

            <button
              id="menu-toggle-btn"
              type="button"
              className="btn btn-sm btn-icon"
              aria-label="Appearance and menu"
              title="Appearance & Menu"
              onClick={() => setAppearanceOpen(true)}
            >
              ☰
            </button>
          </div>
        </div>

        <nav className="primary-nav" aria-label="Views">
          <button
            id="date-picker-btn"
            type="button"
            className={`nav-pill nav-date-pill${canvasMode === "schedule" ? " is-active" : ""}`}
            aria-label={translateUi(uiStrings, "select_date", lang, "Select Date")}
            title={activeDate ? formatShortDate(activeDate, lang) : translateUi(uiStrings, "select_date", lang, "Date")}
            onClick={() => {
              setCanvasMode("schedule");
              setDatePickerOpen(true);
            }}
          >
            <span className="nav-icon" aria-hidden="true">
              {renderNavIcon("schedule")}
            </span>
            <span className="nav-date-text">
              {activeDate ? formatShortDate(activeDate, lang) : translateUi(uiStrings, "date", lang, "Date")}
            </span>
          </button>

          <button
            id="quick-search-toggle"
            type="button"
            className={`nav-pill${searchOpen || searchQuery ? " is-active" : ""}`}
            aria-expanded={searchOpen || Boolean(searchQuery)}
            aria-label={translateUi(uiStrings, "search_btn", lang, "Search")}
            title={translateUi(uiStrings, "search_placeholder", lang, "Search programs…")}
            onClick={() => {
              const nextOpen = !searchOpen;
              setSearchOpen(nextOpen);
              if (nextOpen) {
                setCanvasMode("schedule");
                setTimeout(() => searchInputRef.current?.focus(), 0);
              } else if (searchQuery) {
                setSearchQuery("");
              }
            }}
          >
            <span className="nav-icon" aria-hidden="true">
              {renderNavIcon("transcript-search")}
            </span>
            <span className="nav-label">{translateUi(uiStrings, "search_btn", lang, "Search")}</span>
          </button>

          {navItems
            .filter((item) => item.mode !== "schedule" && (!item.adminOnly || isAdmin))
            .map((item) => (
              <button
                key={item.mode}
                type="button"
                className={`nav-pill${canvasMode === item.mode ? " is-active" : ""}`}
                aria-pressed={canvasMode === item.mode}
                aria-label={item.label}
                title={item.label}
                onClick={() => setCanvasMode(item.mode)}
              >
                <span className="nav-icon" aria-hidden="true">
                  {renderNavIcon(item.mode)}
                </span>
                <span className="nav-label">{item.label}</span>
                {item.badge !== undefined && <span className="nav-badge">{item.badge}</span>}
              </button>
            ))}
        </nav>

        {(searchOpen || searchQuery) && (
          <div className="quick-search-bar">
            <input
              ref={searchInputRef}
              id="search-input"
              type="search"
              className="control quick-search-input"
              placeholder={translateUi(uiStrings, "search_placeholder", lang, "Search programs…")}
              value={searchQuery}
              onChange={(e) => {
                const v = e.target.value;
                setCanvasMode("schedule");
                setSearchQuery(v);
                if (v.trim().length >= 2) void runCrossStationSearch(v);
              }}
            />
            <button
              type="button"
              className="btn btn-sm btn-icon"
              aria-label="Close search"
              title="Close search"
              onClick={() => {
                setSearchQuery("");
                setSearchOpen(false);
              }}
            >
              ✕
            </button>
          </div>
        )}
      </header>

      {isOffline && (
        <div id="offline-banner" className="offline-banner" role="status">
          {translateUi(uiStrings, "offline_notice", lang, "You are offline — reconnect to stream or refresh schedules.")}
        </div>
      )}

      <main id="app-main" className="app-main">
        {canvasMode === "schedule" && (
          <SchedulesPanel onOpenTagModal={(slot) => setTagSlotTarget(slot)} />
        )}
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

      <AppearanceDrawer
        open={appearanceOpen}
        onClose={() => setAppearanceOpen(false)}
        onNavigate={(mode) => setCanvasMode(mode)}
        onOpenShortcuts={() => setShortcutsOpen(true)}
        onOpenTranscripts={() => setTranscriptsOpen(true)}
      />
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
        <div id="app-toast" className="app-toast" role="status" aria-live="polite">
          {toastMessage}
        </div>
      )}
    </>
  );
};

export default App;
