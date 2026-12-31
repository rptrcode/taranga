import React, { useEffect } from "react";
import { AppDialog } from "../../core/AppDialog";
import type { CanvasMode } from "../../core/types";
import { useToastStore } from "../../core/toastStore";
import { useAuthStore } from "../auth/authStore";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSyncJobsStore } from "../sync_jobs/syncJobsStore";
import { FONT_SIZE_LABELS, normalizeThemeStyle, THEME_STYLES, useSettingsStore } from "./settingsStore";
import { translateUi } from "../../core/uiHelpers";

interface AppearanceDrawerProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (mode: CanvasMode) => void;
  onOpenShortcuts: () => void;
  onOpenTranscripts: () => void;
  language: "kn" | "en";
  uiStrings: Record<string, Record<string, string | undefined>>;
  languageLabel: string;
  quickControlsLabel: string;
  onToggleLanguage: () => void;
}

export const AppearanceDrawer: React.FC<AppearanceDrawerProps> = ({
  open,
  onClose,
  onNavigate,
  onOpenShortcuts,
  onOpenTranscripts,
  language,
  uiStrings,
  languageLabel,
  quickControlsLabel,
  onToggleLanguage,
}) => {
  const settings = useSettingsStore((s) => s.settings);
  const setLocalOrSharedSetting = useSettingsStore((s) => s.setLocalOrSharedSetting);
  const stepZoom = useSettingsStore((s) => s.stepZoom);

  const isAdmin = useAuthStore((s) => s.authenticated);
  const listenerName = useAuthStore((s) => s.listenerName);
  const presenceCounts = useAuthStore((s) => s.presenceCounts);
  const logout = useAuthStore((s) => s.logout);
  const setAuthDialogOpen = useAuthStore((s) => s.setAuthDialogOpen);
  const setUsernameDialogOpen = useAuthStore((s) => s.setUsernameDialogOpen);
  const setNowPlayingDialogOpen = useAuthStore((s) => s.setNowPlayingDialogOpen);
  const publicCapture = useSyncJobsStore((s) => s.publicCapture);
  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const showToast = useToastStore((s) => s.showToast);
  const fetchPublicCaptureStatus = useSyncJobsStore((s) => s.fetchPublicCaptureStatus);

  useEffect(() => {
    if (open) {
      void fetchPublicCaptureStatus();
    }
  }, [open, fetchPublicCaptureStatus]);

  const activeListeners = presenceCounts.active_listeners ?? presenceCounts.total ?? 0;
  const text = (key: string, fallback: string) => translateUi(uiStrings, key, language, fallback);

  return (
    <AppDialog id="appearance-dialog" open={open} onClose={onClose}>
      <div className="dialog-header">
        <h2>{quickControlsLabel}</h2>
        <button type="button" className="btn btn-sm" onClick={onClose}>
          {text("close", "Close")}
        </button>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">{languageLabel}</span>
        <div className="pill-row" role="group" aria-label={languageLabel}>
          <button
            id="lang-toggle-kn"
            type="button"
            className={`btn btn-sm${language === "kn" ? " is-active" : ""}`}
            aria-pressed={language === "kn"}
            onClick={() => {
              if (language !== "kn") onToggleLanguage();
            }}
          >
            {text("language_kn", "ಕನ್ನಡ")}
          </button>
          <button
            id="lang-toggle-en"
            type="button"
            className={`btn btn-sm${language === "en" ? " is-active" : ""}`}
            aria-pressed={language === "en"}
            onClick={() => {
              if (language !== "en") onToggleLanguage();
            }}
          >
            {text("language_en", "English")}
          </button>
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">{text("theme_mode", "Theme Mode")}</span>
        <div className="pill-row">
          {(["dark", "light", "system"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              className={`btn btn-sm${settings.theme === mode ? " is-active" : ""}`}
              onClick={() => void setLocalOrSharedSetting("theme", mode, isAdmin)}
            >
              {mode === "dark"
                ? `🌙 ${text("dark", "Dark")}`
                : mode === "light"
                  ? `☀ ${text("light", "Light")}`
                  : `💻 ${text("system", "System")}`}
            </button>
          ))}
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">{text("theme_style", "Theme Style")}</span>
        <div className="pill-row">
          {THEME_STYLES.map((t) => (
            <button
              key={t.id}
              type="button"
              className={`btn btn-sm${normalizeThemeStyle(settings.carousel_theme) === t.id ? " is-active" : ""}`}
              onClick={() => void setLocalOrSharedSetting("carousel_theme", t.id, isAdmin)}
            >
              <span className="theme-swatch" style={{ background: t.swatch }} aria-hidden="true" />
              <span>{text(`style_${t.id}`, t.label)}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">{text("text_size", "Text Size")}</span>
        <div className="pill-row">
          <button type="button" className="btn btn-sm" onClick={() => void stepZoom(-1, isAdmin)}>
            A−
          </button>
          <span className="btn btn-sm" style={{ pointerEvents: "none" }}>
            {FONT_SIZE_LABELS[String(settings.font_size || "100")] || "100%"}
          </span>
          <button type="button" className="btn btn-sm" onClick={() => void stepZoom(1, isAdmin)}>
            A+
          </button>
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label desktop-only">
          {text("listener_shortcuts", "Listener & Shortcuts")}
        </span>
        <span className="appearance-label mobile-only">{text("listener", "Listener")}</span>
        <div className="pill-row">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              onClose();
              setUsernameDialogOpen(true);
            }}
          >
            👤 {listenerName || text("set_listener_name", "Set Listener Name")}
          </button>
          <button
            type="button"
            className="btn btn-sm desktop-only"
            onClick={() => {
              onClose();
              onOpenShortcuts();
            }}
          >
            ⌨ {text("shortcuts", "Shortcuts")} (?)
          </button>
          {activeListeners > 0 && (
            <span className="status-inline">🎧 {activeListeners} {text("listening", "listening")}</span>
          )}
          {publicCapture?.available &&
            (isAdmin ? (
              <button
                type="button"
                className={`capture-status-pill is-clickable${publicCapture.shravana_active && publicCapture.capturing_count > 0 ? " is-live" : " is-down"}`}
                onClick={() => {
                  onClose();
                  onNavigate("sync");
                }}
                title={text("oci_capture_title", "Live OCI Capture (Shravana)")}
              >
                <span className="capture-pulse-dot" aria-hidden="true" />
                {publicCapture.shravana_active && publicCapture.capturing_count > 0
                  ? `${publicCapture.capturing_count}${publicCapture.total_stations > 0 ? ` / ${publicCapture.total_stations}` : ""} ${text("streams_capturing", "streams capturing")}`
                  : text("capture_offline", "Capture offline")}
              </button>
            ) : (
              <span
                className={`capture-status-pill${publicCapture.shravana_active && publicCapture.capturing_count > 0 ? " is-live" : " is-down"}`}
              >
                <span className="capture-pulse-dot" aria-hidden="true" />
                {publicCapture.shravana_active && publicCapture.capturing_count > 0
                  ? `${publicCapture.capturing_count}${publicCapture.total_stations > 0 ? ` / ${publicCapture.total_stations}` : ""} ${text("streams_capturing", "streams capturing")}`
                  : text("capture_offline", "Capture offline")}
              </span>
            ))}
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">{text("podcast_feeds", "Podcast Feeds (RSS / OPML)")}</span>
        <div className="pill-row">
          <a
            className="btn btn-sm"
            href={`/feeds/all.opml?lang=${language}`}
            download={`taranga-stations-${language}.opml`}
          >
            ⬇ {text("download_opml", "Download All (.opml)")}
          </a>
          <button
            type="button"
            className="btn btn-sm"
            onClick={async () => {
              const url = `${window.location.origin}/feeds/all.xml?lang=${language}`;
              try {
                await navigator.clipboard.writeText(url);
                showToast(text("rss_url_copied", "RSS feed URL copied"));
              } catch {
                showToast(url);
              }
            }}
          >
            📡 {text("copy_all_rss", "Copy All-Stations RSS")}
          </button>
          {activeStationId && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={async () => {
                const url = `${window.location.origin}/feeds/${activeStationId}.xml?lang=${language}`;
                try {
                  await navigator.clipboard.writeText(url);
                  showToast(text("rss_url_copied", "RSS feed URL copied"));
                } catch {
                  showToast(url);
                }
              }}
            >
              🔗 {text("copy_station_rss", "Copy Station RSS")}
            </button>
          )}
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">{text("admin_tools", "Admin Tools")}</span>
        <div className="pill-row">
          <button
            id="auth-btn"
            type="button"
            className="btn btn-sm"
            onClick={() => {
              onClose();
              if (isAdmin) void logout();
              else setAuthDialogOpen(true);
            }}
          >
            {isAdmin ? `🔓 ${text("sign_out", "Sign Out")}` : `🔒 ${text("admin_sign_in", "Admin Sign In")}`}
          </button>
          {isAdmin && (
            <>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  onClose();
                  setNowPlayingDialogOpen(true);
                }}
              >
                🎧 {text("now_playing", "Now Playing")}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  onClose();
                  onOpenTranscripts();
                }}
              >
                📄 {text("transcripts", "Transcripts")}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  onClose();
                  onNavigate("sync");
                }}
              >
                ⚡ {text("sync_jobs", "Sync Jobs")}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  onClose();
                  onNavigate("admin-settings");
                }}
              >
                ⚙ {text("shared_settings", "Shared Settings")}
              </button>
            </>
          )}
        </div>
      </div>
    </AppDialog>
  );
};
