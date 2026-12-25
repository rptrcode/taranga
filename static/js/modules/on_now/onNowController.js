/**
 * Controller for the Multi-Station "What's On Now" Live Overview Grid.
 */

import { formatShortDate } from "../../core/dateFormat.js";
import { pickStrictLocalizedText, pickStrictStationLabel } from "../../core/langFilter.js";
import { translateUi } from "../../core/uiStrings.js";
import { onNowApi } from "./onNowApi.js";

const AUTO_REFRESH_MS = 60_000;

export class OnNowController {
  constructor(view, options = {}) {
    this.view = view;
    this.getLang = options.getLang || (() => "kn");
    this.getUiStrings = options.getUiStrings || (() => ({}));
    this.getActiveLiveStationId = options.getActiveLiveStationId || (() => null);

    this.latestPayload = null;
    this._refreshTimer = null;
    this._isOpen = false;
  }

  async open() {
    this._isOpen = true;
    await this.refresh();
    this._scheduleRefresh();
  }

  close() {
    this._isOpen = false;
    if (this._refreshTimer !== null) {
      clearInterval(this._refreshTimer);
      this._refreshTimer = null;
    }
  }

  _scheduleRefresh() {
    if (this._refreshTimer !== null) clearInterval(this._refreshTimer);
    this._refreshTimer = setInterval(() => {
      if (this._isOpen) {
        this.refresh().catch((err) => console.warn("On-Now auto-refresh failed:", err));
      }
    }, AUTO_REFRESH_MS);
  }

  async refresh() {
    this.view.renderStatus("Loading…");
    try {
      this.latestPayload = await onNowApi.getOnNow();
      this.view.renderStatus("");
      this.refreshView();
    } catch (err) {
      console.warn("Failed to load On-Now grid:", err);
      this.view.renderStatus("Could not load live station overview.");
    }
  }

  refreshView() {
    if (!this.latestPayload) return;
    const lang = this.getLang();
    const strings = this.getUiStrings();
    const liveStationId = this.getActiveLiveStationId();

    const dateLabel = this.latestPayload.date ? formatShortDate(this.latestPayload.date, lang) : "";
    const clockLabel = [dateLabel, this.latestPayload.time ? `${this.latestPayload.time} IST` : ""]
      .filter(Boolean)
      .join(" · ");
    this.view.renderClock(clockLabel);

    const noScheduleLabel = translateUi(strings, lang, "no_schedule_available", "No schedule available at this point");
    const upNextLabel = translateUi(strings, lang, "up_next", "Up next");
    const listenLiveLabel = translateUi(strings, lang, "listen_live", "Listen Live");
    const stopLabel = translateUi(strings, lang, "stop", "Stop");
    const scheduleLabel = translateUi(strings, lang, "open_schedule", "Schedule");
    const liveBadgeLabel = translateUi(strings, lang, "live", "Live");

    const rows = (this.latestPayload.stations || []).map((st) => {
      const stationLabel = pickStrictStationLabel(
        { id: st.station_id, name: st.name, name_kn: st.name_kn },
        lang,
      );
      const currentTitle = st.current
        ? pickStrictLocalizedText({ kn: st.current.kn, en: st.current.en, rom: st.current.rom }, lang)
        : "";
      const nextTitle = st.next
        ? pickStrictLocalizedText({ kn: st.next.kn, en: st.next.en, rom: st.next.rom }, lang)
        : "";
      return {
        stationId: st.station_id,
        stationLabel: stationLabel || st.name || st.station_id,
        iconSvg: st.icon_svg || "",
        hasLiveStream: Boolean(st.has_live_stream),
        isStreamingNow: Boolean(liveStationId && liveStationId === st.station_id),
        currentTime: st.current?.time || "",
        currentTitle,
        nextTime: st.next?.time || "",
        nextTitle,
        noScheduleLabel,
        upNextLabel,
        listenLiveLabel,
        stopLabel,
        scheduleLabel,
        liveBadgeLabel,
      };
    });

    this.view.renderStations(rows);
  }

  bindEvents(dom, { onTogglePanel, onStartLive, onStopLive, onOpenSchedule } = {}) {
    dom.openBtn?.addEventListener("click", () => {
      const opened = onTogglePanel?.();
      if (opened) this.open();
      else this.close();
    });
    dom.refreshBtn?.addEventListener("click", () => {
      this.refresh().catch((err) => console.warn("Manual On-Now refresh failed:", err));
    });
    dom.gridEl?.addEventListener("click", (event) => {
      const actionBtn = event.target.closest("[data-on-now-action]");
      if (actionBtn) {
        event.stopPropagation();
        const stationId = actionBtn.dataset.stationId || "";
        const action = actionBtn.dataset.onNowAction;
        if (action === "live" && stationId) {
          if (this.getActiveLiveStationId() === stationId) {
            onStopLive?.();
          } else {
            onStartLive?.(stationId);
          }
        } else if (action === "schedule" && stationId) {
          onOpenSchedule?.(stationId);
        }
        return;
      }
      const card = event.target.closest(".on-now-card[data-station-id]");
      if (!card) return;
      const stationId = card.dataset.stationId;
      if (card.dataset.hasLive === "true") {
        if (this.getActiveLiveStationId() === stationId) {
          onStopLive?.();
        } else {
          onStartLive?.(stationId);
        }
      } else {
        onOpenSchedule?.(stationId);
      }
    });
  }
}
