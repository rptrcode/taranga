import React, { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDownIcon } from "../../core/Icons";
import { useToastStore } from "../../core/toastStore";
import type { SyncJob, SyncSchedule } from "../../core/types";
import { useSyncJobsStore } from "./syncJobsStore";

const ALL_STAGES = ["pull", "pull_transcripts", "prep", "colab", "extract"] as const;
const DEFAULT_LOCAL_STAGES = ["pull", "pull_transcripts", "extract"] as const;
const STAGE_LABELS: Record<string, string> = {
  pull: "Pull Audio",
  pull_transcripts: "Pull Transcripts",
  prep: "Prep WAVs (OCI)",
  colab: "Colab (OCI)",
  extract: "Extract",
};
const WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;
const INPLACE_PROGRESS_RE = /^((?:pull|pull_transcripts|prep|extract)\s+\[[^\]]+\]\s+[^:]+):/i;
const COLAB_INPLACE_PATTERNS: Array<{ re: RegExp; key: (m: RegExpExecArray) => string }> = [
  { re: /^\[[^\]]+\]\s+\[colab hb\]\s+([^|]+)\|/i, key: (m) => `colab-hb:${m[1].trim().toLowerCase()}` },
  { re: /\[HEARTBT\s*\]\s+([^\s|]+)/i, key: (m) => `colab-heartbt:${m[1].trim().toLowerCase()}` },
  { re: /^\[colab\]\s+(Batch \d+\/\d+):\s+uploading WAV/i, key: (m) => `colab-upload:${m[1].toLowerCase()}` },
];

function compactLogLines(raw: string): string {
  if (!raw) return "";
  const rawLines = raw.split("\n");
  const out: string[] = [];
  const keyToIndex = new Map<string, number>();

  for (const rawLine of rawLines) {
    // Handle carriage-return progress updates (e.g., tqdm / HF download bars)
    const crParts = rawLine.split("\r");
    const line = crParts[crParts.length - 1];
    const trimmed = line.trim();

    let key: string | null = null;
    const match = INPLACE_PROGRESS_RE.exec(trimmed);
    if (match) {
      key = match[1].toLowerCase();
    } else {
      for (const pat of COLAB_INPLACE_PATTERNS) {
        const cm = pat.re.exec(trimmed);
        if (cm) {
          key = pat.key(cm);
          break;
        }
      }
    }

    if (key) {
      const existingIdx = keyToIndex.get(key);
      if (existingIdx !== undefined) {
        out[existingIdx] = line;
      } else {
        keyToIndex.set(key, out.length);
        out.push(line);
      }
    } else {
      out.push(line);
    }
  }
  return out.join("\n");
}

function formatJobTitle(job: SyncJob, totalStations: number): string {
  const rawTitle = job.title || "Sync Job";
  const stations = Array.isArray(job.params?.stations) ? (job.params.stations as string[]) : [];

  // Replace trailing comma-separated station lists (e.g. "· AIR_Mysuru, AIR_Mangaluru, ...") with "· All stations"
  const parts = rawTitle.split(" · ");
  if (parts.length >= 2) {
    const last = parts[parts.length - 1];
    const commaItems = last.split(",").map((s) => s.trim()).filter(Boolean);
    if (commaItems.length >= 4) {
      const label =
        (totalStations > 0 && commaItems.length >= totalStations) || commaItems.length >= 6
          ? "All stations"
          : `${commaItems.length} stations`;
      return [...parts.slice(0, -1), label].join(" · ");
    }
  }

  if (stations.length >= 4 && !rawTitle.includes("All stations") && !rawTitle.includes("stations")) {
    const label =
      (totalStations > 0 && stations.length >= totalStations) || stations.length >= 6
        ? "All stations"
        : `${stations.length} stations`;
    return `${rawTitle} · ${label}`;
  }

  return rawTitle;
}

function isDailySyncJob(job: SyncJob): boolean {
  const triggered = job.triggered_by || "";
  const dateMode = String(job.params?.date_mode || "");
  return triggered.startsWith("schedule:") && dateMode === "today";
}

function formatDayBucket(iso?: string | null): string {
  if (!iso) return "Unknown date";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

function formatTimestamp(iso?: string | null): string {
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

function formatDuration(startIso?: string | null, endIso?: string | null): string {
  if (!startIso) return "";
  const start = new Date(startIso).getTime();
  const end = endIso ? new Date(endIso).getTime() : Date.now();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return "";
  const sec = Math.floor((end - start) / 1000);
  if (sec < 60) return `${sec}s`;
  const min = Math.floor(sec / 60);
  const rem = sec % 60;
  if (min < 60) return `${min}m ${rem}s`;
  const hr = Math.floor(min / 60);
  return `${hr}h ${min % 60}m`;
}

function formatDdmmyy(raw?: string | null): string {
  if (!raw || raw.length !== 6) return raw || "—";
  return `${raw.slice(0, 2)}/${raw.slice(2, 4)}/20${raw.slice(4, 6)}`;
}

function formatCadence(sc: SyncSchedule): string {
  const cadence = sc.cadence || "daily";
  if (cadence === "interval") {
    const mins = sc.interval_minutes || 60;
    const win =
      sc.window_start_hhmm && sc.window_end_hhmm ? ` (${sc.window_start_hhmm}–${sc.window_end_hhmm} IST)` : "";
    return `Every ${mins}m${win}`;
  }
  if (cadence === "weekly") {
    const wd = typeof sc.weekday === "number" ? WEEKDAY_NAMES[sc.weekday] ?? `Day ${sc.weekday}` : "Weekly";
    return `${wd} at ${sc.time_hhmm || sc.time_ist || "06:30"} IST`;
  }
  return `Daily at ${sc.time_hhmm || sc.time_ist || "06:30"} IST`;
}

function getJobStages(job: SyncJob): string[] {
  const raw = job.params?.stages;
  if (Array.isArray(raw)) {
    return raw.map(String);
  }
  return [];
}

function statusBadgeClass(status: string): string {
  switch (status) {
    case "running":
    case "queued":
      return "sync-badge is-running";
    case "succeeded":
      return "sync-badge is-success";
    case "failed":
      return "sync-badge is-danger";
    case "cancelled":
      return "sync-badge is-muted";
    default:
      return "sync-badge";
  }
}

export const SyncJobsPanel: React.FC = () => {
  const systemStatus = useSyncJobsStore((s) => s.systemStatus);
  const colabUsage = useSyncJobsStore((s) => s.colabUsage);
  const jobs = useSyncJobsStore((s) => s.jobs);
  const schedules = useSyncJobsStore((s) => s.schedules);
  const selectedJobId = useSyncJobsStore((s) => s.selectedJobId);
  const selectedJob = useSyncJobsStore((s) => s.selectedJob);
  const liveLogText = useSyncJobsStore((s) => s.liveLogText);
  const streaming = useSyncJobsStore((s) => s.streaming);
  const loading = useSyncJobsStore((s) => s.loading);
  const refreshingColab = useSyncJobsStore((s) => s.refreshingColab);
  const statusText = useSyncJobsStore((s) => s.statusText);
  const errorText = useSyncJobsStore((s) => s.errorText);

  const loadAll = useSyncJobsStore((s) => s.loadAll);
  const refreshColab = useSyncJobsStore((s) => s.refreshColab);
  const startSync = useSyncJobsStore((s) => s.startSync);
  const cancelJob = useSyncJobsStore((s) => s.cancelJob);
  const rerunJob = useSyncJobsStore((s) => s.rerunJob);
  const selectJobAndStream = useSyncJobsStore((s) => s.selectJobAndStream);
  const clearSelectedJob = useSyncJobsStore((s) => s.clearSelectedJob);
  const closeStream = useSyncJobsStore((s) => s.closeStream);
  const pruneLogs = useSyncJobsStore((s) => s.pruneLogs);
  const createSchedule = useSyncJobsStore((s) => s.createSchedule);
  const toggleSchedule = useSyncJobsStore((s) => s.toggleSchedule);
  const runScheduleNow = useSyncJobsStore((s) => s.runScheduleNow);
  const deleteSchedule = useSyncJobsStore((s) => s.deleteSchedule);
  const showToast = useToastStore((s) => s.showToast);

  // Sync launcher form state
  const [selectedStages, setSelectedStages] = useState<string[]>([...DEFAULT_LOCAL_STAGES]);
  const [dateMode, setDateMode] = useState<"last_days" | "today" | "all" | "custom">("last_days");
  const [lastDays, setLastDays] = useState(2);
  const [customDates, setCustomDates] = useState("");
  const [gpu, setGpu] = useState("");
  const [applyMode, setApplyMode] = useState(true);
  const [forceRun, setForceRun] = useState(false);
  const [includeToday, setIncludeToday] = useState(false);
  const [colabIncludePastWavs, setColabIncludePastWavs] = useState(true);
  const [verboseLog, setVerboseLog] = useState(false);

  // New schedule inline form state
  const [showNewSchedule, setShowNewSchedule] = useState(false);
  const [schedName, setSchedName] = useState("");
  const [schedCadence, setSchedCadence] = useState<"daily" | "weekly" | "interval">("daily");
  const [schedTime, setSchedTime] = useState("06:30");
  const [schedWeekday, setSchedWeekday] = useState(0);
  const [schedInterval, setSchedInterval] = useState(60);
  const [schedWinStart, setSchedWinStart] = useState("07:00");
  const [schedWinEnd, setSchedWinEnd] = useState("23:00");
  const [schedStages, setSchedStages] = useState<string[]>([...DEFAULT_LOCAL_STAGES]);
  const [schedDateMode, setSchedDateMode] = useState<"last_days" | "today" | "all">("last_days");
  const [schedIncludePastWavs, setSchedIncludePastWavs] = useState(true);

  // Log display & daily-sync clubbing state
  const [compactLogs, setCompactLogs] = useState(true);
  const [openDailyDay, setOpenDailyDay] = useState<string | null>(null);

  const logPreRef = useRef<HTMLPreElement | null>(null);

  useEffect(() => {
    void loadAll();
    return () => closeStream();
  }, [loadAll, closeStream]);

  const displayedLogText = useMemo(
    () => (compactLogs ? compactLogLines(liveLogText) : liveLogText),
    [compactLogs, liveLogText],
  );

  useEffect(() => {
    if (logPreRef.current && streaming) {
      logPreRef.current.scrollTop = logPreRef.current.scrollHeight;
    }
  }, [displayedLogText, streaming]);

  const totalStations = systemStatus?.scheduled_stations?.length || systemStatus?.extract_cache?.stations?.length || 11;

  const colabManualJobs = useMemo(
    () => jobs.filter((j) => !isDailySyncJob(j)).slice(0, 10),
    [jobs],
  );

  const dailySyncGroups = useMemo(() => {
    const groups = new Map<string, SyncJob[]>();
    for (const job of jobs) {
      if (!isDailySyncJob(job)) continue;
      const bucket = formatDayBucket(job.started_at || job.created_at);
      const list = groups.get(bucket);
      if (list) list.push(job);
      else groups.set(bucket, [job]);
    }
    return Array.from(groups.entries()).map(([dayLabel, dayJobs]) => ({
      dayLabel,
      jobs: dayJobs,
      succeeded: dayJobs.filter((j) => j.status === "succeeded").length,
      failed: dayJobs.filter((j) => j.status === "failed").length,
      running: dayJobs.filter((j) => j.status === "running" || j.status === "queued").length,
      latestAt: dayJobs[0]?.started_at || dayJobs[0]?.created_at,
    }));
  }, [jobs]);

  const activeJob = jobs.find((j) => j.status === "running" || j.status === "queued") || systemStatus?.active_job || null;
  const supportedGpus = systemStatus?.colab?.supported_gpus || ["T4", "L4", "A100"];
  const defaultGpu = systemStatus?.colab?.default_gpu || "T4";

  const archive = systemStatus?.archive;
  const pendingWavs = systemStatus?.pending_wavs;
  const extractCache = systemStatus?.extract_cache;
  const cacheStations = extractCache?.stations || [];
  const upToDateCount = cacheStations.filter((s) => s.up_to_date).length;

  const toggleStage = (stage: string, list: string[], setter: React.Dispatch<React.SetStateAction<string[]>>) => {
    setter(list.includes(stage) ? list.filter((s) => s !== stage) : [...list, stage]);
  };

  return (
    <section id="sync-jobs-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <div>
          <h2>⚡ Sync &amp; Background Jobs</h2>
          <p className="panel-subtitle">
            Monitor OCI archive sync, Google Colab compute quota, live job logs, and automated schedules.
          </p>
        </div>
        <div className="dialog-actions">
          <button type="button" className="btn btn-sm" onClick={() => void loadAll()} disabled={loading}>
            {loading ? "Refreshing…" : "↻ Refresh"}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => void refreshColab()} disabled={refreshingColab}>
            {refreshingColab ? "Checking Colab…" : "⚡ Refresh Colab"}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => void pruneLogs()}>
            🧹 Prune Logs
          </button>
        </div>
      </div>

      {statusText && (
        <div className="sync-banner is-info" role="status">
          {statusText}
        </div>
      )}
      {errorText && (
        <div className="sync-banner is-error" role="alert">
          {errorText}
        </div>
      )}

      <div id="sync-jobs-body" className="sync-jobs-body">
        {/* 1. KPI Telemetry Grid */}
        <div className="sync-kpi-grid">
          {/* Colab Quota Card */}
          <article className="sync-kpi-card">
            <div className="sync-kpi-head">
              <span className="sync-kpi-label">Colab Compute Quota</span>
              {colabUsage?.available ? (
                <span className="sync-badge is-success">{colabUsage.cached ? "Cached" : "Live"}</span>
              ) : (
                <span className="sync-badge is-muted">Offline</span>
              )}
            </div>
            {colabUsage?.available ? (
              <>
                <div className="sync-kpi-value">
                  {typeof colabUsage.balance_cu === "number" ? `${colabUsage.balance_cu.toFixed(2)} CU` : "—"}
                </div>
                <div className="sync-kpi-meta">
                  {colabUsage.usage_rate_text && <span>Burn: {colabUsage.usage_rate_text}</span>}
                  {typeof colabUsage.est_hours_remaining === "number" && (
                    <span>~{colabUsage.est_hours_remaining}h left</span>
                  )}
                  <span>Active GPUs: {colabUsage.active_assignments ?? 0}</span>
                </div>
              </>
            ) : (
              <>
                <div className="sync-kpi-value is-muted">Unavailable</div>
                <p className="sync-kpi-note">{colabUsage?.error || "Click Refresh Colab to query quota."}</p>
              </>
            )}
          </article>

          {/* Archive & Disk Card */}
          <article className="sync-kpi-card">
            <div className="sync-kpi-head">
              <span className="sync-kpi-label">Local Archive &amp; Disk</span>
              <span className={`sync-badge ${archive?.exists ? "is-success" : "is-danger"}`}>
                {archive?.exists ? "Mounted" : "Missing"}
              </span>
            </div>
            <div className="sync-kpi-value">
              {archive?.day_count ?? 0} <span className="sync-kpi-unit">days</span>
            </div>
            <div className="sync-kpi-meta">
              <span>Latest: {formatDdmmyy(archive?.latest_day)}</span>
              {typeof archive?.disk_free_gb === "number" && (
                <span>
                  {archive.disk_free_gb} / {archive.disk_total_gb} GB free
                </span>
              )}
            </div>
            {typeof archive?.disk_used_pct === "number" && (
              <div className="sync-progress-track" aria-label={`Disk used ${archive.disk_used_pct}%`}>
                <div
                  className={`sync-progress-fill${archive.disk_used_pct >= 85 ? " is-warn" : ""}`}
                  style={{ width: `${Math.min(100, Math.max(2, archive.disk_used_pct))}%` }}
                />
              </div>
            )}
          </article>

          {/* Extract Cache & Remote Card */}
          <article className="sync-kpi-card">
            <div className="sync-kpi-head">
              <span className="sync-kpi-label">Schedule Cache &amp; Remote</span>
              <span className={`sync-badge ${extractCache?.all_up_to_date ? "is-success" : "is-warn"}`}>
                {upToDateCount}/{cacheStations.length} Ready
              </span>
            </div>
            <div className="sync-kpi-value">
              {systemStatus?.remote_pull?.ssh_host || "colorcode-vm"}
            </div>
            <div className="sync-kpi-meta">
              <span>Default GPU: {defaultGpu}</span>
              <span>Stations: {systemStatus?.scheduled_stations?.length ?? cacheStations.length}</span>
            </div>
            {cacheStations.length > 0 && (
              <div className="sync-chip-list">
                {cacheStations.slice(0, 6).map((st) => (
                  <span key={st.id} className={`sync-mini-chip${st.up_to_date ? "" : " is-muted"}`} title={st.cache_summary}>
                    {st.id}: {st.breakdown}
                  </span>
                ))}
                {cacheStations.length > 6 && (
                  <span className="sync-mini-chip is-muted">+{cacheStations.length - 6} more</span>
                )}
              </div>
            )}
          </article>
        </div>

        {/* 2. Run Pipeline Sync Card */}
        <div className="admin-settings-section">
          <div className="sync-section-head">
            <div>
              <h3>Run Pipeline Sync</h3>
              <p className="sync-section-sub">Choose pipeline stages, date scope, and flags to launch a background sync job.</p>
            </div>
            {activeJob && (
              <span className="sync-badge is-running">
                Active: Job #{activeJob.id} ({activeJob.current_stage || activeJob.status})
              </span>
            )}
          </div>

          <form
            className="sync-launch-form"
            onSubmit={async (e) => {
              e.preventDefault();
              if (!selectedStages.length) {
                showToast("Select at least one stage");
                return;
              }
              const payload: Record<string, unknown> = {
                stages: selectedStages,
                date_mode: dateMode,
                apply: applyMode,
                force: forceRun,
                include_today: includeToday,
                colab_include_past_wavs: colabIncludePastWavs,
                verbose: verboseLog,
              };
              if (dateMode === "last_days") {
                payload.last_days = lastDays;
              } else if (dateMode === "custom") {
                payload.dates = customDates
                  .split(",")
                  .map((d) => d.trim())
                  .filter(Boolean);
              }
              if (gpu) {
                payload.gpu = gpu;
              }
              await startSync(payload);
            }}
          >
            <div className="sync-form-row">
              <div className="sync-field-group">
                <span className="sync-field-label">Stages</span>
                <div className="sync-stage-pills" role="group" aria-label="Pipeline stages">
                  {ALL_STAGES.map((stage) => {
                    const active = selectedStages.includes(stage);
                    return (
                      <button
                        key={stage}
                        type="button"
                        className={`sync-stage-pill${active ? " is-active" : ""}`}
                        aria-pressed={active}
                        onClick={() => toggleStage(stage, selectedStages, setSelectedStages)}
                      >
                        {active ? "✓ " : ""}
                        {STAGE_LABELS[stage] || stage}
                      </button>
                    );
                  })}
                </div>
              </div>

              <label className="admin-setting-field">
                <span>Date Scope</span>
                <select
                  className="control"
                  value={dateMode}
                  onChange={(e) => {
                    const nextMode = e.target.value as "last_days" | "today" | "all" | "custom";
                    setDateMode(nextMode);
                    setColabIncludePastWavs(nextMode !== "custom");
                  }}
                >
                  <option value="last_days">Last N days</option>
                  <option value="today">Today only</option>
                  <option value="all">All dates</option>
                  <option value="custom">Custom DDMMYY</option>
                </select>
              </label>

              {dateMode === "last_days" && (
                <label className="admin-setting-field sync-narrow-field">
                  <span>Days</span>
                  <input
                    type="number"
                    className="control"
                    min={1}
                    max={14}
                    value={lastDays}
                    onChange={(e) => setLastDays(Math.max(1, Number(e.target.value) || 1))}
                  />
                </label>
              )}

              {dateMode === "custom" && (
                <label className="admin-setting-field">
                  <span>Dates (DDMMYY CSV)</span>
                  <input
                    type="text"
                    className="control"
                    placeholder="261226, 271226"
                    value={customDates}
                    onChange={(e) => setCustomDates(e.target.value)}
                  />
                </label>
              )}

              {selectedStages.includes("colab") && (
                <label className="admin-setting-field sync-narrow-field">
                  <span>GPU</span>
                  <select className="control" value={gpu} onChange={(e) => setGpu(e.target.value)}>
                    <option value="">Default ({defaultGpu})</option>
                    {supportedGpus.map((g) => (
                      <option key={g} value={g}>
                        {g}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>

            <div className="sync-form-footer">
              <div className="sync-checkbox-row">
                <label className="sync-check-pill">
                  <input type="checkbox" checked={applyMode} onChange={(e) => setApplyMode(e.target.checked)} />
                  <span>Apply changes</span>
                </label>
                <label className="sync-check-pill">
                  <input type="checkbox" checked={forceRun} onChange={(e) => setForceRun(e.target.checked)} />
                  <span>Force re-run</span>
                </label>
                <label className="sync-check-pill">
                  <input type="checkbox" checked={includeToday} onChange={(e) => setIncludeToday(e.target.checked)} />
                  <span>Include today</span>
                </label>
                {selectedStages.includes("colab") && (
                  <label className="sync-check-pill" title="Drain older pending WAVs in Colab even when Pull/Prep is scoped to Today or Last N days">
                    <input
                      type="checkbox"
                      checked={colabIncludePastWavs}
                      onChange={(e) => setColabIncludePastWavs(e.target.checked)}
                    />
                    <span>Include past WAVs</span>
                  </label>
                )}
                <label className="sync-check-pill">
                  <input type="checkbox" checked={verboseLog} onChange={(e) => setVerboseLog(e.target.checked)} />
                  <span>Verbose</span>
                </label>
              </div>

              <button
                type="submit"
                className="btn btn-primary"
                disabled={Boolean(activeJob) || selectedStages.length === 0}
              >
                {applyMode ? "▶ Start Sync" : "▶ Dry-Run Sync"}
              </button>
            </div>
          </form>
        </div>

        {/* 3. Jobs & Live Log Split Workspace */}
        <div className={`sync-workspace${selectedJobId !== null ? " has-log" : ""}`}>
          <div className="sync-jobs-stack">
            {/* Colab & Manual Syncs (Last 10) */}
            <div className="admin-settings-section sync-jobs-list-card">
              <div className="sync-section-head">
                <div>
                  <h3>Colab &amp; Manual Syncs ({colabManualJobs.length})</h3>
                  <p className="sync-section-sub">Showing up to the last 10 manual &amp; Colab pipeline runs.</p>
                </div>
              </div>

              {!colabManualJobs.length && !loading && (
                <p className="sync-empty-state">No manual or Colab sync jobs recorded yet.</p>
              )}

              <div className="sync-jobs-list">
                {colabManualJobs.map((job) => {
                  const isSelected = job.id === selectedJobId;
                  const isActive = job.status === "running" || job.status === "queued";
                  const stages = getJobStages(job);
                  const completed = new Set(job.completed_stages || []);
                  const duration = formatDuration(job.started_at || job.created_at, job.finished_at);

                  return (
                    <article
                      key={job.id}
                      className={`sync-job-item${isSelected ? " is-selected" : ""}`}
                      onClick={() => void selectJobAndStream(job.id)}
                    >
                      <div className="sync-job-main">
                        <div className="sync-job-title-row">
                          <strong>
                            #{job.id} {formatJobTitle(job, totalStations)}
                          </strong>
                          <span className={statusBadgeClass(job.status)}>{job.status}</span>
                          {job.triggered_by && <span className="sync-mini-chip">{job.triggered_by}</span>}
                        </div>

                        <div className="sync-job-meta">
                          <span>{formatTimestamp(job.started_at || job.created_at)}</span>
                          {duration && <span>· {duration}</span>}
                          {typeof job.exit_code === "number" && <span>· exit {job.exit_code}</span>}
                        </div>

                        {stages.length > 0 && (
                          <div className="sync-chip-list">
                            {stages.map((st) => {
                              const done = completed.has(st);
                              const current = isActive && job.current_stage === st;
                              return (
                                <span
                                  key={st}
                                  className={`sync-mini-chip${done ? " is-done" : current ? " is-current" : ""}`}
                                >
                                  {done ? "✓ " : current ? "● " : ""}
                                  {st}
                                </span>
                              );
                            })}
                          </div>
                        )}

                        {job.summary_text && (
                          <p className="sync-job-summary" title={job.summary_text}>
                            {job.summary_text.split("\n").slice(-1)[0]}
                          </p>
                        )}
                      </div>

                      <div className="dialog-actions" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          className={`btn btn-sm${isSelected ? " btn-primary" : ""}`}
                          onClick={() => void selectJobAndStream(job.id)}
                        >
                          Log
                        </button>
                        {isActive && (
                          <button type="button" className="btn btn-sm btn-danger" onClick={() => void cancelJob(job.id)}>
                            Cancel
                          </button>
                        )}
                        {!isActive && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={Boolean(activeJob)}
                            onClick={() => void rerunJob(job.id)}
                          >
                            Rerun
                          </button>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            </div>

            {/* Daily Sync Runs (Clubbed by Day) */}
            <div className="admin-settings-section">
              <div className="sync-section-head">
                <div>
                  <h3>Daily Sync Logs ({dailySyncGroups.reduce((sum, g) => sum + g.jobs.length, 0)})</h3>
                  <p className="sync-section-sub">Scheduled hourly/daily Today syncs clubbed together by day.</p>
                </div>
              </div>

              {!dailySyncGroups.length && !loading ? (
                <p className="sync-empty-state">No scheduled daily sync runs recorded yet.</p>
              ) : (
                <div className="sync-jobs-list">
                  {dailySyncGroups.map((group) => {
                    const isOpen = openDailyDay === group.dayLabel;
                    return (
                      <article key={group.dayLabel} className="sync-day-group">
                        <button
                          type="button"
                          className="sync-day-group-head"
                          aria-expanded={isOpen}
                          onClick={() => setOpenDailyDay(isOpen ? null : group.dayLabel)}
                        >
                          <div className="sync-job-main">
                            <div className="sync-job-title-row">
                              <strong>{group.dayLabel}</strong>
                              <span className="sync-mini-chip">{group.jobs.length} runs</span>
                              {group.running > 0 && (
                                <span className="sync-badge is-running">{group.running} running</span>
                              )}
                              {group.succeeded > 0 && (
                                <span className="sync-badge is-success">{group.succeeded} ok</span>
                              )}
                              {group.failed > 0 && (
                                <span className="sync-badge is-danger">{group.failed} failed</span>
                              )}
                            </div>
                            <div className="sync-job-meta">
                              <span>Latest: {formatTimestamp(group.latestAt)}</span>
                              <span>· All stations</span>
                            </div>
                          </div>
                          <ChevronDownIcon className={`ui-icon chevron-icon${isOpen ? " is-rotated" : ""}`} />
                        </button>

                        {isOpen && (
                          <div className="sync-day-group-body">
                            {group.jobs.map((job) => {
                              const isSelected = job.id === selectedJobId;
                              const isActive = job.status === "running" || job.status === "queued";
                              const duration = formatDuration(job.started_at || job.created_at, job.finished_at);
                              return (
                                <div
                                  key={job.id}
                                  className={`sync-job-item${isSelected ? " is-selected" : ""}`}
                                  onClick={() => void selectJobAndStream(job.id)}
                                >
                                  <div className="sync-job-main">
                                    <div className="sync-job-title-row">
                                      <strong>
                                        #{job.id} {formatJobTitle(job, totalStations)}
                                      </strong>
                                      <span className={statusBadgeClass(job.status)}>{job.status}</span>
                                    </div>
                                    <div className="sync-job-meta">
                                      <span>{formatTimestamp(job.started_at || job.created_at)}</span>
                                      {duration && <span>· {duration}</span>}
                                      {typeof job.exit_code === "number" && <span>· exit {job.exit_code}</span>}
                                    </div>
                                  </div>
                                  <div className="dialog-actions" onClick={(e) => e.stopPropagation()}>
                                    <button
                                      type="button"
                                      className={`btn btn-sm${isSelected ? " btn-primary" : ""}`}
                                      onClick={() => void selectJobAndStream(job.id)}
                                    >
                                      Log
                                    </button>
                                    {isActive && (
                                      <button
                                        type="button"
                                        className="btn btn-sm btn-danger"
                                        onClick={() => void cancelJob(job.id)}
                                      >
                                        Cancel
                                      </button>
                                    )}
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </article>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {selectedJobId !== null && (
            <div className="admin-settings-section sync-log-card">
              <div className="sync-section-head">
                <div className="sync-job-title-row">
                  <h3>Job #{selectedJobId} Log</h3>
                  {streaming ? (
                    <span className="sync-badge is-running">● Live Stream</span>
                  ) : (
                    selectedJob && <span className={statusBadgeClass(selectedJob.status)}>{selectedJob.status}</span>
                  )}
                </div>
                <div className="dialog-actions">
                  <button
                    type="button"
                    className={`btn btn-sm${compactLogs ? " btn-primary" : ""}`}
                    title="Toggle in-place progress updates vs raw full log"
                    onClick={() => setCompactLogs((v) => !v)}
                  >
                    {compactLogs ? "In-place" : "Raw"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      void navigator.clipboard?.writeText(displayedLogText);
                      showToast("Job log copied");
                    }}
                  >
                    Copy
                  </button>
                  <button type="button" className="btn btn-sm" onClick={clearSelectedJob}>
                    Close
                  </button>
                </div>
              </div>
              <pre ref={logPreRef} className="transcript-text-container sync-log-terminal">
                {displayedLogText || "(No log output yet)"}
              </pre>
            </div>
          )}
        </div>

        {/* 4. Recurring Schedules Card */}
        <div className="admin-settings-section">
          <div className="sync-section-head">
            <div>
              <h3>Recurring Schedules ({schedules.length})</h3>
              <p className="sync-section-sub">Automated daily, weekly, or interval background sync jobs.</p>
            </div>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              onClick={() => setShowNewSchedule((v) => !v)}
            >
              {showNewSchedule ? "✕ Close" : "+ New Schedule"}
            </button>
          </div>

          {showNewSchedule && (
            <form
              className="sync-new-schedule-form"
              onSubmit={async (e) => {
                e.preventDefault();
                if (!schedName.trim()) return;
                const payload: Record<string, unknown> = {
                  name: schedName.trim(),
                  enabled: true,
                  cadence: schedCadence,
                  time_hhmm: schedTime,
                  params: {
                    stages: schedStages,
                    date_mode: schedDateMode,
                    last_days: 2,
                    colab_include_past_wavs: schedIncludePastWavs,
                    apply: true,
                  },
                };
                if (schedCadence === "weekly") {
                  payload.weekday = schedWeekday;
                }
                if (schedCadence === "interval") {
                  payload.interval_minutes = schedInterval;
                  payload.window_start_hhmm = schedWinStart;
                  payload.window_end_hhmm = schedWinEnd;
                }
                await createSchedule(payload);
                setSchedName("");
                setShowNewSchedule(false);
                showToast("Schedule created");
              }}
            >
              <div className="admin-settings-grid">
                <label className="admin-setting-field">
                  <span>Schedule Name</span>
                  <input
                    type="text"
                    className="control"
                    placeholder="e.g. Morning Bulletin Sync"
                    value={schedName}
                    onChange={(e) => setSchedName(e.target.value)}
                    required
                  />
                </label>

                <label className="admin-setting-field">
                  <span>Cadence</span>
                  <select
                    className="control"
                    value={schedCadence}
                    onChange={(e) => setSchedCadence(e.target.value as "daily" | "weekly" | "interval")}
                  >
                    <option value="daily">Daily</option>
                    <option value="weekly">Weekly</option>
                    <option value="interval">Interval</option>
                  </select>
                </label>

                {schedCadence !== "interval" ? (
                  <label className="admin-setting-field">
                    <span>Time (IST)</span>
                    <input
                      type="time"
                      className="control"
                      value={schedTime}
                      onChange={(e) => setSchedTime(e.target.value)}
                      required
                    />
                  </label>
                ) : (
                  <>
                    <label className="admin-setting-field">
                      <span>Every (minutes)</span>
                      <input
                        type="number"
                        className="control"
                        min={15}
                        max={720}
                        value={schedInterval}
                        onChange={(e) => setSchedInterval(Number(e.target.value) || 60)}
                      />
                    </label>
                    <label className="admin-setting-field">
                      <span>Window Start (IST)</span>
                      <input
                        type="time"
                        className="control"
                        value={schedWinStart}
                        onChange={(e) => setSchedWinStart(e.target.value)}
                      />
                    </label>
                    <label className="admin-setting-field">
                      <span>Window End (IST)</span>
                      <input
                        type="time"
                        className="control"
                        value={schedWinEnd}
                        onChange={(e) => setSchedWinEnd(e.target.value)}
                      />
                    </label>
                  </>
                )}

                {schedCadence === "weekly" && (
                  <label className="admin-setting-field">
                    <span>Weekday</span>
                    <select
                      className="control"
                      value={schedWeekday}
                      onChange={(e) => setSchedWeekday(Number(e.target.value))}
                    >
                      {WEEKDAY_NAMES.map((day, idx) => (
                        <option key={day} value={idx}>
                          {day}
                        </option>
                      ))}
                    </select>
                  </label>
                )}

                <label className="admin-setting-field">
                  <span>Date Scope</span>
                  <select
                    className="control"
                    value={schedDateMode}
                    onChange={(e) => setSchedDateMode(e.target.value as "last_days" | "today" | "all")}
                  >
                    <option value="last_days">Last 2 days</option>
                    <option value="today">Today</option>
                    <option value="all">All dates</option>
                  </select>
                </label>
              </div>

              <div className="sync-form-footer">
                <div className="sync-stage-pills">
                  {ALL_STAGES.map((stage) => {
                    const active = schedStages.includes(stage);
                    return (
                      <button
                        key={stage}
                        type="button"
                        className={`sync-stage-pill${active ? " is-active" : ""}`}
                        onClick={() => toggleStage(stage, schedStages, setSchedStages)}
                      >
                        {active ? "✓ " : ""}
                        {STAGE_LABELS[stage] || stage}
                      </button>
                    );
                  })}
                </div>
                {schedStages.includes("colab") && (
                  <label className="sync-check-pill" title="Drain older pending WAVs during Colab stage">
                    <input
                      type="checkbox"
                      checked={schedIncludePastWavs}
                      onChange={(e) => setSchedIncludePastWavs(e.target.checked)}
                    />
                    <span>Include past WAVs</span>
                  </label>
                )}
                <button type="submit" className="btn btn-primary" disabled={!schedName.trim() || !schedStages.length}>
                  Save Schedule
                </button>
              </div>
            </form>
          )}

          {!schedules.length ? (
            <p className="sync-empty-state">No recurring sync schedules configured.</p>
          ) : (
            <div className="sync-jobs-list">
              {schedules.map((sc) => {
                const stages = Array.isArray(sc.params?.stages) ? (sc.params.stages as string[]) : [];
                return (
                  <article key={sc.id} className="sync-schedule-item">
                    <div className="sync-job-main">
                      <div className="sync-job-title-row">
                        <strong>{sc.name || `Schedule #${sc.id}`}</strong>
                        <span className={`sync-badge ${sc.enabled ? "is-success" : "is-muted"}`}>
                          {sc.enabled ? "Enabled" : "Paused"}
                        </span>
                        <span className="sync-mini-chip">{formatCadence(sc)}</span>
                        {sc.params?.colab_include_past_wavs !== false && String(sc.params?.date_mode || "") !== "custom" && (
                          <span className="sync-mini-chip">+ Past WAVs</span>
                        )}
                        {sc.next_station && <span className="sync-mini-chip">Next: {sc.next_station}</span>}
                      </div>

                      <div className="sync-job-meta">
                        <span>Next run: {formatTimestamp(sc.next_run_at)}</span>
                        <span>· Last run: {formatTimestamp(sc.last_run_at)}</span>
                      </div>

                      {stages.length > 0 && (
                        <div className="sync-chip-list">
                          {stages.map((st) => (
                            <span key={st} className="sync-mini-chip">
                              {st}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="dialog-actions">
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={Boolean(activeJob)}
                        onClick={() => void runScheduleNow(sc.id)}
                      >
                        ▶ Run Now
                      </button>
                      <button type="button" className="btn btn-sm" onClick={() => void toggleSchedule(sc)}>
                        {sc.enabled ? "Pause" : "Enable"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        onClick={() => void deleteSchedule(sc.id)}
                      >
                        Delete
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
};
