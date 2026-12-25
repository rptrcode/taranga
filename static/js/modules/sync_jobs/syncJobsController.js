/**
 * Controller coordinating sync_jobs API calls, SSE log streaming, and Humble View rendering.
 */

import { syncJobsApi } from "./syncJobsApi.js";

export class SyncJobsController {
  constructor(view, { onExtractCompleted = null } = {}) {
    this.view = view;
    this._onExtractCompleted = onExtractCompleted;
    this._eventSource = null;
    this._streamGen = 0;
    this.state = {
      status: null,
      colabUsage: null,
      jobs: [],
      activeJobId: null,
      selectedJobId: null,
      selectedJob: null,
      consoleLogs: [],
      selectedConsoleLog: "",
      schedules: [],
      logText: "",
      isLoadingLog: false,
      form: {
        stages: ["pull", "prep", "colab", "extract"],
        date_mode: "today",
        last_days: 2,
        dates: "",
        stations: [],
        gpu: "",
        force: false,
      },
      schedForm: {
        name: "Today Live Sync (1h Smart Batch)",
        cadence: "interval",
        time_hhmm: "06:30",
        weekday: 0,
        window_start_hhmm: "07:00",
        window_end_hhmm: "23:00",
        interval_minutes: 60,
        rotate_stations: false,
        date_mode: "today",
        stages: ["pull", "prep", "colab", "extract"],
        stations: [],
        apply: true,
        today_min_age_min: 60,
        keep_remote: true,
        skip_existing: true,
        colab_only_on_bulletin_overlap: true,
      },
    };
  }

  _isJobActive(job) {
    return Boolean(job && (job.status === "running" || job.status === "queued"));
  }

  async open({ refreshUsage = false, preserveBanner = false } = {}) {
    if (!preserveBanner) {
      this.view.setBanner("Loading sync status & jobs…");
    }
    try {
      await this._fetchDashboardData();
      if (!preserveBanner) {
        this.view.setBanner("");
      }
      this._render();

      if (this.state.selectedConsoleLog) {
        this._connectConsoleStream(this.state.selectedConsoleLog);
      } else if (this.state.selectedJob) {
        this._attachSelectedJob(this.state.selectedJob);
      }

      this._loadColabUsage({ refresh: refreshUsage });
    } catch (err) {
      this.view.setBanner(err?.message || "Failed to load sync dashboard", { isError: true });
    }
  }

  async _fetchDashboardData() {
    const [status, jobsPayload, schedPayload, consolePayload] = await Promise.all([
      syncJobsApi.getSystemStatus(),
      syncJobsApi.listJobs({ limit: 10 }),
      syncJobsApi.listSchedules(),
      syncJobsApi.listConsoleLogs({ limit: 10 }),
    ]);
    this.state.status = status;
    this.state.jobs = jobsPayload.jobs || [];
    this.state.activeJobId = jobsPayload.active_job_id || null;
    this.state.schedules = schedPayload.schedules || [];
    this.state.consoleLogs = consolePayload.logs || [];

    if (!this.state.form.gpu && status?.colab?.default_gpu) {
      this.state.form.gpu = status.colab.default_gpu;
    }
    if (this.state.activeJobId) {
      this.state.selectedJobId = this.state.activeJobId;
    } else if (!this.state.selectedJobId && this.state.jobs.length > 0) {
      this.state.selectedJobId = this.state.jobs[0].id;
    }
    this.state.selectedJob = this.state.jobs.find((j) => j.id === this.state.selectedJobId) || null;
    this.view.setActiveIndicator(Boolean(this.state.activeJobId));
  }

  async _refreshDashboard({ refreshUsage = false, preserveBanner = true } = {}) {
    try {
      await this._fetchDashboardData();
      if (!preserveBanner) {
        this.view.setBanner("");
      }
      this._render();
      this._loadColabUsage({ refresh: refreshUsage });
    } catch (err) {
      console.warn("Failed to refresh sync dashboard:", err);
    }
  }

  _attachSelectedJob(job) {
    if (!job) return;
    if (this._isJobActive(job)) {
      this._connectJobStream(job.id);
    } else {
      this._loadJobLog(job.id);
    }
  }

  async _loadJobLog(jobId) {
    this._closeStream();
    const gen = this._streamGen;
    this.state.selectedConsoleLog = "";
    this.state.selectedJobId = jobId;
    this.state.isLoadingLog = true;
    this.state.logText = "";
    this.view.setLogText("Loading log…", { placeholder: true });

    try {
      const res = await syncJobsApi.getJob(jobId, { includeLog: true });
      if (gen !== this._streamGen) return;
      this.state.isLoadingLog = false;
      if (res?.job) {
        this._applyJobSnapshot(res.job);
        this.state.logText = res.job.log_text || "";
        this.view.updateLiveJobStatus(res.job);
      }
      if (this.state.logText) {
        this.view.setLogText(this.state.logText);
      } else {
        this.view.setLogText("(No console output recorded)", { placeholder: true });
      }
    } catch (err) {
      if (gen !== this._streamGen) return;
      this.state.isLoadingLog = false;
      this.view.setLogText(err?.message || "Failed to load job log.", { placeholder: true });
    }
  }

  close() {
    this._closeStream();
  }

  async _loadColabUsage({ refresh = false } = {}) {
    try {
      this.state.colabUsage = await syncJobsApi.getColabUsage({ refresh });
      this.view.renderColabCard(this.state.colabUsage, this.state.status?.colab);
    } catch (err) {
      this.state.colabUsage = { available: false, error: err?.message || "Colab usage unavailable" };
      this.view.renderColabCard(this.state.colabUsage, this.state.status?.colab);
    }
  }

  _closeStream() {
    this._streamGen += 1;
    if (this._eventSource) {
      this._eventSource.close();
      this._eventSource = null;
    }
  }

  _connectJobStream(jobId) {
    this._closeStream();
    const gen = this._streamGen;
    this.state.selectedConsoleLog = "";
    this.state.selectedJobId = jobId;
    this.state.isLoadingLog = false;
    this.state.logText = "";
    this.view.setLogText("Connecting to log stream…", { placeholder: true });

    const es = syncJobsApi.openJobStream(jobId, { offset: 0 });
    this._eventSource = es;

    es.addEventListener("status", (ev) => {
      if (gen !== this._streamGen) return;
      try {
        const job = JSON.parse(ev.data);
        this._applyJobSnapshot(job);
        this.view.updateLiveJobStatus(job);
      } catch (err) {
        console.warn("Malformed job status SSE:", err);
      }
    });

    es.addEventListener("log", (ev) => {
      if (gen !== this._streamGen) return;
      try {
        const data = JSON.parse(ev.data);
        this.state.logText += data.chunk || "";
        this.view.appendLogChunk(data.chunk || "");
      } catch (err) {
        console.warn("Malformed job log SSE:", err);
      }
    });

    es.addEventListener("done", async (ev) => {
      if (gen !== this._streamGen) return;
      this._closeStream();
      try {
        const job = JSON.parse(ev.data);
        this._applyJobSnapshot(job);
        if (!this.state.logText) this.view.setLogText("(No console output recorded)", { placeholder: true });
        const ranExtract =
          job.status === "succeeded" &&
          Array.isArray(job.params?.stages) &&
          job.params.stages.includes("extract") &&
          Boolean(job.params?.apply);
        if (ranExtract && typeof this._onExtractCompleted === "function") {
          await this._onExtractCompleted();
          this.view.setBanner(`Job #${job.id} completed — schedules refreshed.`);
        }
        await this._refreshDashboard({ refreshUsage: true, preserveBanner: true });
      } catch (err) {
        console.warn("Failed to finalize completed job SSE:", err);
      }
    });

    es.onerror = () => {
      if (gen !== this._streamGen) return;
      if (this.state.selectedJob && !this._isJobActive(this.state.selectedJob)) {
        this._closeStream();
      }
    };
  }

  _connectConsoleStream(logName) {
    this._closeStream();
    const gen = this._streamGen;
    this.state.selectedConsoleLog = logName;
    this.state.isLoadingLog = false;
    this.state.logText = "";
    this._render();

    const es = syncJobsApi.openConsoleLogStream(logName, { offset: 0 });
    this._eventSource = es;

    es.addEventListener("log", (ev) => {
      if (gen !== this._streamGen) return;
      try {
        const data = JSON.parse(ev.data);
        this.state.logText += data.chunk || "";
        this.view.appendLogChunk(data.chunk || "");
      } catch (err) {
        console.warn("Malformed console log SSE:", err);
      }
    });

    es.addEventListener("done", () => {
      if (gen !== this._streamGen) return;
      this._closeStream();
      if (!this.state.logText) this.view.setLogText("(Empty console log)", { placeholder: true });
    });
  }

  _applyJobSnapshot(job) {
    this.state.selectedJob = job;
    const idx = this.state.jobs.findIndex((j) => j.id === job.id);
    if (idx >= 0) this.state.jobs[idx] = job;
    else this.state.jobs.unshift(job);
    this.state.activeJobId = job.status === "running" || job.status === "queued" ? job.id : null;
    this.view.setActiveIndicator(Boolean(this.state.activeJobId));
  }

  _render() {
    this.view.render(this.state, {
      onRefresh: () => this.open({ refreshUsage: true }),
      onPruneLogs: () => this._pruneLogs(),
      onToggleStage: (stage, checked) => {
        const set = new Set(this.state.form.stages);
        if (checked) set.add(stage);
        else set.delete(stage);
        this.state.form.stages = Array.from(set);
      },
      onToggleStation: (station, checked) => {
        const set = new Set(this.state.form.stations);
        if (checked) set.add(station);
        else set.delete(station);
        this.state.form.stations = Array.from(set);
      },
      onFormChange: (patch) => {
        Object.assign(this.state.form, patch);
        if (this.state.form.date_mode === "today") {
          this.state.form.force = false;
        }
        this._render();
      },
      onLaunchSync: (apply) => this._launchSync(apply),
      onSelectJob: (jobId) => {
        this._closeStream();
        this.state.selectedConsoleLog = "";
        this.state.selectedJobId = jobId;
        this.state.selectedJob = this.state.jobs.find((j) => j.id === jobId) || null;
        this.state.logText = "";
        this._render();
        this._attachSelectedJob(this.state.selectedJob);
      },
      onSelectConsoleLog: (logName) => {
        if (!logName) {
          this._closeStream();
          this.state.selectedConsoleLog = "";
          this.state.logText = "";
          this._render();
          this._attachSelectedJob(this.state.selectedJob);
          return;
        }
        this._connectConsoleStream(logName);
      },
      onCancelJob: (jobId) => this._cancelJob(jobId),
      onRerunJob: (jobId) => this._rerunJob(jobId),
      onSchedFormChange: (patch) => {
        Object.assign(this.state.schedForm, patch);
        if ("cadence" in patch) this._render();
      },
      onApplyTodayLivePreset: () => this._applyTodayLivePreset(),
      onCreateSchedule: () => this._createSchedule(),
      onToggleSchedule: (sched) => this._toggleSchedule(sched),
      onRunScheduleNow: (schedId) => this._runScheduleNow(schedId),
      onDeleteSchedule: (schedId) => this._deleteSchedule(schedId),
    });
  }

  async _pruneLogs() {
    try {
      const res = await syncJobsApi.pruneLogs({ dryRun: false });
      const count = Number(res?.deleted_count || 0);
      const kb = Math.round(Number(res?.freed_bytes || 0) / 1024);
      this.view.setBanner(
        count > 0
          ? `Pruned ${count} old log file(s) (${kb} KB freed, ${res?.kept_count ?? 0} kept).`
          : `No old logs to prune (${res?.kept_count ?? 0} kept).`,
      );
      await this._refreshDashboard({ refreshUsage: false, preserveBanner: true });
    } catch (err) {
      this.view.setBanner(`Log prune failed: ${err?.message || "unknown error"}`);
    }
  }

  async _launchSync(apply) {
    const f = this.state.form;
    try {
      const res = await syncJobsApi.startSyncJob({
        stages: f.stages,
        apply: Boolean(apply),
        date_mode: f.date_mode,
        last_days: Number(f.last_days) || 2,
        dates: f.dates,
        stations: f.stations,
        gpu: f.gpu || null,
        force: f.date_mode === "today" ? false : Boolean(f.force),
      });
      this._applyJobSnapshot(res.job);
      this.state.selectedJobId = res.job.id;
      this.view.setBanner(`Started Job #${res.job.id}: ${res.job.title}`);
      this._render();
      this._connectJobStream(res.job.id);
    } catch (err) {
      this.view.setBanner(err?.message || "Failed to start sync job", { isError: true });
    }
  }

  async _cancelJob(jobId) {
    this._closeStream();
    try {
      const res = await syncJobsApi.cancelJob(jobId);
      this._applyJobSnapshot(res.job);
      this.view.setBanner(`Cancelled Job #${jobId}.`);
      this._render();
      await this._refreshDashboard({ refreshUsage: false, preserveBanner: true });
    } catch (err) {
      this.view.setBanner(err?.message || "Cancel failed", { isError: true });
    }
  }

  async _rerunJob(jobId) {
    try {
      const res = await syncJobsApi.rerunJob(jobId);
      this._applyJobSnapshot(res.job);
      this.state.selectedJobId = res.job.id;
      this.view.setBanner(`Re-running Job #${jobId} as Job #${res.job.id}.`);
      this._render();
      this._connectJobStream(res.job.id);
    } catch (err) {
      this.view.setBanner(err?.message || "Re-run failed", { isError: true });
    }
  }

  _applyTodayLivePreset() {
    const preset = this.state.status?.today_live_sync || {};
    const stations = Array.isArray(preset.stations) && preset.stations.length
      ? preset.stations
      : this.state.status?.scheduled_stations || [];
    Object.assign(this.state.schedForm, {
      name: preset.name || "Today Live Sync (1h Smart Batch)",
      cadence: "interval",
      window_start_hhmm: preset.window_start_hhmm || "07:00",
      window_end_hhmm: preset.window_end_hhmm || "23:00",
      interval_minutes: Number(preset.interval_minutes) || 60,
      rotate_stations: Boolean(preset.rotate_stations),
      date_mode: "today",
      stages: Array.isArray(preset.stages) && preset.stages.length ? preset.stages : ["pull", "prep", "colab", "extract"],
      stations,
      apply: preset.apply !== false,
      today_min_age_min: Number(preset.today_min_age_min ?? 60),
      keep_remote: preset.keep_remote !== false,
      skip_existing: preset.skip_existing !== false,
      colab_only_on_bulletin_overlap: preset.colab_only_on_bulletin_overlap !== false,
    });
    this.view.setBanner(
      "Loaded Today Live Sync preset (≥60m age · missing only · keep OCI · bulletin-only Colab) — click + Add Schedule to save.",
    );
    this._render();
  }

  async _createSchedule() {
    const sf = this.state.schedForm;
    const stations = sf.stations?.length
      ? sf.stations
      : this.state.status?.today_live_sync?.stations || this.state.status?.scheduled_stations || [];
    try {
      const res = await syncJobsApi.createSchedule({
        name: sf.name,
        enabled: true,
        cadence: sf.cadence,
        time_hhmm: sf.cadence === "interval" ? sf.window_start_hhmm : sf.time_hhmm,
        weekday: sf.cadence === "weekly" ? Number(sf.weekday) : null,
        interval_minutes: sf.cadence === "interval" ? Number(sf.interval_minutes) || 30 : null,
        window_start_hhmm: sf.cadence === "interval" ? sf.window_start_hhmm : null,
        window_end_hhmm: sf.cadence === "interval" ? sf.window_end_hhmm : null,
        rotate_stations: sf.cadence === "interval" ? Boolean(sf.rotate_stations) : false,
        params: {
          stages: sf.stages,
          apply: Boolean(sf.apply),
          date_mode: sf.date_mode || "today",
          stations,
          today_min_age_min: Number(sf.today_min_age_min ?? 60),
          keep_remote: sf.date_mode === "today" ? true : Boolean(sf.keep_remote),
          skip_existing: sf.date_mode === "today" ? true : Boolean(sf.skip_existing),
          colab_only_on_bulletin_overlap:
            sf.date_mode === "today" ? sf.colab_only_on_bulletin_overlap !== false : false,
          gpu: this.state.form.gpu || this.state.status?.colab?.default_gpu || "L4",
        },
      });
      this.state.schedules.push(res.schedule);
      this.view.setBanner(`Saved schedule "${res.schedule.name}".`);
      this._render();
    } catch (err) {
      this.view.setBanner(err?.message || "Failed to save schedule", { isError: true });
    }
  }

  async _toggleSchedule(sched) {
    try {
      const res = await syncJobsApi.updateSchedule(sched.id, { enabled: !sched.enabled });
      const idx = this.state.schedules.findIndex((s) => s.id === sched.id);
      if (idx >= 0) this.state.schedules[idx] = res.schedule;
      this._render();
    } catch (err) {
      this.view.setBanner(err?.message || "Update failed", { isError: true });
    }
  }

  async _runScheduleNow(schedId) {
    try {
      const res = await syncJobsApi.runScheduleNow(schedId);
      this._applyJobSnapshot(res.job);
      this.state.selectedJobId = res.job.id;
      this.view.setBanner(`Triggered schedule #${schedId} as Job #${res.job.id}.`);
      this._render();
      this._connectJobStream(res.job.id);
    } catch (err) {
      this.view.setBanner(err?.message || "Run failed", { isError: true });
    }
  }

  async _deleteSchedule(schedId) {
    try {
      await syncJobsApi.deleteSchedule(schedId);
      this.state.schedules = this.state.schedules.filter((s) => s.id !== schedId);
      this._render();
    } catch (err) {
      this.view.setBanner(err?.message || "Delete failed", { isError: true });
    }
  }
}
