/**
 * Pure DOM view for station switcher, Carousel schedule layout, and Admin Transcripts browser.
 */

import { buildInlineCardPlayer, updateInlineCardPlayer } from "../../core/inlineCardPlayer.js";
import {
  buildCardTextToggle,
  getActiveCardTextLimits,
  setTruncatedText,
} from "../../core/textLimit.js";

export const TRANSCRIPT_VARIANTS = {
  kn: { heading: "Clean Kannada", language: "kn" },
  en: { heading: "English", language: "en" },
  raw_kn: { heading: "Vaani Medium (Raw Kannada)", language: "kn" },
};

function buildFavoriteStarButton(isFavorited) {
  const favBtn = document.createElement("button");
  favBtn.type = "button";
  favBtn.className = "card-fav-star";
  favBtn.dataset.rowAction = "favorite";
  favBtn.setAttribute("aria-pressed", String(Boolean(isFavorited)));
  favBtn.setAttribute("aria-label", isFavorited ? "Remove from favorites" : "Add to favorites");
  favBtn.title = isFavorited ? "Remove from favorites" : "Add to favorites";
  favBtn.textContent = isFavorited ? "★" : "☆";
  return favBtn;
}

function buildReminderBellButton(hasReminder = false, label = "Set reminder") {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "card-reminder-btn";
  if (hasReminder) btn.classList.add("is-active");
  btn.dataset.rowAction = "reminder";
  btn.setAttribute("aria-pressed", String(Boolean(hasReminder)));
  btn.setAttribute("aria-label", label);
  btn.title = label;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "card-reminder-icon");
  svg.setAttribute("fill", hasReminder ? "currentColor" : "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  const path1 = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path1.setAttribute("d", "M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9");
  const path2 = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path2.setAttribute("d", "M13.73 21a2 2 0 0 1-3.46 0");
  svg.append(path1, path2);
  btn.appendChild(svg);
  return btn;
}

function buildShareLinkButton(label = "Share link") {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "card-share-btn";
  btn.dataset.rowAction = "share";
  btn.setAttribute("aria-label", label);
  btn.title = label;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "card-share-icon");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  const path1 = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path1.setAttribute("d", "M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71");
  const path2 = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path2.setAttribute("d", "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71");
  svg.append(path1, path2);
  btn.appendChild(svg);
  return btn;
}

function normalizeTagCompare(text) {
  return String(text || "").trim().toLowerCase().replace(/\s+/g, " ");
}

function buildRowMetaBar(row) {
  const rawTags = Array.isArray(row.displayTags)
    ? row.displayTags
    : (row.tags || []).map((tag) => ({ canonical: tag, label: tag }));
  const headingNorm = normalizeTagCompare(row.knHeading || row.enHeading || "");
  const tagsToRender = row.isAdmin
    ? rawTags
    : rawTags.filter((tagItem) => {
        const labelNorm = normalizeTagCompare(typeof tagItem === "string" ? tagItem : tagItem.label);
        const canonicalNorm = normalizeTagCompare(typeof tagItem === "string" ? tagItem : tagItem.canonical);
        return labelNorm && labelNorm !== headingNorm && canonicalNorm !== headingNorm;
      });
  if (!tagsToRender.length && !row.isAdmin) return null;

  const bar = document.createElement("div");
  bar.className = "row-meta-bar";

  for (const tagItem of tagsToRender) {
    const canonicalTag = typeof tagItem === "string" ? tagItem : tagItem.canonical;
    const tagLabel = typeof tagItem === "string" ? tagItem : tagItem.label;
    const badge = document.createElement("span");
    badge.className = "tag-badge";

    const labelBtn = document.createElement("button");
    labelBtn.type = "button";
    labelBtn.className = "tag-filter-inline";
    labelBtn.dataset.rowAction = "filter-tag";
    labelBtn.dataset.tagName = canonicalTag;
    labelBtn.textContent = tagLabel;
    badge.appendChild(labelBtn);

    if (row.isAdmin) {
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "tag-remove-btn";
      delBtn.dataset.rowAction = "remove-tag";
      delBtn.dataset.tagName = canonicalTag;
      delBtn.setAttribute("aria-label", `Remove tag ${tagLabel}`);
      delBtn.textContent = "×";
      badge.appendChild(delBtn);
    }
    bar.appendChild(badge);
  }

  if (row.isAdmin) {
    const addTagBtn = document.createElement("button");
    addTagBtn.type = "button";
    addTagBtn.className = "row-action-btn row-add-tag-btn";
    addTagBtn.dataset.rowAction = "add-tag";
    addTagBtn.textContent = "+ Tag";
    bar.appendChild(addTagBtn);
  }

  return bar;
}

export class SchedulesView {
  /**
   * @param {{
   *   stationsEl?: HTMLElement | null,
   *   dateSelectEl?: HTMLSelectElement | null,
   *   timeSelectEl?: HTMLSelectElement | null,
   *   scheduleBodyEl?: HTMLElement | null,
   *   layoutToggleBtn?: HTMLButtonElement | null,
   *   transcriptDialogEl?: HTMLElement | null,
   *   transcriptDateEl?: HTMLSelectElement | null,
   *   transcriptTypeEl?: HTMLSelectElement | null,
   *   transcriptSourceEl?: HTMLSelectElement | null,
   *   transcriptVersionEl?: HTMLSelectElement | null,
   *   transcriptStatusEl?: HTMLElement | null,
   *   transcriptTextEl?: HTMLElement | null,
   * }} [elements]
   */
  constructor(elements = {}) {
    this.stationsEl = elements.stationsEl || null;
    this.cityTriggerBtnEl = elements.cityTriggerBtnEl || null;
    this.cityTriggerIconEl = elements.cityTriggerIconEl || null;
    this.cityTriggerLabelEl = elements.cityTriggerLabelEl || null;
    this.dateSelectEl = elements.dateSelectEl || null;
    this.datePickerBtnEl = elements.datePickerBtnEl || null;
    this.datePickerLabelEl = elements.datePickerLabelEl || null;
    this.datePickerDayNumEl = elements.datePickerDayNumEl || null;
    this.datePickerTodayBtn = elements.datePickerTodayBtn || null;
    this.datePickerMonthLabelEl = elements.datePickerMonthLabelEl || null;
    this.datePickerWeekdaysEl = elements.datePickerWeekdaysEl || null;
    this.datePickerGridEl = elements.datePickerGridEl || null;
    this.datePickerStatusEl = elements.datePickerStatusEl || null;
    this.datePickerPrevBtn = elements.datePickerPrevBtn || null;
    this.datePickerNextBtn = elements.datePickerNextBtn || null;
    this.timePickerBtnEl = elements.timePickerBtnEl || null;
    this.timePickerLabelEl = elements.timePickerLabelEl || null;
    this.timePickerPresetsEl = elements.timePickerPresetsEl || null;
    this.timePickerGridEl = elements.timePickerGridEl || null;
    this.timePickerStatusEl = elements.timePickerStatusEl || null;
    this.timeRangeStartEl = elements.timeRangeStartEl || null;
    this.timeRangeEndEl = elements.timeRangeEndEl || null;
    this.timeRangeAllStationsEl = elements.timeRangeAllStationsEl || null;
    this.scheduleBodyEl = elements.scheduleBodyEl || null;
    this.transcriptDialogEl = elements.transcriptDialogEl || null;
    this.transcriptDateEl = elements.transcriptDateEl || null;
    this.transcriptTypeEl = elements.transcriptTypeEl || null;
    this.transcriptSourceEl = elements.transcriptSourceEl || null;
    this.transcriptVersionEl = elements.transcriptVersionEl || null;
    this.transcriptStatusEl = elements.transcriptStatusEl || null;
    this.transcriptTextEl = elements.transcriptTextEl || null;
  }

  renderStations(stations, activeStationId, lang = "kn") {
    if (!this.stationsEl) return;
    const buttons = stations.map((station) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "station-btn";
      btn.dataset.stationId = station.id;
      const isActive = station.id === activeStationId;
      btn.classList.toggle("is-active", isActive);
      btn.setAttribute("aria-pressed", String(isActive));

      const labelText =
        station.displayLabel !== undefined
          ? station.displayLabel
          : (lang === "kn" ? station.name_kn || station.name : station.name || station.name_kn) || station.id;
      btn.title = labelText;
      btn.setAttribute("aria-label", labelText);

      if (station.icon_svg) {
        const icon = document.createElement("span");
        icon.className = "station-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.style.setProperty("--station-icon", `url("${station.icon_svg}")`);
        btn.appendChild(icon);
      }

      const label = document.createElement("span");
      label.className = "station-label";
      label.textContent = labelText;
      btn.appendChild(label);
      return btn;
    });
    this.stationsEl.replaceChildren(...buttons);

    const activeStation = stations.find((s) => s.id === activeStationId) || stations[0] || null;
    if (activeStation) {
      const activeLabel =
        activeStation.displayLabel !== undefined
          ? activeStation.displayLabel
          : (lang === "kn"
              ? activeStation.name_kn || activeStation.name
              : activeStation.name || activeStation.name_kn) || activeStation.id;
      const triggerText =
        activeStation.triggerInitial !== undefined
          ? activeStation.triggerInitial
          : activeLabel;
      if (this.cityTriggerLabelEl) this.cityTriggerLabelEl.textContent = triggerText;
      if (this.cityTriggerBtnEl && activeLabel) {
        this.cityTriggerBtnEl.title = activeLabel;
        this.cityTriggerBtnEl.setAttribute("aria-label", activeLabel);
      }
      if (this.cityTriggerIconEl) {
        if (activeStation.icon_svg) {
          this.cityTriggerIconEl.style.setProperty("--station-icon", `url("${activeStation.icon_svg}")`);
          this.cityTriggerIconEl.hidden = false;
        } else {
          this.cityTriggerIconEl.hidden = true;
        }
      }
    }
  }

  renderDates(dates, activeDate, { activeDateLabel = "", activeMonthLabel = "", unavailableLabel = "" } = {}) {
    if (this.dateSelectEl) {
      const options = [];
      if (!activeDate && unavailableLabel) {
        const placeholder = new Option(unavailableLabel, "", true, true);
        placeholder.disabled = true;
        options.push(placeholder);
      }
      for (const entry of dates) {
        const value = typeof entry === "string" ? entry : entry.value;
        const label = typeof entry === "string" ? entry : entry.label || entry.value;
        options.push(new Option(label, value, value === activeDate, value === activeDate));
      }
      this.dateSelectEl.replaceChildren(...options);
      if (activeDate) this.dateSelectEl.value = activeDate;
    }
    this.renderDateTrigger(activeDate, { activeDateLabel, activeMonthLabel, unavailableLabel });
  }

  renderDateTrigger(activeDate, { activeDateLabel = "", activeMonthLabel = "", unavailableLabel = "" } = {}) {
    const dayMatch = typeof activeDate === "string" ? activeDate.match(/^\d{4}-\d{2}-(\d{2})$/) : null;
    const dayNum = dayMatch ? String(Number(dayMatch[1])) : "–";
    if (this.datePickerDayNumEl) {
      this.datePickerDayNumEl.textContent = dayNum;
    }
    if (this.datePickerLabelEl) {
      this.datePickerLabelEl.textContent = activeMonthLabel || activeDateLabel || unavailableLabel || "";
    }
    if (this.datePickerBtnEl) {
      const tip = activeDate ? `Schedule date: ${activeDateLabel || activeDate}` : unavailableLabel || "Pick schedule date";
      this.datePickerBtnEl.title = tip;
      this.datePickerBtnEl.setAttribute("aria-label", tip);
    }
  }

  renderDateCalendar({
    year,
    month,
    monthLabel = "",
    weekdayLabels = null,
    availableDates = [],
    activeDate = null,
    todayDate = null,
    playingDate = null,
    canPrevMonth = false,
    canNextMonth = false,
    statusMessage = "",
    formatDayLabel = null,
  }) {
    if (this.datePickerMonthLabelEl) {
      if (monthLabel) {
        this.datePickerMonthLabelEl.textContent = monthLabel;
      } else {
        const monthDate = new Date(Date.UTC(year, month, 1));
        this.datePickerMonthLabelEl.textContent = new Intl.DateTimeFormat("en-GB", {
          month: "long",
          year: "numeric",
          timeZone: "UTC",
        }).format(monthDate);
      }
    }
    if (this.datePickerWeekdaysEl && Array.isArray(weekdayLabels) && weekdayLabels.length === 7) {
      this.datePickerWeekdaysEl.replaceChildren(
        ...weekdayLabels.map((label) => {
          const span = document.createElement("span");
          span.textContent = label;
          return span;
        }),
      );
    }
    if (this.datePickerPrevBtn) this.datePickerPrevBtn.disabled = !canPrevMonth;
    if (this.datePickerNextBtn) this.datePickerNextBtn.disabled = !canNextMonth;
    if (this.datePickerStatusEl) this.datePickerStatusEl.textContent = statusMessage || "";
    const availableSet = new Set(availableDates);
    if (this.datePickerTodayBtn) {
      const todayAvailable = Boolean(todayDate && availableSet.has(todayDate));
      this.datePickerTodayBtn.disabled = !todayAvailable;
      this.datePickerTodayBtn.classList.toggle("is-active", Boolean(todayAvailable && activeDate === todayDate));
    }
    if (!this.datePickerGridEl) return;

    const firstWeekday = new Date(Date.UTC(year, month, 1)).getUTCDay();
    const daysInMonth = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    const mm = String(month + 1).padStart(2, "0");

    const cells = [];
    for (let i = 0; i < firstWeekday; i += 1) {
      const pad = document.createElement("span");
      pad.className = "date-picker-pad";
      pad.setAttribute("aria-hidden", "true");
      cells.push(pad);
    }

    for (let day = 1; day <= daysInMonth; day += 1) {
      const dd = String(day).padStart(2, "0");
      const iso = `${year}-${mm}-${dd}`;
      const enabled = availableSet.has(iso);
      const isSelected = iso === activeDate;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "date-picker-day";
      btn.textContent = String(day);
      btn.dataset.date = iso;
      btn.disabled = !enabled;
      btn.classList.toggle("is-available", enabled);
      btn.classList.toggle("is-active", isSelected);
      btn.classList.toggle("is-playing-day", Boolean(playingDate && iso === playingDate));
      btn.setAttribute("aria-pressed", String(isSelected));
      btn.setAttribute("aria-label", formatDayLabel ? formatDayLabel(iso) : iso);
      cells.push(btn);
    }

    this.datePickerGridEl.replaceChildren(...cells);
  }

  scrollToLiveNow() {
    if (!this.scheduleBodyEl) return;
    const target = this.scheduleBodyEl.querySelector(".is-live-now");
    if (!target || typeof target.scrollIntoView !== "function") return;
    requestAnimationFrame(() => {
      target.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
    });
  }

  scrollToPlayingCard() {
    if (!this.scheduleBodyEl) return false;
    const target = this.scheduleBodyEl.querySelector(".is-playing-card");
    if (!target || typeof target.scrollIntoView !== "function") return false;
    requestAnimationFrame(() => {
      target.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
    });
    return true;
  }

  scrollToSlotCard(stationId, dateStr, timeStr, { highlight = false } = {}) {
    if (!this.scheduleBodyEl) return false;
    const cards = this.scheduleBodyEl.querySelectorAll("[data-station-id][data-date][data-time]");
    let target = null;
    for (const card of cards) {
      if (
        card.dataset.stationId === stationId &&
        card.dataset.date === dateStr &&
        card.dataset.time === timeStr
      ) {
        target = card;
        break;
      }
    }
    if (!target) return false;
    if (highlight) {
      target.classList.remove("is-deeplink-target");
      // Force reflow if already applied.
      void target.offsetWidth;
      target.classList.add("is-deeplink-target");
    }
    if (typeof target.scrollIntoView === "function") {
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          target.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
        });
      });
    }
    return true;
  }

  renderTimeTrigger({ label = "All times", isActive = false, title = "" } = {}) {
    if (this.timePickerLabelEl) {
      this.timePickerLabelEl.textContent = label;
    }
    if (this.timePickerBtnEl) {
      this.timePickerBtnEl.classList.toggle("is-active", Boolean(isActive));
      this.timePickerBtnEl.setAttribute("aria-pressed", String(Boolean(isActive)));
      if (title) {
        this.timePickerBtnEl.title = title;
        this.timePickerBtnEl.setAttribute("aria-label", title);
      }
    }
  }

  renderTimePickerDialog({
    times = [],
    activeMode = "date",
    activeTime = null,
    activeRange = null,
    playingTime = null,
    statusMessage = "",
  } = {}) {
    if (this.timePickerStatusEl) {
      this.timePickerStatusEl.textContent = statusMessage || "";
    }

    if (this.timePickerPresetsEl) {
      const isResetActive = activeMode !== "time" && activeMode !== "time-range";
      const buttons = this.timePickerPresetsEl.querySelectorAll("button.time-preset-btn");
      for (const btn of buttons) {
        let selected = false;
        if (btn.dataset.timeReset === "true") {
          selected = isResetActive;
        } else if (activeMode === "time-range" && activeRange) {
          selected =
            btn.dataset.rangeStart === activeRange.startStr &&
            btn.dataset.rangeEnd === activeRange.endStr;
        }
        btn.classList.toggle("is-active", selected);
        btn.setAttribute("aria-pressed", String(selected));
      }
    }

    if (activeRange) {
      if (this.timeRangeStartEl && activeRange.startStr) this.timeRangeStartEl.value = activeRange.startStr;
      if (this.timeRangeEndEl && activeRange.endStr) this.timeRangeEndEl.value = activeRange.endStr;
      if (this.timeRangeAllStationsEl) this.timeRangeAllStationsEl.checked = Boolean(activeRange.allStations);
    }

    if (!this.timePickerGridEl) return;
    if (!times.length) {
      this.timePickerGridEl.replaceChildren();
      return;
    }

    const pills = times.map((time) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "time-slot-pill";
      btn.dataset.time = time;
      btn.textContent = time;
      const isSelected = activeMode === "time" && time === activeTime;
      btn.classList.toggle("is-active", isSelected);
      btn.classList.toggle("is-playing-time", Boolean(playingTime && time === playingTime));
      btn.setAttribute("aria-pressed", String(isSelected));
      return btn;
    });
    this.timePickerGridEl.replaceChildren(...pills);
  }

  renderStatus(message) {
    if (!this.scheduleBodyEl) return;
    const div = document.createElement("div");
    div.className = "status";
    div.textContent = message;
    this.scheduleBodyEl.replaceChildren(div);
  }

  renderScheduleCarousel(rows, { activeIndex = 0, showStation = false, emptyMessage = "No programs found." } = {}) {
    if (!this.scheduleBodyEl) return;
    if (!rows.length) {
      this.renderStatus(emptyMessage);
      return;
    }

    const wrapper = document.createElement("div");
    wrapper.className = "live-view";

    const track = document.createElement("div");
    track.className = "live-carousel-track";

    rows.forEach((row, index) => {
      const card = document.createElement("article");
      card.className = "live-carousel-card";
      if (index === activeIndex) card.classList.add("is-current");
      else if (index < activeIndex) card.classList.add("is-prev");
      else card.classList.add("is-side");
      if (row.isLiveNow) {
        card.classList.add("is-live-now");
        card.setAttribute("aria-current", "true");
      }
      if (row.hasTracks === false) {
        card.classList.add("is-unplayable");
      }
      card.dataset.index = String(index);
      card.dataset.stationId = row.stationId || "";
      card.dataset.date = row.date || "";
      card.dataset.time = row.time || "";

      const topic = row.topic || null;
      const topRow = document.createElement("div");
      topRow.className = "live-card-top";

      if (topic) {
        card.dataset.topic = topic.id;
        if (topic.accent) card.style.setProperty("--topic-accent", topic.accent);
        if (topic.icon_svg) card.style.setProperty("--topic-icon", `url("${topic.icon_svg}")`);
        const topicLabel = topic.displayLabel !== undefined ? topic.displayLabel : topic.label || topic.id;
        const activeHeading = (row.knHeading || row.enHeading || "").trim();
        if (topicLabel && topicLabel.trim() !== activeHeading) {
          const topicChip = document.createElement("div");
          topicChip.className = "live-card-topic-chip";
          topicChip.textContent = topicLabel;
          topRow.appendChild(topicChip);
        }
      }

      const topRight = document.createElement("div");
      topRight.className = "live-card-top-right";

      const timeEl = document.createElement("div");
      timeEl.className = "live-card-time";
      const displayDate = row.dateLabel || row.date || "";
      const metaParts = [showStation ? row.stationLabel : "", displayDate, row.time].filter(Boolean);
      timeEl.textContent = metaParts.join(" · ");
      if (row.isLiveNow) {
        const liveBadge = document.createElement("span");
        liveBadge.className = "live-now-badge";
        liveBadge.textContent = "Live";
        timeEl.append(" ", liveBadge);
      }
      topRight.append(
        timeEl,
        buildReminderBellButton(row.hasReminder, row.reminderLabel || "Set reminder"),
        buildShareLinkButton(row.shareLabel || "Share link"),
        buildFavoriteStarButton(row.isFavorited),
      );
      topRow.appendChild(topRight);

      const bodyRow = document.createElement("div");
      bodyRow.className = "live-card-body";
      if (topic?.icon_svg) {
        const iconBadge = document.createElement("span");
        iconBadge.className = "live-card-icon-badge";
        iconBadge.setAttribute("aria-hidden", "true");
        const glyph = document.createElement("span");
        glyph.className = "live-card-icon-glyph";
        iconBadge.appendChild(glyph);
        bodyRow.appendChild(iconBadge);
      }

      const textCol = document.createElement("div");
      textCol.className = "live-card-text";

      const limits = getActiveCardTextLimits();
      const toggleTargets = [];

      const titleEl = document.createElement("h3");
      titleEl.className = "live-program-title";
      const titleTarget = setTruncatedText(titleEl, row.heading || "", limits.titleMaxChars);
      if (titleTarget) toggleTargets.push(titleTarget);
      if (row.isRegular) {
        const regBadge = document.createElement("span");
        regBadge.className = "regular-show-badge";
        regBadge.title = "Regular show";
        regBadge.setAttribute("aria-label", "Regular show");
        regBadge.textContent = "↻";
        titleEl.append(" ", regBadge);
      }
      textCol.appendChild(titleEl);

      if (row.subheading) {
        const subEl = document.createElement("p");
        subEl.className = "live-program-subheading";
        const subTarget = setTruncatedText(subEl, row.subheading, limits.subheadingMaxChars);
        if (subTarget) toggleTargets.push(subTarget);
        textCol.appendChild(subEl);
      }
      if (toggleTargets.length) {
        textCol.appendChild(buildCardTextToggle({ card, targets: toggleTargets }));
      }
      bodyRow.appendChild(textCol);

      card.append(topRow, bodyRow);

      if (row.hasTracks === false && row.noRecordingLabel) {
        const noRecEl = document.createElement("div");
        noRecEl.className = "card-no-recording";
        noRecEl.textContent = row.noRecordingLabel;
        card.appendChild(noRecEl);
      }

      if (row.inlinePlayer) {
        card.classList.add("is-playing-card");
        card.appendChild(buildInlineCardPlayer(row.inlinePlayer));
      }
      const metaBar = buildRowMetaBar(row);
      if (metaBar) card.appendChild(metaBar);
      track.appendChild(card);
    });

    wrapper.appendChild(track);
    this.scheduleBodyEl.replaceChildren(wrapper);
  }

  updateInlinePlayer(snapshot) {
    updateInlineCardPlayer(this.scheduleBodyEl, snapshot);
  }

  renderTranscriptDates(dates) {
    if (!this.transcriptDateEl) return;
    const options = [new Option("All dates", "")];
    for (const dateVal of dates) {
      if (typeof dateVal === "string") {
        options.push(new Option(dateVal || "Unknown date", dateVal || "unknown"));
      } else {
        options.push(new Option(dateVal.label || dateVal.value || "Unknown date", dateVal.value || "unknown"));
      }
    }
    this.transcriptDateEl.replaceChildren(...options);
  }

  renderTranscriptSources(entries, notice = "") {
    if (this.transcriptStatusEl) {
      this.transcriptStatusEl.textContent = notice;
      this.transcriptStatusEl.classList.toggle("transcript-notice", Boolean(notice));
    }
    if (!this.transcriptSourceEl) return;
    const options = entries.map((entry) => new Option(entry.label, String(entry.index)));
    this.transcriptSourceEl.replaceChildren(...options);
    this.transcriptSourceEl.disabled = !options.length;
    if (this.transcriptVersionEl) {
      this.transcriptVersionEl.disabled = !options.length;
    }
    if (!options.length && this.transcriptTextEl) {
      this.transcriptTextEl.replaceChildren();
      this.transcriptDialogEl?.classList.remove("transcript-comparison");
    }
  }

  renderTranscriptVersions(availableKeys, previousValue = "") {
    if (!this.transcriptVersionEl) return;
    const options = availableKeys.map((key) => new Option(TRANSCRIPT_VARIANTS[key].heading, key));
    if (availableKeys.length > 1) {
      options.unshift(new Option("All available versions", "all"));
    }
    this.transcriptVersionEl.replaceChildren(...options);
    if (options.some((opt) => opt.value === previousValue)) {
      this.transcriptVersionEl.value = previousValue;
    }
  }

  createTranscriptSections(variantKeys) {
    const sections = new Map();
    if (!this.transcriptTextEl) return sections;

    const isComparison = variantKeys.length > 1;
    this.transcriptDialogEl?.classList.toggle("transcript-comparison", isComparison);
    this.transcriptTextEl.replaceChildren();

    for (const key of variantKeys) {
      const meta = TRANSCRIPT_VARIANTS[key];
      const section = document.createElement("section");
      const title = document.createElement("h3");
      title.textContent = meta.heading;
      const status = document.createElement("p");
      status.setAttribute("role", "status");
      status.textContent = "Loading transcript…";
      const text = document.createElement("div");
      text.className = "clean-schedule-text";
      text.lang = meta.language;
      if (isComparison) {
        text.tabIndex = 0;
        text.setAttribute("role", "region");
        text.setAttribute("aria-label", meta.heading);
      }
      section.append(title, status, text);
      this.transcriptTextEl.appendChild(section);
      sections.set(key, { status, text });
    }
    return sections;
  }

  renderTranscriptSectionLoaded(section, text) {
    if (!section) return;
    if (section.text) section.text.textContent = text || "";
    if (section.status) section.status.hidden = true;
  }

  renderTranscriptSectionError(section, message) {
    if (!section) return;
    if (section.status) {
      section.status.textContent = message || "Could not load the transcript.";
      section.status.hidden = false;
    }
  }
}
