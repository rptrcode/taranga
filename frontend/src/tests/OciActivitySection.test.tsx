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
          pending_wavs: { total: 6 },
          colab_session: { session_name: "taranga-live" },
          colab_activity: ["10:05 watcher ready", "10:06 Colab batch 1/2"],
        }}
        refreshing={false}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByRole("heading", { name: "OCI Activity" })).toBeInTheDocument();
    expect(screen.getByText("Watcher Active")).toBeInTheDocument();
    expect(screen.getByText("Pending WAVs 6")).toBeInTheDocument();
    expect(screen.getByText("Colab taranga-live")).toBeInTheDocument();
    expect(screen.getByText("Recent watcher and Colab activity").nextElementSibling?.textContent)
      .toBe("10:05 watcher ready\n10:06 Colab batch 1/2");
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
