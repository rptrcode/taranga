/**
 * Humble View for Regular Programs (read-only time-grouped stacked cards and episode accordion).
 */

import { applyCardTopic } from "../../core/carouselTopics.js";
import { buildInlineCardPlayer, updateInlineCardPlayer } from "../../core/inlineCardPlayer.js";
import {
  buildCardTextToggle,
  getActiveCardTextLimits,
  setTruncatedText,
} from "../../core/textLimit.js";
import { closeCollapsibleShell, openCollapsibleShell } from "../../core/uiMotion.js";

function normalizeLabel(text) {
  return String(text || "").trim().toLowerCase().replace(/\s+/g, " ");
}

function formatProgramTitle(prog) {
  if (!prog || typeof prog !== "object") return "(untitled)";
  const kn = String(prog.kn || "").trim();
  const en = String(prog.en || "").trim();
  const rom = String(prog.rom || "").trim();
  if (kn && en && kn !== en) return `${kn} · ${en}`;
  return kn || en || rom || "(untitled)";
}

export class RegularProgramsView {
  constructor(elements = {}) {
    this.countEl = elements.countEl || null;
    this.dialogCountEl = elements.dialogCountEl || null;
    this.statusEl = elements.statusEl || null;
    this.groupsEl = elements.groupsEl || null;
    this._cancelAccordionClose = null;
  }

  cancelPendingAccordionClose() {
    if (typeof this._cancelAccordionClose === "function") {
      this._cancelAccordionClose();
      this._cancelAccordionClose = null;
    }
  }

  animateCloseAccordion(onDone) {
    this.cancelPendingAccordionClose();
    const shell = this.groupsEl?.querySelector(".regular-accordion-shell");
    if (!shell) {
      onDone?.();
      return;
    }
    this._cancelAccordionClose = closeCollapsibleShell(shell, () => {
      this._cancelAccordionClose = null;
      onDone?.();
    });
  }

  renderCount(count) {
    const label = String(count || 0);
    if (this.countEl) this.countEl.textContent = label;
    if (this.dialogCountEl) this.dialogCountEl.textContent = label;
  }

  renderStatus(message) {
    if (this.statusEl) this.statusEl.textContent = message || "";
  }

  renderGroups(groups, { expandedGroup = null, animateOpen = false } = {}) {
    this.cancelPendingAccordionClose();
    if (!this.groupsEl) return;
    if (!Array.isArray(groups) || !groups.length) {
      const empty = document.createElement("p");
      empty.className = "status-inline";
      empty.textContent = "No recurring programs detected for this station yet.";
      this.groupsEl.replaceChildren(empty);
      return;
    }

    const wrapper = document.createElement("div");
    wrapper.className = "live-view";
    const track = document.createElement("div");
    track.className = "live-carousel-track";

    for (const group of groups) {
      for (const item of group.programs || []) {
        const itemIndex = item._index ?? 0;
        const isExpanded = Boolean(expandedGroup && Number(expandedGroup.index) === Number(itemIndex));

        const card = document.createElement("article");
        card.className = "live-carousel-card";
        if (isExpanded) card.classList.add("is-expanded");
        card.dataset.regularGroupIndex = String(itemIndex);
        card.setAttribute("aria-expanded", String(isExpanded));
        applyCardTopic(card, item.topic);

        const timeEl = document.createElement("div");
        timeEl.className = "live-card-time";
        const airings = Number(item.days_count || 0);
        const stationLabel = item.stationLabel !== undefined ? item.stationLabel : item.station_id || "";
        timeEl.textContent = [group.time || "", stationLabel, `${airings} airing${airings === 1 ? "" : "s"}`]
          .filter(Boolean)
          .join(" · ");

        const limits = getActiveCardTextLimits();
        const rawTitle =
          item.displayTitle !== undefined ? item.displayTitle : formatProgramTitle(item.program);
        const titleEl = document.createElement("h3");
        titleEl.className = "live-program-title";
        const titleTarget = setTruncatedText(titleEl, rawTitle, limits.titleMaxChars);

        card.append(timeEl, titleEl);
        if (titleTarget) {
          card.appendChild(buildCardTextToggle({ card, targets: [titleTarget] }));
        }

        const normalizedTitle = normalizeLabel(rawTitle);
        const rawTags = Array.isArray(item.displayTags)
          ? item.displayTags
          : (item.tags || []).map((tag) => ({ canonical: tag, label: tag }));
        const tagsToRender = rawTags.filter((tagItem) => {
          const label = typeof tagItem === "string" ? tagItem : tagItem.label;
          const canonical = typeof tagItem === "string" ? tagItem : tagItem.canonical;
          const normLabel = normalizeLabel(label);
          const normCanonical = normalizeLabel(canonical);
          return normLabel && normLabel !== normalizedTitle && normCanonical !== normalizedTitle;
        });
        if (tagsToRender.length) {
          const tagsRow = document.createElement("div");
          tagsRow.className = "regular-card-tags";
          for (const tagItem of tagsToRender) {
            const chip = document.createElement("span");
            chip.className = "tag-chip";
            chip.textContent = typeof tagItem === "string" ? tagItem : tagItem.label;
            tagsRow.appendChild(chip);
          }
          card.appendChild(tagsRow);
        }

        if (item.inlinePlayer) {
          card.classList.add("is-playing-card");
          if (item.activeEpisodeDateLabel || item.activeEpisodeSubtitle || item.activeEpisodeDate) {
            const epMeta = document.createElement("div");
            epMeta.className = "regular-active-episode-meta";
            if (item.activeEpisodeDateLabel) {
              const dateBadge = document.createElement("span");
              dateBadge.className = "regular-active-date-badge";
              dateBadge.textContent = item.activeEpisodeDateLabel;
              epMeta.appendChild(dateBadge);
            }
            if (item.activeEpisodeDate) {
              const favBtn = document.createElement("button");
              favBtn.type = "button";
              favBtn.className = "card-fav-star";
              favBtn.dataset.stationId = item.station_id || "";
              favBtn.dataset.regularFavoriteDate = item.activeEpisodeDate;
              favBtn.dataset.slotTime = item.time || "";
              const starred = Boolean(item.activeEpisodeFavorited);
              favBtn.setAttribute("aria-pressed", String(starred));
              favBtn.setAttribute("aria-label", starred ? "Remove from favorites" : "Add to favorites");
              favBtn.title = starred ? "Remove from favorites" : "Add to favorites";
              favBtn.textContent = starred ? "★" : "☆";
              epMeta.appendChild(favBtn);
            }
            if (item.activeEpisodeSubtitle) {
              const sub = document.createElement("span");
              sub.className = "regular-active-episode-subtitle";
              sub.textContent = item.activeEpisodeSubtitle;
              epMeta.appendChild(sub);
            }
            card.appendChild(epMeta);
          }
          card.appendChild(buildInlineCardPlayer(item.inlinePlayer));
        }

        track.appendChild(card);

        if (isExpanded) {
          const shell = this._buildAccordionPanel(expandedGroup);
          track.appendChild(shell);
          openCollapsibleShell(shell, { animate: animateOpen });
        }
      }
    }

    wrapper.appendChild(track);
    this.groupsEl.replaceChildren(wrapper);
  }

  _buildAccordionPanel({ title, closeLabel, emptyLabel, episodes = [] }) {
    const shell = document.createElement("div");
    shell.className = "ui-anim-shell regular-accordion-shell";

    const inner = document.createElement("div");
    inner.className = "ui-anim-shell-inner";

    const section = document.createElement("section");
    section.className = "regular-episodes-accordion";
    section.setAttribute("aria-label", title || "Episodes");

    const header = document.createElement("div");
    header.className = "regular-episodes-header";

    const countEl = document.createElement("span");
    countEl.className = "regular-episodes-count";
    countEl.textContent = `${episodes.length} ${episodes.length === 1 ? "date" : "dates"}`;

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-sm";
    closeBtn.dataset.regularAction = "close-accordion";
    closeBtn.setAttribute("aria-label", closeLabel || "Close");
    closeBtn.textContent = "×";

    header.append(countEl, closeBtn);
    section.appendChild(header);

    if (!episodes.length) {
      const empty = document.createElement("p");
      empty.className = "status-inline";
      empty.textContent = emptyLabel || "No airings found for this show.";
      section.appendChild(empty);
      inner.appendChild(section);
      shell.appendChild(inner);
      return shell;
    }

    const dateGrid = document.createElement("div");
    dateGrid.className = "regular-date-grid";
    dateGrid.setAttribute("role", "group");
    dateGrid.setAttribute("aria-label", `${title || "Program"} dates`);

    for (const ep of episodes) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn regular-date-pill";
      if (ep.isPlaying) btn.classList.add("is-active");
      if (!ep.hasTracks) {
        btn.classList.add("is-unplayable");
        btn.disabled = true;
      }
      btn.dataset.stationId = ep.stationId || "";
      btn.dataset.regularEpisodeDate = ep.date || "";
      btn.dataset.slotTime = ep.time || "";
      btn.setAttribute("aria-pressed", String(Boolean(ep.isPlaying)));
      const labelText = ep.dateLabel || ep.date || "";
      btn.textContent = ep.isFavorited ? `★ ${labelText}` : labelText;
      btn.title = [labelText, ep.time, ep.title].filter(Boolean).join(" · ");
      dateGrid.appendChild(btn);
    }

    section.appendChild(dateGrid);
    inner.appendChild(section);
    shell.appendChild(inner);
    return shell;
  }

  updateInlinePlayer(snapshot) {
    updateInlineCardPlayer(this.groupsEl, snapshot);
  }
}
