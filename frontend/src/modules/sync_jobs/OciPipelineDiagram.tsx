import type { OciStatusResponse } from "../../core/types";
import { formatOciElapsed, getOciStageTelemetry, type OciStageId } from "./ociStageTelemetry";

interface OciPipelineDiagramProps {
  status: OciStatusResponse | null;
}

const STAGES = [
  { id: "upload", label: "Upload WAVs" },
  { id: "asr", label: "Stage 1 · ASR" },
  { id: "merge", label: "Merge lines" },
  { id: "english", label: "Stage 2 · English" },
  { id: "clean", label: "Stage 3 · Clean" },
  { id: "polish", label: "Stage 3.5 · Polish" },
  { id: "romanize", label: "Stage 4 · Romanize" },
  { id: "save", label: "Save & verify" },
  { id: "cleanup", label: "Delete WAVs" },
] as const;

type NodeState = "pending" | "active" | "done";

function activeStageIndex(stage?: string | null): number {
  const value = (stage || "").toLowerCase();
  if (/stage\s*4|roman/.test(value)) return 6;
  if (/stage\s*3\.5|polish/.test(value)) return 5;
  if (/stage\s*3|clean|cln/.test(value)) return 4;
  if (/stage\s*2|english|translat/.test(value)) return 3;
  if (/merge/.test(value)) return 2;
  if (/stage\s*1|asr|transcrib/.test(value)) return 1;
  return -1;
}

function glyph(state: NodeState): string {
  return state === "done" ? "✓" : state === "active" ? "●" : "○";
}

function fileProgress(done: number | null, total: number | null): string | null {
  if (done === null && total === null) return null;
  if (done !== null && total !== null) return `Files ${done}/${total}`;
  return `Files ${done ?? total}`;
}

/** Shows the OCI one-station batch as a live, evidence-based stage flow. */
export function OciPipelineDiagram({ status }: OciPipelineDiagramProps) {
  const live = status?.colab_live;
  const runs = status?.oci_runs ?? [];
  const latestRun = runs.find((run) => run.status === "running") ?? runs[0];
  const isLive = Boolean(status?.colab_session?.session_name || (live?.batch && live.batch_total));
  const isSucceeded = !isLive && ["succeeded", "success", "complete", "completed"].includes((latestRun?.status || "").toLowerCase());
  const currentIndex = activeStageIndex(live?.stage);
  const activeIndex = isLive ? (currentIndex < 0 ? 0 : currentIndex) : -1;
  const batchLabel = live?.batch && live.batch_total ? `Batch ${live.batch}/${live.batch_total}` : "Waiting for batch";
  const station = live?.active_station?.replace(/^AIR_|^FM_/, "");

  return (
    <section className="admin-settings-section sync-diagram-card oci-pipeline-diagram" aria-labelledby="oci-pipeline-heading">
      <div className="sync-section-head">
        <div>
          <h3 id="oci-pipeline-heading">OCI Batch State</h3>
          <p className="sync-section-sub">One station batch progresses through transcription, cleaned transcripts, verification, then WAV cleanup.</p>
        </div>
        <span className={`sync-badge ${isLive ? "is-running" : isSucceeded ? "is-success" : "is-muted"}`}>
          {isLive ? "● In progress" : isSucceeded ? "✓ Latest run complete" : latestRun ? `Latest run ${latestRun.status || "recorded"}` : "Idle"}
        </span>
      </div>

      <div className="sync-oci-pipeline-meta" aria-live="polite">
        {latestRun && <span className="sync-mini-chip">Run #{latestRun.id}</span>}
        <strong>{batchLabel}</strong>
        {station && <span>{station}</span>}
        {live?.stage && <span>{live.stage}</span>}
        {typeof live?.active_files === "number" && live.active_files > 0 && <span>{live.active_files} WAVs active</span>}
        {typeof live?.batches_done === "number" && typeof live.batches_total === "number" && (
          <span>{live.batches_done}/{live.batches_total} batches complete</span>
        )}
      </div>

      {typeof live?.progress_pct === "number" && live.batches_total ? (
        <div className="sync-oci-progress" role="progressbar" aria-label="Completed OCI batches" aria-valuemin={0} aria-valuemax={100} aria-valuenow={live.progress_pct}>
          <span style={{ width: `${Math.max(0, Math.min(100, live.progress_pct))}%` }} />
        </div>
      ) : isLive ? <div className="sync-oci-progress is-indeterminate" aria-label="OCI batch is processing"><span /></div> : null}

      <div className="sync-flow-rail" aria-label="OCI batch stages">
        {STAGES.map((stage, index) => {
          const state: NodeState = isSucceeded || (isLive && index < activeIndex)
            ? "done"
            : isLive && index === activeIndex
              ? "active"
              : "pending";
          const telemetry = getOciStageTelemetry(latestRun, stage.id as OciStageId);
          const files = telemetry ? fileProgress(telemetry.filesDone, telemetry.filesTotal) : null;
          return (
            <span className="sync-flow-item" key={stage.id}>
              <span className={`sync-state-node is-${state}`} aria-current={state === "active" ? "step" : undefined}>
                <span className="sync-state-node-top"><span className="sync-state-glyph" aria-hidden="true">{glyph(state)}</span>{stage.label}</span>
                {state === "active" && <span className="sync-state-meta">Working now</span>}
                {state === "done" && <span className="sync-state-meta">Complete</span>}
                {telemetry?.startedAt && <span className="sync-state-meta">Started {telemetry.startedAt} IST</span>}
                {telemetry?.elapsedSeconds !== null && telemetry?.elapsedSeconds !== undefined && (
                  <span className="sync-state-meta">Took {formatOciElapsed(telemetry.elapsedSeconds)}</span>
                )}
                {files && <span className="sync-state-meta">{files}</span>}
              </span>
              {index < STAGES.length - 1 && <span className={`sync-state-arrow${state === "done" ? " is-done" : ""}`} aria-hidden="true">→</span>}
            </span>
          );
        })}
      </div>
      {!isLive && !isSucceeded && <p className="sync-empty-state">No active OCI batch. Waiting WAVs stay queued until the next scheduled run.</p>}
    </section>
  );
}
