/**
 * Shared domain-agnostic inline carousel player renderer & unified SVG icon pack.
 *
 * Used by schedules, favorites, and regular-program episode tiles so all player controls
 * share one consistent icon style, animated playing indicator, sleep timer, and multi-track queue.
 */

const SVG_NS = "http://www.w3.org/2000/svg";

function createSvg(viewBox, className, attrs = {}) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", viewBox);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", className);
  for (const [k, v] of Object.entries(attrs)) {
    svg.setAttribute(k, v);
  }
  return svg;
}

function addSvgEl(parent, tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, v);
  }
  parent.appendChild(el);
  return el;
}

/**
 * Create a consistent player transport SVG icon.
 * @param {"play" | "pause" | "loading" | "playing" | "prev" | "next" | "rew" | "fwd" | "sleep"} name
 * @param {string} [className="player-svg-icon"]
 * @returns {SVGSVGElement}
 */
export function createPlayerIcon(name, className = "player-svg-icon") {
  const strokeAttrs = {
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "2",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
  };
  if (name === "play") {
    const svg = createSvg("0 0 24 24", `${className} icon-play`, strokeAttrs);
    addSvgEl(svg, "polygon", { points: "7 4 19 12 7 20 7 4", fill: "currentColor" });
    return svg;
  }
  if (name === "pause") {
    const svg = createSvg("0 0 24 24", `${className} icon-pause`, strokeAttrs);
    addSvgEl(svg, "rect", { x: "6", y: "4", width: "4", height: "16", rx: "1", fill: "currentColor" });
    addSvgEl(svg, "rect", { x: "14", y: "4", width: "4", height: "16", rx: "1", fill: "currentColor" });
    return svg;
  }
  if (name === "loading") {
    // 3-dot sequential pulse aligned with the 3-bar equalizer silhouette while buffering.
    const svg = createSvg("0 0 24 24", `${className} icon-loading-dots`, { fill: "currentColor" });
    addSvgEl(svg, "circle", { class: "loading-dot loading-dot-1", cx: "6", cy: "12", r: "2.2" });
    addSvgEl(svg, "circle", { class: "loading-dot loading-dot-2", cx: "12", cy: "12", r: "2.2" });
    addSvgEl(svg, "circle", { class: "loading-dot loading-dot-3", cx: "18", cy: "12", r: "2.2" });
    return svg;
  }
  if (name === "playing") {
    // Animated 3-bar equalizer SVG for active audio playback (respects prefers-reduced-motion).
    const svg = createSvg("0 0 24 24", `${className} icon-playing-eq`, { fill: "currentColor" });
    addSvgEl(svg, "rect", { class: "eq-bar eq-bar-1", x: "4", y: "6", width: "4", height: "14", rx: "1.5" });
    addSvgEl(svg, "rect", { class: "eq-bar eq-bar-2", x: "10", y: "3", width: "4", height: "17", rx: "1.5" });
    addSvgEl(svg, "rect", { class: "eq-bar eq-bar-3", x: "16", y: "8", width: "4", height: "12", rx: "1.5" });
    return svg;
  }
  if (name === "prev") {
    const svg = createSvg("0 0 24 24", className, strokeAttrs);
    addSvgEl(svg, "line", { x1: "5", y1: "5", x2: "5", y2: "19" });
    addSvgEl(svg, "polygon", { points: "19 5 9 12 19 19 19 5", fill: "currentColor" });
    return svg;
  }
  if (name === "next") {
    const svg = createSvg("0 0 24 24", className, strokeAttrs);
    addSvgEl(svg, "line", { x1: "19", y1: "5", x2: "19", y2: "19" });
    addSvgEl(svg, "polygon", { points: "5 5 15 12 5 19 5 5", fill: "currentColor" });
    return svg;
  }
  if (name === "rew") {
    const svg = createSvg("0 0 24 24", className, strokeAttrs);
    addSvgEl(svg, "polyline", { points: "11 17 6 12 11 7" });
    addSvgEl(svg, "polyline", { points: "18 17 13 12 18 7" });
    return svg;
  }
  if (name === "fwd") {
    const svg = createSvg("0 0 24 24", className, strokeAttrs);
    addSvgEl(svg, "polyline", { points: "13 17 18 12 13 7" });
    addSvgEl(svg, "polyline", { points: "6 17 11 12 6 7" });
    return svg;
  }
  if (name === "autoplay") {
    const svg = createSvg("0 0 24 24", className, strokeAttrs);
    addSvgEl(svg, "polyline", { points: "17 2 21 6 17 10" });
    addSvgEl(svg, "path", { d: "M3 11V9a4 4 0 0 1 4-4h14" });
    addSvgEl(svg, "polygon", { points: "10 13 16 16.5 10 20 10 13", fill: "currentColor" });
    return svg;
  }
  if (name === "download") {
    const svg = createSvg("0 0 24 24", className, strokeAttrs);
    addSvgEl(svg, "path", { d: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" });
    addSvgEl(svg, "polyline", { points: "7 10 12 15 17 10" });
    addSvgEl(svg, "line", { x1: "12", y1: "15", x2: "12", y2: "3" });
    return svg;
  }
  if (name === "remind") {
    const svg = createSvg("0 0 24 24", className, strokeAttrs);
    addSvgEl(svg, "path", { d: "M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" });
    addSvgEl(svg, "path", { d: "M13.73 21a2 2 0 0 1-3.46 0" });
    return svg;
  }
  // sleep (moon)
  const svg = createSvg("0 0 24 24", className, strokeAttrs);
  addSvgEl(svg, "path", { d: "M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" });
  return svg;
}

export function formatPlaybackRate(rate) {
  const safe = Number.isFinite(Number(rate)) && Number(rate) > 0 ? Math.round(Number(rate) * 100) / 100 : 1;
  return `${safe}×`;
}

export function formatClockSeconds(totalSeconds) {
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return "0:00";
  const rounded = Math.floor(totalSeconds);
  const hours = Math.floor(rounded / 3600);
  const minutes = Math.floor((rounded % 3600) / 60);
  const seconds = rounded % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${minutes}:${pad(seconds)}`;
}

function resolveToggleState(snap) {
  if (snap?.archiveLoading) return "loading";
  if (snap?.archivePlaying) return "playing";
  return "paused";
}

function renderToggleButtonContent(btn, stateOrBool) {
  const state =
    typeof stateOrBool === "string"
      ? stateOrBool
      : stateOrBool
        ? "playing"
        : "paused";
  const isPlaying = state === "playing";
  const isLoading = state === "loading";
  btn.dataset.playState = state;
  btn.setAttribute("aria-pressed", String(isPlaying || isLoading));
  btn.setAttribute("aria-busy", String(isLoading));
  btn.setAttribute("aria-label", isLoading ? "Loading audio" : isPlaying ? "Pause" : "Play");
  btn.classList.toggle("is-playing", isPlaying);
  btn.classList.toggle("is-loading", isLoading);
  btn.replaceChildren(createPlayerIcon(isLoading ? "loading" : isPlaying ? "playing" : "play"));
}

function renderSleepButtonContent(btn, sleepMinutes) {
  const mins = Math.max(0, Number(sleepMinutes) || 0);
  btn.setAttribute("aria-pressed", String(mins > 0));
  const desc = mins > 0 ? `Sleep after ${mins} min` : "Sleep timer";
  btn.setAttribute("aria-label", desc);
  btn.title = desc;
  if (mins > 0) {
    const span = document.createElement("span");
    span.className = "inline-sleep-label";
    span.textContent = `${mins}m`;
    btn.replaceChildren(createPlayerIcon("sleep"), span);
  } else {
    btn.replaceChildren(createPlayerIcon("sleep"));
  }
}

function renderSpeedButtonContent(btn, playbackRate) {
  const rate = Number.isFinite(Number(playbackRate)) && Number(playbackRate) > 0 ? Number(playbackRate) : 1;
  const label = formatPlaybackRate(rate);
  const isCustom = Math.abs(rate - 1) > 0.001;
  btn.setAttribute("aria-pressed", String(isCustom));
  btn.classList.toggle("is-active", isCustom);
  const desc = `Playback speed: ${label} (click to cycle)`;
  btn.setAttribute("aria-label", desc);
  btn.title = desc;
  btn.textContent = label;
}

function renderAutoPlayButtonContent(btn, autoPlayNext) {
  const enabled = Boolean(autoPlayNext);
  btn.setAttribute("aria-pressed", String(enabled));
  btn.classList.toggle("is-active", enabled);
  const desc = enabled ? "Catch-up auto-play ON (plays next recorded slot)" : "Catch-up auto-play OFF";
  btn.setAttribute("aria-label", desc);
  btn.title = desc;
  const label = document.createElement("span");
  label.className = "inline-autoplay-label";
  label.textContent = "Auto";
  btn.replaceChildren(createPlayerIcon("autoplay"), label);
}

/**
 * Build the complete integrated inline player panel inside the active carousel tile.
 */
export function buildInlineCardPlayer(snap) {
  const wrap = document.createElement("div");
  wrap.className = "inline-card-player ui-anim-enter";

  const controls = document.createElement("div");
  controls.className = "inline-player-controls";

  const step = Math.max(1, Math.round(Number(snap.seekStepSeconds) || 30));
  const multiTrack = Number(snap.queueLength) > 1;

  if (multiTrack) {
    const prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "btn inline-player-btn inline-player-prev";
    prevBtn.dataset.inlinePlayerAction = "prev";
    prevBtn.disabled = Number(snap.trackIndex) <= 0;
    prevBtn.setAttribute("aria-label", "Previous track");
    prevBtn.appendChild(createPlayerIcon("prev"));
    controls.appendChild(prevBtn);
  }

  const rewBtn = document.createElement("button");
  rewBtn.type = "button";
  rewBtn.className = "btn inline-player-btn";
  rewBtn.dataset.inlinePlayerAction = "rew";
  rewBtn.setAttribute("aria-label", `Rewind ${step} seconds`);
  const rewText = document.createElement("span");
  rewText.textContent = `${step}s`;
  rewBtn.append(createPlayerIcon("rew"), rewText);
  controls.appendChild(rewBtn);

  const playBtn = document.createElement("button");
  playBtn.type = "button";
  playBtn.className = "btn btn-primary inline-player-btn inline-player-toggle";
  playBtn.dataset.inlinePlayerAction = "toggle";
  renderToggleButtonContent(playBtn, resolveToggleState(snap));
  controls.appendChild(playBtn);

  const fwdBtn = document.createElement("button");
  fwdBtn.type = "button";
  fwdBtn.className = "btn inline-player-btn";
  fwdBtn.dataset.inlinePlayerAction = "fwd";
  fwdBtn.setAttribute("aria-label", `Forward ${step} seconds`);
  const fwdText = document.createElement("span");
  fwdText.textContent = `${step}s`;
  fwdBtn.append(fwdText, createPlayerIcon("fwd"));
  controls.appendChild(fwdBtn);

  if (multiTrack) {
    const nextBtn = document.createElement("button");
    nextBtn.type = "button";
    nextBtn.className = "btn inline-player-btn inline-player-next";
    nextBtn.dataset.inlinePlayerAction = "next";
    nextBtn.disabled = Number(snap.trackIndex) >= Number(snap.queueLength) - 1;
    nextBtn.setAttribute("aria-label", "Next track");
    nextBtn.appendChild(createPlayerIcon("next"));
    controls.appendChild(nextBtn);
  }

  const sleepBtn = document.createElement("button");
  sleepBtn.type = "button";
  sleepBtn.className = "btn inline-player-btn inline-player-sleep";
  sleepBtn.dataset.inlinePlayerAction = "sleep";
  renderSleepButtonContent(sleepBtn, snap.sleepMinutes);
  controls.appendChild(sleepBtn);

  const speedBtn = document.createElement("button");
  speedBtn.type = "button";
  speedBtn.className = "btn inline-player-btn inline-player-speed";
  speedBtn.dataset.inlinePlayerAction = "speed";
  renderSpeedButtonContent(speedBtn, snap.playbackRate);
  controls.appendChild(speedBtn);

  const autoPlayBtn = document.createElement("button");
  autoPlayBtn.type = "button";
  autoPlayBtn.className = "btn inline-player-btn inline-player-autoplay";
  autoPlayBtn.dataset.inlinePlayerAction = "autoplay";
  renderAutoPlayButtonContent(autoPlayBtn, snap.autoPlayNext);
  controls.appendChild(autoPlayBtn);

  const dlBtn = document.createElement("button");
  dlBtn.type = "button";
  dlBtn.className = "btn inline-player-btn inline-player-download";
  dlBtn.dataset.inlinePlayerAction = "download";
  dlBtn.setAttribute("aria-label", "Download with metadata");
  dlBtn.title = "Download with metadata";
  dlBtn.appendChild(createPlayerIcon("download"));
  controls.appendChild(dlBtn);

  const remindBtn = document.createElement("button");
  remindBtn.type = "button";
  remindBtn.className = "btn inline-player-btn inline-player-remind";
  remindBtn.dataset.inlinePlayerAction = "remind";
  remindBtn.setAttribute("aria-label", "Add future program reminder");
  remindBtn.title = "Add future program reminder";
  remindBtn.appendChild(createPlayerIcon("remind"));
  controls.appendChild(remindBtn);

  const seekRow = document.createElement("div");
  seekRow.className = "inline-player-seek-row";

  const curEl = document.createElement("span");
  curEl.className = "inline-player-current";
  curEl.textContent = formatClockSeconds(snap.currentTime);

  const seekEl = document.createElement("input");
  seekEl.type = "range";
  seekEl.className = "inline-player-seek";
  const safeDuration = Number.isFinite(snap.duration) && snap.duration > 0 ? snap.duration : 0;
  seekEl.min = "0";
  seekEl.max = String(safeDuration);
  seekEl.step = "1";
  seekEl.value = String(Math.min(safeDuration, Math.max(0, snap.currentTime || 0)));
  seekEl.setAttribute("aria-label", "Seek");

  const durEl = document.createElement("span");
  durEl.className = "inline-player-duration";
  durEl.textContent = formatClockSeconds(snap.duration);

  seekRow.append(curEl, seekEl, durEl);
  wrap.append(controls, seekRow);

  if (multiTrack && Array.isArray(snap.queue) && snap.queue.length > 1) {
    const queueRow = document.createElement("div");
    queueRow.className = "inline-player-queue";
    snap.queue.forEach((track, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "inline-queue-pill";
      if (idx === Number(snap.trackIndex)) btn.classList.add("is-active");
      btn.dataset.inlinePlayerAction = "select-track";
      btn.dataset.trackIndex = String(idx);
      btn.textContent = `${idx + 1}`;
      btn.title = track.label || `Part ${idx + 1}`;
      btn.setAttribute("aria-label", track.label || `Track ${idx + 1}`);
      queueRow.appendChild(btn);
    });
    wrap.appendChild(queueRow);
  }

  return wrap;
}

/**
 * Update an already-mounted `.inline-card-player` inside `containerEl` in-place.
 */
export function updateInlineCardPlayer(containerEl, snapshot) {
  if (!containerEl || !snapshot) return;
  const panel = containerEl.querySelector(".inline-card-player");
  if (!panel) return;
  const toggleBtn = panel.querySelector(".inline-player-toggle");
  if (toggleBtn) {
    const prevState = toggleBtn.dataset.playState || (toggleBtn.classList.contains("is-playing") ? "playing" : "paused");
    const nextState = resolveToggleState(snapshot);
    if (prevState !== nextState) {
      renderToggleButtonContent(toggleBtn, nextState);
    }
  }
  const prevBtn = panel.querySelector(".inline-player-prev");
  if (prevBtn) prevBtn.disabled = Number(snapshot.trackIndex) <= 0;
  const nextBtn = panel.querySelector(".inline-player-next");
  if (nextBtn) nextBtn.disabled = Number(snapshot.trackIndex) >= Number(snapshot.queueLength) - 1;
  const sleepBtn = panel.querySelector(".inline-player-sleep");
  if (sleepBtn) renderSleepButtonContent(sleepBtn, snapshot.sleepMinutes);
  const speedBtn = panel.querySelector(".inline-player-speed");
  if (speedBtn) renderSpeedButtonContent(speedBtn, snapshot.playbackRate);
  const autoPlayBtn = panel.querySelector(".inline-player-autoplay");
  if (autoPlayBtn) renderAutoPlayButtonContent(autoPlayBtn, snapshot.autoPlayNext);
  const seekEl = panel.querySelector(".inline-player-seek");
  if (seekEl) {
    const safeDuration = Number.isFinite(snapshot.duration) && snapshot.duration > 0 ? snapshot.duration : 0;
    seekEl.max = String(safeDuration);
    seekEl.value = String(Math.min(safeDuration, Math.max(0, snapshot.currentTime || 0)));
  }
  const curEl = panel.querySelector(".inline-player-current");
  if (curEl) curEl.textContent = formatClockSeconds(snapshot.currentTime);
  const durEl = panel.querySelector(".inline-player-duration");
  if (durEl) durEl.textContent = formatClockSeconds(snapshot.duration);
  for (const pill of panel.querySelectorAll(".inline-queue-pill")) {
    pill.classList.toggle("is-active", Number(pill.dataset.trackIndex) === Number(snapshot.trackIndex));
  }
}
