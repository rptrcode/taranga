import React, { lazy, Suspense, useEffect, useState } from "react";
import { formatShortDate } from "./core/dateFormat";
import { parseDeepLinkParams, syncBrowserDeepLink } from "./core/deepLinks";
import { pickStrictStationLabel } from "./core/langFilter";
import { useToastStore } from "./core/toastStore";
import { translateUi } from "./core/uiHelpers";
import type { CanvasMode, LibraryTab } from "./core/types";
import { AuthDialog, NowPlayingDialog, ShortcutsDialog, UsernameDialog } from "./modules/auth/AuthModals";
import { useAuthStore } from "./modules/auth/authStore";
import { useFavoritesStore } from "./modules/favorites/favoritesStore";
import { parseCsvNumbers, setOnArchiveQueueEnded, usePlayerStore } from "./modules/player/playerStore";
import { useRegularProgramsStore } from "./modules/regular_programs/regularProgramsStore";
import { ReminderDialog } from "./modules/reminders/RemindersPanel";
import { useRemindersStore } from "./modules/reminders/remindersStore";
import { CityPickerDialog, DatePickerDialog, TranscriptsDialog } from "./modules/schedules/ScheduleModals";
import {
  extractArchiveFiles,
  normalizeSlotTime,
  resolveSlotTitles,
  useSchedulesStore,
} from "./modules/schedules/schedulesStore";
import { AppearanceDrawer } from "./modules/settings/AppearanceDrawer";
import { useSettingsStore } from "./modules/settings/settingsStore";
import { useSyncJobsStore } from "./modules/sync_jobs/syncJobsStore";
import { LiveSyncBanner } from "./modules/sync_jobs/LiveSyncBanner";
import { useTagsStore } from "./modules/tags/tagsStore";

const LibraryPanel = lazy(() => import("./modules/library/LibraryPanel").then((m) => ({ default: m.LibraryPanel })));
const OnNowPanel = lazy(() => import("./modules/on_now/OnNowPanel").then((m) => ({ default: m.OnNowPanel })));
const RegularProgramsPanel = lazy(() => import("./modules/regular_programs/RegularProgramsPanel").then((m) => ({ default: m.RegularProgramsPanel })));
const SchedulesPanel = lazy(() => import("./modules/schedules/SchedulesPanel").then((m) => ({ default: m.SchedulesPanel })));
const SearchPanel = lazy(() => import("./modules/search/SearchPanel").then((m) => ({ default: m.SearchPanel })));
const AdminSettingsPanel = lazy(() => import("./modules/settings/AdminSettingsPanel").then((m) => ({ default: m.AdminSettingsPanel })));
const SyncJobsPanel = lazy(() => import("./modules/sync_jobs/SyncJobsPanel").then((m) => ({ default: m.SyncJobsPanel })));
const RowTagDialog = lazy(() => import("./modules/tags/TagsPanel").then((m) => ({ default: m.RowTagDialog })));
const TagsPanel = lazy(() => import("./modules/tags/TagsPanel").then((m) => ({ default: m.TagsPanel })));

function readPersistentNotice(key: string): boolean {
  try {
    return window.localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function writePersistentNotice(key: string, visible: boolean): void {
  try {
    if (visible) window.localStorage.setItem(key, "1");
    else window.localStorage.removeItem(key);
  } catch {
    // The notice remains available for this render when browser storage is disabled.
  }
}

export const App: React.FC = () => {
  const [canvasMode, setCanvasMode] = useState<CanvasMode>("schedule");
  const [libraryTab, setLibraryTab] = useState<LibraryTab>("favorites");
  const [appearanceOpen, setAppearanceOpen] = useState(false);
  const [cityPickerOpen, setCityPickerOpen] = useState(false);
  const [datePickerOpen, setDatePickerOpen] = useState(false);
  const [transcriptsOpen, setTranscriptsOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [tagSlotTarget, setTagSlotTarget] = useState<{
    stationId: string;
    date: string;
    time: string;
    title: string;
  } | null>(null);
  const [isOffline, setIsOffline] = useState(typeof navigator !== "undefined" ? !navigator.onLine : false);
  const [offlineBannerDismissed, setOfflineBannerDismissed] = useState(false);
  const [autoplayBannerDismissed, setAutoplayBannerDismissed] = useState(false);
  const [uiUpdateAvailable, setUiUpdateAvailable] = useState(false);
  const [uiReloadComplete, setUiReloadComplete] = useState(() => readPersistentNotice("taranga-ui-reload-complete"));
  const [serviceReloadComplete, setServiceReloadComplete] = useState(() => readPersistentNotice("taranga-service-reload-complete"));
  const [serviceBannerDismissed, setServiceBannerDismissed] = useState(false);

  const isAdmin = useAuthStore((s) => s.authenticated);
  const initSession = useAuthStore((s) => s.initSession);
  const sendPresence = useAuthStore((s) => s.sendPresence);

  const serviceRestart = useSyncJobsStore((s) => s.systemStatus?.service_restart);
  const restartingService = useSyncJobsStore((s) => s.restartingService);
  const checkSystemStatus = useSyncJobsStore((s) => s.checkSystemStatus);
  const restartService = useSyncJobsStore((s) => s.restartService);
  const cancelArmedRestart = useSyncJobsStore((s) => s.cancelArmedRestart);
  const showToast = useToastStore((s) => s.showToast);
  const serviceNoticeKey = `${Boolean(restartingService)}:${Boolean(serviceRestart?.pending)}:${Boolean(serviceRestart?.restart_after_job_armed)}:${serviceRestart?.active_job_id ?? ""}:${serviceRestart?.changed_count ?? 0}`;

  useEffect(() => {
    setServiceBannerDismissed(false);
  }, [serviceNoticeKey]);

  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const loadSettings = useSettingsStore((s) => s.loadSettings);
  const toggleLanguage = useSettingsStore((s) => s.toggleLanguage);

  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const activeDate = useSchedulesStore((s) => s.activeDate);
  const focusedSlotTime = useSchedulesStore((s) => s.focusedSlotTime);
  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const initStationsAndCatalog = useSchedulesStore((s) => s.initStationsAndCatalog);
  const selectStation = useSchedulesStore((s) => s.selectStation);
  const setLiveMode = useSchedulesStore((s) => s.setLiveMode);
  const getStationById = useSchedulesStore((s) => s.getStationById);

  const playerMode = usePlayerStore((s) => s.mode);
  const isPlaying = usePlayerStore((s) => s.isPlaying);
  const isBuffering = usePlayerStore((s) => s.isBuffering);
  const autoplayBlocked = usePlayerStore((s) => s.autoplayBlocked);
  const playerStationId = usePlayerStore((s) => s.stationId);
  const playerDate = usePlayerStore((s) => s.date);
  const playerTime = usePlayerStore((s) => s.time);
  const playerTitleKn = usePlayerStore((s) => s.titleKn);
  const playerTitleEn = usePlayerStore((s) => s.titleEn);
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

  const handleStationSelection = (stationId: string) => {
    const wasLive = usePlayerStore.getState().mode === "live";
    void selectStation(stationId);
    if (!wasLive || stationId === usePlayerStore.getState().stationId) return;

    const station = getStationById(stationId);
    if (!station) return;
    void playLive(station, pickStrictStationLabel(station, lang), settings);
  };

  const favoritesCount = useFavoritesStore((s) => s.items.length);
  const regularsCount = useRegularProgramsStore((s) => s.groups.length);
  const loadRegularPrograms = useRegularProgramsStore((s) => s.load);
  const tagsCount = useTagsStore((s) => s.tags.length);
  const selectTag = useTagsStore((s) => s.selectTag);
  const remindersCount = useRemindersStore((s) => s.items.length);
  const loadReminders = useRemindersStore((s) => s.load);
  const libraryCount = favoritesCount + historyCount + remindersCount;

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
        time: deep.time,
      });
      if (deep.time) {
        const sState = useSchedulesStore.getState();
        const targetTime = normalizeSlotTime(deep.time);
        const matchedSlot = sState.getCurrentSlots().find((sl) => normalizeSlotTime(sl.time) === targetTime);
        if (matchedSlot) {
          const recordings = extractArchiveFiles(matchedSlot);
          if (recordings.length > 0) {
            const activeLang = useSettingsStore.getState().lang;
            const { titleKn, titleEn } = resolveSlotTitles(matchedSlot, activeLang);
            const result = await playArchive(
              {
                stationId: sState.activeStationId,
                stationLabel: sState.getStationLabel(sState.activeStationId, activeLang),
                date: sState.activeDate,
                time: String(matchedSlot.time || targetTime),
                titleKn,
                titleEn,
                recordings,
              },
              loaded,
            );
            if (result === "blocked") {
              showToast("Autoplay paused by browser — tap Play to start");
            }
          } else {
            showToast(`No recording available for ${targetTime}`);
          }
        }
      }
      void loadReminders();
    })();
  }, [initSession, loadSettings, initStationsAndCatalog, loadReminders, playArchive, showToast]);

  useEffect(() => {
    if (activeStationId) {
      const syncedTime =
        playerMode === "archive" &&
        playerStationId === activeStationId &&
        playerDate === activeDate &&
        playerTime
          ? playerTime
          : focusedSlotTime;
      syncBrowserDeepLink({ stationId: activeStationId, date: activeDate, time: syncedTime });
    }
  }, [activeStationId, activeDate, focusedSlotTime, playerMode, playerStationId, playerDate, playerTime]);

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
    const onOnline = () => {
      setIsOffline(false);
      setOfflineBannerDismissed(false);
    };
    const onOffline = () => {
      setIsOffline(true);
      setOfflineBannerDismissed(false);
    };
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  // Admin-only: check backend restart-pending state on login and tab focus.
  useEffect(() => {
    if (!isAdmin) return;
    void checkSystemStatus();
    const onFocus = () => void checkSystemStatus();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [isAdmin, checkSystemStatus]);

  // Option 3: Detect rebuilt PWA/UI bundle on window focus (throttled to every 2 minutes).
  useEffect(() => {
    const currentScript = document.querySelector<HTMLScriptElement>('script[type="module"][src*="/assets/"]');
    const currentSrc = currentScript?.getAttribute("src") || "";
    if (!currentSrc) return;
    let lastCheckedAt = Date.now();
    const checkUiBuild = async () => {
      if (Date.now() - lastCheckedAt < 120_000) return;
      lastCheckedAt = Date.now();
      try {
        const resp = await fetch("/", { cache: "no-store" });
        if (!resp.ok) return;
        const html = await resp.text();
        const match = /<script[^>]+type="module"[^>]+src="([^"]*\/assets\/[^"]+)"/i.exec(html);
        if (match && match[1] && match[1] !== currentSrc) {
          setUiUpdateAvailable(true);
        }
      } catch {
        // Ignore offline/network errors
      }
    };
    const onFocus = () => void checkUiBuild();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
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
          setCanvasMode("search");
          setTimeout(() => document.getElementById("unified-search-input")?.focus(), 0);
          break;
        case "c":
        case "C":
          setCityPickerOpen((v) => !v);
          break;
        case "d":
        case "D":
          setDatePickerOpen((v) => !v);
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
          setLibraryTab("history");
          setCanvasMode("library");
          break;
        case "1":
          setCanvasMode("schedule");
          break;
        case "2":
          setLibraryTab("favorites");
          setCanvasMode("library");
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
      case "search":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="11" cy="11" r="7" />
            <path d="M20 20l-4.2-4.2" />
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
      case "library":
        return (
          <svg className="nav-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <polygon points="12 3 15 9.2 21.8 10.1 16.8 14.9 18 21.6 12 18.4 6 21.6 7.2 14.9 2.2 10.1 9 9.2 12 3" />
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

  const navItems: Array<{ mode: CanvasMode; label: string; badge?: number }> = [
    { mode: "regulars", label: translateUi(uiStrings, "regulars", lang, "Regulars"), badge: regularsCount || undefined },
    { mode: "tags", label: translateUi(uiStrings, "tags", lang, "Tags"), badge: tagsCount || undefined },
    { mode: "library", label: translateUi(uiStrings, "favorites", lang, "Favorites"), badge: libraryCount || undefined },
    { mode: "on-now", label: translateUi(uiStrings, "on_now", lang, "On Now") },
    { mode: "search", label: translateUi(uiStrings, "search_btn", lang, "Search") },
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
              id="menu-toggle-btn"
              type="button"
              className="btn btn-sm btn-icon"
              aria-label={translateUi(uiStrings, "quick_controls", lang, "Quick Controls")}
              title={translateUi(uiStrings, "quick_controls", lang, "Quick Controls")}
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

          {navItems.map((item) => (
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
      </header>

      {isOffline && !offlineBannerDismissed && (
        <div id="offline-banner" className="app-banner is-warn offline-banner" role="status">
          {translateUi(uiStrings, "offline_notice", lang, "You are offline — reconnect to stream or refresh schedules.")}
          <button type="button" className="app-banner-close" aria-label="Dismiss offline notice" onClick={() => setOfflineBannerDismissed(true)}>×</button>
        </div>
      )}

      {autoplayBlocked && playerMode === "archive" && !isPlaying && !autoplayBannerDismissed && (
        <div className="app-banner is-info global-ops-banner" role="status">
          <span>
            ▶ Ready to play {playerTime}{" "}
            {(lang === "kn" ? playerTitleKn || playerTitleEn : playerTitleEn || playerTitleKn) || ""}
          </span>
          <div className="global-ops-actions">
            <button type="button" className="btn btn-sm btn-primary" onClick={() => void togglePlayPause()}>
              Play now
            </button>
            <button type="button" className="app-banner-close" aria-label="Dismiss play notice" onClick={() => setAutoplayBannerDismissed(true)}>×</button>
          </div>
        </div>
      )}

      {uiReloadComplete && (
        <div className="app-banner is-success global-ops-banner global-ops-banner-sticky" role="status">
          <span>✓ {lang === "kn" ? "UI ಮರುಲೋಡ್ ಪೂರ್ಣಗೊಂಡಿದೆ. ಹೊಸ ಆವೃತ್ತಿ ಸಕ್ರಿಯವಾಗಿದೆ." : "UI reload complete. The updated version is now active."}</span>
          <button type="button" className="app-banner-close" aria-label="Dismiss UI reload confirmation" onClick={() => {
            writePersistentNotice("taranga-ui-reload-complete", false);
            setUiReloadComplete(false);
          }}>×</button>
        </div>
      )}

      {uiUpdateAvailable && (
        <div className="app-banner is-info global-ops-banner global-ops-banner-sticky" role="status">
          <span>✨ {lang === "kn" ? "ಹೊಸ UI ಆವೃತ್ತಿ ಲಭ್ಯವಿದೆ." : "A newer UI build is available."}</span>
          <div className="global-ops-actions">
            <button type="button" className="btn btn-sm btn-primary" onClick={() => {
              writePersistentNotice("taranga-ui-reload-complete", true);
              window.location.reload();
            }}>
              {lang === "kn" ? "ಮರುಲೋಡ್" : "Reload"}
            </button>
            <button type="button" className="btn btn-sm" onClick={() => setUiUpdateAvailable(false)}>
              {lang === "kn" ? "ಮುಚ್ಚಿ" : "Dismiss"}
            </button>
          </div>
        </div>
      )}

      {serviceReloadComplete && (
        <div className="app-banner is-success global-ops-banner" role="status">
          <span>✓ {lang === "kn" ? "Taranga ಸೇವೆ ಮರುಪ್ರಾರಂಭ ಪೂರ್ಣಗೊಂಡಿದೆ. ಆರೋಗ್ಯ ಪರಿಶೀಲನೆ ಯಶಸ್ವಿಯಾಗಿದೆ." : "Taranga service restart complete. Health check passed and system status refreshed."}</span>
          <button type="button" className="app-banner-close" aria-label="Dismiss service restart confirmation" onClick={() => {
            writePersistentNotice("taranga-service-reload-complete", false);
            setServiceReloadComplete(false);
          }}>×</button>
        </div>
      )}

      {isAdmin && !serviceBannerDismissed && (restartingService || serviceRestart?.pending || serviceRestart?.restart_after_job_armed) && (
        <div
          className="app-banner is-warn global-ops-banner"
          role="status"
          title={
            serviceRestart?.changed_files?.length
              ? `Updated files: ${serviceRestart.changed_files.join(", ")}`
              : undefined
          }
        >
          <span>
            {restartingService
              ? "🔄 Restarting Taranga service… waiting for server to come back online."
              : serviceRestart?.restart_after_job_armed
                ? `⏳ Auto-restart armed — service will restart as soon as Job #${serviceRestart.active_job_id ?? ""} finishes.`
                : serviceRestart?.active_job_blocking
                  ? `🔄 Service restart pending (${serviceRestart.changed_count ?? 0} backend file(s) updated) · Job #${serviceRestart.active_job_id ?? ""} running.`
                  : `🔄 Service restart pending (${serviceRestart?.changed_count ?? 0} backend file(s) updated).`}
          </span>
          {!restartingService && (
            <div className="global-ops-actions">
              {serviceRestart?.restart_after_job_armed ? (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={async () => {
                    await cancelArmedRestart();
                    showToast("Auto-restart cancelled");
                  }}
                >
                  Cancel Auto-Restart
                </button>
              ) : serviceRestart?.active_job_blocking ? (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={async () => {
                    const outcome = await restartService({ whenIdle: true });
                    if (outcome === "armed") {
                      showToast("Auto-restart armed after active job finishes");
                    }
                  }}
                >
                  Restart After Job #{serviceRestart.active_job_id ?? ""}
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={async () => {
                    if (!window.confirm("Restart the Taranga backend service now?")) return;
                    const outcome = await restartService();
                    if (outcome === "restarted") {
                      writePersistentNotice("taranga-service-reload-complete", true);
                      setServiceReloadComplete(true);
                    }
                  }}
                >
                  Restart Service
                </button>
              )}
            </div>
          )}
          <button type="button" className="app-banner-close" aria-label="Dismiss service restart notice" onClick={() => setServiceBannerDismissed(true)}>×</button>
        </div>
      )}

      <LiveSyncBanner onOpenSync={() => setCanvasMode("sync")} />

      <main id="app-main" className="app-main">
        <Suspense fallback={<div className="sync-empty-state" role="status">Loading view…</div>}>
        {canvasMode === "schedule" && (
          <SchedulesPanel onOpenTagModal={(slot) => setTagSlotTarget(slot)} />
        )}
        {canvasMode === "on-now" && <OnNowPanel />}
        {canvasMode === "search" && (
          <SearchPanel
            onOpenScheduleSlot={(stationId, date) => {
              setCanvasMode("schedule");
              void selectStation(stationId, date);
            }}
            onOpenTag={(tag) => {
              setCanvasMode("tags");
              void selectTag(tag);
            }}
            onOpenRegulars={(stationId) => {
              setCanvasMode("regulars");
              if (stationId && stationId !== activeStationId) {
                void selectStation(stationId);
              }
            }}
          />
        )}
        {canvasMode === "regulars" && <RegularProgramsPanel />}
        {canvasMode === "tags" && <TagsPanel />}
        {canvasMode === "library" && <LibraryPanel activeTab={libraryTab} onSelectTab={setLibraryTab} />}
        {canvasMode === "sync" && isAdmin && <SyncJobsPanel />}
        {canvasMode === "admin-settings" && isAdmin && <AdminSettingsPanel />}
        </Suspense>
      </main>

      <AppearanceDrawer
        open={appearanceOpen}
        onClose={() => setAppearanceOpen(false)}
        onNavigate={(mode) => setCanvasMode(mode)}
        onOpenShortcuts={() => setShortcutsOpen(true)}
        onOpenTranscripts={() => setTranscriptsOpen(true)}
        language={lang}
        uiStrings={uiStrings}
        languageLabel={translateUi(uiStrings, "language_label", lang, "Language")}
        quickControlsLabel={translateUi(uiStrings, "quick_controls", lang, "Quick Controls")}
        onToggleLanguage={() => void toggleLanguage(isAdmin)}
      />
      <CityPickerDialog
        open={cityPickerOpen}
        onClose={() => setCityPickerOpen(false)}
        onSelectStation={(stId) => {
          handleStationSelection(stId);
        }}
      />
      <DatePickerDialog open={datePickerOpen} onClose={() => setDatePickerOpen(false)} />
      <TranscriptsDialog open={transcriptsOpen} onClose={() => setTranscriptsOpen(false)} />
      <AuthDialog />
      <UsernameDialog />
      <NowPlayingDialog />
      <Suspense fallback={null}>
        {tagSlotTarget && <RowTagDialog slot={tagSlotTarget} onClose={() => setTagSlotTarget(null)} />}
      </Suspense>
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
