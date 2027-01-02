"""Pure pipeline service orchestrating pull, smart bulletin-overlap gate, prep, colab, and extract."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import logging
from pathlib import Path
import re
from typing import Any, Callable

from app.core.config import load_yaml_mapping
from app.core.exceptions import ValidationError

from .bulletin_audit import BulletinAuditReport, audit_bulletins
from .extract_stage import extract_schedules
from .glossary_stage import build_glossary, learn_recurring_slots
from .spelling import clean_transcripts_spelling, load_kannada_spelling_rules
from .interfaces import (
    AudioTranscoderProtocol,
    ColabStageRunnerProtocol,
    PipelineConfigProviderProtocol,
    RemoteTransferProtocol,
)
from .models import (
    ExtractResult,
    PrepResult,
    PullResult,
    PulledAudioFile,
    SUPPORTED_AUDIO_SUFFIXES,
    SyncRunResult,
    TranscriptPullResult,
    compute_bulletin_slice_bounds,
    day_dir_name,
    overlaps_bulletin_windows,
    parse_chunk_duration_minutes,
    parse_chunk_time_minutes,
    parse_date_dir,
    week_dir_name,
)

_LOG = logging.getLogger(__name__)
VALID_STAGES = ("pull", "pull_transcripts", "prep", "colab", "extract")


class PipelineService:
    """Pure orchestrator for local/OCI pipeline stages with injected I/O Protocols."""

    def __init__(
        self,
        *,
        config_provider: PipelineConfigProviderProtocol,
        transfer: RemoteTransferProtocol,
        transcoder: AudioTranscoderProtocol,
        colab_runner: ColabStageRunnerProtocol,
        archive_dir: Path,
        transcripts_dir: Path,
        web_dir: Path,
        station_config_path: Path,
        program_headings_path: Path,
        regular_programs_dir: Path | None = None,
        emit: Callable[[str], None] | None = None,
    ) -> None:
        self._config_provider = config_provider
        self._transfer = transfer
        self._transcoder = transcoder
        self._colab_runner = colab_runner
        self._archive_dir = Path(archive_dir)
        self._transcripts_dir = Path(transcripts_dir)
        self._web_dir = Path(web_dir)
        self._station_config_path = Path(station_config_path)
        self._program_headings_path = Path(program_headings_path)
        self._regular_programs_dir = (
            Path(regular_programs_dir)
            if regular_programs_dir is not None
            else self._station_config_path.resolve().parent / "regular_programs"
        )
        self._emit = emit or (lambda msg: _LOG.info("%s", msg))

    def run_pull(
        self,
        *,
        date_mode: str = "all",
        dates: list[str] | None = None,
        last_days: int = 2,
        stations: list[str] | None = None,
        apply: bool = False,
        keep_remote: bool = False,
        skip_existing: bool = False,
        include_today: bool = False,
        today_min_age_min: int | None = None,
        local_today: date | None = None,
    ) -> PullResult:
        """Pull archive recordings from OCI after the configured age floor, copying today's files safely."""
        cfg = self._config_provider.get_config()
        today = local_today or date.today()
        remote_today = self._transfer.get_remote_today(cfg)
        cutoff = min(remote_today, today)

        is_today_mode = date_mode == "today"
        eff_keep_remote = True if is_today_mode else bool(keep_remote)
        eff_skip_existing = True if is_today_mode else bool(skip_existing)
        eff_include_today = True if is_today_mode else bool(include_today)
        min_age_floor = max(1, cfg.today_min_age_min)
        if is_today_mode:
            eff_min_age = max(min_age_floor, int(today_min_age_min or min_age_floor))
        else:
            eff_min_age = max(0, int(today_min_age_min if today_min_age_min is not None else min_age_floor))

        self._emit("substage: pull.discover | Checking OCI dates and eligible audio")
        remote_dirs = self._transfer.list_remote_date_dirs(cfg)
        target_dates = _resolve_target_dates(
            remote_dirs=remote_dirs,
            date_mode=date_mode,
            dates=dates or [],
            last_days=last_days,
            cutoff=cutoff,
            include_today=eff_include_today,
        )

        result = PullResult(
            apply=apply,
            date_mode=date_mode,
            keep_remote=eff_keep_remote,
            skip_existing=eff_skip_existing,
            today_min_age_min=eff_min_age,
        )
        station_list = list(stations or [])

        for remote_name, rec_date in target_dates:
            is_today_dir = rec_date >= cutoff
            day_keep_remote = True if is_today_dir else eff_keep_remote
            day_skip_existing = True if is_today_dir else eff_skip_existing
            age_filter = eff_min_age if is_today_dir else None

            rel_files = self._transfer.list_eligible_remote_files(
                cfg,
                remote_day_dir=remote_name,
                min_age_minutes=age_filter,
                stations=station_list,
            )
            if not rel_files:
                result.skipped_reasons.append(f"{remote_name}: no eligible files")
                continue

            station_count = len({Path(r).parts[0] for r in rel_files if Path(r).parts})
            streams = max(1, min(cfg.parallel_streams, max(1, station_count)))
            self._emit(
                f"substage: pull.transfer | {remote_name} ({len(rel_files)} file(s), {station_count} station(s))"
            )
            self._emit(
                f"pull {remote_name}: {len(rel_files)} file(s) across {station_count} station(s) (streams={streams})"
            )

            local_day_dir = self._archive_dir / week_dir_name(rec_date) / day_dir_name(rec_date)
            protected_rel: list[str] = []
            removable_rel: list[str] = []
            if not day_keep_remote and not is_today_dir:
                # Never delete a remote bulletin chunk from OCI until its raw transcript is confirmed.
                for rel in rel_files:
                    parts = Path(rel).parts
                    st_id = parts[0] if len(parts) >= 2 else ""
                    windows = cfg.windows_for_station(st_id) if st_id else ()
                    cmin = parse_chunk_time_minutes(Path(rel).name)
                    cdur = parse_chunk_duration_minutes(Path(rel).name, default_min=cfg.chunk_duration_min)
                    if (
                        windows
                        and overlaps_bulletin_windows(cmin, windows, chunk_duration_min=cdur)
                        and not self._has_bulletin_transcript(
                            st_id,
                            rec_date,
                            cmin,
                            source_name=Path(rel).name,
                            window_count=len(windows),
                        )
                    ):
                        protected_rel.append(rel)
                    else:
                        removable_rel.append(rel)
            else:
                removable_rel = list(rel_files)

            transferred_paths: list[Path] = []
            if protected_rel:
                self._emit(
                    f"pull {remote_name}: preserving {len(protected_rel)} untranscribed bulletin file(s) on OCI"
                )
                transferred_paths.extend(
                    self._transfer.sync_day(
                        cfg,
                        remote_day_dir=remote_name,
                        local_day_dir=local_day_dir,
                        rel_files=protected_rel,
                        apply=apply,
                        keep_remote=True,
                        skip_existing=day_skip_existing,
                    )
                )
            if removable_rel:
                transferred_paths.extend(
                    self._transfer.sync_day(
                        cfg,
                        remote_day_dir=remote_name,
                        local_day_dir=local_day_dir,
                        rel_files=removable_rel,
                        apply=apply,
                        keep_remote=day_keep_remote,
                        skip_existing=day_skip_existing,
                    )
                )

            for local_path in transferred_paths:
                station_id = _infer_station_from_path(local_path, local_day_dir)
                chunk_min = parse_chunk_time_minutes(local_path.name)
                chunk_dur = parse_chunk_duration_minutes(local_path.name, default_min=cfg.chunk_duration_min)
                overlaps = overlaps_bulletin_windows(
                    chunk_min,
                    cfg.windows_for_station(station_id),
                    chunk_duration_min=chunk_dur,
                )
                result.pulled_files.append(
                    PulledAudioFile(
                        station_id=station_id,
                        recording_date=rec_date,
                        local_path=local_path,
                        chunk_start_min=chunk_min,
                        overlaps_bulletin=overlaps,
                    )
                )

            if apply and not day_keep_remote and not is_today_dir and not protected_rel:
                self._emit(f"substage: pull.prune | Cleaning empty remote folder {remote_name}")
                if self._transfer.prune_empty_remote_day(cfg, remote_day_dir=remote_name):
                    result.deleted_remote_dirs.append(remote_name)

        return result

    def run_prep(
        self,
        *,
        pulled_files: list[PulledAudioFile] | None = None,
        date_mode: str = "all",
        dates: list[str] | None = None,
        last_days: int = 2,
        stations: list[str] | None = None,
        force: bool = False,
        local_today: date | None = None,
        apply: bool = False,
        only_missing_transcripts: bool = False,
    ) -> PrepResult:
        """Convert bulletin-overlapping audio files into 16kHz mono WAVs in `pending_wavs_dir`."""
        cfg = self._config_provider.get_config()
        self._emit("substage: prep.scan | Finding bulletin-overlapping audio")
        pulled_overlaps = [f for f in (pulled_files or []) if f.overlaps_bulletin]
        if pulled_overlaps:
            candidates = pulled_overlaps
        else:
            candidates = self._discover_local_bulletin_files(
                cfg,
                date_mode=date_mode,
                dates=dates or [],
                last_days=last_days,
                stations=stations or [],
                force=force,
                only_missing_transcripts=only_missing_transcripts,
                local_today=local_today,
            )
        res = PrepResult(apply=apply)
        total_candidates = len(candidates)
        if total_candidates > 0:
            self._emit(f"substage: prep.transcode | Converting {total_candidates} file(s) to 16kHz WAV")
        for idx, item in enumerate(candidates, start=1):
            wav_name = f"{item.recording_date.strftime('%d%m%y')}_{item.local_path.stem}_16k.wav"
            dst = cfg.pending_wavs_dir / item.station_id / wav_name
            if dst.is_file() and not force:
                res.skipped_existing += 1
                continue
            if not apply:
                res.created_wavs.append(dst)
                continue
            start_sec: int | None = None
            duration_sec: int | None = None
            if cfg.trim_to_bulletin_window:
                chunk_dur = parse_chunk_duration_minutes(item.local_path.name, default_min=cfg.chunk_duration_min)
                bounds = compute_bulletin_slice_bounds(
                    item.chunk_start_min,
                    cfg.windows_for_station(item.station_id),
                    chunk_duration_min=chunk_dur,
                    pre_margin_min=cfg.trim_pre_margin_min,
                    post_margin_min=cfg.trim_post_margin_min,
                )
                if bounds is not None:
                    start_sec, duration_sec = bounds
            if self._transcoder.convert_to_wav(
                item.local_path,
                dst,
                sample_rate=cfg.wav_sample_rate,
                channels=cfg.wav_channels,
                start_sec=start_sec,
                duration_sec=duration_sec,
            ):
                res.created_wavs.append(dst)
                slice_note = f" (slice={start_sec}s+{duration_sec}s)" if duration_sec else ""
                self._emit(f"prep [{idx}/{total_candidates}] {item.station_id}/{wav_name}{slice_note}")
        return res

    def prepare_pending_wavs(self, *, apply: bool = False) -> PrepResult:
        """Prepare WAVs only when this process owns the OCI pending queue."""
        if not self._is_oci_queue_owner():
            self._emit("skipping prep: WAV preparation is owned by the OCI watcher")
            return PrepResult(apply=apply)
        return self.run_prep(apply=apply)

    def run_pull_transcripts(
        self,
        *,
        stations: list[str] | None = None,
        apply: bool = False,
    ) -> TranscriptPullResult:
        """Pull finished `.txt` transcripts from OCI `remote_transcripts_dir` into local `transcripts_dir`."""
        cfg = self._config_provider.get_config()
        self._emit("substage: pull_transcripts.rsync | Syncing .txt transcripts from OCI")
        pulled = self._transfer.sync_transcripts(
            cfg,
            local_transcripts_dir=self._transcripts_dir,
            stations=list(stations or []),
            apply=apply,
        )
        return TranscriptPullResult(apply=apply, pulled_files=pulled)

    def match_bulletin_audio_file(self, path: Path) -> PulledAudioFile | None:
        """Return a `PulledAudioFile` if `path` is an audio chunk overlapping a configured bulletin window."""
        if path.suffix.lower() not in SUPPORTED_AUDIO_SUFFIXES:
            return None
        try:
            rel_parts = path.resolve().relative_to(self._archive_dir.resolve()).parts
        except ValueError:
            rel_parts = path.parts
        rec_date: date | None = None
        station_id = ""
        for idx, part in enumerate(rel_parts[:-1]):
            parsed = parse_date_dir(part)
            if parsed is not None:
                rec_date = parsed
                if idx + 1 < len(rel_parts) - 1:
                    station_id = rel_parts[idx + 1]
                break
        if rec_date is None or not station_id:
            return None
        cfg = self._config_provider.get_config()
        windows = cfg.windows_for_station(station_id)
        if not windows:
            return None
        chunk_min = parse_chunk_time_minutes(path.name)
        chunk_dur = parse_chunk_duration_minutes(path.name, default_min=cfg.chunk_duration_min)
        if not overlaps_bulletin_windows(chunk_min, windows, chunk_duration_min=chunk_dur):
            return None
        return PulledAudioFile(
            station_id=station_id,
            recording_date=rec_date,
            local_path=path,
            chunk_start_min=chunk_min,
            overlaps_bulletin=True,
        )

    def run_extract(
        self,
        *,
        stations: list[str] | None = None,
        apply: bool = False,
        date_mode: str = "all",
        dates: list[str] | None = None,
        last_days: int = 2,
        local_today: date | None = None,
    ) -> ExtractResult:
        """Rebuild `web/data/*.json` from transcripts + archive files + YAML configs."""
        cfg = self._config_provider.get_config()
        if apply:
            spelling_yaml = self._station_config_path.parent / "kannada_spelling.yaml"
            if spelling_yaml.is_file():
                rules = load_kannada_spelling_rules(
                    spelling_yaml,
                    program_headings_path=self._program_headings_path,
                    regular_programs_dir=self._regular_programs_dir,
                )
                sp_res = clean_transcripts_spelling(
                    transcripts_dir=self._transcripts_dir,
                    rules=rules,
                    stations=stations or None,
                    apply=True,
                )
                if sp_res["replacements"] > 0:
                    self._emit(
                        f"spelling-clean: updated {sp_res['files_changed']} file(s), "
                        f"{sp_res['replacements']} replacement(s)"
                    )
        self._emit("substage: extract.parse | Rebuilding station schedule JSONs")

        def _do_extract() -> ExtractResult:
            return extract_schedules(
                transcripts_dir=self._transcripts_dir,
                archive_dir=self._archive_dir,
                output_web_dir=self._web_dir,
                station_config_path=self._station_config_path,
                program_headings_path=self._program_headings_path,
                readonly_legacy_prefix=cfg.readonly_legacy_prefix,
                regular_programs_dir=self._regular_programs_dir,
                bulletin_windows_by_station=cfg.bulletin_windows,
                bulletin_tolerance_minutes=cfg.bulletin_tolerance_minutes,
                chunk_duration_min=cfg.chunk_duration_min,
                stations_filter=stations or None,
                apply=apply,
            )

        result = _do_extract()

        # Post-extract maintenance hook (#44 cleanup + Option A 1-hour combine + #47 ID3/MP4 tagging).
        if apply:
            audio_cfg_path = self._station_config_path.parent / "audio_metadata.yaml"
            if audio_cfg_path.is_file():
                try:
                    from app.modules.schedules.audio_maintenance import (
                        load_audio_maintenance_config,
                        run_archive_maintenance,
                    )

                    maint_cfg = load_audio_maintenance_config(
                        audio_cfg_path,
                        base_dir=self._station_config_path.parent.parent,
                    )
                    if maint_cfg.auto_run_after_extract:
                        if date_mode == "today":
                            self._emit("maintenance: skipped for date_mode=today (today's recordings are in-progress)")
                        else:
                            target_iso_dates = _resolve_maintenance_iso_dates(
                                date_mode=date_mode,
                                dates=dates or [],
                                last_days=last_days,
                                today=local_today or date.today(),
                            )
                            stations_raw = load_yaml_mapping(self._station_config_path).get("stations") or {}
                            labels = {
                                str(st_id): str(
                                    (meta.get("name_kn") if maint_cfg.default_language == "kn" else meta.get("display_name"))
                                    or meta.get("display_name")
                                    or st_id
                                )
                                for st_id, meta in stations_raw.items()
                                if isinstance(meta, dict)
                            }

                            def _load_sched(st_id: str) -> dict[str, Any] | None:
                                p = self._web_dir / "data" / f"{st_id}.json"
                                if not p.is_file():
                                    return None
                                try:
                                    return json.loads(p.read_text(encoding="utf-8"))
                                except (OSError, ValueError):
                                    return None

                            run_archive_maintenance(
                                self._archive_dir,
                                cfg=maint_cfg,
                                schedules_loader=_load_sched,
                                station_labels=labels,
                                reextract_callback=lambda: _do_extract(),
                                station_ids=set(stations) if stations else None,
                                dates=target_iso_dates,
                                dry_run=False,
                                state_path=maint_cfg.state_path,
                                emit=self._emit,
                            )
                except Exception as exc:
                    _LOG.warning("Post-extract archive maintenance hook failed: %s", exc)

        return result

    def run_sync(
        self,
        *,
        stages: list[str] | None = None,
        date_mode: str = "all",
        dates: list[str] | None = None,
        last_days: int = 2,
        stations: list[str] | None = None,
        gpu: str | None = None,
        allow_t4_fallback: bool | None = None,
        batch_days: int | None = None,
        keep_wav: bool | None = None,
        force: bool = False,
        apply: bool = False,
        keep_remote: bool = False,
        skip_existing: bool = False,
        include_today: bool = False,
        today_min_age_min: int | None = None,
        colab_only_on_bulletin_overlap: bool = False,
        colab_include_past_wavs: bool = False,
        local_today: date | None = None,
        recombine_day_keys: list[tuple[str, str]] | None = None,
    ) -> SyncRunResult:
        """Run selected pipeline stages with smart bulletin-overlap gating for `prep` and `colab`."""
        requested = [s for s in (stages or list(VALID_STAGES)) if s in VALID_STAGES]
        if not requested:
            raise ValidationError(f"No valid stages selected ({', '.join(VALID_STAGES)})")

        run_result = SyncRunResult(stages_requested=requested, stages_executed=[])
        pulled_files: list[PulledAudioFile] | None = None

        if "pull" in requested:
            self._emit("stage: pull")
            pull_res = self.run_pull(
                date_mode=date_mode,
                dates=dates,
                last_days=last_days,
                stations=stations,
                apply=apply,
                keep_remote=keep_remote,
                skip_existing=skip_existing,
                include_today=include_today,
                today_min_age_min=today_min_age_min,
                local_today=local_today,
            )
            run_result.pull = pull_res
            run_result.stages_executed.append("pull")
            pulled_files = pull_res.pulled_files
            self._emit(
                f"pull complete: {len(pull_res.pulled_files)} files "
                f"({len(pull_res.bulletin_overlapping_files)} overlapping bulletin windows)"
            )

        if "pull_transcripts" in requested:
            self._emit("stage: pull_transcripts")
            tp_res = self.run_pull_transcripts(stations=stations, apply=apply)
            run_result.pull_transcripts = tp_res
            run_result.stages_executed.append("pull_transcripts")
            self._emit(f"pull_transcripts complete: {len(tp_res.pulled_files)} transcript file(s)")

        skip_prep_for_no_overlap = (
            colab_only_on_bulletin_overlap
            and pulled_files is not None
            and not any(f.overlaps_bulletin for f in pulled_files)
        )

        if "prep" in requested:
            if not self._is_oci_queue_owner():
                reason = "WAV preparation is owned by the OCI watcher"
                run_result.stages_skipped["prep"] = reason
                self._emit(f"skipping prep: {reason}")
            elif skip_prep_for_no_overlap:
                reason = "no newly pulled files overlap configured bulletin windows"
                run_result.stages_skipped["prep"] = reason
                self._emit(f"skipping prep: {reason}")
            else:
                self._emit("stage: prep")
                prep_res = self.run_prep(
                    pulled_files=pulled_files,
                    date_mode=date_mode,
                    dates=dates,
                    last_days=last_days,
                    stations=stations,
                    force=force,
                    local_today=local_today,
                    apply=apply,
                )
                run_result.prep = prep_res
                run_result.stages_executed.append("prep")
                self._emit(f"prep complete: {len(prep_res.created_wavs)} WAV(s) prepared")

        handoff_to_oci = False
        handed_off_wavs: list[Path] = []
        if "prep" in requested or "colab" in requested:
            handoff_to_oci, handed_off_wavs = self.handoff_pending_wavs_to_oci(apply=apply)

        if "colab" in requested:
            if handoff_to_oci:
                run_result.colab = {
                    "status": "queued_on_oci" if apply else "dry_run",
                    "transferred_wavs": len(handed_off_wavs),
                    "queue": self._config_provider.get_config().remote_pending_wavs_dir,
                }
                handoff_verb = "handed off" if apply else "would be handed off"
                self._emit(f"colab delegated to OCI watcher: {len(handed_off_wavs)} WAV(s) {handoff_verb}")
            else:
                # OCI owns this queue. Its watcher invokes this stage after startup or a queue-arrival event.
                self._emit("stage: colab")
                cfg = self._config_provider.get_config()
                colab_date_mode = "all" if colab_include_past_wavs else date_mode
                colab_dates = [] if colab_include_past_wavs else dates
                colab_kwargs: dict[str, Any] = {
                    "pending_wavs_dir": cfg.pending_wavs_dir,
                    "transcripts_dir": self._transcripts_dir,
                    "gpu": gpu,
                    "apply": apply,
                    "allow_t4_fallback": allow_t4_fallback,
                    "batch_days": batch_days,
                    "keep_wav": keep_wav,
                    "stations": stations,
                    "date_mode": colab_date_mode,
                    "dates": colab_dates,
                    "last_days": last_days,
                    "local_today": local_today,
                }
                if recombine_day_keys:
                    colab_kwargs["recombine_day_keys"] = list(recombine_day_keys)
                run_result.colab = self._colab_runner.run_colab(**colab_kwargs)
            run_result.stages_executed.append("colab")
            self._emit(f"colab stage status: {run_result.colab.get('status')}")

        if "extract" in requested:
            self._emit("stage: extract")
            ext_res = self.run_extract(
                stations=stations,
                apply=apply,
                date_mode=date_mode,
                dates=dates,
                last_days=last_days,
                local_today=local_today,
            )
            run_result.extract = ext_res
            run_result.stages_executed.append("extract")
            self._emit(
                f"extract complete: {len(ext_res.stations_written)} stations, "
                f"{ext_res.total_days} days, {ext_res.total_slots} slots"
            )

        if "pull_transcripts" in requested or "extract" in requested:
            today = local_today or date.today()
            audit_report = self.audit_recent_bulletins(
                target_dates=[today - timedelta(days=1), today],
                stations=stations,
            )
            for line in audit_report.format_summary_lines():
                self._emit(line)

        return run_result

    def handoff_pending_wavs_to_oci(self, *, apply: bool) -> tuple[bool, list[Path]]:
        """Transfer host-staged WAVs to the OCI watcher queue, preserving source files on failure."""
        cfg = self._config_provider.get_config()
        local_queue = cfg.pending_wavs_dir.resolve()
        remote_queue = Path(cfg.remote_pending_wavs_dir).expanduser().resolve()
        if self._is_oci_queue_owner():
            return False, []
        if not local_queue.is_dir():
            return True, []

        pending = sorted(
            path for path in local_queue.rglob("*.wav") if path.is_file() and not path.is_symlink()
        )
        if not pending:
            return True, []

        already_transcribed: list[Path] = []
        transfer_candidates: list[Path] = []
        for wav_path in pending:
            match = re.fullmatch(r"(?P<date>\d{6})_(?P<source>.+)_16k\.wav", wav_path.name)
            station_id = wav_path.parent.name
            if match is None:
                transfer_candidates.append(wav_path)
                continue
            try:
                recording_date = datetime.strptime(match.group("date"), "%d%m%y").date()
            except ValueError:
                transfer_candidates.append(wav_path)
                continue
            source_name = f"{match.group('source')}.m4a"
            chunk_start_min = parse_chunk_time_minutes(source_name)
            if self._has_bulletin_transcript(
                station_id,
                recording_date,
                chunk_start_min,
                source_name=source_name,
                window_count=len(cfg.windows_for_station(station_id)),
            ):
                already_transcribed.append(wav_path)
            else:
                transfer_candidates.append(wav_path)

        if already_transcribed:
            self._emit(
                f"prep handoff: {len(already_transcribed)} WAV(s) already have matching transcripts and will be discarded"
            )

        self._emit(
            f"substage: prep.handoff | Transferring {len(transfer_candidates)} pending WAV(s) to OCI watcher queue"
        )
        transferred: list[Path] = []
        if transfer_candidates:
            batch_size = max(1, cfg.pending_wav_transfer_batch_size)
            batches = [
                transfer_candidates[start : start + batch_size]
                for start in range(0, len(transfer_candidates), batch_size)
            ]
            for index, batch in enumerate(batches, start=1):
                self._emit(
                    f"prep handoff batch {index}/{len(batches)}: transferring {len(batch)} WAV(s)"
                )
                transferred.extend(
                    self._transfer.sync_pending_wavs(
                        cfg,
                        local_pending_wavs_dir=local_queue,
                        wav_paths=batch,
                        apply=apply,
                    )
                )
        if apply:
            for wav_path in already_transcribed:
                wav_path.unlink(missing_ok=True)
            self._emit(f"prep handoff complete: {len(transferred)} WAV(s) queued on OCI")
        else:
            self._emit(f"prep handoff dry-run: {len(transferred)} WAV(s) would be queued on OCI")
        return True, transferred

    def _is_oci_queue_owner(self) -> bool:
        """Return whether this runtime's pending directory is the configured OCI-owned queue."""
        cfg = self._config_provider.get_config()
        return cfg.pending_wavs_dir.resolve() == Path(cfg.remote_pending_wavs_dir).expanduser().resolve()

    def colab_batch_limit(self) -> int:
        """Return the live configured maximum WAV count for one Colab batch."""
        return self._colab_runner.batch_limit()

    def cleanup_idle_colab_sessions(self, *, force_all_idle: bool = False) -> list[str]:
        """Stop any orphaned IDLE Taranga Colab sessions via the configured Colab runner."""
        fn = getattr(self._colab_runner, "cleanup_idle_sessions", None)
        if not callable(fn):
            return []
        return list(fn(force_all_idle=force_all_idle) or [])

    def stop_active_colab_sessions(self, *, reason: str = "shutdown") -> list[str]:
        """Kill any running `colab` child process and stop active Taranga Colab sessions."""
        fn = getattr(self._colab_runner, "stop_active_sessions", None)
        if not callable(fn):
            return []
        return list(fn(reason=reason) or [])

    def audit_recent_bulletins(
        self,
        *,
        target_dates: list[date] | None = None,
        stations: list[str] | None = None,
        now_local: datetime | None = None,
        grace_minutes: int | None = None,
    ) -> BulletinAuditReport:
        """Audit `D-1 (includes_next_day)` + `D` raw and combined bulletin completeness."""
        cfg = self._config_provider.get_config()
        now = now_local or datetime.now()
        dates_to_check = target_dates or [now.date() - timedelta(days=1), now.date()]
        return audit_bulletins(
            cfg,
            transcripts_dir=self._transcripts_dir,
            archive_dir=self._archive_dir,
            target_dates=dates_to_check,
            stations=stations,
            now_local=now,
            grace_minutes=grace_minutes,
        )

    def run_build_glossary(self) -> dict[str, Any]:
        return build_glossary(
            program_headings_path=self._program_headings_path,
            station_config_path=self._station_config_path,
        )

    def run_learn_slots(self, *, min_days: int = 3) -> dict[str, list[dict[str, Any]]]:
        return learn_recurring_slots(web_dir=self._web_dir, min_days=min_days)

    def _has_combined_transcript(self, station_id: str, rec_date: date) -> bool:
        ddmm = rec_date.strftime("%d%m%y")
        st_dir = self._transcripts_dir / station_id
        return (st_dir / f"{ddmm}_combined_clean_kannada.txt").is_file()

    def _has_bulletin_transcript(
        self,
        station_id: str,
        rec_date: date,
        chunk_start_min: int | None,
        *,
        source_name: str | None = None,
        window_count: int,
    ) -> bool:
        """Return True if this specific bulletin chunk already has a transcript on disk.

        For multi-bulletin stations (e.g. Mysuru 06:00/18:00/23:00, Dharwad 06:50/23:00),
        a morning `06:00` run creates `<DDMMYY>_combined_clean_kannada.txt` before `18:00`
        or `23:00` have aired; checking per-bulletin raw transcripts prevents skipping later
        bulletins for the same day.
        """
        ddmm = rec_date.strftime("%d%m%y")
        st_dir = self._transcripts_dir / station_id
        has_combined = (st_dir / f"{ddmm}_combined_clean_kannada.txt").is_file()
        if not st_dir.is_dir():
            return False

        raw_times: list[int] = []
        for path in st_dir.glob(f"*{ddmm}*_kannada.txt"):
            name = path.name
            if "_combined_" in name or path.stem.endswith("_clean_kannada"):
                continue
            m = re.search(rf"(?:^|_){ddmm}_([01]\d|2[0-3])([0-5]\d)(?:_|$)", name)
            if m:
                try:
                    if path.stat().st_size > 0:
                        raw_times.append(int(m.group(1)) * 60 + int(m.group(2)))
                except OSError:
                    continue

        expected_raw_name = None
        if source_name:
            expected_raw_name = f"{ddmm}_{Path(source_name).stem}_16k_vaani_medium_kannada.txt"
            expected_path = st_dir / expected_raw_name
            if expected_path.is_file():
                try:
                    if expected_path.stat().st_size > 0:
                        return True
                except OSError:
                    pass

        if expected_raw_name and _manifest_has_source(st_dir / ".combined_manifest.json", expected_raw_name):
            return True
        if chunk_start_min is not None and chunk_start_min in raw_times:
            return True
        if window_count > 1:
            # A combined file can cover the first bulletin while a new later window is still missing.
            return False
        return has_combined

    def _discover_local_bulletin_files(
        self,
        cfg: Any,
        *,
        date_mode: str = "all",
        dates: list[str] | None = None,
        last_days: int = 2,
        stations: list[str] | None = None,
        force: bool = False,
        only_missing_transcripts: bool = False,
        local_today: date | None = None,
    ) -> list[PulledAudioFile]:
        found: list[PulledAudioFile] = []
        if not self._archive_dir.is_dir():
            return found

        allowed_stations = set(stations) if stations else None
        today = local_today or date.today()
        requested_ddmmyy = {d.strip() for d in (dates or []) if d.strip()}

        grouped_raw: dict[tuple[str, date], list[tuple[int | None, Path]]] = {}
        for path in sorted(self._archive_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_AUDIO_SUFFIXES:
                continue
            rel = path.relative_to(self._archive_dir)
            rec_date = None
            station_id = None
            for idx, part in enumerate(rel.parts[:-1]):
                parsed = parse_date_dir(part)
                if parsed is not None:
                    rec_date = parsed
                    if idx + 1 < len(rel.parts) - 1:
                        station_id = rel.parts[idx + 1]
                    break
            if rec_date is None or not station_id:
                continue
            if allowed_stations is not None and station_id not in allowed_stations:
                continue
            chunk_min = parse_chunk_time_minutes(path.name)
            grouped_raw.setdefault((station_id, rec_date), []).append((chunk_min, path))

        raw_items: list[PulledAudioFile] = []
        for (station_id, rec_date), entries in sorted(grouped_raw.items()):
            entries.sort(key=lambda item: (item[0] if item[0] is not None else -1, item[1].name))
            windows = cfg.windows_for_station(station_id)
            for idx, (chunk_min, path) in enumerate(entries):
                eff_dur = parse_chunk_duration_minutes(path.name, default_min=cfg.chunk_duration_min)
                if chunk_min is not None and idx + 1 < len(entries):
                    next_min = entries[idx + 1][0]
                    if next_min is not None and next_min > chunk_min:
                        eff_dur = min(eff_dur, next_min - chunk_min)
                if overlaps_bulletin_windows(chunk_min, windows, chunk_duration_min=eff_dur):
                    raw_items.append(
                        PulledAudioFile(
                            station_id=station_id,
                            recording_date=rec_date,
                            local_path=path,
                            chunk_start_min=chunk_min,
                            overlaps_bulletin=True,
                        )
                    )

        if not raw_items:
            return []

        if date_mode == "today":
            allowed_dates: set[date] | None = {today}
        elif date_mode == "custom":
            allowed_dates = {
                item.recording_date
                for item in raw_items
                if item.recording_date.strftime("%d%m%y") in requested_ddmmyy
            }
        elif date_mode == "last_days":
            completed_dates = sorted({item.recording_date for item in raw_items if item.recording_date < today})
            allowed_dates = set(completed_dates[-max(1, last_days) :])
        else:
            allowed_dates = None

        for item in raw_items:
            if allowed_dates is not None and item.recording_date not in allowed_dates:
                continue
            windows = cfg.windows_for_station(item.station_id)
            if (not force or only_missing_transcripts) and self._has_bulletin_transcript(
                item.station_id,
                item.recording_date,
                item.chunk_start_min,
                source_name=item.local_path.name,
                window_count=len(windows),
            ):
                continue
            found.append(item)
        return found


def _manifest_has_source(manifest_path: Path, expected_source: str) -> bool:
    """Return whether any combined transcript manifest records this raw source transcript."""
    if not manifest_path.is_file():
        return False
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(raw, dict):
        return False
    expected_name = Path(expected_source).name
    for sources in raw.values():
        if isinstance(sources, list) and any(Path(str(source)).name == expected_name for source in sources):
            return True
    return False


def _resolve_target_dates(
    *,
    remote_dirs: list[str],
    date_mode: str,
    dates: list[str],
    last_days: int,
    cutoff: date,
    include_today: bool,
) -> list[tuple[str, date]]:
    parsed_dirs: list[tuple[str, date]] = []
    for name in remote_dirs:
        d = parse_date_dir(name)
        if d is not None:
            parsed_dirs.append((name, d))
    parsed_dirs.sort(key=lambda pair: pair[1])

    if date_mode == "today":
        return [(n, d) for n, d in parsed_dirs if d == cutoff]

    if date_mode == "custom":
        wanted = {parse_date_dir(tok) for tok in dates}
        return [(n, d) for n, d in parsed_dirs if d in wanted and (d < cutoff or include_today)]

    eligible = [(n, d) for n, d in parsed_dirs if d < cutoff or (include_today and d == cutoff)]
    if date_mode == "last_days":
        min_date = cutoff - timedelta(days=max(1, last_days))
        return [(n, d) for n, d in eligible if d >= min_date]
    return eligible


def _resolve_maintenance_iso_dates(
    *,
    date_mode: str,
    dates: list[str],
    last_days: int,
    today: date,
) -> set[str] | None:
    """Resolve `date_mode` into an explicit set of `YYYY-MM-DD` strings, or `None` for all dates."""
    if date_mode in ("custom", "dates"):
        resolved: set[str] = set()
        for tok in dates:
            parsed = parse_date_dir(tok)
            if parsed is not None:
                resolved.add(parsed.isoformat())
            elif len(tok) == 10 and tok[4] == "-" and tok[7] == "-":
                resolved.add(tok)
        return resolved if resolved else None
    if date_mode == "yesterday":
        return {(today - timedelta(days=1)).isoformat()}
    if date_mode == "last_days":
        span = max(1, int(last_days))
        return {(today - timedelta(days=offset)).isoformat() for offset in range(1, span + 1)}
    return None


def _infer_station_from_path(local_path: Path, local_day_dir: Path) -> str:
    try:
        rel = local_path.resolve().relative_to(local_day_dir.resolve())
        if len(rel.parts) >= 2:
            return rel.parts[0]
    except ValueError:
        pass
    return local_path.parent.name
