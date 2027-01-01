import type { OciStatusResponse } from "../../core/types";

interface OciActivitySectionProps {
  status: OciStatusResponse | null;
  refreshing: boolean;
  onRefresh: () => void;
}

/** Renders live OCI watcher and Colab activity alongside local sync history. */
export function OciActivitySection({ status, refreshing, onRefresh }: OciActivitySectionProps) {
  const activity = status?.colab_activity?.slice(-8) ?? [];
  const runs = status?.oci_runs ?? [];
  const pendingWavCount = status?.pending_wavs?.total ?? 0;
  const backlogLevel = pendingWavCount > 100 ? "high" : pendingWavCount > 50 ? "warning" : "normal";
  const backlogByDate = [...(status?.pending_wavs?.by_date ?? [])].sort((left, right) => right.date.localeCompare(left.date));
  const watcherLabel = status === null
    ? "Checking"
    : !status.available
      ? "Unavailable"
      : status.watcher_active
        ? "Active"
        : status.watcher_status || "Inactive";
  const watcherClass = status?.available && status.watcher_active ? "is-success" : "is-danger";

  return (
    <section className="admin-settings-section sync-jobs-list-card" aria-labelledby="sync-oci-activity-heading">
      <div className="sync-section-head">
        <div>
          <h3 id="sync-oci-activity-heading">OCI Activity</h3>
          <p className="sync-section-sub">Live watcher, Colab session, and pending bulletin WAV status.</p>
        </div>
        <button type="button" className="btn btn-sm" onClick={onRefresh} disabled={refreshing}>
          {refreshing ? "Refreshing…" : "Refresh OCI"}
        </button>
      </div>

      <div className="sync-job-title-row sync-oci-activity-summary">
        <span className={`sync-badge ${watcherClass}`}>Watcher {watcherLabel}</span>
        {status?.available && (
          <>
            <span className="sync-mini-chip">Host {status.ssh_host || "colorcode-vm"}</span>
            <span className="sync-mini-chip">Pending WAVs {status.pending_wavs?.total ?? "—"}</span>
            <span className="sync-mini-chip">Colab {status.colab_session?.session_name || "No active session"}</span>
          </>
        )}
      </div>

      {status?.available && backlogLevel !== "normal" && (
        <p className={`app-banner ${backlogLevel === "high" ? "is-error" : "is-warn"}`} role="alert">
          {backlogLevel === "high"
            ? `High WAV backlog: ${pendingWavCount} files are waiting in OCI.`
            : `WAV backlog warning: ${pendingWavCount} files are waiting in OCI.`}
        </p>
      )}

      {status?.available && backlogByDate.length > 0 && (
        <div className="sync-colab-live-activity">
          <h4>WAV backlog by date</h4>
          <div className="sync-job-title-row sync-oci-activity-summary">
            {backlogByDate.map(({ date, count }) => (
              <span className="sync-mini-chip" key={date}>{date} · {count} WAVs</span>
            ))}
          </div>
        </div>
      )}

      {!status?.available ? (
        <p className="sync-empty-state">
          {status?.error || "OCI status is unavailable. Refresh to check the watcher and Colab activity."}
        </p>
      ) : activity.length ? (
        <div className="sync-colab-live-activity">
          <h4>Recent watcher and Colab activity (IST)</h4>
          <pre className="sync-colab-progress-pre">{activity.join("\n")}</pre>
        </div>
      ) : (
        <p className="sync-empty-state">No recent OCI watcher or Colab activity.</p>
      )}

      {status?.available && runs.length > 0 && (
        <div className="sync-colab-live-activity">
          <h4>Recent OCI runs</h4>
          {runs.map((run) => (
            <details className="sync-oci-run" key={run.id}>
            <summary>
                Run #{run.id} · {run.status || "running"} · {run.started_at
                  ? `${new Date(run.started_at).toLocaleString(undefined, { timeZone: "Asia/Kolkata" })} IST`
                  : "time unavailable"}
              </summary>
              <pre className="sync-colab-progress-pre">{run.logs?.join("\n") || "No run log lines recorded."}</pre>
            </details>
          ))}
        </div>
      )}
    </section>
  );
}
