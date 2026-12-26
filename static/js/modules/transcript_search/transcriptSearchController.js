/**
 * Controller for listener-facing transcript full-text search.
 */

import { transcriptSearchApi } from "./transcriptSearchApi.js";

export class TranscriptSearchController {
  constructor(view, options = {}) {
    this.view = view;
    this.getLang = options.getLang || (() => "kn");
    this.getStations = options.getStations || (() => []);
    this.onJumpToSlot = options.onJumpToSlot || null;
    this.onPlaySlot = options.onPlaySlot || null;

    this.results = [];
    this.lastQuery = "";
    this._searchToken = 0;
  }

  refreshStationOptions() {
    this.view.renderStationOptions(this.getStations(), {
      lang: this.getLang(),
      allLabel: this.getLang() === "kn" ? "ಎಲ್ಲಾ ನಿಲ್ದಾಣಗಳು" : "All stations",
    });
  }

  refreshView() {
    this.refreshStationOptions();
    if (this.results.length) {
      this.view.renderResults(this.results, { lang: this.getLang() });
    }
  }

  async runSearch() {
    const query = (this.view.queryInput?.value || "").trim();
    if (query.length < 2) {
      this.results = [];
      this.lastQuery = "";
      this.view.setStatus("Enter at least 2 characters (Kannada or English) to search spoken transcripts.");
      this.view.renderResults([], { lang: this.getLang() });
      return;
    }

    const token = ++this._searchToken;
    this.lastQuery = query;
    this.view.setStatus("Searching transcripts…");

    try {
      const data = await transcriptSearchApi.search({
        q: query,
        stationId: this.view.stationSelect?.value || "",
        lang: this.view.langSelect?.value || "all",
        recordedOnly: Boolean(this.view.recordedOnlyCheckbox?.checked),
        limit: 30,
      });
      if (token !== this._searchToken) return;
      this.results = Array.isArray(data?.results) ? data.results : [];
      const filesCount = Number(data?.total_indexed_files || 0);
      this.view.setStatus(
        `${this.results.length} match${this.results.length === 1 ? "" : "es"} across ${filesCount} indexed transcripts`,
      );
      this.view.renderResults(this.results, {
        lang: this.getLang(),
        emptyMessage: "No matching spoken content found. Try a shorter keyword or switch language filter.",
      });
    } catch (err) {
      if (token !== this._searchToken) return;
      this.results = [];
      this.view.setStatus(err?.message || "Transcript search failed.");
      this.view.renderResults([], { lang: this.getLang() });
    }
  }

  bindEvents() {
    this.view.formEl?.addEventListener("submit", (event) => {
      event.preventDefault();
      this.runSearch();
    });

    const rerunIfQuery = () => {
      if ((this.view.queryInput?.value || "").trim().length >= 2) {
        this.runSearch();
      }
    };
    this.view.stationSelect?.addEventListener("change", rerunIfQuery);
    this.view.langSelect?.addEventListener("change", rerunIfQuery);
    this.view.recordedOnlyCheckbox?.addEventListener("change", rerunIfQuery);

    this.view.resultsEl?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-hit-action]");
      if (!btn) return;
      const idx = Number(btn.dataset.hitIndex);
      const hit = this.results[idx];
      if (!hit) return;
      if (btn.dataset.hitAction === "jump") {
        this.onJumpToSlot?.(hit);
      } else if (btn.dataset.hitAction === "play") {
        this.onPlaySlot?.(hit);
      }
    });
  }
}
