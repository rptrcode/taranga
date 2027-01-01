import React, { useEffect, useMemo, useRef, useState } from "react";
import type { SyncJob, SyncStageMetric, SyncSubstageMetric } from "../../core/types";
import { estimateSyncEta } from "./etaEstimator";

interface SubstageDef {
  id: string;
  label: string;
  description: string;
}

interface StageDef {
  id: string;
  label: string;
  description: string;
  substages: SubstageDef[];
}

const CANONICAL_STAGE_ORDER = ["pull", "pull_transcripts", "prep", "colab", "extract"] as const;

const STAGE_DEFS: Record<string, StageDef> = {
  pull: {
    id: "pull",
    label: "Pull Audio",
    description: "Downloads completed 15-minute broadcast recordings from OCI into your local fm_archive folder.",
    substages: [
      {
        id: "pull.discover",
        label: "Discover",
        description: "Lists available day folders on OCI and filters files older than the safety age window.",
      },
      {
        id: "pull.transfer",
        label: "Rsync Audio",
        description: "Transfers eligible station recordings in parallel streams into local WeekNN/DDMMYY folders.",
      },
      {
        id: "pull.prune",
        label: "Prune Remote",
        description: "Removes emptied past-day folders on OCI after files have been moved locally.",
      },
    ],
  },
  pull_transcripts: {
    id: "pull_transcripts",
    label: "Pull Transcripts",
    description: "Fetches finished Kannada, English, and Romanized bulletin transcripts from OCI.",
    substages: [
      {
        id: "pull_transcripts.rsync",
        label: "Sync .txt",
        description: "Runs one station-filtered rsync pass from OCI transcripts/ into your local transcripts/ directory.",
      },
    ],
  },
  prep: {
    id: "prep",
    label: "Prep WAVs",
    description: "Finds recordings overlapping bulletin windows and slices them into 16kHz mono WAVs for ASR.",
    substages: [
      {
        id: "prep.scan",
        label: "Scan Windows",
        description: "Matches recorded chunks against each station's configured bulletin broadcast times.",
      },
      {
        id: "prep.transcode",
        label: "Slice & 16k WAV",
        description: "Uses ffmpeg to trim around the bulletin window and convert to 16kHz mono WAV.",
      },
    ],
  },
  colab: {
    id: "colab",
    label: "Colab GPU",
    description: "Runs 4-stage Kannada ASR, English translation, cleanup, and Romanization on Google Colab.",
    substages: [
      {
        id: "colab.provision",
        label: "Provision & Upload",
        description: "Allocates a Colab GPU runtime, installs packages, and uploads the WAV batch.",
      },
      {
        id: "colab.asr",
        label: "Stage 1: ASR",
        description: "Runs Silero VAD + Whisper Vaani Kannada speech-to-text on bulletin WAVs.",
      },
      {
        id: "colab.translate",
        label: "Stage 2: English",
        description: "Translates merged daily Kannada bulletin lines into English using Gemma-2.",
      },
      {
        id: "colab.refine",
        label: "Stage 3-4: Refine",
        description: "Refines Kannada spelling/formatting and generates CPU Romanized transcripts.",
      },
      {
        id: "colab.download",
        label: "Download",
        description: "Downloads the completed transcript archive from Colab and extracts it.",
      },
    ],
  },
  extract: {
    id: "extract",
    label: "Extract & Maintain",
    description: "Builds station schedule JSONs for the app and runs post-extract archive cleanup, combining, and tagging.",
    substages: [
      {
        id: "extract.parse",
        label: "Parse Schedules",
        description: "Combines transcripts, regular programs, and archive files into web/data/<station>.json.",
      },
      {
        id: "extract.cleanup",
        label: "Audio Cleanup",
        description: "Probes past-day recordings to remove corrupt or truncated (<10s) chunks.",
      },
      {
        id: "extract.combine",
        label: "1h Combine",
        description: "Merges consecutive 15-minute chunks into :00-aligned 1-hour files for smooth playback.",
      },
      {
        id: "extract.tag",
        label: "ID3 / MP4 Tag",
        description: "Embeds station name, program title, and broadcast date metadata into archive files.",
      },
    ],
  },
};

type NodeState = "pending" | "active" | "done" | "skipped" | "failed";

function resolveStageState(job: SyncJob, stageId: string): NodeState {
  const skipped = new Set(job.skipped_stages || []);
  const completed = new Set(job.completed_stages || []);
  if (skipped.has(stageId)) return "skipped";
  if (completed.has(stageId)) return "done";
  if (job.current_stage === stageId) {
    if (job.status === "failed") return "failed";
    if (job.status === "cancelled") return "skipped";
    if (job.status === "succeeded") return "done";
    return "active";
  }
  return "pending";
}

function resolveSubstageState(job: SyncJob, stageState: NodeState, subId: string): NodeState {
  const completedSubs = new Set(job.completed_substages || []);
  if (completedSubs.has(subId)) return "done";
  if (job.current_substage === subId) {
    if (job.status === "failed") return "failed";
    if (job.status === "cancelled") return "skipped";
    if (job.status === "succeeded") return "done";
    return "active";
  }
  if (stageState === "skipped") return "skipped";
  if (stageState === "done" && job.status === "succeeded") return "done";
  return "pending";
}

function stateGlyph(state: NodeState): string {
  switch (state) {
    case "done":
      return "✓";
    case "active":
      return "●";
    case "failed":
      return "✕";
    case "skipped":
      return "–";
    default:
      return "○";
  }
}

function formatShortStation(stationId: string): string {
  return stationId.replace(/^AIR_/, "").replace(/^FM_/, "");
}

function formatDateSummary(dates: string[]): string | null {
  if (!dates.length) return null;
  if (dates.length === 1) return dates[0];
  return `${dates.length} dates (${dates[0]}…${dates[dates.length - 1]})`;
}

function getStageMetric(job: SyncJob, stageId: string): SyncStageMetric | undefined {
  return job.stage_metrics?.[stageId];
}

function getSubstageMetric(stageMetric: SyncStageMetric | undefined, subId: string): SyncSubstageMetric | undefined {
  return stageMetric?.substages?.[subId];
}

function formatEta(seconds: number): string {
  const rounded = Math.max(1, Math.ceil(seconds));
  if (rounded < 60) return `${rounded}s`;
  const minutes = Math.ceil(rounded / 60);
  if (minutes < 60) return `${minutes}m`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

interface SyncPipelineDiagramProps {
  job: SyncJob;
  history?: SyncJob[];
  compact?: boolean;
  onOpenLogs?: () => void;
}

export const SyncPipelineDiagram: React.FC<SyncPipelineDiagramProps> = ({ job, history = [], compact = false, onOpenLogs }) => {
  const requestedStages = useMemo(() => {
    const raw = Array.isArray(job.params?.stages) ? (job.params.stages as string[]) : [];
    const selectedSet = new Set(raw.filter((s) => s in STAGE_DEFS));
    const ordered = CANONICAL_STAGE_ORDER.filter((s) => selectedSet.has(s));
    return ordered.length > 0 ? [...ordered] : ["pull", "pull_transcripts", "extract"];
  }, [job.params]);

  const [inspectedStageId, setInspectedStageId] = useState<string>(
    job.current_stage && requestedStages.includes(job.current_stage) ? job.current_stage : requestedStages[0],
  );
  const [inspectedSubId, setInspectedSubId] = useState<string | null>(job.current_substage || null);

  // Follow the live active stage & substage automatically as SSE updates arrive.
  useEffect(() => {
    if (job.current_stage && requestedStages.includes(job.current_stage)) {
      setInspectedStageId(job.current_stage);
    }
  }, [job.current_stage, requestedStages]);

  useEffect(() => {
    if (job.current_substage) {
      setInspectedSubId(job.current_substage);
    }
  }, [job.current_substage]);

  const activeStageDef = STAGE_DEFS[inspectedStageId] || STAGE_DEFS[requestedStages[0]];
  const activeStageState = resolveStageState(job, activeStageDef.id);
  const activeStageMetric = getStageMetric(job, activeStageDef.id);

  const focusedSubDef = useMemo(() => {
    if (inspectedSubId) {
      const match = activeStageDef.substages.find((s) => s.id === inspectedSubId);
      if (match) return match;
    }
    const activeInStage = activeStageDef.substages.find(
      (s) => resolveSubstageState(job, activeStageState, s.id) === "active",
    );
    return activeInStage || activeStageDef.substages[0];
  }, [activeStageDef, activeStageState, inspectedSubId, job]);

  const focusedSubMetric = focusedSubDef ? getSubstageMetric(activeStageMetric, focusedSubDef.id) : undefined;
  const isRunning = job.status === "running" || job.status === "queued";
  const eta = useMemo(() => estimateSyncEta(job, history), [history, job]);

  const stageStations = activeStageMetric?.stations || [];
  const activeStationsSet = new Set(activeStageMetric?.active_stations || []);
  const stageDatesLabel = formatDateSummary(activeStageMetric?.dates || []);

  const subDone = typeof focusedSubMetric?.done === "number" ? focusedSubMetric.done : null;
  const subTotal = typeof focusedSubMetric?.total === "number" && focusedSubMetric.total > 0 ? focusedSubMetric.total : null;
  const subProgressPct =
    subDone !== null && subTotal !== null ? Math.min(100, Math.max(0, Math.round((subDone / subTotal) * 100))) : null;
  const [etaNow, setEtaNow] = useState(() => Date.now());
  const progressSample = useRef<{ key: string; total: number; firstDone: number; firstAt: number; latestDone: number } | null>(null);
  const etaKey = `${job.id}:${job.current_substage || ""}`;

  useEffect(() => {
    if (!isRunning || subDone === null || subTotal === null || !job.current_substage) {
      progressSample.current = null;
      return;
    }
    const sample = progressSample.current;
    if (!sample || sample.key !== etaKey || sample.total !== subTotal || subDone < sample.latestDone) {
      progressSample.current = { key: etaKey, total: subTotal, firstDone: subDone, firstAt: Date.now(), latestDone: subDone };
      return;
    }
    sample.latestDone = subDone;
  }, [etaKey, isRunning, job.current_substage, subDone, subTotal]);

  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(() => setEtaNow(Date.now()), 5000);
    return () => window.clearInterval(timer);
  }, [isRunning]);

  const etaSample = progressSample.current;
  const stepEtaSeconds =
    etaSample && etaSample.key === etaKey && etaSample.latestDone > etaSample.firstDone && etaSample.total > etaSample.latestDone
      ? ((etaSample.total - etaSample.latestDone) * (etaNow - etaSample.firstAt)) /
        (1000 * (etaSample.latestDone - etaSample.firstDone))
      : null;

  const liveDetailText =
    focusedSubMetric?.detail ||
    (job.current_stage === activeStageDef.id && job.current_substage === focusedSubDef?.id ? job.substage_detail : null) ||
    (job.current_stage === activeStageDef.id ? job.substage_detail : null) ||
    activeStageMetric?.detail ||
    null;

  return (
    <div className={`admin-settings-section sync-diagram-card${compact ? " is-compact" : ""}`}>
      <div className="sync-section-head">
        <div>
          <div className="sync-job-title-row">
            <h3>Pipeline State · Job #{job.id}</h3>
            <span
              className={`sync-badge ${
                isRunning
                  ? "is-running"
                  : job.status === "succeeded"
                    ? "is-success"
                    : job.status === "failed"
                      ? "is-danger"
                      : "is-muted"
              }`}
            >
              {job.status}
            </span>
          </div>
          <p className="sync-section-sub">
            Live stage &amp; substage progress from job logs. Tap any node to inspect details.
          </p>
        </div>
        {onOpenLogs && (
          <button type="button" className="btn btn-sm" onClick={onOpenLogs}>
            View Log
          </button>
        )}
      </div>

      {/* 1. Top-Level Stage State Diagram with Dynamic Log Telemetry */}
      <div className="sync-flow-rail" role="list" aria-label="Pipeline stages state diagram">
        {requestedStages.map((stageId, idx) => {
          const def = STAGE_DEFS[stageId];
          const state = resolveStageState(job, stageId);
          const isInspected = stageId === activeStageDef.id;
          const metric = getStageMetric(job, stageId);
          const stageSummary = metric?.summary || (state === "skipped" ? "Skipped" : null);
          return (
            <React.Fragment key={stageId}>
              <button
                type="button"
                role="listitem"
                className={`sync-state-node is-${state}${isInspected ? " is-inspected" : ""}${stageSummary ? " has-meta" : ""}`}
                title={`${def.label}${stageSummary ? ` (${stageSummary})` : ""}: ${def.description}`}
                onClick={() => {
                  setInspectedStageId(stageId);
                  setInspectedSubId(null);
                }}
              >
                <span className="sync-state-node-top">
                  <span className="sync-state-glyph" aria-hidden="true">
                    {stateGlyph(state)}
                  </span>
                  <span className="sync-state-label">{def.label}</span>
                </span>
                {stageSummary && <span className="sync-state-meta">{stageSummary}</span>}
              </button>
              {idx < requestedStages.length - 1 && (
                <span className={`sync-state-arrow${state === "done" ? " is-done" : ""}`} aria-hidden="true">
                  →
                </span>
              )}
            </React.Fragment>
          );
        })}
      </div>

      {/* 2. Substage State Diagram & Dynamic Telemetry for Inspected / Active Stage */}
      <div className="sync-substage-box">
        <div className="sync-substage-head">
          <strong>{activeStageDef.label}</strong>
          <span className="sync-substage-meaning">{activeStageDef.description}</span>
        </div>

        {/* Dynamic Stage Telemetry Strip (GPU, Batch, Files, Stations, Dates, Notes) */}
        {(activeStageMetric?.gpu ||
          activeStageMetric?.batch_total ||
          typeof activeStageMetric?.files_total === "number" ||
          typeof activeStageMetric?.files_done === "number" ||
          stageStations.length > 0 ||
          stageDatesLabel ||
          activeStageMetric?.status_note) && (
          <div className="sync-stage-telemetry" aria-label={`${activeStageDef.label} live telemetry`}>
            {activeStageMetric?.gpu && <span className="sync-mini-chip is-current">GPU: {activeStageMetric.gpu}</span>}
            {activeStageMetric?.batch && activeStageMetric?.batch_total && (
              <span className="sync-mini-chip is-current">
                Batch {activeStageMetric.batch}/{activeStageMetric.batch_total}
              </span>
            )}
            {typeof activeStageMetric?.files_total === "number" && activeStageMetric.files_total > 0 ? (
              <span className="sync-mini-chip">
                Files: {activeStageMetric.files_done ?? 0}/{activeStageMetric.files_total}
              </span>
            ) : typeof activeStageMetric?.files_done === "number" ? (
              <span className="sync-mini-chip">Files: {activeStageMetric.files_done}</span>
            ) : null}
            {stageDatesLabel && <span className="sync-mini-chip">Dates: {stageDatesLabel}</span>}
            {stageStations.slice(0, 8).map((st) => (
              <span
                key={st}
                className={`sync-mini-chip${activeStationsSet.has(st) ? " is-current" : ""}`}
                title={activeStationsSet.has(st) ? `${st} (processing now)` : st}
              >
                {activeStationsSet.has(st) ? "● " : ""}
                {formatShortStation(st)}
              </span>
            ))}
            {stageStations.length > 8 && (
              <span className="sync-mini-chip">+{stageStations.length - 8} stns</span>
            )}
            {activeStageMetric?.status_note && (
              <span className="sync-mini-chip is-warn">{activeStageMetric.status_note}</span>
            )}
          </div>
        )}

        <div className="sync-flow-rail is-substage" role="list" aria-label={`${activeStageDef.label} substages`}>
          {activeStageDef.substages.map((sub, idx) => {
            const subState = resolveSubstageState(job, activeStageState, sub.id);
            const isFocused = focusedSubDef?.id === sub.id;
            const subMetric = getSubstageMetric(activeStageMetric, sub.id);
            const subSummary = subMetric?.summary || null;
            return (
              <React.Fragment key={sub.id}>
                <button
                  type="button"
                  role="listitem"
                  className={`sync-state-node is-sub is-${subState}${isFocused ? " is-inspected" : ""}${subSummary ? " has-meta" : ""}`}
                  title={`${sub.label}${subSummary ? ` (${subSummary})` : ""}: ${sub.description}`}
                  onClick={() => setInspectedSubId(sub.id)}
                >
                  <span className="sync-state-node-top">
                    <span className="sync-state-glyph" aria-hidden="true">
                      {stateGlyph(subState)}
                    </span>
                    <span className="sync-state-label">{sub.label}</span>
                  </span>
                  {subSummary && <span className="sync-state-meta">{subSummary}</span>}
                </button>
                {idx < activeStageDef.substages.length - 1 && (
                  <span className={`sync-state-arrow${subState === "done" ? " is-done" : ""}`} aria-hidden="true">
                    →
                  </span>
                )}
              </React.Fragment>
            );
          })}
        </div>

        {focusedSubDef && (
          <div className="sync-substage-callout">
            <div className="sync-substage-callout-text">
              <strong>{focusedSubDef.label}:</strong> {focusedSubDef.description}
            </div>
            {(subProgressPct !== null || focusedSubMetric?.meta_files || focusedSubMetric?.current_item || stepEtaSeconds !== null) && (
              <div className="sync-substage-metrics-row">
                {subProgressPct !== null && (
                  <div className="sync-substage-progress-inline">
                    <span>
                      {subDone}/{subTotal} ({subProgressPct}%)
                    </span>
                    <div className="sync-progress-track sync-substage-progress-track" aria-hidden="true">
                      <div className="sync-progress-fill" style={{ width: `${Math.max(4, subProgressPct)}%` }} />
                    </div>
                  </div>
                )}
                {focusedSubMetric?.meta_files ? (
                  <span className="sync-mini-chip">
                    Meta: {focusedSubMetric.meta_files} files ({focusedSubMetric.meta_size || "—"})
                  </span>
                ) : null}
                {stepEtaSeconds !== null && Number.isFinite(stepEtaSeconds) && (
                  <span className="sync-mini-chip" aria-live="polite">Current step ETA ~{formatEta(stepEtaSeconds)}</span>
                )}
                {focusedSubMetric?.current_item && (
                  <span className="sync-substage-current-item" title={focusedSubMetric.current_item}>
                    Current: <code>{focusedSubMetric.current_item}</code>
                  </span>
                )}
              </div>
            )}
            {liveDetailText && (
              <div className="sync-substage-live-detail" title={liveDetailText}>
                <code>{liveDetailText}</code>
              </div>
            )}
          </div>
        )}
      </div>
      {eta && (
        <div className="sync-stage-telemetry sync-eta-summary" aria-live="polite">
          <strong>{eta.kind === "daily" ? "Daily sync" : "Manual sync"} estimate</strong>
          <span className="sync-mini-chip is-current">Total ~{formatEta(eta.totalSeconds)}</span>
          <span className="sync-mini-chip">Remaining ~{formatEta(eta.remainingSeconds)}</span>
          <span className="sync-mini-chip">Based on {eta.sampleCount} matching run{eta.sampleCount === 1 ? "" : "s"}</span>
          {eta.workloadAdjusted && <span className="sync-mini-chip">Adjusted for observed file workload</span>}
          {Object.entries(eta.stageSeconds).map(([stage, seconds]) => (
            <span key={stage} className="sync-mini-chip">{stage}: ~{formatEta(seconds)}</span>
          ))}
        </div>
      )}
    </div>
  );
};
