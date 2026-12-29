import React, { useEffect, useState } from "react";
import { AppDialog } from "../../core/AppDialog";
import { getTodayIstIso } from "../../core/dateFormat";
import { pickStrictStationLabel } from "../../core/langFilter";
import { useToastStore } from "../../core/toastStore";
import { translateUi } from "../../core/uiHelpers";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { type ReminderDraft, useRemindersStore } from "./remindersStore";

const WEEKDAY_CODES = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"] as const;

export const RemindersPanel: React.FC = () => {
  const items = useRemindersStore((s) => s.items);
  const loading = useRemindersStore((s) => s.loading);
  const load = useRemindersStore((s) => s.load);
  const openModal = useRemindersStore((s) => s.openModal);
  const deleteReminder = useRemindersStore((s) => s.deleteReminder);

  const uiStrings = useSchedulesStore((s) => s.uiStrings);
  const activeStationId = useSchedulesStore((s) => s.activeStationId);
  const stations = useSchedulesStore((s) => s.stations);
  const lang = useSettingsStore((s) => s.lang);
  const showToast = useToastStore((s) => s.showToast);
  const [syncOpen, setSyncOpen] = useState(false);

  useEffect(() => {
    void load();
  }, [load]);

  const origin = typeof window !== "undefined" ? window.location.origin : "";
  const feedHttpUrl = `${origin}/feeds/reminders.ics`;
  const webcalUrl = feedHttpUrl.replace(/^https?:/, "webcal:");

  return (
    <section id="reminders-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>{translateUi(uiStrings, "reminders_title", lang, "Program Reminders")}</h2>
        <div className="dialog-actions">
          <button
            type="button"
            className={`btn btn-sm${syncOpen ? " is-active" : ""}`}
            aria-expanded={syncOpen}
            onClick={() => setSyncOpen((v) => !v)}
          >
            {translateUi(uiStrings, "calendar_sync", lang, "Calendar Sync")} {syncOpen ? "▴" : "▾"}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() =>
              openModal({
                station_id: activeStationId || stations[0]?.id || "",
                title: "",
                schedule_date: getTodayIstIso(),
                slot_time: "08:00",
                duration_minutes: 30,
                repeat_type: "once",
                repeat_weekdays: [],
                repeat_until: "",
                lead_minutes: 10,
                notes: "",
              })
            }
          >
            + {translateUi(uiStrings, "add_reminder", lang, "Add Reminder")}
          </button>
        </div>
      </div>

      {syncOpen && (
        <div className="reminder-sync-card">
          <div className="reminder-sync-head">
            <strong>{translateUi(uiStrings, "android_calendar_sync", lang, "Sync to Native Android Calendar")}</strong>
            <p className="reminder-sync-desc">
              Subscribe once via ICSx⁵ or Google Calendar, or tap Add to Calendar (.ics) on any reminder below.
            </p>
          </div>
          <div className="reminder-sync-controls">
            <input type="text" className="control reminder-feed-input" readOnly value={feedHttpUrl} aria-label="Calendar feed URL" />
            <button
              type="button"
              className="btn"
              onClick={() => {
                void navigator.clipboard?.writeText(feedHttpUrl);
                showToast("Feed URL copied");
              }}
            >
              Copy URL
            </button>
            <a className="btn btn-primary" href={webcalUrl}>
              Subscribe (webcal://)
            </a>
            <a className="btn" href="/feeds/reminders.ics" download="taranga-reminders.ics">
              Download All (.ics)
            </a>
          </div>
        </div>
      )}

      {loading && <p className="status-inline">Loading reminders…</p>}
      <div id="reminders-list" className="reminders-list">
        {!items.length && !loading && (
          <p className="sync-empty-state">No reminders scheduled yet. Tap &ldquo;+ Add Reminder&rdquo; to create one.</p>
        )}
        {items.map((rem) => {
          const remTitle =
            (lang === "kn" ? rem.program_kn || rem.program_en : rem.program_en || rem.program_kn) ||
            rem.title ||
            rem.slot_time;
          const repeatLabel =
            rem.repeat_type === "custom_weekdays" && (rem.repeat_days?.length || rem.repeat_weekdays?.length)
              ? `Custom (${(rem.repeat_days || rem.repeat_weekdays || []).join(", ")})`
              : rem.repeat_type.replace(/_/g, " ");
          return (
            <article key={rem.id} className="reminder-item-card">
              <div className="sync-job-main">
                <div className="sync-job-title-row">
                  <strong>{remTitle}</strong>
                  <span className="slot-time-badge">
                    {rem.schedule_date} · {rem.slot_time} IST
                  </span>
                </div>
                <div className="sync-chip-list">
                  <span className="sync-mini-chip">{rem.station_name || rem.station_id}</span>
                  <span className="sync-mini-chip">{repeatLabel}</span>
                  <span className="sync-mini-chip">
                    {rem.lead_minutes === 0 ? "Alert at start" : `Alert ${rem.lead_minutes}m before`}
                  </span>
                  {rem.duration_minutes > 0 && <span className="sync-mini-chip">{rem.duration_minutes}m</span>}
                </div>
                {rem.notes && <p className="sync-job-summary">{rem.notes}</p>}
              </div>
              <div className="dialog-actions">
                <a className="btn btn-sm" href={rem.ics_url || `/feeds/reminders/${rem.id}.ics`} download>
                  .ics
                </a>
                {rem.google_calendar_url && (
                  <a className="btn btn-sm" href={rem.google_calendar_url} target="_blank" rel="noopener noreferrer">
                    Google Cal
                  </a>
                )}
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() =>
                    openModal({
                      id: rem.id,
                      station_id: rem.station_id,
                      station_name: rem.station_name,
                      title: remTitle,
                      program_kn: rem.program_kn,
                      program_en: rem.program_en,
                      program_rom: rem.program_rom,
                      schedule_date: rem.schedule_date,
                      slot_time: rem.slot_time,
                      duration_minutes: rem.duration_minutes,
                      repeat_type: rem.repeat_type,
                      repeat_weekdays: rem.repeat_days || rem.repeat_weekdays || [],
                      repeat_until: rem.repeat_until || "",
                      lead_minutes: rem.lead_minutes,
                      notes: rem.notes || "",
                    })
                  }
                >
                  Edit
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  aria-label="Delete reminder"
                  onClick={() => void deleteReminder(rem.id)}
                >
                  ✕
                </button>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
};

export const ReminderDialog: React.FC = () => {
  const open = useRemindersStore((s) => s.dialogOpen);
  const draft = useRemindersStore((s) => s.draft);
  const lastSaved = useRemindersStore((s) => s.lastSaved);
  const closeModal = useRemindersStore((s) => s.closeModal);
  const saveReminder = useRemindersStore((s) => s.saveReminder);
  const deleteReminder = useRemindersStore((s) => s.deleteReminder);
  const stations = useSchedulesStore((s) => s.stations);
  const lang = useSettingsStore((s) => s.lang);
  const showToast = useToastStore((s) => s.showToast);

  const [form, setForm] = useState<ReminderDraft | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setForm(draft);
    setError("");
  }, [draft]);

  const update = (patch: Partial<ReminderDraft>) => setForm((f) => (f ? { ...f, ...patch } : f));

  return (
    <AppDialog id="reminder-dialog" className="reminder-dialog" open={open && Boolean(form)} onClose={closeModal}>
      {form && (
        <>
          <div className="dialog-header">
            <h2>{form.id ? "Edit Program Reminder" : "Set Program Reminder"}</h2>
            <button type="button" className="btn" onClick={closeModal}>
              Close
            </button>
          </div>
      <form
        className="dialog-form reminder-form"
        onSubmit={async (e) => {
          e.preventDefault();
          try {
            await saveReminder(form);
            showToast("Reminder saved");
          } catch (err) {
            setError(err instanceof Error ? err.message : "Failed to save reminder");
          }
        }}
      >
        <div className="reminder-field">
          <label htmlFor="reminder-station-select">Station</label>
          <select
            id="reminder-station-select"
            className="control"
            value={form.station_id}
            onChange={(e) => update({ station_id: e.target.value })}
            required
          >
            {stations.map((st) => (
              <option key={st.id} value={st.id}>
                {pickStrictStationLabel(st, lang)}
              </option>
            ))}
          </select>
        </div>

        <label htmlFor="reminder-title-input">Program Title</label>
        <input
          id="reminder-title-input"
          type="text"
          className="control"
          value={form.title}
          onChange={(e) => update({ title: e.target.value })}
          required
        />

        <div className="reminder-form-grid">
          <div className="reminder-field">
            <label htmlFor="reminder-date-input">Date</label>
            <input
              id="reminder-date-input"
              type="date"
              className="control"
              value={form.schedule_date}
              onChange={(e) => update({ schedule_date: e.target.value })}
              required
            />
          </div>
          <div className="reminder-field">
            <label htmlFor="reminder-time-input">Time (IST)</label>
            <input
              id="reminder-time-input"
              type="time"
              className="control"
              value={form.slot_time}
              onChange={(e) => update({ slot_time: e.target.value })}
              required
            />
          </div>
          <div className="reminder-field">
            <label htmlFor="reminder-duration-input">Duration (min)</label>
            <input
              id="reminder-duration-input"
              type="number"
              className="control"
              min={5}
              max={240}
              step={5}
              value={form.duration_minutes}
              onChange={(e) => update({ duration_minutes: Number(e.target.value) })}
              required
            />
          </div>
        </div>

        <div className="reminder-form-grid">
          <div className="reminder-field">
            <label htmlFor="reminder-repeat-select">Repeat</label>
            <select
              id="reminder-repeat-select"
              className="control"
              value={form.repeat_type}
              onChange={(e) => update({ repeat_type: e.target.value })}
            >
              <option value="once">Once</option>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="weekdays">Weekdays</option>
              <option value="custom_weekdays">Custom Days</option>
            </select>
          </div>
          <div className="reminder-field">
            <label htmlFor="reminder-lead-select">Alert Before</label>
            <select
              id="reminder-lead-select"
              className="control"
              value={form.lead_minutes}
              onChange={(e) => update({ lead_minutes: Number(e.target.value) })}
            >
              {[0, 5, 10, 15, 30, 60].map((m) => (
                <option key={m} value={m}>
                  {m === 0 ? "At start" : `${m} min before`}
                </option>
              ))}
            </select>
          </div>
        </div>

        {form.repeat_type === "custom_weekdays" && (
          <div className="reminder-field">
            <label>Repeat on Days</label>
            <div className="reminder-weekdays-group">
              {WEEKDAY_CODES.map((code) => {
                const active = form.repeat_weekdays.includes(code);
                return (
                  <button
                    key={code}
                    type="button"
                    className={`btn btn-sm${active ? " btn-primary" : ""}`}
                    onClick={() =>
                      update({
                        repeat_weekdays: active
                          ? form.repeat_weekdays.filter((d) => d !== code)
                          : [...form.repeat_weekdays, code],
                      })
                    }
                  >
                    {code}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <label htmlFor="reminder-notes-input">Notes (optional)</label>
        <input
          id="reminder-notes-input"
          type="text"
          className="control"
          maxLength={500}
          value={form.notes}
          onChange={(e) => update({ notes: e.target.value })}
        />

        {error && <p className="error-text">{error}</p>}

        <div className="dialog-actions">
          {form.id && (
            <button type="button" className="btn btn-danger" onClick={() => void deleteReminder(form.id!)}>
              Delete
            </button>
          )}
          <button type="submit" className="btn btn-primary">
            Save Reminder
          </button>
        </div>

        {lastSaved && (
          <div className="reminder-export-row">
            <a className="btn btn-sm btn-primary" href={lastSaved.ics_url || `/feeds/reminders/${lastSaved.id}.ics`} download>
              Add to Calendar (.ics)
            </a>
            {lastSaved.google_calendar_url && (
              <a className="btn btn-sm" href={lastSaved.google_calendar_url} target="_blank" rel="noopener noreferrer">
                Open in Google Calendar
              </a>
            )}
          </div>
        )}
      </form>
        </>
      )}
    </AppDialog>
  );
};
