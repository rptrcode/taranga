import React, { useEffect, useState } from "react";
import type { SyncJob, SyncStageMetric, SyncSubstageMetric } from "../../core/types";
import { useSettingsStore } from "../settings/settingsStore";
import { estimateOciRunEta, estimateSyncEta } from "./etaEstimator";
import { formatSyncStartTime } from "./formatSyncStartTime";
import { useSyncJobsStore } from "./syncJobsStore";

const STAGE_LABELS: Record<string, string> = {
  pull: "Pull audio",
  pull_transcripts: "Pull transcripts",
  prep: "Prepare audio",
  colab: "Colab processing",
  extract: "Extract schedules",
};
const SYNC_COMPLETION_STORAGE_KEY = "taranga-sync-completion-notice";
const SYNC_COMPLETION_DISMISSED_KEY = "taranga-sync-completion-dismissed-id";

type SyncCompletionNotice = Pick<SyncJob, "id" | "title" | "summary_text" | "started_at" | "finished_at">;

function readStoredCompletion(): SyncCompletionNotice | null {
  try {
    const value = window.localStorage.getItem(SYNC_COMPLETION_STORAGE_KEY);
    if (!value) return null;
    const notice = JSON.parse(value) as Partial<SyncCompletionNotice>;
    return typeof notice.id === "number" ? notice as SyncCompletionNotice : null;
  } catch {
    return null;
  }
}

function readDismissedCompletionId(): number | null {
  try {
    const value = Number(window.localStorage.getItem(SYNC_COMPLETION_DISMISSED_KEY));
    return Number.isInteger(value) && value > 0 ? value : null;
  } catch {
    return null;
  }
}

function getMetricProgress(job: SyncJob): { done: number; total: number } {
  const requested = Array.isArray(job.params?.stages) ? job.params.stages.map(String) : ["pull", "pull_transcripts", "extract"];
  const stages = requested.length ? requested : ["pull", "pull_transcripts", "extract"];
  if (job.status === "succeeded") return { done: stages.length, total: stages.length };
  const completed = new Set([...(job.completed_stages || []), ...(job.skipped_stages || [])]);
  let done = stages.filter((id) => completed.has(id)).length;
  const stage = job.current_stage ? job.stage_metrics?.[job.current_stage] : undefined;
  if (!stage || !job.current_stage || !stages.includes(job.current_stage)) return { done, total: stages.length };
  const activeSubstage = job.current_substage ? stage.substages?.[job.current_substage] : undefined;
  const metrics = [...(activeSubstage ? [activeSubstage] : []), stage as SyncStageMetric];
  for (const metric of metrics) {
    const values = metric as SyncStageMetric & SyncSubstageMetric;
    const completed = values.files_done ?? values.stations_done ?? values.batch ?? values.done;
    const total = values.files_total ?? values.stations_total ?? values.batch_total ?? values.total;
    if (typeof completed === "number" && typeof total === "number" && total > 0) {
      done += Math.max(0, Math.min(completed, total)) / total;
      break;
    }
  }
  return { done: Math.min(done, stages.length), total: stages.length };
}

function formatEta(seconds: number): string {
  const rounded = Math.max(0, Math.ceil(seconds));
  if (rounded < 60) return `${rounded}s`;
  const minutes = Math.ceil(rounded / 60);
  if (minutes < 60) return `${minutes}m`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

function getLatestColabActivity(lines: string[] | undefined): string | null {
  const latest = [...(lines || [])].reverse().find((line) =>
    /\[(?:HEARTBT|BATCH|BATCH->)\s*\].*\b\d+\/\d+|\bBatch\s+\d+\/\d+/i.test(line),
  );
  if (!latest) return null;
  const batch = latest.match(/\bBatch\s+(\d+)\/(\d+)/i);
  const time = latest.match(/(?:T|\s)(\d{2}:\d{2})(?::\d{2})?/);
  if (!batch) return null;
  return `Batch ${batch[1]}/${batch[2]}${time ? ` · ${time[1]}` : ""}`;
}

export function LiveSyncBanner({ onOpenSync }: { onOpenSync: () => void }): React.JSX.Element | null {
  const [dismissedKey, setDismissedKey] = useState<string | null>(null);
  const [storedCompletion, setStoredCompletion] = useState<SyncCompletionNotice | null>(readStoredCompletion);
  const [dismissedCompletionId, setDismissedCompletionId] = useState<number | null>(readDismissedCompletionId);
  const jobs = useSyncJobsStore((state) => state.jobs);
  const ociStatus = useSyncJobsStore((state) => state.ociStatus);
  const loadAll = useSyncJobsStore((state) => state.loadAll);
  const lang = useSettingsStore((state) => state.lang);

  useEffect(() => {
    const header = document.getElementById("app-header");
    if (!header) return;
    const updateHeaderHeight = () => {
      document.documentElement.style.setProperty("--app-header-height", `${header.getBoundingClientRect().height}px`);
    };
    updateHeaderHeight();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(updateHeaderHeight);
    observer?.observe(header);
    window.addEventListener("resize", updateHeaderHeight);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", updateHeaderHeight);
    };
  }, []);

  useEffect(() => {
    void loadAll({ silent: true });
    const interval = window.setInterval(() => void loadAll({ silent: true }), 5000);
    return () => window.clearInterval(interval);
  }, [loadAll]);

  const liveJob = jobs.find((job) => job.status === "running") || jobs.find((job) => job.status === "queued");
  const colabActivityLines = ociStatus?.colab_activity || [];
  const colabActivity = getLatestColabActivity(colabActivityLines);
  const colabSession = ociStatus?.colab_session?.session_name;
  const ociRun = ociStatus?.oci_runs?.find((run) => run.status === "running") || ociStatus?.oci_runs?.[0];
  const hasOciColabProgress = Boolean(
    ociStatus?.available && ociStatus.watcher_active && (colabSession || colabActivityLines.length),
  );
  const recentCompletedJob = jobs.find((job) => {
    if (job.status !== "succeeded" || !job.finished_at) return false;
    const age = Date.now() - Date.parse(job.finished_at);
    return Number.isFinite(age) && age >= 0 && age <= 10 * 60 * 1000;
  });
  useEffect(() => {
    if (!recentCompletedJob || recentCompletedJob.id === dismissedCompletionId || storedCompletion?.id === recentCompletedJob.id) return;
    const notice: SyncCompletionNotice = {
      id: recentCompletedJob.id,
      title: recentCompletedJob.title,
      summary_text: recentCompletedJob.summary_text,
      started_at: recentCompletedJob.started_at || recentCompletedJob.created_at,
      finished_at: recentCompletedJob.finished_at,
    };
    try {
      window.localStorage.setItem(SYNC_COMPLETION_STORAGE_KEY, JSON.stringify(notice));
    } catch {
      // Keep the success summary in component state when browser storage is unavailable.
    }
    setStoredCompletion(notice);
  }, [dismissedCompletionId, recentCompletedJob?.finished_at, recentCompletedJob?.id, recentCompletedJob?.summary_text, recentCompletedJob?.title, storedCompletion?.id]);
  const completionJob = storedCompletion && storedCompletion.id !== dismissedCompletionId
    ? storedCompletion
    : recentCompletedJob && recentCompletedJob.id !== dismissedCompletionId
      ? recentCompletedJob
      : null;
  const bannerKey = liveJob
    ? `job:${liveJob.id}`
    : hasOciColabProgress
      ? `oci:${ociRun?.id ?? colabSession ?? "active"}`
      : completionJob
        ? `completed:${completionJob.id}`
        : "";
  if (!bannerKey || dismissedKey === bannerKey) return null;
  if (!liveJob && !hasOciColabProgress && completionJob) {
    return (
      <section className="app-banner is-success live-sync-banner" role="status" aria-live="polite">
        <span>
          ✓ {completionJob.title || "Sync"} #{completionJob.id} completed successfully.
        </span>
        <span className="live-sync-stage">
          {lang === "kn" ? "ಪ್ರಾರಂಭ ಸಮಯ" : "Started"} {formatSyncStartTime(completionJob.started_at)}
        </span>
        <button type="button" className="app-banner-close" aria-label="Dismiss sync completion summary" onClick={() => {
          try {
            window.localStorage.setItem(SYNC_COMPLETION_DISMISSED_KEY, String(completionJob.id));
          } catch {
            // The current component still hides the notice if persistent storage is unavailable.
          }
          setDismissedCompletionId(completionJob.id);
          setDismissedKey(bannerKey);
        }}>×</button>
      </section>
    );
  }
  const progress = liveJob ? getMetricProgress(liveJob) : null;
  const percent = progress ? Math.round((progress.done / progress.total) * 100) : null;
  const fullSyncEta = liveJob ? estimateSyncEta(liveJob, jobs) : null;
  const colabLive = ociStatus?.colab_live;
  const ociRunEta = ociRun && ociStatus?.oci_runs
    ? estimateOciRunEta(ociRun, ociStatus.oci_runs)
    : null;
  const hasLiveColabEta = typeof colabLive?.remaining_seconds === "number"
    && typeof colabLive.sample_files === "number"
    && colabLive.sample_files > 0;
  const detail = liveJob?.substage_detail?.trim();
  const status = liveJob
    ? liveJob.status === "queued"
      ? (lang === "kn" ? "ಲೈವ್ ಸಿಂಕ್ ಸರದಿಯಲ್ಲಿದೆ" : "Live sync queued")
      : (lang === "kn" ? "ನೇರ ಪ್ರಸಾರ ಸಿಂಕ್ ನಡೆಯುತ್ತಿದೆ" : "Live sync in progress")
    : ociRun
      ? (lang === "kn" ? `OCI ಕೋಲ್ಯಾಬ್ ಪ್ರಗತಿ · ರನ್ #${ociRun.id}` : `Live OCI Colab progress · Run #${ociRun.id}`)
      : (lang === "kn" ? "OCI ಕೋಲ್ಯಾಬ್ ಪ್ರಗತಿ" : "Live OCI Colab progress");
  const stageLabels = lang === "kn"
    ? { pull: "ಆಡಿಯೊ ಪಡೆಯಲಾಗುತ್ತಿದೆ", pull_transcripts: "ಪ್ರತಿಲಿಪಿ ಪಡೆಯಲಾಗುತ್ತಿದೆ", prep: "ಆಡಿಯೊ ಸಿದ್ಧಪಡಿಸಲಾಗುತ್ತಿದೆ", colab: "ಕೋಲ್ಯಾಬ್ ಪ್ರಕ್ರಿಯೆ", extract: "ವೇಳಾಪಟ್ಟಿ ಹೊರತೆಗೆಯಲಾಗುತ್ತಿದೆ" }
    : STAGE_LABELS;
  const stageName = liveJob
    ? liveJob.current_stage
      ? stageLabels[liveJob.current_stage as keyof typeof stageLabels] || liveJob.current_stage
      : (lang === "kn" ? "ಪ್ರಾರಂಭಿಸಲಾಗುತ್ತಿದೆ" : "Starting")
    : (lang === "kn" ? "ಕೋಲ್ಯಾಬ್ ಅವಧಿ ಸಕ್ರಿಯ" : "Colab session active");
  const startLabel = liveJob
    ? liveJob.status === "queued"
      ? (lang === "kn" ? "ಸರದಿಗೆ ಸೇರಿದ್ದು" : "Queued")
      : (lang === "kn" ? "ಪ್ರಾರಂಭ" : "Started")
    : ociRun?.started_at
      ? (lang === "kn" ? "ಪ್ರಾರಂಭ" : "Started")
      : (lang === "kn" ? "ಅವಧಿ ಪ್ರಾರಂಭ" : "Session started");
  const startTime = liveJob
    ? formatSyncStartTime(liveJob.started_at || liveJob.created_at)
    : ociRun?.started_at
      ? formatSyncStartTime(ociRun.started_at)
      : formatSyncStartTime(ociStatus?.colab_session?.started_at);

  return (
    <section className="app-banner app-banner--live live-sync-banner" role="status" aria-live="polite" aria-label={status}>
      <div className="live-sync-banner-copy">
        <strong>{liveJob ? `${status} · Job #${liveJob.id}` : status}</strong>
        {detail && <span className="live-sync-stage">{stageName} · {detail}</span>}
        {!detail && <span className="live-sync-stage">{stageName}</span>}
        <span className="live-sync-stage">{startLabel} {startTime}</span>
        {hasOciColabProgress && colabActivity && (
          <span className="live-sync-stage">OCI · {colabActivity}</span>
        )}
        {liveJob && (liveJob.status === "queued" || fullSyncEta) && (
          <span className="live-sync-eta">
            {liveJob.status === "queued"
              ? (lang === "kn" ? "ಪ್ರಾರಂಭಕ್ಕಾಗಿ ಕಾಯುತ್ತಿದೆ" : "Waiting to start")
              : fullSyncEta
                ? lang === "kn"
                  ? `ಪೂರ್ಣ ಸಿಂಕ್ ~${formatEta(fullSyncEta.totalSeconds)} ಒಟ್ಟು · ~${formatEta(fullSyncEta.remainingSeconds)} ಬಾಕಿ · ${fullSyncEta.sampleCount} ಹಿಂದಿನ ರನ್`
                  : `Full sync ~${formatEta(fullSyncEta.totalSeconds)} total · ~${formatEta(fullSyncEta.remainingSeconds)} left · ${fullSyncEta.sampleCount} matching runs`
                : null}
          </span>
        )}
        {hasOciColabProgress && (typeof colabLive?.current_batch_eta_seconds === "number" || hasLiveColabEta || ociRunEta) && (
          <span className="live-sync-eta">
            {colabLive?.stage && `${colabLive.active_station ? `${colabLive.active_station} · ` : ""}${colabLive.stage} · `}
            {colabLive?.batch && colabLive.batch_total ? `batch ${colabLive.batch}/${colabLive.batch_total} · ` : ""}
            {typeof colabLive?.current_batch_eta_seconds === "number"
              ? lang === "kn"
                ? `ಈ ಬ್ಯಾಚ್ ~${formatEta(colabLive.current_batch_eta_seconds)}`
                : `Current batch ~${formatEta(colabLive.current_batch_eta_seconds)}`
              : ""}
            {hasLiveColabEta
              ? lang === "kn"
                ? ` · ಒಟ್ಟು ~${formatEta(colabLive?.remaining_seconds ?? 0)} · ${colabLive?.sample_files ?? 0} ಪೂರ್ಣಗೊಂಡ WAV ಆಧಾರಿತ`
                : ` · Colab total ~${formatEta(colabLive?.remaining_seconds ?? 0)} · based on ${colabLive?.sample_files ?? 0} completed WAVs`
              : ""}
            {!hasLiveColabEta && ociRunEta && (lang === "kn"
              ? `ರನ್ ~${formatEta(ociRunEta.totalSeconds)} ಒಟ್ಟು · ~${formatEta(ociRunEta.remainingSeconds)} ಬಾಕಿ · ${ociRunEta.sampleCount} ಹಿಂದಿನ ರನ್`
              : `Run ~${formatEta(ociRunEta.totalSeconds)} total · ~${formatEta(ociRunEta.remainingSeconds)} left · ${ociRunEta.sampleCount} past run${ociRunEta.sampleCount === 1 ? "" : "s"}`)}
          </span>
        )}
      </div>
      {progress && (
        <div className="live-sync-progress-wrap">
          <div className={`live-sync-progress-track${percent === null ? " is-indeterminate" : ""}`}>
            <span style={percent === null ? undefined : { width: `${percent}%` }} />
          </div>
          {percent !== null && <small>{percent}% · {progress.done}/{progress.total}</small>}
        </div>
      )}
      <button type="button" className="btn btn-sm live-sync-open-button" onClick={onOpenSync}>
        {lang === "kn" ? "ಸಿಂಕ್ ಪುಟಕ್ಕೆ ಹೋಗಿ" : "Open sync page"}
      </button>
      <button type="button" className="app-banner-close" aria-label="Dismiss live sync notice" onClick={() => setDismissedKey(bannerKey)}>
        ×
      </button>
    </section>
  );
}
