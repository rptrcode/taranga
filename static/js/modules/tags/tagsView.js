/**
 * DOM rendering for topic tag filter pills, tagged programs, rules, and exclusions.
 */

import { applyCardTopic } from "../../core/carouselTopics.js";
import { buildInlineCardPlayer, updateInlineCardPlayer } from "../../core/inlineCardPlayer.js";
import {
  buildCardTextToggle,
  getActiveCardTextLimits,
  setTruncatedText,
} from "../../core/textLimit.js";
import { triggerEnterAnimation } from "../../core/uiMotion.js";

function normalizeTagLabel(text) {
  return String(text || "").trim().toLowerCase().replace(/\s+/g, " ");
}

function buildFavoriteStarButton(isFavorited, programKey) {
  const favBtn = document.createElement("button");
  favBtn.type = "button";
  favBtn.className = "card-fav-star";
  favBtn.dataset.tagFavoriteKey = programKey || "";
  favBtn.setAttribute("aria-pressed", String(Boolean(isFavorited)));
  favBtn.setAttribute("aria-label", isFavorited ? "Remove from favorites" : "Add to favorites");
  favBtn.title = isFavorited ? "Remove from favorites" : "Add to favorites";
  favBtn.textContent = isFavorited ? "★" : "☆";
  return favBtn;
}

export class TagsView {
  constructor({
    countEl,
    dialogCountEl,
    pillsEl,
    programsEl,
    rulesEl,
    exclusionsEl,
    statusEl,
    datalistEl,
    rowTagDialog,
    rowTagContext,
    rowTagInput,
    rowTagError,
  } = {}) {
    this.countEl = countEl || null;
    this.dialogCountEl = dialogCountEl || null;
    this.pillsEl = pillsEl || null;
    this.programsEl = programsEl || null;
    this.rulesEl = rulesEl || null;
    this.exclusionsEl = exclusionsEl || null;
    this.statusEl = statusEl || null;
    this.datalistEl = datalistEl || null;
    this.rowTagDialog = rowTagDialog || null;
    this.rowTagContext = rowTagContext || null;
    this.rowTagInput = rowTagInput || null;
    this.rowTagError = rowTagError || null;
  }

  renderCount(count) {
    const text = String(count);
    if (this.countEl) this.countEl.textContent = text;
    if (this.dialogCountEl) this.dialogCountEl.textContent = text;
  }

  renderStatus(message) {
    if (this.statusEl) {
      this.statusEl.textContent = message || "";
    }
  }

  renderPills(tags, activeTag, datalistTags = null, { collapsed = false } = {}) {
    this.renderCount(tags.length);
    this.renderDatalist(datalistTags || tags);
    if (!this.pillsEl) return;
    this.pillsEl.textContent = "";
    if (!tags.length) {
      const empty = document.createElement("span");
      empty.className = "status";
      empty.textContent = "No tags yet.";
      this.pillsEl.appendChild(empty);
      return;
    }

    if (collapsed && activeTag) {
      const activeItem = tags.find((item) => item.tag === activeTag) || {
        tag: activeTag,
        label: activeTag,
        count: null,
      };
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn tag-pill tag-pill-collapsed";
      btn.dataset.tagFilter = activeItem.tag;
      btn.setAttribute("aria-pressed", "true");
      btn.setAttribute("aria-expanded", "false");
      btn.title = "Show all tags";
      const countSuffix = activeItem.count != null ? ` (${activeItem.count})` : "";
      btn.textContent = `${activeItem.label || activeItem.tag}${countSuffix} ▾`;
      this.pillsEl.appendChild(btn);
      return;
    }

    for (const item of tags) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn tag-pill";
      btn.dataset.tagFilter = item.tag;
      const isActive = activeTag === item.tag;
      btn.setAttribute("aria-pressed", String(isActive));
      if (isActive) {
        btn.setAttribute("aria-expanded", "true");
        btn.title = "Collapse tags";
      }
      btn.textContent = `${item.label || item.tag} (${item.count})${isActive ? " ▴" : ""}`;
      this.pillsEl.appendChild(btn);
    }
  }

  renderPrograms(programs, { isAdmin = false, hasActiveTag = false } = {}) {
    if (!this.programsEl) return;
    this.programsEl.textContent = "";
    if (!programs.length) {
      const empty = document.createElement("p");
      empty.className = "status";
      empty.textContent = hasActiveTag
        ? "No matching broadcasts for this tag."
        : "Select a tag to browse matching broadcasts.";
      this.programsEl.appendChild(empty);
      return;
    }

    const wrapper = document.createElement("div");
    wrapper.className = "live-view";
    const track = document.createElement("div");
    track.className = "live-carousel-track";

    for (const prog of programs) {
      const card = document.createElement("article");
      card.className = "live-carousel-card";
      if (prog.hasTracks === false) card.classList.add("is-unplayable");
      card.dataset.tagProgramKey = prog.key || "";
      applyCardTopic(card, prog.topic);

      const stationLabel =
        prog.stationLabel !== undefined ? prog.stationLabel : prog.station_name || prog.station_id;
      const dateLabel = prog.dateLabel || prog.schedule_date || "";
      const topRow = document.createElement("div");
      topRow.className = "live-card-top";
      const timeEl = document.createElement("div");
      timeEl.className = "live-card-time";
      timeEl.textContent = [stationLabel, dateLabel, prog.slot_time].filter(Boolean).join(" · ");
      topRow.append(timeEl, buildFavoriteStarButton(Boolean(prog.isFavorited), prog.key));

      const limits = getActiveCardTextLimits();
      const rawTitle =
        prog.displayTitle !== undefined
          ? prog.displayTitle
          : prog.program_kn || prog.program_en || "";
      const titleEl = document.createElement("h3");
      titleEl.className = "live-program-title";
      const titleTarget = setTruncatedText(titleEl, rawTitle, limits.titleMaxChars);

      const badges = document.createElement("div");
      badges.className = "tag-badge-row";
      const titleNorm = normalizeTagLabel(rawTitle);
      const rawTags = Array.isArray(prog.displayTags)
        ? prog.displayTags
        : (prog.tags || []).map((tag) => ({ canonical: tag, label: tag }));
      const tagsToRender = isAdmin
        ? rawTags
        : rawTags.filter((tagItem) => {
            const labelNorm = normalizeTagLabel(typeof tagItem === "string" ? tagItem : tagItem.label);
            const canonicalNorm = normalizeTagLabel(typeof tagItem === "string" ? tagItem : tagItem.canonical);
            return labelNorm && labelNorm !== titleNorm && canonicalNorm !== titleNorm;
          });
      for (const tagItem of tagsToRender) {
        const canonicalTag = typeof tagItem === "string" ? tagItem : tagItem.canonical;
        const tagLabel = typeof tagItem === "string" ? tagItem : tagItem.label;
        const badge = document.createElement("span");
        badge.className = "tag-badge";
        badge.textContent = tagLabel;
        if (isAdmin) {
          const del = document.createElement("button");
          del.type = "button";
          del.className = "tag-remove-btn";
          del.dataset.tagRemove = canonicalTag;
          del.dataset.stationId = prog.station_id;
          del.dataset.scheduleDate = prog.schedule_date;
          del.dataset.slotTime = prog.slot_time;
          del.setAttribute("aria-label", `Remove tag ${tagLabel}`);
          del.textContent = "×";
          badge.appendChild(del);
        }
        badges.appendChild(badge);
      }

      card.append(topRow, titleEl);
      if (titleTarget) {
        card.appendChild(buildCardTextToggle({ card, targets: [titleTarget] }));
      }
      if (badges.childElementCount > 0) {
        card.appendChild(badges);
      }

      if (prog.hasTracks === false && prog.noRecordingLabel) {
        const noRecEl = document.createElement("div");
        noRecEl.className = "card-no-recording";
        noRecEl.textContent = prog.noRecordingLabel;
        card.appendChild(noRecEl);
      }

      if (prog.inlinePlayer) {
        card.classList.add("is-playing-card");
        card.appendChild(buildInlineCardPlayer(prog.inlinePlayer));
      }

      track.appendChild(card);
    }

    wrapper.appendChild(track);
    this.programsEl.appendChild(wrapper);
    triggerEnterAnimation(wrapper);
  }

  updateInlinePlayer(snapshot) {
    updateInlineCardPlayer(this.programsEl, snapshot);
  }

  scrollToPlayingCard() {
    if (!this.programsEl) return false;
    const target = this.programsEl.querySelector(".is-playing-card");
    if (!target || typeof target.scrollIntoView !== "function") return false;
    requestAnimationFrame(() => {
      target.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
    });
    return true;
  }

  renderRules(rules) {
    if (!this.rulesEl) return;
    this.rulesEl.textContent = "";
    if (!rules.length) {
      const empty = document.createElement("p");
      empty.className = "status";
      empty.textContent = "No auto-tag rules defined.";
      this.rulesEl.appendChild(empty);
      return;
    }

    for (const rule of rules) {
      const row = document.createElement("div");
      row.className = "tag-rule-item";

      const info = document.createElement("div");
      const kws = (rule.keywords || []).join(", ");
      info.textContent = `#${rule.id} ${rule.tag} · ${rule.station_id || "All stations"} · ${rule.slot_time || "Any time"} · [${kws}] (${rule.match_count ?? 0} matches)`;
      row.appendChild(info);

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn";
      delBtn.dataset.deleteRuleId = String(rule.id);
      delBtn.textContent = "Delete";
      row.appendChild(delBtn);

      this.rulesEl.appendChild(row);
    }
  }

  renderExclusions(exclusions) {
    if (!this.exclusionsEl) return;
    this.exclusionsEl.textContent = "";
    if (!exclusions.length) {
      const empty = document.createElement("p");
      empty.className = "status";
      empty.textContent = "No single-date exclusions.";
      this.exclusionsEl.appendChild(empty);
      return;
    }

    for (const ex of exclusions) {
      const row = document.createElement("div");
      row.className = "tag-rule-item";

      const info = document.createElement("div");
      info.textContent = `${ex.station_id} · ${ex.dateLabel || ex.schedule_date} ${ex.slot_time} · −${ex.tag}`;
      row.appendChild(info);

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn";
      delBtn.dataset.deleteExclusionId = String(ex.id);
      delBtn.textContent = "Restore";
      row.appendChild(delBtn);

      this.exclusionsEl.appendChild(row);
    }
  }

  renderDatalist(tags) {
    if (!this.datalistEl) return;
    this.datalistEl.replaceChildren(
      ...tags.map((item) => {
        const opt = document.createElement("option");
        opt.value = item.tag;
        return opt;
      }),
    );
  }

  openRowTagDialog(contextText) {
    if (this.rowTagContext) this.rowTagContext.textContent = contextText || "";
    if (this.rowTagInput) this.rowTagInput.value = "";
    this.renderRowTagError("");
    this.rowTagDialog?.showModal();
    this.rowTagInput?.focus();
  }

  closeRowTagDialog() {
    this.rowTagDialog?.close();
  }

  renderRowTagError(message) {
    if (!this.rowTagError) return;
    this.rowTagError.textContent = message || "";
    this.rowTagError.hidden = !message;
  }
}
