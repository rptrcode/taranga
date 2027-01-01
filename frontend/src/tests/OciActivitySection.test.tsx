import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { OciActivitySection } from "../modules/sync_jobs/OciActivitySection";

describe("OciActivitySection", () => {
  it("shows watcher, queue, session, and recent OCI activity", () => {
    render(
      <OciActivitySection
        status={{
          available: true,
          watcher_active: true,
          ssh_host: "colorcode-vm",
          pending_wavs: { total: 76, by_date: [{ date: "2027-02-02", count: 30 }, { date: "2027-02-03", count: 46 }] },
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
    expect(screen.getByRole("alert").textContent).toContain("WAV backlog warning: 76 files");
    expect(screen.getByText("WAV backlog by date")).toBeInTheDocument();
    expect(screen.getByText("2027-02-03 · 46 WAVs")).toBeInTheDocument();
    expect(screen.getByText("2027-02-02 · 30 WAVs")).toBeInTheDocument();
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
        status={{ available: true, pending_wavs: { total: 101, by_date: [] } }}
        refreshing={false}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByRole("alert").textContent).toContain("High WAV backlog: 101 files");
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
