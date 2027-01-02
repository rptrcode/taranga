import type { OciRunRecord } from "../../core/types";

export type OciStageId = "upload" | "asr" | "merge" | "english" | "clean" | "polish" | "romanize" | "save" | "cleanup";

export interface OciStageTelemetry {
  startedAt: string | null;
  elapsedSeconds: number | null;
  filesDone: number | null;
  filesTotal: number | null;
}

const STAGE_MARKERS: Record<OciStageId, RegExp> = {
  upload: /uploading metadata|uploading WAV \d+\/\d+/i,
  asr: /Stage 1 discovered \d+ \.wav|--- Stage 1: WAV/i,
  merge: /--- Stage 1\.5:|Stage 1\.5 complete:/i,
  english: /\[stage2-en\]/i,
  clean: /\[stage3-refine-(?:dual|solo)\]|\[stage3-refine\]/i,
  polish: /\[stage3\.5-polish\]|\[done-polish\]/i,
  romanize: /\[stage4-romanize(?:-cpu)?\]|\[done-rom\]/i,
  save: /\[watch\] saving and verifying Colab results|Downloading results archive/i,
  cleanup: /\[watch\] removing completed WAVs|cleaned \d+ WAV/i,
};

const STAGE_ORDER = Object.keys(STAGE_MARKERS) as OciStageId[];
const OUTER_TIMESTAMP = /^\[(?<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} IST)\]/;

function lineTimestamp(line: string): { epoch: number; clock: string } | null {
  const match = OUTER_TIMESTAMP.exec(line);
  const raw = match?.groups?.timestamp;
  if (!raw) return null;
  const epoch = Date.parse(`${raw.slice(0, 10)}T${raw.slice(11, 19)}+05:30`);
  return Number.isFinite(epoch) ? { epoch, clock: raw.slice(11, 19) } : null;
}

function latestProgress(lines: string[], expression: RegExp): { done: number; total: number } | null {
  let value: { done: number; total: number } | null = null;
  for (const line of lines) {
    const match = expression.exec(line);
    if (match) value = { done: Number(match[1]), total: Number(match[2]) };
  }
  return value;
}

function dailyFileCounts(lines: string[], startPattern: RegExp, donePattern: RegExp): { done: number; total: number } | null {
  const started = new Set<string>();
  const completed = new Set<string>();
  for (const line of lines) {
    const start = startPattern.exec(line)?.[1]?.trim();
    const done = donePattern.exec(line)?.[1]?.trim();
    if (start) started.add(start.split("|")[0].trim());
    if (done) completed.add(done.split("|")[0].trim());
  }
  return started.size || completed.size ? { done: completed.size, total: Math.max(started.size, completed.size) } : null;
}

function stageFileCounts(stage: OciStageId, lines: string[]): { done: number; total: number } | null {
  if (stage === "upload") return latestProgress(lines, /uploading WAV (\d+)\/(\d+)/i);
  if (stage === "asr") return latestProgress(lines, /\[S1\/4 ASR\]\s*(\d+)\/(\d+)/i);
  if (stage === "merge") {
    const complete = lines.map((line) => /Stage 1\.5 complete: (\d+) daily combined file\(s\)/i.exec(line)).filter(Boolean).at(-1);
    return complete ? { done: Number(complete[1]), total: Number(complete[1]) } : null;
  }
  if (stage === "english") return dailyFileCounts(lines, /\[stage2-en\]\s*(.+)/i, /\[done-en\]\s*(.+?)(?:\s+\|\s+time=|$)/i);
  if (stage === "clean") return dailyFileCounts(lines, /\[stage3-refine-(?:dual|solo)\]\s*(.+)/i, /\[done-clean\]\s*(.+?)(?:\s+\|\s+time=|$)/i);
  if (stage === "polish") return dailyFileCounts(lines, /\[stage3\.5-polish\]\s*(.+)/i, /\[done-polish\]\s*(.+?)(?:\s+\|\s+time=|$)/i);
  if (stage === "romanize") return dailyFileCounts(lines, /\[stage4-romanize(?:-cpu)?\]\s*(.+)/i, /\[done-rom\]\s*(.+?)(?:\s+\|\s+time=|$)/i);
  if (stage === "save") {
    const saved = lines.map((line) => /saved and verified (\d+) transcript output\(s\)/i.exec(line)).filter(Boolean).at(-1);
    return saved ? { done: Number(saved[1]), total: Number(saved[1]) } : null;
  }
  const cleaned = lines.map((line) => /cleaned (\d+) WAV/i.exec(line)).filter(Boolean).at(-1);
  return cleaned ? { done: Number(cleaned[1]), total: Number(cleaned[1]) } : null;
}

/** Derive per-stage start time, elapsed wall time, and file progress from retained OCI run logs. */
export function getOciStageTelemetry(
  run: OciRunRecord | undefined,
  stage: OciStageId,
  nowMs = Date.now(),
): OciStageTelemetry | null {
  if (!run) return null;
  const lines = run.logs ?? [];
  const starts = STAGE_ORDER.map((id) => {
    const line = lines.find((item) => STAGE_MARKERS[id].test(item));
    return { id, time: line ? lineTimestamp(line) : null };
  }).filter((item) => item.time !== null);
  const current = starts.find((item) => item.id === stage);
  if (!current?.time) return null;
  const next = starts.find((item) => STAGE_ORDER.indexOf(item.id) > STAGE_ORDER.indexOf(stage));
  const finishedAt = run.finished_at ? Date.parse(run.finished_at) : Number.NaN;
  const endMs = next?.time?.epoch ?? (Number.isFinite(finishedAt) ? finishedAt : nowMs);
  const counts = stageFileCounts(stage, lines);
  return {
    startedAt: current.time.clock,
    elapsedSeconds: Math.max(0, Math.floor((endMs - current.time.epoch) / 1000)),
    filesDone: counts?.done ?? null,
    filesTotal: counts?.total ?? null,
  };
}

export function formatOciElapsed(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const remaining = whole % 60;
  if (hours) return `${hours}h ${minutes}m`;
  if (minutes) return `${minutes}m ${remaining}s`;
  return `${remaining}s`;
}
