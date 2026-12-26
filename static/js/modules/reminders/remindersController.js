/**
 * Controller for Taranga Program Reminders & Native Android Calendar Sync.
 */

import { showAppToast } from "../../core/deepLinks.js";
import { pickStrictLocalizedText } from "../../core/langFilter.js";
import { bindAnimatedDialog } from "../../core/uiMotion.js";
import { remindersApi } from "./remindersApi.js";

function getTodayIsoIst() {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const map = {};
  for (const part of parts) {
    if (part.type !== "literal") map[part.type] = part.value;
  }
  return `${map.year}-${map.month}-${map.day}`;
}

function getWeekdayCode(isoDate) {
  const codes = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];
  const match = typeof isoDate === "string" ? isoDate.match(/^(\d{4})-(\d{2})-(\d{2})$/) : null;
  if (!match) return "MO";
  const dt = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return codes[dt.getUTCDay()] || "MO";
}

function addDaysToIso(isoDate, deltaDays) {
  const match = typeof isoDate === "string" ? isoDate.match(/^(\d{4})-(\d{2})-(\d{2})$/) : null;
  if (!match) return isoDate;
  const dt = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  dt.setUTCDate(dt.getUTCDate() + deltaDays);
  const y = dt.getUTCFullYear();
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function resolveQuickDateIso(preset) {
  const today = getTodayIsoIst();
  if (preset === "today") return today;
  if (preset === "tomorrow") return addDaysToIso(today, 1);
  const match = today.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return today;
  const dow = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]))).getUTCDay(); // 0=Sun..6=Sat
  const targetDow = preset === "next-sun" ? 0 : preset === "next-sat" ? 6 : dow;
  const delta = (targetDow - dow + 7) % 7 || 7;
  return addDaysToIso(today, delta);
}

export class RemindersController {
  constructor(view, options = {}) {
    this.view = view;
    this.getLang = options.getLang || (() => "kn");
    this.getStations = options.getStations || (() => []);
    this.getStationLabel = options.getStationLabel || (() => "");
    this.getActiveStation = options.getActiveStation || (() => ({ id: "AIR_Mysuru", name: "" }));
    this.onChange = options.onChange || null;

    this.reminders = [];
    this.config = {};
    this.feedUrl = "/feeds/reminders.ics";
    this.webcalUrl = "/feeds/reminders.ics";
    this._dialogCtrl = null;
  }

  async init() {
    try {
      await this.refresh();
    } catch (err) {
      console.warn("Failed to load reminders:", err);
    }
  }

  async refresh() {
    const data = await remindersApi.list();
    this.reminders = Array.isArray(data?.reminders) ? data.reminders : [];
    this.config = data?.config && typeof data.config === "object" ? data.config : {};
    this.feedUrl = data?.feed_url || "/feeds/reminders.ics";
    this.webcalUrl = data?.webcal_url || this.feedUrl;
    this.render();
    this.onChange?.(this.reminders);
    return this.reminders;
  }

  render() {
    const enabledCount = this.reminders.filter((item) => item.enabled).length;
    this.view.renderCount(enabledCount);
    this.view.renderFeedUrls({ feedUrl: this.feedUrl, webcalUrl: this.webcalUrl });
    this.view.renderConfigOptions(this.config);
    const lang = this.getLang();
    this.view.renderRemindersList(this.reminders, {
      getDisplayTitle: (item) =>
        pickStrictLocalizedText(
          { kn: item.program_kn, en: item.program_en, rom: item.program_rom },
          lang,
        ) ||
        item.program_kn ||
        item.program_en ||
        item.program_rom ||
        "",
      getStationLabel: (stationId) => this.getStationLabel(stationId, lang),
    });
  }

  findReminderForSlot(stationId, slotTime, scheduleDate = "") {
    if (!stationId || !slotTime) return null;
    return (
      this.reminders.find((item) => {
        if (item.station_id !== stationId || item.slot_time !== slotTime) return false;
        if (item.repeat_type !== "once") return true;
        return !scheduleDate || item.schedule_date === scheduleDate;
      }) || null
    );
  }

  hasReminderForSlot(stationId, slotTime, scheduleDate = "") {
    const found = this.findReminderForSlot(stationId, slotTime, scheduleDate);
    return Boolean(found && found.enabled);
  }

  openForSlot(slotMeta) {
    if (!slotMeta) return;
    const existing = this.findReminderForSlot(slotMeta.stationId, slotMeta.time, slotMeta.date);
    if (existing) {
      this.openEditDialog(existing);
      return;
    }
    const startDate = slotMeta.date || getTodayIsoIst();
    const lang = this.getLang();
    const displayTitle =
      pickStrictLocalizedText(
        { kn: slotMeta.programKn, en: slotMeta.programEn, rom: slotMeta.programRom },
        lang,
      ) ||
      slotMeta.heading ||
      slotMeta.programKn ||
      slotMeta.programEn ||
      "";
    this.view.populateDialog(
      {
        station_id: slotMeta.stationId,
        station_name: slotMeta.stationName || this.getStationLabel(slotMeta.stationId, lang),
        program_kn: slotMeta.programKn || "",
        program_en: slotMeta.programEn || "",
        program_rom: slotMeta.programRom || "",
        display_title: displayTitle,
        schedule_date: startDate,
        slot_time: slotMeta.time || "07:00",
        duration_minutes: slotMeta.durationMinutes || this.config.default_duration_minutes || 30,
        repeat_type: slotMeta.defaultRepeatType || "once",
        repeat_days: [getWeekdayCode(startDate)],
        lead_minutes: this.config.default_lead_minutes ?? 10,
      },
      { isEdit: false, config: this.config, stations: this.getStations(), lang },
    );
    this._dialogCtrl?.open();
  }

  openCustomDialog({ stationId = "", repeatType = "once" } = {}) {
    const active = this.getActiveStation();
    const resolvedStationId = stationId || active?.id || this.getStations()[0]?.id || "AIR_Mysuru";
    const lang = this.getLang();
    const today = getTodayIsoIst();
    this.view.populateDialog(
      {
        station_id: resolvedStationId,
        station_name: this.getStationLabel(resolvedStationId, lang) || active?.name || resolvedStationId,
        schedule_date: today,
        slot_time: "21:30",
        duration_minutes: this.config.default_duration_minutes || 30,
        repeat_type: repeatType,
        repeat_days: [getWeekdayCode(today)],
        lead_minutes: this.config.default_lead_minutes ?? 10,
      },
      { isEdit: false, config: this.config, stations: this.getStations(), lang },
    );
    this._dialogCtrl?.open();
    setTimeout(() => this.view.titleInput?.focus(), 60);
  }

  openEditDialog(reminder) {
    if (!reminder) return;
    const lang = this.getLang();
    const displayTitle =
      pickStrictLocalizedText(
        { kn: reminder.program_kn, en: reminder.program_en, rom: reminder.program_rom },
        lang,
      ) ||
      reminder.program_kn ||
      reminder.program_en ||
      reminder.program_rom ||
      "";
    this.view.populateDialog(
      { ...reminder, display_title: displayTitle },
      { isEdit: true, config: this.config, stations: this.getStations(), lang },
    );
    this._dialogCtrl?.open();
  }

  async _handleSubmit(event) {
    event.preventDefault();
    const data = this.view.readDialogForm();
    if (!data.station_id) {
      this.view.setError("Station is required.");
      return;
    }
    if (!data.schedule_date || !data.slot_time) {
      this.view.setError("Date and start time are required.");
      return;
    }
    if (data.repeat_type === "weekly" && !data.repeat_days.length) {
      data.repeat_days = [getWeekdayCode(data.schedule_date)];
    }

    const payload = {
      station_id: data.station_id,
      station_name: data.station_name,
      program_kn: data.program_kn,
      program_en: data.program_en,
      program_rom: data.program_rom,
      schedule_date: data.schedule_date,
      slot_time: data.slot_time,
      duration_minutes: data.duration_minutes,
      repeat_type: data.repeat_type,
      repeat_days: data.repeat_days,
      repeat_until: data.repeat_until,
      lead_minutes: data.lead_minutes,
      notes: data.notes,
    };

    try {
      this.view.setError("");
      const res = data.id
        ? await remindersApi.update(data.id, payload)
        : await remindersApi.create(payload);
      await this.refresh();
      if (res?.reminder) {
        const lang = this.getLang();
        const savedTitle =
          pickStrictLocalizedText(
            { kn: res.reminder.program_kn, en: res.reminder.program_en, rom: res.reminder.program_rom },
            lang,
          ) ||
          res.reminder.program_kn ||
          res.reminder.program_en ||
          res.reminder.program_rom ||
          "";
        this.view.populateDialog(
          { ...res.reminder, display_title: savedTitle },
          { isEdit: true, config: this.config, stations: this.getStations(), lang },
        );
      }
      showAppToast(
        data.id
          ? "Reminder updated — tap Add to Calendar or sync feed"
          : "Reminder saved — tap Add to Calendar (.ics) or Google Calendar",
      );
    } catch (err) {
      this.view.setError(err?.message || "Failed to save reminder.");
    }
  }

  async _handleDelete(reminderId) {
    if (!reminderId) return;
    try {
      await remindersApi.remove(reminderId);
      await this.refresh();
      this._dialogCtrl?.close();
      showAppToast("Reminder deleted");
    } catch (err) {
      showAppToast(err?.message || "Failed to delete reminder");
    }
  }

  async _handleToggle(reminderId) {
    const item = this.reminders.find((r) => r.id === Number(reminderId));
    if (!item) return;
    try {
      await remindersApi.update(item.id, { enabled: !item.enabled });
      await this.refresh();
      showAppToast(item.enabled ? "Reminder paused" : "Reminder resumed");
    } catch (err) {
      showAppToast(err?.message || "Failed to update reminder");
    }
  }

  async _handleCopyFeedUrl() {
    const url = this.feedUrl || `${window.location.origin}/feeds/reminders.ics`;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(url);
        showAppToast("Calendar feed URL copied");
        return;
      }
    } catch {
      // Fallback below
    }
    if (this.view.feedUrlInput) {
      this.view.feedUrlInput.select();
      document.execCommand?.("copy");
      showAppToast("Calendar feed URL copied");
    }
  }

  bindEvents(dom = {}) {
    this._dialogCtrl = bindAnimatedDialog(this.view.dialogEl, {
      closeTriggerEl: dom.dialogCloseBtn || null,
    });

    this.view.formEl?.addEventListener("submit", (event) => this._handleSubmit(event));
    this.view.repeatSelect?.addEventListener("change", () => this.view.syncRepeatVisibility());
    this.view.quickDatesEl?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-quick-date]");
      if (!btn || !this.view.dateInput) return;
      const iso = resolveQuickDateIso(btn.dataset.quickDate);
      this.view.dateInput.value = iso;
      this.view.setSelectedWeekdays([getWeekdayCode(iso)]);
    });
    this.view.weekdaysGroupEl?.addEventListener("click", (event) => {
      const pill = event.target.closest(".reminder-day-pill");
      if (!pill) return;
      const next = !pill.classList.contains("is-active");
      pill.classList.toggle("is-active", next);
      pill.setAttribute("aria-pressed", String(next));
    });
    this.view.deleteBtn?.addEventListener("click", () => {
      const id = Number(this.view.idInput?.value || 0);
      if (id) this._handleDelete(id);
    });
    this.view.copyFeedBtn?.addEventListener("click", () => this._handleCopyFeedUrl());
    this.view.addCustomBtn?.addEventListener("click", () => this.openCustomDialog());

    this.view.listEl?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-reminder-action]");
      if (!btn) return;
      const action = btn.dataset.reminderAction;
      const id = Number(btn.dataset.reminderId || 0);
      if (!id) return;
      if (action === "edit") {
        const item = this.reminders.find((r) => r.id === id);
        if (item) this.openEditDialog(item);
      } else if (action === "delete") {
        this._handleDelete(id);
      } else if (action === "toggle") {
        this._handleToggle(id);
      }
    });
  }
}
