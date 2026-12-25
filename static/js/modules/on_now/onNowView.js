/**
 * Pure Humble View for the Multi-Station "What's On Now" Live Overview Grid.
 */

export class OnNowView {
  constructor(elements = {}) {
    this.gridEl = elements.gridEl || null;
    this.statusEl = elements.statusEl || null;
    this.clockEl = elements.clockEl || null;
  }

  renderStatus(message) {
    if (this.statusEl) this.statusEl.textContent = message || "";
  }

  renderClock(label) {
    if (this.clockEl) this.clockEl.textContent = label || "";
  }

  renderStations(items, { emptyMessage = "No stations available." } = {}) {
    if (!this.gridEl) return;
    if (!Array.isArray(items) || !items.length) {
      const empty = document.createElement("div");
      empty.className = "status";
      empty.textContent = emptyMessage;
      this.gridEl.replaceChildren(empty);
      return;
    }

    const track = document.createElement("div");
    track.className = "live-carousel-track on-now-grid";

    for (const item of items) {
      const card = document.createElement("article");
      card.className = "live-carousel-card on-now-card";
      if (item.isStreamingNow) {
        card.classList.add("is-live-now", "is-playing-card");
        card.setAttribute("aria-current", "true");
      }
      card.dataset.stationId = item.stationId;
      card.dataset.hasLive = String(Boolean(item.hasLiveStream));

      const topRow = document.createElement("div");
      topRow.className = "live-card-top";

      const stationHead = document.createElement("div");
      stationHead.className = "on-now-station-head";
      if (item.iconSvg) {
        const icon = document.createElement("span");
        icon.className = "station-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.style.setProperty("--station-icon", `url("${item.iconSvg}")`);
        stationHead.appendChild(icon);
      }
      const nameEl = document.createElement("span");
      nameEl.className = "on-now-station-name";
      nameEl.textContent = item.stationLabel;
      stationHead.appendChild(nameEl);
      topRow.appendChild(stationHead);

      const topRight = document.createElement("div");
      topRight.className = "live-card-top-right";
      if (item.currentTime) {
        const timeEl = document.createElement("span");
        timeEl.className = "live-card-time";
        timeEl.textContent = item.currentTime;
        topRight.appendChild(timeEl);
      }
      if (item.isStreamingNow) {
        const badge = document.createElement("span");
        badge.className = "live-now-badge";
        badge.textContent = item.liveBadgeLabel || "Live";
        topRight.appendChild(badge);
      }
      topRow.appendChild(topRight);

      const body = document.createElement("div");
      body.className = "on-now-body";

      const titleEl = document.createElement("h3");
      titleEl.className = "live-program-title";
      titleEl.textContent = item.currentTitle || item.noScheduleLabel;
      if (!item.currentTitle) titleEl.classList.add("is-muted");
      body.appendChild(titleEl);

      if (item.nextTitle || item.nextTime) {
        const nextEl = document.createElement("p");
        nextEl.className = "live-program-subheading on-now-next";
        nextEl.textContent = `${item.upNextLabel}: ${[item.nextTime, item.nextTitle].filter(Boolean).join(" · ")}`;
        body.appendChild(nextEl);
      }

      const actions = document.createElement("div");
      actions.className = "canvas-card-actions";
      if (item.hasLiveStream) {
        const liveBtn = document.createElement("button");
        liveBtn.type = "button";
        liveBtn.className = item.isStreamingNow ? "btn btn-primary" : "btn";
        liveBtn.dataset.onNowAction = "live";
        liveBtn.dataset.stationId = item.stationId;
        liveBtn.textContent = item.isStreamingNow ? item.stopLabel : item.listenLiveLabel;
        actions.appendChild(liveBtn);
      }
      const schedBtn = document.createElement("button");
      schedBtn.type = "button";
      schedBtn.className = "btn";
      schedBtn.dataset.onNowAction = "schedule";
      schedBtn.dataset.stationId = item.stationId;
      schedBtn.textContent = item.scheduleLabel;
      actions.appendChild(schedBtn);

      card.append(topRow, body, actions);
      track.appendChild(card);
    }

    this.gridEl.replaceChildren(track);
  }
}
