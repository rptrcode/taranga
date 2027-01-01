import { describe, expect, it } from "vitest";
import type { SyncJob } from "../core/types";
import { estimateOciRunEta, estimateSyncEta } from "../modules/sync_jobs/etaEstimator";

function job(overrides: Partial<SyncJob>): SyncJob {
  return {
    id: 1,
    status: "succeeded",
    triggered_by: "manual",
    params: { stages: ["pull", "prep"], date_mode: "last_days", last_days: 2, stations: ["AIR_Mysuru"] },
    started_at: "2027-01-01T00:00:00Z",
    finished_at: "2027-01-01T00:10:00Z",
    ...overrides,
  };
}

describe("sync ETA estimator", () => {
  it("separates daily and manual history and scales matching runs by file workload", () => {
    const past = job({ id: 2, stage_metrics: { prep: { files_total: 20, duration_seconds: 200 } } });
    const daily = job({
      id: 3,
      triggered_by: "schedule:1",
      stage_metrics: { prep: { files_total: 20 } },
    });
    const current = job({
      id: 4,
      status: "running",
      started_at: "2027-01-01T00:00:00Z",
      stage_metrics: { prep: { files_total: 40 } },
    });

    const estimate = estimateSyncEta(current, [past, daily, current], Date.parse("2027-01-01T00:05:00Z"));
    expect(estimate?.kind).toBe("manual");
    expect(estimate?.sampleCount).toBe(1);
    expect(estimate?.totalSeconds).toBe(1200);
    expect(estimate?.remainingSeconds).toBe(900);
    expect(estimate?.stageSeconds.prep).toBe(400);
    expect(estimate?.workloadAdjusted).toBe(true);
  });

  it("returns no estimate until a comparable successful run is available", () => {
    const current = job({ id: 8, status: "running" });
    expect(estimateSyncEta(current, [job({ id: 9, status: "failed" })])).toBeNull();
  });
});

describe("OCI run ETA estimator", () => {
  it("seeds a recombine ETA from past runs and reduces the remaining estimate as time passes", () => {
    const past = {
      id: 1001,
      status: "succeeded",
      started_at: "2027-01-01T00:00:00Z",
      finished_at: "2027-01-01T00:02:00Z",
      pending_wavs: 0,
      recombine_targets: 4,
    };
    const current = {
      id: 1002,
      status: "running",
      started_at: "2027-01-01T00:09:00Z",
      pending_wavs: 0,
      recombine_targets: 4,
    };

    const estimate = estimateOciRunEta(current, [past], Date.parse("2027-01-01T00:10:00Z"));
    expect(estimate?.sampleCount).toBe(1);
    expect(estimate?.totalSeconds).toBe(120);
    expect(estimate?.remainingSeconds).toBe(60);
  });

  it("does not borrow a WAV-run duration for a recombine-only run", () => {
    const current = {
      id: 3,
      status: "running",
      started_at: "2027-01-01T00:09:00Z",
      pending_wavs: 0,
      recombine_targets: 2,
    };
    const past = {
      id: 2,
      status: "succeeded",
      started_at: "2027-01-01T00:00:00Z",
      finished_at: "2027-01-01T00:10:00Z",
      pending_wavs: 8,
      recombine_targets: 0,
    };
    expect(estimateOciRunEta(current, [past])).toBeNull();
  });
});
