import React, { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDownIcon } from "../../core/Icons";
import { useToastStore } from "../../core/toastStore";
import type { SyncJob, SyncSchedule } from "../../core/types";
import { useSchedulesStore } from "../schedules/schedulesStore";
import { useSettingsStore } from "../settings/settingsStore";
import { OciActivitySection } from "./OciActivitySection";
import { OciPipelineDiagram } from "./OciPipelineDiagram";
import { formatSyncStartTime } from "./formatSyncStartTime";
import { SyncPipelineDiagram } from "./SyncPipelineDiagram";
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
const INPLACE_PROGRESS_RE = /^((?:pull|pull_transcripts|extract)\s+\[[^\]]+\]\s+[^:]+):/i;
const SUBSTAGE_INPLACE_PATTERNS: Array<{ re: RegExp; key: (m: RegExpExecArray) => string }> = [
  { re: /^(maintenance\s+(?:cleanup|combine|tagging))\s+\[[^\]]+\]\s+[^:]+:/i, key: (m) => m[1].toLowerCase() },
  { re: /^(prep)\s+\[\d+\/\d+\]\s+/i, key: () => "prep" },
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
      for (const pat of SUBSTAGE_INPLACE_PATTERNS) {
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
    timeZone: "Asia/Kolkata",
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
    timeZone: "Asia/Kolkata",
  }) + " IST";
}

function formatDurationShort(seconds?: number | null): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) return "—";
  const total = Math.floor(seconds);
  if (total < 60) return `${total}s`;
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m ${s}s`;
}

function formatBytesMb(bytes?: number | null): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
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

function formatAgeMinutes(mins?: number | null): string {
  if (mins === null || mins === undefined) return "no audio";
  if (mins < 60) return `${mins}m ago`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m > 0 ? `${h}h ${m}m ago` : `${h}h ago`;
}

function formatShortIsoDate(isoDate?: string | null): string {
  if (!isoDate) return "—";
  const parts = isoDate.split("-");
  if (parts.length === 3) {
    return `${parts[2]}/${parts[1]}`;
  }
  return isoDate;
}

function formatEpochTimestamp(epoch?: number | null): string {
  if (typeof epoch !== "number" || !Number.isFinite(epoch) || epoch <= 0) return "—";
  return formatTimestamp(new Date(epoch * 1000).toISOString());
}

function formatElapsedSince(epoch?: number | null): string {
  if (typeof epoch !== "number" || !Number.isFinite(epoch) || epoch <= 0) return "—";
  return `${formatDurationShort(Math.max(0, Date.now() / 1000 - epoch))} ago`;
}

function getColabBatchLabel(activity: string[]): string | null {
  const batchLine = [...activity].reverse().find((line) => /\[colab\].*\bBatch\s+\d+\/\d+/i.test(line));
  const match = batchLine?.match(/\bBatch\s+(\d+)\/(\d+)/i);
  if (!match) return null;
  const current = Number(match[1]);
  const total = Number(match[2]);
  const next = current < total ? ` · next ${current + 1}/${total}` : " · final batch";
  return `${current}/${total} active${next}`;
}

export const SyncJobsPanel: React.FC = () => {
  const systemStatus = useSyncJobsStore((s) => s.systemStatus);
  const colabUsage = useSyncJobsStore((s) => s.colabUsage);
  const ociStatus = useSyncJobsStore((s) => s.ociStatus);
  const jobs = useSyncJobsStore((s) => s.jobs);
  const schedules = useSyncJobsStore((s) => s.schedules);
  const selectedJobId = useSyncJobsStore((s) => s.selectedJobId);
  const selectedJob = useSyncJobsStore((s) => s.selectedJob);
  const liveLogText = useSyncJobsStore((s) => s.liveLogText);
  const streaming = useSyncJobsStore((s) => s.streaming);
  const loading = useSyncJobsStore((s) => s.loading);
  const refreshingColab = useSyncJobsStore((s) => s.refreshingColab);
  const refreshingOci = useSyncJobsStore((s) => s.refreshingOci);
  const statusText = useSyncJobsStore((s) => s.statusText);
  const errorText = useSyncJobsStore((s) => s.errorText);
  const [dismissedBatchActivity, setDismissedBatchActivity] = useState<string | null>(null);

  const loadAll = useSyncJobsStore((s) => s.loadAll);
  const refreshColab = useSyncJobsStore((s) => s.refreshColab);
  const refreshOciStatus = useSyncJobsStore((s) => s.refreshOciStatus);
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

  // Active sub-tab (mobile-first organization)
  const [activeTab, setActiveTab] = useState<"health" | "alerts" | "run" | "schedules">("health");

  // Sync launcher form state
  const [selectedStages, setSelectedStages] = useState<string[]>([...DEFAULT_LOCAL_STAGES]);
  const [selectedStation, setSelectedStation] = useState("");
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

  useEffect(() => {
    if (activeTab !== "health" && activeTab !== "alerts" && activeTab !== "run") return;
    const refresh = () => {
      if (document.visibilityState === "visible") {
        void refreshOciStatus(true, { silent: true });
      }
    };
    refresh();
    const timer = window.setInterval(refresh, 30_000);
    return () => window.clearInterval(timer);
  }, [activeTab, refreshOciStatus]);

  const displayedLogText = useMemo(
    () => (compactLogs ? compactLogLines(liveLogText) : liveLogText),
    [compactLogs, liveLogText],
  );

  useEffect(() => {
    if (logPreRef.current && streaming) {
      logPreRef.current.scrollTop = logPreRef.current.scrollHeight;
    }
  }, [displayedLogText, streaming]);

  const catalogStations = useSchedulesStore((s) => s.stations);
  const lang = useSettingsStore((s) => s.lang);
  const stationOptions = useMemo((): Array<{ id: string; label: string }> => {
    if (catalogStations.length > 0) {
      return catalogStations.map((st) => {
        const display = useSchedulesStore.getState().getStationLabel(st.id, lang);
        return {
          id: st.id,
          label: display && display !== st.id ? `${display} (${st.id})` : st.id,
        };
      });
    }
    const schedIds = systemStatus?.scheduled_stations || [];
    const cacheIds = (systemStatus?.extract_cache?.stations || []).map((item) => item.id);
    const fallbackIds = schedIds.length > 0 ? schedIds : cacheIds;
    return fallbackIds.map((id) => ({ id, label: id }));
  }, [catalogStations, lang, systemStatus?.scheduled_stations, systemStatus?.extract_cache?.stations]);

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

  // Automatically attach live SSE stream when an active job is running so Pipeline State updates live.
  useEffect(() => {
    if (activeJob && selectedJobId === null && !streaming) {
      void selectJobAndStream(activeJob.id);
    }
  }, [activeJob, selectedJobId, streaming, selectJobAndStream]);
  const supportedGpus = systemStatus?.colab?.supported_gpus || ["T4", "L4", "A100"];
  const defaultGpu = systemStatus?.colab?.default_gpu || "T4";

  const archive = systemStatus?.archive;
  const stationHealth = systemStatus?.station_health || [];
  const localAlerts = systemStatus?.health_alerts || [];

  const ociQueueByStation = useMemo(() => {
    const map = new Map<string, number>();
    for (const item of ociStatus?.pending_wavs?.by_station || []) {
      map.set(item.station, item.count);
    }
    return map;
  }, [ociStatus]);

  const latestBatchActivity = [...(ociStatus?.colab_activity || [])]
    .reverse()
    .find((line) => /\bBatch\s+\d+\/\d+|\[BATCH->\]|\[HEARTBT\]/i.test(line));
  const batchLabel = getColabBatchLabel(ociStatus?.colab_activity || []);
  const activeOciRun = ociStatus?.oci_runs?.find((run) => run.status === "running") || ociStatus?.oci_runs?.[0];
  const bannerJob = activeJob || selectedJob;

  const combinedAlerts = useMemo(() => {
    const list = [...localAlerts];
    if (ociStatus?.available && !ociStatus.watcher_active) {
      list.unshift({
        level: "error",
        severity: "major_error",
        station_id: "OCI",
        category: "oci",
        message: `OCI watcher service is ${ociStatus.watcher_status || "not active"} on ${ociStatus.ssh_host || "colorcode-vm"}`,
      });
    }
    return list;
  }, [localAlerts, ociStatus]);

  const groupedAlerts = useMemo(() => {
    const groups = [
      { id: "recording", label: "Recording" },
      { id: "transcription", label: "Transcription backlog" },
      { id: "schedule", label: "Schedule & data quality" },
      { id: "infrastructure", label: "Infrastructure" },
      { id: "other", label: "Other" },
    ];
    const groupFor = (category: string) => {
      if (category === "recording") return "recording";
      if (category === "transcription") return "transcription";
      if (category === "schedule") return "schedule";
      if (category === "oci" || category === "infrastructure") return "infrastructure";
      return "other";
    };
    const severityRank = (alert: (typeof combinedAlerts)[number]) => {
      if (alert.severity === "major_error" || alert.level === "error") return 0;
      if (alert.severity === "major_warning") return 1;
      if (alert.severity === "minor_warning") return 2;
      return 3;
    };
    return groups.map((group) => ({
      ...group,
      alerts: combinedAlerts
        .filter((alert) => groupFor(alert.category) === group.id)
        .sort((a, b) => severityRank(a) - severityRank(b)),
    })).filter((group) => group.alerts.length > 0);
  }, [combinedAlerts]);

  const toggleStage = (stage: string, list: string[], setter: React.Dispatch<React.SetStateAction<string[]>>) => {
    setter(list.includes(stage) ? list.filter((s) => s !== stage) : [...list, stage]);
  };

  return (
    <section id="sync-jobs-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <div>
          <h2>⚡ Sync &amp; Health</h2>
          <p className="panel-subtitle">
            Monitor recording, transcription, schedule health, OCI watcher queue, and background sync jobs.
          </p>
        </div>
        <div className="dialog-actions">
          <button
            type="button"
            className="btn btn-sm btn-primary"
            disabled={Boolean(activeJob)}
            onClick={async () => {
              setActiveTab("run");
              await startSync({
                stages: ["pull_transcripts", "extract"],
                date_mode: "last_days",
                last_days: 2,
                apply: true,
              });
            }}
          >
            ⬇ Pull Transcripts &amp; Extract
          </button>
          <button type="button" className="btn btn-sm" onClick={() => void refreshOciStatus(true)} disabled={refreshingOci}>
            {refreshingOci ? "Checking OCI…" : "☁ Refresh OCI"}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => void refreshColab()} disabled={refreshingColab}>
            {refreshingColab ? "Checking Colab…" : "⚡ Colab"}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => void loadAll()} disabled={loading}>
            {loading ? "…" : "↻ Refresh"}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => void pruneLogs()}>
            🧹 Prune
          </button>
        </div>
      </div>

      {/* 4-Tab Segmented Switcher */}
      <div className="library-tabs" role="tablist" aria-label="Sync sections">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "health"}
          className={`library-tab-btn${activeTab === "health" ? " is-active" : ""}`}
          onClick={() => setActiveTab("health")}
        >
          Health &amp; OCI
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "alerts"}
          className={`library-tab-btn${activeTab === "alerts" ? " is-active" : ""}`}
          onClick={() => setActiveTab("alerts")}
        >
          Alerts
          {combinedAlerts.length > 0 && <span className="sync-tab-pill is-warn">{combinedAlerts.length}</span>}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "run"}
          className={`library-tab-btn${activeTab === "run" ? " is-active" : ""}`}
          onClick={() => setActiveTab("run")}
        >
          Run &amp; Logs
          {activeJob && <span className="sync-tab-pill is-running">●</span>}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "schedules"}
          className={`library-tab-btn${activeTab === "schedules" ? " is-active" : ""}`}
          onClick={() => setActiveTab("schedules")}
        >
          Schedules ({schedules.length})
        </button>
      </div>

      {statusText && (
        <div className="app-banner is-info sync-banner" role="status">
          <span>
            {bannerJob ? `${statusText} · Job #${bannerJob.id}` : statusText}
            {bannerJob && <span className="sync-banner-start">{bannerJob.status === "queued" ? " · Queued " : " · Started "}{formatSyncStartTime(bannerJob.started_at || bannerJob.created_at)}</span>}
          </span>
          <button type="button" className="app-banner-close" aria-label="Dismiss sync status" onClick={() => useSyncJobsStore.setState({ statusText: "" })}>×</button>
        </div>
      )}
      {errorText && (
        <div className="app-banner is-error sync-banner" role="alert">
          <span>
            {bannerJob ? `${errorText} · Job #${bannerJob.id}` : errorText}
            {bannerJob && <span className="sync-banner-start">{bannerJob.status === "queued" ? " · Queued " : " · Started "}{formatSyncStartTime(bannerJob.started_at || bannerJob.created_at)}</span>}
          </span>
          <button type="button" className="app-banner-close" aria-label="Dismiss sync error" onClick={() => useSyncJobsStore.setState({ errorText: "" })}>×</button>
        </div>
      )}

      <div id="sync-jobs-body" className="sync-jobs-body">
        {activeTab === "alerts" && (
          <div className="sync-alerts-stack" role="region" aria-label="Health alerts grouped by issue type">
            {groupedAlerts.length > 0 ? groupedAlerts.map((group) => (
              <section key={group.id} className={`sync-alert-group is-${group.id}`} aria-labelledby={`sync-alert-${group.id}`}>
                <h3 id={`sync-alert-${group.id}`}>
                  {group.label}<span className="sync-alert-count">{group.alerts.length}</span>
                </h3>
                {group.alerts.map((alert, idx) => (
                  <div key={`${alert.station_id}-${alert.category}-${idx}`} className={`sync-alert-item is-${alert.level}`}>
                    <span className={`health-dot is-${alert.level}`} aria-hidden="true" />
                    <span>{alert.message}</span>
                  </div>
                ))}
              </section>
            )) : (
              <p className="sync-empty-state">No active alerts. Recording, transcription, schedule, and infrastructure checks are clear.</p>
            )}
          </div>
        )}
        {activeTab === "health" && (
          <>
            {(activeJob || selectedJob || jobs[0]) && (
              <SyncPipelineDiagram job={(activeJob || selectedJob || jobs[0])!} history={jobs} />
            )}
            <OciPipelineDiagram status={ociStatus} />

            {/* 1. KPI Telemetry Grid */}
            <div className="sync-kpi-grid">
              {/* Local Archive & Disk Card */}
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

              {/* OCI Watcher & Bulletin Queue Card */}
              <article className="sync-kpi-card">
                <div className="sync-kpi-head">
                  <span className="sync-kpi-label">OCI Watcher &amp; Queue</span>
                  {ociStatus?.available ? (
                    <span className={`sync-badge ${ociStatus.watcher_active ? "is-success" : "is-danger"}`}>
                      {ociStatus.watcher_active ? "Active" : ociStatus.watcher_status || "Down"}
                    </span>
                  ) : (
                    <span className="sync-badge is-muted">{refreshingOci ? "Probing…" : "Offline"}</span>
                  )}
                </div>
                {ociStatus?.available ? (
                  <>
                    <div className="sync-kpi-value">
                      {ociStatus.pending_wavs?.total ?? 0} <span className="sync-kpi-unit">queued WAVs</span>
                    </div>
                    <div className="sync-kpi-meta">
                      <span>Host: {ociStatus.ssh_host || "colorcode-vm"}</span>
                      {typeof ociStatus.disk_free_gb === "number" && (
                        <span>
                          OCI /data/hdd: {ociStatus.disk_free_gb} / {ociStatus.disk_total_gb} GB free
                        </span>
                      )}
                    </div>
                    {typeof ociStatus.disk_used_pct === "number" && (
                      <div className="sync-progress-track" aria-label={`OCI disk used ${ociStatus.disk_used_pct}%`}>
                        <div
                          className={`sync-progress-fill${ociStatus.disk_used_pct >= 85 ? " is-warn" : ""}`}
                          style={{ width: `${Math.min(100, Math.max(2, ociStatus.disk_used_pct))}%` }}
                        />
                      </div>
                    )}
                    {(ociStatus.pending_wavs?.by_station?.length ?? 0) > 0 && (
                      <div className="sync-chip-list">
                        {ociStatus.pending_wavs!.by_station!.map((item) => (
                          <span key={item.station} className="sync-mini-chip">
                            {item.station.replace(/^AIR_|^FM_/, "")}: {item.count}
                          </span>
                        ))}
                      </div>
                    )}
                  </>
                ) : (
                  <>
                    <div className="sync-kpi-value is-muted">Unavailable</div>
                    <p className="sync-kpi-note">{ociStatus?.error || "Click Refresh OCI to probe watcher & queue."}</p>
                  </>
                )}
              </article>

              {/* Colab Compute Quota Card */}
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
                    <p className="sync-kpi-note">{colabUsage?.error || "Click Colab to query quota."}</p>
                  </>
                )}
              </article>
            </div>

            {/* 1.5 Live OCI Capture (Shravana) — Detailed Admin View */}
            <div className="admin-settings-section oci-capture-section">
              <div className="sync-section-head">
                <div>
                  <h3>
                    Live OCI Capture (Shravana)
                    {ociStatus?.capture && (
                      <span className="oci-capture-count-inline">
                        {" "}
                        · {ociStatus.capture.capturing_count}/{ociStatus.capture.total_stations} capturing
                      </span>
                    )}
                  </h3>
                  <p className="sync-section-sub">
                    Live ffmpeg station recorders and active segment writes on {ociStatus?.ssh_host || "colorcode-vm"}.
                  </p>
                </div>
                <div className="oci-capture-badges">
                  {ociStatus?.capture && (
                    <>
                      <span
                        className={`sync-badge ${ociStatus.capture.shravana_active ? "is-success" : "is-danger"}`}
                      >
                        Shravana: {ociStatus.capture.shravana_active ? "Active" : ociStatus.capture.shravana_status || "Down"}
                      </span>
                      <span
                        className={`sync-badge ${ociStatus.capture.chromium_active ? "is-success" : "is-warn"}`}
                      >
                        Chromium: {ociStatus.capture.chromium_active ? "Active" : ociStatus.capture.chromium_status || "Down"}
                      </span>
                      {(ociStatus.capture.stalled_count ?? 0) > 0 && (
                        <span className="sync-badge is-warn">{ociStatus.capture.stalled_count} stalled</span>
                      )}
                      {(ociStatus.capture.offline_count ?? 0) > 0 && (
                        <span className="sync-badge is-danger">{ociStatus.capture.offline_count} offline</span>
                      )}
                    </>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void refreshOciStatus(true)}
                    disabled={refreshingOci}
                  >
                    {refreshingOci ? "Probing…" : "↻ Refresh"}
                  </button>
                </div>
              </div>

              {!ociStatus?.available ? (
                <p className="sync-empty-state">
                  {ociStatus?.error || "Click Refresh to probe live Shravana capture status on OCI."}
                </p>
              ) : !(ociStatus.capture?.stations?.length) ? (
                <p className="sync-empty-state">No active Shravana station captures detected on OCI.</p>
              ) : (
                <div className="oci-capture-grid" role="list" aria-label="Live OCI station captures">
                  {ociStatus.capture.stations.map((st) => {
                    const stLabel = useSchedulesStore.getState().getStationLabel(
                      st.station_id,
                      useSettingsStore.getState().lang,
                    );
                    const stateClass =
                      st.status === "capturing"
                        ? "is-capturing"
                        : st.status === "stalled"
                          ? "is-stalled"
                          : "is-offline";
                    return (
                      <article key={st.station_id} className={`oci-capture-station ${stateClass}`} role="listitem">
                        <div className="oci-capture-station-head">
                          <span className="oci-capture-station-name">
                            <span className="capture-pulse-dot" aria-hidden="true" />
                            <strong>{stLabel}</strong>
                          </span>
                          <span
                            className={`sync-badge ${
                              st.status === "capturing"
                                ? "is-success"
                                : st.status === "stalled"
                                  ? "is-warn"
                                  : "is-danger"
                            }`}
                          >
                            {st.status}
                          </span>
                        </div>
                        <div className="oci-capture-station-meta">
                          <span>{st.latest_file || "No segment yet"}</span>
                          <span>{formatBytesMb(st.latest_size_bytes)}</span>
                        </div>
                        <div className="oci-capture-station-foot">
                          <span>
                            {typeof st.age_seconds === "number" ? `Updated ${formatDurationShort(st.age_seconds)} ago` : "—"}
                          </span>
                          <span>
                            {st.pid ? `PID ${st.pid} · up ${formatDurationShort(st.uptime_seconds)}` : "No ffmpeg"}
                          </span>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </div>

            {/* 2. Per-Station Health Matrix */}
            <div className="admin-settings-section">
              <div className="sync-section-head">
                <div>
                  <h3>Station Health Matrix ({stationHealth.length})</h3>
                  <p className="sync-section-sub">
                    Recording freshness, bulletin transcription lag (with OCI WAV queue), and schedule playability.
                  </p>
                </div>
              </div>

              {!stationHealth.length ? (
                <p className="sync-empty-state">No station health telemetry available yet.</p>
              ) : (
                <div className="sync-health-table-wrap">
                  <table className="sync-health-table">
                    <thead>
                      <tr>
                        <th>Station</th>
                        <th>Recording</th>
                        <th>Transcription</th>
                        <th>Schedule</th>
                      </tr>
                    </thead>
                    <tbody>
                      {stationHealth.map((row) => {
                        const ociQueued = ociQueueByStation.get(row.station_id) || 0;
                        return (
                          <tr key={row.station_id}>
                            <td className="sync-health-station-cell">
                              <strong>{row.station_id.replace(/^AIR_/, "AIR ").replace(/^FM_/, "FM ")}</strong>
                            </td>
                            <td>
                              <div className="sync-health-cell-main">
                                <span className={`health-dot is-${row.recording.status}`} aria-label={row.recording.status} />
                                <span>
                                  {row.recording.today_chunks}/{row.recording.expected_today_chunks} today
                                </span>
                              </div>
                              <div className="sync-health-cell-sub">
                                {formatAgeMinutes(row.recording.last_chunk_age_min)}
                                {row.recording.corrupt_chunks_today > 0 && (
                                  <span className="sync-health-warn-text">
                                    {" "}
                                    · {row.recording.corrupt_chunks_today} corrupt
                                  </span>
                                )}
                              </div>
                            </td>
                            <td>
                              {!row.has_bulletins ? (
                                <span className="sync-health-cell-sub">No bulletins</span>
                              ) : (
                                <>
                                  <div className="sync-health-cell-main">
                                    <span
                                      className={`health-dot is-${row.transcription.status}`}
                                      aria-label={row.transcription.status}
                                    />
                                    <span>Latest: {formatShortIsoDate(row.transcription.latest_date)}</span>
                                    {ociQueued > 0 && (
                                      <span className="sync-mini-chip is-current" title="Queued on OCI bulletin_wavs">
                                        {ociQueued} OCI
                                      </span>
                                    )}
                                  </div>
                                  <div className="sync-health-cell-sub">
                                    {row.transcription.untranscribed_days > 0
                                      ? `${row.transcription.untranscribed_days}d pending`
                                      : "Up to date"}
                                  </div>
                                </>
                              )}
                            </td>
                            <td>
                              <div className="sync-health-cell-main">
                                <span className={`health-dot is-${row.schedule.status}`} aria-label={row.schedule.status} />
                                <span>
                                  {formatShortIsoDate(row.schedule.latest_date)} ({row.schedule.latest_day_slots} slots)
                                </span>
                              </div>
                              <div className="sync-health-cell-sub">
                                {row.schedule.playable_coverage_pct !== null
                                  ? `${row.schedule.playable_coverage_pct}% playable`
                                  : "No schedule"}
                                {row.schedule.placeholder_slots > 0 && (
                                  <span className="sync-health-warn-text">
                                    {" "}
                                    · {row.schedule.placeholder_slots} placeholder
                                  </span>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* 3. Live Colab Progress Table (from OCI) */}
            <div className="admin-settings-section">
              <div className="sync-section-head">
                <div>
                  <h3>Live OCI Colab Progress</h3>
                  <p className="sync-section-sub">
                    Active watcher run, queued bulletin audio, live stage activity, and OCI pipeline settings.
                  </p>
                </div>
                {ociStatus?.checked_at && (
                  <span className="sync-mini-chip">Updated {formatTimestamp(ociStatus.checked_at)} · refreshes every 30s</span>
                )}
              </div>
              {ociStatus?.available && (
                <>
                  <div className="sync-kpi-meta">
                    <span>
                      Session: <strong>{ociStatus.colab_session?.session_name || "No active Colab lease"}</strong>
                    </span>
                    {ociStatus.colab_session?.started_at && (
                      <span>Started {formatEpochTimestamp(ociStatus.colab_session.started_at)}</span>
                    )}
                    {ociStatus.colab_session?.last_activity_at && (
                      <span>Last activity {formatElapsedSince(ociStatus.colab_session.last_activity_at)}</span>
                    )}
                  </div>
                  {latestBatchActivity && dismissedBatchActivity !== latestBatchActivity && (
                    <div className="app-banner is-info sync-banner" role="status">
                      <div>
                        <strong>
                          {batchLabel ? `Batch ${batchLabel}` : "Current stage activity"}
                          {activeJob && ` · Job #${activeJob.id}`}
                          {!activeJob && ociStatus.colab_session?.session_name && ` · Colab run ID ${ociStatus.colab_session.session_name}`}
                        </strong>
                        <span className="live-sync-stage">
                          Run started {formatSyncStartTime(activeOciRun?.started_at ?? ociStatus.colab_session?.started_at)}
                        </span>
                        <pre className="sync-colab-progress-pre">{latestBatchActivity}</pre>
                      </div>
                      <button type="button" className="app-banner-close" aria-label="Dismiss Colab activity" onClick={() => setDismissedBatchActivity(latestBatchActivity)}>×</button>
                    </div>
                  )}
                  <div className="sync-health-detail-grid">
                    <div>
                      <h4>Pending WAV queue</h4>
                      <p className="sync-section-sub">
                        {ociStatus.pending_wavs?.total ?? 0} pending
                      </p>
                      {ociStatus.pending_wavs?.by_station?.length ? (
                        <div className="sync-chip-list">
                          {ociStatus.pending_wavs.by_station.map(({ station, count }) => (
                            <span className="sync-mini-chip" key={station}>
                              {station.replace(/^AIR_|^FM_/, "")}: {count} WAVs
                            </span>
                          ))}
                        </div>
                      ) : (
                        <p className="sync-empty-state">No WAVs currently queued.</p>
                      )}
                    </div>
                    <div>
                      <h4>OCI pipeline settings</h4>
                      <div className="sync-chip-list">
                        {typeof ociStatus.pipeline_config?.watcher?.drain_interval_minutes === "number" && (
                          <span className="sync-mini-chip">Colab drain every {ociStatus.pipeline_config.watcher.drain_interval_minutes}m</span>
                        )}
                        {typeof ociStatus.pipeline_config?.watcher?.reconcile_interval_sec === "number" && (
                          <span className="sync-mini-chip">Reconcile {formatDurationShort(ociStatus.pipeline_config.watcher.reconcile_interval_sec)}</span>
                        )}
                        {ociStatus.pipeline_config?.colab?.default_gpu && (
                          <span className="sync-mini-chip">GPU {ociStatus.pipeline_config.colab.default_gpu}</span>
                        )}
                        {typeof ociStatus.pipeline_config?.colab?.max_batch_wavs === "number" && (
                          <span className="sync-mini-chip">Up to {ociStatus.pipeline_config.colab.max_batch_wavs} WAVs/batch</span>
                        )}
                        {typeof ociStatus.pipeline_config?.colab?.batch_days === "number" && (
                          <span className="sync-mini-chip">{ociStatus.pipeline_config.colab.batch_days}-day batch window</span>
                        )}
                        {ociStatus.pipeline_config?.today_live_sync?.interval_minutes && (
                          <span className="sync-mini-chip">
                            Local transcript sync every {ociStatus.pipeline_config.today_live_sync.interval_minutes}m
                            {ociStatus.pipeline_config.today_live_sync.window_start_hhmm && ociStatus.pipeline_config.today_live_sync.window_end_hhmm
                              ? ` · ${ociStatus.pipeline_config.today_live_sync.window_start_hhmm}–${ociStatus.pipeline_config.today_live_sync.window_end_hhmm} IST`
                              : ""}
                          </span>
                        )}
                      </div>
                      {ociStatus.pipeline_config?.pending_wavs_dir && (
                        <p className="sync-section-sub">Queue path: <code>{ociStatus.pipeline_config.pending_wavs_dir}</code></p>
                      )}
                    </div>
                  </div>
                  {ociStatus.colab_activity?.length ? (
                    <div className="sync-colab-live-activity">
                      <h4>Recent watcher and Colab activity</h4>
                      <pre className="sync-colab-progress-pre">{ociStatus.colab_activity.slice(-14).join("\n")}</pre>
                    </div>
                  ) : null}
                </>
              )}
              {ociStatus?.colab_progress ? (
                <details className="sync-colab-summary-details">
                  <summary>Station and stage summary</summary>
                  <pre className="sync-colab-progress-pre">{ociStatus.colab_progress}</pre>
                </details>
              ) : !ociStatus?.colab_activity?.length ? (
                <p className="sync-empty-state">
                  {ociStatus?.available
                    ? "No active or recent Colab progress table on OCI."
                    : "OCI offline — click Refresh OCI to fetch live progress."}
                </p>
              ) : null}
            </div>
            <OciActivitySection
              status={ociStatus}
              refreshing={refreshingOci}
              onRefresh={() => void refreshOciStatus(true)}
            />
          </>
        )}

        {activeTab === "run" && (
          <>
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
              if (selectedStation) {
                payload.stations = [selectedStation];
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
                <span>Station</span>
                <select
                  className="control"
                  value={selectedStation}
                  onChange={(e) => setSelectedStation(e.target.value)}
                >
                  <option value="">All stations</option>
                  {stationOptions.map((st) => (
                    <option key={st.id} value={st.id}>
                      {st.label}
                    </option>
                  ))}
                </select>
              </label>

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
                            Job #{job.id} · {formatJobTitle(job, totalStations)}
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
                                        Job #{job.id} · {formatJobTitle(job, totalStations)}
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
          </>
        )}

        {activeTab === "schedules" && (
        /* 4. Recurring Schedules Card */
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
        )}
      </div>
    </section>
  );
};
