/**
 * Humble View for the Sync Jobs, Colab Quota, Live SSE Logs & Recurring Schedules panel.
 * Renders provided state and delegates user intents to SyncJobsController via callbacks.
 */

const ALL_STAGES = ["pull", "prep", "colab", "extract"];
const WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "className") node.className = v;
    else if (k === "textContent") node.textContent = String(v);
    else if (k === "checked" || k === "disabled" || k === "hidden" || k === "selected") node[k] = Boolean(v);
    else if (k === "value") node.value = String(v);
    else node.setAttribute(k, String(v));
  }
  for (const child of children) {
    if (child === null || child === undefined) continue;
    node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}

function fmtIso(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export class SyncJobsView {
  constructor({ panelEl, statusEl, bodyEl, navBtn }) {
    this.panelEl = panelEl;
    this.statusEl = statusEl;
    this.bodyEl = bodyEl;
    this.navBtn = navBtn;
    this._logBoxEl = null;
    this._stageBarEl = null;
    this._liveTitleEl = null;
    this._colabCardEl = null;
  }

  setActiveIndicator(hasActiveJob) {
    if (!this.navBtn) return;
    this.navBtn.classList.toggle("is-sync-active", Boolean(hasActiveJob));
  }

  setBanner(text, { isError = false } = {}) {
    if (!this.statusEl) return;
    this.statusEl.textContent = text || "";
    this.statusEl.classList.toggle("is-error", Boolean(isError));
  }

  appendLogChunk(text, { autoScroll = true } = {}) {
    if (!this._logBoxEl) return;
    if (this._logBoxEl.dataset.placeholder === "1") {
      this._logBoxEl.textContent = "";
      delete this._logBoxEl.dataset.placeholder;
    }
    this._logBoxEl.textContent += text;
    if (autoScroll) {
      this._logBoxEl.scrollTop = this._logBoxEl.scrollHeight;
    }
  }

  setLogText(text, { placeholder = false } = {}) {
    if (!this._logBoxEl) return;
    this._logBoxEl.textContent = text;
    if (placeholder) this._logBoxEl.dataset.placeholder = "1";
    else delete this._logBoxEl.dataset.placeholder;
  }

  updateLiveJobStatus(job) {
    if (!job) return;
    if (this._liveTitleEl) {
      this._liveTitleEl.textContent = `Job #${job.id} — ${job.title} [${job.status}]`;
    }
    if (this._stageBarEl) {
      this._renderStagePills(this._stageBarEl, job);
    }
  }

  _renderStagePills(stageBar, job) {
    stageBar.innerHTML = "";
    const stages = (job.params && job.params.stages) || ALL_STAGES;
    const doneSet = new Set(job.completed_stages || []);
    for (const stg of stages) {
      let cls = "sync-stage-pill";
      let icon = "○";
      if (doneSet.has(stg)) {
        cls += " done";
        icon = "✓";
      } else if (job.current_stage === stg) {
        cls += job.status === "failed" || job.status === "cancelled" ? " failed" : " running";
        icon = job.status === "failed" || job.status === "cancelled" ? "✗" : "⟳";
      }
      stageBar.appendChild(el("span", { className: cls, textContent: `${icon} ${stg}` }));
    }
  }

  renderColabCard(colabUsage, colabCfg) {
    if (!this._colabCardEl) return;
    this._colabCardEl.innerHTML = "";
    const defGpu = colabCfg?.default_gpu || "L4";
    this._colabCardEl.appendChild(el("div", { className: "sync-metric-label", textContent: "⚡ Colab Quota & GPU" }));
    if (colabUsage && colabUsage.available && colabUsage.balance_cu != null) {
      const parts = [];
      if (colabUsage.usage_rate_text) parts.push(`Rate: ${colabUsage.usage_rate_text}`);
      if (colabUsage.est_hours_remaining != null) parts.push(`~${colabUsage.est_hours_remaining}h left`);
      if (colabUsage.active_assignments != null) parts.push(`Active: ${colabUsage.active_assignments}`);
      parts.push(`GPU: ${defGpu}`);
      this._colabCardEl.appendChild(
        el("div", { className: "sync-metric-value", textContent: `${Number(colabUsage.balance_cu).toFixed(2)} CU` }),
      );
      this._colabCardEl.appendChild(el("div", { className: "sync-metric-sub", textContent: parts.join(" · ") }));
      return;
    }
    const errText = colabUsage?.error || "Run `colab usage` to sign in";
    this._colabCardEl.appendChild(el("div", { className: "sync-metric-value", textContent: "—" }));
    this._colabCardEl.appendChild(
      el("div", { className: "sync-metric-sub", title: errText, textContent: `${errText.slice(0, 48)} · GPU: ${defGpu}` }),
    );
  }

  render(state, handlers) {
    if (!this.bodyEl) return;
    this.bodyEl.innerHTML = "";

    const wrap = el("div", { className: "sync-wrap" });
    wrap.appendChild(this._buildStatusSection(state, handlers));
    wrap.appendChild(this._buildLauncherSection(state, handlers));
    wrap.appendChild(this._buildLiveLogSection(state, handlers));
    wrap.appendChild(this._buildSchedulesSection(state, handlers));
    wrap.appendChild(this._buildHistorySection(state, handlers));
    this.bodyEl.appendChild(wrap);
  }

  _buildStatusSection(state, handlers) {
    const st = state.status || {};
    const arc = st.archive || {};
    const wavs = st.pending_wavs || {};
    const cache = st.extract_cache || {};
    const pull = st.remote_pull || {};
    const cacheStations = cache.stations || [];
    const upToDateCount = cacheStations.filter((s) => s.up_to_date).length;
    const wavBreakdown = (wavs.by_station || []).map((x) => `${x.station}: ${x.count}`).join(" · ");

    const pruneBtn = el("button", { type: "button", className: "btn", textContent: "🧹 Prune Logs" });
    pruneBtn.addEventListener("click", () => handlers.onPruneLogs?.());

    const refreshBtn = el("button", { type: "button", className: "btn", textContent: "↻ Refresh" });
    refreshBtn.addEventListener("click", () => handlers.onRefresh());

    const colabCard = el("div", { className: "sync-metric", "data-metric": "colab" });
    this._colabCardEl = colabCard;
    this.renderColabCard(state.colabUsage, st.colab);

    const grid = el("div", { className: "sync-status-grid" }, [
      el("div", { className: "sync-metric", "data-metric": "archive" }, [
        el("div", { className: "sync-metric-label", textContent: "📁 Local Archive Days" }),
        el("div", { className: "sync-metric-value", textContent: arc.day_count ?? "—" }),
        el("div", {
          className: "sync-metric-sub",
          textContent: arc.latest_day ? `Latest: ${arc.latest_day}` : arc.exists ? "0 day folders" : "Archive dir missing",
        }),
      ]),
      el("div", { className: "sync-metric", "data-metric": "wavs" }, [
        el("div", { className: "sync-metric-label", textContent: "🎙 Pending Colab WAVs" }),
        el("div", { className: "sync-metric-value", textContent: wavs.total ?? 0 }),
        el("div", { className: "sync-metric-sub", textContent: wavBreakdown || "Queue empty" }),
      ]),
      el("div", { className: "sync-metric", "data-metric": "cache" }, [
        el("div", { className: "sync-metric-label", textContent: "🗂 Schedule Cache" }),
        el("div", { className: "sync-metric-value", textContent: `${upToDateCount}/${cacheStations.length}` }),
        el("div", {
          className: "sync-metric-sub",
          textContent: cache.all_up_to_date ? "All stations up to date" : "Updates pending or cold cache",
        }),
      ]),
      el("div", { className: "sync-metric", "data-metric": "disk" }, [
        el("div", { className: "sync-metric-label", textContent: "💾 Disk Free" }),
        el("div", {
          className: "sync-metric-value",
          textContent: arc.disk_free_gb != null ? `${arc.disk_free_gb} GB` : "—",
        }),
        el("div", {
          className: "sync-metric-sub",
          textContent: arc.disk_total_gb ? `${arc.disk_used_pct}% used of ${arc.disk_total_gb} GB` : "",
        }),
      ]),
      colabCard,
    ]);

    return el("section", { className: "sync-section" }, [
      el("div", { className: "sync-section-head" }, [
        el("h3", { className: "sync-section-title", textContent: "System Status" }),
        el("div", { className: "sync-head-actions" }, [
          el("span", { className: "sync-row-meta", textContent: `OCI Host: ${pull.ssh_host || "colorcode-vm"}` }),
          pruneBtn,
          refreshBtn,
        ]),
      ]),
      grid,
    ]);
  }

  _buildLauncherSection(state, handlers) {
    const f = state.form;
    const isBusy = Boolean(state.activeJobId);
    const st = state.status || {};
    const stations = st.scheduled_stations || [];
    const gpus = (st.colab && st.colab.supported_gpus) || ["T4", "L4", "A100"];

    const stageRow = el("div", { className: "sync-form-row" }, [
      el("span", { className: "sync-form-label", textContent: "Stages" }),
      ...ALL_STAGES.map((stg) => {
        const cb = el("input", { type: "checkbox", checked: f.stages.includes(stg) });
        cb.addEventListener("change", () => handlers.onToggleStage(stg, cb.checked));
        return el("label", { className: "sync-check-pill" }, [cb, ` ${stg}`]);
      }),
    ]);

    const dateSelect = el("select", { className: "control" }, [
      el("option", { value: "today", textContent: "Today only (Live Sync)", selected: f.date_mode === "today" }),
      el("option", { value: "all", textContent: "All completed previous days", selected: f.date_mode === "all" }),
      el("option", { value: "last_days", textContent: "Last N completed days", selected: f.date_mode === "last_days" }),
      el("option", { value: "custom", textContent: "Custom dates (DDMMYY)", selected: f.date_mode === "custom" }),
    ]);
    dateSelect.addEventListener("change", () => handlers.onFormChange({ date_mode: dateSelect.value }));

    const lastDaysInput = el("input", {
      type: "number",
      className: "control sync-small-input",
      min: "1",
      max: "30",
      value: f.last_days,
      hidden: f.date_mode !== "last_days",
    });
    lastDaysInput.addEventListener("change", () => handlers.onFormChange({ last_days: Number(lastDaysInput.value) || 2 }));

    const customDatesInput = el("input", {
      type: "text",
      className: "control",
      placeholder: "e.g. 211226",
      value: f.dates,
      hidden: f.date_mode !== "custom",
    });
    customDatesInput.addEventListener("change", () => handlers.onFormChange({ dates: customDatesInput.value }));

    const stationRow = el("div", { className: "sync-form-row" }, [
      el("span", { className: "sync-form-label", textContent: "Stations" }),
      ...(stations.length
        ? stations.map((sn) => {
            const cb = el("input", { type: "checkbox", checked: f.stations.includes(sn) });
            cb.addEventListener("change", () => handlers.onToggleStation(sn, cb.checked));
            return el("label", { className: "sync-check-pill" }, [cb, ` ${sn}`]);
          })
        : [el("span", { className: "sync-row-meta", textContent: "(All stations)" })]),
    ]);

    const gpuSelect = el("select", { className: "control" }, [
      ...gpus.map((g) => el("option", { value: g, textContent: `GPU: ${g}`, selected: (f.gpu || "L4") === g })),
      el("option", { value: "L4,T4", textContent: "GPU: L4 → T4", selected: f.gpu === "L4,T4" }),
      el("option", { value: "A100,L4", textContent: "GPU: A100 → L4", selected: f.gpu === "A100,L4" }),
    ]);
    gpuSelect.addEventListener("change", () => handlers.onFormChange({ gpu: gpuSelect.value }));

    const isTodayMode = f.date_mode === "today";
    const forceCheckbox = el("input", {
      type: "checkbox",
      checked: !isTodayMode && Boolean(f.force),
      disabled: isTodayMode,
    });
    forceCheckbox.addEventListener("change", () => handlers.onFormChange({ force: forceCheckbox.checked }));
    const forcePill = el(
      "label",
      {
        className: "sync-check-pill",
        title: isTodayMode
          ? "Disabled in Today Live Sync mode"
          : "Re-prepare WAVs even for dates that already have transcripts",
      },
      [forceCheckbox, " Force"],
    );

    const dryBtn = el("button", { type: "button", className: "btn", disabled: isBusy, textContent: "👁 Preview (Dry-Run)" });
    dryBtn.addEventListener("click", () => handlers.onLaunchSync(false));

    const applyBtn = el("button", {
      type: "button",
      className: "btn btn-primary",
      disabled: isBusy,
      textContent: "▶ Run & Apply in Background",
    });
    applyBtn.addEventListener("click", () => handlers.onLaunchSync(true));

    return el("section", { className: "sync-section" }, [
      el("div", { className: "sync-section-head" }, [
        el("h3", { className: "sync-section-title", textContent: "Run Sync (pull → prep → colab → extract)" }),
      ]),
      el("div", { className: "sync-form-grid" }, [
        stageRow,
        el("div", { className: "sync-form-row" }, [
          el("span", { className: "sync-form-label", textContent: "Dates" }),
          dateSelect,
          lastDaysInput,
          customDatesInput,
        ]),
        stationRow,
        el("div", { className: "sync-form-row" }, [
          el("span", { className: "sync-form-label", textContent: "Colab GPU" }),
          gpuSelect,
          forcePill,
        ]),
        el("div", { className: "sync-form-row" }, [
          dryBtn,
          applyBtn,
          isBusy ? el("span", { className: "sync-row-meta", textContent: `Job #${state.activeJobId} active…` }) : null,
        ]),
      ]),
    ]);
  }

  _buildLiveLogSection(state, handlers) {
    const job = state.selectedJob;
    const consoleLogs = state.consoleLogs || [];

    const consoleSelect = el("select", { className: "control" }, [
      el("option", { value: "", textContent: "Console logs (cli_*.log)…", selected: !state.selectedConsoleLog }),
      ...consoleLogs.map((c) =>
        el("option", {
          value: c.log_name,
          textContent: `${c.log_name} (${c.status})`,
          selected: state.selectedConsoleLog === c.log_name,
        }),
      ),
    ]);
    consoleSelect.addEventListener("change", () => handlers.onSelectConsoleLog(consoleSelect.value));

    const actions = [consoleSelect];
    if (job && !state.selectedConsoleLog) {
      const isRunning = job.status === "running" || job.status === "queued";
      const rerunBtn = el("button", {
        type: "button",
        className: "btn",
        disabled: Boolean(state.activeJobId),
        textContent: "↻ Re-run",
      });
      rerunBtn.addEventListener("click", () => handlers.onRerunJob(job.id));
      actions.push(rerunBtn);

      if (isRunning) {
        const cancelBtn = el("button", { type: "button", className: "btn btn-danger", textContent: "✕ Cancel" });
        cancelBtn.addEventListener("click", () => handlers.onCancelJob(job.id));
        actions.push(cancelBtn);
      }
    }

    const stageBar = el("div", { className: "sync-stage-bar" });
    this._stageBarEl = stageBar;
    if (job && !state.selectedConsoleLog) {
      this._renderStagePills(stageBar, job);
    }

    const isJobActive = Boolean(job && (job.status === "running" || job.status === "queued"));
    const emptyLogText = state.isLoadingLog
      ? "Loading log…"
      : isJobActive || state.selectedConsoleLog
        ? "Connecting to log stream…"
        : job
          ? "(No console output recorded)"
          : "No job selected.";

    const logBox = el("pre", {
      className: "sync-log-box",
      textContent: state.logText || emptyLogText,
    });
    if (!state.logText) logBox.dataset.placeholder = "1";
    this._logBoxEl = logBox;

    const titleText = state.selectedConsoleLog
      ? `Console Log: ${state.selectedConsoleLog}`
      : job
        ? `Job #${job.id} — ${job.title} [${job.status}]`
        : "Live Job Progress & Logs";
    const titleEl = el("h3", { className: "sync-section-title", textContent: titleText });
    this._liveTitleEl = state.selectedConsoleLog ? null : titleEl;

    return el("section", { className: "sync-section" }, [
      el("div", { className: "sync-section-head" }, [
        titleEl,
        el("div", { className: "sync-head-actions" }, actions),
      ]),
      stageBar,
      logBox,
    ]);
  }

  _buildSchedulesSection(state, handlers) {
    const sf = state.schedForm;
    const schedules = state.schedules || [];

    const presetBtn = el("button", {
      type: "button",
      className: "btn",
      textContent: "⚡ Preset: Today Live Sync (07:00–23:00 · 1h Smart Batch)",
    });
    presetBtn.addEventListener("click", () => handlers.onApplyTodayLivePreset());

    const nameInput = el("input", {
      type: "text",
      className: "control",
      placeholder: "Schedule name",
      value: sf.name,
    });
    nameInput.addEventListener("input", () => handlers.onSchedFormChange({ name: nameInput.value }));

    const cadenceSelect = el("select", { className: "control" }, [
      el("option", { value: "interval", textContent: "Interval (Staggered Window)", selected: sf.cadence === "interval" }),
      el("option", { value: "daily", textContent: "Daily", selected: sf.cadence === "daily" }),
      el("option", { value: "weekly", textContent: "Weekly", selected: sf.cadence === "weekly" }),
    ]);
    cadenceSelect.addEventListener("change", () => handlers.onSchedFormChange({ cadence: cadenceSelect.value }));

    const timeInput = el("input", {
      type: "time",
      className: "control",
      value: sf.time_hhmm,
      hidden: sf.cadence === "interval",
    });
    timeInput.addEventListener("change", () => handlers.onSchedFormChange({ time_hhmm: timeInput.value }));

    const weekdaySelect = el("select", { className: "control", hidden: sf.cadence !== "weekly" },
      WEEKDAY_LABELS.map((lbl, idx) => el("option", { value: idx, textContent: lbl, selected: Number(sf.weekday) === idx })),
    );
    weekdaySelect.addEventListener("change", () => handlers.onSchedFormChange({ weekday: Number(weekdaySelect.value) }));

    const winStartInput = el("input", {
      type: "time",
      className: "control",
      value: sf.window_start_hhmm,
      hidden: sf.cadence !== "interval",
      "aria-label": "Window start",
    });
    winStartInput.addEventListener("change", () => handlers.onSchedFormChange({ window_start_hhmm: winStartInput.value }));

    const winEndInput = el("input", {
      type: "time",
      className: "control",
      value: sf.window_end_hhmm,
      hidden: sf.cadence !== "interval",
      "aria-label": "Window end",
    });
    winEndInput.addEventListener("change", () => handlers.onSchedFormChange({ window_end_hhmm: winEndInput.value }));

    const intervalInput = el("input", {
      type: "number",
      className: "control sync-small-input",
      min: "5",
      max: "720",
      value: sf.interval_minutes,
      hidden: sf.cadence !== "interval",
      "aria-label": "Interval minutes",
    });
    intervalInput.addEventListener("change", () =>
      handlers.onSchedFormChange({ interval_minutes: Number(intervalInput.value) || 30 }),
    );

    const rotateCb = el("input", { type: "checkbox", checked: sf.rotate_stations });
    rotateCb.addEventListener("change", () => handlers.onSchedFormChange({ rotate_stations: rotateCb.checked }));

    const saveSchedBtn = el("button", { type: "button", className: "btn btn-primary", textContent: "+ Add Schedule" });
    saveSchedBtn.addEventListener("click", () => handlers.onCreateSchedule());

    const listEl = el("div", { className: "sync-list" },
      schedules.length
        ? schedules.map((s) => {
            const cadenceDesc =
              s.cadence === "interval"
                ? `Every ${s.interval_minutes}m (${s.window_start_hhmm}–${s.window_end_hhmm})${s.rotate_stations ? " · Rotating stations" : ""}`
                : s.cadence === "weekly"
                  ? `Weekly (${WEEKDAY_LABELS[s.weekday ?? 0]} ${s.time_hhmm})`
                  : `Daily at ${s.time_hhmm}`;
            const nextDesc = s.enabled
              ? `Next: ${fmtIso(s.next_run_at)}${s.next_station ? ` → ${s.next_station}` : ""}`
              : "Paused";

            const toggleBtn = el("button", { type: "button", className: "btn", textContent: s.enabled ? "Pause" : "Resume" });
            toggleBtn.addEventListener("click", () => handlers.onToggleSchedule(s));

            const runBtn = el("button", {
              type: "button",
              className: "btn",
              disabled: Boolean(state.activeJobId),
              textContent: "▶ Run Now",
            });
            runBtn.addEventListener("click", () => handlers.onRunScheduleNow(s.id));

            const delBtn = el("button", { type: "button", className: "btn btn-danger", textContent: "Delete" });
            delBtn.addEventListener("click", () => handlers.onDeleteSchedule(s.id));

            return el("div", { className: "sync-list-item" }, [
              el("div", {}, [
                el("div", { className: "sync-item-title-row" }, [
                  el("strong", { textContent: s.name }),
                  el("span", {
                    className: `sync-badge ${s.enabled ? "enabled" : "cancelled"}`,
                    textContent: s.enabled ? "active" : "paused",
                  }),
                  s.next_station
                    ? el("span", { className: "sync-next-station-pill", textContent: `→ ${s.next_station}` })
                    : null,
                  s.params?.date_mode === "today"
                    ? el("span", {
                        className: "sync-next-station-pill",
                        textContent: `≥${s.params.today_min_age_min ?? 60}m · missing only · keep OCI${s.params.colab_only_on_bulletin_overlap !== false ? " · bulletin-only Colab" : ""}`,
                      })
                    : null,
                ]),
                el("div", { className: "sync-row-meta", textContent: `${cadenceDesc} · ${nextDesc}` }),
              ]),
              el("div", { className: "sync-head-actions" }, [toggleBtn, runBtn, delBtn]),
            ]);
          })
        : [el("div", { className: "sync-row-meta", textContent: "No recurring schedules yet." })],
    );

    return el("section", { className: "sync-section" }, [
      el("div", { className: "sync-section-head" }, [
        el("h3", { className: "sync-section-title", textContent: "Recurring Sync Schedules" }),
        presetBtn,
      ]),
      el("div", { className: "sync-form-grid" }, [
        el("div", { className: "sync-form-row" }, [nameInput, cadenceSelect, timeInput, weekdaySelect]),
        sf.cadence === "interval"
          ? el("div", { className: "sync-form-row" }, [
              el("span", { className: "sync-form-label", textContent: "Window" }),
              winStartInput,
              el("span", { textContent: "–" }),
              winEndInput,
              el("span", { className: "sync-row-meta", textContent: "every (min):" }),
              intervalInput,
              el("label", { className: "sync-check-pill" }, [rotateCb, " Rotate stations"]),
            ])
          : null,
        el("div", { className: "sync-form-row" }, [saveSchedBtn]),
      ]),
      listEl,
    ]);
  }

  _buildHistorySection(state, handlers) {
    const jobs = state.jobs || [];
    const listEl = el("div", { className: "sync-list" },
      jobs.length
        ? jobs.map((j) => {
            const viewBtn = el("button", { type: "button", className: "btn", textContent: "Logs" });
            viewBtn.addEventListener("click", () => handlers.onSelectJob(j.id));
            return el("div", { className: "sync-list-item" }, [
              el("div", {}, [
                el("div", { className: "sync-item-title-row" }, [
                  el("strong", { textContent: `#${j.id} ${j.title}` }),
                  el("span", { className: `sync-badge ${j.status}`, textContent: j.status }),
                ]),
                el("div", {
                  className: "sync-row-meta",
                  textContent: `${j.triggered_by} · ${fmtIso(j.started_at || j.created_at)}`,
                }),
              ]),
              el("div", { className: "sync-head-actions" }, [viewBtn]),
            ]);
          })
        : [el("div", { className: "sync-row-meta", textContent: "No sync jobs recorded yet." })],
    );

    return el("section", { className: "sync-section" }, [
      el("div", { className: "sync-section-head" }, [
        el("h3", { className: "sync-section-title", textContent: "Recent Jobs" }),
      ]),
      listEl,
    ]);
  }
}
