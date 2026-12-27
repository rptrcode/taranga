import React, { useEffect, useRef, useState } from "react";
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
import { NowPlayingDock } from "./modules/player/NowPlayingDock";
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
  const initStationsAndCatalog = useSchedulesStore((s) => s.initStationsAndCatalog);
  const selectStation = useSchedulesStore((s) => s.selectStation);
  const setLiveMode = useSchedulesStore((s) => s.setLiveMode);
  const getStationById = useSchedulesStore((s) => s.getStationById);

  const playerMode = usePlayerStore((s) => s.mode);
  const isPlaying = usePlayerStore((s) => s.isPlaying);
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

  const navItems: Array<{ mode: CanvasMode; label: string; badge?: number; adminOnly?: boolean }> = [
    { mode: "schedule", label: translateUi(uiStrings, "schedule", lang, "Schedule") },
    { mode: "on-now", label: translateUi(uiStrings, "on_now", lang, "On Now") },
    { mode: "favorites", label: translateUi(uiStrings, "favorites", lang, "Favorites"), badge: favoritesCount || undefined },
    { mode: "regulars", label: translateUi(uiStrings, "regulars", lang, "Regulars"), badge: regularsCount || undefined },
    { mode: "tags", label: translateUi(uiStrings, "tags", lang, "Tags"), badge: tagsCount || undefined },
    { mode: "history", label: translateUi(uiStrings, "recent", lang, "Recent"), badge: historyCount || undefined },
    { mode: "reminders", label: translateUi(uiStrings, "reminders", lang, "Reminders"), badge: remindersCount || undefined },
    { mode: "transcript-search", label: translateUi(uiStrings, "transcript_search", lang, "Spoken Search") },
    { mode: "sync", label: "⚡ Sync", adminOnly: true },
    { mode: "admin-settings", label: "⚙ Settings", adminOnly: true },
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
            {activeStation?.live_stream_url && (
              <button
                id="header-live"
                type="button"
                className={`btn btn-sm btn-live${playerMode === "live" ? " is-active" : ""}`}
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
                <span className="live-dot" aria-hidden="true" />
                <span>{translateUi(uiStrings, "live", lang, "Live")}</span>
              </button>
            )}

            <button
              id="lang-toggle"
              type="button"
              className="btn btn-sm"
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
          {navItems
            .filter((item) => !item.adminOnly || isAdmin)
            .map((item) => (
              <button
                key={item.mode}
                type="button"
                className={`nav-pill${canvasMode === item.mode ? " is-active" : ""}`}
                aria-pressed={canvasMode === item.mode}
                onClick={() => setCanvasMode(item.mode)}
              >
                <span>{item.label}</span>
                {item.badge !== undefined && <span className="nav-badge">{item.badge}</span>}
              </button>
            ))}
        </nav>
      </header>

      {isOffline && (
        <div id="offline-banner" className="offline-banner" role="status">
          {translateUi(uiStrings, "offline_notice", lang, "You are offline — reconnect to stream or refresh schedules.")}
        </div>
      )}

      <main id="app-main" className="app-main">
        {canvasMode === "schedule" && (
          <SchedulesPanel
            searchInputRef={searchInputRef}
            onOpenDatePicker={() => setDatePickerOpen(true)}
            onOpenTimePicker={() => setTimePickerOpen(true)}
            onOpenTagModal={(slot) => setTagSlotTarget(slot)}
          />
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

      <NowPlayingDock />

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
