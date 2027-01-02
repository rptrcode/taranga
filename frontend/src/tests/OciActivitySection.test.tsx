import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { OciActivitySection } from "../modules/sync_jobs/OciActivitySection";
import { OciPipelineDiagram } from "../modules/sync_jobs/OciPipelineDiagram";

describe("OciActivitySection", () => {
  it("shows watcher, queue, session, and recent OCI activity", () => {
    render(
      <OciActivitySection
        status={{
          available: true,
          watcher_active: true,
          ssh_host: "colorcode-vm",
          pending_wavs: { total: 76, by_station: [{ station: "AIR_Dharwad", count: 30 }, { station: "AIR_Mysuru", count: 46 }] },
          colab_session: { session_name: "taranga-live" },
          colab_activity: ["2027-02-03 15:35:00 IST [watch] watcher ready", "2027-02-03 15:36:00 IST [colab] Batch 1/2"],
          oci_runs: [{ id: 1001, started_at: "2027-02-03T10:00:00+00:00", status: "succeeded", logs: ["[2027-02-03 15:30:01 IST] stage: colab", "[2027-02-03 15:31:00 IST] colab stage status: ok"] }],
        }}
        refreshing={false}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByRole("heading", { name: "OCI Activity" })).toBeInTheDocument();
    expect(screen.getByText("Watcher Active")).toBeInTheDocument();
    expect(screen.getByText("Pending WAVs 76")).toBeInTheDocument();
    expect(screen.getByText("Dharwad · 30 WAVs")).toBeInTheDocument();
    expect(screen.getByText("Mysuru · 46 WAVs")).toBeInTheDocument();
    expect(screen.getByRole("alert").textContent).toContain("WAV backlog warning: 76 files");
    expect(screen.getByText("Pending WAVs by station")).toBeInTheDocument();
    expect(screen.queryByText(/2027-02-0[23] ·/)).not.toBeInTheDocument();
    expect(screen.getByText("Colab taranga-live")).toBeInTheDocument();
    expect(screen.getByText("Recent watcher and Colab activity (IST)").nextElementSibling?.textContent)
      .toBe("2027-02-03 15:35:00 IST [watch] watcher ready\n2027-02-03 15:36:00 IST [colab] Batch 1/2");
    expect(screen.getByText(/Run #1001 · succeeded/)).toBeInTheDocument();
    expect(document.querySelector(".sync-oci-run pre")?.textContent)
      .toBe("[2027-02-03 15:30:01 IST] stage: colab\n[2027-02-03 15:31:00 IST] colab stage status: ok");
  });

  it("shows a high alert when the OCI queue exceeds 100 WAVs", () => {
    render(
      <OciActivitySection
        status={{ available: true, pending_wavs: { total: 101, by_station: [] } }}
        refreshing={false}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByRole("alert").textContent).toContain("High WAV backlog: 101 files");
  });

  it("shows completed run duration and a concise failure reason in the summary title", () => {
    render(
      <OciActivitySection
        status={{
          available: true,
          oci_runs: [{
            id: 1011,
            started_at: "2027-01-01T18:50:00+05:30",
            finished_at: "2027-01-01T21:50:00+05:30",
            status: "failed",
            logs: ["[2027-01-02 03:24:49 IST] [colab] Stopped session 'taranga-IST-20270102-002025' endpoint=gpu-t4-s-usw4a1-1nvvga7h6nj6a (exceeded max runtime 3h00m)."],
          }],
        }}
        refreshing={false}
        onRefresh={vi.fn()}
      />,
    );

    const summary = screen.getByText(/Run #1011 · failed/);
    expect(summary.textContent).toContain("took 3h 0m");
    expect(summary).toHaveAttribute("title", "Failure reason: exceeded max runtime 3h00m");
  });

  it("shows an unavailable state and supports manual refresh", () => {
    const onRefresh = vi.fn();
    render(<OciActivitySection status={{ available: false, error: "OCI unreachable" }} refreshing={false} onRefresh={onRefresh} />);

    expect(screen.getByText("Watcher Unavailable")).toBeInTheDocument();
    expect(screen.getByText("OCI unreachable")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh OCI" }));
    expect(onRefresh).toHaveBeenCalledOnce();
  });
});

describe("OciPipelineDiagram", () => {
  it("shows an animated live state at the observed Colab stage", () => {
    render(
      <OciPipelineDiagram
        status={{
          available: true,
          colab_session: { session_name: "taranga-oci-1009" },
          oci_runs: [{ id: 1009, status: "running" }],
          colab_live: {
            active_station: "AIR_Dharwad",
            stage: "Stage 3 CLN",
            batch: 1,
            batch_total: 8,
            batches_done: 0,
            batches_total: 8,
            progress_pct: 0,
            active_files: 30,
          },
        }}
      />,
    );

    expect(screen.getByRole("heading", { name: "OCI Batch State" })).toBeInTheDocument();
    expect(screen.getByText("Run #1009")).toBeInTheDocument();
    expect(screen.getByText("Batch 1/8")).toBeInTheDocument();
    expect(screen.getByText("Dharwad")).toBeInTheDocument();
    expect(screen.getByText("Stage 3 · Clean").closest(".sync-state-node")).toHaveClass("is-active");
    expect(screen.getByRole("progressbar", { name: "Completed OCI batches" })).toHaveAttribute("aria-valuenow", "0");
    expect(screen.getByText("Stage 2 · English").closest(".sync-state-node")).toHaveClass("is-done");
  });

  it("marks every stage complete only for a successful latest run", () => {
    render(<OciPipelineDiagram status={{ available: true, oci_runs: [{ id: 1002, status: "succeeded" }] }} />);

    expect(screen.getByText("✓ Latest run complete")).toBeInTheDocument();
    expect(screen.getByText("Delete WAVs").closest(".sync-state-node")).toHaveClass("is-done");
  });

  it("shows stage start times, elapsed wall time, and file counts from run logs", () => {
    render(
      <OciPipelineDiagram
        status={{
          available: true,
          colab_session: { session_name: "taranga-oci-1014" },
          oci_runs: [{
            id: 1014,
            status: "running",
            logs: [
              "[2027-01-02 07:00:00 IST] [colab] Batch 1/1: uploading metadata + 2 WAV(s)",
              "[2027-01-02 07:00:10 IST] [colab] Batch 1/1: uploading WAV 1/2",
              "[2027-01-02 07:00:20 IST] [colab] Batch 1/1: uploading WAV 2/2",
              "[2027-01-02 07:02:00 IST] Stage 1 discovered 2 .wav file(s).",
              "[2027-01-02 07:06:00 IST] [S1/4 ASR] 2/2 | done=2/2",
              "[2027-01-02 07:06:00 IST] --- Stage 1.5: CPU Daily Pre-Merge ---",
              "[2027-01-02 07:06:01 IST] [stage2-en] AIR_Mysuru/020127_combined_kannada.txt",
              "[2027-01-02 07:10:00 IST] [done-en] AIR_Mysuru/020127_combined_kannada.txt | time=239s -> output.txt",
              "[2027-01-02 07:10:01 IST] [stage3-refine-dual] AIR_Mysuru/020127_combined_kannada.txt",
            ],
          }],
          colab_live: { stage: "Stage 3 CLN", active_files: 2 },
        }}
      />,
    );

    expect(screen.getByText("Upload WAVs").closest(".sync-state-node")?.textContent)
      .toContain("Started 07:00:00 IST");
    expect(screen.getByText("Upload WAVs").closest(".sync-state-node")?.textContent)
      .toContain("Files 2/2");
    expect(screen.getByText("Stage 1 · ASR").closest(".sync-state-node")?.textContent)
      .toContain("Took 4m 0s");
    expect(screen.getByText("Stage 2 · English").closest(".sync-state-node")?.textContent)
      .toContain("Files 1/1");
  });
});
