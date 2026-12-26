/**
 * DOM rendering for personal browser favorites (carousel cards with inline player controls).
 */

import { applyCardTopic } from "../../core/carouselTopics.js";
import { buildInlineCardPlayer, updateInlineCardPlayer } from "../../core/inlineCardPlayer.js";
import {
  buildCardTextToggle,
  getActiveCardTextLimits,
  setTruncatedText,
} from "../../core/textLimit.js";

export class FavoritesView {
  constructor({ buttonEl, countEl, listEl, statusEl } = {}) {
    this.buttonEl = buttonEl || null;
    this.countEl = countEl || null;
    this.listEl = listEl || null;
    this.statusEl = statusEl || null;
  }

  renderCount(count) {
    if (this.countEl) {
      this.countEl.textContent = String(count);
    }
    if (this.buttonEl) {
      this.buttonEl.title = `Favorites (${count})`;
    }
  }

  renderStatus(message) {
    if (this.statusEl) {
      this.statusEl.textContent = message || "";
    }
  }

  renderList(favorites) {
    if (!this.listEl) return;
    this.listEl.textContent = "";
    if (!favorites.length) {
      const empty = document.createElement("p");
      empty.className = "status";
      empty.textContent = "No favorite programs yet. Click ★ on any program row to save it.";
      this.listEl.appendChild(empty);
      return;
    }

    const wrapper = document.createElement("div");
    wrapper.className = "live-view";
    const track = document.createElement("div");
    track.className = "live-carousel-track";

    for (const fav of favorites) {
      const card = document.createElement("article");
      card.className = "live-carousel-card";
      card.dataset.favoriteKey = fav.key;
      applyCardTopic(card, fav.topic);

      const topRow = document.createElement("div");
      topRow.className = "live-card-top";

      const stationLabel = fav.stationLabel !== undefined ? fav.stationLabel : fav.station_name || fav.station_id;
      const dateLabel = fav.dateLabel || fav.schedule_date || "";
      const timeEl = document.createElement("div");
      timeEl.className = "live-card-time";
      timeEl.textContent = [stationLabel, dateLabel, fav.slot_time].filter(Boolean).join(" · ");

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "card-fav-star";
      removeBtn.dataset.favAction = "remove";
      removeBtn.dataset.favoriteKey = fav.key;
      removeBtn.setAttribute("aria-pressed", "true");
      removeBtn.setAttribute("aria-label", "Remove from favorites");
      removeBtn.title = "Remove from favorites";
      removeBtn.textContent = "★";

      const topRight = document.createElement("div");
      topRight.className = "live-card-top-right";
      topRight.append(timeEl, removeBtn);
      topRow.appendChild(topRight);

      const limits = getActiveCardTextLimits();
      const rawTitle =
        fav.displayTitle !== undefined
          ? fav.displayTitle
          : fav.program_kn || fav.program_en || fav.program_rom || "";
      const titleEl = document.createElement("h3");
      titleEl.className = "live-program-title";
      const titleTarget = setTruncatedText(titleEl, rawTitle, limits.titleMaxChars);

      card.append(topRow, titleEl);
      if (titleTarget) {
        card.appendChild(buildCardTextToggle({ card, targets: [titleTarget] }));
      }
      if (fav.isPending) {
        const pendingEl = document.createElement("div");
        pendingEl.className = "card-no-recording fav-pending-badge";
        pendingEl.textContent = fav.pendingLabel || "Pending recording";
        card.appendChild(pendingEl);
      }

      if (fav.inlinePlayer) {
        card.classList.add("is-playing-card");
        card.appendChild(buildInlineCardPlayer(fav.inlinePlayer));
      }

      track.appendChild(card);
    }

    wrapper.appendChild(track);
    this.listEl.appendChild(wrapper);
  }

  updateInlinePlayer(snapshot) {
    updateInlineCardPlayer(this.listEl, snapshot);
  }

  scrollToPlayingCard() {
    if (!this.listEl) return false;
    const target = this.listEl.querySelector(".is-playing-card");
    if (!target || typeof target.scrollIntoView !== "function") return false;
    requestAnimationFrame(() => {
      target.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
    });
    return true;
  }
}
