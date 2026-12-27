import React, { useEffect, useState } from "react";
import { useSyncJobsStore } from "./syncJobsStore";

export const SyncJobsPanel: React.FC = () => {
  const systemStatus = useSyncJobsStore((s) => s.systemStatus);
  const colabUsage = useSyncJobsStore((s) => s.colabUsage);
  const jobs = useSyncJobsStore((s) => s.jobs);
  const schedules = useSyncJobsStore((s) => s.schedules);
  const selectedJobId = useSyncJobsStore((s) => s.selectedJobId);
  const liveLogText = useSyncJobsStore((s) => s.liveLogText);
  const loading = useSyncJobsStore((s) => s.loading);
  const statusText = useSyncJobsStore((s) => s.statusText);
  const loadAll = useSyncJobsStore((s) => s.loadAll);
  const refreshColab = useSyncJobsStore((s) => s.refreshColab);
  const startSync = useSyncJobsStore((s) => s.startSync);
  const cancelJob = useSyncJobsStore((s) => s.cancelJob);
  const rerunJob = useSyncJobsStore((s) => s.rerunJob);
  const selectJobAndStream = useSyncJobsStore((s) => s.selectJobAndStream);
  const closeStream = useSyncJobsStore((s) => s.closeStream);
  const pruneLogs = useSyncJobsStore((s) => s.pruneLogs);

  const [stages, setStages] = useState("pull,prep,colab,extract");
  const [lastDays, setLastDays] = useState(1);

  useEffect(() => {
    void loadAll();
    return () => closeStream();
  }, [loadAll, closeStream]);

  return (
    <section id="sync-jobs-panel" className="canvas-panel">
      <div className="canvas-panel-header">
        <h2>⚡ Sync, Colab Quota &amp; Background Jobs</h2>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={() => void loadAll()}>
            Refresh
          </button>
          <button type="button" className="btn" onClick={() => void refreshColab()}>
            Refresh Colab
          </button>
          <button type="button" className="btn" onClick={() => void pruneLogs()}>
            Prune Logs
          </button>
        </div>
      </div>

      {loading && <p className="status-inline">Loading…</p>}
      {statusText && (
        <p className="status-inline" role="status">
          {statusText}
        </p>
      )}

      <div id="sync-jobs-body" className="sync-jobs-body">
        <div className="admin-settings-section">
          <h3>Run Pipeline Sync</h3>
          <form
            className="tag-rule-form"
            onSubmit={async (e) => {
              e.preventDefault();
              await startSync({
                stages: stages.split(",").map((s) => s.trim()).filter(Boolean),
                date_mode: "last_days",
                last_days: lastDays,
                apply: true,
              });
            }}
          >
            <input
              type="text"
              className="control"
              value={stages}
              onChange={(e) => setStages(e.target.value)}
              placeholder="pull,prep,colab,extract"
            />
            <input
              type="number"
              className="control"
              min={1}
              max={14}
              value={lastDays}
              onChange={(e) => setLastDays(Number(e.target.value))}
            />
            <button type="submit" className="btn btn-primary">
              ▶ Start Sync
            </button>
          </form>
        </div>

        {colabUsage && (
          <div className="admin-settings-section">
            <h3>Colab Quota</h3>
            <pre className="transcript-text-container">{JSON.stringify(colabUsage, null, 2)}</pre>
          </div>
        )}

        {systemStatus && (
          <div className="admin-settings-section">
            <h3>System Status</h3>
            <pre className="transcript-text-container">{JSON.stringify(systemStatus, null, 2)}</pre>
          </div>
        )}

        <div className="admin-settings-section">
          <h3>Recent Jobs ({jobs.length})</h3>
          {jobs.map((job) => (
            <div key={job.id} className="favorite-item">
              <div>
                <strong>
                  #{job.id} {job.title || "Sync Job"}
                </strong>{" "}
                — <span>{job.status}</span>
                {job.summary_text && <div className="status-inline">{job.summary_text}</div>}
              </div>
              <div className="dialog-actions">
                <button type="button" className="btn btn-sm" onClick={() => void selectJobAndStream(job.id)}>
                  Log
                </button>
                {(job.status === "running" || job.status === "queued") && (
                  <button type="button" className="btn btn-sm btn-danger" onClick={() => void cancelJob(job.id)}>
                    Cancel
                  </button>
                )}
                <button type="button" className="btn btn-sm" onClick={() => void rerunJob(job.id)}>
                  Rerun
                </button>
              </div>
            </div>
          ))}
        </div>

        {selectedJobId !== null && (
          <div className="admin-settings-section">
            <h3>Job #{selectedJobId} Log (Live SSE)</h3>
            <pre className="transcript-text-container">{liveLogText || "(empty log)"}</pre>
          </div>
        )}

        <div className="admin-settings-section">
          <h3>Scheduled Jobs ({schedules.length})</h3>
          {schedules.map((sc) => (
            <div key={sc.id} className="favorite-item">
              <span>
                <strong>{sc.name || `Schedule #${sc.id}`}</strong> — {sc.enabled ? "Enabled" : "Paused"} ·{" "}
                {sc.time_ist || sc.cron_or_time || ""}
              </span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
};
