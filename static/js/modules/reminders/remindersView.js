/**
 * Pure DOM Humble View for the Program Reminders panel and Add/Edit Reminder modal.
 */

const WEEKDAYS = [
  { code: "MO", label: "Mon" },
  { code: "TU", label: "Tue" },
  { code: "WE", label: "Wed" },
  { code: "TH", label: "Thu" },
  { code: "FR", label: "Fri" },
  { code: "SA", label: "Sat" },
  { code: "SU", label: "Sun" },
];

const REPEAT_LABELS = {
  once: "Once",
  daily: "Daily",
  weekdays: "Weekdays (Mon–Fri)",
  weekends: "Weekends (Sat–Sun)",
  weekly: "Weekly (pick days)",
  monthly: "Monthly",
};

function formatRepeatSummary(item) {
  const type = String(item?.repeat_type || "once");
  let base = REPEAT_LABELS[type] || type;
  if (type === "weekly" && Array.isArray(item.repeat_days) && item.repeat_days.length) {
    base = `Weekly (${item.repeat_days.join(", ")})`;
  }
  if (item?.repeat_until) {
    base = `${base} · until ${item.repeat_until}`;
  }
  return base;
}

function formatLeadSummary(leadMinutes) {
  const mins = Number(leadMinutes || 0);
  if (mins <= 0) return "At start";
  if (mins === 60) return "1 hr before";
  return `${mins} min before`;
}

export class RemindersView {
  constructor(dom) {
    this.countEl = dom.countEl || null;
    this.panelEl = dom.panelEl || null;
    this.listEl = dom.listEl || null;
    this.feedUrlInput = dom.feedUrlInput || null;
    this.webcalLinkEl = dom.webcalLinkEl || null;
    this.copyFeedBtn = dom.copyFeedBtn || null;
    this.downloadAllIcsLink = dom.downloadAllIcsLink || null;
    this.addCustomBtn = dom.addCustomBtn || null;

    this.dialogEl = dom.dialogEl || null;
    this.dialogTitleEl = dom.dialogTitleEl || null;
    this.formEl = dom.formEl || null;
    this.idInput = dom.idInput || null;
    this.stationSelect = dom.stationSelect || null;
    this.stationNameInput = dom.stationNameInput || null;
    this.quickDatesEl = dom.quickDatesEl || null;
    this.programKnInput = dom.programKnInput || null;
    this.programEnInput = dom.programEnInput || null;
    this.programRomInput = dom.programRomInput || null;
    this.summaryEl = dom.summaryEl || null;
    this.titleInput = dom.titleInput || null;
    this.dateInput = dom.dateInput || null;
    this.timeInput = dom.timeInput || null;
    this.durationInput = dom.durationInput || null;
    this.repeatSelect = dom.repeatSelect || null;
    this.weekdaysRowEl = dom.weekdaysRowEl || null;
    this.weekdaysGroupEl = dom.weekdaysGroupEl || null;
    this.untilRowEl = dom.untilRowEl || null;
    this.untilInput = dom.untilInput || null;
    this.leadSelect = dom.leadSelect || null;
    this.notesInput = dom.notesInput || null;
    this.errorEl = dom.errorEl || null;
    this.submitBtn = dom.submitBtn || null;
    this.deleteBtn = dom.deleteBtn || null;
    this.exportRowEl = dom.exportRowEl || null;
    this.exportIcsLinkEl = dom.exportIcsLinkEl || null;
    this.exportGoogleLinkEl = dom.exportGoogleLinkEl || null;
  }

  renderCount(enabledCount) {
    if (this.countEl) {
      this.countEl.textContent = String(Number(enabledCount || 0));
    }
  }

  renderFeedUrls({ feedUrl = "", webcalUrl = "" } = {}) {
    if (this.feedUrlInput) {
      this.feedUrlInput.value = feedUrl || "";
    }
    if (this.webcalLinkEl) {
      this.webcalLinkEl.href = webcalUrl || feedUrl || "/feeds/reminders.ics";
    }
    if (this.downloadAllIcsLink) {
      this.downloadAllIcsLink.href = feedUrl || "/feeds/reminders.ics";
    }
  }

  renderConfigOptions(config = {}) {
    if (this.repeatSelect) {
      const types = Array.isArray(config.repeat_types) && config.repeat_types.length
        ? config.repeat_types
        : Object.keys(REPEAT_LABELS);
      const current = this.repeatSelect.value;
      const options = types.map((type) => new Option(REPEAT_LABELS[type] || type, type));
      this.repeatSelect.replaceChildren(...options);
      if (current && types.includes(current)) this.repeatSelect.value = current;
    }

    if (this.leadSelect) {
      const presets = Array.isArray(config.lead_minutes_presets) && config.lead_minutes_presets.length
        ? config.lead_minutes_presets
        : [0, 5, 10, 15, 30, 60];
      const current = this.leadSelect.value;
      const options = presets.map((mins) => new Option(formatLeadSummary(mins), String(mins)));
      this.leadSelect.replaceChildren(...options);
      if (current && presets.map(String).includes(current)) {
        this.leadSelect.value = current;
      } else if (config.default_lead_minutes !== undefined) {
        this.leadSelect.value = String(config.default_lead_minutes);
      }
    }

    if (this.weekdaysGroupEl && !this.weekdaysGroupEl.childElementCount) {
      const pills = WEEKDAYS.map(({ code, label }) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "reminder-day-pill";
        btn.dataset.weekday = code;
        btn.setAttribute("aria-pressed", "false");
        btn.textContent = label;
        return btn;
      });
      this.weekdaysGroupEl.replaceChildren(...pills);
    }
  }

  syncRepeatVisibility() {
    const type = this.repeatSelect?.value || "once";
    if (this.weekdaysRowEl) {
      this.weekdaysRowEl.hidden = type !== "weekly";
    }
    if (this.untilRowEl) {
      this.untilRowEl.hidden = type === "once";
    }
  }

  setSelectedWeekdays(days = []) {
    const selected = new Set((days || []).map((d) => String(d).toUpperCase()));
    if (!this.weekdaysGroupEl) return;
    for (const pill of this.weekdaysGroupEl.querySelectorAll(".reminder-day-pill")) {
      const active = selected.has(pill.dataset.weekday);
      pill.classList.toggle("is-active", active);
      pill.setAttribute("aria-pressed", String(active));
    }
  }

  getSelectedWeekdays() {
    if (!this.weekdaysGroupEl) return [];
    const selected = [];
    for (const pill of this.weekdaysGroupEl.querySelectorAll(".reminder-day-pill.is-active")) {
      if (pill.dataset.weekday) selected.push(pill.dataset.weekday);
    }
    return selected;
  }

  renderStationOptions(stations = [], { lang = "kn", selectedId = "" } = {}) {
    if (!this.stationSelect) return;
    const options = [];
    for (const st of stations) {
      const label = lang === "kn" ? st.name_kn || st.name || st.id : st.name || st.name_kn || st.id;
      options.push(new Option(label, st.id));
    }
    if (selectedId && !options.some((opt) => opt.value === selectedId)) {
      options.push(new Option(selectedId, selectedId));
    }
    this.stationSelect.replaceChildren(...options);
    if (selectedId) {
      this.stationSelect.value = selectedId;
    }
  }

  populateDialog(reminder = {}, { isEdit = false, config = {}, stations = [], lang = "kn" } = {}) {
    this.renderConfigOptions(config);
    this.renderStationOptions(stations, { lang, selectedId: reminder.station_id || "" });
    if (this.dialogTitleEl) {
      this.dialogTitleEl.textContent = isEdit ? "Edit Program Reminder" : "Set Program Reminder";
    }
    if (this.idInput) this.idInput.value = isEdit && reminder.id ? String(reminder.id) : "";
    if (this.stationNameInput) this.stationNameInput.value = reminder.station_name || "";
    if (this.programKnInput) this.programKnInput.value = reminder.program_kn || "";
    if (this.programEnInput) this.programEnInput.value = reminder.program_en || "";
    if (this.programRomInput) this.programRomInput.value = reminder.program_rom || "";

    const displayTitle =
      reminder.display_title ||
      reminder.program_kn ||
      reminder.program_en ||
      reminder.program_rom ||
      "";
    this._initialDisplayTitle = displayTitle.trim();
    if (this.titleInput) this.titleInput.value = displayTitle;
    if (this.summaryEl) {
      const stationText = reminder.station_name || reminder.station_id || "";
      this.summaryEl.textContent = stationText ? `${stationText} · ${reminder.slot_time || ""}` : "";
      this.summaryEl.hidden = !stationText;
    }
    if (this.dateInput) this.dateInput.value = reminder.schedule_date || "";
    if (this.timeInput) this.timeInput.value = reminder.slot_time || "";
    if (this.durationInput) {
      this.durationInput.value = String(
        reminder.duration_minutes || config.default_duration_minutes || 30,
      );
    }
    if (this.repeatSelect) {
      this.repeatSelect.value = reminder.repeat_type || "once";
    }
    this.setSelectedWeekdays(reminder.repeat_days || []);
    if (this.untilInput) this.untilInput.value = reminder.repeat_until || "";
    if (this.leadSelect) {
      const lead =
        reminder.lead_minutes !== undefined && reminder.lead_minutes !== null
          ? reminder.lead_minutes
          : (config.default_lead_minutes ?? 10);
      if (![...this.leadSelect.options].some((opt) => opt.value === String(lead))) {
        this.leadSelect.appendChild(new Option(formatLeadSummary(lead), String(lead)));
      }
      this.leadSelect.value = String(lead);
    }
    if (this.notesInput) this.notesInput.value = reminder.notes || "";
    if (this.deleteBtn) this.deleteBtn.hidden = !isEdit;
    if (this.submitBtn) this.submitBtn.textContent = isEdit ? "Update Reminder" : "Save Reminder";

    this.renderDialogExportLinks(isEdit ? reminder : null);
    this.setError("");
    this.syncRepeatVisibility();
  }

  renderDialogExportLinks(reminder) {
    if (!this.exportRowEl) return;
    if (!reminder || !reminder.id) {
      this.exportRowEl.hidden = true;
      return;
    }
    this.exportRowEl.hidden = false;
    if (this.exportIcsLinkEl) {
      this.exportIcsLinkEl.href = reminder.ics_url || `/api/reminders/${reminder.id}.ics`;
    }
    if (this.exportGoogleLinkEl) {
      this.exportGoogleLinkEl.href = reminder.google_calendar_url || "#";
    }
  }

  setError(message = "") {
    if (!this.errorEl) return;
    this.errorEl.textContent = message || "";
    this.errorEl.hidden = !message;
  }

  readDialogForm() {
    const rawTitle = (this.titleInput?.value || "").trim();
    const existingKn = (this.programKnInput?.value || "").trim();
    const existingEn = (this.programEnInput?.value || "").trim();
    const existingRom = (this.programRomInput?.value || "").trim();
    const titleChanged = rawTitle !== (this._initialDisplayTitle ?? "");
    const hasKannada = /[\u0C80-\u0CFF]/.test(rawTitle);
    let program_kn = existingKn;
    let program_en = existingEn;
    let program_rom = existingRom;
    if (titleChanged) {
      if (!rawTitle) {
        program_kn = "";
        program_en = "";
        program_rom = "";
      } else if (hasKannada) {
        program_kn = rawTitle;
        program_en = "";
        program_rom = "";
      } else {
        program_kn = "";
        program_en = rawTitle;
        program_rom = "";
      }
    }
    const selectedOpt = this.stationSelect?.selectedOptions?.[0];
    return {
      id: this.idInput?.value ? Number(this.idInput.value) : null,
      station_id: (this.stationSelect?.value || "").trim(),
      station_name: (selectedOpt?.textContent || this.stationNameInput?.value || "").trim(),
      program_kn,
      program_en,
      program_rom,
      schedule_date: (this.dateInput?.value || "").trim(),
      slot_time: (this.timeInput?.value || "").trim(),
      duration_minutes: Number(this.durationInput?.value || 30),
      repeat_type: (this.repeatSelect?.value || "once").trim(),
      repeat_days: this.getSelectedWeekdays(),
      repeat_until: (this.untilInput?.value || "").trim(),
      lead_minutes: Number(this.leadSelect?.value ?? 10),
      notes: (this.notesInput?.value || "").trim(),
    };
  }

  renderRemindersList(reminders = [], { getDisplayTitle, getStationLabel } = {}) {
    if (!this.listEl) return;
    if (!reminders.length) {
      const empty = document.createElement("p");
      empty.className = "status-text";
      empty.textContent = "No program reminders yet. Tap the bell icon on any schedule card to add a one-time or repeat reminder.";
      this.listEl.replaceChildren(empty);
      return;
    }

    const cards = reminders.map((item) => {
      const card = document.createElement("article");
      card.className = "reminder-item-card";
      card.dataset.reminderId = String(item.id);
      if (!item.enabled) card.classList.add("is-paused");

      const header = document.createElement("div");
      header.className = "reminder-item-header";

      const titleWrap = document.createElement("div");
      titleWrap.className = "reminder-item-titles";

      const titleEl = document.createElement("h4");
      titleEl.className = "reminder-item-title";
      titleEl.textContent =
        (getDisplayTitle ? getDisplayTitle(item) : "") ||
        item.program_kn ||
        item.program_en ||
        item.program_rom ||
        "Taranga Program";

      const metaEl = document.createElement("div");
      metaEl.className = "reminder-item-meta";
      const stationLabel =
        (getStationLabel ? getStationLabel(item.station_id) : "") ||
        item.station_name ||
        item.station_id;
      metaEl.textContent = `${stationLabel} · ${item.schedule_date} · ${item.slot_time} (${item.duration_minutes}m)`;

      titleWrap.append(titleEl, metaEl);

      const badges = document.createElement("div");
      badges.className = "reminder-item-badges";

      const repeatBadge = document.createElement("span");
      repeatBadge.className = `reminder-badge ${item.repeat_type === "once" ? "is-once" : "is-repeat"}`;
      repeatBadge.textContent = formatRepeatSummary(item);

      const leadBadge = document.createElement("span");
      leadBadge.className = "reminder-badge is-lead";
      leadBadge.textContent = formatLeadSummary(item.lead_minutes);

      badges.append(repeatBadge, leadBadge);
      header.append(titleWrap, badges);
      card.appendChild(header);

      if (item.notes) {
        const notesEl = document.createElement("p");
        notesEl.className = "reminder-item-notes";
        notesEl.textContent = item.notes;
        card.appendChild(notesEl);
      }

      const actions = document.createElement("div");
      actions.className = "reminder-item-actions";

      const toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = "btn btn-sm";
      toggleBtn.dataset.reminderAction = "toggle";
      toggleBtn.dataset.reminderId = String(item.id);
      toggleBtn.textContent = item.enabled ? "Pause" : "Resume";

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "btn btn-sm";
      editBtn.dataset.reminderAction = "edit";
      editBtn.dataset.reminderId = String(item.id);
      editBtn.textContent = "Edit";

      const icsLink = document.createElement("a");
      icsLink.className = "btn btn-sm btn-accent";
      icsLink.href = item.ics_url || `/api/reminders/${item.id}.ics`;
      icsLink.setAttribute("download", "");
      icsLink.textContent = "Add to Calendar (.ics)";

      const gcalLink = document.createElement("a");
      gcalLink.className = "btn btn-sm";
      gcalLink.href = item.google_calendar_url || "#";
      gcalLink.target = "_blank";
      gcalLink.rel = "noopener noreferrer";
      gcalLink.textContent = "Google Calendar";

      const deleteBtn = document.createElement("button");
      deleteBtn.type = "button";
      deleteBtn.className = "btn btn-sm btn-danger";
      deleteBtn.dataset.reminderAction = "delete";
      deleteBtn.dataset.reminderId = String(item.id);
      deleteBtn.textContent = "Delete";

      actions.append(icsLink, gcalLink, toggleBtn, editBtn, deleteBtn);
      card.appendChild(actions);
      return card;
    });

    this.listEl.replaceChildren(...cards);
  }
}
