/**
 * Pure DOM Humble View for listener-facing transcript full-text search.
 */

import { formatShortDate } from "../../core/dateFormat.js";

function renderHighlightedSnippet(snippet, matchRanges = []) {
  const frag = document.createDocumentFragment();
  const text = String(snippet || "");
  if (!Array.isArray(matchRanges) || !matchRanges.length) {
    frag.appendChild(document.createTextNode(text));
    return frag;
  }
  let cursor = 0;
  for (const pair of matchRanges) {
    if (!Array.isArray(pair) || pair.length !== 2) continue;
    const start = Math.max(cursor, Number(pair[0]) || 0);
    const end = Math.min(text.length, Number(pair[1]) || 0);
    if (end <= start) continue;
    if (start > cursor) {
      frag.appendChild(document.createTextNode(text.slice(cursor, start)));
    }
    const mark = document.createElement("mark");
    mark.className = "transcript-search-mark";
    mark.textContent = text.slice(start, end);
    frag.appendChild(mark);
    cursor = end;
  }
  if (cursor < text.length) {
    frag.appendChild(document.createTextNode(text.slice(cursor)));
  }
  return frag;
}

export class TranscriptSearchView {
  constructor(dom) {
    this.panelEl = dom.panelEl || null;
    this.formEl = dom.formEl || null;
    this.queryInput = dom.queryInput || null;
    this.stationSelect = dom.stationSelect || null;
    this.langSelect = dom.langSelect || null;
    this.recordedOnlyCheckbox = dom.recordedOnlyCheckbox || null;
    this.statusEl = dom.statusEl || null;
    this.resultsEl = dom.resultsEl || null;
  }

  renderStationOptions(stations = [], { lang = "kn", allLabel = "All stations" } = {}) {
    if (!this.stationSelect) return;
    const current = this.stationSelect.value;
    const options = [new Option(allLabel, "")];
    for (const st of stations) {
      const label =
        lang === "kn"
          ? st.name_kn || st.name || st.id
          : st.name || st.name_kn || st.id;
      options.push(new Option(label, st.id));
    }
    this.stationSelect.replaceChildren(...options);
    if (current && options.some((opt) => opt.value === current)) {
      this.stationSelect.value = current;
    }
  }

  setStatus(message = "") {
    if (this.statusEl) {
      this.statusEl.textContent = message || "";
    }
  }

  focusInput() {
    this.queryInput?.focus();
  }

  renderResults(results = [], { lang = "kn", emptyMessage = "" } = {}) {
    if (!this.resultsEl) return;
    if (!results.length) {
      if (emptyMessage) {
        const p = document.createElement("p");
        p.className = "status-text";
        p.textContent = emptyMessage;
        this.resultsEl.replaceChildren(p);
      } else {
        this.resultsEl.replaceChildren();
      }
      return;
    }

    const cards = results.map((hit, index) => {
      const card = document.createElement("article");
      card.className = "transcript-hit-card";
      card.dataset.hitIndex = String(index);

      const header = document.createElement("div");
      header.className = "transcript-hit-header";

      const meta = document.createElement("div");
      meta.className = "transcript-hit-meta";
      const stationLabel =
        lang === "kn"
          ? hit.station_name_kn || hit.station_name || hit.station_id
          : hit.station_name || hit.station_name_kn || hit.station_id;
      const dateLabel = hit.date ? formatShortDate(hit.date, lang) : "";
      const timeLabel = hit.time || "";
      meta.textContent = [stationLabel, dateLabel, timeLabel].filter(Boolean).join(" · ");

      const badges = document.createElement("div");
      badges.className = "transcript-hit-badges";

      const langBadge = document.createElement("span");
      langBadge.className = "reminder-badge";
      langBadge.textContent = hit.lang === "kn" ? "ಕನ್ನಡ" : "English";
      badges.appendChild(langBadge);

      if (hit.has_recording) {
        const recBadge = document.createElement("span");
        recBadge.className = "reminder-badge is-repeat";
        recBadge.textContent = "Recorded";
        badges.appendChild(recBadge);
      }

      header.append(meta, badges);
      card.appendChild(header);

      const progTitle =
        lang === "kn"
          ? hit.program_kn || hit.program_en || hit.program_rom
          : hit.program_en || hit.program_kn || hit.program_rom;
      if (progTitle) {
        const titleEl = document.createElement("h4");
        titleEl.className = "transcript-hit-title";
        titleEl.textContent = progTitle;
        card.appendChild(titleEl);
      }

      const snippetEl = document.createElement("p");
      snippetEl.className = "transcript-hit-snippet";
      snippetEl.appendChild(renderHighlightedSnippet(hit.snippet, hit.match_ranges));
      card.appendChild(snippetEl);

      const actions = document.createElement("div");
      actions.className = "transcript-hit-actions";

      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.className = "btn btn-sm";
      jumpBtn.dataset.hitAction = "jump";
      jumpBtn.dataset.hitIndex = String(index);
      jumpBtn.textContent = "Jump to Slot";
      actions.appendChild(jumpBtn);

      if (hit.has_recording) {
        const playBtn = document.createElement("button");
        playBtn.type = "button";
        playBtn.className = "btn btn-sm btn-primary";
        playBtn.dataset.hitAction = "play";
        playBtn.dataset.hitIndex = String(index);
        playBtn.textContent = "Play Broadcast";
        actions.appendChild(playBtn);
      }

      card.appendChild(actions);
      return card;
    });

    this.resultsEl.replaceChildren(...cards);
  }
}
