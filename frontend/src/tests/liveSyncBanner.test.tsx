import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useSettingsStore } from "../modules/settings/settingsStore";
import { useSyncJobsStore } from "../modules/sync_jobs/syncJobsStore";
import { LiveSyncBanner } from "../modules/sync_jobs/LiveSyncBanner";

describe("LiveSyncBanner", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("shows the active local job ID in the live sync banner", () => {
    useSettingsStore.setState({ lang: "en" });
    useSyncJobsStore.setState({
      jobs: [{ id: 318, title: "Manual sync", status: "running", current_stage: "pull", started_at: "2027-02-03T10:00:00+00:00" }],
      ociStatus: { available: false, watcher_active: false },
      loadAll: vi.fn().mockResolvedValue(undefined),
    });

    render(<LiveSyncBanner onOpenSync={vi.fn()} />);

    expect(screen.getByText("Live sync in progress · Job #318")).toBeInTheDocument();
    expect(screen.getByText(/Started .*IST/)).toBeInTheDocument();
  });

  it("shows OCI Colab progress when no local sync job is active", () => {
    useSettingsStore.setState({ lang: "en" });
    useSyncJobsStore.setState({
      jobs: [],
      ociStatus: {
        available: true,
        watcher_active: true,
        colab_session: { session_name: "taranga-20270101" },
        colab_activity: ["2027-01-01T12:24:57+0530 watcher: [colab] Batch 3/3: uploading metadata (14 files, 24 KB)"],
        oci_runs: [{ id: 1001, status: "running", started_at: "2027-02-03T10:00:00+00:00" }],
      },
      loadAll: vi.fn().mockResolvedValue(undefined),
    });

    render(<LiveSyncBanner onOpenSync={vi.fn()} />);

    expect(screen.getByText("Live OCI Colab progress · Run #1001")).toBeInTheDocument();
    expect(screen.getByText("OCI · Batch 3/3 · 12:24")).toBeInTheDocument();
    expect(screen.getByText(/Started .*IST/)).toBeInTheDocument();
    expect(screen.queryByText(/14 files, 24 KB/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open sync page" })).toBeInTheDocument();
  });

  it("seeds the OCI banner ETA from a past run and progressively reduces it", () => {
    useSettingsStore.setState({ lang: "en" });
    const now = Date.now();
    useSyncJobsStore.setState({
      jobs: [],
      ociStatus: {
        available: true,
        watcher_active: true,
        colab_session: { session_name: "taranga-current" },
        oci_runs: [
          {
            id: 1002,
            status: "running",
            started_at: new Date(now - 60_000).toISOString(),
            pending_wavs: 0,
            recombine_targets: 4,
          },
          {
            id: 1001,
            status: "succeeded",
            started_at: new Date(now - 180_000).toISOString(),
            finished_at: new Date(now - 60_000).toISOString(),
            pending_wavs: 0,
            recombine_targets: 4,
          },
        ],
      },
      loadAll: vi.fn().mockResolvedValue(undefined),
    });

    render(<LiveSyncBanner onOpenSync={vi.fn()} />);

    expect(screen.getByText(/Run ~2m total · ~1m left · 1 past run/)).toBeInTheDocument();
  });

  it("does not render OCI progress when the watcher is unavailable", () => {
    useSyncJobsStore.setState({
      jobs: [],
      ociStatus: { available: false, watcher_active: false },
      loadAll: vi.fn().mockResolvedValue(undefined),
    });

    const { container } = render(<LiveSyncBanner onOpenSync={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows current-batch and full Colab estimates when work samples are available", () => {
    useSettingsStore.setState({ lang: "en" });
    useSyncJobsStore.setState({
      jobs: [],
      ociStatus: {
        available: true,
        watcher_active: true,
        colab_session: { session_name: "taranga-20270101" },
        colab_live: {
          gpu: "T4",
          active_station: "AIR_Mangaluru",
          stage: "Stage 3 CLN",
          batch: 3,
          batch_total: 5,
          batches_done: 2,
          batches_total: 5,
          progress_pct: 40,
          completed_files: 1,
          active_files: 1,
          pending_files: 2,
          observed_files: 4,
          sample_files: 1,
          current_batch_tokens_done: 200,
          current_batch_tokens_total: 1000,
          current_batch_tokens_per_second: 4,
          current_batch_eta_seconds: 200,
          remaining_seconds: 2268,
        },
      },
      loadAll: vi.fn().mockResolvedValue(undefined),
    });

    render(<LiveSyncBanner onOpenSync={vi.fn()} />);

    expect(screen.getByText(/Current batch ~4m/)).toBeInTheDocument();
    expect(screen.getByText(/Colab total ~38m · based on 1 completed WAV/)).toBeInTheDocument();
  });

  it("shows and dismisses a recent sync completion summary", () => {
    useSettingsStore.setState({ lang: "en" });
    useSyncJobsStore.setState({
      jobs: [{
        id: 42,
        title: "Daily Sync",
        status: "succeeded",
        started_at: "2027-02-03T10:00:00+00:00",
        finished_at: new Date().toISOString(),
        summary_text: "Pull: 12 files\nCompleted 3 stages successfully.",
      }],
      ociStatus: { available: false, watcher_active: false },
      loadAll: vi.fn().mockResolvedValue(undefined),
    });

    render(<LiveSyncBanner onOpenSync={vi.fn()} />);

    expect(screen.getByText("✓ Daily Sync #42 completed successfully.")).toBeInTheDocument();
    expect(screen.getByText(/Started .*IST/)).toBeInTheDocument();
    expect(screen.queryByText(/Completed 3 stages successfully/)).not.toBeInTheDocument();
    expect(window.localStorage.getItem("taranga-sync-completion-notice")).toContain('"id":42');
    fireEvent.click(screen.getByRole("button", { name: "Dismiss sync completion summary" }));
    expect(screen.queryByText(/Daily Sync #42 completed successfully/)).not.toBeInTheDocument();
    expect(window.localStorage.getItem("taranga-sync-completion-dismissed-id")).toBe("42");
  });

  it("restores an undismissed completion summary after a page reload", () => {
    window.localStorage.setItem("taranga-sync-completion-notice", JSON.stringify({
      id: 43,
      title: "Manual Sync",
      summary_text: "Finished 4 files successfully.",
      finished_at: new Date(0).toISOString(),
    }));
    useSyncJobsStore.setState({
      jobs: [],
      ociStatus: { available: false, watcher_active: false },
      loadAll: vi.fn().mockResolvedValue(undefined),
    });

    render(<LiveSyncBanner onOpenSync={vi.fn()} />);

    expect(screen.getByText("✓ Manual Sync #43 completed successfully.")).toBeInTheDocument();
  });
});
