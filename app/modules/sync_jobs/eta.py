"""Historical sync ETA calculation and per-job estimate accuracy records."""

from __future__ import annotations

from datetime import datetime
import json
import logging
from statistics import median
from typing import Any

from .models import SyncJobRecord

_LOG = logging.getLogger(__name__)


def estimate_sync_job(job: SyncJobRecord, history: list[SyncJobRecord], now: datetime) -> dict[str, Any] | None:
    """Mirror the UI's matching-history workload estimate for a host sync job."""
    if job.status not in {"running", "queued"}:
        return None
    params = job.params or {}
    stages = _stages(params)
    category = _category(job)
    candidates: list[tuple[SyncJobRecord, float]] = []
    for past in history:
        if past.id == job.id or past.status != "succeeded" or not past.started_at or not past.finished_at:
            continue
        pp = past.params or {}
        if (_category(past), _stages(pp), str(pp.get("date_mode") or ""), _count(pp, "stations"),
            _count(pp, "dates"), int(pp.get("last_days") or 0)) != (
            category, stages, str(params.get("date_mode") or ""), _count(params, "stations"),
            _count(params, "dates"), int(params.get("last_days") or 0)):
            continue
        duration = _duration(past.started_at, past.finished_at)
        if duration is None:
            continue
        scales = []
        for stage in stages:
            current_metric = (job.stage_metrics or {}).get(stage, {})
            past_metric = (past.stage_metrics or {}).get(stage, {})
            current_work = _stage_work(current_metric)
            past_work = _stage_work(past_metric)
            if current_work and past_work:
                scales.append(current_work / past_work)
        candidates.append((past, duration * (median(scales) if scales else 1.0)))
    candidates = candidates[:20]
    if not candidates:
        return None
    total = median([seconds for _, seconds in candidates])
    start = job.started_at or job.created_at
    try:
        elapsed = max(0.0, (now - datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds())
    except (ValueError, TypeError):
        elapsed = 0.0
    return {"total_seconds": round(total), "remaining_seconds": round(max(0.0, total - elapsed)),
            "sample_count": len(candidates)}


def record_job_eta(
    job: SyncJobRecord, history: list[SyncJobRecord], now: datetime,
    observations: dict[int, dict[str, Any]], completed: set[int],
) -> None:
    """Log minute-spaced ETA snapshots and final predicted-versus-actual results."""
    if job.status in {"running", "queued"}:
        estimate = estimate_sync_job(job, history, now)
        if estimate is None:
            return
        previous = observations.get(job.id)
        if previous:
            try:
                at = datetime.fromisoformat(str(previous["at"]).replace("Z", "+00:00"))
                if (now - at).total_seconds() < 60:
                    return
            except (KeyError, ValueError, TypeError):
                pass
        observation = {"job_id": job.id, "at": now.isoformat(), **estimate}
        observations[job.id] = observation
        _LOG.info("sync_eta_observation %s", json.dumps(observation, separators=(",", ":")))
        return
    if job.status not in {"succeeded", "failed", "cancelled"} or job.id in completed:
        return
    actual = _duration(job.started_at, job.finished_at)
    prediction = observations.get(job.id)
    if actual is None or prediction is None:
        return
    predicted = int(prediction["total_seconds"])
    error = round(predicted - actual)
    result = {"job_id": job.id, "at": now.isoformat(), "status": job.status,
              "predicted_total_seconds": predicted, "actual_total_seconds": round(actual),
              "error_seconds": error, "error_percent": round(error / actual * 100, 1) if actual else None}
    _LOG.info("sync_eta_result %s", json.dumps(result, separators=(",", ":")))
    completed.add(job.id)


def record_oci_eta(
    status: dict[str, Any], now: datetime,
    observations: dict[int, dict[str, Any]], completed: set[int],
) -> None:
    """Log OCI whole-run ETA snapshots and compare the latest projection with run duration."""
    runs = status.get("oci_runs")
    if not isinstance(runs, list):
        return
    current = next((run for run in runs if isinstance(run, dict) and run.get("status") == "running"), None)
    if current is not None:
        run_id = int(current.get("id", 0))
        started = current.get("started_at")
        if not run_id or not isinstance(started, str):
            return
        try:
            elapsed = max(0, int((now - datetime.fromisoformat(started.replace("Z", "+00:00"))).total_seconds()))
        except (ValueError, TypeError):
            return
        live = status.get("colab_live") if isinstance(status.get("colab_live"), dict) else {}
        live_remaining = live.get("remaining_seconds")
        sample_files = live.get("sample_files")
        if isinstance(live_remaining, (int, float)) and isinstance(sample_files, (int, float)) and sample_files > 0:
            estimate = {"total_seconds": elapsed + max(0, int(live_remaining)), "remaining_seconds": max(0, int(live_remaining)),
                        "sample_count": int(sample_files), "source": "live_colab_samples"}
        else:
            estimate = _estimate_oci_run(current, runs)
            if estimate is None:
                return
            estimate["remaining_seconds"] = max(0, estimate["total_seconds"] - elapsed)
            estimate["source"] = "matching_oci_runs"
        batch_eta = live.get("current_batch_eta_seconds")
        estimate["current_batch_eta_seconds"] = int(batch_eta) if isinstance(batch_eta, (int, float)) else None
        estimate["batch"] = live.get("batch")
        previous = observations.get(run_id)
        if previous:
            try:
                at = datetime.fromisoformat(str(previous["at"]).replace("Z", "+00:00"))
                if (now - at).total_seconds() < 60:
                    return
            except (KeyError, ValueError, TypeError):
                pass
        observation = {"run_id": run_id, "at": now.isoformat(), **estimate}
        observations[run_id] = observation
        _LOG.info("oci_eta_observation %s", json.dumps(observation, separators=(",", ":")))
        return
    for run in runs:
        if not isinstance(run, dict) or run.get("status") not in {"succeeded", "failed"}:
            continue
        run_id = int(run.get("id", 0))
        if not run_id or run_id in completed or run_id not in observations:
            continue
        actual = _duration(run.get("started_at"), run.get("finished_at"))
        if actual is None:
            continue
        predicted = int(observations[run_id]["total_seconds"])
        error = round(predicted - actual)
        result = {"run_id": run_id, "at": now.isoformat(), "status": run["status"],
                  "predicted_total_seconds": predicted, "actual_total_seconds": round(actual),
                  "error_seconds": error, "error_percent": round(error / actual * 100, 1) if actual else None}
        _LOG.info("oci_eta_result %s", json.dumps(result, separators=(",", ":")))
        completed.add(run_id)


def _estimate_oci_run(current: dict[str, Any], runs: list[Any]) -> dict[str, int] | None:
    pending = current.get("pending_wavs")
    recombine = current.get("recombine_targets")
    if not isinstance(pending, int) or not isinstance(recombine, int) or (pending == 0 and recombine == 0):
        return None
    candidates: list[float] = []
    for past in runs:
        if not isinstance(past, dict) or past.get("id") == current.get("id") or past.get("status") != "succeeded":
            continue
        p_wavs, p_recombine = past.get("pending_wavs"), past.get("recombine_targets")
        duration = _duration(past.get("started_at"), past.get("finished_at"))
        if not isinstance(p_wavs, int) or not isinstance(p_recombine, int) or duration is None:
            continue
        if (p_wavs > 0) != (pending > 0):
            continue
        ratios = []
        if pending > 0 and p_wavs > 0:
            ratios.append(pending / p_wavs)
        if recombine > 0 and p_recombine > 0:
            ratios.append(recombine / p_recombine)
        candidates.append(duration * (median(ratios) if ratios else 1.0))
    candidates = candidates[:20]
    if not candidates:
        return None
    return {"total_seconds": round(median(candidates)), "sample_count": len(candidates)}


def _duration(start: str | None, finish: str | None) -> float | None:
    if not start or not finish:
        return None
    try:
        seconds = (datetime.fromisoformat(finish.replace("Z", "+00:00")) -
                   datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds()
        return seconds if seconds > 0 else None
    except ValueError:
        return None


def _category(job: SyncJobRecord) -> str:
    return "daily" if (job.triggered_by or "").startswith("schedule:") else "manual"


def _stages(params: dict[str, Any]) -> list[str]:
    return sorted(map(str, params.get("stages", []))) if isinstance(params.get("stages"), list) else []


def _count(params: dict[str, Any], key: str) -> int:
    return len(params.get(key)) if isinstance(params.get(key), list) else 0


def _stage_work(metric: dict[str, Any]) -> float | None:
    for key in ("files_total", "files_done", "batch_total"):
        value = metric.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
    return None
