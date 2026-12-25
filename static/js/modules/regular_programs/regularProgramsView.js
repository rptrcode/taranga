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
  }

  renderCount(count) {
    const label = String(count || 0);
    if (this.countEl) this.countEl.textContent = label;
    if (this.dialogCountEl) this.dialogCountEl.textContent = label;
  }

  renderStatus(message) {
    if (this.statusEl) this.statusEl.textContent = message || "";
  }

  renderGroups(groups, { expandedGroup = null } = {}) {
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

        const tagsToRender = Array.isArray(item.displayTags)
          ? item.displayTags
          : (item.tags || []).map((tag) => ({ canonical: tag, label: tag }));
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

        track.appendChild(card);

        if (isExpanded) {
          track.appendChild(this._buildAccordionPanel(expandedGroup));
        }
      }
    }

    wrapper.appendChild(track);
    this.groupsEl.replaceChildren(wrapper);
  }

  _buildAccordionPanel({ title, stationLabel, time, closeLabel, emptyLabel, episodes = [] }) {
    const section = document.createElement("section");
    section.className = "regular-episodes-accordion";
    section.setAttribute("aria-label", title || "Episodes");

    const header = document.createElement("div");
    header.className = "regular-episodes-header";

    const heading = document.createElement("h3");
    heading.className = "regular-episodes-title";
    heading.textContent = [title, stationLabel, time].filter(Boolean).join(" · ");

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-sm";
    closeBtn.dataset.regularAction = "close-accordion";
    closeBtn.setAttribute("aria-label", closeLabel || "Close");
    closeBtn.textContent = "×";

    header.append(heading, closeBtn);
    section.appendChild(header);

    if (!episodes.length) {
      const empty = document.createElement("p");
      empty.className = "status-inline";
      empty.textContent = emptyLabel || "No airings found for this show.";
      section.appendChild(empty);
      return section;
    }

    const epTrack = document.createElement("div");
    epTrack.className = "live-carousel-track";

    for (const ep of episodes) {
      const card = document.createElement("article");
      card.className = "live-carousel-card";
      if (!ep.hasTracks) card.classList.add("is-unplayable");
      card.dataset.stationId = ep.stationId || "";
      card.dataset.regularEpisodeDate = ep.date || "";
      card.dataset.slotTime = ep.time || "";
      applyCardTopic(card, ep.topic);

      const timeEl = document.createElement("div");
      timeEl.className = "live-card-time";
      timeEl.textContent = [ep.dateLabel || ep.date, ep.time].filter(Boolean).join(" · ");

      const limits = getActiveCardTextLimits();
      const titleEl = document.createElement("h3");
      titleEl.className = "live-program-title";
      const titleTarget = setTruncatedText(titleEl, ep.title || "", limits.titleMaxChars);

      card.append(timeEl, titleEl);
      if (titleTarget) {
        card.appendChild(buildCardTextToggle({ card, targets: [titleTarget] }));
      }

      if (!ep.hasTracks && ep.noRecordingLabel) {
        const noRecEl = document.createElement("div");
        noRecEl.className = "card-no-recording";
        noRecEl.textContent = ep.noRecordingLabel;
        card.appendChild(noRecEl);
      }

      if (ep.inlinePlayer) {
        card.classList.add("is-playing-card");
        card.appendChild(buildInlineCardPlayer(ep.inlinePlayer));
      }

      epTrack.appendChild(card);
    }

    section.appendChild(epTrack);
    return section;
  }

  updateInlinePlayer(snapshot) {
    updateInlineCardPlayer(this.groupsEl, snapshot);
  }
}
