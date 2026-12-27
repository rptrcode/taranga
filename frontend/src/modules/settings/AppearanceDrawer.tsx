import React from "react";
import { AppDialog } from "../../core/AppDialog";
import type { CanvasMode } from "../../core/types";
import { useAuthStore } from "../auth/authStore";
import { FONT_SIZE_LABELS, normalizeThemeStyle, THEME_STYLES, useSettingsStore } from "./settingsStore";

interface AppearanceDrawerProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (mode: CanvasMode) => void;
  onOpenShortcuts: () => void;
  onOpenTranscripts: () => void;
}

export const AppearanceDrawer: React.FC<AppearanceDrawerProps> = ({
  open,
  onClose,
  onNavigate,
  onOpenShortcuts,
  onOpenTranscripts,
}) => {
  const settings = useSettingsStore((s) => s.settings);
  const lang = useSettingsStore((s) => s.lang);
  const setLocalOrSharedSetting = useSettingsStore((s) => s.setLocalOrSharedSetting);
  const stepZoom = useSettingsStore((s) => s.stepZoom);

  const isAdmin = useAuthStore((s) => s.authenticated);
  const listenerName = useAuthStore((s) => s.listenerName);
  const presenceCounts = useAuthStore((s) => s.presenceCounts);
  const logout = useAuthStore((s) => s.logout);
  const setAuthDialogOpen = useAuthStore((s) => s.setAuthDialogOpen);
  const setUsernameDialogOpen = useAuthStore((s) => s.setUsernameDialogOpen);
  const setNowPlayingDialogOpen = useAuthStore((s) => s.setNowPlayingDialogOpen);

  const activeListeners = presenceCounts.active_listeners ?? presenceCounts.total ?? 0;

  return (
    <AppDialog id="appearance-dialog" open={open} onClose={onClose}>
      <div className="dialog-header">
        <h2>Appearance &amp; Menu</h2>
        <button type="button" className="btn btn-sm" onClick={onClose}>
          Close
        </button>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">Theme Mode</span>
        <div className="pill-row">
          {(["dark", "light", "system"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              className={`btn btn-sm${settings.theme === mode ? " is-active" : ""}`}
              onClick={() => void setLocalOrSharedSetting("theme", mode, isAdmin)}
            >
              {mode === "dark" ? "🌙 Dark" : mode === "light" ? "☀ Light" : "💻 System"}
            </button>
          ))}
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">Theme Style</span>
        <div className="pill-row">
          {THEME_STYLES.map((t) => (
            <button
              key={t.id}
              type="button"
              className={`btn btn-sm${normalizeThemeStyle(settings.carousel_theme) === t.id ? " is-active" : ""}`}
              onClick={() => void setLocalOrSharedSetting("carousel_theme", t.id, isAdmin)}
            >
              <span className="theme-swatch" style={{ background: t.swatch }} aria-hidden="true" />
              <span>{t.label}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">Language &amp; Text Size</span>
        <div className="pill-row">
          <button
            type="button"
            className={`btn btn-sm${lang === "kn" ? " is-active" : ""}`}
            onClick={() => void setLocalOrSharedSetting("station_name_language", "kannada", isAdmin)}
          >
            ಕನ್ನಡ
          </button>
          <button
            type="button"
            className={`btn btn-sm${lang === "en" ? " is-active" : ""}`}
            onClick={() => void setLocalOrSharedSetting("station_name_language", "english", isAdmin)}
          >
            English
          </button>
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
        <span className="appearance-label">Listener &amp; Shortcuts</span>
        <div className="pill-row">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              onClose();
              setUsernameDialogOpen(true);
            }}
          >
            👤 {listenerName || "Set Listener Name"}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              onClose();
              onOpenShortcuts();
            }}
          >
            ⌨ Shortcuts (?)
          </button>
          {activeListeners > 0 && <span className="status-inline">🎧 {activeListeners} listening</span>}
        </div>
      </div>

      <div className="appearance-section">
        <span className="appearance-label">Admin Tools</span>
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
            {isAdmin ? "🔓 Sign Out" : "🔒 Admin Sign In"}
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
                🎧 Now Playing
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  onClose();
                  onOpenTranscripts();
                }}
              >
                📄 Transcripts
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  onClose();
                  onNavigate("sync");
                }}
              >
                ⚡ Sync Jobs
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  onClose();
                  onNavigate("admin-settings");
                }}
              >
                ⚙ Shared Settings
              </button>
            </>
          )}
        </div>
      </div>
    </AppDialog>
  );
};
