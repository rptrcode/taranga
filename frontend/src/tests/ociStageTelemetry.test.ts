import { describe, expect, it } from "vitest";
import { formatOciElapsed, getOciStageTelemetry } from "../modules/sync_jobs/ociStageTelemetry";

describe("OCI stage telemetry", () => {
  const run = {
    id: 1014,
    status: "succeeded",
    finished_at: "2027-01-02T10:23:00+05:30",
    logs: [
      "[2027-01-02 10:00:00 IST] [colab] Batch 1/1: uploading metadata (8 files) + 2 WAV(s)",
      "[2027-01-02 10:00:12 IST] [colab] Batch 1/1: uploading WAV 1/2 (AIR_Mysuru/020127_0600_16k.wav)",
      "[2027-01-02 10:00:20 IST] [colab] Batch 1/1: uploading WAV 2/2 (AIR_Mysuru/020127_0615_16k.wav)",
      "[2027-01-02 10:02:00 IST] Stage 1 discovered 2 .wav file(s).",
      "[2027-01-02 10:05:30 IST] [S1/4 ASR] 2/2 | done=2/2",
      "[2027-01-02 10:06:00 IST] --- Stage 1.5: CPU Daily Pre-Merge ---",
      "[2027-01-02 10:07:00 IST] Stage 1.5 complete: 1 daily combined file(s) (1 built)",
      "[2027-01-02 10:07:00 IST] [stage2-en] AIR_Mysuru/020127_combined_kannada.txt",
      "[2027-01-02 10:10:00 IST] [done-en] AIR_Mysuru/020127_combined_kannada.txt | time=180s -> output.txt",
      "[2027-01-02 10:10:01 IST] [stage3-refine-dual] AIR_Mysuru/020127_combined_kannada.txt",
      "[2027-01-02 10:15:00 IST] [stage3.5-polish] starting 1 daily transcript(s), 2 chunk(s)",
      "[2027-01-02 10:18:00 IST] [done-polish] AIR_Mysuru/020127_combined_kannada.txt | time=179s -> output.txt",
      "[2027-01-02 10:18:01 IST] [stage4-romanize-cpu] AIR_Mysuru/020127_combined_clean_kannada.txt",
      "[2027-01-02 10:20:00 IST] [done-rom] AIR_Mysuru/020127_combined_clean_kannada.txt | time=10s -> output.txt",
      "[2027-01-02 10:21:00 IST] [watch] saving and verifying Colab results",
      "[2027-01-02 10:22:00 IST] [watch] removing completed WAVs (2 eligible)",
      "[2027-01-02 10:22:30 IST] [watch] cleaned 2 WAV(s)",
      "[2027-01-02 10:22:40 IST] [watch] saved and verified 5 transcript output(s)",
    ],
  };

  it("derives stage wall time, start time, and WAV progress from timestamped logs", () => {
    expect(getOciStageTelemetry(run, "upload")).toEqual({
      startedAt: "10:00:00",
      elapsedSeconds: 120,
      filesDone: 2,
      filesTotal: 2,
    });
    expect(getOciStageTelemetry(run, "asr")).toEqual({
      startedAt: "10:02:00",
      elapsedSeconds: 240,
      filesDone: 2,
      filesTotal: 2,
    });
    expect(getOciStageTelemetry(run, "english")?.filesDone).toBe(1);
    expect(getOciStageTelemetry(run, "clean")?.filesTotal).toBe(1);
    expect(getOciStageTelemetry(run, "cleanup")?.filesDone).toBe(2);
  });

  it("keeps missing telemetry unavailable and formats durations compactly", () => {
    expect(getOciStageTelemetry({ id: 9, logs: [] }, "asr")).toBeNull();
    expect(formatOciElapsed(3665)).toBe("1h 1m");
    expect(formatOciElapsed(61)).toBe("1m 1s");
  });
});
