import type { OciRunRecord, SyncJob } from "../../core/types";

export interface SyncEtaEstimate {
  kind: "daily" | "manual";
  sampleCount: number;
  totalSeconds: number;
  remainingSeconds: number;
  stageSeconds: Record<string, number>;
  workloadAdjusted: boolean;
}

function category(job: SyncJob): "daily" | "manual" {
  return (job.triggered_by || "").startsWith("schedule:") ? "daily" : "manual";
}

function stages(job: SyncJob): string[] {
  const raw = job.params?.stages;
  return Array.isArray(raw) ? raw.map(String).sort() : [];
}

function scopeMatches(a: SyncJob, b: SyncJob): boolean {
  const ap = a.params || {};
  const bp = b.params || {};
  const stationCount = (p: Record<string, unknown>) => Array.isArray(p.stations) ? p.stations.length : 0;
  const dateCount = (p: Record<string, unknown>) => Array.isArray(p.dates) ? p.dates.length : 0;
  return category(a) === category(b)
    && stages(a).join(",") === stages(b).join(",")
    && String(ap.date_mode || "") === String(bp.date_mode || "")
    && stationCount(ap) === stationCount(bp)
    && dateCount(ap) === dateCount(bp)
    && Number(ap.last_days || 0) === Number(bp.last_days || 0);
}

function duration(job: SyncJob): number | null {
  if (!job.started_at || !job.finished_at) return null;
  const seconds = (Date.parse(job.finished_at) - Date.parse(job.started_at)) / 1000;
  return Number.isFinite(seconds) && seconds > 0 ? seconds : null;
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

export interface OciRunEtaEstimate {
  sampleCount: number;
  totalSeconds: number;
  remainingSeconds: number;
}

function ociRunDuration(run: OciRunRecord): number | null {
  if (!run.started_at || !run.finished_at) return null;
  const seconds = (Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000;
  return Number.isFinite(seconds) && seconds > 0 ? seconds : null;
}

/** Estimate an active OCI drain from completed runs with matching WAV/recombine work. */
export function estimateOciRunEta(
  current: OciRunRecord,
  history: OciRunRecord[],
  now = Date.now(),
): OciRunEtaEstimate | null {
  if (current.status !== "running" || !current.started_at || current.pending_wavs == null || current.recombine_targets == null) {
    return null;
  }
  const pendingWavs = current.pending_wavs;
  const recombineTargets = current.recombine_targets;
  if (pendingWavs === 0 && recombineTargets === 0) return null;
  const currentHasWavs = pendingWavs > 0;
  const candidates = history.flatMap((past) => {
    if (past.id === current.id || past.status !== "succeeded" || past.pending_wavs == null || past.recombine_targets == null) return [];
    if ((past.pending_wavs > 0) !== currentHasWavs) return [];
    const seconds = ociRunDuration(past);
    if (seconds === null) return [];
    const ratios: number[] = [];
    if (pendingWavs > 0 && past.pending_wavs > 0) ratios.push(pendingWavs / past.pending_wavs);
    if (recombineTargets > 0 && past.recombine_targets > 0) ratios.push(recombineTargets / past.recombine_targets);
    return [{ seconds: seconds * (ratios.length ? median(ratios) : 1) }];
  }).slice(0, 20);
  if (!candidates.length) return null;
  const totalSeconds = median(candidates.map((candidate) => candidate.seconds));
  const startedAt = Date.parse(current.started_at);
  const elapsed = Number.isFinite(startedAt) ? Math.max(0, (now - startedAt) / 1000) : 0;
  return { sampleCount: candidates.length, totalSeconds, remainingSeconds: Math.max(0, totalSeconds - elapsed) };
}

function stageWorkload(job: SyncJob, stage: string): number | null {
  const metric = job.stage_metrics?.[stage];
  if (!metric) return null;
  for (const value of [metric.files_total, metric.files_done, metric.batch_total]) {
    if (typeof value === "number" && value > 0) return value;
  }
  return null;
}

function workloadScale(current: SyncJob, past: SyncJob): number | null {
  const nowMetrics = current.stage_metrics || {};
  const pastMetrics = past.stage_metrics || {};
  const ratios: number[] = [];
  for (const stage of stages(current)) {
    const now = stageWorkload(current, stage);
    const before = stageWorkload(past, stage);
    if (now !== null && before !== null) ratios.push(now / before);
  }
  if (!ratios.length) return null;
  return median(ratios);
}

export function estimateSyncEta(job: SyncJob, history: SyncJob[], now = Date.now()): SyncEtaEstimate | null {
  if (job.status !== "running" && job.status !== "queued") return null;
  const candidates = history
    .filter((past) => past.id !== job.id && past.status === "succeeded" && scopeMatches(job, past))
    .map((past) => ({ job: past, duration: duration(past) }))
    .filter((item): item is { job: SyncJob; duration: number } => item.duration !== null)
    .slice(0, 20);
  if (!candidates.length) return null;

  const scaledTotals = candidates.map(({ job: past, duration: seconds }) => {
    const scale = workloadScale(job, past);
    return seconds * (scale ?? 1);
  });
  const totalSeconds = median(scaledTotals);
  const startedAt = Date.parse(job.started_at || job.created_at || "");
  const elapsed = Number.isFinite(startedAt) ? Math.max(0, (now - startedAt) / 1000) : 0;
  const stageSeconds: Record<string, number> = {};
  for (const stage of stages(job)) {
    const estimates = candidates.flatMap(({ job: past }) => {
      const seconds = past.stage_metrics?.[stage]?.duration_seconds;
      if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds <= 0) return [];
      const nowWork = stageWorkload(job, stage);
      const pastWork = stageWorkload(past, stage);
      return [seconds * (nowWork !== null && pastWork !== null ? nowWork / pastWork : 1)];
    });
    if (estimates.length) stageSeconds[stage] = median(estimates);
  }
  const adjusted = candidates.some(({ job: past }) => workloadScale(job, past) !== null);
  return {
    kind: category(job),
    sampleCount: candidates.length,
    totalSeconds,
    remainingSeconds: Math.max(0, totalSeconds - elapsed),
    stageSeconds,
    workloadAdjusted: adjusted,
  };
}
