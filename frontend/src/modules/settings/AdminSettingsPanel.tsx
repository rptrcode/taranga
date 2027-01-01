import React, { useEffect, useState } from "react";
import { useToastStore } from "../../core/toastStore";
import type { SettingsMap } from "../../core/types";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { normalizeThemeStyle, THEME_STYLES, useSettingsStore } from "./settingsStore";

export const AdminSettingsPanel: React.FC = () => {
  const settings = useSettingsStore((s) => s.settings);
  const saveAdminSettings = useSettingsStore((s) => s.saveAdminSettings);
  const resetAdminSettings = useSettingsStore((s) => s.resetAdminSettings);
  const stations = useSchedulesStore((s) => s.stations);
  const showToast = useToastStore((s) => s.showToast);

  const [form, setForm] = useState<SettingsMap>(settings);
  const [status, setStatus] = useState("");

  useEffect(() => {
    setForm(settings);
  }, [settings]);

  const setField = (key: keyof SettingsMap, value: unknown) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  return (
    <section id="admin-settings-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <div>
          <h2>⚙ Shared App Settings (Admin)</h2>
          <p className="panel-subtitle">
            Defaults synced across all listeners unless overridden locally in Appearance &amp; Menu.
          </p>
        </div>
        <div className="dialog-actions">
          <button
            type="button"
            className="btn btn-sm"
            onClick={async () => {
              await resetAdminSettings();
              setStatus("Settings reset to YAML defaults.");
              showToast("Settings reset to defaults");
            }}
          >
            ↺ Reset to Defaults
          </button>
        </div>
      </div>
      {status && (
        <div className="app-banner is-info sync-banner" role="status">
          <span>{status}</span>
          <button type="button" className="app-banner-close" aria-label="Dismiss settings notice" onClick={() => setStatus("")}>×</button>
        </div>
      )}
      <form
        className="admin-settings-form"
        onSubmit={async (e) => {
          e.preventDefault();
          try {
            await saveAdminSettings(form);
            setStatus("Shared settings saved.");
            showToast("Shared settings saved");
          } catch (err) {
            setStatus(err instanceof Error ? err.message : "Failed to save settings");
          }
        }}
      >
        <div className="admin-settings-section">
          <h3>Appearance &amp; Typography</h3>
          <div className="admin-settings-grid">
            <label className="admin-setting-field">
              <span>Theme</span>
              <select
                className="control"
                value={String(form.theme || "dark")}
                onChange={(e) => setField("theme", e.target.value)}
              >
                <option value="dark">Dark</option>
                <option value="light">Light</option>
                <option value="system">System</option>
              </select>
            </label>
            <label className="admin-setting-field">
              <span>Default Language</span>
              <select
                className="control"
                value={String(form.station_name_language || "kannada")}
                onChange={(e) => setField("station_name_language", e.target.value)}
              >
                <option value="kannada">ಕನ್ನಡ (Kannada)</option>
                <option value="english">English</option>
              </select>
            </label>
            <label className="admin-setting-field">
              <span>Theme Style</span>
              <select
                className="control"
                value={normalizeThemeStyle(form.carousel_theme)}
                onChange={(e) => setField("carousel_theme", e.target.value)}
              >
                {THEME_STYLES.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="admin-setting-field">
              <span>Default Station</span>
              <select
                className="control"
                value={String(form.default_station || "")}
                onChange={(e) => setField("default_station", e.target.value)}
              >
                {stations.map((st) => (
                  <option key={st.id} value={st.id}>
                    {st.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        <div className="admin-settings-section">
          <h3>Audio, Playback &amp; Live Chime</h3>
          <div className="admin-settings-grid">
            <label className="admin-setting-field">
              <span>Seek Step (seconds)</span>
              <input
                type="number"
                className="control"
                min={1}
                max={600}
                value={Number(form.player_seek_step_seconds || 15)}
                onChange={(e) => setField("player_seek_step_seconds", Number(e.target.value))}
              />
            </label>
            <label className="admin-setting-field">
              <span>Sleep Timer Presets (min, CSV)</span>
              <input
                type="text"
                className="control"
                value={String(form.sleep_timer_presets_minutes || "30,60,90")}
                onChange={(e) => setField("sleep_timer_presets_minutes", e.target.value)}
              />
            </label>
            <label className="admin-setting-field">
              <span>Speed Presets (CSV)</span>
              <input
                type="text"
                className="control"
                value={String(form.playback_speed_presets || "0.8,0.9,1,1.15,1.25,1.5")}
                onChange={(e) => setField("playback_speed_presets", e.target.value)}
              />
            </label>
            <label className="admin-setting-field">
              <span>Live Switch Chime Tune</span>
              <select
                className="control"
                value={String(form.live_switch_tone_tune || "akashvani")}
                onChange={(e) => setField("live_switch_tone_tune", e.target.value)}
              >
                {["akashvani", "railway", "railway4", "airport", "dingdong", "rising", "off"].map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        <div className="admin-settings-actions">
          <button type="submit" className="btn btn-primary">
            Save Shared Settings
          </button>
        </div>
      </form>
    </section>
  );
};
