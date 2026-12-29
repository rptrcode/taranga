import React, { useEffect, useMemo, useState } from "react";
import type { SyncJob } from "../../core/types";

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

interface SyncPipelineDiagramProps {
  job: SyncJob;
  compact?: boolean;
  onOpenLogs?: () => void;
}

export const SyncPipelineDiagram: React.FC<SyncPipelineDiagramProps> = ({ job, compact = false, onOpenLogs }) => {
  const requestedStages = useMemo(() => {
    const raw = Array.isArray(job.params?.stages) ? (job.params.stages as string[]) : [];
    const valid = raw.filter((s) => s in STAGE_DEFS);
    return valid.length > 0 ? valid : ["pull", "pull_transcripts", "extract"];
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

  const isRunning = job.status === "running" || job.status === "queued";

  return (
    <div className={`admin-settings-section sync-diagram-card${compact ? " is-compact" : ""}`}>
      <div className="sync-section-head">
        <div>
          <div className="sync-job-title-row">
            <h3>
              Pipeline State · Job #{job.id}
            </h3>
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
            Tap any stage or substage node to inspect what it does.
          </p>
        </div>
        {onOpenLogs && (
          <button type="button" className="btn btn-sm" onClick={onOpenLogs}>
            View Log
          </button>
        )}
      </div>

      {/* 1. Stage-Level State Diagram */}
      <div className="sync-flow-rail" role="list" aria-label="Pipeline stages state diagram">
        {requestedStages.map((stageId, idx) => {
          const def = STAGE_DEFS[stageId];
          const state = resolveStageState(job, stageId);
          const isInspected = stageId === activeStageDef.id;
          return (
            <React.Fragment key={stageId}>
              <button
                type="button"
                role="listitem"
                className={`sync-state-node is-${state}${isInspected ? " is-inspected" : ""}`}
                title={`${def.label}: ${def.description}`}
                onClick={() => {
                  setInspectedStageId(stageId);
                  setInspectedSubId(null);
                }}
              >
                <span className="sync-state-glyph" aria-hidden="true">
                  {stateGlyph(state)}
                </span>
                <span className="sync-state-label">{def.label}</span>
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

      {/* 2. Substage State Diagram for Inspected / Active Stage */}
      <div className="sync-substage-box">
        <div className="sync-substage-head">
          <strong>{activeStageDef.label}</strong>
          <span className="sync-substage-meaning">{activeStageDef.description}</span>
        </div>

        <div className="sync-flow-rail is-substage" role="list" aria-label={`${activeStageDef.label} substages`}>
          {activeStageDef.substages.map((sub, idx) => {
            const subState = resolveSubstageState(job, activeStageState, sub.id);
            const isFocused = focusedSubDef?.id === sub.id;
            return (
              <React.Fragment key={sub.id}>
                <button
                  type="button"
                  role="listitem"
                  className={`sync-state-node is-sub is-${subState}${isFocused ? " is-inspected" : ""}`}
                  title={`${sub.label}: ${sub.description}`}
                  onClick={() => setInspectedSubId(sub.id)}
                >
                  <span className="sync-state-glyph" aria-hidden="true">
                    {stateGlyph(subState)}
                  </span>
                  <span className="sync-state-label">{sub.label}</span>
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
            {job.substage_detail && job.current_stage === activeStageDef.id && (
              <div className="sync-substage-live-detail" title={job.substage_detail}>
                <code>{job.substage_detail}</code>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
