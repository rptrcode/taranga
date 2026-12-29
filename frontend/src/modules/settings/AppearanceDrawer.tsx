import React from "react";
import { AppDialog } from "../../core/AppDialog";
import type { CanvasMode } from "../../core/types";
import { useAuthStore } from "../auth/authStore";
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
        <div className="pill-row">
          <button
            id="lang-toggle"
            type="button"
            className="btn btn-sm"
            aria-label={`${languageLabel}: ${language === "kn" ? text("english", "English") : text("kannada", "Kannada")}`}
            title={text("switch_language", "Switch language")}
            onClick={onToggleLanguage}
          >
            {language === "kn" ? "EN" : "ಕನ್ನಡ"}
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
              <span>{t.label}</span>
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
        <span className="appearance-label">{text("listener_shortcuts", "Listener & Shortcuts")}</span>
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
            className="btn btn-sm"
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
